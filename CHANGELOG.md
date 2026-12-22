# Changelog

All notable changes to abyss-db-cli are documented in this file.
The format follows Keep a Changelog and the project uses SemVer.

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

### Notes

- The PyPI name abyss-cli was already taken, so the package ships as
  abyss-db-cli; the command itself stays abyss.
- Data bundle v1.0.0: gz-only zip, 14 entries, about 22 MB, sha256
  84247fa8e729618a7ad7442ac70cbc7c8c89e6b4779f7b0221094ad6ad990e35.
