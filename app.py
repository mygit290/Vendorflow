import streamlit as st
import pymupdf

st.title("VendorFlow")
st.subheader("AI-Powered Vendor Onboarding")

file = st.file_uploader(
    "Upload a vendor document",
    type=["pdf"]
)

import re

def extract_pan_card(text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]

    name = next(
        (lines[i + 1] for i, l in enumerate(lines[:-1])
         if l.lower() == "name"),
        None
    )

    pan = re.search(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b", text)

    return {
        "legal_name": name,
        "pan": pan.group() if pan else None
    }


if file:
    doc = pymupdf.open(
        stream=file.read(),
        filetype="pdf"
    )

    text = "\n".join(
        page.get_text() for page in doc
    )

    fields = extract_pan_card(text)

    st.subheader("Extracted Information")
    st.json(fields)

    if not fields["pan"] or not fields["legal_name"]:
        st.warning(
            "Pending: vendor. Name or PAN could not be read."
        )

    elif fields["pan"][3] != "C":
        st.warning(
            "Pending: vendor. A company PAN must have "
            "C as its 4th character."
        )

    else:
        st.success("PAN format check passed")

    with st.expander("Raw extracted text"):
        st.text(text)
