"""Extraction and validation rules. No Streamlit code here, so it is easy to test."""
import re
from datetime import datetime, timedelta, timezone

INDIA = timezone(timedelta(hours=5, minutes=30))
VENDOR = "Pending: vendor"
REVIEWER = "Pending: reviewer"
REJECTED = "Rejected"
TOTAL_CHECKS = 23  # what a fully read submission runs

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


OLD_STATE_NAMES = {"ORISSA": "Odisha", "PONDICHERRY": "Puducherry", "UTTARANCHAL": "Uttarakhand"}


INACTIVE_GST = re.compile(r"cancel|suspend|revoked|inactive|surrender", re.I)


def state_matches(code, printed):
    printed = printed.replace("&", " and ")
    for old, new in OLD_STATE_NAMES.items():
        printed = re.sub(old, new, printed, flags=re.I)
    return code in STATES and clean_id(STATES[code]) in clean_id(printed)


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
        "registration_status": value_after(text, "Registration status") or value_after(text, "Status"),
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


def clean_id(value):
    """Capitals and digits only, so spaces and hyphens in an ID don't matter."""
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def normalise_name(name):
    name = re.sub(r"[^a-z0-9 ]", " ", name.lower().replace("&", " and "))
    name = re.sub(r"^m s ", "", name.strip())
    name = re.sub(r"\bpvt\b|\bp(?= +(ltd|limited)\b)", "private", name)
    name = re.sub(r"\bltd\b", "limited", name)
    name = re.sub(r"\bco\b", "company", name)
    return " ".join(name.split())


def parse_date(value):
    """Read a printed date. Numeric dates are day first, as in India."""
    value = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", value or "", flags=re.I)
    value = re.sub(r"^\s*(date|dated)\b\s*:?", "", value, flags=re.I)
    value = " ".join(re.sub(r"[-/.,]", " ", value).split())
    for style in ("%d %B %Y", "%d %b %Y", "%d %m %Y", "%Y %m %d", "%B %d %Y", "%b %d %Y",
                  "%d %b %y", "%d %B %y", "%d %m %y"):
        try:
            return datetime.strptime(value, style).date()
        except ValueError:
            pass
    return None


LABEL_READERS = {"pan": extract_pan_card, "gst": extract_gst,
                 "inc": extract_incorporation, "bank": extract_bank}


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
    today = today or datetime.now(INDIA).date()  # the server runs on UTC
    results = []

    def add(rule, passed, status, ok, bad):
        results.append((rule, passed, status, ok if passed else bad))

    # Rule 13: neither the AI nor the backup could read it. Our problem, not the vendor's.
    unread = {s for s in DOCUMENTS if docs[s].get("needs_person")}
    add("13. AI reading", not unread, REVIEWER, "Every uploaded file was processed",
        "AI was unavailable, so a person must read: "
        + ", ".join(DOCUMENTS[s][0] for s in DOCUMENTS if s in unread))

    # Rule 3: a value the AI returned must be printed in the PDF. Scans have no text to check.
    doubts = []
    for slot, (label, _, _) in DOCUMENTS.items():
        if docs[slot].get("is_scan"):
            doubts.append(f"{label} is a scan, so its values must be checked by eye")
        elif docs[slot].get("not_found_in_pdf"):
            names = ", ".join(f.replace("_", " ") for f in docs[slot]["not_found_in_pdf"])
            doubts.append(f"{label}: the AI's {names} is not in the PDF text")
    add("3. Extraction confidence", not doubts, REVIEWER,
        "No extracted value needs checking by eye", "; ".join(doubts))

    # Rule 2: right document in each slot. A wrong document is not used any further.
    good, wrong = {}, []
    for slot, (label, expected, _) in DOCUMENTS.items():
        if slot in unread:
            good[slot] = {}
        elif expected in (docs[slot]["document_type"] or "").lower():
            good[slot] = docs[slot]
        else:
            good[slot] = {}
            wrong.append(label)
    add("2. Document type", not wrong, VENDOR, "Every document that was read is the right type",
        "Please upload the correct file for: " + ", ".join(wrong))

    # Rule 1: every form and document field present
    missing = [f"{name} (form)" for key, name in FORM_FIELDS.items() if not form.get(key)]
    for slot, (label, _, fields) in DOCUMENTS.items():
        if label not in wrong and slot not in unread:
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
        printed = good["bank"]["letter_date"]
        age = (today - written).days if written else None
        if not written:
            problem = f"We couldn't read the date '{printed}' on the bank letter"
        elif age < 0:
            problem = f"The bank letter is dated {printed}, which is in the future"
        else:
            problem = (f"The bank letter is dated {printed}. Please send one from the last "
                       f"{BANK_LETTER_MAX_DAYS} days")
        add("5. Bank letter date", bool(written) and 0 <= age <= BANK_LETTER_MAX_DAYS,
            VENDOR if written else REVIEWER,
            f"Dated {printed}, within {BANK_LETTER_MAX_DAYS} days", problem)

    # Rule 6: form against documents
    for key, slot in (("pan", "pan"), ("gstin", "gst"), ("account_number", "bank"), ("ifsc", "bank")):
        typed, printed = form.get(key), good[slot].get(key)
        if typed and printed:
            label = DOCUMENTS[slot][0]
            add(f"6. {FORM_FIELDS[key]}: form vs document", typed == printed, REVIEWER,
                f"Form matches the {label}", f"Form says {typed}, {label} says {printed}")

    # Rule 7: GSTIN against PAN and state
    if gstin_valid and pan:
        add("7. GSTIN and PAN", gstin[2:12] == pan, REVIEWER,
            "The PAN inside the GSTIN matches the submitted PAN",
            f"The GSTIN belongs to PAN {gstin[2:12]}, but the submitted PAN is {pan}")
    if gstin_valid and good["gst"].get("state"):
        state = good["gst"]["state"]
        expected = STATES.get(gstin[:2], "an unknown state")
        status = good["gst"].get("registration_status") or ""
        inactive = bool(INACTIVE_GST.search(status))
        add("7. GSTIN state and status", state_matches(gstin[:2], state) and not inactive, REVIEWER,
            f"State code {gstin[:2]} matches {state}, and the certificate isn't marked as cancelled",
            f"{GST_MARKED} '{status}'" if inactive else
            f"State code {gstin[:2]} means {expected}, but the certificate says {state}")

    # Rule 8: legal names (trade name is deliberately not compared)
    if form.get("legal_name"):
        target = normalise_name(form["legal_name"])
        different = [f"{DOCUMENTS[s][0]} says '{d['legal_name']}'" for s, d in good.items()
                     if d.get("legal_name") and (not target or normalise_name(d["legal_name"]) != target)]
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
            add("16. Incorporation year", bool(incorporated) and incorporated <= today
                and int(cin[8:12]) == incorporated.year,
                REVIEWER, f"The CIN year {cin[8:12]} matches the certificate",
                f"The CIN says {cin[8:12]}, but the certificate is dated "
                f"{good['inc']['incorporation_date']}")

    results.sort(key=lambda r: int(r[0].split(".")[0]))
    return results


# Simulated vendor master: vendors approved before this app existed.
EXISTING_VENDORS = [
    {"ref": "existing vendor V-001", "legal_name": "Bluepeak Supplies Private Limited",
     "pan": "AAACB5678K", "gstin": "29AAACB5678K1Z6", "account_number": "000555501234"},
]


def check_duplicates(form, approved, rejected=(), open_cases=(), failed_callbacks=()):
    """Rules 9 to 12, 14 and 15: this vendor against other vendors and its own past callbacks.

    approved, rejected and open_cases are lists shaped like EXISTING_VENDORS. Rejected ones also
    have a category and why. failed_callbacks lists the bank details that failed a phone check.
    """
    pan, gstin, account = form.get("pan"), form.get("gstin"), form.get("account_number")

    def same_account(v):  # some systems drop leading zeros
        return bool(account) and v["account_number"].lstrip("0") == account.lstrip("0")

    def names(vendors):
        return ", ".join(f"{v['legal_name']} ({v['ref']})" for v in vendors)

    # The same company may use one account for several branches, so PAN must differ.
    shared = [v for v in approved if same_account(v) and v["pan"] != pan]
    same_gstin = [v for v in approved if gstin and v["gstin"] == gstin]
    same_pan = [v for v in approved if pan and v["pan"] == pan and v["gstin"] != gstin]

    # Rule 10: only an exact duplicate is rejected without a person.
    exact = [v for v in same_gstin if v["pan"] == pan and same_account(v)]
    other_bank = [v for v in same_gstin if v["pan"] == pan and not same_account(v)]
    if exact:
        owner, problem = REJECTED, f"This vendor is already approved: {names(exact)}"
    elif other_bank:
        owner, problem = REVIEWER, (
            f"URGENT: {names(other_bank)} is already approved with a different bank account. "
            "This may be an attempt to redirect payments")
    else:
        owner, problem = REVIEWER, (f"This GSTIN belongs to {names(same_gstin)}. "
                                    "Check for a typing mistake")

    # Rule 12: a rejected vendor trying again. Rejected duplicates are not a warning sign.
    past = [v for v in rejected if v["category"] != "Duplicate" and (
        same_account(v) or (pan and v["pan"] == pan) or (gstin and v["gstin"] == gstin))]
    urgent = any(v["category"] == "Fraud concern" or same_account(v) for v in past)
    past_text = "; ".join(f"{v['ref']}, {v['category']}: {v['why']}" for v in past)

    # Rule 14: bank details that already failed a phone check.
    tried = {(f["account_number"].lstrip("0"), f["ifsc"]) for f in failed_callbacks}
    repeated = ((account or "").lstrip("0"), form.get("ifsc")) in tried
    callback_text = BLOCKED_CALLBACK if repeated else (
        "URGENT: the bank details changed after a failed callback. Find out why")

    open_shared = [v for v in open_cases if same_account(v) and v["pan"] != pan]
    return [
        ("9. Shared bank account", not shared, REVIEWER,
         f"URGENT: this account already belongs to {names(shared)}" if shared
         else "No other approved vendor uses this account"),
        ("10. Duplicate vendor", not same_gstin, owner,
         problem if same_gstin else "This GSTIN is not registered yet"),
        ("11. Same PAN, new GSTIN", not same_pan, REVIEWER,
         f"Possible branch of {names(same_pan)}" if same_pan
         else "No other approved vendor has this PAN"),
        ("12. Previous rejection", not past, REVIEWER,
         f"{'URGENT: m' if urgent else 'M'}atches a rejected case. {past_text}" if past
         else "No rejected case has these details"),
        ("14. Earlier callback", not tried, REVIEWER,
         callback_text if tried else "No failed callback on this case"),
        ("15. Other open cases", not open_shared, REVIEWER,
         f"URGENT: another open case uses this account: {names(open_shared)}" if open_shared
         else "No other open case uses this account"),
    ]


GST_MARKED = "URGENT: the GST certificate is marked"
BLOCKED_CALLBACK = ("URGENT: these bank details already failed a callback. Get corrected details "
                    "or reject the vendor")


def rule_number(rule):
    return int(rule.split(".")[0])


def can_accept(result):
    """Can a reviewer accept this item with a note? Some problems must be fixed, not explained."""
    return (rule_number(result[0]) not in (6, 10, 13) and result[3] != BLOCKED_CALLBACK
            and not result[3].startswith(GST_MARKED))


def vendor_wording(result):
    """What to ask the vendor for, or None if the item is internal. Never mentions suspicion."""
    rule, number = result[0], rule_number(result[0])
    if number == 6:
        field = rule.split(". ", 1)[1].split(":")[0]
        field = "account number" if field == "Account number" else field
        document = {"PAN": "PAN card", "GSTIN": "GST certificate"}.get(field, "bank letter")
        return (f"The {field} on your form doesn't match your {document}. Please confirm the "
                "correct one and send a matching document")
    if result[3].startswith(GST_MARKED):
        return ("Your GST certificate shows that the registration isn't active. Please send a current "
                "certificate for an active registration")
    if number == 10 and not result[3].startswith("URGENT"):
        return "Please check the GSTIN on your form and send a matching GST certificate"
    return {
        3: "Please send clear, original PDFs instead of scans or photos",
        5: "Please send a bank letter with a clearly printed date",
        7: "Your GSTIN doesn't match your PAN or state. Please check them and send matching documents",
        8: "The legal name isn't the same on your form and documents. Please correct the form or "
           "send matching documents",
        16: "The CIN and date on your incorporation certificate don't agree. Please send a correct copy",
    }.get(number)


def open_items(results, resolutions):
    """Failed checks that are not accepted. Items passed to the vendor are owned by the vendor."""
    items = []
    for r in results:
        decision = resolutions.get(r[0])
        if r[1] or (decision and not decision.get("ask_vendor")):
            continue
        items.append([r[0], False, VENDOR, vendor_wording(r)] if decision else r)
    return items


def count_checks(results):
    """Such as '22 of 23 checks passed', plus any that could not run."""
    text = f"{sum(bool(r[1]) for r in results)} of {TOTAL_CHECKS} checks passed"
    skipped = TOTAL_CHECKS - len(results)
    return f"{text}, {skipped} could not run" if skipped > 0 else text


def overall_status(results, resolutions=None, callback_confirmed=False):
    """Most severe open item wins. The bank callback is a final gate, not a normal rule."""
    items = open_items(results, resolutions or {})
    failed = {item[2] for item in items}
    if REJECTED in failed:
        return REJECTED, next(r[3] for r in items if r[2] == REJECTED)
    if REVIEWER in failed:
        urgent = [r[3] for r in items if r[3].startswith("URGENT")]
        return REVIEWER, urgent[0] if urgent else "A reviewer needs to resolve the items below."
    if VENDOR in failed:
        return VENDOR, "The vendor needs to correct the items below."
    if len(results) < TOTAL_CHECKS:  # never approve on checks that did not run
        return REVIEWER, "Some checks could not run. Resubmit the case to run them all."
    if not callback_confirmed:
        return REVIEWER, "All checks passed or resolved. Waiting for the bank callback."
    return "Approved", "All checks passed or resolved, and the bank callback is confirmed."


def vendor_message(case_ref, form, status, results, resolutions):
    """Draft a message to the vendor. Internal findings are never included."""
    lines = [f"To: {form.get('email') or 'no email given'}",
             f"Subject: Your vendor application {case_ref}", "",
             f"Hello {form.get('legal_name') or 'there'},", ""]
    fixes = [r[3] for r in open_items(results, resolutions) if r[2] == VENDOR]
    if status == "Approved":
        lines.append("Your application is approved. No further action is needed.")
    elif status == REJECTED:
        lines.append("We can't proceed with this application. Please contact our procurement team "
                     "if you have questions.")
    elif fixes:
        lines += ["Thank you for your application. Before we can continue, please correct "
                  "everything on this list and send it together:", ""]
        lines += [f"{n}. {fix}" for n, fix in enumerate(fixes, 1)]
        lines += ["", "We will check your application again once we receive these."]
    else:
        lines.append("Thank you for your application. We are reviewing it and will contact you "
                     "if we need anything else.")
    return "\n".join(lines + ["", "Regards,", "Procurement team"])
