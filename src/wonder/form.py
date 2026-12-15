"""Small helpers for filling in a WONDER request form.

Sections use a ``Form`` object instead of talking to Playwright directly, so
the WONDER-specific quirks (field naming, the "Advanced Finder" text boxes,
matching options by label or code) live in one place.
"""

from __future__ import annotations

from dataclasses import dataclass

from playwright.sync_api import Page


class ConfigError(ValueError):
    """A query config asks for something the form does not offer."""


@dataclass
class Form:
    page: Page
    code: str  # dataset code, e.g. "D158"

    def var(self, suffix: str) -> str:
        """Full WONDER variable name, e.g. var("V2") -> "D158.V2"."""
        return f"{self.code}.{suffix}"

    # -- reading options ---------------------------------------------------

    def options(self, select_name: str) -> list[tuple[str, str]]:
        """(value, label) pairs of a <select>, labels whitespace-normalised."""
        return self.page.eval_on_selector(
            f"select[name='{select_name}']",
            "s => Array.from(s.options).map(o => [o.value, o.text.replace(/\\s+/g, ' ').trim()])",
        )

    def resolve(self, select_name: str, wanted: list[str], what: str) -> list[str]:
        """Turn user-facing labels or raw codes into option values.

        Matching is case-insensitive on either the option's value (the code
        WONDER uses internally) or its visible label.
        """
        opts = self.options(select_name)
        by_value = {v.lower(): v for v, _ in opts}
        by_label = {lab.lower(): v for v, lab in opts}
        out = []
        for w in wanted:
            key = str(w).strip().lower()
            if key in by_value:
                out.append(by_value[key])
            elif key in by_label:
                out.append(by_label[key])
            else:
                choices = ", ".join(lab for _, lab in opts)
                raise ConfigError(f"Unknown {what} {w!r}. Choices are: {choices}")
        return out

    # -- setting values ----------------------------------------------------

    def select(self, select_name: str, wanted: list[str], what: str) -> None:
        values = self.resolve(select_name, wanted, what)
        self.page.select_option(f"select[name='{select_name}']", values)

    def set_checkbox(self, element_id: str, on: bool) -> None:
        box = self.page.locator(f"[id='{element_id}']")
        if box.is_checked() != on:
            box.click()  # click (not set) so WONDER's onclick handlers run

    def click_radio(self, element_id: str) -> None:
        self.page.locator(f"[id='{element_id}']").check()

    def finder_codes(self, var_suffix: str, codes: list[str]) -> None:
        """Enter codes into a Finder Tool via its "Advanced Finder" text box.

        The regular finder is a tree you have to expand and click through. The
        advanced mode takes one code per line, which is far more reliable.
        """
        var = self.var(var_suffix)
        self.page.evaluate(f"toggleFinder('{var}', 'none', 'fadv', 'freg')")
        self.page.fill(f"textarea[name='V_{var}']", "\n".join(codes))
