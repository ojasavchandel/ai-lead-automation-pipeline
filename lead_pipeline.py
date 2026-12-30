#!/usr/bin/env python3
"""
AI Lead Automation Pipeline (demo)

Turns a messy leads CSV into:
  1. clean_leads.csv   - deduplicated, validated, scored, with a research
                         note and a first-touch email draft per lead
  2. llm_prompts.jsonl - one ready-to-send LLM prompt per lead for verified
                         research enrichment (ChatGPT / Claude / any LLM API)
  3. summary.md        - run report: counts, tiers, data-quality issues

Design principles (the parts that matter in real automation work):
  - No invented facts. Notes, drafts and prompts only use fields present in
    the input. The LLM prompt explicitly forbids guessing.
  - Deterministic core, AI at the edges. Cleaning, validation, dedupe and
    scoring are plain Python (testable, free, repeatable). The LLM step is
    isolated in the generated prompts, so it can be swapped for an API call
    in n8n / Make / Zapier without changing the core logic.
  - Human review gate. Every output row is a draft for a person to approve
    before anything is sent.

Usage:
    python3 lead_pipeline.py sample_leads.csv --out-dir output
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

# Accept the column names real lead exports actually use.
ALIASES = {
    "name": ["name", "full_name", "full name", "contact", "person"],
    "company": ["company", "company_name", "company name", "organisation", "organization", "org"],
    "role": ["role", "title", "job_title", "job title", "position"],
    "email": ["email", "email_address", "email address", "work_email", "work email", "mail"],
    "linkedin": ["linkedin", "linkedin_url", "linkedin url", "profile"],
    "website": ["website", "company_website", "company website", "domain", "url"],
    "signal": ["signal", "notes", "note", "trigger", "news", "context"],
}

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
DISPOSABLE_DOMAINS = {"mailinator.com", "tempmail.com", "10minutemail.com", "guerrillamail.com"}
ROLE_KEYWORDS = ("founder", "co-founder", "chief", "vp", "vice president",
                 "head of", "director", "marketing manager", "content manager",
                 "growth manager", "brand manager")
SIGNAL_KEYWORDS = ("funding", "raised", "hiring", "launch", "launched",
                   "expansion", "expanding", "new office", "rebrand")


def clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "")).strip()


def normalise_row(raw: dict) -> dict:
    lowered = {clean(k).lower(): clean(v) for k, v in raw.items() if k}
    row = {}
    for field, names in ALIASES.items():
        row[field] = next((lowered[n] for n in names if lowered.get(n)), "")
    row["email"] = row["email"].lower()
    return row


def email_status(email: str) -> str:
    if not email:
        return "missing"
    if not EMAIL_RE.match(email):
        return "invalid_format"
    if email.rsplit("@", 1)[-1] in DISPOSABLE_DOMAINS:
        return "disposable_domain"
    return "ok"


def completeness(row: dict) -> int:
    return sum(1 for v in row.values() if v)


def dedupe(rows: list[dict]) -> tuple[list[dict], int]:
    """Keep the most complete record per person (by email, else name+company)."""
    best: dict[str, dict] = {}
    removed = 0
    for row in rows:
        key = row["email"] or f"{row['name'].lower()}|{row['company'].lower()}"
        if not key.strip("|"):
            continue
        if key in best:
            removed += 1
            if completeness(row) > completeness(best[key]):
                best[key] = row
        else:
            best[key] = row
    return list(best.values()), removed


def score(row: dict) -> tuple[int, list[str]]:
    points, reasons = 0, []
    role, signal = row["role"].lower(), row["signal"].lower()
    if any(k in role for k in ROLE_KEYWORDS):
        points += 30
        reasons.append("decision-maker role (+30)")
    if any(k in signal for k in SIGNAL_KEYWORDS):
        points += 25
        reasons.append("timely signal: funding/hiring/launch (+25)")
    if email_status(row["email"]) == "ok":
        points += 20
        reasons.append("valid-format email (+20)")
    if row["linkedin"]:
        points += 10
        reasons.append("LinkedIn present (+10)")
    if row["website"]:
        points += 10
        reasons.append("website present (+10)")
    if row["company"]:
        points += 5
        reasons.append("company known (+5)")
    return min(points, 100), reasons


def tier(points: int) -> str:
    return "A" if points >= 70 else "B" if points >= 45 else "C"


def research_note(row: dict) -> str:
    parts = []
    if row["name"] and row["role"] and row["company"]:
        parts.append(f"{row['name']} is {row['role']} at {row['company']}.")
    elif row["name"] and row["company"]:
        parts.append(f"{row['name']} is at {row['company']} (role unknown).")
    if row["signal"]:
        parts.append(f"Signal: {row['signal']}")
    status = email_status(row["email"])
    if status != "ok":
        parts.append(f"Email needs verification ({status}).")
    return " ".join(parts) or "Insufficient data - research manually."


def email_draft(row: dict) -> str:
    first = row["name"].split(" ")[0] if row["name"] else "there"
    hook = (f"Saw that {row['company']} {row['signal'].rstrip('.').lower()}."
            if row["signal"] and row["company"]
            else f"Been following {row['company'] or 'your team'}'s work.")
    return (
        f"Hi {first},\n\n{hook} We help teams turn moments like this into "
        f"consistent content and pipeline without adding headcount.\n\n"
        f"Open to a 15-minute look at how it could work for "
        f"{row['company'] or 'your team'}?\n\n"
        f"[Your name]\n[Your role / company]\n\n"
        f"--- DRAFT: review and personalise before sending ---"
    )


def llm_prompt(row: dict) -> str:
    return (
        "You are a research assistant. Using ONLY the facts below and sources "
        "you can cite, write a 3-line research note and one personalised "
        "opening line for a first-touch email.\n"
        "Rules: do not invent facts, funding amounts, dates, or quotes. If a "
        "fact is not provided or citable, write 'unknown'. Return JSON with "
        "keys: research_note, opening_line, sources, confidence (low/medium/high).\n"
        f"Facts: name={row['name'] or 'unknown'}; role={row['role'] or 'unknown'}; "
        f"company={row['company'] or 'unknown'}; website={row['website'] or 'unknown'}; "
        f"linkedin={row['linkedin'] or 'unknown'}; signal={row['signal'] or 'unknown'}."
    )


def run(input_path: Path, out_dir: Path) -> dict:
    with input_path.open(newline="", encoding="utf-8-sig") as f:
        raw_rows = list(csv.DictReader(f))

    rows = [normalise_row(r) for r in raw_rows]
    rows, duplicates = dedupe(rows)

    enriched = []
    for row in rows:
        points, reasons = score(row)
        enriched.append({
            **row,
            "email_status": email_status(row["email"]),
            "score": points,
            "tier": tier(points),
            "score_reasons": "; ".join(reasons),
            "research_note": research_note(row),
            "email_draft": email_draft(row),
        })
    enriched.sort(key=lambda r: r["score"], reverse=True)

    out_dir.mkdir(parents=True, exist_ok=True)
    fields = ["name", "company", "role", "email", "email_status", "linkedin",
              "website", "signal", "score", "tier", "score_reasons",
              "research_note", "email_draft"]
    with (out_dir / "clean_leads.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows({k: r[k] for k in fields} for r in enriched)

    with (out_dir / "llm_prompts.jsonl").open("w", encoding="utf-8") as f:
        for r in enriched:
            f.write(json.dumps({"lead": r["email"] or r["name"],
                                "tier": r["tier"], "prompt": llm_prompt(r)}) + "\n")

    tiers = Counter(r["tier"] for r in enriched)
    statuses = Counter(r["email_status"] for r in enriched)
    summary = (
        f"# Lead pipeline run summary\n\n"
        f"- Input rows: {len(raw_rows)}\n"
        f"- Duplicates removed: {duplicates}\n"
        f"- Clean leads: {len(enriched)}\n"
        f"- Tiers: A={tiers.get('A', 0)}, B={tiers.get('B', 0)}, C={tiers.get('C', 0)}\n"
        f"- Email status: " + ", ".join(f"{k}={v}" for k, v in sorted(statuses.items())) + "\n\n"
        f"Next step: review Tier A drafts, verify flagged emails, then send "
        f"llm_prompts.jsonl to your LLM of choice for cited enrichment. "
        f"Nothing is sent automatically - a human approves every email.\n"
    )
    (out_dir / "summary.md").write_text(summary, encoding="utf-8")
    return {"input": len(raw_rows), "duplicates": duplicates,
            "clean": len(enriched), "tiers": dict(tiers)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Messy leads CSV")
    parser.add_argument("--out-dir", type=Path, default=Path("output"))
    args = parser.parse_args()
    if not args.input.exists():
        print(f"Input file not found: {args.input}", file=sys.stderr)
        return 1
    result = run(args.input, args.out_dir)
    print(f"Done: {result['input']} rows in, {result['duplicates']} duplicates "
          f"removed, {result['clean']} clean leads -> {args.out_dir}/")
    print(f"Tiers: {result['tiers']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
