# Questions & Assumptions

The first three questions were sent to SmartDocs on 1 January 2027. No answer yet.

| Question | Assumption | Why |
|---|---|---|
| Duplicates: exact match only, or near matches too? | Block a repeat of an approved supplier + number or file. Send look-alikes, same amount within 45 days and renamed supplier to review. | A missed double payment costs more than a short check. Blocking near matches would stop genuine repeat orders. |
| What must force human review? | Missing or unreadable key field, low AI confidence, arithmetic mismatch, odd date, changed bank account, clerk edit, extraction failure. | Each is a way a wrong payment could happen. |
| Currency and format? Integer minor units? | Read per invoice; integer minor units; 1 unit tolerance. | Avoids floating point drift. |
| May invoices go to a third-party AI? Where must data stay? | Fictional data only for now. | Invoices hold bank details. |
| Which payment system holds the history? | Only this tool's records. | No access. This is the biggest gap. |
| Are purchase orders or delivery notes available to match? | Not available; PO number is only recorded. | Keeps scope to 4-6 hours. |
| Who may approve, and is there a value limit? | One typed clerk name; two people for large amounts (INR 10 lakh, placeholder). | Needs council policy. |
| How are supplier bank changes verified today? | Flag them and ask the clerk to phone a known number. | Common fraud route. |
| Multi-page files, or several invoices per file? | One invoice per file. | Simplest safe behaviour. |
