import streamlit as st
import pymupdf

st.title("VendorFlow")
st.subheader("AI-Powered Vendor Onboarding")

file = st.file_uploader(
    "Upload a vendor document",
    type=["pdf"]
)

if file:
    doc = pymupdf.open(
        stream=file.read(),
        filetype="pdf"
    )

    text = "\n".join(
        page.get_text() for page in doc
    )

    st.subheader("Extracted Document Text")
    st.text(text if text.strip() else "No selectable text found.")
