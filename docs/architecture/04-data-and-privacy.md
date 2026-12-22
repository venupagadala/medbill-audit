# 4. Data and privacy

**Status:** approved, 2026-12-21. Sources checked 2026-12-21. This is a design document, not legal advice.

## Decisions

| Decision | Reason |
|---|---|
| Only synthetic documents are used, everywhere | No real health information enters the system, its logs or a hosted model |
| The API rejects uploads outside local development | Hiding a button is not protection |
| The repository and demo use **invented billing codes** | The real code sets are licensed; see below |
| Rules and prices load through an adapter | The same checks can run on licensed data later without code changes |

## Billing codes are licensed

| Code set | Owner's position | What we do |
|---|---|---|
| CPT codes and descriptions | The [AMA says](https://www.ama-assn.org/practice-management/cpt/cpt-licensing-frequently-asked-questions-faqs) products containing CPT content need a licence | Do not store or show them |
| UB-04 revenue codes | The [AHA licence](https://www.cms.gov/license/aha) requires written consent for use in software | Do not store or show them |
| CMS files containing CPT: code pairs, unit limits and prices | The [CMS licence page](https://www.cms.gov/license/ama) limits use and redistribution | Do not commit or deploy them |
| HCPCS Level II | We found no stated restriction, but no clear permission either | Leave out until confirmed |

We found no exemption for showing code numbers without descriptions, so we treat them as restricted.

**Instead:** the project has a fictional code set (such as `DEMO-001`), with its own descriptions, code-pair rules, unit limits and reference prices. It copies the *structure* of the public data, including effective dates and exceptions, but none of its content. The interface labels it as fictional.

**What this means for our claims:** the benchmark shows that the system reads bills and applies rules correctly. It does not show accuracy on real billing codes. Using real codes needs permission from the AMA, and from the AHA for revenue codes.

## How the checks reflect real billing

| Check | Design point |
|---|---|
| Duplicate charges | Compare code, date, units, amount and modifier. A valid repeat lowers confidence or removes the finding. |
| EOB mismatch | EOBs [often describe a service without its code](https://www.cms.gov/initiatives/your-patient-rights/medical-bill-rights/get-help/guides-resources/read-explanation-benefits), so match on date, description and amount, and show how sure the match is. |
| High price | Compare only when a line has its own reference price. Medicare [bundles some items](https://med.noridianmedicare.com/web/jea/provider-types/opps/opps-payment-status-indicators) into another payment, so a direct comparison can mislead. |
| Code conflict | Use the rule in force on the service date, and respect [exceptions](https://www.cms.gov/Outreach-and-Education/MLN/Educational-Tools/MLN901346-How-to-use-the-Medicare-NCCI/ncci-medicare/chapter_2_using_the_ncci_tools/) that allow both codes. Both lines must have the same service date. When a rule allows a modifier, M1 or M2 on either line excuses the pair; when it does not, nothing does. |

## What is stored

| Data | Public demo | Local development |
|---|---|---|
| Sample bills and precomputed findings | Kept; the same for every visitor | Kept |
| Visitor cases, chats and letters | Deleted after 7 days | Until the developer deletes them |
| Uploaded files | Not accepted | Until the developer deletes them |
| Audit log | 30 days, with no document text | Same |
| Application logs | IDs, timings and error types only | Same |

The visitor can delete a case at any time. Deletion covers the database records, files and cached results made for that case.

## Main records

`sessions` → `cases` → `documents`, `extractions`, `audits`, `letters`, `approvals`, `messages`, `jobs`, `case_events`

- Every line item stores its page and position. Every finding links to the line items it relies on.
- Money is stored as whole cents, never as floating-point numbers.
- An approval stores a hash of the exact letter text.
- Extractions record the pipeline, model and prompt versions. Audits record the rules version.

## Protection

- Every query is limited to the current session's cases, and tests confirm that one session cannot read another's.
- Files are in private buckets. The API returns them only after checking that the session owns the case; there are no shareable links.
- The Python service accepts only calls carrying the shared secret, and has a limited database role.
- Secrets live in host settings or a local `.env` file, never in Git. GitHub scans for leaked secrets and blocks pushes that contain them.
- Text in letter and chat boxes can still contain personal details, so the demo warns visitors not to enter any.
- Bill text and model output are displayed as plain text, never as HTML.

## Before any real bill is accepted

All of these are required:

1. A legal review of health-privacy and consumer-protection rules
2. A model provider agreement covering training, retention and health data
3. A security review, a deletion process and an incident plan
4. Licences for the billing codes
5. A fix or an accepted decision for each [known limit](07-security.md#known-limits) of reading documents

## Deadlines shown to users

Deadlines depend on the kind of dispute, so the app shows the source and asks the user to confirm. Two examples:

- Insurance internal appeal: [180 days](https://www.healthcare.gov/appeal-insurance-company-decision/internal-appeals/) from the denial notice
- Uninsured or self-pay bill at least $400 above the good-faith estimate: [120 days](https://www.cms.gov/files/document/gfe-and-ppdr-requirements-slides.pdf) from the bill

No single deadline is assumed for a general billing dispute with a hospital.
