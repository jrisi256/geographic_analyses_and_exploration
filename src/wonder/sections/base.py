"""The interface every form section implements."""

from __future__ import annotations

from typing import Any, ClassVar

from wonder.form import Form


class Section:
    """One part of a WONDER request form.

    Subclasses set ``key`` (the name used in the YAML config) and ``default``
    (used when the config leaves the key out), and implement ``apply``.

    To support a new part of a form: write a subclass in its own module, then
    add an instance to the ``sections`` list of each dataset that has it.
    """

    key: ClassVar[str]
    default: Any = None

    def apply(self, form: Form, value: Any) -> None:
        raise NotImplementedError


def as_list(value: Any) -> list:
    """Let configs write a single item without wrapping it in a list."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def is_all(value: Any) -> bool:
    items = as_list(value)
    return not items or (len(items) == 1 and str(items[0]).lower() in ("all", "*all*"))
