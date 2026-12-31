"""Extraction and validation rules. No Streamlit code here, so it is easy to test."""
import re

VENDOR = "Pending: vendor"
REVIEWER = "Pending: reviewer"

STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan",
    "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh",
    "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura",
    "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand",
    "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala",
    "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman and Nicobar Islands",
    "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
}


def value_after(text, label):
    """Return the line that follows a label line, or None."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    for i, line in enumerate(lines[:-1]):
        if line.lower() == label.lower():
            return lines[i + 1]
    return None


def extract_pan_card(text):
    return {
        "document_type": value_after(text, "Document type"),
        "legal_name": value_after(text, "Name"),
        "pan": value_after(text, "PAN"),
    }


def extract_gst(text):
    return {
        "document_type": value_after(text, "Document type"),
        "legal_name": value_after(text, "Legal name"),
        "trade_name": value_after(text, "Trade name"),
        "gstin": value_after(text, "GSTIN"),
        "state": value_after(text, "State"),
    }


def gstin_check_digit(first_14):
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    total = 0
    for i, c in enumerate(first_14):
        product = chars.index(c) * (1 + i % 2)
        total += product // 36 + product % 36
    return chars[(36 - total % 36) % 36]


def normalise_name(name):
    name = re.sub(r"[^a-z0-9 ]", " ", name.lower())
    name = re.sub(r"\bpvt\b", "private", name)
    name = re.sub(r"\bltd\b", "limited", name)
    return " ".join(name.split())


def run_checks(pan_doc, gst_doc):
    """Return a list of (rule, passed, status_if_failed, message)."""
    results = []

    def add(rule, passed, status, ok, bad):
        results.append((rule, passed, status, ok if passed else bad))

    # Rule 2: right document in each slot
    pan_ok = "permanent account number" in (pan_doc["document_type"] or "").lower()
    gst_ok = "gst" in (gst_doc["document_type"] or "").lower()
    add("2. Document type", pan_ok and gst_ok, VENDOR, "Both documents are the right type",
        "Please re-upload: " + ", ".join(
            n for n, ok in (("PAN card", pan_ok), ("GST certificate", gst_ok)) if not ok))
    if not (pan_ok and gst_ok):
        return results

    # Rule 1: every field present
    missing = [f"PAN card {k}" for k in ("legal_name", "pan") if not pan_doc[k]]
    missing += [f"GST {k}" for k in ("legal_name", "gstin", "state") if not gst_doc[k]]
    add("1. Completeness", not missing, VENDOR, "All fields found",
        "Could not find: " + ", ".join(missing))
    if missing:
        return results

    # Rule 4: formats (assumes the vendor is a company)
    pan, gstin = pan_doc["pan"], gst_doc["gstin"]
    pan_valid = bool(re.fullmatch(r"[A-Z]{3}C[A-Z][0-9]{4}[A-Z]", pan))
    add("4. PAN format", pan_valid, VENDOR, f"{pan} is a valid company PAN format",
        f"{pan} is not a valid company PAN (the 4th character must be C)")
    gstin_valid = bool(re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]", gstin)
                       ) and gstin_check_digit(gstin[:14]) == gstin[14]
    add("4. GSTIN format", gstin_valid, VENDOR, f"{gstin} has a valid format and check digit",
        f"{gstin} has an invalid format or check digit")

    # Rule 7: GSTIN against PAN and state
    if gstin_valid:
        add("7. GSTIN contains PAN", gstin[2:12] == pan, REVIEWER,
            "The PAN inside the GSTIN matches the PAN card",
            f"The GSTIN belongs to PAN {gstin[2:12]}, but the PAN card says {pan}")
        expected = STATES.get(gstin[:2], "unknown state")
        add("7. GSTIN state", expected.lower() == gst_doc["state"].lower(), REVIEWER,
            f"State code {gstin[:2]} matches {gst_doc['state']}",
            f"State code {gstin[:2]} means {expected}, but the certificate says {gst_doc['state']}")

    # Rule 8: legal names (trade name is deliberately not compared)
    a, b = pan_doc["legal_name"], gst_doc["legal_name"]
    add("8. Legal name match", normalise_name(a) == normalise_name(b), REVIEWER,
        "Legal names match", f"PAN card says '{a}', GST certificate says '{b}'")
    return results


def overall_status(results):
    failed = {status for _, passed, status, _ in results if not passed}
    if REVIEWER in failed:
        return REVIEWER
    if VENDOR in failed:
        return VENDOR
    return "Checks passed so far"
