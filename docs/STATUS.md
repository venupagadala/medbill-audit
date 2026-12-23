# Status

**Start here in a new chat.** Then read [PLAN.md](PLAN.md) and any open GitHub issues and pull requests. Check Git and GitHub before trusting this file; they are more current.

**Last updated:** 2026-12-22

## Now

**Work pauses after Sprint 2.** Venu decided this on 2026-12-21. Do not build a Sprint 3 issue before Venu says so.

Merged: Sprint 0, 1A (sample generator), 1B (API core), 1C (bill reading and the duplicate check), 1D (security baseline), 2B (bill viewer), 2C (all four checks) and the design change that limits what a model does. GitHub issues and pull requests show the detail. Work in progress lives in local checkouts on Venu's machine:

| Chunk | Issue | Pull request | Checkout | State |
|---|---|---|---|---|
| 2A Worker | #10 | none yet | `.worktrees/2a-worker` | Correctness and security reviews passed. The four checks are being connected, then the pull request opens |
| Home page, "Find it yourself" | #24 | #38 | `.worktrees/home` | Venu chose this design on 2026-12-21. Being built on the branch of #38, whose first design it replaces. Do not show it publicly before 2A and 2C are merged |
| 2D Deployment files | #14 | #51 | `.worktrees/2d-deploy` | Reviewed; findings fixed locally. #52 must be merged before the site is public. Nothing is online; [the runbook](RUNBOOK.md) holds the steps for Venu. Some criteria can only be shown on the live site |

Venu may be running the app from `.worktrees/2b-viewer`, whose branch is merged. Ask before removing it.

## Next

1. Connect the four checks to the worker (2A), open its pull request and merge.
2. Finish the home page (#24) and merge #38. Then give the bill page the same header (#43).
3. Deployment (2D, #14). Ask Venu before anything goes online.
4. Pause. Sprint 3 is defined in #17, #18, #26 and #29 to #35. Mock-ups for #17, #18, #29 and #30 are in `.git/vsdlc/sprint3-ux/` on Venu's machine and are not approved yet. #19 (fair share of model calls) must be merged before chat or letters go online, and before uploads are built. #25 removes an exception from the dependency scan. Small follow-ups: #41 (scrolling in short windows), #46 (a charge left unclear although the total confirms it), #47 (Retry button on a failed case) and #48 (one more reason to lower confidence).

**Before any real bill is read:** fix the first four criteria and AC12 of #42, or ask Venu to accept them. The builder of 1C has seen results on the test layouts, so #15 replaces them before the benchmark.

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
