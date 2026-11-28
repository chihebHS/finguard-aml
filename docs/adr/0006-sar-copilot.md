# ADR 0006: SAR copilot: grounded drafting, guardrails and evaluation

- Status: accepted
- Date: 2026-11-28

## Context

Analysts spend much of their time writing suspicious activity report (SAR) narratives.
An LLM can draft them, but in a regulated process a draft is only useful if every
statement can be traced to data, no customer identifier leaves the bank's perimeter
unnecessarily, and its quality is measured rather than assumed.

## Decisions

- **Facts first, LLM second.** A deterministic step builds a numbered fact sheet
  (`[F1]`...) from the lakehouse: the alerted payment, both parties' activity before and
  around it, relationship novelty, related payments and model drivers. The LLM writes
  only from these facts and must cite them.
- **Pseudonymisation** of accounts and banks (`ACCOUNT_A`, `BANK_1`) before any LLM call,
  reversed for the analyst. Identifiers here are structured, so a reversible mapping is
  exact. A tool such as Presidio would only be needed for free text.
- **Retrieval** over a curated knowledge base (`knowledge/`, typologies, SAR writing
  guidance, red flags, known false positives), written for the project. TF-IDF keeps it
  offline and deterministic; the interface matches an embedding index (Azure AI Search).
- **LangGraph workflow**: assemble -> retrieve -> draft -> validate -> (revise) -> END,
  one revision by default. Drafter failures (LLM outage, invalid JSON) become rejected
  drafts instead of crashes.
- **Deterministic validator** on every draft: schema (pydantic), existing fact and guidance
  ids, every amount present in the facts (Unicode dashes normalised), no raw identifier,
  at least two cited facts.
- **Human in the loop**: drafts are stored with status `pending_review` in
  `gold/sar_drafts`; nothing is filed automatically.
- **Provider-agnostic client** (OpenAI-compatible): Groq by default, Azure OpenAI or Ollama
  by configuration. The default model moved from Llama 3.3 70B, retired by the
  provider, to `openai/gpt-oss-120b`. The judge model belongs to another family
  (`qwen/qwen3.8-27b`).
- **Evaluation** (`finguard copilot-eval`): golden set of test-day alerts, 2 per laundering
  typology plus 8 false positives. Deterministic guardrail metrics, typology and decision
  accuracy, LLM-as-judge faithfulness and completeness, latency, tokens and cost, all
  logged to MLflow by prompt version. Always compared with a deterministic template
  drafter.

## Prompt iteration

`sar-v1` passed every guardrail but closed 6 of 16 laundering cases as benign: its
rule on benign explanations was too permissive, and the false-positive guidance is
always retrieved. `sar-v2` requires positive evidence for a benign conclusion and
lists the red flags that call for escalation. To avoid tuning the prompt to the 24
development cases, it was confirmed on a holdout golden set (different sample seed).
Results (MLflow experiment `finguard-copilot`):

| Golden set (24 alerts: 16 laundering, 8 false positives) | Template | LLM sar-v1 | LLM sar-v2 |
|---|---|---|---|
| Guardrails (schema, citations, invented amounts, ID leaks), dev set | 100 % | 100 % | 100 % |
| Decision accuracy, dev set | 62.5 % | 37.5 % | **70.8 %** |
| Laundering escalated, dev set | 56 % | 19 % | **88 %** |
| False positives closed, dev set | **75 %** | 75 % | 38 % |
| Decision accuracy, holdout set | 62.5 % | n/a | **75 %** (18/18 on completed drafts) |
| Typology accuracy, dev / holdout | **31 % / 31 %** | 19 % / n/a | 19 % / 25 % |
| Judge faithfulness / completeness (1-5), dev set | 4.96 / 4.33 | 4.75 / 4.88 | 4.38 / 4.79 |
| Latency p50 / cost per draft | 5 s / 0 | 19 s / ~0.001 USD | 21 s / ~0.001 USD |

On the holdout set, 6 of the 24 LLM drafts (all false positives, processed last) failed
because the Groq free-tier quota ran out; they count as wrong decisions above. The 18
completed drafts all had correct decisions. Model: `openai/gpt-oss-120b`; judge:
`qwen/qwen3.8-27b`.

Reading: sar-v2 trades false-positive closures for laundering escalation. AML teams
usually accept that trade, because a missed laundering case costs far more than an
extra review, but the closure rate is the next thing to improve. Neither drafter
names typologies reliably (19-31 %): the single-payment fact sheet rarely shows the
whole network shape. Multi-hop graph facts would be the next step.

## Consequences

- One draft costs about 0.001 USD and takes 15-30 s on Groq's free tier (mostly
  reasoning tokens).
- The LLM judge rates faithfulness high for both drafters (4.7-5.0). It does not catch
  wrong *decisions*, so decision accuracy against ground truth remains the primary
  metric, and the judge must be calibrated against analyst reviews before anyone
  relies on it.
- The golden set is small (24 cases); differences of one or two cases are noise.
