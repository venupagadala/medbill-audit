# Status

**Start here in a new chat.** Then read [PLAN.md](PLAN.md) and the GitHub issues for the current sprint. Check Git and GitHub before trusting this file; they are more current.

**Last updated:** 2026-12-21

## Now

- **Sprint 0:** built; its pull request is waiting to merge.
- **Sprint 1:** 1A, 1B and 1C are being built in parallel, each in `.worktrees/<chunk>` on its own branch.

## Next

1. Merge the foundation.
2. Move each Sprint 1 branch onto `main`, then review and merge it. They were started from `feat/foundation`, so use `git rebase --onto origin/main <foundation commit>` before the first push.
3. Start Sprint 2.

## Decisions that are easy to miss

- Billing codes are fictional on purpose; the real ones are licensed. See [data and privacy](architecture/04-data-and-privacy.md).
- Security has high priority. See [security](architecture/07-security.md).
- Commits use a GitHub no-reply address, because the repository is public.
- The main app uses a hosted model; the fine-tuned model gets a separate demo.

## Waiting on Venu

- Hugging Face account with a verified email; free model hosting needs an account over 30 days old
- Free daily limits shown in the Gemini and Groq dashboards
- Supabase, Render and Vercel accounts, needed for chunk 2D
- Kaggle account, needed for chunk 5A

Never put keys in this repository, an issue or a chat.
