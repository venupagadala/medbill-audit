# 5. AI and testing

**Status:** approved, 2026-12-21. The model's part in extraction was narrowed the same day. Model and service limits checked 2026-12-21; items marked *unconfirmed* must be checked in the account itself.

## Extraction

1. Read words and their positions from the PDF. Scanned pages go through OCR first.
2. Code splits the charge table into cells and works out what each column holds, from its heading and from its contents: dates, times, codes, whole numbers or amounts. Totals and header values are read from their labels.
3. **If code recognises every column, no model is called.** Nothing leaves the service.
4. If some columns are unclear, a model is asked once which field each one holds. It sees heading words from a fixed list of billing terms, the kind of value in each column and comparisons between columns, never a value from the document. Its answer is one field from a fixed list, or "unknown". Code keeps an answer about an amount only when the printed amounts support it, and any other answer only when the column holds that kind of value. See [security](07-security.md#rules).
5. Code reads every value from its cell, so each one has an exact position to highlight. The model never copies or writes a value. A text value that contains a personal detail is left out and marked unclear.
6. Anything still unclear goes to the user for confirmation.

**Why the model does not copy the bill:** once the columns are known, code reads every value exactly, so a model could only add cost, delay and mistakes, and it would see more of the bill. What code cannot do well is understand every combination of billing words in a heading, and real hospitals word them in many ways.

**Why text and positions, rather than page images:** a digital PDF already contains the exact words and their positions, so code can read values and place highlights without guessing. No image of the bill has to leave the service, and it needs less memory. Published results are mixed: a [benchmark on invoices and receipts](https://arxiv.org/html/2509.04469v1) found image input generally better. So this is the better fit for our limits, not proven to be more accurate. Image input is a stretch comparison.

## Models

| Use | Choice | Notes |
|---|---|---|
| Hosted: unclear columns, chat and letters | Gemini Flash-Lite, behind a provider interface | [Supports](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite) structured output and tool calls. Daily request limit *unconfirmed*. |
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
| Training | Fine-tuning | Its own layouts and heading wordings |
| Validation | Choosing prompts and settings | Different layouts from training |
| Test: 100 bills | Published results | Layouts and heading wordings used nowhere else; fixed before tuning starts |
| Outside test | Checks that results are not limited to our generator | [Claimseed](https://github.com/claimseed/claimseed): synthetic bills and EOBs made by others, documents CC0; no position data. Check it for licensed codes first, and do not commit it. |

The test set must include **clean bills** and **valid repeats**, such as the same service at a different time. Without them, false alarms cannot be measured.

## What is measured

| Level | Measures |
|---|---|
| Columns | Correct field for each unclear column, wrong answers against "unknown", and how often a model was needed |
| Extraction | Exact match for each field, missed or invented lines, and correct evidence position |
| Checks on perfect input | Whether the rules themselves are right |
| Whole pipeline | Planted errors caught and false alarms, for each check |
| Agent | Correct answers, supported amounts and resistance to planted instructions |
| Operation | Time, tokens and cost per bill |

Comparing checks on perfect input with the whole pipeline shows whether a miss came from the rules or from extraction.

The code and its list of headings are frozen before the test set is used. Then two comparisons are made, scored by the same code:

- **Unclear columns:** the untuned, fine-tuned and hosted models answer the same questions. Code alone is not compared here, because these are the columns it could not identify.
- **Every bill, whole pipeline:** code alone, and code with each of the three models. This shows what a model really adds, even if that is little.

Results count distinct headings and layouts, not only bills, because many bills can share one heading.

Digital and scanned bills are reported separately. With 100 bills, results include counts and confidence intervals, not only percentages.

## Automated tests

- **Every change:** unit tests for the checks, contract tests, and extraction tests using saved model responses. No live model calls.
- **On request:** the full benchmark, with responses cached to stay inside daily limits.
- **Every result file records:** code version, dataset version, model and prompt version.

## Confirm before building

1. Gemini and Groq limits, in each account's own dashboard
2. Hugging Face account age
3. That one training run of the 4B model finishes within a Kaggle session
