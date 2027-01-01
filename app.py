import logging
import re
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone

import streamlit as st

import db
import ui
from checks import (DOCUMENTS, EXISTING_VENDORS, FORM_FIELDS, REJECTED, REVIEWER, VENDOR,
                    can_accept, check_duplicates, clean_id, count_checks, open_items, overall_status,
                    rule_number, run_checks, vendor_message, vendor_wording)
from extractor import IDENTIFIERS, read_documents
from scenarios import SCENARIOS, bank_letter, load_files

HINTS = {"legal_name": "As registered, such as Name Private Limited", "pan": "10 characters",
         "gstin": "15 characters", "account_number": "Bank account number",
         "ifsc": "11 characters", "email": "name@company.com"}
FINAL = ("Approved", REJECTED)
# Demo sign-in. A real version would use company logins.
REQUESTER, CHECKER, FINANCE = "Requester", "Reviewer", "Finance approver"
USERS = {"Priya Nair": REQUESTER, "Arjun Rao": CHECKER, "Meera Shah": FINANCE}
REJECT_REASONS = ["Fraud concern", "Duplicate", "Wrong or missing documents", "Other"]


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


def form_error(form):
    """Return why this submission can't be checked yet, or None."""
    if not form["legal_name"]:
        return "Enter the vendor's legal name."
    if form["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", form["email"]):
        return "Enter a valid contact email, such as name@company.com."
    if form["account_number"] and not re.fullmatch(r"[0-9]{9,18}", form["account_number"]):
        return "An account number has 9 to 18 digits."
    return None


def note_error(note):
    """A note is evidence, so a dot or 'ok' is not enough."""
    if len(note) < 15 or len(re.findall(r"[A-Za-z]", note)) < 10:
        return "Write a real note of at least 15 characters, saying what you checked."
    return None


def vendor_row(c):
    rejection = c["versions"][-1].get("rejection") or {}
    duplicate = any(r[0].startswith("10.") and not r[1] for r in c["results"])
    return {"ref": case_name(c["id"]), "legal_name": c["legal_name"], "pan": c["pan"],
            "gstin": c["gstin"], "account_number": c["account_number"] or "",
            "category": rejection.get("category") or ("Duplicate" if duplicate else "Other"),
            "why": c["reason"]}


def all_checks(form, docs, demo, case=None):
    """Run every rule. Demo cases are only compared with cases from the same demo run."""
    others = [c for c in db.list_cases() if c["versions"][0].get("demo") == demo
              and not (case and c["id"] == case["id"])]

    def rows(wanted):
        return [vendor_row(c) for c in others if wanted(c["status"])]

    failed = [v["form"] for v in (case["versions"] if case else [])
              if any(call["outcome"] == "Details do not match" for call in v.get("callbacks", []))]
    results = run_checks(form, docs) + check_duplicates(
        form, EXISTING_VENDORS + rows(lambda x: x == "Approved"), rows(lambda x: x == REJECTED),
        rows(lambda x: x not in FINAL), failed)
    return sorted(results, key=lambda r: rule_number(r[0]))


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


def show_message(case_id, form, status, results, resolutions):
    with st.expander("Draft message to vendor (not sent)", expanded=status == VENDOR):
        st.code(vendor_message(case_name(case_id), form, status, results, resolutions),
                language=None, wrap_lines=True)


# ---------- New vendor page ----------

def go_to(page):
    st.session_state.page = page


def open_case(case_id):
    st.session_state.open_case = case_id
    go_to("Cases")


def process(submitted_by, form, files, demo=None):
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
    results = all_checks(form, docs, demo)
    lines[1].append(count_checks(results))
    show(2)
    status, reason = overall_status(results)
    lines[2].append(status)
    show(3)
    case_id = db.create_case(submitted_by, form, docs, results, status, reason, files, demo)
    lines[3].append(f"Saved as {case_name(case_id)}")
    show(4)

    st.subheader(f"{case_name(case_id)}: {ui.plain(form['legal_name'])}", anchor=False)
    ui.status(status, reason)
    others = [case_name(c["id"]) for c in db.list_cases() if c["id"] != case_id
              and form["gstin"] and c["gstin"] == form["gstin"] and c["status"] not in FINAL
              and c["versions"][0].get("demo") == demo]
    if others and status not in FINAL:
        st.info(f"This vendor also has an open case: {', '.join(others)}. Only one can be approved.")
    if demo and status == REJECTED:
        st.info("You already approved this demo vendor, so this one is a duplicate. To run it from "
                "the start, use Demo tools, then Start a fresh demo.")
    st.button("Open case", on_click=open_case, args=(case_id,), type="primary")
    ui.action_items(results, {}, closed=status in FINAL)
    show_case(form, docs, results, {})
    show_message(case_id, form, status, results, {})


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
            st.caption(f"Submitting as {user()}. Use sample data only, because this app is public.")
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
        process("Priya Nair", chosen["form"], data, st.session_state.demo_run)
    elif submitted:
        form = clean_form(form)
        error = role_error(REQUESTER) or form_error(form)
        if error:
            st.error(error)
        else:
            process(user(), form, {s: f.getvalue() if f else None for s, f in files.items()})


# ---------- Cases page ----------

def user():
    return st.session_state.user


def sign_in(name):
    st.session_state.user = name


def role_error(*roles):
    if USERS[user()] not in roles:
        names = " or ".join(n for n, role in USERS.items() if role in roles)
        return f"Only {names} can do this. Change who is signed in from the sidebar."
    return None


def action_error(case, *roles):
    """Return why the signed-in person cannot act on this case, or None. Called before every save."""
    if role_error(*roles):
        return role_error(*roles)
    if REQUESTER not in roles and user() in {v["by"] for v in case["versions"]}:
        return "You submitted this vendor's details, so you cannot review it."
    latest = db.get_case(case["id"])
    if any(latest[k] != case[k] for k in ("status", "reason", "versions", "resolutions")):
        return "This case has changed. Refresh the page."
    return None


def form_key(case, name):
    """Different for every case and state, so answers never carry over to another case."""
    calls = len(case["versions"][-1].get("callbacks", []))
    return f"{name}_{case['id']}_{len(case['versions'])}_{calls}_{len(case['resolutions'])}"


def recheck(case):
    """Run every rule again with today's date. A decision stands only if its item is unchanged."""
    old = {r[0]: r[3] for r in case["results"]}
    case["results"] = all_checks(case["form"], case["docs"], case["versions"][0].get("demo"), case)
    new = {r[0]: r[3] for r in case["results"]}
    case["resolutions"] = {rule: d for rule, d in case["resolutions"].items()
                           if new.get(rule) == old.get(rule)}


def typed_documents_form(case):
    """For files that neither the AI nor the backup reader could read."""
    unread = [s for s in DOCUMENTS if case["docs"][s].get("needs_person")]
    stored = {f["slot"]: f["id"] for f in db.list_files(case["id"])}
    st.subheader("Read these documents yourself", anchor=False)
    readable = [s for s in unread if s in stored]
    if len(readable) < len(unread):
        st.warning("Some files were not stored. Ask for them again and resubmit the case.")
    if not readable:
        return
    if st.button("Read again with AI", key=form_key(case, "again")):
        error = action_error(case, CHECKER)
        if error:
            st.error(error)
            return
        with st.spinner("Reading the documents"):
            new = read_documents({s: db.get_file(stored[s]) for s in readable}, gemini_key())
        if all(d.get("needs_person") for d in new.values()):
            st.error("The AI is still unavailable. Type in the values below.")
            return
        save_documents(case, new, "Read again with AI")
    slot = readable[0]
    label, expected, required = DOCUMENTS[slot]
    left, right = st.columns(2)
    with left:
        ui.pages(db.get_file(stored[slot]))
    with right, st.form(form_key(case, f"typed_{slot}_{len(unread)}"), enter_to_submit=False):
        st.write(f"Type what the **{label}** says, exactly as printed.")
        typed = {f: st.text_input(ui.names.get(f, f.replace("_", " ").capitalize())).strip()
                 for f in required}
        cancelled = slot == "gst" and st.checkbox("It's marked as cancelled or suspended")
        wrong = st.checkbox("This is not the right document")
        saved = st.form_submit_button("Save values", type="primary")
    if not saved:
        return
    error = action_error(case, CHECKER)
    if not error and not wrong and not all(typed.values()):
        error = "Fill in every field."
    if error:
        st.error(error)
        return
    fields = {f: clean_id(v) if f in IDENTIFIERS else v for f, v in typed.items()}
    fields = {"document_type": "Other document" if wrong else expected.capitalize(), **fields,
              "read_by": f"Person: {user()}"}
    if cancelled:
        fields["registration_status"] = "Cancelled or suspended"
    save_documents(case, {slot: fields}, f"Read by hand: {label}")


def save_documents(case, new, action):
    case["docs"] = {**case["docs"], **new}
    case["versions"][-1]["docs"] = case["docs"]
    recheck(case)
    status, reason = overall_status(case["results"], case["resolutions"])
    db.save_case(case, status, reason)
    db.add_event(case["id"], user(), action, status)
    st.rerun()


def resolve_form(case, items):
    accept, ask = "Accept it, with a reason", "Ask the vendor to fix it"
    with (st.expander("Decide on a flagged item"),
          st.form(form_key(case, "resolve"), enter_to_submit=False)):
        rule = st.selectbox("Item", [r[0] for r in items], format_func=lambda x: x.split(". ", 1)[1])
        choice = st.radio("Decision", [accept, ask], index=None, horizontal=True)
        note = st.text_input("What did you check?").strip()
        saved = st.form_submit_button("Save decision")
    if not saved:
        return
    item = next(r for r in items if r[0] == rule)
    error = action_error(case, CHECKER) or note_error(note)
    if not error and not choice:
        error = "Choose a decision."
    if not error and choice == accept and not can_accept(item):
        error = ("A note can't clear this one. Ask the vendor to fix it, resubmit with the right "
                 "details, or reject the vendor.")
    if not error and choice == ask and not vendor_wording(item):
        error = "This is an internal finding, so the vendor can't be asked about it."
    if error:
        st.error(error)
        return
    case["resolutions"][rule] = {"by": user(), "note": note, "ask_vendor": choice == ask}
    status, reason = overall_status(case["results"], case["resolutions"])
    db.save_case(case, status, reason)
    action = "Asked vendor to fix" if choice == ask else "Accepted"
    db.add_event(case["id"], user(), f"{action}: {rule.split('. ', 1)[1]}", note)
    st.rerun()


def callback_form(case):
    """Final gate: Finance confirms the bank details by phone."""
    st.subheader("Bank callback", anchor=False)
    st.write(f"Confirm account ending **{case['account_number'][-4:]}** with "
             f"**{ui.plain(case['legal_name'])}**. Use a number you found independently, "
             "never one from this submission.")
    with st.form(form_key(case, "callback"), enter_to_submit=False):
        source = st.text_input("Where did you get the phone number?").strip()
        outcome = st.radio("Outcome", ["Details confirmed", "Could not reach", "Details do not match"],
                           index=None, horizontal=True)
        saved = st.form_submit_button("Record callback", type="primary")
    if not saved:
        return
    error = action_error(case, FINANCE)
    if not error and (len(re.findall(r"[A-Za-z]", source)) < 5 or not outcome):
        error = "Say where the number came from and choose an outcome."
    if error:
        st.error(error)
        return
    case["versions"][-1].setdefault("callbacks", []).append(
        {"outcome": outcome, "by": user(), "source": source})
    recheck(case)  # things may have changed since the vendor was submitted
    status, reason = overall_status(case["results"], case["resolutions"],
                                    callback_confirmed=outcome == "Details confirmed")
    if outcome == "Could not reach" and not open_items(case["results"], case["resolutions"]):
        reason = "The bank callback was not answered. Try again."
    db.save_case(case, status, reason)
    db.add_event(case["id"], user(), f"Callback: {outcome}", f"Number from: {source}. {status}")
    st.rerun()


def reject_form(case):
    with (st.expander("Reject this vendor"),
          st.form(form_key(case, "reject"), enter_to_submit=False)):
        category = st.selectbox("Type", REJECT_REASONS, index=None)
        why = st.text_input("Reason (internal)").strip()
        saved = st.form_submit_button("Reject")
    if not saved:
        return
    error = action_error(case, CHECKER, FINANCE) or note_error(why)
    if not error and not category:
        error = "Choose a type."
    if error:
        st.error(error)
        return
    case["versions"][-1]["rejection"] = {"category": category, "by": user()}
    db.save_case(case, REJECTED, why)
    db.add_event(case["id"], user(), f"Rejected: {category}", why)
    st.rerun()


def resubmit(case, form, files):
    """Save a new version with changed details or documents, and run every check again."""
    error = action_error(case, REQUESTER) or form_error(form)
    if not error and form == case["form"] and not files:
        error = "Nothing has changed. Correct a detail or add a new document first."
    if error:
        st.error(error)
        return
    with st.spinner("Reading the new documents"):
        docs = {**case["docs"], **read_documents(files, gemini_key())}
    results = all_checks(form, docs, case["versions"][0].get("demo"), case)
    status, reason = overall_status(results)
    db.add_version(case, user(), form, docs, results, status, reason, files)
    st.rerun()


def resubmit_form(case):
    key = form_key(case, "resubmit")
    demo_letter = (case["versions"][0].get("demo") and any(
        r[0].startswith("5.") and not r[1] for r in case["results"]))
    with st.expander("Resubmit with corrections", expanded=bool(demo_letter)):
        if demo_letter:
            st.write("Demo shortcut: send the vendor's corrected bank letter.")
            if st.button("Use the corrected letter", key=f"letter_{key}"):
                resubmit(case, case["form"], {"bank": bank_letter(case["form"], 5)})
        with st.form(key, enter_to_submit=False):
            st.write("Change what was wrong. Documents you don't replace are kept.")
            columns = st.columns(2)
            form, files = {}, {}
            for i, (field, label) in enumerate(FORM_FIELDS.items()):
                form[field] = columns[i % 2].text_input(label, case["form"][field],
                                                        key=f"{field}_{key}").strip()
            for i, (slot, (label, _, _)) in enumerate(DOCUMENTS.items()):
                files[slot] = columns[i % 2].file_uploader(f"New {label}", type="pdf",
                                                           key=f"new_{slot}_{key}")
            saved = st.form_submit_button("Resubmit")
    if saved:
        resubmit(case, clean_form(form), {s: f.getvalue() for s, f in files.items() if f})


def show_documents(case):
    with st.expander("Original documents"):
        files = {f["id"]: f for f in db.list_files(case["id"])[::-1]}
        if not files:
            st.write("The files for this case were not stored.")
            return
        chosen = st.selectbox("Document", list(files), key=f"file_{case['id']}", format_func=lambda i:
                              f"{DOCUMENTS[files[i]['slot']][0]}, version {files[i]['version']}")
        if st.toggle("Show document", key=f"show_{case['id']}"):
            slot, version = files[chosen]["slot"], files[chosen]["version"]
            data = db.get_file(chosen)
            left, right = st.columns([3, 2])
            with left:
                ui.pages(data)
            with right:
                ui.extracted({slot: case["versions"][version - 1]["docs"][slot]})
                st.download_button("Download PDF", data, f"{case_name(case['id'])}_{slot}.pdf",
                                   "application/pdf", key=f"get_{chosen}")


def role_hints(case, items):
    """Say who can act next, with a one-click demo sign-in."""
    if not items:
        needed, task = FINANCE, "record the callback"
    elif any(r[2] == REVIEWER for r in items):
        needed, task = CHECKER, "review the flagged items"
    else:
        needed, task = REQUESTER, "resubmit the vendor's corrections"
    name = next(n for n, role in USERS.items() if role == needed)
    if user() != name:
        st.button(f"Sign in as {name} ({needed}) to {task}", key=form_key(case, "switch"),
                  icon=":material/switch_account:", on_click=sign_in, args=(name,))


def show_history(case):
    st.subheader("History", anchor=False)
    ui.table(["When", "Who", "Action", "Detail"],
             [(local_time(e["at"]), e["actor"], e["action"], e["detail"])
              for e in db.list_events(case["id"])])
    for v in case["versions"][:-1]:
        with st.expander(f"Version {v['version']}: {v['status']}"):
            ui.action_items(v["results"], {}, closed=True)
            ui.comparison(v["form"], v["docs"])


def fresh_demo():
    st.session_state.demo_run = uuid.uuid4().hex


def delete_all_form():
    """Only for the app's owner. Needs RESET_PIN in the app's secrets."""
    try:
        pin = str(st.secrets["RESET_PIN"])
    except (KeyError, FileNotFoundError):
        st.caption("Deleting cases is off. To allow it, set RESET_PIN in the app's secrets.")
        return
    with st.form("delete_all", clear_on_submit=True, enter_to_submit=False):
        typed = st.text_input("Owner PIN", type="password")
        if st.form_submit_button("Delete every case"):
            if typed != pin:
                st.error("Wrong PIN.")
            else:
                db.reset()
                st.session_state.pop("open_case", None)
                st.success("Every case was deleted.")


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
        role_hints(case, items)
        if any(case["docs"][s].get("needs_person") for s in DOCUMENTS):
            typed_documents_form(case)
        if not items:
            callback_form(case)
        for_reviewer = [r for r in items if r[2] == REVIEWER]
        if for_reviewer:
            resolve_form(case, for_reviewer)
        resubmit_form(case)
        reject_form(case)
    show_case(case["form"], case["docs"], case["results"], case["resolutions"])
    show_documents(case)
    show_message(case["id"], case["form"], case["status"], case["results"], case["resolutions"])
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


PAGES = {"New vendor": (new_vendor_page, ":material/note_add:"),
         "Cases": (cases_page, ":material/folder_open:"),
         "Dashboard": (dashboard_page, ":material/monitoring:")}

st.set_page_config(page_title="VendorFlow", page_icon="🗂️", layout="wide")
ui.html(ui.CSS)
page = st.session_state.setdefault("page", "New vendor")
st.session_state.setdefault("demo_run", uuid.uuid4().hex)
with st.sidebar:
    ui.html('<div class="vf-brand"><span>VF</span>VendorFlow</div>')
    for name, (_, icon) in PAGES.items():
        st.button(name, key=f"nav_{name}", icon=icon, width="stretch", on_click=go_to, args=(name,),
                  type="primary" if name == page else "tertiary")
    st.divider()
    st.selectbox("Signed in as (demo sign-in)", list(USERS), key="user",
                 format_func=lambda n: f"{n}, {USERS[n]}")
    if not db.is_permanent():
        st.warning("Temporary storage: cases are lost when the app restarts.")
    with st.expander("Demo tools"):
        st.button("Start a fresh demo", on_click=fresh_demo, width="stretch",
                  help="Demo vendors start again. Nothing is deleted.")
        st.toggle("Simulate AI outage", key="outage")
        delete_all_form()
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
