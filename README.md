# ABYSS-CLI

**Command-line access to the ABYSS *Acinetobacter baumannii* genomic surveillance database.**

[![PyPI](https://img.shields.io/pypi/v/abyss-db-cli.svg)](https://pypi.org/project/abyss-db-cli/)
[![PyPI Downloads](https://img.shields.io/pypi/dm/abyss-db-cli.svg)](https://pypi.org/project/abyss-db-cli/)
[![PyPI Downloads](https://static.pepy.tech/personalized-badge/abyss-db-cli?period=total&units=INTERNATIONAL_SYSTEM&left_color=BLACK&right_color=GREEN&left_text=downloads)](https://pepy.tech/projects/abyss-db-cli)
[![Docker Hub](https://img.shields.io/docker/v/bbeckleyhub/abyss-db-cli?label=Docker%20Hub&logo=docker)](https://hub.docker.com/r/bbeckleyhub/abyss-db-cli)
[![Docker Pulls](https://img.shields.io/docker/pulls/bbeckleyhub/abyss-db-cli?label=docker%20pulls&logo=docker)](https://hub.docker.com/r/bbeckleyhub/abyss-db-cli)
[![Docker Image Size](https://img.shields.io/docker/image-size/bbeckleyhub/abyss-db-cli/latest?label=image%20size&logo=docker)](https://hub.docker.com/r/bbeckleyhub/abyss-db-cli)
[![Data release](https://img.shields.io/badge/data%20release-v1.1.0-blue)](https://github.com/bbeckley-hub/argus-data/releases/tag/abyss-data-v1.1.0)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

ABYSS-CLI queries a master table of **59,166** *Acinetobacter baumannii* genomes with **46 fields** per genome: Pasteur and Oxford MLST, international clones (IC1 to IC9), Kaptive K and OC loci, intrinsic OXA variants, acquired carbapenemases, AMR, virulence and plasmid genes, CheckM quality, SRA raw-read accessions, and geographic and clinical metadata, directly from your terminal. It exports accession lists, BioSample, BioProject, SRA run, and SRA experiment identifiers for direct integration with NCBI `datasets` and the SRA Toolkit.

The dataset ships bundled inside every distribution (data release v1.1.0; 8 files, 21 MB extracted, ~15 MB wheel, gz-compressed). After installation, queries run locally with no downloads, no API keys, and no network access.

---

## Two ways to access ABYSS

| Resource | Package | When to use |
|---|---|---|
| [abyss-db.org](https://abyss-db.org/abyss/) | Web interface | Interactive exploration, one-off queries, verifying a genotype |
| **ABYSS-CLI** (this package) | `pip install abyss-db-cli` | Repeated queries, scripted pipelines, offline work, pinned data versions |

Both read the same data and return the same numbers. Pick the tool that matches your workflow.

---

## What's in v0.2.0

- **SRA raw-read support** — `--has-sra` filters to genomes with retrievable SRA reads (28,796 of 59,166 genomes, 48.7% in data v1.1.0); `--format sra` and `--format experiment` export deduplicated SRA run (`SRR`/`ERR`/`DRR`) and experiment (`SRX`/`ERX`/`DRX`) accessions for `fastq-dl` / `prefetch`
- **Semicolon-aware splitting** — ABYSS SRA fields are `;`-separated (`SRR1030454;SRR1201258;...`), unlike the comma-separated biosample/bioproject columns; `serialize()` splits on both so a genome with 4 runs produces 4 separate lines
- **`--version` shows genome count and release date** — reads `rows` and `generated` from the manifest in addition to `version`
- **Schema extended 44 → 46 columns** (additive only; data v1.1.0) — `sra_run` and `sra_experiment` inserted at positions 4 and 5
- **The full ABYSS dataset bundled** — 59,166 genomes, 46 columns, gz-compressed, shipped in the wheel and the Docker image; queries run offline
- **Boolean query layer** — comma = OR within one flag, AND across flags, and a `--not-*` exclusion twin for every filter field
- **Combined typing flags** — `--combo` (ST-KL:OCL), `--ksk` (ST-KL) and `--kso` (ST-OCL) with 3,404 unique combined types in data v1.1.0
- **`abyss init`** — installs or refreshes the data bundle from the [argus-data](https://github.com/bbeckley-hub/argus-data) releases, SHA256-verified, with offline `-f/--from-file` installs
- **Self-test suite** — every golden count recomputed from the local data (tests/abyss_selftest.sh)
- **Docker build gate** — the image build asserts the bundled-data smoke count (`--ic IC2` = 33,164), so a wheel carrying stale data fails the build

Full changelog: [CHANGELOG.md](CHANGELOG.md)

---

## Installation

Choose whichever fits your workflow. All methods deliver the same CLI and the same bundled data.

### pip

```bash
pip install abyss-db-cli
```

### uv (fastest)

```bash
uv tool install abyss-db-cli
```

### pipx (isolated environment)

```bash
pipx install abyss-db-cli
```

### Docker

```bash
docker pull bbeckleyhub/abyss-db-cli:latest
docker run --rm bbeckleyhub/abyss-db-cli:latest --version
```

Verify the installation:

```bash
abyss --version
# ABYSS-CLI v0.2.0 — University of Ghana Medical School, Accra, Ghana
#  Data version: 1.1.0  ·  59,166 genomes  ·  2027-01-01 14:35:38  (/home/user/.abyss/data)

abyss --ic IC2 --count
# Expected: 33,164

abyss --has-sra --count
# Expected: 28,796
```

---

## Quick Start

The most common workflow is **filter, export, download**:

```bash
# 1. Filter
abyss --crab --continent Europe --source blood --count

# 2. Export accessions
abyss --crab --continent Europe --source blood -o crab_europe_blood.txt

# 3. Download assemblies from NCBI
datasets download genome accession --inputfile crab_europe_blood.txt --filename crab_europe_blood.zip
```

BioSample, BioProject, and SRA lists for the same selection come out with one flag:

```bash
abyss --crab --continent Europe --format biosample,bioproject,sra -o crab_europe
# writes crab_europe_biosamples.txt, crab_europe_bioprojects.txt, crab_europe_sra_runs.txt
```

### Raw reads workflow

```bash
# 1. Filter for genomes with retrievable SRA raw reads
abyss --ic IC2 --has-sra --count
# Expected: 16,345

# 2. Export SRA run accessions
abyss --ic IC2 --format sra -o ic2_runs
# writes ic2_runs_sra_runs.txt (16,724 unique run IDs)

# 3. Fetch FASTQ files with fastq-dl
fastq-dl --accession-list ic2_runs_sra_runs.txt
```

The SRA export handles genomes with multiple runs per BioSample (semantically separated by `;` in the master, split one per line in the output), so the file is a deduplicated list of `SRR`/`ERR`/`DRR` accessions ready for any SRA client.

---
## Core Usage

### Typing flags

| Flag | Description | Example |
|---|---|---|
| `--st` | MLST Pasteur sequence type | `--st 2` or `--st ST2` |
| `--oxford-st` | MLST Oxford sequence type | `--oxford-st 208` |
| `--ic` | International clone (IC1 to IC9) | `--ic IC2` |
| `--kl` | Kaptive K locus (capsule) | `--kl KL2` |
| `--ocl` | OC locus | `--ocl OCL1` |
| `--oxa` | Intrinsic OXA variant | `--oxa OXA-66`; acquired carbapenemases go through `--amr` |
| `--lineage` | Predefined lineage shortcut | `--lineage GC2` |

### Combined typing (ST-KL:OCL)

The master table carries three precomputed combined typing strings (3,404 unique ST-KL:OCL values in data v1.1.0):

| Flag | String | Example |
|---|---|---|
| `--combo` | ST-KL:OCL | `--combo ST2-KL2:OCL1` |
| `--ksk` | ST-KL | `--ksk ST1013-KL171` |
| `--kso` | ST-OCL | `--kso ST1013-OCL4` |

All three accept comma-separated OR lists and lowercase input (`--combo st2-kl2:ocl1` resolves to `ST2-KL2:OCL1`). Browse valid values with `abyss --list combo` (also `ksk`, `kso`).

### Epidemiological metadata

| Flag | Description | Example |
|---|---|---|
| `--country` | Country of origin | `--country Brazil` |
| `--continent` | Continent | `--continent Europe` |
| `--region` | Region or sub-country location | `--region "Sao Paulo"` |
| `--source` | Isolation source | `--source blood` |
| `--host` | Host species | `--host "Homo sapiens"` |
| `--year` | Collection year or range | `--year 2019` or `--year 2015-2023` |
| `--super-group` | Super-group label | `--super-group ICU` |

### Gene content

| Flag | Description | Example |
|---|---|---|
| `--amr` | AMR gene(s), comma-separated | `--amr blaOXA-23` |
| `--vfdb` | Virulence gene(s), comma-separated | `--vfdb <gene>` |
| `--plasmid` | Plasmid replicon(s), comma-separated | `--plasmid IncP1` |
| `--any` | Match ANY of the given genes (default is ALL) | `--amr blaOXA-23,blaOXA-24 --any` |
| `--crab` | Carbapenem resistant: carries any acquired carbapenemase (OXA-23, OXA-24/40, OXA-58, NDM, KPC) | `--crab` |

Gene names are matched against the static gene-annotation tables shipped with the data release (AMR, VFDB, PlasmidFinder).

### Quality and availability filters

| Flag | Description |
|---|---|
| `--complete-only` | Only complete genomes |
| `--min-completeness N` | Minimum CheckM completeness (genomes without CheckM are excluded) |
| `--max-contamination N` | Maximum CheckM contamination (genomes without CheckM are excluded) |
| `--has-kl` | Only genomes with a Kaptive KL result |
| `--has-oxa` | Only genomes with an OXA variant called |
| `--has-sra` | Only genomes with retrievable SRA raw reads (data v1.1.0 or later) |

### Boolean logic

Filters combine with **AND**. A comma inside one flag means **OR**:

```bash
abyss --ic IC1,IC2 --count     # 34,709 (IC1 1,545 + IC2 33,164)
```

Every filter has a `--not-` twin that drops genomes matching ANY listed value:

```bash
abyss --ic IC2 --not-amr blaNDM --count
abyss --crab --not-continent Europe --count
abyss --not-combo ST1013-KL171:OCL4 --count   # 59,165 (all but the single matching genome)
```

The identities hold by construction and the suite recomputes them on your machine: `X + not-X = total`, and `--crab --not-crab` is always 0.

### Output formats

| Format | Extension | Feeds into |
|---|---|---|
| `accession` | `.txt` | NCBI `datasets download genome accession` |
| `biosample` | `_biosamples.txt` | Metadata lookups, `fastq-dl --group-by-sample` |
| `bioproject` | `_bioprojects.txt` | Study-level bulk downloads |
| `sra` | `_sra_runs.txt` | `fastq-dl --accession-list`, `prefetch` |
| `experiment` | `_sra_experiments.txt` | SRA Experiment lookups |
| `tsv` | `.tsv` | Excel, R, pandas |
| `csv` | `.csv` | Collaborators, spreadsheets |
| `json` | `.json` | Web apps, `jq`, archival |

Request multiple formats in one command:

```bash
abyss --ic IC2 --format tsv,accession,biosample,sra -o ic2
# writes ic2.tsv, ic2.txt, ic2_biosamples.txt, ic2_sra_runs.txt
```

### Output options

| Flag | Description | Default |
|---|---|---|
| `--count` | Print only the number of matching genomes | Off |
| `--format` | Output format(s), comma-separated | `accession` |
| `--output`, `-o` | Output base path (extension added per format) | `stdout` |
| `--quiet`, `-q` | Suppress banner and footer (useful for scripts) | Off |
| `--debug` | Show row counts after each filter | Off |

---
## Updating the data

The CLI and the data are versioned independently. The wheel bundles a snapshot at build time; `abyss init` upgrades the data without touching the code. Data releases are published in the dedicated [argus-data](https://github.com/bbeckley-hub/argus-data) repository under the tag prefix `abyss-data-` (currently `abyss-data-v1.1.0`), each carrying the bundle zip and a SHA256 checksum sidecar.

```bash
# Install the latest data release
abyss init

# Pin a specific data version for reproducibility
abyss init -v 1.1.0

# Install from a local zip (offline, air-gapped HPC) - requires the .sha256 sidecar
abyss init -f abyss-data.zip

# Explicitly install unverified (not recommended); a checksum mismatch is always fatal
abyss init -f abyss-data.zip --allow-unverified

# Install to a custom location / force overwrite
abyss init -o /shared/abyss_data
abyss init --force
```

`abyss init` verifies the SHA256 checksum of every download and writes a `DATA_VERSION` file; `abyss --version` reports the active data release.

### Where the data lives

The CLI searches the following locations in priority order (highest wins):

| Priority | Location | Use case |
|---|---|---|
| 1 | `--data-dir <path>` | Per-command override |
| 2 | `$ABYSS_DATA_DIR` | Docker volumes, HPC scratch, shared cluster installs |
| 3 | `~/.abyss/data` | Default user install (created by `abyss init`) |
| 4 | `~/.local/share/abyss` | Alternative user install |
| 5 | `./data` | Development checkouts |
| 6 | `sys.prefix/share/abyss/data` | Bundled inside pip/Docker |

### Reproducible queries with config files

For recurring surveillance tasks, save your query as a JSON file:

```json
{
  "ic": "IC2",
  "continent": "Europe",
  "format": "tsv,accession,sra",
  "output": "ic2_europe"
}
```

Run it with `abyss --config query.json`. Any command-line flag overrides the corresponding config value, so you can reuse a config with a one-off change (`abyss --config query.json --source blood`). Unknown config keys are fatal rather than silently ignored.

---

## Examples Gallery

All counts are for data release v1.1.0.

### Global Clone 2

```bash
abyss --ic IC2 --count                    # 33,164
abyss --lineage GC2 --source blood -o gc2_blood.txt
```

### SRA raw reads

```bash
abyss --has-sra --count                            # 28,796 (48.7% of genomes)
abyss --ic IC2 --has-sra --count                   # 16,345
abyss --ic IC2 --format sra -o ic2_runs            # 16,724 unique SRA runs
abyss --ic IC2 --format experiment -o ic2_exp      # 16,716 unique experiments
abyss --crab --has-sra --continent Europe --format sra -o crab_eu_sra
```

### Carbapenem resistance

```bash
abyss --crab --count                            # 29,145
abyss --crab --continent Europe --count         # 1,744
abyss --amr blaOXA-23 --continent Asia --count  # 8,329
```

### Capsule, MLST and quality

```bash
abyss --kl KL2 --count               # 10,205
abyss --oxford-st 208 --count        # 261
abyss --complete-only --count        # 1,877 complete genomes
```

### Combined typing

```bash
abyss --combo ST2-KL2:OCL1 --count        # 8,317 (most common combo)
abyss --combo ST499-KL18:OCL3 --count     # 3,053
abyss --combo ST1013-KL171:OCL4 --count   # 1
abyss --kso ST1013-OCL4 --count           # 22
```

### Debugging a query that returns zero

```bash
abyss --st 2 --kl KL49 --debug --count
```

The `--debug` output prints the row count after each filter, so you can see exactly where a query collapsed. Run `abyss --examples` for the full gallery inside your terminal.

---

## Docker Usage

The Docker image bundles the full dataset and a data-aware entrypoint.

```bash
# Count genomes (zero setup, uses bundled data)
docker run --rm bbeckleyhub/abyss-db-cli:0.2.0 --ic IC2 --count
# 33,164

# SRA filter
docker run --rm bbeckleyhub/abyss-db-cli:0.2.0 --has-sra --count
# 28,796

# Export to the host directory
docker run --rm -v "$PWD:/work" bbeckleyhub/abyss-db-cli:0.2.0 \
    --crab --continent Europe --format sra,accession -o /work/crab_europe_sra
```

### Persistent data with a volume

Use a volume to persist `abyss init` updates across container restarts:

```bash
# First run: the entrypoint seeds /data from the bundled dataset
docker run --rm -v abyss_data:/data bbeckleyhub/abyss-db-cli:0.2.0 --ic IC2 --count

# Update the data in the same volume
docker run --rm -v abyss_data:/data bbeckleyhub/abyss-db-cli:0.2.0 init --force

# Subsequent runs use the updated data
docker run --rm -v abyss_data:/data bbeckleyhub/abyss-db-cli:0.2.0 --version
```

The entrypoint automatically sets `ABYSS_DATA_DIR=/data` when a volume is mounted, so all queries and updates use the persistent location. Full Docker Hub README: https://hub.docker.com/r/bbeckleyhub/abyss-db-cli

---

## HPC Deployment

For clusters where users share a data directory, install once and export the path:

```bash
# Admin: install to shared scratch (once)
mkdir -p /scratch/abyss
ABYSS_DATA_DIR=/scratch/abyss abyss init
chmod -R a+r /scratch/abyss

# Users: point at the shared copy
export ABYSS_DATA_DIR=/scratch/abyss
abyss --crab --count
```

---

## Data Requirements (Development)

If you clone the repository and install in editable mode (`pip install -e .`), the CLI reads from `./data/`. The distributed package bundles the data under `share/abyss/data/`. The versioned data bundle itself is published in the [argus-data](https://github.com/bbeckley-hub/argus-data) repository, not in this code repository.

```
data/
├── DATA_VERSION                 # Release tag (e.g., 1.1.0)
├── master/
│   ├── abyss_all.tsv.gz         # Master TSV (59,166 rows × 46 cols)
│   └── abyss_manifest.json      # Build manifest (rows, columns, checksums, SRA counts)
├── metadata/
│   └── abyss_metadata.tsv.gz    # Build input only — not shipped in the bundle
├── gene_annotations/
│   ├── amr_all.tsv.gz
│   ├── vfdb_all.tsv.gz
│   └── plasmid_all.tsv.gz
├── capsule/
│   └── kaptive_all.tsv.gz
└── mlst/
    └── mlst_all.tsv.gz
```

To rebuild the master TSV from the module tables: `python scripts/build_master_tsv.py`

## Testing

```bash
bash tests/abyss_selftest.sh    # 65 checks, recomputes every golden count
```

The suite pins golden counts to the shipped data release and covers data integrity, regression goldens, Boolean identities, init, export formats, and error paths.

## Built-in Commands

| Command | Purpose |
|---|---|
| `abyss --examples` | Full gallery of example queries |
| `abyss --about` | Author, affiliation, citations, and links |
| `abyss --version` | CLI version and data version |
| `abyss --help` | Full flag reference |
| `abyss --list FIELD` | List unique values for any filter field |
| `abyss init` | Install or refresh the data bundle |

## Citation

If you use ABYSS-CLI or the ABYSS dataset in your research, please cite:

- The ABYSS typing pipeline (AcinetoScope): doi.org/10.1038/s41598-026-70189-y
- The source gene-annotation dataset (Shelenkov et al., *Data*): doi.org/10.3390/data9020022

The data release is published on GitHub: [abyss-data-v1.1.0](https://github.com/bbeckley-hub/argus-data/releases/tag/abyss-data-v1.1.0), SHA256 9b987ec27d58b7d02c3d33adca61a146c1e50f290518fadc331abf3dc2ff1616.

Master table sha256 (from `abyss_manifest.json`): `2c30ec7433c66e75d97978209f6f93f0b60c1887f17dd1c5adad387043fbeeee`.

If you use the SRA accessions in downstream pipelines (fastq-dl, prefetch, fasterq-dump, etc.), please also cite the NCBI SRA per its standard citation policy.

## Part of ARGUS

ABYSS-CLI is part of the ARGUS initiative, a family of open genomic surveillance tools covering the WHO priority ESKAPE pathogens.

- ARGUS umbrella: https://argus-db.org/
- ABYSS web resource: https://abyss-db.org/abyss/
- Data releases: https://github.com/bbeckley-hub/argus-data (tag prefix `abyss-data-`)
- Sibling CLIs: [SAURUS](https://github.com/bbeckley-hub/saurus-cli) · [ECLIPSE](https://github.com/bbeckley-hub/eclipse-cli) · [PSEUDA](https://github.com/bbeckley-hub/pseuda-cli) · [KLEOS](https://github.com/bbeckley-hub/kleos-cli)

## Contributing

Bug reports and feature requests: https://github.com/bbeckley-hub/abyss-db-cli/issues

## License

MIT License. See [LICENSE](LICENSE) for details.

---

**Author**: Brown Beckley, University of Ghana Medical School, Accra, Ghana. ORCID [0009-0005-5414-1305](https://orcid.org/0009-0005-5414-1305). Independent, not funded.

