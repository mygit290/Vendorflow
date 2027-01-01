"""One-click demo vendors. All companies and identifiers are fictional."""
from datetime import datetime, timedelta
from pathlib import Path

import pymupdf

from checks import INDIA

ROOT = Path(__file__).parent


def _scenario(title, about, slug, name, pan, gstin, account, ifsc, letter_age=5):
    return {"title": title, "about": about, "letter_age": letter_age,
            "form": {"legal_name": name, "pan": pan, "gstin": gstin, "account_number": account,
                     "ifsc": ifsc, "email": f"accounts@{slug}.example"},
            "files": {"pan": f"{slug}_pan.pdf", "gst": f"{slug}_gst.pdf",
                      "inc": f"{slug}_incorporation.pdf"}}


SCENARIOS = [
    _scenario("Asterbyte Systems", "Every document matches the form and each other.",
              "asterbyte", "Asterbyte Systems Pvt Ltd", "AAACA1234F", "29AAACA1234F1Z6",
              "000123454567", "ABCD0123456"),
    _scenario("Bridgewell Logistics", "The GSTIN is valid, but belongs to another PAN.",
              "bridgewell", "Bridgewell Logistics Pvt Ltd", "AAACB2468L", "27AAACB9753M1Z6",
              "000246813579", "ABCD0246810"),
    _scenario("Cedarline Foods", "The bank letter is out of date.",
              "cedarline", "Cedarline Foods Pvt Ltd", "AAACC1357N", "33AAACC1357N1ZQ",
              "000135792468", "ABCD0135790", letter_age=200),
    _scenario("Dunmore Office Supplies", "Another vendor already uses this bank account.",
              "dunmore", "Dunmore Office Supplies Pvt Ltd", "AAACD8642P", "07AAACD8642P1Z6",
              "000555501234", "ABCD0864200"),
]


def bank_letter(form, days_old):
    """Make a sample bank letter, so the demos never go out of date."""
    written = datetime.now(INDIA).date() - timedelta(days=days_old)
    rows = [("Document type", "Bank Confirmation Letter"), ("Bank name", "Sample Bank"),
            ("Account holder", form["legal_name"].replace("Pvt Ltd", "Private Limited")),
            ("Account number", form["account_number"]), ("IFSC", form["ifsc"]),
            ("Letter date", f"{written.day} {written:%B %Y}")]
    with pymupdf.open() as doc:
        page = doc.new_page(width=595, height=842)
        page.insert_text((140, 36), "SAMPLE - NOT VALID - Fictional data for software testing",
                         fontname="hebo", fontsize=10, color=(.7, .1, .1))
        page.insert_text((56, 90), "Bank Confirmation Letter - Sample", fontname="hebo", fontsize=20)
        for i, (label, value) in enumerate(rows):
            page.insert_text((56, 130 + 46 * i), label, fontname="helv", fontsize=9, color=(.4, .4, .4))
            page.insert_text((56, 147 + 46 * i), value, fontname="helv", fontsize=13)
        return doc.tobytes()


def load_files(scenario):
    """Return the PDF bytes for each slot. Raises FileNotFoundError if one is missing."""
    data = {"bank": bank_letter(scenario["form"], scenario["letter_age"])}
    for slot, name in scenario["files"].items():
        path = next(ROOT.rglob(name), None)
        if path is None:
            raise FileNotFoundError(name)
        data[slot] = path.read_bytes()
    return data
