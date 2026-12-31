from datetime import datetime, timedelta, timezone

import pymupdf
import streamlit as st

import db
from checks import (DOCUMENTS, FORM_FIELDS, REVIEWER, VENDOR, extract_bank, extract_gst,
                    extract_incorporation, extract_pan_card, overall_status, run_checks)

EXTRACTORS = {"pan": extract_pan_card, "gst": extract_gst,
              "inc": extract_incorporation, "bank": extract_bank}
SAMPLE = {"legal_name": "Asterbyte Systems Pvt Ltd", "pan": "AAACA1234F",
          "gstin": "29AAACA1234F1Z6", "account_number": "000123454567",
          "ifsc": "ABCD0123456", "email": "accounts@asterbyte.example"}


def read_pdf(file):
    """Return the PDF's text, or empty text if the file cannot be opened."""
    try:
        with pymupdf.open(stream=file.getvalue(), filetype="pdf") as doc:
            return "\n".join(page.get_text() for page in doc)
    except Exception:
        return ""


def fill_sample():
    for key, value in SAMPLE.items():
        st.session_state[key] = value


def case_name(case_id):
    return f"VF-{case_id:04d}"


def local_time(iso):
    india = timezone(timedelta(hours=5, minutes=30))
    return datetime.fromisoformat(iso).astimezone(india).strftime("%d %b %Y, %H:%M")


def show_checks(results, docs):
    for owner, heading in ((VENDOR, "Vendor needs to fix"), (REVIEWER, "Reviewer needs to check")):
        items = [r for r in results if not r[1] and r[2] == owner]
        if items:
            st.markdown(f"**{heading}**")
            for rule, _, _, message in items:
                st.write("❌", f"**{rule}:** {message}")
    with st.expander("All checks"):
        for rule, passed, _, message in results:
            st.write("✅" if passed else "❌", f"**{rule}:** {message}")
    with st.expander("Extracted fields"):
        for slot, fields in docs.items():
            st.write(DOCUMENTS[slot][0])
            st.json(fields)


def new_vendor_page():
    st.button("Fill sample vendor details", on_click=fill_sample)

    with st.form("submission"):
        submitted_by = st.text_input("Submitted by (your name)", key="submitted_by").strip()
        st.subheader("Vendor details")
        columns = st.columns(2)
        form = {}
        for i, (key, label) in enumerate(FORM_FIELDS.items()):
            form[key] = columns[i % 2].text_input(label, key=key).strip()
        st.subheader("Documents")
        columns = st.columns(2)
        files = {}
        for i, (slot, (label, _, _)) in enumerate(DOCUMENTS.items()):
            files[slot] = columns[i % 2].file_uploader(label, type="pdf", key=f"file_{slot}")
        submitted = st.form_submit_button("Submit vendor", type="primary")

    if submitted and not submitted_by:
        st.error("Enter your name in 'Submitted by'.")
    elif submitted:
        for key in ("pan", "gstin", "ifsc"):
            form[key] = form[key].upper()

        with st.status("Running checks", expanded=True) as run:
            st.write("Reading documents")
            texts = {slot: read_pdf(f) if f else "" for slot, f in files.items()}
            st.write("Extracting fields")
            docs = {slot: EXTRACTORS[slot](text) for slot, text in texts.items()}
            st.write("Comparing the form and documents")
            results = run_checks(form, docs)
            st.write("Deciding the status")
            status, reason = overall_status(results)
            st.write("Saving the case")
            case_id = db.create_case(submitted_by, form, docs, results, status, reason)
            run.update(label="Run complete", state="complete", expanded=False)

        st.subheader(f"Result for {case_name(case_id)}")
        (st.success if status == "Approved" else st.warning)(f"**{status}.** {reason}")

        show_checks(results, docs)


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
    if not (reviewer and source and outcome):
        st.error("Fill in all three fields.")
    elif reviewer.lower() == case["submitted_by"].lower():
        st.error("The person who submitted this vendor cannot confirm its bank details.")
    elif db.get_case(case["id"])["status"] != case["status"]:
        st.error("This case has changed. Refresh the page.")
    else:
        if outcome == "Details confirmed":
            status, reason = overall_status(case["results"], callback_confirmed=True)
        elif outcome == "Could not reach":
            status, reason = REVIEWER, "The bank callback was not answered. Try again."
        else:
            status, reason = REVIEWER, "URGENT: bank details did not match on the callback."
        db.add_event(case["id"], reviewer, f"Callback: {outcome}", f"Number from: {source}")
        db.set_status(case["id"], status, reason)
        st.rerun()


def reject_form(case):
    with st.expander("Reject this vendor"), st.form("reject"):
        reviewer = st.text_input("Reviewer name").strip()
        why = st.text_input("Reason").strip()
        saved = st.form_submit_button("Reject")
    if not saved:
        return
    if not (reviewer and why):
        st.error("Enter your name and a reason.")
    elif reviewer.lower() == case["submitted_by"].lower():
        st.error("The person who submitted this vendor cannot decide on it.")
    else:
        db.add_event(case["id"], reviewer, "Rejected", why)
        db.set_status(case["id"], "Rejected", why)
        st.rerun()


def cases_page():
    cases = db.list_cases()
    if not cases:
        st.info("No cases yet. Submit a vendor first.")
        return
    cases.reverse()
    for column, status in zip(st.columns(4), ("Approved", VENDOR, REVIEWER, "Rejected")):
        column.metric(status, sum(c["status"] == status for c in cases))
    st.dataframe([{"Case": case_name(c["id"]), "Vendor": c["legal_name"], "Status": c["status"],
                   "Reason": c["reason"], "Submitted": local_time(c["created_at"])} for c in cases],
                 hide_index=True)

    by_id = {c["id"]: c for c in cases}
    case = by_id[st.selectbox("Open a case", list(by_id), key="open_case",
                              format_func=lambda i: f"{case_name(i)}: {by_id[i]['legal_name']}")]
    show = {"Approved": st.success, "Rejected": st.error}.get(case["status"], st.warning)
    show(f"**{case['status']}.** {case['reason']}")

    if case["status"] not in ("Approved", "Rejected"):
        if all(passed for _, passed, _, _ in case["results"]):
            callback_form(case)
        reject_form(case)
    show_checks(case["results"], case["docs"])

    st.subheader("History")
    for e in db.list_events(case["id"]):
        st.write(f"{local_time(e['at'])}: **{e['action']}** by {e['actor']}. {e['detail']}")


st.title("VendorFlow")
st.caption("AI-Powered Vendor Onboarding")
page = st.sidebar.radio("Page", ["New vendor", "Cases"])
if not db.is_permanent():
    st.sidebar.warning("Temporary storage: cases are lost when the app restarts.")
if page == "New vendor":
    new_vendor_page()
else:
    cases_page()
