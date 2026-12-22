# Status

**Start here in a new chat.** Then read [PLAN.md](PLAN.md) and any open GitHub issues and pull requests. Check Git and GitHub before trusting this file; they are more current.

**Last updated:** 2026-12-21

## Now

**Work pauses after Sprint 2.** Venu decided this on 2026-12-21. Do not build a Sprint 3 issue before Venu says so.

Merged: Sprint 0, 1A (sample generator), 1B (API core), 1D (security baseline), 2B (bill viewer) and the design change that limits what a model does. GitHub issues and pull requests show the detail. Work in progress lives in local checkouts on Venu's machine:

| Chunk | Issue | Pull request | Checkout | State |
|---|---|---|---|---|
| 1C Extraction | #4 | #6 | `.worktrees/1c-extraction` | Reads all 474 generated documents without a wrong value. Reviewers then found wrong values and a possible leak of names on tables they made by hand; being fixed with stricter rules. Its builder has seen results on the test layouts, so #15 replaces them before the benchmark. |
| Home page | #24 | #38 | `.worktrees/home` | Built from the approved mock-up; in code review, QA and UX review. Do not show it publicly before 2A and 2C are merged |
| Short windows | #36 | #37 | `.worktrees/fix` | In review. Until it is merged, one browser test sometimes fails on `main` |
| Actions update | none | #9 | | Reviewed; needs a rebase after #37, then new checks and a review |
| 2C Remaining checks | #12 | none yet | `.worktrees/2c-checks` | Accepted in review; opens after 1C is merged |
| 2A Worker | #10 | none yet | `.worktrees/2a-worker` | Review findings fixed; opens after 1C and 2C, with changes for the new design |

Venu may be running the app from `.worktrees/2b-viewer`, whose branch is merged. Ask before removing it.

## Next

1. Merge #37, #38 and #9. Review 1C again and merge #6.
2. Rebase 2C onto `main` with `git rebase --onto origin/main b6a5d67`, open its pull request and merge.
3. Rebase 2A the same way. Use the `audit.py` from 2C, adapt to the new extraction interface, run `make generate`, and update the viewer's browser fixtures, which expect a sample case to be `queued`. Then review again.
4. Deployment (2D, #14). Ask Venu before anything goes online.
5. Pause. Sprint 3 is defined in #17, #18, #26 and #29 to #35. Mock-ups for #17, #18, #29 and #30 are in `.git/vsdlc/sprint3-ux/` on Venu's machine and are not approved yet. #19 (fair share of model calls) must be merged before chat or letters go online, and before uploads are built. #25 removes an exception from the dependency scan.

`vsdlc status --pr <n>` shows the phase of a pull request.

## Decisions that are easy to miss

- Billing codes are fictional on purpose; the real ones are licensed. See [data and privacy](architecture/04-data-and-privacy.md).
- Security has high priority. See [security](architecture/07-security.md).
- Code reads every value of a bill. A model is asked only which field an unclear column holds, so a clear bill sends nothing, and an unclear one sends only heading words from a fixed list, column kinds and comparisons between columns. Venu approved this, and later the fixed list, on 2026-12-21. Finding names by pattern was tried first and missed many. Chat and letters send stored lines, totals and findings; see the [security rules](architecture/07-security.md#rules).
- Commits use a GitHub no-reply address, because the repository is public.
- The main app uses a hosted model; the fine-tuned model gets a separate demo.

## Waiting on Venu

- The Gemini 3.5 Flash-Lite daily request limit from AI Studio. The key itself is in the local `.env`; Venu was asked to replace it on 2026-12-21.
- Confirmation that the Hugging Face email is verified. The account was created on 2026-12-21, and free model hosting needs one over 30 days old.
- Kaggle account, needed for chunk 5A

Accounts for Supabase (project created, empty), Render and Vercel exist.

Never put keys in this repository, an issue or a chat.
