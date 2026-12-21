# Status

**Start here in a new chat.** Then read [PLAN.md](PLAN.md) and any open GitHub issues and pull requests. Check Git and GitHub before trusting this file; they are more current.

**Last updated:** 2026-12-21

## Now

- **Sprint 0:** built; its pull request is waiting to merge.
- **Sprint 1:** 1D is in the foundation. The others are being built in parallel, in local checkouts on Venu's machine. Their acceptance criteria are in `.worktrees/briefs/` until they become GitHub issues.

| Chunk | Branch | Checkout |
|---|---|---|
| 1A | `feat/sample-generator` | `.worktrees/1a-samples` |
| 1B | `feat/api-core` | `.worktrees/1b-api` |
| 1C | `feat/extraction` | `.worktrees/1c-extraction` |

## Next

1. Merge the foundation.
2. Move each Sprint 1 branch onto `main`, then review and merge it. They were started from `feat/foundation`, so use `git rebase --onto origin/main 918077a` before the first push.
3. Start Sprint 2.

## Decisions that are easy to miss

- Billing codes are fictional on purpose; the real ones are licensed. See [data and privacy](architecture/04-data-and-privacy.md).
- Security has high priority. See [security](architecture/07-security.md).
- Commits use a GitHub no-reply address, because the repository is public.
- The main app uses a hosted model; the fine-tuned model gets a separate demo.

## Waiting on Venu

- Whether agents may push branches, open issues and pull requests, and merge without asking each time (`autonomy` in `.vsdlc/repo.json`, now `L0`)
- Hugging Face account with a verified email; free model hosting needs an account over 30 days old
- Free daily limits shown in the Gemini and Groq dashboards
- Supabase, Render and Vercel accounts, needed for chunk 2D
- Kaggle account, needed for chunk 5A

Never put keys in this repository, an issue or a chat.
