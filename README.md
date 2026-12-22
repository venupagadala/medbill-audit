# medbill-audit

An AI-assisted web app that checks US medical bills for likely errors and helps patients dispute them.

**Status:** the architecture is approved and the foundation is being built. There is no working app yet.

> **Continuing in a new chat?** Read [docs/STATUS.md](docs/STATUS.md) first, then the [sprint plan](docs/PLAN.md).

## The problem

US medical bills are confusing and can contain mistakes, and many people pay them without checking. This app helps a patient understand a bill, find likely errors and dispute them.

## What the user does

1. Chooses a sample bill and the matching insurance statement (EOB, explanation of benefits), or uploads them in local development.
2. Sees each possible problem highlighted on the document.
3. Asks questions such as "why was I charged for this?"
4. Reviews and edits a drafted dispute letter.
5. Tracks the dispute, its deadline and its outcome.

Example: the app matches a bill to its EOB, finds a $240 charge that does not agree, drafts a dispute letter and waits for the user's approval.

## Project goals

- Solve a real problem with a product people could use.
- Show frontend, backend and AI engineering skills in one project, for an AI engineer portfolio.
- Include real model training, not only calls to a hosted model.
- Include an agent whose loop and tools are built in this project.
- Use only free tiers.
- Take about 3 months.

## Decided

- The product is a medical bill checker, built as a hosted full-stack web app.
- The repository name is `medbill-audit`.
- The architecture is planned carefully, including how it scales, before application code is written.
- Version 1 checks itemized hospital outpatient and emergency-room bills only.
- The public demo offers sample bills only. Uploads work only in local development, with synthetic files.

See [users and scope](docs/architecture/01-scope.md) for the reasons and the full list of what is in and out.

## Principles

- Ordinary, tested code reads the values, does the math and applies the rules. AI helps where code falls short: unfamiliar table headings, questions and letters.
- Every finding points to its evidence on the bill.
- Findings are "possible errors", never certainties. The app says when it is not sure.
- Nothing is sent without the user's approval.
- Sample data only: no real patient documents in this repository or in the public demo.
- This project does not provide medical or legal advice.

## Stack (approved)

| Part | Choice |
|---|---|
| Frontend | Next.js and TypeScript on Vercel: document viewer with highlights, live agent progress, letter editor, case tracker |
| Backend | Go API on Render: login, uploads, background jobs, audit log |
| Database and files | Supabase (Postgres and storage) |
| AI service | Python: extraction, agent and its tools |
| Hosted models | Gemini or Groq free tier, behind one interface so they can be swapped |
| Trained model | Small open model such as Qwen, fine-tuned with LoRA on Kaggle or Colab GPUs, published on Hugging Face |

Free-tier limits change, so check the current ones before choosing.

## Proposed checks

| Check | How it works |
|---|---|
| Duplicate charges | Same code, date and amount billed more than once |
| Insurance mismatch | Bill compared with the patient responsibility on the EOB |
| High price | Charge compared with a reference price table, modelled on public Medicare data |
| Billing-code conflict | Codes that should not be billed together, using rules modelled on CMS code pairs (NCCI) |

The project uses invented codes, rules and prices, because the real code sets are licensed. See [data and privacy](docs/architecture/04-data-and-privacy.md).

A repeated charge or a price above Medicare is not proof of an error: some repeats are valid, and private prices are often higher. The wording must reflect that.

## Plan

The work is split into sprints of independent chunks: see the [sprint plan](docs/PLAN.md) and the [current status](docs/STATUS.md).

## Measuring quality

Build synthetic bills with known, planted errors, and keep the test set separate from the training data. Measure:

- extraction accuracy for each field
- planted errors caught, and false alarms
- time and cost per bill
- the fine-tuned model against the untuned model and a hosted model, on table columns that code cannot identify
- the whole pipeline with and without a model

Portfolio summary, to fill in with measured results only:

> Built a full-stack AI app that audits medical bills and drafts disputes; fine-tuned a model that understands unfamiliar bill tables to X% accuracy and caught Y% of planted errors on a 100-bill benchmark.

## Risks

- **Privacy:** some free AI tiers may train on what they receive, so the public version uses only the sample bills provided. Real bills would need a private model, a security design and a review of the health-privacy rules that apply.
- **Billing-code licences:** CPT codes and UB-04 revenue codes are licensed, and so are CMS files that contain them. Do not commit or show them without permission.
- **Realism:** good results on synthetic bills may not carry over to real ones. Say so when reporting results.
- **Similar products exist:** do not claim the idea is new. The strengths here are evidence-linked findings, a trained model and an open benchmark.

## Architecture

These topics were planned in order, with each decision and its reason recorded in `docs/`:

1. **Users and scope:** what version 1 does and leaves out.
2. **Main flow:** from uploading a bill to getting a dispute letter.
3. **System parts:** frontend, API, AI service and database, and how they communicate.
4. **Data and privacy:** what is stored, for how long and how it is protected.
5. **AI and testing:** models, training and how accuracy is measured.
6. **Scaling:** background jobs, caching, cost limits, and what changes at 100, 10,000 and 1 million users.

**Progress:** all six are approved: [scope](docs/architecture/01-scope.md), [main flow](docs/architecture/02-main-flow.md), [system parts](docs/architecture/03-system-parts.md), [data and privacy](docs/architecture/04-data-and-privacy.md), [AI and testing](docs/architecture/05-ai-and-testing.md), [scaling](docs/architecture/06-scaling.md). [Security](docs/architecture/07-security.md) was added as a priority for every change.

## Ideas considered

| Idea | Why it was not chosen |
|---|---|
| Agent that turns bug reports into failing tests | A developer tool with little model training |
| In-browser AI data analyst | Strong on training, but less of a real-world product |
| Scam checker | Good product and easy to share; the closest alternative |
| Local paperwork agent using MCP | Users must install it; this project grew out of its medical bill example |

## Development setup

You need Node 22, pnpm, Go 1.27.5 or later, uv and Docker (running).

```bash
make setup
make verify
```

`make verify` checks generated files, starts a local Postgres, and runs every lint, type check and test, including browser tests. It must pass before a merge.

To run the app, use one terminal for each command, then open http://localhost:3000:

```bash
make dev-api
make dev-web
```

After changing `contracts/openapi.yaml`, a sample's `source.json`, or how bills are read or checked, run `make generate`. The last one updates each sample's `results.json`.

Cases made from the samples use those saved results. `make dev-ai` is only for bills without them. It needs no key: with `GEMINI_API_KEY` set, it may also ask a model about table columns that code cannot name.

| Folder | Contents |
|---|---|
| `apps/web` | Next.js interface |
| `services/api` | Go API and database migrations |
| `services/ai` | Python service for extraction, checks and the agent |
| `contracts` | The API and data formats; types are generated from here |
| `data` | Fictional codes, sample bills and expected findings |
