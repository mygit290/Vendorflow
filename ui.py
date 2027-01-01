"""Visual pieces. Everything shown here is escaped, because it can come from a vendor's PDF."""
import re
from html import escape

import pymupdf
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
.vf-brand {display: flex; align-items: center; gap: .6rem; font-size: 1.3rem; font-weight: 700;
  margin-bottom: .75rem}
.vf-brand span {border: 3px double #4B3B8F; border-radius: 4px; color: #4B3B8F; padding: .1rem .35rem;
  font-size: .95rem}
.vf-stages {display: grid; grid-template-columns: 1.5fr 1fr 1fr 1fr; gap: 0; margin: .5rem 0 1rem;
  border: 1px solid #D5D9E3; border-radius: 4px}
.vf-stage {padding: .7rem .9rem; border-left: 1px solid #D5D9E3; border-top: 4px solid #D5D9E3}
.vf-stage:first-child {border-left: 0}
.vf-stage.done {border-top-color: #1F7A4D}
.vf-stage.running {border-top-color: #4B3B8F; background: #F3F4F8}
.vf-stage.waiting {color: #6A7385}
.vf-stage b {display: block}
.vf-stage span {display: block; font-size: .88rem}
.vf-label {font-weight: 700; white-space: nowrap}
.vf-table.compact td {min-width: 0; overflow-wrap: normal}
.vf-table.compact td:first-child {white-space: nowrap}
@media (max-width: 760px) {.vf-stages {grid-template-columns: 1fr 1fr}}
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


def action_items(results, resolutions, closed=False):
    headings = [(REJECTED, "Why it was rejected"), (VENDOR, "Vendor needs to fix"),
                (REVIEWER, "Reviewer needs to check")]
    if closed:  # nobody needs to act on a closed case
        headings[1:] = [(VENDOR, "Document problems found"), (REVIEWER, "Mismatches found")]
    for owner, heading in headings:
        items = [r for r in open_items(results, resolutions) if r[2] == owner]
        if items:
            st.subheader(heading, anchor=False)
            html("".join(f'<div class="vf-item" style="border-color:{COLOURS[owner]}">'
                         f"<b>{escape(rule.split('. ', 1)[1])}</b>{escape(message)}</div>"
                         for rule, _, _, message in items))


def all_checks(results, resolutions):
    body = ""
    for rule, passed, _, message in results:
        outcome = "Passed" if passed else "Failed"
        if rule in resolutions:
            r = resolutions[rule]
            if r.get("ask_vendor"):
                outcome, message = "With vendor", f"{message}. {r['by']} asked the vendor to fix it"
            else:
                outcome, message = "Accepted", f"{message}. {r['by']} verified: {r['note']}"
        number, name = rule.split(". ", 1)
        css = ' class="bad"' if outcome == "Failed" else ""
        body += (f"<tr><td>{number}. {escape(name)}</td><td{css}>{outcome}</td>"
                 f"<td>{escape(message)}</td></tr>")
    html('<div class="vf-scroll"><table class="vf-table"><thead><tr><th>Rule</th><th>Result</th>'
         f"<th>Detail</th></tr></thead><tbody>{body}</tbody></table></div>")


def stages(place, rows):
    """The live run. rows is a list of (name, state, lines); state is done, running or waiting."""
    marks = {"done": "✓ ", "running": "", "waiting": ""}
    words = {"done": "", "running": "In progress", "waiting": "Waiting"}
    body = ""
    for name, state, lines in rows:
        detail = "".join(f"<span>{escape(line)}</span>" for line in lines or [words[state]])
        body += f'<div class="vf-stage {state}"><b>{marks[state]}{escape(name)}</b>{detail}</div>'
    place.html(f'<div class="vf-stages">{body}</div>')


def table(columns, rows, status_column=None):
    """A plain table. Values in status_column are coloured like the status stamp."""
    head = "".join(f"<th>{escape(c)}</th>" for c in columns)
    body = ""
    for row in rows:
        cells = ""
        for column, value in zip(columns, row):
            text = escape(str(value))
            if column == status_column:
                text = f'<span class="vf-label" style="color:{COLOURS[value]}">{text}</span>'
            cells += f"<td>{text}</td>"
        body += f"<tr>{cells}</tr>"
    html(f'<div class="vf-scroll"><table class="vf-table compact"><thead><tr>{head}</tr></thead>'
         f"<tbody>{body}</tbody></table></div>")


def extracted(docs):
    """What was read from each document, and what read it."""
    for slot, fields in docs.items():
        label = DOCUMENTS[slot][0]
        st.markdown(f"**{label}**")
        st.caption(f"Read by: {fields.get('read_by', 'not recorded')}")
        if fields.get("ai_problem"):
            st.caption(f"AI problem: {plain(fields['ai_problem'])}")
        hidden = ("read_by", "ai_problem", "not_found_in_pdf", "is_scan", "needs_person")
        table(["Field", "Value"], [(names.get(k, k.replace("_", " ").capitalize()), v or "Not found")
                                   for k, v in fields.items() if k not in hidden
                                   and (v or k != "registration_status")])


names = {"pan": "PAN", "gstin": "GSTIN", "cin": "CIN", "ifsc": "IFSC"}


def plain(text):
    """Escape Markdown, so text from a form or PDF can't add links or images."""
    return re.sub(r"([\\\\`*_{}\[\]()#+!|<>~$:])", r"\\\1", str(text))


def pages(data):
    """Show the first pages of a PDF as pictures."""
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            for page in list(doc)[:3]:
                st.image(page.get_pixmap(dpi=110).tobytes("png"), width="stretch")
    except Exception:
        st.warning("This file can't be shown. It may be damaged or password-protected.")
