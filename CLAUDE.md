# CLAUDE.md

## Project

General geographic analyses and exploration. The scope will grow beyond US
mortality (other topics and data sources), so keep new work general enough to
sit alongside it rather than assuming everything is mortality data.

Current focus: US mortality, starting with deaths of despair and homicide by
county. Data come from CDC WONDER (Underlying Cause of Death:
D158 2018+, D76 1999-2020). A cause's county-year deaths are computed as
all-cause minus "everything except this cause" (its complement). All-cause and
complement county-year counts come from leave-one-year-out queries (all years
minus all-but-one year).

Never present counts of 9 or fewer (or rates based on them), per WONDER's data use agreement.

Exploratory work; don't add publication safeguards unless asked.

## Commands (run from the project root)

- `uv run wonder --config <batch.yaml> [--only PATTERN] [--dry-run]`: download queries
- `uv run wonder-build queries/specs/<spec>.yaml [--validate]`: generate a batch file
- `uv run wonder-check [folder]`: check downloaded files (run after every download)
- Setup: `uv sync`, `uv run playwright install chromium`, `renv::restore()` in R
- README.md documents the workflow in detail.

## Layout

- `src/wonder/`: Python package (scraper, generator, ICD-10 tree logic)
- `queries/specs/`: specs I edit; `queries/*.yaml` and `*_coding_notes.md` are generated
- `queries/icd10_trees/`: cached WONDER code tree and plain-code facts (commit these)
- `raw/wonder/`: downloads (gitignored); `data/`: derived data (gitignored)
- `analysis/`: R scripts; `docs/`: my research notes (cause definitions, data background)

## Standing rules

- Keep README.md and `--help` in sync with every code change.
- Don't mention or document the scripts in `analysis/` (README, docs, CLAUDE.md) until I
  say they're ready; they're still being worked out.
- Ask before installing tools, adding dependencies, or creating project scaffolding.
- WONDER rate-limits (blocks an IP for 30+ min). Only one job may query WONDER at a
  time, never run WONDER jobs in parallel, and reuse data already downloaded
  instead of re-querying.
- Always `--dry-run` an `--only` pattern before downloading (`*_homicide_*` also
  matches `homicide_legal`).
- Python for scraping/generation, R for analysis. Prefer uv and renv.
- I'm learning Python tooling: explain new tools and concepts briefly when introducing them.

## Data caveats (keep in mind for any cause definition)

- ICD-10 sub-codes aren't always available in every year: in D76, K85 subtypes
  (K85.2, K85.3) only exist from 2006; 1999-2005 deaths are plain K85. `wonder-build`
  detects such cases and records them in `*_coding_notes.md`.
- Connecticut: deaths are coded to the 8 old counties throughout, but population
  for 2022+ exists only for the 9 planning regions, so CT county rates are missing
  from 2022.
- Cause definitions and their sources: `docs/deaths-of-despair_homicides.xlsx`,
  `docs/death_data.md`.
