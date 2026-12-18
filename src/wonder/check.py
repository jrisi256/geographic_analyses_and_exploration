"""The ``wonder-check`` command: check downloaded WONDER files before using them.

    uv run wonder-check                      # checks raw/wonder
    uv run wonder-check raw/wonder > check_report.txt

Files are grouped into sets by name, <prefix>_<list>_<all|noYYYY>.tsv (e.g. all
the ucd1999_not_suicide_* files). For every file it checks that the notes file
exists and isn't cut off, that the table has rows and no blank death counts,
and that the title in the notes matches the file name. For every set it checks
that the "all" file is there, that each noYYYY file covers exactly the set's
years minus YYYY, that no year's file is missing, that every file comes from
the same WONDER release (the "Dataset:" line in the notes), and that every file
lists the same places (e.g. counties).

It only reads files; it never changes them or contacts WONDER. It prints a
report and exits with 0 when everything is OK, 1 when there are problems.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

NAME = re.compile(r"^([A-Za-z0-9]+)_(.+)_(all|no(\d{4}))$")
KEY_LINE = re.compile(r'^"[A-Za-z][A-Za-z /-]*: ')  # a new "Key: value" line in the notes


@dataclass
class FileInfo:
    name: str
    prefix: str
    list_name: str
    left_out: int | None  # the year a noYYYY file leaves out; None for "all"
    problems: list[str] = field(default_factory=list)
    release: str | None = None
    years: list[int] | None = None
    places: frozenset[str] | None = None


def notes_years(lines: list[str]) -> list[int] | None:
    """Years from the notes' "Year/Month:" line (which can wrap onto further
    lines). WONDER omits that line when a query covers every year the dataset
    has; the range is then taken from the "Dataset: ..., 2018-2025, ..." line.
    """
    for i, line in enumerate(lines):
        if line.startswith('"Year/Month:'):
            text = line
            for nxt in lines[i + 1:]:
                if KEY_LINE.match(nxt):
                    break
                text += " " + nxt
            return [int(y) for y in re.findall(r"\b(?:19|20)\d\d\b", text)]
    for line in lines:
        if line.startswith('"Dataset:'):
            m = re.search(r"(\d{4})-(\d{4})", line)
            if m:
                return list(range(int(m[1]), int(m[2]) + 1))
    return None


def read_file(tsv: Path) -> FileInfo:
    m = NAME.match(tsv.stem)
    assert m  # caller only passes matching names
    info = FileInfo(tsv.stem, m[1], m[2], int(m[4]) if m[4] else None)

    notes_path = tsv.with_name(tsv.stem + "_notes.txt")
    if not notes_path.exists():
        info.problems.append("notes file missing")
    else:
        lines = notes_path.read_text(encoding="utf-8", errors="replace").splitlines()
        text = "\n".join(lines)
        if '"Query Date:' not in text:
            info.problems.append("notes file looks cut off (no query date)")
        if f'"Title: {tsv.stem}"' not in text:
            info.problems.append("title in the notes doesn't match the file name")
        dataset = next((ln for ln in lines if ln.startswith('"Dataset:')), None)
        info.release = dataset.strip('"').removeprefix("Dataset: ") if dataset else None
        if info.release is None:
            info.problems.append("no Dataset line in the notes")
        info.years = notes_years(lines)
        if info.years is None:
            info.problems.append("can't tell which years it covers")

    try:
        with open(tsv, newline="", encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f, delimiter="\t") if r.get("Notes", "") == ""]
    except (OSError, csv.Error) as e:
        info.problems.append(f"table unreadable ({e.__class__.__name__})")
        return info
    if not rows:
        info.problems.append("table has no rows")
        return info
    if any(not (r.get("Deaths") or "").strip() for r in rows):
        info.problems.append("blank death counts")
    code_col = next((c for c in rows[0] if c and c.endswith(" Code")), None)
    if code_col:
        info.places = frozenset(r[code_col] for r in rows)
    return info


def check_set(files: list[FileInfo]) -> list[str]:
    """Problems with a set of files that belong together (one prefix and list)."""
    problems = []
    all_file = next((f for f in files if f.left_out is None), None)
    if all_file is None:
        problems.append("the all-years file is missing")
    elif all_file.years:
        years = set(all_file.years)
        present = {f.left_out for f in files if f.left_out is not None}
        for y in sorted(years - present):
            problems.append(f"missing: {all_file.prefix}_{all_file.list_name}_no{y}")
        for f in files:
            if f.left_out is None or f.years is None:
                continue
            if f.left_out not in years:
                problems.append(f"{f.name}: leaves out {f.left_out}, which the set doesn't cover")
            elif set(f.years) != years - {f.left_out}:
                problems.append(f"{f.name}: covers {_ranges(f.years)}, expected {_ranges(years - {f.left_out})}")

    releases = defaultdict(list)
    for f in files:
        if f.release:
            releases[f.release].append(f.name)
    if len(releases) > 1:
        parts = "; ".join(f'{len(v)} from "{k}"' for k, v in releases.items())
        problems.append(f"mixed WONDER releases: {parts}")

    places = [f for f in files if f.places is not None]
    if places:
        reference = max((f.places for f in places), key=lambda p: sum(g.places == p for g in places))
        for f in places:
            if f.places != reference:
                problems.append(f"{f.name}: lists {len(f.places)} places, the rest of the set {len(reference)}")

    for f in files:
        problems += [f"{f.name}: {p}" for p in f.problems]
    return problems


def _ranges(years) -> str:
    ys = sorted(years)
    out, start = [], None
    for i, y in enumerate(ys):
        start = y if start is None else start
        if i + 1 == len(ys) or ys[i + 1] != y + 1:
            out.append(str(y) if start == y else f"{start}-{y}")
            start = None
    return ", ".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(
        prog="wonder-check",
        description="Check downloaded WONDER files (completeness, years, release) before using them.",
        epilog="examples:\n"
               "  uv run wonder-check\n"
               "  uv run wonder-check raw/wonder\n"
               "  uv run wonder-check raw/wonder > check_report.txt   # also save the report\n\n"
               "Only reads files. Exit code 0 = all OK, 1 = problems found.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("folder", type=Path, nargs="?", default=Path("raw/wonder"),
                    help="folder of downloaded files (default: raw/wonder)")
    args = ap.parse_args()
    folder: Path = args.folder
    if not folder.is_dir():
        sys.exit(f"No such folder: {folder}")

    print(f"Checking {folder} ...")
    leftovers = sorted(p.name for p in folder.glob("*.download"))
    tsvs = sorted(folder.glob("*.tsv"))
    other = [p.name for p in tsvs if not NAME.match(p.stem)]
    infos = [read_file(p) for p in tsvs if NAME.match(p.stem)]

    sets: dict[tuple[str, str], list[FileInfo]] = defaultdict(list)
    for info in infos:
        sets[(info.prefix, info.list_name)].append(info)

    bad_sets = 0
    for prefix in sorted({p for p, _ in sets}, reverse=True):
        releases = {f.release for (p, _), fs in sets.items() if p == prefix for f in fs if f.release}
        print(f"  {prefix} ({' / '.join(sorted(releases)) or 'release unknown'})")
        for (p, list_name), files in sorted(sets.items()):
            if p != prefix:
                continue
            problems = check_set(files)
            width = max(len(n) for _, n in sets)
            status = "OK" if not problems else "PROBLEMS"
            print(f"    {list_name:<{width}}  {len(files):>3} files   {status}")
            for problem in problems:
                print(f"      - {problem}")
            bad_sets += bool(problems)

    if leftovers:
        print(f"\nLeftover partial downloads (interrupted saves; safe to delete): {', '.join(leftovers)}")
    if (folder / "failed.txt").exists():
        print(f"\nNote: {folder / 'failed.txt'} lists queries that failed in the last download run.")
    if other:
        print(f"\nNot checked (names don't follow <prefix>_<list>_<all|noYYYY>): {', '.join(other)}")

    summary = f"\n{len(infos)} files in {len(sets)} set{'s' if len(sets) != 1 else ''}: "
    if bad_sets or leftovers:
        print(summary + f"{bad_sets} set(s) with problems" + (", plus leftover files" if leftovers else ""))
        sys.exit(1)
    print(summary + "all OK")


if __name__ == "__main__":
    main()
