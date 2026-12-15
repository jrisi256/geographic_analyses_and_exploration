"""Underlying Cause of Death forms.

The two forms share every section used here; they differ in dataset code,
years covered, and some choices (race variables, urbanization schemes, ...).
Those choices are read from the live page, so they need no code here.
"""

from wonder.datasets.base import Dataset
from wonder.sections import AgeGroups, GroupBy, ICD10Codes, Measures, OtherOptions, Title, Years


def _ucd_sections():
    return [GroupBy(), Measures(), Title(), AgeGroups(), Years(), ICD10Codes(), OtherOptions()]


UCD_2018_SINGLE_RACE = Dataset(
    key="ucd-icd10-expanded",
    code="D158",
    url="https://wonder.cdc.gov/ucd-icd10-expanded.html",
    label="Underlying Cause of Death, 2018 onwards, Single Race",
    sections=_ucd_sections(),
)

UCD_1999_2020 = Dataset(
    key="ucd-icd10",
    code="D76",
    url="https://wonder.cdc.gov/ucd-icd10.html",
    label="Underlying Cause of Death, 1999-2020 (bridged race)",
    sections=_ucd_sections(),
)
