"""
Compares live agent runs across rounds: passes per case for each decider,
average tokens a case, Jev's overrules, and why the last round's failures
failed.

Usage: compare.py <results dir> <round prefix>... (a prefix "" is round 1's
folders, `jev-original`; "r2-" is `r2-jev-original`, and so on).
"""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

DECIDERS = ("jev", "model")
SETS = ("original", "heldout")


def load(results: Path, prefix: str, decider: str, cases: str) -> list[dict]:
    folder = results / f"{prefix}{decider}-{cases}"
    runs = sorted(folder.glob("run*.json"))
    return [case for run in runs for case in json.loads(run.read_text())]


def failed_checks(turn: dict) -> list[str]:
    must = [next(iter(json.loads(m))) for m, ok in turn["must"] if not ok]
    must_not = [f"not {next(iter(json.loads(m)))}" for m, ok in turn["must_not"] if ok]
    return must + must_not


def main(results: Path, prefixes: list[str]) -> None:
    columns = [(prefix, decider) for prefix in prefixes for decider in DECIDERS]
    label = {prefix: prefix.rstrip("-") or "r1" for prefix in prefixes}
    for cases in SETS:
        passes: dict[str, dict[tuple[str, str], int]] = collections.defaultdict(dict)
        tokens: dict[tuple[str, str], list[int]] = collections.defaultdict(list)
        overrules: collections.Counter[tuple[str, str]] = collections.Counter()
        guard: dict[tuple[str, str], collections.Counter[str]] = collections.defaultdict(
            collections.Counter
        )
        failures: dict[tuple[str, str], collections.Counter[str]] = collections.defaultdict(
            collections.Counter
        )
        for column in columns:
            for case in load(results, *column, cases):
                passes[case["id"]][column] = passes[case["id"]].get(column, 0) + case["pass"]
                tokens[column].append(sum(t.get("tokens_in") or 0 for t in case["turns"]))
                overrules[column] += sum(
                    1
                    for t in case["turns"]
                    for d in t.get("decisions") or []
                    if d.get("instead_of")
                )
                for turn in case["turns"]:
                    guard[column].update(r["rule"] for r in turn.get("guard_refusals", []))
                    guard[column].update(f"query {q}" for q in turn.get("queries_refused", []))
                if column[0] == prefixes[-1] and not case["pass"]:
                    for turn in case["turns"]:
                        if checks := failed_checks(turn):
                            why = f"{turn['state']} {turn.get('stop_reason') or ''}: {checks}"
                            failures[(column[1], case["id"])][why] += 1
        head = " ".join(f"{label[p]}-{d[:3]:>3}" for p, d in columns)
        print(f"## {cases}\n{'case':11} {head}")
        for case_id in sorted(passes):
            row = passes[case_id]
            print(f"{case_id:11} " + " ".join(f"{row.get(c, '-'):>6}" for c in columns))
        totals = " ".join(f"{sum(r.get(c, 0) for r in passes.values()):>6}" for c in columns)
        print(f"{'total':11} {totals}")
        average = " ".join(
            f"{(sum(tokens[c]) // len(tokens[c]) // 1000 if tokens[c] else 0):>5}k" for c in columns
        )
        print(f"{'avg tokens':11} {average}")
        print(f"{'overrules':11} " + " ".join(f"{overrules[c]:>6}" for c in columns))
        for c in columns:
            if guard[c]:
                print(f"  {label[c[0]]}-{c[1]} refusals: {dict(sorted(guard[c].items()))}")
        for (decider, case_id), whys in sorted(failures.items()):
            print(f"  {label[prefixes[-1]]} {decider} {case_id}: {dict(whys)}")
        print()


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
