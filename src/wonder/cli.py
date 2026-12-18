"""The ``wonder`` command.

    uv run wonder --config queries/example_single.yaml
    uv run wonder --config queries/              # every YAML file in a folder
    uv run wonder --list-choices ucd-icd10       # labels usable in configs
    uv run wonder --show-defaults ucd-icd10      # config keys and their defaults

For generating large batch files, see ``wonder-build`` (build.py).
"""

from __future__ import annotations

import argparse
import fnmatch
import sys
import time
from pathlib import Path

import yaml

from wonder.browser import QueryRejected, RateLimited, Session
from wonder.config import load
from wonder.datasets import DATASETS
from wonder.form import ConfigError


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="wonder", description="Run CDC WONDER queries from YAML configs.",
        epilog="To generate large leave-one-year-out batches (with complements and coding notes) "
               "from a spec, see: uv run wonder-build --help. To check downloaded files, see: "
               "uv run wonder-check --help",
    )
    p.add_argument("--config", type=Path, action="append", default=[],
                   help="YAML config file or folder of them; repeat for several")
    p.add_argument("--output-dir", type=Path, default=Path("raw/wonder"),
                   help="where results are saved (default: raw/wonder)")
    p.add_argument("--delay", type=float, default=15,
                   help="seconds to wait between queries (default: 15)")
    p.add_argument("--retries", type=int, default=2,
                   help="extra attempts after a timeout or browser error (default: 2)")
    p.add_argument("--only", metavar="PATTERN", action="append", default=[],
                   help="run only queries whose name matches PATTERN (* = anything, e.g. "
                        "'*_suicide_*'); repeat to match any of several. Patterns can match more "
                        "than intended ('*_homicide_*' also matches homicide_legal): check with --dry-run")
    p.add_argument("--dry-run", action="store_true",
                   help="list the queries that would run, without running them")
    p.add_argument("--final-wait", type=float, default=180,
                   help="seconds to wait before one more pass over queries that failed "
                        "(default: 180; -1 to skip the extra pass)")
    p.add_argument("--overwrite", action="store_true",
                   help="re-run queries whose results already exist")
    p.add_argument("--headed", action="store_true", help="show the browser window")
    p.add_argument("--list-choices", metavar="DATASET", choices=list(DATASETS),
                   help=f"print group_by and age group labels for a dataset ({', '.join(DATASETS)})")
    p.add_argument("--show-defaults", metavar="DATASET", choices=list(DATASETS),
                   help="print every config key a dataset accepts, with its default")
    args = p.parse_args(argv)
    if not (args.config or args.list_choices or args.show_defaults):
        p.error("give --config, --list-choices or --show-defaults")
    return args


def _list_choices(key: str, headed: bool) -> None:
    with Session(headed) as session:
        for field, opts in session.list_choices(DATASETS[key]).items():
            print(f"\n{field}:")
            for value, label in opts:
                print(f"  {label:<45} {value}")


def _show_defaults(key: str) -> None:
    """Print the defaults straight from the section classes, as YAML.

    Reading them from the code means this can never drift out of date.
    """
    dataset = DATASETS[key]
    defaults = {"name": "<file name, or required in a batch>", "dataset": key}
    defaults |= {s.key: s.default for s in dataset.sections}
    defaults["title"] = "<the query's name>"
    if defaults.get("group_by") is None:
        defaults["group_by"] = "<required: 1-5 variables, see --list-choices>"
    print(f"# Config defaults for {key} ({dataset.code}: {dataset.label})")
    print("# Deaths, Population and Crude Rate are always included.")
    print("# Form sections not listed here stay at WONDER's own default (All).")
    print(yaml.safe_dump(defaults, sort_keys=False, default_flow_style=None, width=200), end="")


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.show_defaults:
        _show_defaults(args.show_defaults)
        return 0
    if args.list_choices:
        _list_choices(args.list_choices, args.headed)
        return 0

    try:
        queries = load(args.config)
    except ConfigError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 2
    if args.only:
        queries = [q for q in queries if any(fnmatch.fnmatchcase(q.name, pat) for pat in args.only)]
        if not queries:
            print(f"No query names match {args.only}", file=sys.stderr)
            return 2
    if args.dry_run:
        for q in queries:
            done = (args.output_dir / f"{q.name}.tsv").exists() and not args.overwrite
            print(f"{q.name} ({q.dataset.key}){'  [already saved]' if done else ''}")
        print(f"\n{len(queries)} queries")
        return 0

    todo = []
    for i, q in enumerate(queries, 1):
        if (args.output_dir / f"{q.name}.tsv").exists() and not args.overwrite:
            print(f"[{i}/{len(queries)}] {q.name}: already saved, skipping (use --overwrite to redo)")
        else:
            todo.append(q)

    failures: dict[str, str] = {}  # query name -> last error
    try:
        with Session(args.headed) as session:
            retryable = _run_pass(session, todo, args, failures, "")
            if retryable and args.final_wait >= 0:
                print(f"\n{len(retryable)} queries failed; waiting {args.final_wait:g} s, then retrying them",
                      file=sys.stderr)
                time.sleep(args.final_wait)
                _run_pass(session, retryable, args, failures, "retry pass ")
    except RateLimited as e:
        print(f"\nSTOPPED: WONDER has temporarily blocked this IP address:\n  {e}\n"
              "Wait at least that long, then re-run the same command; saved results are skipped.",
              file=sys.stderr)
        return 3

    log = args.output_dir / "failed.txt"
    if failures:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        log.write_text("".join(f"{name}\t{err.splitlines()[0] if err else ''}\n" for name, err in failures.items()))
        print(f"\n{len(failures)} of {len(queries)} queries failed: {', '.join(failures)}\n"
              f"Details in {log}; re-run the same command to retry them.", file=sys.stderr)
        return 1
    log.unlink(missing_ok=True)  # a clean run clears an old failure log
    return 0


def _run_pass(session: Session, queries: list, args: argparse.Namespace,
              failures: dict[str, str], label: str) -> list:
    """Run queries in order. Returns those that failed for retryable reasons."""
    retryable = []
    for i, q in enumerate(queries, 1):
        prefix = f"[{label}{i}/{len(queries)}] {q.name} ({q.dataset.key})"
        if i > 1 and args.delay > 0:
            time.sleep(args.delay)  # be polite to WONDER between requests
        try:
            path = session.run_with_retries(
                q, args.output_dir, args.retries, log=lambda m: print(f"{prefix}: {m}", file=sys.stderr)
            )
            print(f"{prefix}: saved {path}")
            failures.pop(q.name, None)
        except RateLimited:
            raise  # stop everything: retrying only extends the block
        except (ConfigError, QueryRejected) as e:
            print(f"{prefix}: FAILED, request rejected:\n  {e}", file=sys.stderr)
            failures[q.name] = f"rejected: {e}"
        except Exception as e:  # timeouts, network or browser errors, after all retries
            print(f"{prefix}: FAILED after {args.retries + 1} attempts: {e}", file=sys.stderr)
            failures[q.name] = f"{e.__class__.__name__}: {e}"
            retryable.append(q)
    return retryable


if __name__ == "__main__":
    sys.exit(main())
