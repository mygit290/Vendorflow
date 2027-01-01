from collections import Counter
from datetime import datetime, timedelta, timezone

import streamlit as st

import db
import ui
from checks import (DOCUMENTS, EXISTING_VENDORS, FORM_FIELDS, REJECTED, REVIEWER, VENDOR,
                    check_duplicates, open_items, overall_status, run_checks, vendor_message)
from extractor import read_documents
from scenarios import SCENARIOS, load_files

SAMPLE = {"legal_name": "Asterbyte Systems Pvt Ltd", "pan": "AAACA1234F",
          "gstin": "29AAACA1234F1Z6", "account_number": "000123454567",
          "ifsc": "ABCD0123456", "email": "accounts@asterbyte.example"}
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


def extract_all(data):
    """Read the PDFs, showing each one as it finishes."""
    def on_done(label, fields, seconds):
        st.write(f"{label}: {fields['read_by']}, {seconds:.1f}s")
        if fields.get("ai_problem"):
            st.caption(f"AI problem: {fields['ai_problem']}")

    return read_documents(data, gemini_key(), on_done)


def clean_form(form):
    return {k: v.upper() if k in ("pan", "gstin", "ifsc") else v for k, v in form.items()}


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
    ui.action_items(results, resolutions)
    st.markdown("#### Form compared with documents")
    ui.comparison(form, docs)
    with st.expander("All checks"):
        ui.all_checks(results, resolutions)
    with st.expander("Extracted fields"):
        for slot, fields in docs.items():
            st.write(DOCUMENTS[slot][0])
            st.json(fields)


def show_message(case_id, legal_name, status, results):
    with st.expander("Draft message to vendor (not sent)", expanded=status == VENDOR):
        st.code(vendor_message(case_name(case_id), legal_name, status, results),
                language=None, wrap_lines=True)


# ---------- New vendor page ----------

def fill_sample():
    for key, value in SAMPLE.items():
        st.session_state[key] = value


def open_case(case_id):
    st.session_state.page, st.session_state.open_case = "Cases", case_id


def process(submitted_by, form, files):
    """Run one submission from PDFs to saved case, showing each stage."""
    form = clean_form(form)
    with st.status(f"Checking {form['legal_name'] or 'vendor'}", expanded=True) as run:
        st.write("**1. Reading documents**")
        docs = extract_all(files)
        st.write("**2. Comparing the form, documents and existing vendors**")
        results = all_checks(form, docs)
        st.write(f"{sum(r[1] for r in results)} of {len(results)} checks passed")
        st.write("**3. Deciding the status**")
        status, reason = overall_status(results)
        st.write(status)
        st.write("**4. Saving the case**")
        case_id = db.create_case(submitted_by, form, docs, results, status, reason)
        st.write(f"Saved as {case_name(case_id)}")
        run.update(label=f"{case_name(case_id)} checked", state="complete", expanded=True)

    st.subheader(f"{case_name(case_id)}: {form['legal_name'] or 'Unnamed vendor'}")
    ui.status(status, reason)
    st.button("Open case", on_click=open_case, args=(case_id,), type="primary")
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
        st.button("Fill sample vendor details", on_click=fill_sample)
        with st.form("submission"):
            submitted_by = st.text_input("Submitted by (your name)", key="submitted_by").strip()
            columns = st.columns(2)
            form = {}
            for i, (key, label) in enumerate(FORM_FIELDS.items()):
                form[key] = columns[i % 2].text_input(label, key=key).strip()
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
    elif submitted and not submitted_by:
        st.error("Enter your name in 'Submitted by'.")
    elif submitted:
        process(submitted_by, form, {s: f.getvalue() if f else None for s, f in files.items()})


# ---------- Cases page ----------

def reviewer_error(case, reviewer):
    """Return why this person cannot act on this case, or None."""
    submitters = {v["by"].lower() for v in case["versions"]}
    if reviewer.lower() in submitters:
        return "Someone who submitted this vendor's details cannot review it."
    latest = db.get_case(case["id"])
    if any(latest[k] != case[k] for k in ("status", "reason", "versions", "resolutions")):
        return "This case has changed. Refresh the page."
    return None


def resolve_form(case, items):
    with st.expander("Resolve a flagged item"), st.form("resolve"):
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
    st.subheader("Bank callback")
    st.write(f"Confirm account ending **{case['account_number'][-4:]}** with "
             f"**{case['legal_name']}**. Use a number you found independently, "
             "never one from this submission.")
    with st.form("callback"):
        reviewer = st.text_input("Reviewer name").strip()
        source = st.text_input("Where did you get the phone number?").strip()
        outcome = st.radio("Outcome", ["Details confirmed", "Could not reach", "Details do not match"],
                           index=None)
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
        status, reason = REVIEWER, "URGENT: bank details did not match on the callback."
    db.add_event(case["id"], reviewer, f"Callback: {outcome}", f"Number from: {source}. {status}")
    db.set_decision(case["id"], status, reason, results, resolutions)
    st.rerun()


def reject_form(case):
    with st.expander("Reject this vendor"), st.form("reject"):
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
    with st.expander("Resubmit with corrections"), st.form(f"resubmit_{key}"):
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
    if not by:
        st.error("Enter your name in 'Submitted by'.")
        return
    if db.get_case(case["id"])["status"] in FINAL:
        st.error("This case is already closed. Refresh the page.")
        return
    form = clean_form(form)
    with st.spinner("Reading the new documents"):
        docs = {**case["docs"], **extract_all({s: f.getvalue() for s, f in files.items() if f})}
    results = all_checks(form, docs)
    status, reason = overall_status(results)
    db.add_version(case, by, form, docs, results, status, reason)
    st.rerun()


def show_history(case):
    st.subheader("History")
    for e in db.list_events(case["id"]):
        st.write(f"{local_time(e['at'])}: **{e['action']}** by {e['actor']}. {e['detail']}")
    for v in case["versions"][:-1]:
        with st.expander(f"Version {v['version']}: {v['status']}"):
            ui.action_items(v["results"], {})
            st.json({"form": v["form"], "documents": v["docs"]}, expanded=False)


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
    if case["status"] not in FINAL:
        items = open_items(case["results"], case["resolutions"])
        if not items:
            callback_form(case)
    show_case(case["form"], case["docs"], case["results"], case["resolutions"])
    show_message(case["id"], case["legal_name"], case["status"], case["results"])
    if case["status"] not in FINAL:
        for_reviewer = [r for r in items if r[2] == REVIEWER]
        if for_reviewer:
            resolve_form(case, for_reviewer)
        resubmit_form(case)
        reject_form(case)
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

    st.subheader("All cases")
    st.dataframe([{"Case": case_name(c["id"]), "Vendor": c["legal_name"], "Status": c["status"],
                   "Submitted": local_time(c["created_at"]), "Version": len(c["versions"]),
                   "Reason": c["reason"]} for c in cases], hide_index=True)

    failed = Counter(r[0].split(". ", 1)[1] for results in first for r in results if not r[1])
    if failed:
        st.subheader("What stopped vendors on first submission")
        st.dataframe([{"Check": name, "Cases": n} for name, n in failed.most_common()],
                     hide_index=True)
    reset_form()


st.set_page_config(page_title="VendorFlow", page_icon="🗂️", layout="wide")
ui.html(ui.CSS)
st.title("VendorFlow")
st.write("Checks a new vendor's form against its documents, then tells you who needs to act.")
page = st.sidebar.radio("Page", ["New vendor", "Cases", "Dashboard"], key="page")
if not db.is_permanent():
    st.sidebar.warning("Temporary storage: cases are lost when the app restarts.")
st.sidebar.toggle("Simulate AI outage", key="outage")
st.sidebar.caption("AI extraction is on" if gemini_key() else
                   "AI extraction is off. The backup reader only knows the sample layout.")
{"New vendor": new_vendor_page, "Cases": cases_page, "Dashboard": dashboard_page}[page]()
