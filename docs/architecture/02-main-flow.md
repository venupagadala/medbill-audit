# 2. Main flow

**Status:** approved, 2026-12-21

```mermaid
flowchart TD
    A[Choose a sample, or upload in local development] --> B[Validate the file and create a case]
    B --> C[Extract line items and page positions]
    C --> D{Itemized?}
    D -- No --> E[Draft a request for an itemized bill]
    D -- Yes --> F{Totals add up and fields are valid?}
    F -- No --> G[Ask the user to confirm the unclear fields]
    G --> H[Run the checks]
    F -- Yes --> H
    H --> I[Show findings with evidence]
    I --> J[Ask questions]
    I --> K[Draft a dispute letter]
    J --> K
    K --> L[User edits and approves]
    L --> M[Download the letter and track the case]
```

## Case states

| State | Meaning | Next states |
|---|---|---|
| `queued` | Waiting to be processed | `extracting`, `checking` when only the checks are repeated, `failed` |
| `extracting` | Reading the documents | `needs_review`, `checking`, `not_itemized`, `failed` |
| `needs_review` | The user must confirm unclear fields | `checking` |
| `checking` | Running the checks | `ready`, `failed` |
| `not_itemized` | No line items; an itemized bill is needed | `closed` |
| `ready` | Findings are available | `disputing`, `closed` |
| `disputing` | The user says they sent the letter | `closed` |
| `failed` | Processing stopped; the reason is shown | `queued`, `closed` |
| `closed` | Finished, with an outcome recorded | none |

## Rules

- **Checks never use an unconfirmed value.** If a field is unclear, dependent checks wait for the user or report that they could not run.
- **"No findings" is not "no errors".** The result lists which checks ran, which could not, and why.
- **Unreadable values are left out, not guessed.** The field is missing from the bill and listed as unclear.
- **A failed question or letter draft does not fail the case.** The user sees an error event and can try again.
- **Each step can be retried** without creating duplicate findings or letters.
- **Approval applies to exact text.** Editing an approved letter removes the approval.
- **Letters use findings, not free invention.** Amounts, dates and codes are filled in from stored data; the model writes only the wording around them.
