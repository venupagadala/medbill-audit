# Status

**Start here in a new chat.** Then read [PLAN.md](PLAN.md) and any open GitHub issues and pull requests. Check Git and GitHub before trusting this file; they are more current.

**Last updated:** 2026-12-22

## Now

Merged: Sprint 0, 1A (sample generator), 1B (API core), 1D (security baseline), 2B (bill viewer) and the design change that limits what a model does. GitHub issues and pull requests show the detail. Work in progress lives in local checkouts on Venu's machine:

| Chunk | Issue | Pull request | Checkout | State |
|---|---|---|---|---|
| 1C Extraction | #4 | #6 | `.worktrees/1c-extraction` | Being rebuilt so that code reads the values and a model is asked only about unclear columns. The version before it rejected headings that were not on its list. Its builder has seen results on the test layouts, though not the reasons for each failure, so #15 replaces them before the benchmark. |
| Home page | #24 | none yet | | Venu approved the mock-up; built next. Do not show it publicly before 2A and 2C are merged |
| 2C Remaining checks | #12 | none yet | `.worktrees/2c-checks` | Accepted in review; opens after 1C is merged |
| 2A Worker | #10 | none yet | `.worktrees/2a-worker` | Review findings fixed; opens after 1C and 2C, with changes for the new design |
| Sprint 3 | see the open issues | | | Being defined by the product owner |

Venu may be running the app from `.worktrees/2b-viewer`, whose branch is merged. Ask before removing it.

## Next

1. Review 1C against the new security rule 2 and measure it on the test layouts, then merge #6.
2. Rebase 2C onto `main` with `git rebase --onto origin/main b6a5d67`, open its pull request and merge.
3. Rebase 2A the same way. Use the `audit.py` from 2C, adapt to the new extraction interface, run `make generate`, and update the viewer's browser fixtures, which expect a sample case to be `queued`. Then review again.
4. Deployment (2D, #14). Ask Venu before anything goes online.
5. Before uploads are built: #17 (limits for large PDFs) and #19 (fair share of model calls). #18 lets a visitor end their session, and #26 lets them confirm unclear values. #15 replaces the test layouts before the benchmark. #25 removes an exception from the dependency scan.

`vsdlc status --pr <n>` shows the phase of a pull request.

## Decisions that are easy to miss

- Billing codes are fictional on purpose; the real ones are licensed. See [data and privacy](architecture/04-data-and-privacy.md).
- Security has high priority. See [security](architecture/07-security.md).
- Code reads every value of a bill. A model is asked only which field an unclear column holds, so a clear bill sends nothing, and an unclear one sends only headings, column kinds and comparisons between columns. Venu approved this on 2026-12-21. Finding names by pattern was tried first and missed many. Chat and letters send stored lines, totals and findings; see the [security rules](architecture/07-security.md#rules).
- Commits use a GitHub no-reply address, because the repository is public.
- The main app uses a hosted model; the fine-tuned model gets a separate demo.

## Waiting on Venu

- The Gemini 3.5 Flash-Lite daily request limit from AI Studio. The key itself is in the local `.env`; Venu was asked to replace it on 2026-12-21.
- Confirmation that the Hugging Face email is verified. The account was created on 2026-12-21, and free model hosting needs one over 30 days old.
- Kaggle account, needed for chunk 5A

Accounts for Supabase (project created, empty), Render and Vercel exist.

Never put keys in this repository, an issue or a chat.
