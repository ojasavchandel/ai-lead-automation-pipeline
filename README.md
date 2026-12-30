# AI Lead Automation Pipeline

A small, working demo of the kind of automation used in AI-automation and
growth internships: turn a messy leads spreadsheet into a clean, scored,
ready-to-review outreach list — with an LLM enrichment step that is
explicitly forbidden from inventing facts.

Built by **Ojasav Chandel** · [GitHub](https://github.com/ojasavchandel) ·
[LinkedIn](https://www.linkedin.com/in/ojasav-chandel)

## What it does

Input: a messy CSV export (inconsistent column names, duplicates, bad
emails, missing fields — see `sample_leads.csv`, all fictional data).

Output (in `output/`):

| File | Contents |
| --- | --- |
| `clean_leads.csv` | Deduplicated leads with email validation, a 0–100 score with reasons, tier (A/B/C), a factual research note, and a first-touch email draft |
| `llm_prompts.jsonl` | One ready-to-send LLM prompt per lead for cited research enrichment |
| `summary.md` | Run report: input count, duplicates removed, tier split, email-quality breakdown |

## How it works

```mermaid
flowchart LR
    A[Messy CSV export] --> B[Normalise columns<br/>aliases + cleaning]
    B --> C[Validate emails<br/>format / disposable / missing]
    C --> D[Deduplicate<br/>keep most complete record]
    D --> E[Score + tier<br/>role, signal, data quality]
    E --> F[Research note + email draft<br/>facts only, no invention]
    E --> G[LLM prompts<br/>cited enrichment, JSON output]
    F --> H[Human review gate]
    G --> H
```

Design choices worth noting:

- **Deterministic core, AI at the edges.** Cleaning, validation, dedupe and
  scoring are plain Python — testable, free and repeatable. The LLM step is
  isolated in generated prompts, so it can be dropped into n8n / Make /
  Zapier (HTTP node → ChatGPT/Claude API) without changing the core logic.
- **No invented facts.** Notes and drafts only use fields present in the
  input. The LLM prompt requires citations, returns `unknown` instead of
  guessing, and asks for a confidence level.
- **Human review gate.** Every email is a labelled draft. Nothing is sent
  automatically.

## Run it

No dependencies — Python 3.10+ standard library only.

```bash
python3 lead_pipeline.py sample_leads.csv --out-dir output
python3 -m unittest -v   # tests
```

Sample run: 12 rows in → 1 duplicate removed → 11 clean leads, scored and
tiered, with 3 email problems flagged (invalid format, disposable domain,
missing).

## Scoring model

| Signal | Points |
| --- | --- |
| Decision-maker role (founder, head of, director, VP…) | +30 |
| Timely trigger (funding, hiring, launch, expansion…) | +25 |
| Valid-format email | +20 |
| LinkedIn present | +10 |
| Website present | +10 |
| Company known | +5 |

Tier A ≥ 70 · Tier B ≥ 45 · Tier C < 45. Every score ships with its
reasons, so a human can audit or override it.

## How this maps to a no-code stack

| This demo | n8n / Make / Zapier equivalent |
| --- | --- |
| CSV input | Google Sheets / HubSpot trigger |
| `normalise_row` + `dedupe` | Code node or dedupe module |
| `score` | Code node / router with tier branches |
| `llm_prompts.jsonl` | OpenAI/Claude module with the same prompt |
| `clean_leads.csv` | Google Sheets append / HubSpot update |
| Human review gate | Slack/Telegram approval step before sending |

## Limitations (honest ones)

- Email validation is format/domain based, not mailbox verification.
- Scoring is keyword based; a production version would learn from reply data.
- The LLM step generates prompts, not live API calls, so the demo runs
  anywhere with no keys or cost.

## Next steps

- Live LLM enrichment via API with structured JSON validation
- Slack approval flow for Tier A drafts
- Reply tracking to retrain the scoring weights
