# 1. Users and scope

**Status:** decided, 2026-12-21

## User

A US patient, or someone helping them, who has an itemized hospital bill and wants to know whether to question it. They are not assumed to know billing codes.

## Decisions

| Decision | Reason |
|---|---|
| Version 1 checks **itemized hospital outpatient and emergency-room bills** | Their lines usually carry procedure codes, dates, units and charges, which the checks need. Inpatient bills are often grouped by department without those codes. |
| The **public demo offers sample bills only**; it has no upload control | Real bills contain health information, and free AI tiers may train on what they receive. |
| **Uploads work only in local development**, with synthetic files | The full upload path is still built and tested, without exposing it publicly. |
| A bill without line items gets a **drafted request for an itemized bill** | The checks cannot run on a summary bill, and guessing would mislead the user. |

The public demo must enforce the upload rule in the API, not only by hiding the button.

## In version 1

- One bill and, optionally, its matching insurance statement (EOB)
- Extraction of line items, each linked to its position on the page
- Four checks: duplicate charges, EOB mismatch, high price and billing-code conflict
- Findings highlighted on the document, worded as possible errors
- Questions and answers about the bill
- A drafted dispute letter that the user edits and approves
- A case record with status, deadline and outcome

## Not in version 1

- Inpatient, doctor's office, dental and pharmacy bills
- Real patient documents
- Sending letters: the user downloads the approved letter and sends it themselves
- Contacting hospitals or insurers, or connecting to their systems
- Medical or legal advice, or a promise that money will be recovered
- Languages other than English

## Version 1 is done when

1. A visitor can choose a sample, see findings with their evidence, ask a question, and edit, approve and download a letter.
2. The benchmark runs with one command and reports extraction accuracy, errors caught, false alarms, and time and cost per bill.
3. A model fine-tuned to understand unfamiliar table columns has been compared with its untuned version and a hosted model on bill layouts absent from training, and the whole pipeline has been measured with and without a model.
4. Every published number comes from a saved benchmark run.
