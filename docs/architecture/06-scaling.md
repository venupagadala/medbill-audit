# 6. Scaling

**Status:** approved, 2026-12-21. User counts are planning stages, not measured capacity. Load tests decide when to move to the next stage.

## What limits the system first

1. **Hosted model requests:** the free daily limit is the tightest.
2. **Python service:** 0.1 CPU and 512 MB on free hosting.
3. **Waking time:** about a minute for a sleeping service.
4. **Database connections and storage.**

The Go API and the checks are unlikely to be the first bottleneck.

## Built in from the start

- Slow work runs as jobs, never inside a user's request.
- Services keep no state in memory or on local disk, so more copies can be added.
- Jobs can be retried safely.
- Results are cached by file content, pipeline version and model version.
- Sample findings are computed in advance and need no model call.
- Each session has a request limit, and the whole app has a daily model budget. When it runs out, saved results still work and chat explains the limit.
- Lists are paginated, and queries filter by owner using an index.

## What changes at each stage

| | 100 users | 10,000 users | 1 million users |
|---|---|---|---|
| **Hosting** | Free tiers; services may sleep | Paid, always on, with several API copies | Several regions if users need them |
| **Jobs** | Postgres queue, one worker | Same queue, several workers, a limit per user | A dedicated queue; separate extraction and agent workers |
| **Database** | One small instance | Larger instance, connection pooling | Read replicas; events and audit records partitioned by date |
| **Files** | Supabase Storage | Same, with automatic deletion | Object storage with lifecycle rules |
| **Models** | Free tier, sample bills | Paid tier with a no-training agreement | Several providers, or self-hosted fine-tuned models if cheaper |
| **Operations** | Logs and error alerts | Tracing, service targets, on-call | Dedicated security and compliance work |

We build only the first column. The others show that the design can grow without a rewrite.

Moving past the demo to real bills is a **privacy and legal step**, not only a scaling one. It must not happen just because traffic grows.

## Signals to act on

| Signal | Action |
|---|---|
| Jobs wait longer than they take to run | Add workers |
| Daily model budget runs out regularly | Improve caching, then consider a paid tier |
| Database connections stay near the limit | Reduce pool sizes, then upgrade |
| Waking time hurts the demo | Pay for one always-on service, starting with the API |

## Proof for the portfolio

Run a load test with a fake model provider, and publish the script, hardware, request rate, response times and first bottleneck. Do not claim support for any user count that was not tested.
