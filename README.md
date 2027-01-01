# Invoice Review Desk

**The Invoice That Almost Got Paid: Suraj Kumar Singh**

AI reads supplier invoices. Plain code checks them. A person makes the final decision.

| Demo video |
|---|---|
| [Watch the demo](https://drive.google.com/file/d/16Qn3339sFivKmWaeyaMP_D2myWgNm1lW/view?usp=drivesdk) |

**Stack:** Python, FastAPI, SQLite, Gemini API, plain HTML/CSS/JavaScript

## Contents
- [The problem](#the-problem-in-my-words)
- [Features](#features)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [System design](#system-design)
- [Business logic](#business-logic)
- [API](#api)
- [Security](#security)
- [Testing](#how-i-checked-it-works)
- [Deployment](#deployment)
- [Troubleshooting](#troubleshooting)
- [Known limits](#known-limits)

## The problem, in my words
A council accounts clerk retypes hundreds of supplier invoices a week. Typing mistakes reach the payment system, and last month one invoice was paid twice. Reading invoices faster is only half the job. The clerk needs to know which ones can be approved, which need a look and why, and the same bill must not be approved twice.

## Features
- Upload PDF, PNG or JPEG invoices and see the document beside the extracted fields.
- Clear verdict with reasons: **Safe to approve**, **Needs review** or **Blocked**.
- Duplicate detection: same file, same number, look-alike number, renamed supplier.
- Money checks: line items, subtotal, tax (including GST) and total.
- Two-person approval for large or risky payments.
- Audit log of uploads, corrections and decisions.
- Retry a failed AI reading without uploading again.
- CSV export of approved invoices.

## Quick start
Needs Python 3.10 or newer and a Gemini API key.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env
python run.py                        # http://127.0.0.1:8000
```

Put your key after `GEMINI_API_KEY=` in `.env` before the last command.

Then:
1. Type your name in **Clerk**.
2. Click **Test Gemini** to check the key.
3. Add `samples/01_clean.pdf`.
4. Read the verdict, then approve, hold or reject.

Without a key the app still runs. Uploads are marked for review and fields can be typed by hand.

**Use fictional invoices only.** On Gemini's free tier, submitted content may be used to improve Google's products.

## Configuration
Settings are read from `.env`. Variables set in the shell take priority.

| Setting | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | none | Key for AI reading |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Main model |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.5-flash-lite` | Used when the main model is missing, busy or slow |
| `APP_PASSWORD` | none | Turns on password protection |
| `DATA_DIR` | `data` | Database and uploaded files |
| `HOST` | `127.0.0.1` | Listen address |
| `PORT` | `8000` | Listen port |

## System design

```mermaid
flowchart LR
  C[Clerk browser] -->|HTTP JSON| A[FastAPI]
  A --> E[Extractor]
  E -->|file and prompt| G[(Gemini API)]
  A --> S[Review service]
  S --> R[Rules and money]
  S --> D[Duplicate checks]
  S --> DB[(SQLite)]
  A --> F[(Uploaded files)]
```

### Upload flow

```mermaid
sequenceDiagram
  participant C as Clerk
  participant A as API
  participant G as Gemini
  participant S as Service
  C->>A: Upload file
  A->>A: Check size and file type, save by hash
  A->>G: Transcribe
  G-->>A: JSON reading
  A->>A: Clean the reply, cross-check PDF text
  A->>S: Save record and audit entry
  S-->>C: Verdict and reasons
```

The verdict is not stored. It is calculated on every read and again at decision time, so it reflects the latest history. If Gemini fails, the record is still saved with the reason.

### Project structure
```
app/
  main.py         HTTP API, upload checks, export
  service.py      Review workflow and audit log
  rules.py        Field, arithmetic, date and tax checks
  duplicates.py   Duplicate and supplier risk checks
  money.py        Amounts as integer minor units
  extract.py      Gemini call, retry, fallback, reply clean-up
  db.py           SQLite schema and transactions
  env.py          .env loader
  static/         Clerk screen
tests/            Automated tests
tools/            Sample generator and verification script
samples/          Fictional invoices and their true values
docs/             Assumptions, verification logs, demo script
```

### Data model
- `invoices`: file name, type and hash, `status`, `ai_data` (the AI reading), `data` (current values), `extract_error`, `first_approver`, `version`, supplier and number keys.
- `events`: who did what and when. The app only adds rows.
- Two unique indexes stop a second approval of the same file, or of the same supplier and invoice number.

### Design decisions
| Decision | Reason | Trade-off |
|---|---|---|
| Rules in code, not in the prompt | Testable, and text on an invoice cannot change them | New rules need a code change |
| Keep the AI's original reading | Every hand correction stays visible | Stores the data twice |
| Money as integers | No floating point errors | Only listed currencies are supported |
| Re-check inside a database write lock | Stops two clerks approving the same bill | One writer at a time |
| SQLite and plain JavaScript | Setup is one command, no build step | Not suited to many servers |

## Business logic

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> approved: approve
  pending --> awaiting_second: approve, two people needed
  awaiting_second --> approved: different person
  awaiting_second --> pending: correction
  pending --> needs_human: hold
  needs_human --> approved: approve
  needs_human --> awaiting_second: approve, two people needed
  awaiting_second --> needs_human: hold
  pending --> rejected: reject
  needs_human --> rejected: reject
  awaiting_second --> rejected: reject
```

`approved` and `rejected` are locked.

| Check | Result |
|---|---|
| Not an invoice (statement, credit note, delivery note) | Blocked |
| Same file, or same supplier and number, as an approved or half-approved record | Blocked |
| The same match against a record not yet approved | Review |
| Look-alike number | Review |
| Same supplier and amount within 45 days | Review |
| Same number, amount and date under another supplier name | Review |
| Missing or low-confidence field, unsupported currency, unreadable amount | Review |
| Lines, subtotal or total do not add up (tolerance 1 minor unit) | Review |
| Tax does not match its rate (tolerance 1 currency unit) | Review |
| Future, over 365 days old, ambiguous or impossible date; due before invoice date | Review |
| Bank account differs from approved history | Review, two people |
| Over 3 times the usual amount (needs 3 approved invoices) | Review |
| Total of INR 10,00,000 or GBP/USD/EUR 10,000 and above | Review, two people |
| Total or bank account overwritten by hand | Review, two people |

- A review approval needs a tick and a written note.
- Holding or rejecting needs a reason.
- The second approver must enter a different name.
- A correction cancels the first approval.
- An edited invoice is never shown as safe.

## API
| Method and path | Purpose |
|---|---|
| `GET /health` | Health check (no password) |
| `GET /api/ai` | Is a key set, and which model |
| `POST /api/ai/test` | Real test call to Gemini (uses quota) |
| `GET /api/invoices` | List with verdicts |
| `POST /api/invoices` | Upload one file |
| `GET /api/invoices/{invoice_id}` | Detail, issues, supplier history, audit log |
| `GET /api/invoices/{invoice_id}/file` | Original document |
| `PATCH /api/invoices/{invoice_id}` | Correct fields |
| `POST /api/invoices/{invoice_id}/reread` | Retry a failed AI reading |
| `POST /api/invoices/{invoice_id}/decision` | `approve`, `needs_human` or `reject` |
| `GET /api/export.csv` | Approved invoices |

Changes send the record's `version`. A stale version is refused with 409, so one clerk cannot overwrite another.

## Security
- The API key stays on the server and is sent to Gemini in a header.
- Files are accepted by their first bytes, not their name, up to 10 MB.
- The model only transcribes. It is told to ignore instructions inside documents, and it cannot approve anything.
- CSV export neutralises spreadsheet formulas.
- Optional password through `APP_PASSWORD`. Use it with HTTPS on any public link.

There are no user accounts or roles. The clerk name is typed, so the audit log and two-person rule rely on honesty.

## How I checked it works
```bash
python -m pytest -q              # automated tests, no key needed
python tools/verify.py --rules   # checks on 12 fictional invoices, no key needed
python tools/verify.py           # the real AI on the same files, needs a key
```

| Test file | Covers |
|---|---|
| `tests/test_rules.py` | Money, field, date and duplicate rules |
| `tests/test_api.py` | Upload, correction and approval over HTTP |
| `tests/test_gemini.py` | Fallback, errors, `.env`, read again, two-person reason |
| `tests/test_retry_and_list.py` | Retries and the indexed duplicate lookup |
| `tests/test_error_message.py` | Messages shown when the AI call fails |
| `tests/test_readme.py` | API routes and settings are listed in this README |

The automated tests replace the AI with a stand-in, so they say nothing about reading accuracy. Rule results are in [docs/VERIFICATION_RULES.md](docs/VERIFICATION_RULES.md). Real AI results and notes are in [docs/VERIFICATION_LOG.md](docs/VERIFICATION_LOG.md).

## Deployment
A `Dockerfile` is included. It has not yet been built or deployed.

```bash
docker build -t invoice-desk .
docker run -p 8000:8000 --env-file .env -v invoice-data:/app/data invoice-desk
```

For Docker, write `.env` values without quotes. Keep the volume: losing it erases the duplicate history.

For production use: PostgreSQL, object storage, a job queue for AI reading, real logins and backups.

## Troubleshooting
| What you see | What to do |
|---|---|
| Gemini key missing | Add `GEMINI_API_KEY` to `.env` and restart |
| Gemini rejected the API key | Check the key has no typing mistake |
| Usage limit is reached | Wait, then use **Read again with AI** |
| Reading takes long | Wait about two minutes, then check the terminal for lines with `Gemini` |
| Port already in use | Set `PORT` to another number |

## Known limits
- A consistent misreading (a wrong digit that still adds up) can pass on scans. The PDF text cross-check covers digital PDFs only.
- Duplicates are known only against invoices in this tool, not the payment system.
- No purchase order matching.
- The large-amount limit, the "3 times usual amount" rule and the tax allowance are placeholders.
- The tax-rate check is skipped when one tax name appears with several rates.
- Duplicate checks load records into memory, so very large histories would be slow.
- Only `1,234.50` and Indian `1,23,456.50` styles are accepted.
- Retries and fallback mean a failing upload can take over two minutes.
- If you ran an earlier version, delete the `data/` folder once.

## Questions I asked, and questions I'd still ask
Asked through the challenge page on 1 January 2027. **No answer yet**, so the points below are assumptions. Details: [docs/QUESTIONS_AND_ASSUMPTIONS.md](docs/QUESTIONS_AND_ASSUMPTIONS.md).

1. Should duplicates be exact supplier and invoice number only, or also near matches?
2. Which rules must force "Needs human review"?
3. What currency and format are typical, and should amounts be checked in integer minor units?

## Assumptions I made
- The AI only transcribes. Code decides, and a person approves. Nothing is paid automatically.
- One invoice per file.
- Currency is read from each invoice. Unsupported currencies go to review.
- Any doubt means review, never safe.

## How I used AI tools
Claude designed and wrote this code, the tests and the sample invoices at my direction, and ran the automated checks. Before that I searched public repositories for this challenge and had Claude review one of them. This project was written separately and no code, sample files or text were copied; some rule ideas (changed bank account, look-alike characters, a prompt-injection sample) also appear in work I looked at.

Chat records: PASTE_CHAT_LINKS

**What I verified and decided myself:** WRITE_AFTER_YOU_RUN_IT

## What I'd do next with more time
1. Match against purchase orders and goods received.
2. Check history against the payment system.
3. Real logins, roles and limits set by the council.
4. A second extraction pass for scans, flagging disagreements.
5. Hosted database and a paid AI tier with suitable data terms.
