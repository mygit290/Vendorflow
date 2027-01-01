# VendorFlow

VendorFlow checks a new vendor's form against its documents, decides whether the vendor is approved, pending or rejected, and says who needs to act next.

**Live app:** https://vendorflow-l28t98so4kfqp4xk9eptjp.streamlit.app/

If the app is asleep, use the button on the page to wake it up. All companies, documents and ID numbers in it are fictional. **Please don't upload real documents**, because the app is public.

## The problem

Before a company pays a new vendor, someone has to check that the vendor is real and that the bank account is theirs. This usually means comparing PDFs by hand, and some mismatches only show when documents are compared with each other.

The approach here: **AI reads, rules decide, people approve.**

## Try it in three minutes

1. On **New vendor**, click **Check vendor** on any of the four demo vendors.
2. Click **Open case** to see the result and act on it.
3. Use the **Sign in as...** button on the case to switch to the person who needs to act.

| Demo vendor | What happens | Next step |
| --- | --- | --- |
| Asterbyte Systems | Everything matches, and it waits for the bank callback | Meera confirms the callback: Approved |
| Bridgewell Logistics | The GSTIN is valid, but contains another company's PAN | Arjun asks the vendor to fix it, or rejects |
| Cedarline Foods | The bank letter is too old | Priya sends the corrected letter, and every check runs again |
| Dunmore Office Supplies | Another vendor already uses this bank account | Arjun investigates and decides |

Each browser session starts a fresh demo run. To submit your own fictional vendor, use the **Enter a vendor** tab.

## How it works

```mermaid
flowchart TD
    A[Form and four PDFs] --> B[AI reads each document]
    B --> C[23 checks compare the form, documents and other vendors]
    C --> D{Most severe open item}
    D -->|Exact duplicate| R[Rejected]
    D -->|Needs a person| E[Pending: reviewer]
    D -->|Needs a fix| F[Pending: vendor]
    D -->|Nothing open| G[Bank callback by Finance]
    E -->|Item decided| D
    E -->|Rejected by a person| R
    F -->|Resubmitted| B
    G -->|Details confirmed| H[Approved]
    G -->|Details do not match| E
```

Each submission has a form (legal name, PAN, GSTIN, account number, IFSC and email) and four PDFs: PAN card, GST certificate, incorporation certificate and bank letter.

### Reading the documents

- Gemini reads each PDF in a separate call, so a value can't leak from one document to another and hide a mismatch.
- Code checks that every value the AI returns is printed in the PDF. If it isn't, or the document is a scan, a reviewer checks it.
- If the first Gemini model fails, a second is tried, then a simple backup reader that only knows the sample layout.
- If nothing can read a document, a reviewer types in what it says. The vendor can't be approved until that's done.

### The checks

A fully read submission runs 23 checks.

| Group | Examples | Usually goes to |
| --- | --- | --- |
| Complete and valid | Missing fields, wrong document, invalid ID formats, bank letter over 90 days old | Vendor |
| Form against documents | PAN, GSTIN, account number, IFSC and legal name match | Reviewer |
| Documents against each other | The PAN inside the GSTIN, state code, cancelled GST registration, incorporation year | Reviewer |
| Against other vendors | Shared bank account, duplicate vendor, earlier rejection, other open cases | Reviewer |
| Reliability | Scans, values not found in the PDF, unread documents, earlier failed callback | Reviewer |

Only an exact duplicate of an approved vendor is rejected automatically. Every other rejection is made by a person.

### Who does what

| Demo user | Role | Can do |
| --- | --- | --- |
| Priya Nair | Requester | Submit and resubmit vendors |
| Arjun Rao | Reviewer | Decide on flagged items, read documents by hand, reject |
| Meera Shah | Finance approver | Record the bank callback, which approves the vendor, and reject |

- Roles are checked every time something is saved, not only by hiding buttons.
- Some problems can't be cleared with a note, such as an account number that doesn't match the bank letter.
- Every check runs again when the callback is recorded.
- Bank details that failed a callback stay blocked, even if they're resubmitted.

### Messages and history

The app drafts a message to the vendor that lists every fix at once. It never mentions matches with other vendors. Each case keeps its original PDFs, every version, and a record of who did what and when.

## Design decisions

- **Rules decide, not AI.** The same values always give the same result, and every result has a reason.
- **Every vendor needs a bank callback.** Matching documents don't prove who controls the account.
- **A shared bank account isn't an automatic rejection.** It's a warning sign, so a person decides.
- **Names must match exactly** after tidying differences such as Pvt and Private. A near match goes to a person.
- **An AI failure goes to the reviewer.** It isn't the vendor's fault.

## Known limits

- It checks that documents agree with each other. It doesn't check them against GST, PAN or bank records, so a consistent set of fakes would pass until the callback.
- Sign-in is a demo, and anyone can switch users. A real version would use company logins.
- It only supports Indian companies. LLPs, partnerships and sole proprietors aren't covered.
- Messages are drafted, not sent.
- A cancelled cheque without a date isn't accepted in place of a bank letter.
- It uses Gemini's free tier, so a busy period can slow a check down by about a minute.

**What I'd build next:** company logins, live registry checks, sanctions screening, risk-based document requirements, and email with reminders.

## Run it yourself

```bash
git clone https://github.com/mygit290/vendorflow.git
cd vendorflow
pip install -r requirements.txt
streamlit run app.py
```

It runs without any setup, using temporary storage and the backup reader. For the full version:

1. Create a Supabase project and run `schema.sql` in its SQL Editor.
2. Create a Gemini API key in Google AI Studio.
3. Add these to `.streamlit/secrets.toml`, or to the app's Secrets on Streamlit Community Cloud. Never commit this file.

```toml
SUPABASE_URL = "https://your-project.supabase.co"
SUPABASE_KEY = "your secret key"
GEMINI_API_KEY = "your Gemini key"
RESET_PIN = "a PIN for deleting all cases"
```

## Files

| File | What it does |
| --- | --- |
| `app.py` | Pages, forms and review actions |
| `checks.py` | The rules, status decision and vendor message |
| `extractor.py` | AI reading, answer checking and the backup reader |
| `db.py` | Saves cases, history and PDFs in Supabase or SQLite |
| `ui.py` | Status stamp, tables and document viewer |
| `scenarios.py` | The four demo vendors |
| `schema.sql` | Database tables |
| `samples/` | Fictional PDFs |

**Built with:** Python, Streamlit, Gemini, PyMuPDF and Supabase.
