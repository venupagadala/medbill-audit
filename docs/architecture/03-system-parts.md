# 3. System parts

**Status:** approved, 2026-12-21. Hosting limits checked 2026-12-21; recheck them before deploying.

```mermaid
flowchart LR
    B[Browser] --> W[Next.js on Vercel]
    B -->|HTTPS and JSON| G[Go API on Render]
    G --> P[(Supabase Postgres)]
    G --> S[(Supabase Storage)]
    G -->|wake-up call with a secret| A[Python AI service on Render]
    A --> P
    A --> S
    A --> M[Hosted model]
    C[Scheduled sweeper] -->|retry stranded jobs| G
```

## Who owns what

| Part | Owns | Does not do |
|---|---|---|
| Next.js | Document viewer, findings, chat, letter editor, case tracker | Business rules or direct database access |
| Go API | Sessions, access control, cases, uploads, job creation, approvals, audit log, database migrations | Call AI models or run checks |
| Python service | Extraction, the four checks, the agent and its tools | Approve letters or decide who can access a case |
| Postgres | All records and the job queue | Business rules |
| Storage | Bill, EOB and letter files, in private buckets | Public file links |

The checks exist only in Python. The main pipeline and the agent call the same functions, so they cannot disagree.

## Decisions

| Decision | Reason | Cost |
|---|---|---|
| Two backend services, Go and Python | Go suits the product API; Python has the document and AI libraries. It also shows both skills. | Two deployments and a shared contract |
| Job queue in a Postgres table, claimed with `FOR UPDATE SKIP LOCKED` | No extra service, and a case and its job are saved in one transaction | Not built for very high job volume |
| Go **wakes** Python over HTTP after saving a job | A sleeping free service cannot poll, and a database change cannot wake it | Needs a sweeper for missed calls |
| Sample results are **computed in advance** and stored | The public demo has only samples, so findings can appear without waiting for the Python service | Must be regenerated when the pipeline changes |
| The browser polls for progress | Simple, and survives restarts; events are stored as they happen | Slightly less immediate than streaming |
| One OpenAPI file for the HTTP contract, bills and findings | Types for TypeScript, Go and Python are generated from one source | A generation step in CI |
| Extracted bills and audit results are stored as JSON documents in the contract's format | They are always read and replaced as a whole | Reports across many bills would need extra tables |

## How a job runs

1. Go saves the case and a `queued` job in one transaction.
2. Go calls the Python service's wake-up address with a shared secret. The call carries no bill data.
3. Python claims the job with a time-limited lease, and records an event at each step.
4. Results are saved under a key made from the job and step, so a retry replaces them rather than duplicating them.
5. If Python stops, the lease expires. The sweeper asks Go to wake Python again.
6. A temporary problem, such as a busy model, puts the job back in the queue. It is tried again after 1 minute, then after 5. A bill that cannot be read fails at once.
7. After three failed attempts, the job is marked `failed` with a reason the user can understand. The user can then retry, which repeats the step that failed.
8. When a document needs the model and the model cannot answer, nothing is saved for that document and the case fails with a reason, so that a retry asks again. This happens at once when the daily limit (UTC) is reached or the error is permanent, and after the third attempt when the model is still busy. When no model is set, the fields it would have settled stay unclear and the user is asked about them.

A sample with a `results.json` file skips all of this: Go saves those results with the new case, without a job. `make generate` computes the file with the same Python code, without a model, and `make verify` fails when it is out of date.

### Locking rule for the Python worker

A worker that locks a job and then touches its case can deadlock with a deletion or the sweep. This was reproduced, so follow this order:

1. **Claim** in a transaction that touches only `app.jobs`: use `FOR UPDATE SKIP LOCKED`, add one to `attempts`, set the lease, and commit. Renewing a lease also touches only `app.jobs`, but does **not** change `attempts`; it applies only while the job is `running` with the claimed value.
2. **Write results** in a second transaction. Lock the case first with `FOR NO KEY UPDATE`, then the job with `FOR UPDATE`. Continue only if the job is still `running` with the `attempts` value from the claim. Otherwise another worker has taken over, so write nothing. This covers every row that belongs to the case, including events.

The worker never creates jobs. An `extract` job goes on to run the checks when nothing is unclear. The Go API creates a `check` job only after the user confirms unclear fields.

The Python service uses its own database role, limited to what jobs need: case status, extractions, audits, letters, messages and events. It cannot write approvals or audit records.

## Free hosting limits that shape this design

| Service | Limit | Effect |
|---|---|---|
| [Render free](https://render.com/docs/free) | 512 MB memory, 0.1 CPU; sleeps after 15 minutes; about 1 minute to wake | No local model or heavy OCR. The interface must show a waking state. |
| Render free | 750 hours a month shared by all services; no private networking for free services | Both services cannot stay awake all month. The Python address is public, so the secret is required. |
| [Vercel Hobby](https://vercel.com/docs/plans/hobby) | Personal, non-commercial use only | Fine for a portfolio; a commercial launch needs a paid plan. |
| [Supabase free](https://supabase.com/pricing) | 500 MB database, 1 GB files, two active projects; pauses after a week idle | Keep sample files small. Restoring a paused project is part of the runbook. |
| [Supabase connections](https://supabase.com/docs/guides/database/connecting-to-postgres) | The direct connection is IPv6-only | Use the session pooler, with small connection pools. |

If the Python service is too slow at 0.1 CPU, the fallback is Google Cloud Run, which normally needs a billing account.

## Still to confirm

- Whether Render asks for a card at signup
- Whether `pg_cron` and `pg_net` work on the free Supabase plan. If not, a scheduled GitHub Actions job runs the sweeper.

## Repository layout

```text
apps/web/          Next.js
services/api/      Go API and migrations
services/ai/       Python extraction, checks and agent
contracts/         OpenAPI file and generated Python types
data/              Fictional codes, sample generator and answer keys
bench/             Benchmark runner and saved results
training/          Fine-tuning code
docs/              Architecture and decisions
```

Each folder can be worked on separately once `contracts/` is agreed.
