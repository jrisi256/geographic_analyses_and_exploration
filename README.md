# README

## CDC WONDER scraper (`wonder`)

Runs CDC WONDER queries from YAML config files using a headless Chromium browser
(Playwright). It agrees to the data use terms, fills in the request form, ticks
"Export Results", and saves the results. Supported forms:

| `dataset:` | Form |
| --- | --- |
| `ucd-icd10-expanded` | Underlying Cause of Death, 2018 onwards, Single Race (D158) |
| `ucd-icd10` | Underlying Cause of Death, 1999-2020 (D76) |

### Setup (once per machine)

```bash
uv sync
uv run playwright install chromium
```

### Running

There are three commands:

* `wonder` runs queries from a config file and saves the results.
* `wonder-build` generates large batch config files from a short spec (see
  "Generating large batches" below).
* `wonder-check` checks downloaded files before you use them (see "Checking
  downloads" below).

```bash
uv run wonder --config queries/example_single.yaml   # one file
uv run wonder --config queries/                      # every YAML file in a folder
uv run wonder --config queries/despair_homicide_county.yaml --only '*_suicide_*' --dry-run
                                                     # list the matching queries without running them
uv run wonder --list-choices ucd-icd10-expanded      # group_by / age group labels
uv run wonder --show-defaults ucd-icd10-expanded     # config keys and their defaults
uv run wonder --help                                 # all options
uv run wonder-build --help                           # the batch generator's options
uv run wonder-check                                  # check the files in raw/wonder
```

Each query is saved as `raw/wonder/<name>.tsv` (the data table) and
`raw/wonder/<name>_notes.txt` (WONDER's query description and footnotes).
Queries whose `.tsv` already exists are skipped, so an interrupted batch can be
re-run; pass `--overwrite` to redo them. `--delay` (default 15 s) spaces out
requests, `--headed` shows the browser. `--only PATTERN` runs just the queries
whose names match (`*` matches anything; repeat `--only` for several patterns),
and `--dry-run` lists what would run.

Queries that fail for temporary reasons (timeouts, WONDER being slow) are
retried twice, then once more in a final pass after `--final-wait` seconds
(default 180). Anything still failing is listed in `<output-dir>/failed.txt`,
and screenshots of unexpected WONDER pages are saved in `<output-dir>/_debug/`.
Re-running the same command retries just the missing queries.

**Checking downloads.** After downloading, run `uv run wonder-check` (or
`uv run wonder-check <folder>`). It groups files into sets by name (e.g. all
`ucd1999_not_suicide_*` files) and checks that every file has its notes and
isn't cut off, that each set has its all-years file and every `noYYYY` file,
that each file covers exactly the years its name implies, that all files in a
set come from the same WONDER release (CDC updates datasets, e.g. adding 2025;
mixing releases would make the subtraction slightly wrong), and that all files
list the same places. It prints OK or the exact problems for each set, and
leftover partial downloads. It only reads files. It prints to the screen only;
to keep a copy, use `uv run wonder-check > check_report.txt`.

**Rate limits.** WONDER temporarily blocks an IP address that sends too many
requests ("Too many requests ... Please wait 30 minutes"). If that happens, the
scraper stops the whole run immediately (retrying would only extend the block);
wait at least that long, then re-run the same command. To avoid it, only one
job talks to WONDER at a time on this machine: the scraper, the generator's
checks and `--validate` all take a shared lock, and a second job waits
("Another job is using WONDER on this machine; waiting...") until the first
finishes. The block seems to depend on total traffic over the past hour or two,
not just pace: about 200 queries in 2-3 hours triggered it twice. So the
browser doesn't load what the scraper doesn't need (images, fonts,
stylesheets, analytics), which cuts each query from about 95 requests to about
32, and for long batches use a longer delay, e.g. `--delay 60` (about one query
a minute), especially after other WONDER work the same day.

See `queries/example_single.yaml` for every config key and its default, and
`queries/example_batch.yaml` for running several queries with shared defaults.
Notes:

* ICD-10 ranges like `X40-X44` are expanded to `X40, X41, ..., X44`, since WONDER
  rejects ranges. To send one of WONDER's chapter or sub-chapter ids instead
  (e.g. `D50-D89`, a named group of codes in WONDER's tree), prefix it with
  `=`: `=D50-D89`. A range without `=` that spans letters (`A00-B99`) is an error.
* Invalid codes or labels stop that query with WONDER's own error message.
* Rows whose `Notes` column is `"Total"` are subtotals (`show_totals`).
* Suppressed counts appear as `Suppressed` and small-count rates as `Unreliable`,
  so those columns read in as text; convert them yourself.

### Which way to build queries

* **One-off or a few queries:** copy `queries/example_single.yaml` (or
  `example_batch.yaml`), edit it, and run `uv run wonder --config <file>`.
* **Large systematic batches** (many causes × the leave-one-out year patterns):
  write a spec and let the generator write the batch file, as below.

### Generating large batches: specs and `wonder-build`

A short **spec** in `queries/specs/` says what to collect, and the
**generator** command `wonder-build` writes the full batch file from it. For a
step-by-step worked example, see `docs/wonder_walkthrough.md`.

The pieces:

```
queries/specs/despair_homicide.yaml  →  wonder-build  →  queries/despair_homicide_county.yaml
         (you edit)                                       queries/despair_homicide_county_coding_notes.md
                                                                    (generated; don't edit)
```

The workflow:

```bash
# 1. generate the batch file (and check it against WONDER)
uv run wonder-build queries/specs/despair_homicide.yaml --validate
# 2. preview, then download, all or part of it (here: what homicide needs)
uv run wonder --config queries/despair_homicide_county.yaml --only '*_allcause_*' --only '*_not_homicide_all' --only '*_not_homicide_no*' --dry-run
uv run wonder --config queries/despair_homicide_county.yaml --only '*_allcause_*' --only '*_not_homicide_all' --only '*_not_homicide_no*'
```

A spec lists the datasets and their years, `group_by`, and named cause groups
(ICD-10 code lists). For every code list, the generator makes one query per
year pattern: all years, then every set of years leaving exactly one out. Query
names are `<dataset prefix>_<list>_<all|noYYYY>`. The switches:

* `allcause: true`: all deaths (`<prefix>_allcause_...`).
* `complements: true`: for each cause, every death *except* that cause
  (`<prefix>_not_<cause>_...`), so cause = allcause − not_cause. With
  complements on, the causes themselves are **not** queried (redundant); their
  code lists stay in the batch file marked `# (reference)`, since validation and
  the coding notes use them.
* `cause_queries: true` (optional): query the causes themselves as well. Without
  complements, causes are always queried.

Careful with `--only` patterns: `*_homicide_*` also matches `homicide_legal`,
and `*_not_homicide_*` matches `not_homicide_legal`. Use `--dry-run` to check.

**Complements and WONDER's code tree.** Complements are written in WONDER's own
chapter/sub-chapter ids, worked out from WONDER's ICD-10 code tree. The
generator opens only the branches a spec needs (a headless browser runs
briefly) and saves them in `queries/icd10_trees/<dataset>.json`; later runs
reuse the saved tree. Every code in a spec is also checked against the tree,
so typos are caught before any query runs.

**Split codes (e.g. K85).** When a cause includes only some sub-codes of a code
(say K85.2 but not the rest of K85), deaths recorded under the plain code (K85
with no fourth character) belong in the complement, but WONDER can't select
them without also selecting K85.2. The generator asks WONDER which years record
each such code without sub-codes (a few queries per dataset, cached in
`queries/icd10_trees/<dataset>.plain_codes.json` along with the years checked;
when a spec asks for years beyond those, e.g. after WONDER adds a year, the
codes are checked again). In those years the cause's
sub-codes are 0 by construction, so the complement uses the whole code there.
When that differs between years, the complement is queried separately per year
range, named `<prefix>_not_<cause>_y<first>-<last>_...`; combine the ranges by
year when using the results.

Example: in the 1999-2020 data, acute pancreatitis was recorded only as plain
K85 in 1999-2005, so K85.2 (alcohol-induced) and K85.3 (drug-induced) are 0 in
those years. That affects `jec2019_alcohol`, `nchs_alcohol` and `nchs_drugs`.

**Coding notes.** Because cases like this change what a cause definition
measures (the cause is understated in those years, and trends across the
boundary aren't comparable for that component), the generator writes them up
in `<batch file>_coding_notes.md`: the code, the years and death counts, the
affected definitions, and how the complement handles it. Keep it with any
results.

**`--validate`.** Runs state-level queries checking allcause − not_cause =
cause for every complement and year range (about three queries per complement,
so about 25 minutes for a spec like `despair_homicide`), prints OK or MISMATCH for
each, and records the results in the coding notes. It exits with an error if
anything mismatches.

When to use it: the first time you generate a spec with `complements: true`,
and whenever causes, complements or years change (cause definitions, datasets,
years, or the saved code trees). Run it before downloading county data. It isn't
needed when re-generating an unchanged spec, and does nothing without
complements.

You can always tell from the coding notes whether the current batch has been
checked. Validation results are stored with a fingerprint of exactly what was
checked: each complement's codes and years, and its cause's codes.
Re-generating without `--validate` keeps the earlier results if those are
unchanged; if any changed, the notes say **Not validated** (and the generator
prints a reminder) until you run `--validate` again. Adding or removing download
queries (e.g. `cause_queries`) or editing comments in the spec doesn't
invalidate anything.

For a new project, add a new spec.

### Adding to it

* **A new form section:** subclass `Section` in `src/wonder/sections/`, then
  add it to the dataset's `sections` list.
* **A new WONDER form:** add a `Dataset` in `src/wonder/datasets/` and register
  it in `datasets/__init__.py`. Choices such as group-by labels are read from the
  live page, so they need no code.

## License

This repository uses a split-licensing model to separate code from non-code assets.

* **Code:** All source code files (e.g., `.py`, `.R`, `.js`, `.sh`) are licensed under the **GNU General Public License 3.0**.
  * **Permissions:** You are free to run, study, share, and modify the code for any purpose, including commercial use.
  * **Conditions:** If you distribute this code or any derivative works based on it (such as modified scripts in journal supplementary materials), you must distribute the source code under the same GPL-3.0 license.
* **Non-Code Content:** All non-code materials (e.g., datasets, documentation, figures, and written content) are licensed under the **Creative Commons Attribution-NonCommercial 4.0 International License**.
  * **Permissions:** You are free to share and adapt these materials for **non-commercial purposes**, provided you give appropriate credit.
  * **Restrictions:** You may not use these materials for commercial purposes. Specifically, you may not republish, redistribute, or bundle these datasets, figures, or text inside commercial, subscription-based, or paywalled publications without prior written permission from the copyright holder(s).
* **Computational Notebooks (e.g., `.ipynb`, `.Rmd`, `.qmd`)**
  * **Code cells:** All executable code blocks within notebooks are licensed under the **GNU General Public License 3.0**.
  * **Prose & Rendered Outputs:** All narrative text (i.e., Markdown cells), embedded figures, and rendered output files (e.g., knitted `.html` or `.pdf` files) are licensed under the **Creative Commons Attribution-NonCommercial 4.0 International License**.

### Guidance for Academic & Research Use

* **Citing & Analyzing:** Running the code or analyzing the datasets to report findings in an academic paper (including paywalled journals) is permitted and encouraged. Please cite this repository.
* **Reproducing Assets:** If you wish to reproduce figures, tables, or curated dataset files directly inside a paywalled journal article or commercial publication, please contact the author(s) for commercial licensing permission.
* **Classroom and Open Educational Resources:**
  * Running the code or analyzing the data to report findings within a classroom or textbook setting is encouraged. Teachers can also share, adapt, or translate the non-code work into lecture slides, handouts, and assignments for students as long as they provide attribution. Similarly, educators can include the non-code work into free open textbooks. Please cite this repository and follow the terms of the GPL-3.0 license.
  * Any course (including for-profit courses) can link to the work.
  * For-profit courses, paid boot camps, paid Massive Open Online Courses (MOOCs), and other related for-profit educational endeavors must contact the author(s) for commercial licensing permission to use non-code materials.
  * These notes are a plain-language summary of the full license text, and the full license text holds precedence in cases where these notes contradict the full license.
