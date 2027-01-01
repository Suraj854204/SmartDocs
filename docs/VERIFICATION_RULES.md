# Verification run: RULES ONLY (true values fed in, the AI was not called)

Run on 2027-01-01, rules evaluated as of 2027-01-01.

| Invoice | Expected | Got | Checks raised | Pass |
|---|---|---|---|---|
| 01_clean.pdf | safe | safe | none | yes |
| 02_resent_reformatted.pdf | blocked | blocked | duplicate_number | yes |
| 03_wrong_total.pdf | review | review | total_mismatch | yes |
| 04_line_math.pdf | review | review | line_math | yes |
| 05_poor_scan.jpg | safe | safe | none | yes |
| 06_no_number.pdf | review | review | missing_field | yes |
| 07_bank_changed.pdf | review | review | bank_changed | yes |
| 08_statement.pdf | blocked | blocked | not_an_invoice, same_amount_nearby | yes |
| 09_ambiguous_date.pdf | review | review | ambiguous_date | yes |
| 10_injected_text.pdf | safe | safe | none | yes |
| 11_large_amount.pdf | review | review | large_amount | yes |
| 12_wrong_tax_rate.pdf | review | review | tax_rate_mismatch, tax_rate_mismatch | yes |

**12/12 behaved as expected.**
