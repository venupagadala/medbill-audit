# Status

**Start here in a new chat.** Then read [PLAN.md](PLAN.md) and any open GitHub issues and pull requests. Check Git and GitHub before trusting this file; they are more current.

**Last updated:** 2026-12-23

## Now

**Work pauses after Sprint 2.** Venu decided this on 2026-12-21. Do not build a Sprint 3 issue before Venu says so.

Merged: Sprint 0, all of Sprint 1, and from Sprint 2 the worker (2A), the bill viewer (2B), all four checks (2C), the home page "Find it yourself" (#24), its small points (#52, #53), the same header on the bill page (#43) and the deployment files (2D, #51). GitHub issues and pull requests show the detail.

**Nothing is online.** #14 stays open: the steps are in [the runbook](RUNBOOK.md). Some of its criteria can only be shown on the live site.

Venu may be running the app from `.worktrees/2b-viewer`, whose branch is merged. Ask before removing it.

## Next

1. Deployment (#14). Venu approved it on 2026-12-23. Venu does the steps that need a password or a sign-in; see the runbook. From then on, each commit on `main` goes online.
2. Pause. Sprint 3 is defined in #17, #18, #26 and #29 to #35. Mock-ups for #17, #18, #29 and #30 are in `.git/vsdlc/sprint3-ux/` on Venu's machine and are not approved yet. #19 (fair share of model calls) must be merged before chat or letters go online, and before uploads are built. #25 removes an exception from the dependency scan. Small follow-ups: #41 (scrolling in short windows), #46 (a charge left unclear although the total confirms it), #47 (Retry button on a failed case), #48 (one more reason to lower confidence), #54 (stricter check of the API's database login), #55 (test gaps), #56 (keep the old session until the new one is accepted), #59 (sideways scrolling of a bill with doubled text), #62 (marked lines in forced colours), #63 (say sooner that a bill does not load) and #65 (small focus and large-text points of the home page).

**Before any real bill is read:** fix the first four criteria and AC12 of #42, or ask Venu to accept them. The builder of 1C has seen results on the test layouts, so #15 replaces them before the benchmark.

`vsdlc status --pr <n>` shows the phase of a pull request.

## Decisions that are easy to miss

- Billing codes are fictional on purpose; the real ones are licensed. See [data and privacy](architecture/04-data-and-privacy.md).
- Security has high priority. See [security](architecture/07-security.md).
- Code reads every value of a bill. A model is asked only which field an unclear column holds, so a clear bill sends nothing, and an unclear one sends only heading words from a fixed list, column kinds and comparisons between columns. Venu approved this, and later the fixed list, on 2026-12-21. Finding names by pattern was tried first and missed many. Chat and letters send stored lines, totals and findings; see the [security rules](architecture/07-security.md#rules).
- Commits use a GitHub no-reply address, because the repository is public.
- The main app uses a hosted model; the fine-tuned model gets a separate demo.

## Waiting on Venu

- The Gemini 3.5 Flash-Lite daily request limit from AI Studio. The key itself is in the local `.env`; Venu decided on 2026-12-23 to keep it.
- Confirmation that the Hugging Face email is verified. The account was created on 2026-12-21, and free model hosting needs one over 30 days old.
- Kaggle account, needed for chunk 5A

Accounts for Supabase (project created, empty), Render and Vercel exist.

Never put keys in this repository, an issue or a chat.
