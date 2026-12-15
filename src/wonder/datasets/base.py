from __future__ import annotations

from dataclasses import dataclass, field

from wonder.sections.base import Section


@dataclass(frozen=True)
class Dataset:
    key: str  # name used in configs, e.g. "ucd-icd10-expanded"
    code: str  # WONDER's dataset code, e.g. "D158"
    url: str  # the page with the "I Agree" button
    label: str
    sections: list[Section] = field(default_factory=list)

    def section_keys(self) -> set[str]:
        return {s.key for s in self.sections}
