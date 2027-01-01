"""One-click demo vendors. All companies and identifiers are fictional."""
from pathlib import Path

ROOT = Path(__file__).parent


def _scenario(title, about, slug, name, pan, gstin, account, ifsc, bank="bank"):
    return {"title": title, "about": about,
            "form": {"legal_name": name, "pan": pan, "gstin": gstin, "account_number": account,
                     "ifsc": ifsc, "email": f"accounts@{slug}.example"},
            "files": {"pan": f"{slug}_pan.pdf", "gst": f"{slug}_gst.pdf",
                      "inc": f"{slug}_incorporation.pdf", "bank": f"{slug}_{bank}.pdf"}}


SCENARIOS = [
    _scenario("Asterbyte Systems", "Every document matches the form and each other.",
              "asterbyte", "Asterbyte Systems Pvt Ltd", "AAACA1234F", "29AAACA1234F1Z6",
              "000123454567", "ABCD0123456"),
    _scenario("Bridgewell Logistics", "The GSTIN is valid, but belongs to another PAN.",
              "bridgewell", "Bridgewell Logistics Pvt Ltd", "AAACB2468L", "27AAACB9753M1Z6",
              "000246813579", "ABCD0246810"),
    _scenario("Cedarline Foods", "The bank letter is out of date.",
              "cedarline", "Cedarline Foods Pvt Ltd", "AAACC1357N", "33AAACC1357N1ZQ",
              "000135792468", "ABCD0135790", bank="bank_old"),
    _scenario("Dunmore Office Supplies", "Another vendor already uses this bank account.",
              "dunmore", "Dunmore Office Supplies Pvt Ltd", "AAACD8642P", "07AAACD8642P1Z6",
              "000555501234", "ABCD0864200"),
]


def load_files(scenario):
    """Return the PDF bytes for each slot. Raises FileNotFoundError if one is missing."""
    data = {}
    for slot, name in scenario["files"].items():
        path = next(ROOT.rglob(name), None)
        if path is None:
            raise FileNotFoundError(name)
        data[slot] = path.read_bytes()
    return data
