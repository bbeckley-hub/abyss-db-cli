# Changelog

All notable changes to abyss-db-cli are documented in this file.
The format follows Keep a Changelog and the project uses SemVer.

## 0.2.0 (2027-01-01)

SRA integration. Requires `abyss-data` v1.1.0 or later for the SRA
columns; earlier data releases keep working but `--has-sra` and
`--format sra`/`--format experiment` will emit a warning and return
empty lists (no SRA columns in the master).

### Added

- `--has-sra` — filter to genomes with retrievable SRA raw reads.
  Reads the new `sra_run` column from the master; 28,796 of 59,166
  genomes (48.7%) carry a run ID in data v1.1.0.
- `--format sra` — export deduplicated SRA run accessions
  (`_sra_runs.txt`), one per line, for `fastq-dl` / `prefetch`.
  Semantically identical to `--format biosample` but operates on the
  `sra_run` column.
- `--format experiment` — export deduplicated SRA experiment
  accessions (`_sra_experiments.txt`) from the new `sra_experiment`
  column.
- Semicolon-aware splitting: SRA fields in ABYSS use `;` as the
  multi-run separator (e.g. `SRR1030454;SRR1201258;SRR1201259`),
  unlike SAURUS which uses `,`. `serialize()` now splits on both
  `[;,]`, so a genome with 4 runs produces 4 separate lines.
- `--version` now reads `rows` and `generated` from the ABYSS manifest
  to display the genome count and release timestamp alongside the data
  version. Previously only `version` was shown.
- `SRA_FORMATS` constant marks the four list-format types (`sra`,
  `experiment`, `biosample`, `bioproject`); the empty-skip check and
  the logged row count in `main()` now use it uniformly, so a
  genuinely empty SRA export is reported as `skipped` instead of
  `0 rows`.

### Changed

- Bumped to `0.2.0` to signal that SRA support is available. No
  breaking changes to existing flags or output formats; existing
  commands behave identically against both v1.0.0 and v1.1.0 data.
- `--format` help text now lists `sra` and `experiment` alongside the
  existing formats.
- `--help` and `--examples` include SRA workflow examples.

### Notes

- Data bundle v1.1.0 ships the `sra_run` and `sra_experiment` columns
  (44 → 46 columns, additive only; positional readers need to shift
  by +2 for columns at or after `mlst_st`).
- Users on data v1.0.0 keep working with the v0.2.0 CLI; running
  `--has-sra` on v1.0.0 data emits `Column 'sra_run' not in data — 
  rebuild master TSV to use --has-sra` and returns the unfiltered
  frame. No crash.
- SRA accessions originate from the NCBI SRA / ENA / DDBJ consortium
  (SRR/ERR/DRR). If you use them downstream (fastq-dl, prefetch,
  fasterq-dump), cite the NCBI SRA per its standard citation policy.
- Verified counts in v1.1.0 data: `--has-sra` = 28,796;
  `--ic IC2 --has-sra` = 16,345; `--ic IC2 --format sra` = 16,724
  unique run IDs (some genomes have multiple runs).

## 0.1.0 (2026-12-02)

Initial release.

### Added

- abyss, a command-line interface for the ABYSS Acinetobacter baumannii
  surveillance database: 59,166 genomes, 44 fields per genome.
- Typing filters: --st, --oxford-st, --ic (IC1-IC9), --kl, --ocl, --oxa,
  and --lineage shortcuts (GC1, GC2, IC1-IC9, ST25, ST92, ST195, ST208,
  ST218).
- Combined typing flags --combo (ST-KL:OCL), --ksk (ST-KL) and --kso
  (ST-OCL), exact match with comma = OR lists.
- Boolean query layer: comma = OR within one flag, AND across flags, and
  a --not-* exclusion twin for every filter field.
- Resistance and quality shortcuts: --crab, --complete-only,
  --min-completeness, --max-contamination, --has-kl, --has-oxa.
- Gene content filters --amr, --vfdb, --plasmid with --any.
- Output formats: accession, tsv, csv, json, biosample, bioproject.
- abyss init subcommand: installs or refreshes the data bundle from the
  github.com/bbeckley-hub/argus-data releases (tag abyss-data-v1.0.0),
  with sha256 verification and -f/--from-file for offline installs.
- Reviewer-grade self-test suite (tests/abyss_selftest.sh): 65 checks
  recomputing every golden count from the local data, 0 failures.
- Docker packaging (Dockerfile, bbeckleyhub/abyss-db-cli).
