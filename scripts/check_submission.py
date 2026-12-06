"""Pre-submission gate. Run `make check-submission` before the final commit.

Fails if SUBMISSION.md still has placeholders, breaks the 800-word limit, or
lacks a section, or if a file the brief requires is missing.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_FILES = ["README.md", "SUBMISSION.md", "Dockerfile", "requirements.lock", "pyproject.toml", "src", "tests"]
SECTIONS = ["Problem Definition", "Solution Approach", "User Interface", "System Architecture",
            "Invariants", "Empirical Benchmarks", "Trade-Off Analysis", "AI Assistance Audit Log"]
WORD_LIMIT = 800


def bench_consistency(text: str) -> list[str]:
    """The throughput numbers quoted in SUBMISSION.md must match the committed full benchmark."""
    import json

    path = ROOT / "bench" / "results.json"
    if not path.exists():
        return ["bench/results.json missing (run `make bench-full` and commit it)"]
    data = json.loads(path.read_text())
    rate = {r["stage"]: r["bonds_per_sec"] for r in data["stages"]}
    out: list[str] = []
    if data["n_bonds"] < 100_000:
        out.append(f"bench/results.json is a {data['n_bonds']:,}-bond run; the docs quote 100k (run `make bench-full`)")
    checks = {"price, vectorized": ("M", 1e6), "risk (dur/conv/DV01), vectorized": ("M", 1e6),
              "yield solve, vectorized": ("k", 1e3), "context build, 1 process": ("k", 1e3)}
    for stage, (unit, div) in checks.items():
        quoted = f"{rate[stage] / div:.1f}{unit}" if unit == "M" else f"{round(rate[stage] / div)}k" if rate[stage] > 20_000 else f"{rate[stage] / div:.1f}k"
        if quoted not in text:
            out.append(f"SUBMISSION.md does not quote {quoted} for '{stage}' (bench/results.json says {rate[stage]:,.0f}/s)")
    return out


def main() -> int:
    problems: list[str] = []
    for f in REQUIRED_FILES:
        if not (ROOT / f).exists():
            problems.append(f"missing required file: {f}")

    text = (ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for m in re.finditer(r"<<FILL:([^>]*)>>", text):
        problems.append(f"placeholder not filled: {m.group(1).strip()}")
    for s in SECTIONS:
        if s.lower() not in text.lower():
            problems.append(f"section missing: {s}")
    sha = re.search(r"Target Commit Hash:\**\s*`?([0-9a-fA-F]+)`?", text)
    if not sha or not 7 <= len(sha.group(1)) <= 40:
        problems.append("Target Commit Hash must be a 7-40 character hex SHA")

    # word count of the prose a reader sees (markdown symbols and table pipes stripped)
    plain = re.sub(r"[`*#|>\-]+", " ", text)
    prose_words = len(re.findall(r"[A-Za-z0-9][\w.%/×^+()-]*", plain))
    raw_words = len(text.split())            # what `wc -w` reports (counts table pipes too)
    words = max(prose_words, raw_words)      # be safe: pass under either way of counting
    print(f"SUBMISSION.md: {words} words (limit {WORD_LIMIT})")
    if words > WORD_LIMIT:
        problems.append(f"SUBMISSION.md has {words} words, over the {WORD_LIMIT}-word limit")

    problems += bench_consistency(text)

    leftovers = [p for p in ("DEFENSE_NOTES.md",) if (ROOT / p).exists()]
    for p in leftovers:
        print(f"note: {p} is still in the repo (personal prep notes; delete before the final commit)")

    if problems:
        print("\nNOT READY:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("Ready to submit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
