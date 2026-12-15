"""Registry of the WONDER forms this tool can fill in.

To add a form: create a ``Dataset`` (usually in a new module) and add it to
``DATASETS`` below. The key is what configs put after ``dataset:``.
"""

from wonder.datasets.base import Dataset
from wonder.datasets.ucd import UCD_1999_2020, UCD_2018_SINGLE_RACE

DATASETS: dict[str, Dataset] = {d.key: d for d in (UCD_2018_SINGLE_RACE, UCD_1999_2020)}

__all__ = ["DATASETS", "Dataset"]
