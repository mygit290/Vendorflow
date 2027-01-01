import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

import streamlit as st

import db
import ui
from checks import (DOCUMENTS, EXISTING_VENDORS, FORM_FIELDS, REJECTED, REVIEWER, VENDOR,
                    check_duplicates, clean_id, open_items, overall_status, run_checks, vendor_message)
from extractor import read_documents
from scenarios import SCENARIOS, load_files

BAD_CALLBACK = "URGENT: bank details did not match on the callback."
HINTS = {"legal_name": "As registered, such as Name Private Limited", "pan": "10 characters",
         "gstin": "15 characters", "account_number": "Bank account number",
         "ifsc": "11 characters", "email": "name@company.com"}
FINAL = ("Approved", REJECTED)


# ---------- Helpers ----------

def gemini_key():
    """Return the API key, or None if it is not set or an outage is being simulated."""
    if st.session_state.get("outage"):
        return None
    try:
        return st.secrets["GEMINI_API_KEY"]
    except (KeyError, FileNotFoundError):
        return None


def clean_form(form):
    ids = ("pan", "gstin", "ifsc", "account_number")
    return {k: clean_id(v) if k in ids else v for k, v in form.items()}


def form_error(by, form):
    """Return why this submission can't be checked yet, or None."""
    if not by:
        return "Enter your name in 'Submitted by'."
    if not form["legal_name"]:
        return "Enter the vendor's legal name."
    if form["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", form["email"]):
        return "Enter a valid contact email, such as name@company.com."
    return None


def same_person(name):
    return " ".join(name.split()).lower()


def approved_vendors():
    return EXISTING_VENDORS + [
        {"ref": case_name(c["id"]), "legal_name": c["legal_name"], "pan": c["pan"],
         "gstin": c["gstin"], "account_number": c["account_number"]}
        for c in db.list_cases() if c["status"] == "Approved"]


def all_checks(form, docs):
    results = run_checks(form, docs) + check_duplicates(form, approved_vendors())
    return sorted(results, key=lambda r: int(r[0].split(".")[0]))


def case_name(case_id):
    return f"VF-{case_id:04d}"


def local_time(iso):
    india = timezone(timedelta(hours=5, minutes=30))
    return datetime.fromisoformat(iso).astimezone(india).strftime("%d %b %Y, %H:%M")


def show_case(form, docs, results, resolutions):
    st.subheader("Form compared with documents", anchor=False)
    ui.comparison(form, docs)
    with st.expander("All checks"):
        ui.all_checks(results, resolutions)
    with st.expander("Extracted fields"):
        ui.extracted(docs)


def show_message(case_id, legal_name, status, results):
    with st.expander("Draft message to vendor (not sent)", expanded=status == VENDOR):
        st.code(vendor_message(case_name(case_id), legal_name, status, results),
                language=None, wrap_lines=True)


# ---------- New vendor page ----------

def go_to(page):
    st.session_state.page = page


def open_case(case_id):
    st.session_state.open_case = case_id
    go_to("Cases")


def process(submitted_by, form, files):
    """Run one submission from PDFs to saved case, showing each stage."""
    names = ["Read documents", "Compare", "Decide status", "Save case"]
    lines = [[], [], [], []]
    place = st.empty()

    def show(running):
        ui.stages(place, [(name, "done" if i < running else "running" if i == running else "waiting",
                           lines[i]) for i, name in enumerate(names)])

    def on_done(label, fields, seconds):
        reader = fields["read_by"].split(" (")[0]
        lines[0].append(f"{label}: {reader}, {seconds:.1f}s")
        show(0)

    show(0)
    docs = read_documents(files, gemini_key(), on_done)
    show(1)
    results = all_checks(form, docs)
    lines[1].append(f"{sum(r[1] for r in results)} of {len(results)} checks passed")
    show(2)
    status, reason = overall_status(results)
    lines[2].append(status)
    show(3)
    case_id = db.create_case(submitted_by, form, docs, results, status, reason)
    lines[3].append(f"Saved as {case_name(case_id)}")
    show(4)

    st.subheader(f"{case_name(case_id)}: {ui.plain(form['legal_name'])}", anchor=False)
    ui.status(status, reason)
    others = [case_name(c["id"]) for c in db.list_cases() if c["id"] != case_id
              and form["gstin"] and c["gstin"] == form["gstin"] and c["status"] not in FINAL]
    if others and status not in FINAL:
        st.info(f"This vendor also has an open case: {', '.join(others)}. Only one can be approved.")
    st.button("Open case", on_click=open_case, args=(case_id,), type="primary")
    ui.action_items(results, {}, closed=status in FINAL)
    show_case(form, docs, results, {})
    show_message(case_id, form["legal_name"], status, results)


def new_vendor_page():
    demo, own = st.tabs(["Demo vendors", "Enter a vendor"])
    chosen = None
    with demo:
        for column, scenario in zip(st.columns(4), SCENARIOS):
            with column.container(border=True, height="stretch"):
                st.markdown(f"**{scenario['title']}**")
                st.write(scenario["about"])
                if st.button("Check vendor", key=f"run_{scenario['title']}", width="stretch"):
                    chosen = scenario
    with own:
        with st.form("submission", enter_to_submit=False):
            submitted_by = st.text_input("Submitted by (your name)", key="submitted_by").strip()
            columns = st.columns(2)
            form = {}
            for i, (key, label) in enumerate(FORM_FIELDS.items()):
                form[key] = columns[i % 2].text_input(label, key=key,
                                                      placeholder=HINTS[key]).strip()
            files = {}
            for i, (slot, (label, _, _)) in enumerate(DOCUMENTS.items()):
                files[slot] = columns[i % 2].file_uploader(label, type="pdf", key=f"file_{slot}")
            submitted = st.form_submit_button("Check vendor", type="primary")

    if chosen:
        try:
            data = load_files(chosen)
        except FileNotFoundError as e:
            st.error(f"{e} is missing. Add the samples folder to the GitHub repo.")
            return
        process("Priya Nair", chosen["form"], data)
    elif submitted:
        form = clean_form(form)
        error = form_error(submitted_by, form)
        if error:
            st.error(error)
        else:
            process(submitted_by, form, {s: f.getvalue() if f else None for s, f in files.items()})


# ---------- Cases page ----------

def reviewer_error(case, reviewer):
    """Return why this person cannot act on this case, or None."""
    submitters = {same_person(v["by"]) for v in case["versions"]}
    if same_person(reviewer) in submitters:
        return "Someone who submitted this vendor's details cannot review it."
    latest = db.get_case(case["id"])
    if any(latest[k] != case[k] for k in ("status", "reason", "versions", "resolutions")):
        return "This case has changed. Refresh the page."
    return None


def resolve_form(case, items):
    with st.expander("Resolve a flagged item"), st.form("resolve", enter_to_submit=False):
        rule = st.selectbox("Item", [r[0] for r in items])
        reviewer = st.text_input("Reviewer name").strip()
        note = st.text_input("What did you verify?").strip()
        saved = st.form_submit_button("Mark as resolved")
    if not saved:
        return
    error = reviewer_error(case, reviewer) if reviewer and note else "Fill in both fields."
    if error:
        st.error(error)
        return
    resolutions = {**case["resolutions"], rule: {"by": reviewer, "note": note}}
    status, reason = overall_status(case["results"], resolutions)
    db.add_event(case["id"], reviewer, f"Resolved: {rule}", note)
    db.set_decision(case["id"], status, reason, case["results"], resolutions)
    st.rerun()


def callback_form(case):
    """Final gate: a person confirms the bank details by phone."""
    st.subheader("Bank callback", anchor=False)
    if case["reason"] == BAD_CALLBACK:
        st.warning("The bank details failed the callback. Resubmit the case with corrected details, "
                   "or reject the vendor.")
        return
    st.write(f"Confirm account ending **{case['account_number'][-4:]}** with "
             f"**{ui.plain(case['legal_name'])}**. Use a number you found independently, "
             "never one from this submission.")
    with st.form("callback", enter_to_submit=False):
        left, right = st.columns(2)
        reviewer = left.text_input("Reviewer name").strip()
        source = right.text_input("Where did you get the phone number?").strip()
        outcome = st.radio("Outcome", ["Details confirmed", "Could not reach", "Details do not match"],
                           index=None, horizontal=True)
        saved = st.form_submit_button("Record callback", type="primary")
    if not saved:
        return
    complete = reviewer and source and outcome
    error = reviewer_error(case, reviewer) if complete else "Fill in all three fields."
    if error:
        st.error(error)
        return

    results, resolutions = case["results"], case["resolutions"]
    if outcome == "Details confirmed":
        # Another vendor may have been approved since submission, so check duplicates again.
        old = {r[0]: r[3] for r in results}
        fresh = {r[0]: list(r) for r in check_duplicates(case["form"], approved_vendors())}
        results = [fresh.get(r[0], r) for r in results]
        resolutions = {rule: r for rule, r in resolutions.items()
                       if rule not in fresh or fresh[rule][3] == old[rule]}
        status, reason = overall_status(results, resolutions, callback_confirmed=True)
    elif outcome == "Could not reach":
        status, reason = REVIEWER, "The bank callback was not answered. Try again."
    else:
        status, reason = REVIEWER, BAD_CALLBACK
    db.add_event(case["id"], reviewer, f"Callback: {outcome}", f"Number from: {source}. {status}")
    db.set_decision(case["id"], status, reason, results, resolutions)
    st.rerun()


def reject_form(case):
    with st.expander("Reject this vendor"), st.form("reject", enter_to_submit=False):
        reviewer = st.text_input("Reviewer name").strip()
        why = st.text_input("Reason (internal)").strip()
        saved = st.form_submit_button("Reject")
    if not saved:
        return
    error = reviewer_error(case, reviewer) if reviewer and why else "Fill in both fields."
    if error:
        st.error(error)
        return
    db.add_event(case["id"], reviewer, "Rejected", why)
    db.set_decision(case["id"], REJECTED, why, case["results"], case["resolutions"])
    st.rerun()


def resubmit_form(case):
    key = f"{case['id']}_{len(case['versions'])}"
    with st.expander("Resubmit with corrections"), st.form(f"resubmit_{key}", enter_to_submit=False):
        st.write("Change what was wrong. Documents you don't replace are kept.")
        by = st.text_input("Submitted by", key=f"by_{key}").strip()
        columns = st.columns(2)
        form, files = {}, {}
        for i, (field, label) in enumerate(FORM_FIELDS.items()):
            form[field] = columns[i % 2].text_input(label, case["form"][field],
                                                    key=f"{field}_{key}").strip()
        for i, (slot, (label, _, _)) in enumerate(DOCUMENTS.items()):
            files[slot] = columns[i % 2].file_uploader(f"New {label}", type="pdf",
                                                       key=f"new_{slot}_{key}")
        saved = st.form_submit_button("Resubmit")
    if not saved:
        return
    form = clean_form(form)
    error = form_error(by, form)
    if error:
        st.error(error)
        return
    if db.get_case(case["id"])["status"] in FINAL:
        st.error("This case is already closed. Refresh the page.")
        return
    with st.spinner("Reading the new documents"):
        new = {slot: f.getvalue() for slot, f in files.items() if f}
        docs = {**case["docs"], **read_documents(new, gemini_key())}
    results = all_checks(form, docs)
    status, reason = overall_status(results)
    db.add_version(case, by, form, docs, results, status, reason)
    st.rerun()


def show_history(case):
    st.subheader("History", anchor=False)
    ui.table(["When", "Who", "Action", "Detail"],
             [(local_time(e["at"]), e["actor"], e["action"], e["detail"])
              for e in db.list_events(case["id"])])
    for v in case["versions"][:-1]:
        with st.expander(f"Version {v['version']}: {v['status']}"):
            ui.action_items(v["results"], {}, closed=True)
            ui.comparison(v["form"], v["docs"])


def reset_form():
    with st.expander("Reset demo data"):
        sure = st.checkbox("Delete every case")
        if st.button("Reset", disabled=not sure):
            db.reset()
            st.session_state.pop("open_case", None)
            st.rerun()


def cases_page():
    cases = db.list_cases()[::-1]
    if not cases:
        st.info("No cases yet. Check a vendor first.")
        return
    by_id = {c["id"]: c for c in cases}
    case = by_id[st.selectbox("Case", list(by_id), key="open_case",
                              format_func=lambda i: f"{case_name(i)}: {by_id[i]['legal_name']}")]
    ui.status(case["status"], case["reason"])
    ui.action_items(case["results"], case["resolutions"], closed=case["status"] in FINAL)
    if case["status"] not in FINAL:
        items = open_items(case["results"], case["resolutions"])
        if not items:
            callback_form(case)
        for_reviewer = [r for r in items if r[2] == REVIEWER]
        if for_reviewer:
            resolve_form(case, for_reviewer)
        resubmit_form(case)
        reject_form(case)
    show_case(case["form"], case["docs"], case["results"], case["resolutions"])
    show_message(case["id"], case["legal_name"], case["status"], case["results"])
    show_history(case)


def dashboard_page():
    cases = db.list_cases()[::-1]
    if not cases:
        st.info("No cases yet. Check a vendor first.")
        return
    first = [c["versions"][0]["results"] for c in cases]
    complete = sum(all(r[1] or r[2] != VENDOR for r in results) for results in first)
    columns = st.columns(5)
    for column, status in zip(columns, ("Approved", VENDOR, REVIEWER, REJECTED)):
        column.metric(status, sum(c["status"] == status for c in cases))
    columns[4].metric("Complete first time", f"{complete / len(cases):.0%}",
                      help="Share of vendors whose first submission needed no corrections")

    waiting = [c for c in cases if c["status"] == REVIEWER]
    if waiting:
        st.subheader("Needs your attention", anchor=False)
        waiting.sort(key=lambda c: not c["reason"].startswith("URGENT"))
        for c in waiting[:5]:
            with st.container(border=True):
                left, right = st.columns([5, 1], vertical_alignment="center")
                left.markdown(f"**{case_name(c['id'])}: {ui.plain(c['legal_name'])}**  \n"
                              f"{ui.plain(c['reason'])}")
                right.button("Open", key=f"open_{c['id']}", on_click=open_case, args=(c["id"],),
                             width="stretch")
        if len(waiting) > 5:
            st.caption(f"{len(waiting) - 5} more are in the list below.")

    st.subheader("All cases", anchor=False)
    ui.table(["Case", "Vendor", "Status", "Submitted", "Version", "Reason"],
             [(case_name(c["id"]), c["legal_name"], c["status"], local_time(c["created_at"]),
               len(c["versions"]), c["reason"]) for c in cases], status_column="Status")

    failed = Counter(r[0].split(". ", 1)[1] for results in first for r in results if not r[1])
    if failed:
        st.subheader("What stopped vendors on first submission", anchor=False)
        ui.table(["Check", "Cases"], failed.most_common())
    reset_form()


PAGES = {"New vendor": (new_vendor_page, ":material/note_add:"),
         "Cases": (cases_page, ":material/folder_open:"),
         "Dashboard": (dashboard_page, ":material/monitoring:")}

st.set_page_config(page_title="VendorFlow", page_icon="🗂️", layout="wide")
ui.html(ui.CSS)
page = st.session_state.setdefault("page", "New vendor")
with st.sidebar:
    ui.html('<div class="vf-brand"><span>VF</span>VendorFlow</div>')
    for name, (_, icon) in PAGES.items():
        st.button(name, key=f"nav_{name}", icon=icon, width="stretch", on_click=go_to, args=(name,),
                  type="primary" if name == page else "tertiary")
    st.divider()
    if not db.is_permanent():
        st.warning("Temporary storage: cases are lost when the app restarts.")
    with st.expander("Demo tools"):
        st.toggle("Simulate AI outage", key="outage")
    st.caption("AI extraction is on" if gemini_key() else
               "AI extraction is off. Unfamiliar layouts go to a reviewer.")
st.title(page, anchor=False)
if page == "New vendor":
    st.write("Checks a new vendor's form against its documents, then tells you who needs to act.")
try:
    PAGES[page][0]()
except Exception:
    logging.exception("Page failed")
    st.error("Something went wrong, so this page couldn't finish. Wait a minute and refresh. Check "
             "Cases before submitting again, because the case may already be saved.")
