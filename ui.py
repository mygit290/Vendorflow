"""Visual pieces. Everything shown here is escaped, because it can come from a vendor's PDF."""
from html import escape

import streamlit as st

from checks import DOCUMENTS, REJECTED, REVIEWER, VENDOR, normalise_name, open_items

COLOURS = {"Approved": "#1F7A4D", VENDOR: "#95540A", REVIEWER: "#4B3B8F", REJECTED: "#B3261E"}
CSS = """
<style>
.block-container {max-width: 1080px; padding-top: 3rem}
.vf-status {display: flex; gap: 1.25rem; align-items: center; margin: .5rem 0 1rem; flex-wrap: wrap}
.vf-stamp {border: 3px double currentColor; border-radius: 4px; padding: .35rem .9rem;
  font-size: 1.35rem; font-weight: 700; white-space: nowrap}
.vf-reason {flex: 1 1 18rem; font-size: 1.05rem}
.vf-scroll {overflow-x: auto; margin-bottom: 1rem}
.vf-table {border-collapse: collapse; width: 100%; font-size: .92rem}
.vf-table th {text-align: left; font-weight: 600; padding: .5rem .7rem; border-bottom: 2px solid #1B2A41}
.vf-table td {padding: .55rem .7rem; border-bottom: 1px solid #D5D9E3; vertical-align: top;
  overflow-wrap: anywhere; min-width: 7.5rem}
.vf-table td.bad {background: #FBE9E7; color: #8C1D18; font-weight: 600}
.vf-table td.none {color: #6A7385}
.vf-table small {display: block; font-weight: 400}
.vf-item {border-left: 4px solid; padding: .15rem 0 .15rem .9rem; margin: .6rem 0}
.vf-item b {display: block}
</style>
"""


def html(body):
    st.html(body)


def status(name, reason):
    html(f'<div class="vf-status"><div class="vf-stamp" style="color:{COLOURS[name]}">'
         f'{escape(name)}</div><div class="vf-reason">{escape(reason)}</div></div>')


def comparison(form, docs):
    """The form beside every document, one row per identity field."""
    rows = [("Legal name", "legal_name", ("pan", "gst", "inc", "bank")), ("PAN", "pan", ("pan", "gst")),
            ("GSTIN", "gstin", ("gst",)), ("Account number", "account_number", ("bank",)),
            ("IFSC", "ifsc", ("bank",))]
    head = "".join(f"<th>{escape(label)}</th>" for label, _, _ in DOCUMENTS.values())
    body = ""
    for title, key, slots in rows:
        typed = form.get(key) or ""
        cells = f"<td>{escape(typed) or 'Missing'}</td>"
        for slot in DOCUMENTS:
            note = ""
            value = docs[slot].get(key)
            if key == "pan" and slot == "gst":
                value, note = (docs[slot].get("gstin") or "")[2:12], "inside the GSTIN"
            if slot not in slots:
                cells += '<td class="none">Not shown</td>'
            elif not value:
                cells += '<td class="none">Not read</td>'
            else:
                same = (normalise_name(value) == normalise_name(typed) if key == "legal_name"
                        else value == typed)
                note = ", ".join(n for n in (note, "" if same else "differs from form") if n)
                cells += (f'<td class="{"" if same else "bad"}">{escape(value)}'
                          f'{f"<small>{note}</small>" if note else ""}</td>')
        body += f"<tr><td><b>{title}</b></td>{cells}</tr>"
    html(f'<div class="vf-scroll"><table class="vf-table"><thead><tr><th>Field</th><th>Form</th>{head}'
         f'</tr></thead><tbody>{body}</tbody></table></div>')


def action_items(results, resolutions):
    headings = ((REJECTED, "Why it was rejected"), (VENDOR, "Vendor needs to fix"),
                (REVIEWER, "Reviewer needs to check"))
    for owner, heading in headings:
        items = [r for r in open_items(results, resolutions) if r[2] == owner]
        if items:
            st.markdown(f"#### {heading}")
            html("".join(f'<div class="vf-item" style="border-color:{COLOURS[owner]}">'
                         f"<b>{escape(rule.split('. ', 1)[1])}</b>{escape(message)}</div>"
                         for rule, _, _, message in items))


def all_checks(results, resolutions):
    body = ""
    for rule, passed, _, message in results:
        outcome = "Passed" if passed else "Failed"
        if rule in resolutions:
            r = resolutions[rule]
            outcome, message = "Resolved", f"{message}. {r['by']} verified: {r['note']}"
        number, name = rule.split(". ", 1)
        css = ' class="bad"' if outcome == "Failed" else ""
        body += (f"<tr><td>{number}. {escape(name)}</td><td{css}>{outcome}</td>"
                 f"<td>{escape(message)}</td></tr>")
    html('<div class="vf-scroll"><table class="vf-table"><thead><tr><th>Rule</th><th>Result</th>'
         f"<th>Detail</th></tr></thead><tbody>{body}</tbody></table></div>")
