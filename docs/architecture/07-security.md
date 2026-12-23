# 7. Security

**Status:** approved as a priority, 2026-12-21. Applies to every change.

Medical bills contain names, addresses, birth dates, account numbers and health details. Version 1 uses only fictional ones, but the system is built **as if every bill were real**. This does not make it ready for real bills, or compliant with any health-privacy law. The conditions for that are in [data and privacy](04-data-and-privacy.md#before-any-real-bill-is-accepted).

## Rules

1. **Collect less.** Patient name, address, birth date and member number are never extracted, stored or logged. The contract has no fields for them.
2. **Send only what is needed** to a model:
   - **Reading a document:** nothing, when code recognises every column of the charge table. Otherwise, only a description of its columns: heading words that are on a fixed list of billing terms, the kind of value each column holds (such as date or amount), and comparisons between columns from a fixed list, such as "never larger than column 4". The list is kept in one place in the code and holds only words that are common on bills. Any other heading word is replaced by a fixed mark, and a column with no listed word in its heading is not asked about. A column whose heading is about a person is asked about, or read, only when it holds amounts. Adding a word to the list needs a security review. **No value from the document is ever sent**, and nothing is said about the values, such as a range or a length, because an unclear column could hold a birth date or a member number. All values, totals and header details are read locally. A text value that contains a personal detail is marked unclear and not stored, so it cannot reach chat or letters later. If a table seems to be there but cannot be recognised, nothing is sent and the case fails with a clear reason. A bill with no charge table is reported as not itemized.
   - **Chat and letters:** the stored lines, totals and findings, which hold no patient identity, and the user's own question with personal details masked. Account and claim numbers are filled into letters by code and never sent.
3. **Deny by default.** Every route needs a session unless the contract says otherwise, and every query is limited to that session.
4. **Treat documents and model output as untrusted.** Neither can choose a tool, approve a letter or produce HTML.
5. **A person approves.** Only the user can approve a letter, and only its exact text.

## Known limits

Acceptable only while every document is fictional:

- A heading word is sent only if it is on the fixed list of billing words. A name that is also such a word, for example Fee or Day, can be sent if it stands where a heading would.
- Patient details are recognised in English only, by their labels and their form. A name that is not recognised can be stored in a description, or as the provider or plan when it stands without a label above the charges beside a word such as Health or Medical. A name printed after "Plan:" or "Insurer:" can be stored too.
- A two-letter modifier or an all-digit code written inside a description is not noticed.
- Text that is hidden under a shape, clipped or close to the colour of its background is read like any other.

More limits are at the top of `services/ai/src/medbill_ai/table.py` and `pdf.py`, and in [issue #42](https://github.com/venupagadala/medbill-audit/issues/42).

## Threats and controls

| Threat | Control | Built in |
|---|---|---|
| One visitor reads another's case | Random session tokens, stored only as hashes; owner check in every query; returns "not found", never "forbidden" | Chunk 1B |
| Personal details reach a model provider | No value from a document is sent for reading: only heading words from a fixed list, column kinds and comparisons between columns, and only when a column is unclear. Text with a personal detail is not stored. Masking for chat and letters. Tested with fictional details; public demo has samples only | Chunk 1C |
| Personal details in logs | Logs hold IDs, timings and error types; a test checks for leaked text | Chunks 1B, 1C |
| Instructions hidden in a bill | Fixed tools and limits; output checked against stored data; attack samples in the benchmark | Chunks 1C, 3A, 4A |
| A harmful PDF | Size, page and time limits; no uploads in the public demo | Chunk 1C |
| The AI service is compromised | Limited database role: cannot approve, read sessions or change the audit log | Done |
| Someone else calls the internal endpoints | Secret compared in constant time; calls carry no bill data | Chunks 1B, 2A |
| Abuse or cost attacks | Request size limits, a case limit per session, a daily model budget. When hosted, limits on new sessions: per visitor each hour and day, per IPv6 /48 each day, and in total each day. The visitor and /48 counts are forgotten at a restart, so a determined caller can still use up the total. The AI service closes a connection whose request does not fully arrive in time | Chunks 1B, 2A, 2D |
| Injected web content | Text rendered as plain text; content security policy | Chunk 2B |
| Leaked secrets | GitHub secret scanning and push protection; secrets only in host settings | Sprint 1 |
| Vulnerable or tampered dependencies | Lock files, weekly updates, vulnerability scans, pinned CI actions | Sprint 1 |

## Review

- A change to sessions, access control, masking, what is sent to a model, approvals, secrets or database permissions needs a security review before merge, by an agent that did not write it.
- A high-severity finding blocks the merge.
- Before the public launch, the whole app gets one security review against this table.
