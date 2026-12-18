# Walkthrough: from a spec to downloaded WONDER data

A worked example of the full process, start to finish: **suicide by county,
2018-2024**, computed as all-cause minus "everything except suicide". The
outputs shown are real, from running these commands in this project.

```
1. write a spec  →  2. wonder-build  →  3. dry run  →  4. wonder (download)  →  5. wonder-check  →  6. files in raw/wonder/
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
wrote queries/example_suicide_county.yaml (16 queries)
Not validated (not yet run for these definitions); consider --validate
wrote queries/example_suicide_county_coding_notes.md
```

What happened, in short:

* **Codes checked.** Every code in the spec was looked up in WONDER's ICD-10
  code tree (see "Behind the scenes" below). A typo would stop here.
* **Complement worked out.** "Everything except suicide" was built from the tree:

  ```
  [=A00-B99, =C00-D48, ..., =W00-X59, =X85-Y09, =Y10-Y34, =Y35-Y36, =Y40-Y84,
   Y85, Y86, Y87.1, Y87.2, Y88, Y89]
  ```

  Whole chapters are used where suicide has no codes (`=` marks one of WONDER's
  chapter ids). Only Y87 is split: suicide includes Y87.0, so the complement
  lists Y87.1 and Y87.2 separately.
* **16 queries written.** 2 code lists (`allcause`, `not_suicide`) × 8 year
  patterns (all of 2018-2024, then each year left out once). Query names follow
  `<prefix>_<list>_<pattern>`, e.g. `ucd2018_not_suicide_no2020`.
* **Suicide itself isn't queried.** With complements on, suicide = allcause −
  not_suicide, so querying it would be redundant. Its code list stays in the
  batch file, marked `# (reference)`, because validation and the coding notes
  use it. (To query the causes anyway, add `cause_queries: true` to the spec.)
* **Coding notes written.** See "The coding notes file" below.

The batch file is generated: edit the spec and re-run `wonder-build`, never the
batch file itself.

### Behind the scenes: `queries/icd10_trees/`

`wonder-build` keeps two kinds of saved file here for each WONDER dataset
(`ucd-icd10` = 1999-2020, `ucd-icd10-expanded` = 2018 onwards). In this example
they already held everything needed, so nothing visible happened, but they did
the work.

**1. The code tree: `<dataset>.json`**

A list of the ICD-10 codes WONDER has and how they're grouped: chapters >
sub-chapters > codes > sub-codes. An excerpt:

```json
"V01-Y89": ["V01-Y89 (External causes of morbidity and mortality)", true],
"Y85-Y89": ["Y85-Y89 (Sequelae of external causes ...)", true],
"Y87":     ["Y87 (Sequelae of intentional self-harm, assault and ...)", true],
"Y87.0":   ["Y87.0 (Sequelae of intentional self-harm)", false],
"Y87.1":   ["Y87.1 (Sequelae of assault)", false],
```

Each entry is a code (or group id), its label, and whether it has sub-codes.

* **How it's built:** WONDER's full tree is too big to download at once, so
  `wonder-build` opens only the branches a spec needs. It runs a hidden browser
  on WONDER's code finder, opens branches a level at a time (printing
  `opening N node(s), round 1`, `round 2`, ...), and saves what it sees.
* **When it grows:** only when a spec uses codes it hasn't seen. Add a cause with
  lung cancer codes (C33-C34) and the next `wonder-build` opens that branch and
  adds those codes. Re-running a spec whose codes are all known needs no browser.
* **Years don't affect it.** The tree only says which codes exist. If WONDER
  ever adds new codes, the saved tree won't know; `--validate` would catch the
  resulting gap. To rebuild it from scratch, delete the file and re-run
  `wonder-build`.

**2. The plain-code answers: `<dataset>.plain_codes.json`**

For every code a cause only partly includes (like K85 when a cause has K85.2),
the years in which deaths were recorded under the plain code with no subtype.
That's the K85 problem: in 1999-2005 every acute pancreatitis death was plain
K85. An excerpt:

```json
{
 "codes": {
  "K85": {"1999": "2751", "2000": "2834", ..., "2005": "2757"},
  "R50": {},
  "Y87": {}
 },
 "years_checked": [1999, 2000, ..., 2020]
}
```

`{}` means "checked: never recorded without a subtype". The numbers are deaths
recorded as plain K85 in each year.

* **How it's built:** a few WONDER queries per dataset (Year × Cause of death,
  ten codes at a time), the first time a split code appears.
* **`years_checked`** records which years the answers cover. When a spec asks for
  years beyond those, `wonder-build` checks every code again. Example: when WONDER
  added 2025, the spec changed to 2018-2025, the 2018 file only covered
  2018-2024, so it was re-checked through 2025 automatically (5 queries).
  Otherwise the saved answers are reused and no queries are sent.

| What changed | Code tree updated? | Plain-code answers updated? |
|---|---|---|
| A spec uses new codes | yes, automatically | yes, for newly split codes |
| A spec covers new years (e.g. 2025) | no (`--validate` is the safety net) | yes, automatically |
| Nothing (same spec re-run) | no queries | no queries |

### The coding notes file

`wonder-build` writes `<batch file>_coding_notes.md` next to the batch file. It
has two parts.

**Part 1: coding issues.** One section for each split code that was recorded
without subtypes in some years, saying which years, how many deaths, which of
your causes it affects, and what that means. For the despair/homicide spec:

> **K85 (Acute pancreatitis): `ucd1999`**
> In 1999-2005, deaths were recorded only under the plain code K85 ... `nchs_drugs`
> includes K85.3. In 1999-2005 these are 0 by construction ...

For the suicide example there are none, so it says so.

**Part 2: validation.** Whether the batch has been checked against WONDER. It
always shows one of three things:

| The notes say | Meaning |
|---|---|
| `Not validated ... (not yet run for these definitions)` | `--validate` hasn't been run for the current definitions. |
| `Run <date> for fingerprint abc123...` + a list of OK lines | Validated, and nothing it checked has changed since. |
| `Not validated ... (the causes, complements or years changed since the last validation)` | It was validated, but you've since changed a cause, complement or year range, so the old results no longer apply. |

How it knows: every time it runs, `wonder-build` computes a **fingerprint**, a
short code (like `513c58839d3c`) made from exactly what validation checks: each
complement's codes and years, and the codes of the cause it complements. Change
any of those (a code, a year range, a new cause) and the fingerprint changes.
Validation results are saved with the fingerprint they checked. On the next run:

* **same fingerprint:** the same things would be checked, so the results are kept;
* **different fingerprint:** something checked has changed, so it switches to
  "Not validated" and prints a reminder.

Things validation doesn't depend on leave the fingerprint alone: adding or
removing download queries (like `cause_queries`), or editing comments in the
spec.

You never edit this by hand. To get back to "validated", run `--validate`.
Editing only comments in the spec doesn't change the fingerprint.

### Validate

```bash
uv run wonder-build queries/specs/example_suicide.yaml --validate
```

For each complement, it asks WONDER for three state-level totals over the same
years (all deaths, the cause, the complement) and checks, for every state, that

```
all deaths − complement − cause = 0
```

* A positive gap means some deaths are in neither list (what K85 caused before
  it was fixed); a negative gap means some are in both.
* States are used because their totals are large enough not to be suppressed, so
  the check is exact. The code lists are the same everywhere, so correct for
  every state means correct for every county.
* It takes 3 queries per complement (3 here; about 25 minutes for the full
  despair/homicide spec, paced 15 seconds apart).

Do it the first time, whenever causes or years change, and *before* downloading
county data.

## 3. Preview with a dry run

Always preview first with `--dry-run`, which lists what would be downloaded and
contacts nothing:

```bash
uv run wonder --config queries/example_suicide_county.yaml --dry-run
```

Output:

```
ucd2018_allcause_all (ucd-icd10-expanded)
ucd2018_allcause_no2018 (ucd-icd10-expanded)
...
ucd2018_not_suicide_all (ucd-icd10-expanded)
ucd2018_not_suicide_no2018 (ucd-icd10-expanded)
...

16 queries
```

Things to notice:

* **Everything listed is needed:** all-cause and the complement.
* **`[already saved]`.** Queries whose files already exist are marked
  `[already saved]` and skipped. All-cause is the same for every cause, so once
  it's downloaded for one cause (say homicide), it shows as `[already saved]` for
  the next, and only the complement actually runs.
* **Picking part of a big batch.** A batch with many causes (like the
  despair/homicide one) holds all-cause plus every complement. To download one
  cause at a time, pick its queries with `--only`, e.g. for homicide:

  ```bash
  uv run wonder --config queries/despair_homicide_county.yaml \
      --only '*_allcause_*' --only '*_not_homicide_all' --only '*_not_homicide_no*' --dry-run
  ```

  Patterns can match more than intended (`*_not_homicide_*` also matches
  `not_homicide_legal`), which is why the dry run matters.

## 4. Download

The same command without `--dry-run`:

```bash
uv run wonder --config queries/example_suicide_county.yaml
```

Each query takes roughly 10-30 seconds, plus a 15-second pause between queries,
so 16 queries take about 10 minutes. Progress looks like this (format from real
runs):

```
[1/16] ucd2018_allcause_all (ucd-icd10-expanded): saved raw/wonder/ucd2018_allcause_all.tsv
[2/16] ucd2018_allcause_no2018 (ucd-icd10-expanded): saved raw/wonder/ucd2018_allcause_no2018.tsv
...
```

Anything already saved is listed first as `already saved, skipping` and not
downloaded again.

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

## 5. Check the files

Before using the downloads, check them:

```bash
uv run wonder-check
```

Output when everything is fine (shortened):

```
Checking raw/wonder ...
  ucd2018 (Underlying Cause of Death, 2018-2025, Single Race)
    allcause      9 files   OK
    not_suicide   9 files   OK

18 files in 2 sets: all OK
```

When something is wrong, it says exactly what, for example after a download
that stopped partway:

```
    not_suicide   3 files   PROBLEMS
      - missing: ucd2018_not_suicide_no2020
      - missing: ucd2018_not_suicide_no2021
```

Missing files: re-run the download command. Other problems (cut-off notes,
wrong years, files from different WONDER releases): see the README's "Checking
downloads". It only reads files and never contacts WONDER.

## 6. What you get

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
3. `uv run wonder --config <batch> --dry-run` (with `--only ...` to pick part of a
   big batch) and check the list.
4. The same without `--dry-run`, and re-run if anything failed.
5. `uv run wonder-check` and fix anything it reports.
