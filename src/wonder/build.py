"""The ``wonder-build`` command: generate a leave-one-year-out batch file from a spec.

    uv run wonder-build queries/specs/despair_homicide.yaml
    uv run wonder-build queries/specs/despair_homicide.yaml --validate

For every code list the batch has one query per year pattern: all years, then
every set of years that leaves exactly one out. With ``allcause: true`` it adds
all deaths, and with ``complements: true`` it adds, for each cause, all deaths
*except* that cause (``not_<cause>``), so that cause = allcause - not_cause.
With complements on, the causes themselves are not queried (they are kept in
the batch file as reference lists); set ``cause_queries: true`` to query them
anyway. Without complements, causes are always queried.

Complements are built from WONDER's ICD-10 tree. The parts of it a spec
needs are opened in WONDER's Finder Tool (a browser runs briefly) and saved in
queries/icd10_trees/<dataset>.json, so later runs reuse them. Every code in the
spec is also checked against the tree.

Split codes. When a cause includes only some sub-codes of a code (K85.2 but
not the rest of K85), deaths recorded under the plain code (K85, no fourth
character) belong to the complement, but WONDER can't select them apart from
the sub-codes. The generator asks WONDER which years record such plain codes
(cached in queries/icd10_trees/<dataset>.plain_codes.json). In those years the
cause's sub-codes are 0 by construction, so the complement takes the whole
code; if that differs between years, the complement is split into year ranges
("eras"), named not_<cause>_y<first>-<last>. Every case found is written up in
<output>_coding_notes.md, because it affects what the data mean.

--validate runs state-level queries checking allcause - not_cause == cause for
every complement (and era), and records the results in the coding notes with a
fingerprint of exactly what it checked (each complement's codes and years, and
its cause's codes). Results stay valid until one of those changes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import yaml

from wonder.browser import RateLimited, Session
from wonder.config import Query
from wonder.datasets import DATASETS
from wonder.icd10 import Tree, explore, plain_code_years
from wonder.sections.core import expand_icd10

TREES = Path("queries/icd10_trees")  # relative to the project root, where commands are run


@dataclass
class Entry:
    """One code list, queried for every year pattern over ``years``."""

    prefix: str
    dataset: str  # dataset key
    name: str
    codes: object  # list of codes, or "all"
    years: list[int]
    cause: str | None = None  # for complements: the cause they complement
    query: bool = True  # False: kept as a reference list only, no download queries


@dataclass
class Finding:
    prefix: str
    dataset: str
    code: str
    label: str
    plain_years: dict[str, str]  # year -> deaths recorded under the plain code
    causes: dict[str, list[str]]  # cause -> the sub-codes it selects


def years_of(spec) -> list[int]:
    m = re.fullmatch(r"\s*(\d{4})\s*-\s*(\d{4})\s*", str(spec))
    return list(range(int(m[1]), int(m[2]) + 1)) if m else [int(y) for y in spec]


def year_patterns(years: list[int]) -> list[tuple[str, list[int]]]:
    """All years, then each subset that leaves out exactly one year."""
    if len(years) == 1:
        return [("all", years)]
    return [("all", years)] + [(f"no{y}", [x for x in years if x != y]) for y in years]


def year_ranges(years) -> str:
    """[1999, 2000, 2001, 2005] -> "1999-2001, 2005"."""
    years = sorted(int(y) for y in years)
    out, start = [], None
    for i, y in enumerate(years):
        start = y if start is None else start
        if i + 1 == len(years) or years[i + 1] != y + 1:
            out.append(str(y) if start == y else f"{start}-{y}")
            start = None
    return ", ".join(out)


def flow(items) -> str:
    if isinstance(items, str):
        return items
    return "[" + ", ".join(str(i) for i in items) + "]"


def plan(spec: dict) -> tuple[list[Entry], list[Finding]]:
    datasets = {prefix: (d["dataset"], years_of(d["years"])) for prefix, d in spec["datasets"].items()}
    causes: dict[str, list] = spec["causes"]
    entries: list[Entry] = []
    findings: list[Finding] = []
    # With complements, each cause is allcause - not_cause, so querying the
    # cause itself is redundant; without them, it's the only way to get it.
    cause_queries = spec.get("cause_queries", not spec.get("complements"))

    for prefix, (key, years) in datasets.items():
        if key not in DATASETS:
            sys.exit(f"Unknown dataset {key!r}; choices: {', '.join(DATASETS)}")
        for cause, codes in causes.items():
            entries.append(Entry(prefix, key, cause, codes, years, query=cause_queries))
        if spec.get("allcause"):
            entries.append(Entry(prefix, key, "allcause", "all", years))
        if not spec.get("complements"):
            continue

        tree_path = TREES / f"{key}.json"
        tree = Tree.load(tree_path)
        explore(DATASETS[key], tree, list(causes.values()))
        tree.save(tree_path)
        for codes in causes.values():
            tree.check(codes)

        split = {cause: tree.split_codes(codes) for cause, codes in causes.items()}
        all_split = sorted(set().union(*split.values()))
        plain = plain_code_years(DATASETS[key], all_split, years, TREES / f"{key}.plain_codes.json")
        plain = {code: {y: n for y, n in by_year.items() if int(y) in years} for code, by_year in plain.items()}

        for code in all_split:
            if plain[code]:
                selected = {
                    cause: [c for c in expand_icd10(codes) if c.startswith(code + ".")]
                    for cause, codes in causes.items() if code in split[cause]
                }
                findings.append(Finding(prefix, key, code, tree.nodes[code].label, plain[code], selected))

        for cause, codes in causes.items():
            # Group years by which split codes are plain-coded in them.
            eras: dict[frozenset, list[int]] = {}
            for y in years:
                eras.setdefault(frozenset(c for c in split[cause] if str(y) in plain[c]), []).append(y)
            for undivided, ys in eras.items():
                name = f"not_{cause}" if len(eras) == 1 else f"not_{cause}_y{ys[0]}-{ys[-1]}"
                entries.append(Entry(prefix, key, name, tree.complement(codes, undivided), ys, cause))
    return entries, findings


def render(entries: list[Entry], spec: dict, spec_path: Path, notes_path: Path | None) -> str:
    out = [
        f"# GENERATED by wonder-build from {spec_path}; edit the spec, not this file.",
        "#",
        f"# Run with:  uv run wonder --config {spec['output']}",
    ]
    if notes_path:
        out += [f"# Coding issues that affect these data are described in {notes_path}."]
    out += ["", "# Code lists, defined once and reused below via *alias (ignored by the loader).",
            "# Lists marked (reference) define a cause but have no queries: with",
            "# complements on, the cause is allcause - not_<cause>.",
            "cause_lists:"]
    for e in entries:
        note = "  # (reference)" if not e.query else ""
        out.append(f"  {e.prefix}_{e.name}: &{e.prefix}_{e.name} {flow(e.codes)}{note}")
    out += ["", "defaults:", f"  group_by: {flow(spec['group_by'])}", "", "queries:"]
    for e in entries:
        if not e.query:
            continue
        for label, ys in year_patterns(e.years):
            out += [
                f"  - name: {e.prefix}_{e.name}_{label}",
                f"    dataset: {e.dataset}",
                f"    years: {flow(ys)}",
                f"    icd10: *{e.prefix}_{e.name}",
            ]
    return "\n".join(out) + "\n"


def notes_markdown(findings: list[Finding], entries: list[Entry], spec_path: Path) -> str:
    lines = [
        f"# Coding notes for {spec_path}",
        "",
        "Generated by `wonder-build`. These are facts about how WONDER's data are",
        "coded that change what some cause definitions measure. Keep them with any results.",
        "",
    ]
    for f in findings:
        lines += [
            f"## {f.label}: `{f.prefix}` ({f.dataset})",
            "",
            f"In **{year_ranges(f.plain_years)}**, deaths were recorded only under the plain code "
            f"**{f.code}**, with no fourth character, so its sub-codes do not exist in those years.",
            "",
            "Deaths recorded under plain " + f.code + ", by year: "
            + ", ".join(f"{y}: {n}" for y, n in sorted(f.plain_years.items())) + ".",
            "",
            "Affected cause definitions:",
            "",
        ]
        for cause, subs in f.causes.items():
            lines.append(
                f"* `{cause}` includes {', '.join(subs)}. In {year_ranges(f.plain_years)} these are "
                f"**0 by construction**: such deaths cannot be identified, so the cause is understated "
                f"in those years and its trend across the boundary is not comparable for this component."
            )
        eras = [e for e in entries if e.prefix == f.prefix and e.cause in f.causes and "_y" in e.name]
        lines += [
            "",
            f"Complements: in those years the complement includes all of {f.code} (plain {f.code} deaths "
            f"are not part of the cause), so cause = allcause - not_cause still holds exactly. Because "
            f"the complement differs by year, it is queried separately per year range: "
            + ", ".join(sorted({f'`{e.prefix}_{e.name}`' for e in eras})) + ".",
            "",
        ]
    if not findings:
        lines += ["No split codes with plain-coded deaths were found for this spec.", ""]
    return "\n".join(lines)


# -- validation ------------------------------------------------------------------


def validation_fingerprint(entries: list[Entry]) -> str:
    """A short code for exactly what --validate checks: each complement's codes
    and years, and the codes of the cause it complements. It changes whenever any
    of those change, but not when download queries are added or dropped.
    """
    by_name = {(e.prefix, e.name): e for e in entries}
    checked = sorted(
        (e.dataset, e.prefix, e.name, flow(e.codes), e.years, flow(by_name[(e.prefix, e.cause)].codes))
        for e in entries if e.cause
    )
    return hashlib.sha256(json.dumps(checked).encode()).hexdigest()[:12]


def validate(entries: list[Entry], delay: float = 15) -> list[str]:
    """State-level check of allcause - not_cause == cause for every complement."""
    lists = {(e.prefix, e.name): e for e in entries}
    checks = [e for e in entries if e.cause]
    results: list[str] = []
    cache: dict[tuple, dict] = {}

    def state_deaths(session: Session, dataset: str, codes, years) -> dict:
        key = (dataset, flow(codes), tuple(years))
        if key not in cache:
            if cache:
                time.sleep(delay)
            q = Query(name="validate", dataset=DATASETS[dataset],
                      values={"group_by": ["State"], "icd10": codes, "years": years})
            cache[key] = {(r["State"], r["Notes"]): r["Deaths"] for r in session.table(q)}
        return cache[key]

    print(f"Validating {len(checks)} complement(s) with state-level queries...")
    with Session() as session:
        for e in checks:
            cause = lists[(e.prefix, e.cause)]
            all_ = state_deaths(session, e.dataset, "all", e.years)
            got = state_deaths(session, e.dataset, cause.codes, e.years)
            not_ = state_deaths(session, e.dataset, e.codes, e.years)
            compared, bad = 0, []
            for k, n in got.items():
                try:
                    diff = int(all_[k]) - int(not_[k]) - int(n)
                except (KeyError, ValueError):  # suppressed or missing
                    continue
                compared += 1
                if diff:
                    bad.append(f"{k[0] or 'United States'}: off by {diff}")
            status = "OK" if not bad else "MISMATCH"
            line = (f"{status:8} {e.prefix}_{e.name} ({year_ranges(e.years)}): "
                    f"{compared - len(bad)}/{compared} states match"
                    + (f"; {'; '.join(bad[:5])}" if bad else ""))
            print("  " + line, flush=True)
            results.append(line)
    return results


def main() -> None:
    try:
        _main()
    except RateLimited as e:
        sys.exit(f"STOPPED: WONDER has temporarily blocked this IP address:\n  {e}\n"
                 "Wait at least that long, then re-run; finished checks are cached.")


def _main() -> None:
    ap = argparse.ArgumentParser(
        prog="wonder-build",
        description="Generate a leave-one-year-out batch file (and its coding notes) from a spec.",
        epilog="examples:\n"
               "  uv run wonder-build queries/specs/despair_homicide.yaml\n"
               "  uv run wonder-build queries/specs/despair_homicide.yaml --validate\n\n"
               "Then download with:  uv run wonder --config <output file> [--only PATTERN] [--dry-run]\n"
               "See the README section 'Generating large batches' for details.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("spec", type=Path, help="spec file in queries/specs/ (datasets, years, causes)")
    ap.add_argument("--validate", action="store_true",
                    help="check allcause - not_cause == cause for every complement with state-level "
                         "WONDER queries (~3 per complement) and record the results in the coding "
                         "notes. Use it the first time and whenever causes, complements or years "
                         "change; results are kept while those stay the same, otherwise the notes "
                         "say 'Not validated'. Exits with an error on any mismatch")
    args = ap.parse_args()

    spec = yaml.safe_load(args.spec.read_text())
    out_path = Path(spec["output"])
    entries, findings = plan(spec)

    notes_path = out_path.with_name(out_path.stem + "_coding_notes.md") if spec.get("complements") else None
    out_path.write_text(render(entries, spec, args.spec, notes_path))
    n = sum(1 for line in out_path.read_text().splitlines() if line.startswith("  - name:"))
    print(f"wrote {out_path} ({n} queries)")

    if notes_path:
        notes = notes_markdown(findings, entries, args.spec)
        for f in findings:
            print(f"NOTE {f.prefix}: {f.code} is recorded without sub-codes in {year_ranges(f.plain_years)}; "
                  f"affects {', '.join(f.causes)} (see {notes_path})")
        # Fingerprint of what was generated: validation results only stay valid
        # while the queries they checked are unchanged.
        fingerprint = validation_fingerprint(entries)
        heading = "## Validation (state level: allcause - not_cause == cause)"
        if args.validate:
            results = validate(entries)
            section = (f"{heading}\n\nRun {time.strftime('%Y-%m-%d')} for fingerprint "
                       f"`{fingerprint}`.\n\n" + "\n".join(f"* {r}" for r in results) + "\n")
            failed = any(r.startswith("MISMATCH") for r in results)
        else:
            old = notes_path.read_text() if notes_path.exists() else ""
            previous = old[old.index(heading):] if heading in old else ""
            was_validated = bool(previous) and "**Not validated**" not in previous
            failed = False
            if was_validated and f"`{fingerprint}`" in previous:
                section = previous  # same queries as last validated: keep the results
            else:
                why = ("the causes, complements or years changed since the last validation"
                       if was_validated else "not yet run for these definitions")
                section = (f"{heading}\n\n**Not validated** for fingerprint `{fingerprint}` ({why}). "
                           f"Run `wonder-build <spec> --validate`.\n")
                print(f"Not validated ({why}); consider --validate")
        notes_path.write_text(notes + "\n" + section)
        print(f"wrote {notes_path}")
        if failed:
            sys.exit(f"Validation found mismatches; see {notes_path}")

if __name__ == "__main__":
    main()
