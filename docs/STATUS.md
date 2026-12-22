# Status

**Start here in a new chat.** Then read [PLAN.md](PLAN.md) and any open GitHub issues and pull requests. Check Git and GitHub before trusting this file; they are more current.

**Last updated:** 2026-12-21

## Now

Sprint 0, 1A (sample generator) and 1D (security baseline) are merged. GitHub issues and pull requests show the detail. Work in progress lives in local checkouts on Venu's machine:

| Chunk | Issue | Pull request | Checkout | State |
|---|---|---|---|---|
| 1B API core | #3, #5 | #7 | `.worktrees/1b-api` | Reviews are clean; one last fix to the clean-up of expired data, then sign-off |
| 1C Extraction | #4 | #6 | `.worktrees/1c-extraction` | Do not merge until masking is redesigned and measured on bills its builder has not seen |
| 2B Bill viewer | #11 | none yet | `.worktrees/2b-viewer` | Being built on the 1B branch, from commit `5b20a8a` |
| 2A Worker | #10 | | | Starts when 1B and 1C are merged |
| 2C Remaining checks | #12 | | | Starts when 1C is merged |

## Next

For each pull request: push the fixes, answer the threads, get a second review and sign-off, then merge. `vsdlc status --pr <n>` shows the phase. A branch started from an unmerged branch is moved with `git rebase --onto origin/main <start commit>`.

## Decisions that are easy to miss

- Billing codes are fictional on purpose; the real ones are licensed. See [data and privacy](architecture/04-data-and-privacy.md).
- Security has high priority. See [security](architecture/07-security.md).
- Only the charge table and totals are sent to a model. Everything else stays local. Finding names by pattern was tried first and missed many.
- Commits use a GitHub no-reply address, because the repository is public.
- The main app uses a hosted model; the fine-tuned model gets a separate demo.

## Waiting on Venu

- The Gemini 3.5 Flash-Lite daily request limit from AI Studio. The key itself is in the local `.env`; Venu was asked to replace it on 2026-12-21.
- Hugging Face account with a verified email; free model hosting needs an account over 30 days old
- A Supabase project, needed for chunk 2D. Render and Vercel accounts exist.
- Kaggle account, needed for chunk 5A

Never put keys in this repository, an issue or a chat.
