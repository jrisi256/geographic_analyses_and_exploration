# Walkthrough: from a spec to downloaded WONDER data

A worked example of the full process, start to finish: **suicide by county,
2018-2024**, computed as all-cause minus "everything except suicide". The
outputs shown are real, from running these commands in this project.

```
1. write a spec   →   2. wonder-build   →   3. dry run   →   4. wonder (download)   →   5. files in raw/wonder/
```

Run every command from the project root (the folder with `pyproject.toml`).

---

## 1. Write a spec

A spec is a short YAML file saying *what* to collect. Save this as
`queries/specs/example_suicide.yaml`:

```yaml
# Example spec: suicide by county, 2018-2024
output: queries/example_suicide_county.yaml   # where the batch file will be written
group_by: [County]

datasets:                       # name prefix: WONDER dataset and years
  ucd2018: {dataset: ucd-icd10-expanded, years: 2018-2024}

allcause: true                  # also query all deaths
complements: true               # also query "everything except each cause"

causes:
  suicide: [X60-X84, Y87.0]     # ICD-10 codes; X60-X84 is expanded to X60..X84
```

What each part means:

* **`datasets`**: the prefix (`ucd2018`) starts every query name; `dataset` is
  which WONDER form (`ucd-icd10-expanded` = 2018 onwards, `ucd-icd10` =
  1999-2020); `years` is the range to cover.
* **`causes`**: each named group of ICD-10 codes. Add as many as you like.
* **`allcause` / `complements`**: what the subtraction needs, all deaths and
  all deaths except the cause.

To start a new project, copying `queries/specs/despair_homicide.yaml` and
editing it is the easiest route.

## 2. Build the batch file

```bash
uv run wonder-build queries/specs/example_suicide.yaml
```

Output:

```
wrote queries/example_suicide_county.yaml (24 queries)
Not validated (never run); consider --validate
wrote queries/example_suicide_county_coding_notes.md
```

What happened:

* **Code check.** Every code in the spec was checked against WONDER's ICD-10
  tree (cached in `queries/icd10_trees/`). Everything here was already cached,
  so no browser ran. A spec using codes from a new part of the tree opens a
  browser briefly to look them up, then caches them.
* **Complement.** "Everything except suicide" was worked out from the tree:

  ```
  [=A00-B99, =C00-D48, ..., =W00-X59, =X85-Y09, =Y10-Y34, =Y35-Y36, =Y40-Y84,
   Y85, Y86, Y87.1, Y87.2, Y88, Y89]
  ```

  Whole chapters are used where suicide has no codes (`=` marks one of WONDER's
  chapter ids). Only Y87 is split: suicide includes Y87.0, so the complement
  lists Y87.1 and Y87.2 separately.
* **24 queries.** 3 code lists (`suicide`, `allcause`, `not_suicide`) × 8 year
  patterns (all of 2018-2024, then each year left out once). Query names follow
  `<prefix>_<list>_<pattern>`, e.g. `ucd2018_not_suicide_no2020`.
* **Coding notes.** `queries/example_suicide_county_coding_notes.md` records any
  coding issue that changes what a definition measures (like K85 having no
  subtypes before 2006). For this spec it says there are none, and that the
  batch hasn't been validated yet.

The batch file is generated: edit the spec and re-run `wonder-build`, never the
batch file itself.

### Optional: validate

```bash
uv run wonder-build queries/specs/example_suicide.yaml --validate
```

Runs a few state-level WONDER queries (3 per complement, so 3 here) and checks
that all-cause − not_suicide = suicide in every state. Results go into the
coding notes. Do this the first time and whenever the causes change, *before*
downloading county data.

## 3. Preview with a dry run

The subtraction only needs `allcause` and `not_suicide`, not the 8 `suicide_*`
queries, so pick them with `--only`. Always preview first with `--dry-run`, which
contacts nothing:

```bash
uv run wonder --config queries/example_suicide_county.yaml \
    --only '*_allcause_*' --only '*_not_suicide_*' --dry-run
```

Output:

```
ucd2018_allcause_all (ucd-icd10-expanded)  [already saved]
ucd2018_allcause_no2018 (ucd-icd10-expanded)  [already saved]
...
ucd2018_allcause_no2024 (ucd-icd10-expanded)  [already saved]
ucd2018_not_suicide_all (ucd-icd10-expanded)
ucd2018_not_suicide_no2018 (ucd-icd10-expanded)
...
ucd2018_not_suicide_no2024 (ucd-icd10-expanded)

16 queries
```

Two things to notice:

* **`[already saved]`.** The all-cause queries were downloaded earlier for
  homicide. All-cause is the same for every cause, so they're reused, and only
  the 8 `not_suicide` queries will actually run.
* **Check the pattern matched what you meant.** Patterns can match more than
  intended: `*_homicide_*` also matches `homicide_legal`. The dry run is where
  you catch that.

## 4. Download

The same command without `--dry-run`:

```bash
uv run wonder --config queries/example_suicide_county.yaml \
    --only '*_allcause_*' --only '*_not_suicide_*'
```

Each query takes roughly 10-30 seconds, plus a 15-second pause between queries,
so 8 queries take about 5 minutes. Progress looks like this (format from real
runs):

```
[1/16] ucd2018_allcause_all: already saved, skipping (use --overwrite to redo)
...
[1/8] ucd2018_not_suicide_all (ucd-icd10-expanded): saved raw/wonder/ucd2018_not_suicide_all.tsv
[2/8] ucd2018_not_suicide_no2018 (ucd-icd10-expanded): saved raw/wonder/ucd2018_not_suicide_no2018.tsv
...
```

If something goes wrong:

| You see | What it means / what to do |
|---|---|
| `attempt 1 failed (TimeoutError ...); retrying in 30 s` | WONDER was slow. It retries by itself (twice, then once more at the end). |
| `FAILED, request rejected:` + WONDER's message | The request itself is wrong (e.g. an invalid code). Fix the spec and rebuild. |
| `STOPPED: WONDER has temporarily blocked this IP address` | Too many requests. Wait at least 30 minutes, then run the same command again. |
| `Another job is using WONDER on this machine; waiting...` | Another download or check is running; this one starts when it finishes. |
| Some queries listed in `raw/wonder/failed.txt` at the end | Run the same command again: saved queries are skipped, failed ones retried. |

Interrupting (Ctrl+C) is safe for the same reason: re-running picks up where it
stopped.

## 5. What you get

Each query becomes two files in `raw/wonder/`:

* **`<name>.tsv`**: the table, one row per county:

  ```
  "Notes"  "County"              "County Code"  Deaths  Population  Crude Rate  ...
           "Autauga County, AL"  "01001"        3807    352674      1079.4672   ...
           "Baldwin County, AL"  "01003"        16390   1453365     1127.7277   ...
  ```

  Small counts show as `Suppressed` instead of a number.
* **`<name>_notes.txt`**: WONDER's description of the query (dataset, years,
  codes, group-by) and its footnotes. Keep these next to the `.tsv` files:
  they record exactly which years and codes each file covers.

Remember the data use rule: never present counts of 9 or fewer, or rates based
on them.

---

## Checklist

1. Write or edit a spec in `queries/specs/`.
2. `uv run wonder-build <spec>` (add `--validate` the first time or after
   changing causes).
3. `uv run wonder --config <batch> --only ... --dry-run` and check the list.
4. The same without `--dry-run`, and re-run if anything failed.
