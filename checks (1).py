"""Extraction and validation rules. No Streamlit code here, so it is easy to test."""
import re
from datetime import date, datetime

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


def extract_incorporation(text):
    return {
        "document_type": value_after(text, "Document type"),
        "legal_name": value_after(text, "Company name"),
        "cin": value_after(text, "CIN"),
        "incorporation_date": value_after(text, "Date of incorporation"),
    }


def extract_bank(text):
    return {
        "document_type": value_after(text, "Document type"),
        "legal_name": value_after(text, "Account holder"),
        "account_number": value_after(text, "Account number"),
        "ifsc": value_after(text, "IFSC"),
        "letter_date": value_after(text, "Letter date"),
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


def parse_date(value):
    try:
        return datetime.strptime(value or "", "%d %B %Y").date()
    except ValueError:
        return None


# slot: (label, words expected in the document type, required fields)
DOCUMENTS = {
    "pan": ("PAN card", "permanent account number", ["legal_name", "pan"]),
    "gst": ("GST certificate", "gst", ["legal_name", "gstin", "state"]),
    "inc": ("Incorporation certificate", "incorporation",
            ["legal_name", "cin", "incorporation_date"]),
    "bank": ("Bank letter", "bank", ["legal_name", "account_number", "ifsc", "letter_date"]),
}
FORM_FIELDS = {"legal_name": "Legal name", "pan": "PAN", "gstin": "GSTIN",
               "account_number": "Account number", "ifsc": "IFSC", "email": "Contact email"}
BANK_LETTER_MAX_DAYS = 90


def run_checks(form, docs, today=None):
    """Return a list of (rule, passed, status_if_failed, message).

    form is a dict of FORM_FIELDS. docs maps each DOCUMENTS slot to its extracted fields.
    Assumes the vendor is a company. A rule is skipped if the values it needs are missing,
    because rule 1 or 2 has already failed in that case.
    """
    today = today or date.today()
    results = []

    def add(rule, passed, status, ok, bad):
        results.append((rule, passed, status, ok if passed else bad))

    # Rule 2: right document in each slot. A wrong document is not used any further.
    good, wrong = {}, []
    for slot, (label, expected, _) in DOCUMENTS.items():
        if expected in (docs[slot]["document_type"] or "").lower():
            good[slot] = docs[slot]
        else:
            good[slot] = {}
            wrong.append(label)
    add("2. Document type", not wrong, VENDOR, "All four documents are the right type",
        "Please upload the correct file for: " + ", ".join(wrong))

    # Rule 1: every form and document field present
    missing = [f"{name} (form)" for key, name in FORM_FIELDS.items() if not form.get(key)]
    for slot, (label, _, fields) in DOCUMENTS.items():
        if label not in wrong:
            missing += [f"{f.replace('_', ' ')} ({label})" for f in fields if not good[slot].get(f)]
    add("1. Completeness", not missing, VENDOR, "All fields found",
        "Missing: " + ", ".join(missing))

    pan, gstin = form.get("pan"), form.get("gstin")
    ifsc, cin = form.get("ifsc"), good["inc"].get("cin")

    # Rule 4: formats
    gstin_valid = False
    if pan:
        add("4. PAN format", bool(re.fullmatch(r"[A-Z]{3}C[A-Z][0-9]{4}[A-Z]", pan)), VENDOR,
            f"{pan} is a valid company PAN format",
            f"{pan} is not a valid company PAN (the 4th character must be C)")
    if gstin:
        gstin_valid = bool(
            re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]", gstin)
        ) and gstin_check_digit(gstin[:14]) == gstin[14]
        add("4. GSTIN format", gstin_valid, VENDOR,
            f"{gstin} has a valid format and check digit",
            f"{gstin} has an invalid format or check digit")
    if ifsc:
        add("4. IFSC format", bool(re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc)), VENDOR,
            f"{ifsc} has a valid format", f"{ifsc} is not a valid IFSC")

    # Rule 5: bank letter is recent
    if good["bank"].get("letter_date"):
        written = parse_date(good["bank"]["letter_date"])
        age = (today - written).days if written else None
        add("5. Bank letter date", age is not None and 0 <= age <= BANK_LETTER_MAX_DAYS, VENDOR,
            f"Dated {good['bank']['letter_date']}, within {BANK_LETTER_MAX_DAYS} days",
            f"Dated {good['bank']['letter_date']}. We need a letter from the last "
            f"{BANK_LETTER_MAX_DAYS} days")

    # Rule 6: form against documents
    for key, slot in (("pan", "pan"), ("gstin", "gst"), ("account_number", "bank"), ("ifsc", "bank")):
        typed, printed = form.get(key), good[slot].get(key)
        if typed and printed:
            label = DOCUMENTS[slot][0]
            add(f"6. {FORM_FIELDS[key]}: form vs document", typed == printed, REVIEWER,
                f"Form matches the {label}", f"Form says {typed}, {label} says {printed}")

    # Rule 7: GSTIN against PAN and state
    if gstin_valid and pan:
        add("7. GSTIN contains PAN", gstin[2:12] == pan, REVIEWER,
            "The PAN inside the GSTIN matches the submitted PAN",
            f"The GSTIN belongs to PAN {gstin[2:12]}, but the submitted PAN is {pan}")
    if gstin_valid and good["gst"].get("state"):
        state = good["gst"]["state"]
        expected = STATES.get(gstin[:2], "an unknown state")
        add("7. GSTIN state", expected.lower() == state.lower(), REVIEWER,
            f"State code {gstin[:2]} matches {state}",
            f"State code {gstin[:2]} means {expected}, but the certificate says {state}")

    # Rule 8: legal names (trade name is deliberately not compared)
    if form.get("legal_name"):
        target = normalise_name(form["legal_name"])
        different = [f"{DOCUMENTS[s][0]} says '{d['legal_name']}'" for s, d in good.items()
                     if d.get("legal_name") and normalise_name(d["legal_name"]) != target]
        add("8. Legal name match", not different, REVIEWER,
            "The legal name matches on every document that was read",
            f"Form says '{form['legal_name']}', but " + "; ".join(different))

    # Rules 4 and 16: CIN format, and its year against the certificate date
    if cin:
        cin_valid = bool(re.fullmatch(r"[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}", cin))
        add("4. CIN format", cin_valid, VENDOR, f"{cin} has a valid format",
            f"{cin} is not a valid CIN")
        incorporated = parse_date(good["inc"].get("incorporation_date"))
        if cin_valid and good["inc"].get("incorporation_date"):
            add("16. Incorporation year", bool(incorporated) and int(cin[8:12]) == incorporated.year,
                REVIEWER, f"The CIN year {cin[8:12]} matches the certificate",
                f"The CIN says {cin[8:12]}, but the certificate is dated "
                f"{good['inc']['incorporation_date']}")

    results.sort(key=lambda r: int(r[0].split(".")[0]))
    return results


def overall_status(results, callback_confirmed=False):
    """Most severe failure wins. The bank callback is a final gate, not a normal rule."""
    failed = {status for _, passed, status, _ in results if not passed}
    if REVIEWER in failed:
        return REVIEWER, "A reviewer needs to resolve the items below."
    if VENDOR in failed:
        return VENDOR, "The vendor needs to correct the items below."
    if not callback_confirmed:
        return REVIEWER, "All document checks passed. Waiting for the bank callback."
    return "Approved", "All checks passed and the bank callback is confirmed."
