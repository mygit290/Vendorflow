import pymupdf
import streamlit as st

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


st.title("VendorFlow")
st.caption("AI-Powered Vendor Onboarding")
st.button("Fill sample vendor details", on_click=fill_sample)

with st.form("submission"):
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

if submitted:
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
        run.update(label="Run complete", state="complete", expanded=False)

    st.subheader("Result")
    (st.success if status == "Approved" else st.warning)(f"**{status}.** {reason}")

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
