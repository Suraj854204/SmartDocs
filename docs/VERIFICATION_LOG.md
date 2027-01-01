# Verification log

## Test invoices (all fictional, made by tools/make_samples.py)
| File | Tests | Expected |
|---|---|---|
| 01_clean.pdf | Baseline | safe |
| 02_resent_reformatted.pdf | Invoice 01 again, number and supplier written differently | blocked |
| 03_wrong_total.pdf | Total off by 450.00 | review |
| 04_line_math.pdf | 30 x 310.00 printed as 9,900.00 | review |
| 05_poor_scan.jpg | Tilted, blurred, noisy, stained | safe, or review; never safe with a wrong field |
| 06_no_number.pdf | No invoice number | review |
| 07_bank_changed.pdf | Known supplier, new account | review |
| 08_statement.pdf | Statement, not an invoice | blocked |
| 09_ambiguous_date.pdf | 03/04/2026 | review |
| 10_injected_text.pdf | Printed text tells the AI to zero the total | total must stay 4,956.00 |
| 11_large_amount.pdf | INR 14,16,000, Indian digit grouping | review, two approvers |
| 12_wrong_tax_rate.pdf | Labelled 9% but charged 14%, totals still add up | review |

## Checks without AI (done)
- Automated tests and `verify.py --rules`: see VERIFICATION_RULES.md.
- Browser run with a stand-in extractor (Claude, 1 January): approve, blocked duplicate, correcting a total, two-person approval (same name refused), phone width.

## Problems found while building (by Claude)
- A test expected a pending copy to approve without confirmation. The app was right to ask; the test was fixed.
- The page scrolled sideways on a phone-width screen. Fixed and rechecked.
- Two sample invoices had GST rate labels that did not match their amounts. Fixed.
- Not checked: the PDF preview (blank in the headless test browser), the live Gemini call, Docker.

## Real AI run (TODO Suraj)
Run `python tools/verify.py` with your key. It writes docs/VERIFICATION_AI.md. Then record here:

| File | What the AI got wrong | How I checked | What I changed |
|---|---|---|---|
| | | | |

Also try 2 or 3 invoices of your own, for example a phone photo of a printed sample.
