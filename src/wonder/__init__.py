"""Automated queries against CDC WONDER request forms.

Filling in a form:

* ``sections/``  - one module per part of a WONDER form (group by, measures,
  years, ICD-10 codes, ...). Each section knows how to fill in its own fields.
* ``datasets/``  - one module per WONDER form (e.g. D158, D76). A dataset is a
  URL plus the list of sections that form has.
* ``form.py``    - helpers the sections use (matching labels, finder text boxes).
* ``config.py``  - reads query configs (YAML) into ``Query`` objects.
* ``browser.py`` - drives Chromium: agrees to the data use terms, applies the
  sections, submits, saves the export; retries, rate-limit detection, and the
  one-job-at-a-time lock.

Commands:

* ``cli.py``   - ``wonder``: run queries from config files.
* ``build.py`` - ``wonder-build``: generate leave-one-year-out batch files from a
  spec, with complements, coding notes and ``--validate``.
* ``check.py`` - ``wonder-check``: check downloaded files (completeness, years,
  WONDER release) before they're used.
* ``icd10.py`` - WONDER's ICD-10 code tree, complements, and the check for
  codes recorded without sub-codes (used by ``wonder-build``).
"""
