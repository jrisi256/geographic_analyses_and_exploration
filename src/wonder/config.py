"""Reading query configs (YAML).

A config file holds either one query:

    name: overdoses_by_state
    dataset: ucd-icd10-expanded
    group_by: [State, Year]
    icd10: [X40-X44]

or a batch, where ``defaults`` is merged into every query:

    defaults:
      dataset: ucd-icd10-expanded
      group_by: [County, Year]
    queries:
      - name: drugs
        icd10: [X40-X44, X60-X64, X85, Y10-Y14]
      - name: suicide
        icd10: [X60-X84, Y87.0]
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from wonder.datasets import DATASETS, Dataset
from wonder.form import ConfigError


@dataclass
class Query:
    name: str
    dataset: Dataset
    values: dict[str, Any] = field(default_factory=dict)
    source: Path | None = None

    def value(self, key: str, default: Any) -> Any:
        return self.values.get(key, default)


def _merge(defaults: dict, query: dict) -> dict:
    out = dict(defaults)
    for key, val in query.items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = {**out[key], **val}
        else:
            out[key] = val
    return out


def _build(raw: dict, fallback_name: str | None, source: Path) -> Query:
    raw = dict(raw)
    name = raw.pop("name", None) or fallback_name
    if not name:
        raise ConfigError(f"{source}: every query in a batch needs a 'name'")
    key = raw.pop("dataset", None)
    if key not in DATASETS:
        raise ConfigError(f"{source} [{name}]: dataset must be one of {', '.join(DATASETS)}, got {key!r}")
    dataset = DATASETS[key]
    unknown = set(raw) - dataset.section_keys()
    if unknown:
        raise ConfigError(
            f"{source} [{name}]: unknown keys {sorted(unknown)}. "
            f"Valid keys: name, dataset, {', '.join(sorted(dataset.section_keys()))}"
        )
    raw.setdefault("title", name)
    return Query(name=str(name), dataset=dataset, values=raw, source=source)


def load_file(path: Path) -> list[Query]:
    data = yaml.safe_load(path.read_text()) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a mapping at the top level")
    if "queries" in data:
        defaults = data.get("defaults") or {}
        return [_build(_merge(defaults, q), None, path) for q in data["queries"]]
    return [_build(data, path.stem, path)]


def load(paths: list[Path]) -> list[Query]:
    """Load configs from files and/or directories of *.yaml / *.yml files."""
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted([*p.glob("*.yaml"), *p.glob("*.yml")]))
        elif p.exists():
            files.append(p)
        else:
            raise ConfigError(f"Config not found: {p}")
    queries = [q for f in files for q in load_file(f)]
    names = [q.name for q in queries]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        raise ConfigError(f"Query names must be unique (they become file names): {sorted(dupes)}")
    return queries
