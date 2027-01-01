# The Invoice That Almost Got Paid: Suraj Kumar Singh

## The problem, in my words
A council accounts clerk retypes hundreds of supplier invoices a week. Typing mistakes reach the payment system, and last month one invoice was paid twice. Reading invoices faster is only half the job. The clerk needs to know which ones can be approved, which need a look and why, and the same bill must not be approved twice.

## Questions I asked (and the answers), and questions I'd still ask
Asked through the challenge page on 1 January 2027. **No answer yet**, so everything below is an assumption. Details: [docs/QUESTIONS_AND_ASSUMPTIONS.md](docs/QUESTIONS_AND_ASSUMPTIONS.md).

1. Should duplicates be exact supplier + invoice number only, or also near matches?
2. Which rules must force "Needs human review"?
3. What currency and format are typical, and should amounts be checked in integer minor units?

## Assumptions I made
- The AI only transcribes. Plain code decides, and a person approves. Nothing is auto-paid.
- One invoice per file. PDF, PNG or JPEG up to 10 MB.
- INR by default in test data, but currency is read from each invoice. Unsupported currencies go to review.
- Money is held as integer minor units. Rounding tolerance is 1 minor unit.
- Duplicates are only known against invoices in this tool, not the payment system.
- Any doubt means review, never safe.

## What I built and how to run it
```
upload -> Gemini transcribes -> checks (money, dates, fields) + history (duplicates, bank change)
       -> Safe / Needs review / Blocked -> clerk approves, holds or rejects -> CSV export
```

| Verdict | Meaning |
|---|---|
| Safe to approve | Every automatic check passed. Not a guarantee. |
| Needs review | Something to check. Approval needs a tick and a written note. |
| Needs 2nd approval | Large amount, new bank account, or total/bank account changed by hand: a second, differently named person must confirm. A correction cancels the first approval. |
| Blocked | Not an invoice, or a repeat of an approved one. The server refuses approval. |

| File | Job |
|---|---|
| `app/money.py` | Strict amount parsing into integer minor units (handles `1,23,456.50`) |
| `app/rules.py` | Field, arithmetic, date and GST/VAT checks, two-person limit |
| `app/duplicates.py` | Same file, same number, look-alike number, same amount nearby, renamed supplier, changed bank account, unusual amount for a supplier |
| `app/service.py` | Review workflow, re-check at decision time, audit log |
| `app/db.py` | SQLite, with unique indexes against double approval |
| `app/extract.py` | Gemini call, reply clean-up, PDF text cross-check |
| `app/main.py`, `app/static/` | API and clerk screen |

### Run
Needs Python 3.10 or newer.
```bash
python -m venv .venv
source .venv/bin/activate            # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env
                                     # then put your key after GEMINI_API_KEY=
python run.py                        # http://127.0.0.1:8000
```
Without a key the app still runs: each upload is marked "extraction failed" and fields can be typed by hand. `python run.py` reads `.env`; variables set in the shell take priority. Use **Test Gemini** on the page to check the key. A file that failed to read can be read again from its page.

**Use fictional invoices only.** On Gemini's free tier, submitted content may be used to improve Google's products.

**Deploy:** a `Dockerfile` is included but has not been built or deployed. Set `APP_PASSWORD` on any public link. Free hosts often wipe local disk, which would erase duplicate history.

### Design choices and trade-offs
- **Rules in code, not in the prompt.** They are testable and text on an invoice cannot change them.
- **The AI's original reading is kept.** Clerk corrections are stored separately and logged, and an edited invoice is never shown as safe.
- **Checks run again at decision time**, inside a database write lock.
- **SQLite and plain HTML/JS** keep setup to one command. They would not suit many servers.

### Known limits
- A consistent misreading (wrong digit that still adds up) can pass on scans. The PDF text cross-check only covers digital PDFs.
- No purchase order matching, no user accounts (the clerk name is typed), the second approver is only a different typed name.
- The large-amount limit, the "3 times usual amount" rule and the tax rounding allowance are placeholders.
- The tax-rate check is skipped when one tax name appears with several rates.
- Each duplicate check still loads all records into memory. The list compares only related records, but one supplier with thousands of invoices would be slow. A real deployment needs indexed database queries.
- The AI call retries rate limits, overload and timeouts twice, so a failing upload can take a few minutes.
- If you ran an earlier version, delete the `data/` folder once.
- Only `1,234.50` and Indian `1,23,456.50` styles are accepted; European `1.234,50` goes to review.

## How I checked it works
- `python -m pytest -q`: rules, duplicates and HTTP workflow. The AI is replaced by a stand-in, so this says nothing about reading accuracy.
- `python tools/verify.py --rules`: true values of 12 fictional invoices fed into the checks. See [docs/VERIFICATION_RULES.md](docs/VERIFICATION_RULES.md).
- `python tools/verify.py`: the real AI on the same files. Results and my notes are in [docs/VERIFICATION_LOG.md](docs/VERIFICATION_LOG.md).

## How I used AI tools
Claude designed and wrote this code, the tests and the sample invoices at my direction, and ran the automated checks. Before that I searched public repositories for this challenge and had Claude review one of them. This project was written separately and no code, sample files or text were copied; some rule ideas (changed bank account, look-alike characters, a prompt-injection sample) also appear in work I looked at. _TODO Suraj: add the chat share links or files here._

**What I verified and decided myself:** _TODO Suraj: write this after you run it._

## What I'd do next with more time
1. Match against purchase orders and goods received.
2. Check history against the payment system, not only this tool.
3. Real logins, roles and limits set by the council.
4. A second extraction pass for scans, flagging disagreements.
5. Hosted database and a paid AI tier with suitable data terms.

## Demo: <link to a 3-5 minute video>
