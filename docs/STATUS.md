# Status

**Start here in a new chat.** Then read [PLAN.md](PLAN.md) and any open GitHub issues and pull requests. Check Git and GitHub before trusting this file; they are more current.

**Last updated:** 2026-12-21

## Now

- **Sprint 0:** merged.
- **Sprint 1:** 1D is merged with the foundation. The others are built, have been reviewed, and are being fixed in local checkouts on Venu's machine.

| Chunk | Issue | Pull request | Checkout | State |
|---|---|---|---|---|
| 1A Sample generator | #2 | #8 | `.worktrees/1a-samples` | No blockers; fixing review notes that made the benchmark too easy |
| 1B API core | #3, #5 | #7 | `.worktrees/1b-api` | Two blockers and the security notes are being fixed |
| 1C Extraction | #4 | #6 | `.worktrees/1c-extraction` | Do not merge until masking is redesigned and measured |

## Next

1. For each pull request: push the fixes, answer the threads, get a second review and sign-off, then merge (`vsdlc status --pr <n>` shows the phase).
2. Start Sprint 2: 2A, 2B and 2C can run in parallel once 1B and 1C are merged.

## Decisions that are easy to miss

- Billing codes are fictional on purpose; the real ones are licensed. See [data and privacy](architecture/04-data-and-privacy.md).
- Security has high priority. See [security](architecture/07-security.md).
- Only the charge table and totals are sent to a model. Everything else stays local. Finding names by pattern was tried first and missed many.
- Commits use a GitHub no-reply address, because the repository is public.
- The main app uses a hosted model; the fine-tuned model gets a separate demo.

## Waiting on Venu

- A free Gemini API key in the local `.env` file as `GEMINI_API_KEY`, to test extraction with a real model
- Hugging Face account with a verified email; free model hosting needs an account over 30 days old
- Free daily limits shown in the Gemini and Groq dashboards
- Supabase, Render and Vercel accounts, needed for chunk 2D
- Kaggle account, needed for chunk 5A

Never put keys in this repository, an issue or a chat.
