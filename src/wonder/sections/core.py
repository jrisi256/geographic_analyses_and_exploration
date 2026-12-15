"""Sections shared by the WONDER mortality forms (D158, D76, ...)."""

from __future__ import annotations

import re
from typing import Any

from wonder.form import ConfigError, Form
from wonder.sections.base import Section, as_list, is_all


class Title(Section):
    """Title shown in the results and the export's footnotes."""

    key = "title"
    default = ""

    def apply(self, form: Form, value: Any) -> None:
        form.page.fill("input[name='O_title']", str(value or ""))


class GroupBy(Section):
    """"Group Results By": up to five variables, by label ("State") or code."""

    key = "group_by"
    default = None  # required: there is no sensible default
    slots = 5

    def apply(self, form: Form, value: Any) -> None:
        items = as_list(value)
        if not 1 <= len(items) <= self.slots:
            raise ConfigError(f"group_by needs 1 to {self.slots} variables, got {len(items)}")
        for i in range(1, self.slots + 1):
            wanted = [items[i - 1]] if i <= len(items) else ["*None*"]
            form.select(f"B_{i}", wanted, "group_by variable")


class Measures(Section):
    """Optional measures. Deaths, Population and Crude Rate are always included.

    Every measure named here is ticked and every other one is unticked, so the
    config fully describes the request.
    """

    key = "measures"
    default = ["crude_rate_ci", "crude_rate_se"]

    # config name -> checkbox id on the form
    checkboxes = {
        "crude_rate_ci": "CM_32",
        "crude_rate_se": "CM_31",
        "percent_of_total": "CM_9",
    }
    age_adjusted = {
        "age_adjusted_rate": "CO_aar_enable",
        "age_adjusted_ci": "CO_aar_CI",
        "age_adjusted_se": "CO_aar_SE",
    }

    def apply(self, form: Form, value: Any) -> None:
        wanted = {str(m).lower() for m in as_list(value)}
        known = self.checkboxes | self.age_adjusted
        unknown = wanted - set(known)
        if unknown:
            raise ConfigError(
                f"Unknown measures {sorted(unknown)}. Choices are: {', '.join(known)} "
                "(deaths, population and crude rate are always included)"
            )
        # Asking for the age-adjusted CI/SE implies the age-adjusted rate itself.
        if wanted & {"age_adjusted_ci", "age_adjusted_se"}:
            wanted.add("age_adjusted_rate")

        for name, box in self.checkboxes.items():
            form.set_checkbox(box, name in wanted)
        # The rate box must be ticked first: it enables the CI and SE boxes.
        form.set_checkbox(self.age_adjusted["age_adjusted_rate"], "age_adjusted_rate" in wanted)
        if "age_adjusted_rate" in wanted:
            form.set_checkbox(self.age_adjusted["age_adjusted_ci"], "age_adjusted_ci" in wanted)
            form.set_checkbox(self.age_adjusted["age_adjusted_se"], "age_adjusted_se" in wanted)


class AgeGroups(Section):
    """Age filter. ``type`` picks the age scheme, ``values`` the groups.

    Example:  age_groups: {type: ten_year, values: ["25-34 years", "35-44"]}
    Values may be labels or codes. Leaving ``values`` out means all ages.
    """

    key = "age_groups"
    default = {"type": "ten_year", "values": "all"}

    types = {"ten_year": "V5", "five_year": "V51", "single_year": "V52", "infant": "V6"}

    def apply(self, form: Form, value: Any) -> None:
        if not isinstance(value, dict):
            value = {"values": value}  # allow  age_groups: [..]  shorthand
        kind = value.get("type", "ten_year")
        if kind not in self.types:
            raise ConfigError(f"Unknown age_groups type {kind!r}. Choices are: {', '.join(self.types)}")
        var = form.var(self.types[kind])
        form.click_radio(f"RO_age{var}")
        values = value.get("values", "all")
        if is_all(values):
            # infant ages use "00" for "all"; take whatever option is first
            form.page.select_option(f"select[name='V_{var}']", form.options(f"V_{var}")[0][0])
        else:
            form.select(f"V_{var}", as_list(values), "age group")


def _expand_years(items: list) -> list[str]:
    out = []
    for item in items:
        m = re.fullmatch(r"\s*(\d{4})\s*-\s*(\d{4})\s*", str(item))
        if m:
            out.extend(str(y) for y in range(int(m[1]), int(m[2]) + 1))
        else:
            out.append(str(item).strip())  # a year, or a month code like 2020/01
    return out


class Years(Section):
    """Years (or year/month codes like "2020/01"). Ranges like "2018-2020" are expanded."""

    key = "years"
    default = "all"

    def apply(self, form: Form, value: Any) -> None:
        if not is_all(value):
            form.finder_codes("V1", _expand_years(as_list(value)))


_ICD = re.compile(r"([A-Z])(\d{2})(?:\.(\d))?")


def expand_icd10(items: list) -> list[str]:
    """Expand ranges like "X40-X44" or "K70.0-K70.4" into single codes.

    Prefix a range with "=" (e.g. "=D50-D89", "=A00-B99") to send it unchanged,
    for WONDER's chapter and sub-chapter ids.

    WONDER only accepts codes (or chapter/sub-chapter ids) that appear in its
    finder tree, and rejects arbitrary ranges.
    """
    out: list[str] = []
    for item in items:
        text = str(item).strip().upper()
        if text.startswith("="):  # "=D50-D89": a WONDER chapter / sub-chapter id, sent as is
            out.append(text[1:].strip())
            continue
        if "-" not in text:
            out.append(text)
            continue
        lo, hi = (part.strip() for part in text.split("-", 1))
        a, b = _ICD.fullmatch(lo), _ICD.fullmatch(hi)
        if not (a and b) or a[1] != b[1] or bool(a[3]) != bool(b[3]):
            raise ConfigError(
                f"Can't expand ICD-10 range {item!r}: both ends must share a letter and "
                "precision (e.g. X40-X44 or K70.0-K70.4). For a WONDER chapter or "
                f"sub-chapter id, prefix it with '=' (e.g. ={text}); otherwise list codes separately."
            )
        if a[3] is None:  # three-character codes
            out.extend(f"{a[1]}{n:02d}" for n in range(int(a[2]), int(b[2]) + 1))
        else:
            if a[2] != b[2]:
                raise ConfigError(f"Can't expand ICD-10 range {item!r}: four-character ranges must share a stem")
            out.extend(f"{a[1]}{a[2]}.{d}" for d in range(int(a[3]), int(b[3]) + 1))
    return list(dict.fromkeys(out))  # drop duplicates, keep order


class ICD10Codes(Section):
    """Underlying cause of death as ICD-10 codes. Ranges are expanded."""

    key = "icd10"
    default = "all"

    def apply(self, form: Form, value: Any) -> None:
        form.click_radio(f"RO_ucd{form.var('V2')}")
        if not is_all(value):
            form.finder_codes("V2", expand_icd10(as_list(value)))


class OtherOptions(Section):
    """"Other Options". Export is always on (that's how results are saved)."""

    key = "options"
    default = {
        "show_totals": True,
        "show_zeros": True,
        "show_suppressed": True,
        "precision": 4,
        "timeout_minutes": 10,
    }
    checkboxes = {
        "show_totals": "CO_show_totals",
        "show_zeros": "CO_show_zeros",
        "show_suppressed": "CO_show_suppressed",
    }

    def apply(self, form: Form, value: Any) -> None:
        opts = {**self.default, **(value or {})}
        unknown = set(opts) - set(self.default)
        if unknown:
            raise ConfigError(f"Unknown options {sorted(unknown)}. Choices are: {', '.join(self.default)}")
        form.set_checkbox("export-option", True)
        form.page.select_option("#export-format", "tsv")
        for name, box in self.checkboxes.items():
            form.set_checkbox(box, bool(opts[name]))
        form.page.select_option("select[name='O_precision']", str(opts["precision"]))
        form.page.select_option("select[name='O_timeout']", str(int(opts["timeout_minutes"]) * 60))

