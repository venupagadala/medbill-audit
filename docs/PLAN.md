# Sprint plan

Work is split into chunks that one agent can finish and one reviewer can check. Chunks in the same sprint do not depend on each other, so they run in parallel. For current progress, see [STATUS.md](STATUS.md).

**Target:** sprints 1 to 4 while the 2x usage offer lasts, until Jan 3, 2027, 4pm PT. This is a target, not a promise.

## Sprint 0: foundation

Contract, database schema, fictional codes, first sample, CI and agent rules.

## Sprint 1: independent parts

| Chunk | Delivers | Area |
|---|---|---|
| 1A Sample generator | Many layouts, planted errors, valid repeats, clean bills and answer keys | `data/` |
| 1B API core | Sessions, cases, job queue, audit log, clean-up | `services/api/` |
| 1C Extraction and duplicates | PDF to structured lines with evidence, masking, duplicate check | `services/ai/` |
| 1D Security baseline | Dependency scans, secret protection, branch protection | `.github/` |

**Done when:** each part passes `make verify` alone.

## Sprint 2: first working slice, live

| Chunk | Delivers | Needs |
|---|---|---|
| 2A Worker | Python claims jobs, saves results and events; Go wakes it; failed cases can be retried; sample results are computed in advance | 1B, 1C |
| 2B Bill viewer | Choose a sample, watch progress, see findings highlighted on the page | 1B |
| 2C Remaining checks | EOB mismatch, high price, code conflict | 1C |
| 2D Deployment | Vercel, Render and Supabase, with secrets, limited roles for both services, enforced encryption and a limit on new sessions | 2A, 2B, accounts |

**Done when:** a visitor opens the public link and sees findings on a sample bill.

## Sprint 3: agent and disputes

| Chunk | Delivers | Needs |
|---|---|---|
| 3A Agent and chat | Our own tool loop, limits, answers checked against evidence | 2A |
| 3B Letters and approval | Draft, edit, approve the exact text, download | 2A |
| 3C Review and tracking | Confirm unclear fields; record deadline and outcome | 2B |
| 3D Local uploads | Upload synthetic files in local development; refused everywhere else | 2A, 2B |

**Done when:** a visitor can go from a sample bill to an approved letter.

## Sprint 4: proof

| Chunk | Delivers | Needs |
|---|---|---|
| 4A Benchmark | Fixed 100-bill test set, one command, saved results, attack samples | 1A, 2C, 3A |
| 4B Training pipeline | Training data of unfamiliar table columns, LoRA script, scoring with the same code | 1A, 1C |
| 4C Load test | Script, response times, first bottleneck | 2D |
| 4D Security review | Whole app checked against the threat table | 3A to 3C |

**Done when:** every published number comes from a saved run.

## Sprint 5: trained model and launch

| Chunk | Delivers | Needs |
|---|---|---|
| 5A Fine-tuning | Trained model compared with its untuned version and a hosted model; the whole pipeline with and without a model | 4A, 4B, Kaggle |
| 5B Model demo | Hugging Face page with saved examples | 5A |
| 5C Launch polish | Monitoring, accessibility, README with measured results | 4A to 4D |

## How a chunk is completed

1. A GitHub issue states the problem, the acceptance criteria and what is out of scope.
2. One agent builds it in its own worktree and branch. `make verify` must pass.
3. A different agent reviews it. Security-sensitive changes also get a security review.
4. Fixes are made, CI passes, and the pull request is squash-merged.
5. `docs/STATUS.md` is updated.

To keep the pace up, only high-severity problems, missed criteria and out-of-scope changes hold a merge. Everything else becomes a follow-up issue.
