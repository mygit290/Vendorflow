import pymupdf
import streamlit as st

from checks import extract_gst, extract_pan_card, overall_status, run_checks

st.title("VendorFlow")
st.caption("AI-Powered Vendor Onboarding")


def read_pdf(file):
    with pymupdf.open(stream=file.getvalue(), filetype="pdf") as doc:
        return "\n".join(page.get_text() for page in doc)


left, right = st.columns(2)
pan_file = left.file_uploader("PAN card", type="pdf")
gst_file = right.file_uploader("GST certificate", type="pdf")

if pan_file and gst_file:
    pan_doc = extract_pan_card(read_pdf(pan_file))
    gst_doc = extract_gst(read_pdf(gst_file))
    left.json(pan_doc)
    right.json(gst_doc)

    results = run_checks(pan_doc, gst_doc)
    status = overall_status(results)

    st.subheader("Result")
    if status.startswith("Pending"):
        st.warning(status)
    else:
        st.success(status)

    for rule, passed, _, message in results:
        st.write("✅" if passed else "❌", f"**{rule}:** {message}")
else:
    st.info("Upload both documents to run the checks.")
