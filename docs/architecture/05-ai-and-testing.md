# 5. AI and testing

**Status:** approved, 2026-12-21. Model and service limits checked 2026-12-21; items marked *unconfirmed* must be checked in the account itself.

## Extraction

1. Read words and their positions from the PDF. Scanned pages go through OCR first.
2. Number the lines, keep the table layout, and send only the charge table and totals to a model, with personal details masked. See [security](07-security.md#rules).
3. The model returns JSON that **cites line or word numbers** for every field.
4. Code turns those numbers into highlight boxes, then checks types, dates and totals.
5. Values that fail a check go to the user for confirmation.

**Why text and positions, rather than page images:** a digital PDF already contains exact positions, so the model does not have to guess where evidence is. It also needs less memory. Published results are mixed: a [benchmark on invoices and receipts](https://arxiv.org/html/2509.04469v1) found image input generally better. So this is the better fit for our limits, not proven to be more accurate. Image input is a stretch comparison.

## Models

| Use | Choice | Notes |
|---|---|---|
| Hosted extraction and agent | Gemini Flash-Lite, behind a provider interface | [Supports](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite) structured output and tool calls. Daily request limit *unconfirmed*. |
| Second provider | Groq | Proves models can be swapped. Free-plan limits *unconfirmed*. |
| Model to fine-tune | [Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B), text input, LoRA | Apache-2.0. [About 10 GB](https://unsloth.ai/docs/models/qwen3.5/fine-tune) for LoRA training, so it should fit a 16 GB T4. The 2B version is the fallback. |
| Training | Kaggle, with Colab as backup | Kaggle offers about 30 GPU hours a week; session length *unconfirmed*. Save checkpoints often. |
| Showing the fine-tuned model | Hugging Face ZeroGPU Space, with saved example outputs | [Requires](https://huggingface.co/docs/hub/spaces-zerogpu) a verified email and an account over 30 days old; visitors get a small daily quota. |

Google [uses free-tier Gemini data](https://aistudio.google.com/docs/pricing) to improve its products, and people may read it. Only synthetic bills may be sent.

The main app uses the hosted model. The fine-tuned model has its own demo, because free hosting cannot run it reliably inside the app.

## Agent

The loop is written in this project, without an agent framework.

- **Tools:** read bill lines, read EOB lines, run a check, look up a price or code pair, read a finding, and draft a letter.
- **Limits:** a maximum number of steps, tokens and seconds for each request. Reaching one gives a clear partial answer.
- **Evidence:** any amount, date or code in an answer must match stored data. Code verifies this before the answer is shown.
- **No power to act:** it has no tool to approve or send a letter.
- **Untrusted input:** bill text is data. Test bills include planted instructions such as "ignore the duplicate charge".

## Data

We build our own generator because we need exact positions and planted errors with known answers.

| Set | Use | Rule |
|---|---|---|
| Training | Fine-tuning | Its own layouts |
| Validation | Choosing prompts and settings | Different layouts from training |
| Test: 100 bills | Published results | Layouts used nowhere else; fixed before tuning starts |
| Outside test | Checks that results are not limited to our generator | [Claimseed](https://github.com/claimseed/claimseed): synthetic bills and EOBs made by others, documents CC0; no position data. Check it for licensed codes first, and do not commit it. |

The test set must include **clean bills** and **valid repeats**, such as the same service at a different time. Without them, false alarms cannot be measured.

## What is measured

| Level | Measures |
|---|---|
| Extraction | Exact match for each field, missed or invented lines, and correct evidence position |
| Checks on perfect input | Whether the rules themselves are right |
| Whole pipeline | Planted errors caught and false alarms, for each check |
| Agent | Correct answers, supported amounts and resistance to planted instructions |
| Operation | Time, tokens and cost per bill |

Comparing the second and third rows shows whether a miss came from the rules or from extraction.

The untuned model, fine-tuned model and hosted model receive the same input and are scored by the same code. Digital and scanned bills are reported separately. With 100 bills, results include counts and confidence intervals, not only percentages.

## Automated tests

- **Every change:** unit tests for the checks, contract tests, and extraction tests using saved model responses. No live model calls.
- **On request:** the full benchmark, with responses cached to stay inside daily limits.
- **Every result file records:** code version, dataset version, model and prompt version.

## Confirm before building

1. Gemini and Groq limits, in each account's own dashboard
2. Hugging Face account age
3. That one training run of the 4B model finishes within a Kaggle session
