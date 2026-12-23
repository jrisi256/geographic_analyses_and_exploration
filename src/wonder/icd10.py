"""WONDER's ICD-10 code tree, and complements of code lists.

WONDER organises ICD-10 as chapters (A00-B99) > sub-chapters (A00-A09, with an
extra level in places) > three-character codes (A00) > four-character codes
(A00.0). The full tree is too big to download at once, so ``Tree`` holds only
the parts seen so far, and ``explore`` opens just the branches a set of code
lists needs, a level at a time, in WONDER's Finder Tool.

The complement of a code list is every death *not* in it, written with as few
WONDER node ids as possible: whole chapters where nothing is selected, then
sub-chapters, codes and sub-codes only where a selection cuts through them.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from wonder.browser import Session
from wonder.config import Query
from wonder.datasets import Dataset
from wonder.form import ConfigError
from wonder.sections.core import expand_icd10

_TOP = "~"  # sorts after digits and ".", so "A09~" is past A09.9


def _span(code: str) -> tuple[str, str]:
    """The interval of codes a node id covers, as sortable string bounds."""
    lo, _, hi = code.partition("-")
    hi = hi or lo
    return lo, hi if "." in hi else hi + _TOP


def _reverse(s: str) -> tuple:
    """Sort key that orders strings in reverse (so wider intervals come first)."""
    return tuple(-ord(ch) for ch in s) + (1,)


@dataclass
class Node:
    id: str
    label: str
    expandable: bool  # WONDER shows "+"/"-" before nodes that have children
    lo: str = ""
    hi: str = ""
    children: list[Node] = field(default_factory=list)


class Tree:
    """The known part of a dataset's ICD-10 tree. Saved as {id: [label, expandable]}."""

    def __init__(self, nodes: dict[str, tuple[str, bool]] | None = None):
        self.raw: dict[str, tuple[str, bool]] = dict(nodes or {})
        self._build()

    @classmethod
    def load(cls, path: Path) -> Tree:
        return cls({k: tuple(v) for k, v in json.loads(path.read_text()).items()}) if path.exists() else cls()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.raw, indent=0, sort_keys=True) + "\n")

    def add(self, nodes: dict[str, tuple[str, bool]]) -> None:
        self.raw.update(nodes)
        self._build()

    def _build(self) -> None:
        self.nodes = {k: Node(k, label, exp, *_span(k)) for k, (label, exp) in self.raw.items()}
        # Parent = the smallest node containing it. Sorted by start, widest
        # first, a stack of open ancestors finds each parent in one pass.
        self.roots: list[Node] = []
        stack: list[Node] = []
        for node in sorted(self.nodes.values(), key=lambda n: (n.lo, _reverse(n.hi))):
            while stack and not (stack[-1].lo <= node.lo and node.hi <= stack[-1].hi):
                stack.pop()
            (stack[-1].children if stack else self.roots).append(node)
            stack.append(node)

    # -- what still needs opening ------------------------------------------------

    def to_open(self, items: list) -> set[str]:
        """Unopened nodes that must be opened to check ``items`` and take its complement."""
        codes = expand_icd10(items)
        selected = [_span(c) for c in codes]
        need: set[str] = set()

        for code in codes:  # nodes on the way down to each selected code
            node = self._deepest_containing(*_span(code))
            if node and node.id != code and node.expandable and not node.children:
                need.add(node.id)

        def walk(n: Node) -> None:  # nodes a selection cuts through
            if self._covered(n, selected) or not self._touched(n, selected):
                return
            if n.expandable and not n.children:
                need.add(n.id)
            for child in n.children:
                walk(child)

        for root in self.roots:
            walk(root)
        return need

    def _deepest_containing(self, lo: str, hi: str) -> Node | None:
        found, level = None, self.roots
        while True:
            nxt = next((n for n in level if n.lo <= lo and hi <= n.hi), None)
            if nxt is None:
                return found
            found, level = nxt, nxt.children

    @staticmethod
    def _covered(n: Node, selected) -> bool:
        return any(lo <= n.lo and n.hi <= hi for lo, hi in selected)

    @staticmethod
    def _touched(n: Node, selected) -> bool:
        return any(lo <= n.hi and n.lo <= hi for lo, hi in selected)

    # -- results -----------------------------------------------------------------

    def check(self, items: list) -> None:
        unknown = [c for c in expand_icd10(items) if c not in self.nodes]
        if unknown:
            raise ConfigError(f"Not in WONDER's ICD-10 tree: {', '.join(unknown)}")

    def split_codes(self, items: list) -> list[str]:
        """Three-character codes that ``items`` only partly include (e.g. K85
        when only K85.2 is selected). Deaths recorded under the plain code, with
        no fourth character, are in neither the selection nor its complement.
        """
        selected = [_span(c) for c in expand_icd10(items)]
        return sorted(
            n.id for n in self.nodes.values()
            if "-" not in n.id and "." not in n.id
            and self._touched(n, selected) and not self._covered(n, selected)
        )

    def complement(self, items: list, undivided: set[str] | frozenset[str] = frozenset()) -> list[str]:
        """Node ids covering every code not covered by ``items``.

        Codes in ``undivided`` are treated as having no sub-codes (for years in
        which deaths were recorded only under the plain code): if ``items``
        includes part of one, that part is empty, so the whole code goes in
        the complement. Ranges carry a leading "=" so the scraper sends them to
        WONDER as is.
        """
        self.check(items)
        selected = [_span(c) for c in expand_icd10(items)]
        out: list[str] = []

        def walk(n: Node) -> None:
            if self._covered(n, selected):
                return
            if not self._touched(n, selected) or n.id in undivided:
                out.append(f"={n.id}" if "-" in n.id else n.id)
                return
            if not n.children:
                raise ConfigError(f"{n.id} is only partly selected but has no known sub-codes")
            for child in n.children:
                walk(child)

        for root in self.roots:
            walk(root)
        return out


def plain_code_years(dataset: Dataset, codes: list[str], years: list[int],
                     cache: Path) -> dict[str, dict[str, str]]:
    """For each code, the years with deaths recorded under the plain code alone.

    Asks WONDER for the codes' deaths by Year x Cause of death, ten codes per
    query. Results are cached with the years they covered; codes are checked
    again whenever ``years`` goes beyond those (e.g. after WONDER adds a year).
    Returns {code: {year: deaths}}, where deaths may be "Suppressed"; an empty
    dict means the plain code was not used in the years checked.
    """
    saved = json.loads(cache.read_text()) if cache.exists() else {}
    checked = set(saved.get("years_checked", []))
    known: dict[str, dict[str, str]] = saved.get("codes", {})
    if not set(years) <= checked:
        known, checked = {}, set()  # new years: every code needs checking again
    todo = [c for c in codes if c not in known]
    if not todo:
        return {c: known[c] for c in codes}

    rows: list[dict[str, str]] = []
    chunks = [todo[i:i + 10] for i in range(0, len(todo), 10)]  # big requests can time out
    with Session() as session:
        for i, chunk in enumerate(chunks, 1):
            print(f"  {dataset.key}: checking which years record codes without sub-codes "
                  f"({i}/{len(chunks)}: {', '.join(chunk)})")
            if i > 1:
                time.sleep(15)  # same pace as downloads
            q = Query(name=f"plain_codes_{i}", dataset=dataset,
                      values={"group_by": ["Year", "Cause of death"], "icd10": chunk})
            rows += [r for r in session.table(q) if r["Notes"] == ""]
    for code in todo:
        known[code] = {
            r["Year Code"].strip(): r["Deaths"].strip()
            for r in rows
            if r["Cause of death Code"].strip() == code and r["Deaths"].strip() not in ("0", "")
        }
    # Years these queries covered (every year of the dataset). Codes kept from
    # the cache were checked for ``checked`` years, so coverage is the overlap.
    covered = {int(r["Year Code"].strip()) for r in rows if r["Year Code"].strip().isdigit()}
    if checked:
        covered &= checked
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"years_checked": sorted(covered), "codes": known},
                                indent=1, sort_keys=True) + "\n")
    return {c: known[c] for c in codes}


def explore(dataset: Dataset, tree: Tree, code_lists: list[list]) -> None:
    """Open, in WONDER's Finder Tool, every branch the code lists need. Updates ``tree``."""
    if tree.raw and not any(tree.to_open(c) for c in code_lists):
        return
    with Session() as session:
        page = session.open_form(dataset)
        var = f"{dataset.code}.V2"
        select = f"select[name='F_{var}']"

        def read() -> dict[str, tuple[str, bool]]:
            opts = page.eval_on_selector(
                select, "s => Array.from(s.options).map(o => [o.value, o.text.replace(/\\s+/g, ' ').trim()])"
            )
            return {v: (t.lstrip("+- ").strip(), t[:1] in "+-") for v, t in opts if v != "*All*"}

        visible = read()  # a fresh form lists only the chapters
        tree.add(visible)
        for round_ in range(1, 20):
            need = set().union(*(tree.to_open(c) for c in code_lists))
            if not need:
                return
            # A node known from an earlier run may not be listed yet, because the
            # branches above it are closed again: open the closest listed one instead.
            listed = Tree(visible)
            opening = {node.id for n in need if (node := listed._deepest_containing(*_span(n)))}
            print(f"  {dataset.key}: opening {len(opening)} node(s), round {round_}")
            page.select_option(select, sorted(opening))
            with page.expect_navigation(timeout=300_000):
                page.click(f"input[name='finder-action-{var}-Open']", no_wait_after=True)
            page.wait_for_selector(select)
            page.wait_for_function("() => window.formHasLoaded === true", timeout=120_000)
            before, visible = visible, read()
            tree.add(visible)
            if not set(visible) - set(before):
                raise RuntimeError(f"Opening {sorted(opening)} in WONDER showed no new codes")
        raise RuntimeError("ICD-10 tree exploration did not finish")
