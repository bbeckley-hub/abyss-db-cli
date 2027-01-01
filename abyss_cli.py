#!/usr/bin/env python3
"""
abyss_cli.py — Command-line interface for ABYSS.

Query the ABYSS *Acinetobacter baumannii* genomic surveillance database
from the terminal. The full dataset ships bundled with the package.

ABYSS (Acinetobacter baumannii Yielding Surveillance System) is part of
the ARGUS
initiative for ESKAPE pathogen surveillance.
"""

import argparse
import gzip
import hashlib
import json
import os
import random
import re
import signal
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

import pandas as pd

if sys.platform != "win32" and hasattr(signal, "SIGPIPE"):
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)

__version__ = "0.2.0"
__author__ = "Brown Beckley"
__affiliation__ = "University of Ghana Medical School, Accra, Ghana"
__license__ = "MIT"

DATA_REPO = "bbeckley-hub/argus-data"
DATA_ASSET_NAME = "abyss-data.zip"
DATA_TAG_PREFIX = "abyss-data-"


# ---------------------------------------------------------------------------
# Lineage signatures
# ---------------------------------------------------------------------------

LINEAGE_SIGNATURES = {
    # Historical global clone names
    "GC1": {"ic": "IC1"},
    "GC2": {"ic": "IC2"},
    # International clones (Pasteur scheme)
    "IC1": {"ic": "IC1"},
    "IC2": {"ic": "IC2"},
    "IC3": {"ic": "IC3"},
    "IC4": {"ic": "IC4"},
    "IC5": {"ic": "IC5"},
    "IC6": {"ic": "IC6"},
    "IC7": {"ic": "IC7"},
    "IC8": {"ic": "IC8"},
    "IC9": {"ic": "IC9"},
    # Widely-used Oxford sequence types
    "ST25":  {"oxford_st": "25"},
    "ST92":  {"oxford_st": "92"},
    "ST195": {"oxford_st": "195"},
    "ST208": {"oxford_st": "208"},
    "ST218": {"oxford_st": "218"},
}


# ---------------------------------------------------------------------------
# Carbapenemase detection
# ---------------------------------------------------------------------------

CARBAPENEMASE_PATTERNS = [
    r"OXA-23(?!\d)",
    r"OXA-24(?!\d)",
    r"OXA-40(?!\d)",
    r"OXA-58(?!\d)",
    r"OXA-72(?!\d)",
    r"OXA-143(?!\d)",
    r"OXA-235(?!\d)",
    r"NDM(?!\d)",
    r"KPC(?!\d)",
    r"IMP(?!\d)",
    r"VIM(?!\d)",
    r"SPM(?!\d)",
    r"SIM(?!\d)",
    r"GIM(?!\d)",
]
CARBAPENEMASE_RE = re.compile("|".join(CARBAPENEMASE_PATTERNS), re.IGNORECASE)


# ---------------------------------------------------------------------------
# Output format map
# ---------------------------------------------------------------------------

EXT_MAP = {
    "accession":  ".txt",
    "biosample":  "_biosamples.txt",
    "bioproject": "_bioprojects.txt",
    "sra":        "_sra_runs.txt",
    "experiment": "_sra_experiments.txt",
    "tsv":        ".tsv",
    "csv":        ".csv",
    "json":       ".json",
}
VALID_FORMATS = set(EXT_MAP.keys())
SRA_FORMATS = {"sra", "experiment", "biosample", "bioproject"}


# ---------------------------------------------------------------------------
# Color support
# ---------------------------------------------------------------------------

def _supports_color(stream):
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    try:
        return stream.isatty()
    except (AttributeError, ValueError):
        return False


class _Palette:
    CODES = {
        "RESET": "\033[0m", "BOLD": "\033[1m", "DIM": "\033[2m",
        "ITALIC": "\033[3m", "UNDER": "\033[4m",
        "RED": "\033[91m", "GREEN": "\033[92m", "YELLOW": "\033[93m",
        "BLUE": "\033[94m", "MAGENTA": "\033[95m", "CYAN": "\033[96m",
        "WHITE": "\033[97m", "GOLD": "\033[33m", "GRAY": "\033[90m",
    }

    def __init__(self, enabled):
        self._on = enabled

    def __getattr__(self, name):
        return self.CODES.get(name, "") if self._on else ""


C = _Palette(_supports_color(sys.stderr))
CO = _Palette(_supports_color(sys.stdout))


# ---------------------------------------------------------------------------
# Banner
# ---------------------------------------------------------------------------

ABYSS_ASCII = r"""
    _    ____   __   ____ ____
   / \  | __ )  \ \ / / ___/ ___|
  / _ \ |  _ \   \ V /\___ \___ \
 / ___ \| |_) |   | |  ___) |__) |
/_/   \_\____/    |_| |____/____/
"""


def print_banner(quiet=False):
    """Print the ABYSS banner to stderr (skipped in quiet mode)."""
    if quiet or not _supports_color(sys.stderr):
        return
    print(f"{C.GOLD}{C.BOLD}{ABYSS_ASCII}{C.RESET}", file=sys.stderr)
    print(
        f"{C.CYAN}           ABYSS CLI  ·  v{__version__}{C.RESET}",
        file=sys.stderr,
    )
    print(
        f"{C.DIM}  Acinetobacter baumannii Yielding Surveillance System{C.RESET}",
        file=sys.stderr,
    )
    print(
        f"{C.DIM}  ARGUS initiative  ·  {__affiliation__}  ·  MIT License{C.RESET}",
        file=sys.stderr,
    )
    print("", file=sys.stderr)


# ---------------------------------------------------------------------------
# Data discovery
# ---------------------------------------------------------------------------

def _get_candidates(explicit: Optional[str] = None) -> list[Path]:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser().resolve())
    env = os.environ.get("ABYSS_DATA_DIR")
    if env:
        candidates.append(Path(env).expanduser().resolve())
    candidates.extend([
        Path.home() / ".abyss" / "data",
        Path.home() / ".local" / "share" / "abyss",
        Path.cwd() / "data",
        Path(sys.prefix) / "share" / "abyss" / "data",
    ])
    return candidates


def find_data_dir(explicit: Optional[str] = None) -> Optional[Path]:
    """Return the first candidate that contains a master table."""
    for c in _get_candidates(explicit):
        try:
            if (c / "master" / "abyss_all.tsv").exists() or \
               (c / "master" / "abyss_all.tsv.gz").exists():
                return c
        except (OSError, PermissionError):
            continue
    return None


def read_manifest(data_dir: Path) -> dict:
    """Load the release manifest if it exists."""
    p = data_dir / "master" / "abyss_manifest.json"
    if not p.exists():
        return {}
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:
        return {}


def read_tsv(path: Path, **kwargs) -> pd.DataFrame:
    """Read a TSV, transparently handling gzip."""
    if not path.exists():
        gz = path.with_suffix(path.suffix + ".gz")
        if gz.exists():
            path = gz
        else:
            raise FileNotFoundError(f"Data file not found: {path}")
    if path.suffix == ".gz":
        return pd.read_csv(path, sep="\t", dtype=str, compression="gzip", **kwargs)
    return pd.read_csv(path, sep="\t", dtype=str, **kwargs)


def load_master(data_dir: Path) -> pd.DataFrame:
    """Load the master table."""
    return read_tsv(data_dir / "master" / "abyss_all.tsv")


# ---------------------------------------------------------------------------
# Logging helpers
# ---------------------------------------------------------------------------

def log_loading(msg):   print(f"{C.CYAN}🔍  {msg}{C.RESET}", file=sys.stderr)
def log_found(n):       print(f"{C.GREEN}{C.BOLD}✨  Found {n:,} matching genomes{C.RESET}", file=sys.stderr)
def log_debug(msg):     print(f"{C.GRAY}    [debug] {msg}{C.RESET}", file=sys.stderr)
def log_error(msg):     print(f"{C.RED}{C.BOLD}❌  {msg}{C.RESET}", file=sys.stderr)
def log_warn(msg):      print(f"{C.YELLOW}⚠️   {msg}{C.RESET}", file=sys.stderr)
def log_info(msg):      print(f"{C.CYAN}ℹ️   {msg}{C.RESET}", file=sys.stderr)
def log_write(path, rows, fmt):
    print(f"{C.GREEN}💾{C.RESET}  {C.CYAN}{path}{C.RESET}  "
          f"{C.DIM}({rows:,} rows · {fmt.upper()}){C.RESET}", file=sys.stderr)


def debug_step(label, df, enabled):
    """Print a debug trace if --debug is enabled."""
    if enabled:
        log_debug(f"{label}: {len(df):,} rows")


def log_zero():
    print(f"{C.YELLOW}{C.BOLD}⚠️   Found 0 matching genomes{C.RESET}", file=sys.stderr)
    print(f"{C.GRAY}    💡  Try removing a filter, or run with "
          f"{C.BOLD}--debug{C.RESET}{C.GRAY} to see where the count drops.{C.RESET}",
          file=sys.stderr)


# ---------------------------------------------------------------------------
# Filter functions
# ---------------------------------------------------------------------------

def _norm_st(value: str) -> str:
    v = str(value).strip()
    if v.upper().startswith("ST"):
        v = v[2:]
    return v


def filter_st(df, value, debug=False):
    """Filter by Pasteur sequence type. Accepts 2 or ST2."""
    t = _norm_st(value)
    col = df["mlst_st"].fillna("").astype(str).str.strip()
    col_clean = col.str.replace(r"^[Ss][Tt]", "", regex=True)
    result = df[col_clean == t]
    debug_step(f"--st {t}", result, debug)
    return result


def filter_oxford_st(df, value, debug=False):
    """Filter by Oxford sequence type. Accepts 208 or ST208."""
    t = _norm_st(value)
    col = df["mlst_st_oxford"].fillna("").astype(str).str.strip()
    col_clean = col.str.replace(r"^[Ss][Tt]", "", regex=True)
    result = df[col_clean == t]
    debug_step(f"--oxford-st {t}", result, debug)
    return result


def filter_ic(df, value, debug=False):
    v = str(value).strip().upper()
    if not v.startswith("IC"):
        v = "IC" + v
    result = df[df["mlst_ic"].fillna("").str.upper().str.strip() == v]
    debug_step(f"--ic {v}", result, debug)
    return result


def filter_kl(df, value, debug=False):
    v = str(value).strip().upper()
    if not v.startswith("KL"):
        v = "KL" + v
    result = df[df["kl_locus"].fillna("").str.upper().str.strip() == v]
    debug_step(f"--kl {v}", result, debug)
    return result


def filter_ocl(df, value, debug=False):
    v = str(value).strip().upper()
    if not v.startswith("OCL"):
        v = "OCL" + v
    result = df[df["ocl_locus"].fillna("").str.upper().str.strip() == v]
    debug_step(f"--ocl {v}", result, debug)
    return result


def filter_oxa(df, value, debug=False):
    v = str(value).strip().upper()
    if not v.startswith("OXA"):
        v = "OXA-" + v
    pat = re.compile(re.escape(v) + r"(?!\d)")
    result = df[df["oxa_variant"].fillna("").str.upper().str.contains(pat, na=False)]
    debug_step(f"--oxa {v}", result, debug)
    return result


def filter_country(df, value, debug=False):
    c = str(value).strip().lower()
    col_a = df["country"].fillna("").str.lower()
    col_b = df["country_raw"].fillna("").str.lower() if "country_raw" in df.columns else col_a
    result = df[col_a.str.contains(c, na=False) | col_b.str.contains(c, na=False)]
    debug_step(f"--country '{value}'", result, debug)
    return result


def filter_continent(df, value, debug=False):
    c = str(value).strip().lower()
    result = df[df["continent"].fillna("").str.lower().str.contains(c, na=False)]
    debug_step(f"--continent '{value}'", result, debug)
    return result


def filter_region(df, value, debug=False):
    c = str(value).strip().lower()
    result = df[df["region"].fillna("").str.lower().str.contains(c, na=False)]
    debug_step(f"--region '{value}'", result, debug)
    return result


def filter_super_group(df, value, debug=False):
    c = str(value).strip().lower()
    result = df[df["super_group"].fillna("").str.lower().str.contains(c, na=False)]
    debug_step(f"--super-group '{value}'", result, debug)
    return result


def filter_source(df, value, debug=False):
    s = str(value).strip().lower()
    col_a = df["source"].fillna("").str.lower()
    col_b = df["source_raw"].fillna("").str.lower() if "source_raw" in df.columns else col_a
    result = df[col_a.str.contains(s, na=False) | col_b.str.contains(s, na=False)]
    debug_step(f"--source '{value}'", result, debug)
    return result


def filter_host(df, value, debug=False):
    h = str(value).strip()
    result = df[df["host"].fillna("").str.contains(h, case=False, na=False)]
    debug_step(f"--host '{value}'", result, debug)
    return result


def filter_year(df, value, debug=False):
    yc = df["year"].fillna("").astype(str).str[:4]
    if "-" in str(value):
        a, b = str(value).split("-")
        result = df[(yc >= a.strip()) & (yc <= b.strip())]
        debug_step(f"--year {a}-{b}", result, debug)
    else:
        result = df[yc == str(value).strip()]
        debug_step(f"--year {value}", result, debug)
    return result


def filter_complete(df, debug=False):
    result = df[df["assembly_level"].fillna("") == "Complete Genome"]
    debug_step("--complete-only", result, debug)
    return result


def filter_has_kl(df, debug=False):
    mask = df["kl_locus"].notna() & (df["kl_locus"].fillna("").str.len() > 0)
    result = df[mask]
    debug_step("--has-kl", result, debug)
    return result


def filter_has_oxa(df, debug=False):
    mask = df["oxa_variant"].notna() & (df["oxa_variant"].fillna("").str.len() > 0)
    result = df[mask]
    debug_step("--has-oxa", result, debug)
    return result


def filter_has_sra(df, debug=False):
    """Filter to genomes with a retrievable SRA run ID.

    Reads the sra_run column from the master (added in abyss-data v1.1.0).
    28,796 of 59,166 genomes carry SRA accessions in that release.
    """
    if "sra_run" not in df.columns:
        log_warn("Column 'sra_run' not in data — rebuild master TSV to use --has-sra")
        return df
    s = df["sra_run"].fillna("").astype(str).str.strip()
    result = df[(s != "") & (s != "NA")]
    debug_step("--has-sra", result, debug)
    return result


def filter_min_completeness(df, value, debug=False):
    comp = pd.to_numeric(df["checkm_completeness"], errors="coerce")
    result = df[comp >= float(value)]
    debug_step(f"--min-completeness {value}", result, debug)
    return result


def filter_max_contamination(df, value, debug=False):
    cont = pd.to_numeric(df["checkm_contamination"], errors="coerce")
    result = df[cont <= float(value)]
    debug_step(f"--max-contamination {value}", result, debug)
    return result


# ---------------------------------------------------------------------------
# Combined typing filters (precomputed columns: combo, ksk, kso)
# ---------------------------------------------------------------------------

def _filter_exact(df, col, value, flag, debug=False):
    v = str(value).strip().upper()
    result = df[df[col].fillna("").str.upper().str.strip() == v]
    debug_step(f"--{flag} {v}", result, debug)
    return result


def filter_combo(df, value, debug=False):
    """Combined typing string ST-KL:OCL (e.g., ST1013-KL171:OCL4)."""
    return _filter_exact(df, "combo", value, "combo", debug)


def filter_ksk(df, value, debug=False):
    """Combined ST-KL pair (e.g., ST1013-KL171; ksk column)."""
    return _filter_exact(df, "ksk", value, "ksk", debug)


def filter_kso(df, value, debug=False):
    """Combined ST-OCL pair (e.g., ST1013-OCL4; kso column)."""
    return _filter_exact(df, "kso", value, "kso", debug)


# ---------------------------------------------------------------------------
# Gene filters
# ---------------------------------------------------------------------------

def _gene_col(df_gene) -> Optional[str]:
    for c in ["gene", "Gene", "gene_name", "Gene_Name"]:
        if c in df_gene.columns:
            return c
    return None


def _gene_filter(df, gene_path: Path, genes: list[str], match_all: bool,
                 debug_label: str, debug: bool):
    if not gene_path.exists() and not gene_path.with_suffix(gene_path.suffix + ".gz").exists():
        log_error(f"Gene table not found: {gene_path}")
        print(f"    Reinstall the package to restore bundled data, or set "
              f"ABYSS_DATA_DIR to a complete data directory.", file=sys.stderr)
        sys.exit(1)
    df_gene = read_tsv(gene_path)
    df_gene["accession"] = df_gene["accession"].str.replace(r"\.fna$", "", regex=True)
    gene_col = _gene_col(df_gene)
    if not gene_col:
        log_warn(f"No gene column found in {gene_path.name}")
        return df

    hit_sets = []
    for g in genes:
        hit_sets.append(set(
            df_gene[df_gene[gene_col].str.contains(g, case=False, na=False)]["accession"]
        ))

    if match_all:
        # Intersection of all hit sets
        valid = hit_sets[0] if hit_sets else set()
        for s in hit_sets[1:]:
            valid = valid.intersection(s)
    else:
        # Union of all hit sets
        valid = set()
        for s in hit_sets:
            valid = valid.union(s)
    # Restrict to the current filtered dataframe
    result = df[df["accession"].isin(valid)]
    debug_step(debug_label, result, debug)
    return result


def filter_amr(df, data_dir, genes, match_all, debug=False):
    return _gene_filter(
        df, data_dir / "gene_annotations" / "amr_all.tsv",
        [g.strip() for g in genes.split(",")], match_all,
        f"--amr {genes}", debug,
    )


def filter_vfdb(df, data_dir, genes, match_all, debug=False):
    return _gene_filter(
        df, data_dir / "gene_annotations" / "vfdb_all.tsv",
        [g.strip() for g in genes.split(",")], match_all,
        f"--vfdb {genes}", debug,
    )


def filter_plasmid(df, data_dir, genes, match_all, debug=False):
    return _gene_filter(
        df, data_dir / "gene_annotations" / "plasmid_all.tsv",
        [g.strip() for g in genes.split(",")], match_all,
        f"--plasmid {genes}", debug,
    )


def filter_crab(df, data_dir, debug=False):
    """Filter to genomes carrying any acquired carbapenemase."""
    amr_path = data_dir / "gene_annotations" / "amr_all.tsv"
    if not amr_path.exists() and not amr_path.with_suffix(".tsv.gz").exists():
        log_warn("AMR table not found, cannot apply --crab")
        return df
    amr = read_tsv(amr_path)
    amr["accession"] = amr["accession"].str.replace(r"\.fna$", "", regex=True)
    gene_col = _gene_col(amr)
    if not gene_col:
        log_warn("No gene column in AMR table")
        return df
    hits = amr[amr[gene_col].str.contains(CARBAPENEMASE_RE, na=False)]
    crab_accessions = set(hits["accession"])
    result = df[df["accession"].isin(crab_accessions)]
    debug_step(f"--crab ({len(crab_accessions):,} accessions with acquired carbapenemase)", result, debug)
    return result

# ---------------------------------------------------------------------------
# Boolean composition: comma = OR within a flag; --not-* = exclusion
# ---------------------------------------------------------------------------

OR_FN = {
    "st": filter_st, "oxford_st": filter_oxford_st, "ic": filter_ic,
    "kl": filter_kl, "ocl": filter_ocl, "oxa": filter_oxa,
    "combo": filter_combo, "ksk": filter_ksk, "kso": filter_kso,
    "country": filter_country, "continent": filter_continent,
    "region": filter_region, "source": filter_source, "host": filter_host,
    "year": filter_year, "super_group": filter_super_group,
}

GENE_FN = {
    "amr": filter_amr, "vfdb": filter_vfdb, "plasmid": filter_plasmid,
}


def apply_or(df, fname, value, debug=False):
    """Comma-separated values in a typing/metadata flag are OR-combined."""
    parts = [p.strip() for p in str(value).split(",") if p.strip()]
    if len(parts) <= 1:
        return OR_FN[fname](df, value, debug=debug)
    mask = pd.Series(False, index=df.index)
    for p in parts:
        sub = OR_FN[fname](df, p, debug=debug)
        mask |= df.index.isin(sub.index)
    result = df[mask]
    debug_step("--" + fname.replace("_", "-") + " " + " | ".join(parts), result, debug)
    return result


def apply_not(df, fname, value, data_dir, debug=False):
    """--not-<field>: drop genomes matching ANY listed value."""
    if fname == "crab":
        sub = filter_crab(df, data_dir, debug=debug)
    elif fname in GENE_FN:
        sub = GENE_FN[fname](df, data_dir, str(value), match_all=False, debug=debug)
    else:
        parts = [p.strip() for p in str(value).split(",") if p.strip()]
        mask = pd.Series(False, index=df.index)
        for p in parts:
            s = OR_FN[fname](df, p, debug=debug)
            mask |= df.index.isin(s.index)
        sub = df[mask]
    result = df[~df.index.isin(sub.index)]
    debug_step("--not-" + fname.replace("_", "-") + " " + str(value), result, debug)
    return result


# ---------------------------------------------------------------------------
# Output serialization
# ---------------------------------------------------------------------------

def serialize(df, fmt):
    if fmt == "accession":
        return "\n".join(df["accession"].tolist())
    if fmt == "tsv":
        return df.to_csv(sep="\t", index=False)
    if fmt == "csv":
        return df.to_csv(index=False)
    if fmt == "json":
        return df.to_json(orient="records", indent=2, force_ascii=False)
    if fmt in SRA_FORMATS:
        col = {"sra": "sra_run", "experiment": "sra_experiment",
               "biosample": "biosample", "bioproject": "bioproject"}[fmt]
        if col not in df.columns:
            return ""
        seen = set()
        for val in df[col].dropna():
            # Split on both ; and , — ABYSS SRA fields are semicolon-separated
            # (e.g. "SRR1030454;SRR1201258;..."), biosample/bioproject can be
            # comma-separated. re.split handles both uniformly.
            for piece in re.split(r"[;,]", str(val)):
                piece = piece.strip()
                if piece and piece != "NA":
                    seen.add(piece)
        return "\n".join(sorted(seen)) + "\n" if seen else ""
    raise ValueError(f"Unknown format: {fmt}")


def resolve_output_paths(base_output, formats):
    p = Path(base_output)
    for ext in EXT_MAP.values():
        if p.suffix == ext:
            p = p.with_suffix("")
            break
    return {fmt: Path(str(p) + EXT_MAP[fmt]) for fmt in formats}


def print_footer(quiet=False, count_mode=False):
    if quiet:
        return
    line = f"{C.GRAY}{'─' * 76}{C.RESET}"
    print("", file=sys.stderr)
    print(line, file=sys.stderr)
    if count_mode:
        print(f"{C.CYAN}  🧬  https://abyss-db.org/  ·  abyss --about  ·  abyss --help{C.RESET}",
              file=sys.stderr)
    else:
        print(f"{C.GOLD}{C.BOLD}  🧬  ABYSS-CLI{C.RESET}  {C.DIM}·  {__affiliation__}{C.RESET}",
              file=sys.stderr)
        print(f"{C.CYAN}  🌐  Web     {C.RESET}https://abyss-db.org/", file=sys.stderr)
        print(f"{C.GOLD}  ⭐  Star    {C.RESET}https://github.com/bbeckley-hub/abyss-db-cli",
              file=sys.stderr)
        print(f"{C.RED}  🐛  Bugs    {C.RESET}https://github.com/bbeckley-hub/abyss-db-cli/issues",
              file=sys.stderr)
        print(f"{C.CYAN}  📚  Docs    {C.RESET}abyss --examples  ·  abyss --about  ·  abyss --list <field>",
              file=sys.stderr)
    print(line, file=sys.stderr)


# ---------------------------------------------------------------------------
# Help / examples / about text
# ---------------------------------------------------------------------------

HELP_EPILOG = f"""
{CO.GOLD}{CO.BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{CO.RESET}
{CO.GOLD}{CO.BOLD}  ⚡  QUICK EXAMPLES{CO.RESET}
{CO.GOLD}{CO.BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{CO.RESET}

{CO.CYAN}  Count IC2 (Global Clone 2) genomes:{CO.RESET}
    $ abyss --ic IC2 --count

{CO.CYAN}  Carbapenem-resistant A. baumannii in Europe:{CO.RESET}
    $ abyss --crab --continent Europe --count

{CO.CYAN}  OXA-23 producers in China:{CO.RESET}
    $ abyss --amr blaOXA-23 --country China --count

{CO.CYAN}  Export GC2 bloodstream isolates:{CO.RESET}
    $ abyss --lineage GC2 --source blood -o gc2_blood.txt

{CO.CYAN}  Filter by capsule type:{CO.RESET}
    $ abyss --kl KL2 --count

{CO.CYAN}  Boolean: IC1 or IC2, excluding NDM carriers:{CO.RESET}
    $ abyss --ic IC1,IC2 --not-amr blaNDM --count

{CO.CYAN}  SRA raw-read accessions (48.7% of genomes have them):{CO.RESET}
    $ abyss --has-sra --count
    $ abyss --ic IC2 --format sra -o ic2_runs
    $ abyss --ic IC2 --format sra,experiment -o ic2_sra

{CO.CYAN}  Combined typing (ST-K, ST-O, ST-K:O) query:{CO.RESET}
    $ abyss --combo ST1013-KL171:OCL4 --count
    $ abyss --ksk ST1013-KL171 --count
    $ abyss --kso ST1013-OCL4 --count

{CO.CYAN}  List available values for a field:{CO.RESET}
    $ abyss --list ic
    $ abyss --list oxa
    $ abyss --list combo

{CO.GOLD}{CO.BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{CO.RESET}
{CO.GOLD}{CO.BOLD}  📚  MORE INFORMATION{CO.RESET}
{CO.GOLD}{CO.BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{CO.RESET}

    abyss --examples      Full gallery of example queries
    abyss --about         Author, affiliation, citations, and links
    abyss --list FIELD    List unique values in a column (ic, oxa, kl, combo, ...)
    abyss --version       CLI version and data version
"""

EXAMPLES_GALLERY = f"""
{CO.CYAN}{CO.BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{CO.RESET}
{CO.CYAN}{CO.BOLD}  🧬  ABYSS CLI — Example Queries{CO.RESET}
{CO.GRAY}      Copy-paste these into your terminal.{CO.RESET}
{CO.CYAN}{CO.BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{CO.RESET}

{CO.GOLD}{CO.BOLD}  📊  Counting genomes{CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

    {CO.CYAN}$ abyss --ic IC2 --count{CO.RESET}
    {CO.CYAN}$ abyss --crab --count{CO.RESET}
    {CO.CYAN}$ abyss --amr blaOXA-23 --continent Asia --count{CO.RESET}
    {CO.CYAN}$ abyss --kl KL2 --count{CO.RESET}

{CO.GOLD}{CO.BOLD}  📤  Exporting accessions{CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

    {CO.CYAN}$ abyss --ic IC2 -o ic2.txt{CO.RESET}
    {CO.CYAN}$ abyss --crab --format tsv,accession -o crab_results{CO.RESET}
    {CO.CYAN}$ abyss --amr blaOXA-23 --format csv,json,accession -o oxa23{CO.RESET}

{CO.GOLD}{CO.BOLD}  🧬  Typing filters{CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

    {CO.CYAN}$ abyss --st 2 --count{CO.RESET}
    {CO.CYAN}$ abyss --oxford-st 208 --count{CO.RESET}
    {CO.CYAN}$ abyss --ic IC5 --count{CO.RESET}
    {CO.CYAN}$ abyss --kl KL49 --ocl OCL10 --count{CO.RESET}

{CO.GOLD}{CO.BOLD}  🔗  Combined typing (ST-KL:OCL, ST-KL, ST-OCL){CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

    {CO.CYAN}$ abyss --combo ST1013-KL171:OCL4 --count{CO.RESET}
    {CO.CYAN}$ abyss --ksk ST1013-KL171,ST1013-KL201 --count{CO.RESET}
    {CO.CYAN}$ abyss --kso ST1013-OCL4 --count{CO.RESET}
{CO.GRAY}    Full triple: --combo ST-KL:OCL. ST-KL pair: --ksk.{CO.RESET}
{CO.GRAY}    ST-OCL pair: --kso. Run abyss --list combo / ksk / kso{CO.RESET}
{CO.GRAY}    to see stored values. Comma = OR within each flag.{CO.RESET}

{CO.GOLD}{CO.BOLD}  📥  SRA raw reads{CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

    {CO.CYAN}$ abyss --has-sra --count{CO.RESET}
    {CO.CYAN}$ abyss --ic IC2 --format sra -o ic2_runs{CO.RESET}
    {CO.CYAN}$ abyss --ic IC2 --format experiment -o ic2_experiments{CO.RESET}
    {CO.CYAN}$ abyss --ic IC2 --format sra,biosample -o ic2_sra{CO.RESET}
{CO.GRAY}    SRA coverage: 28,796 of 59,166 genomes (48.7%) in data v1.1.0.{CO.RESET}
{CO.GRAY}    Run IDs are semicolon-separated in the master; --format sra{CO.RESET}
{CO.GRAY}    splits them one per line for fastq-dl / prefetch.{CO.RESET}

{CO.GOLD}{CO.BOLD}  🌍  Geography and source{CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

    {CO.CYAN}$ abyss --continent Europe --count{CO.RESET}
    {CO.CYAN}$ abyss --country Brazil --source blood --count{CO.RESET}
    {CO.CYAN}$ abyss --region "Sao Paulo" --count{CO.RESET}
    {CO.CYAN}$ abyss --super-group "ICU" --count{CO.RESET}

{CO.GOLD}{CO.BOLD}  💊  Resistance and gene content{CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

    {CO.CYAN}$ abyss --crab --count{CO.RESET}
    {CO.CYAN}$ abyss --amr blaNDM --count{CO.RESET}
    {CO.CYAN}$ abyss --amr blaOXA-23,blaOXA-24 --any --count{CO.RESET}
    {CO.CYAN}$ abyss --plasmid IncP1 --count{CO.RESET}

{CO.GOLD}{CO.BOLD}  ⚙️  Quality filters{CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

    {CO.CYAN}$ abyss --complete-only --count{CO.RESET}
    {CO.CYAN}$ abyss --min-completeness 95 --count{CO.RESET}
    {CO.CYAN}$ abyss --complete-only --max-contamination 2 --count{CO.RESET}

{CO.GOLD}{CO.BOLD}  🏷   Lineage shortcuts{CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

    GC1 · GC2 · IC1 · IC2 · IC3 · IC4 · IC5 · IC6 · IC7 · IC8 · IC9
    ST25 · ST92 · ST195 · ST208 · ST218 (Oxford scheme)

    {CO.CYAN}$ abyss --lineage GC2 --country "United States" --count{CO.RESET}

{CO.GRAY}    GC1 and GC2 are aliases for IC1 and IC2, the historical names for the{CO.RESET}
{CO.GRAY}    two pandemic global clones. ST25, ST92, ST195, ST208, and ST218 use{CO.RESET}
{CO.GRAY}    the Oxford MLST scheme; --st uses the Pasteur scheme.{CO.RESET}

{CO.GOLD}{CO.BOLD}  🔍  Exploring the data{CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

    {CO.CYAN}$ abyss --list ic{CO.RESET}
    {CO.CYAN}$ abyss --list oxa{CO.RESET}
    {CO.CYAN}$ abyss --list kl{CO.RESET}
    {CO.CYAN}$ abyss --list combo{CO.RESET}
    {CO.CYAN}$ abyss --list ksk{CO.RESET}
    {CO.CYAN}$ abyss --list kso{CO.RESET}
    {CO.CYAN}$ abyss --list continent{CO.RESET}
    {CO.CYAN}$ abyss --list source{CO.RESET}
    {CO.CYAN}$ abyss --list country{CO.RESET}
"""


ABOUT_TEXT = f"""
{CO.CYAN}{CO.BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{CO.RESET}

  {CO.CYAN}Author:{CO.RESET}       {__author__}
  {CO.CYAN}Affiliation:{CO.RESET}  {__affiliation__}
  {CO.CYAN}License:{CO.RESET}      {__license__}
  {CO.CYAN}Version:{CO.RESET}      v{__version__}

{CO.GOLD}{CO.BOLD}  📖  About ABYSS{CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

  ABYSS (Acinetobacter baumannii Yielding Surveillance System) is part
  of the
  ARGUS initiative for ESKAPE pathogen surveillance. It provides
  interactive access to typing, gene annotation, and epidemiological
  metadata for A. baumannii genomes from the NCBI Assembly database.

  Data are typed with a species-optimized pipeline that covers both
  MLST schemes (Pasteur and Oxford), Kaptive capsule typing (KL and
  OCL), OXA variant identification, and gene content from standard
  databases (AMR, VFDB, PlasmidFinder).

{CO.GOLD}{CO.BOLD}  🔗  Links{CO.RESET}
{CO.GRAY}  ─────────────────────────────────────────────────────────────{CO.RESET}

    {CO.CYAN}🌐  Web platform:{CO.RESET}    https://abyss-db.org/
    {CO.CYAN}📦  PyPI:{CO.RESET}            https://pypi.org/project/abyss-db-cli/
    {CO.CYAN}📚  CLI repo:{CO.RESET}        https://github.com/bbeckley-hub/abyss-db-cli
    {CO.CYAN}🧬  ARGUS umbrella:{CO.RESET}  https://argus-db.org/
    {CO.CYAN}🐛  Report bugs:{CO.RESET}     https://github.com/bbeckley-hub/abyss-db-cli/issues
"""


# ---------------------------------------------------------------------------
# --version
# ---------------------------------------------------------------------------

def _version_str():
    base = f"ABYSS-CLI v{__version__} — {__affiliation__}"
    try:
        d = find_data_dir()
        if d:
            manifest = read_manifest(d)
            version = None
            vf = d / "DATA_VERSION"
            if vf.exists():
                version = vf.read_text().strip()
            if not version:
                version = manifest.get("version") or manifest.get("data_version") or "unknown"
            count = (manifest.get("genome_count")
                     or manifest.get("total_genomes")
                     or manifest.get("rows"))
            date = (manifest.get("release_date")
                    or manifest.get("date")
                    or manifest.get("generated"))
            bits = [f"Data version: {version}"]
            if count:
                bits.append(f"{int(count):,} genomes")
            if date:
                bits.append(str(date))
            base += f"\n {'  ·  '.join(bits)}  ({d})"
    except Exception:
        pass
    return base


# ---------------------------------------------------------------------------
# --list command
# ---------------------------------------------------------------------------

LIST_FIELDS = {
    "ic": "mlst_ic",
    "oxa": "oxa_variant",
    "kl": "kl_locus",
    "ocl": "ocl_locus",
    "st": "mlst_st",
    "oxford_st": "mlst_st_oxford",
    "combo": "combo",
    "ksk": "ksk",
    "kso": "kso",
    "country": "country",
    "continent": "continent",
    "region": "region",
    "source": "source",
    "host": "host",
    "super_group": "super_group",
    "year": "year",
    "assembly_level": "assembly_level",
    "refseq_category": "refseq_category",
}


def cmd_list(field: str, data_dir: Path, top: int = 50) -> int:
    col = LIST_FIELDS.get(field.lower())
    if not col:
        log_error(f"Unknown field '{field}'.")
        print(f"    Available: {', '.join(sorted(LIST_FIELDS))}", file=sys.stderr)
        return 1
    df = load_master(data_dir)
    if col not in df.columns:
        log_error(f"Column '{col}' not found in master table.")
        return 1
    values = df[col].fillna("").astype(str).str.strip()
    values = values[values != ""]
    counts = values.value_counts()
    print(f"{field}: {len(counts):,} unique values")
    print("─" * 60)
    for value, count in counts.head(top).items():
        print(f"  {value:<40} {count:>10,}")
    if len(counts) > top:
        print(f"  ... and {len(counts) - top:,} more")
    return 0


# ---------------------------------------------------------------------------
# `abyss init` subcommand
# ---------------------------------------------------------------------------

def _download_with_progress(url: str, dest: Path) -> None:
    """Download a URL to dest, printing a progress bar to stderr."""
    print(f"{C.CYAN}📥{C.RESET}  Downloading...", file=sys.stderr)
    last_pct = -1

    def _hook(blocks, block_size, total_size):
        nonlocal last_pct
        if total_size <= 0:
            return
        downloaded = blocks * block_size
        pct = int(100 * downloaded / total_size)
        if pct != last_pct and pct % 5 == 0:
            mb_done = downloaded / 1_048_576
            mb_total = total_size / 1_048_576
            bar_len = 30
            filled = int(bar_len * pct / 100)
            bar = "\u2588" * filled + "\u2591" * (bar_len - filled)
            print(
                f"    {C.CYAN}{bar}{C.RESET}  {pct:3d}%  "
                f"({mb_done:.1f}/{mb_total:.1f} MB)",
                file=sys.stderr,
                end="\r",
            )
            last_pct = pct

    urllib.request.urlretrieve(url, str(dest), reporthook=_hook)
    print("", file=sys.stderr)


def _sha256(path: Path) -> str:
    """Return the hex SHA256 digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _latest_data_tag() -> Optional[str]:
    """Return the newest release tag for this CLI's data product.

    The argus-data repo hosts data releases for several ARGUS products, so
    the repo-wide 'latest' release is not necessarily an ABYSS one; products
    are namespaced by tag prefix (e.g. 'abyss-data-v1.0.0')."""
    url = f"https://api.github.com/repos/{DATA_REPO}/releases?per_page=100"
    try:
        req = urllib.request.Request(
            url, headers={"Accept": "application/vnd.github+json"}
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            releases = json.load(r)
    except Exception:
        return None
    for rel in releases:
        tag = rel.get("tag_name", "")
        if tag.startswith(DATA_TAG_PREFIX):
            return tag
    return None


def _resolve_data_url(version: Optional[str]) -> tuple[str, str]:
    """Return (zip_url, sha256_url) for the requested data version."""
    if version and version.lower() not in ("latest", "main"):
        tag = version.strip()
        if not tag.startswith("v") and not tag.startswith(DATA_TAG_PREFIX):
            tag = "v" + tag
        if not tag.startswith(DATA_TAG_PREFIX):
            tag = DATA_TAG_PREFIX + tag
        base = (f"https://github.com/{DATA_REPO}/releases/download/"
                f"{tag}/{DATA_ASSET_NAME}")
        return base, f"{base}.sha256"
    tag = _latest_data_tag()
    if tag:
        base = (f"https://github.com/{DATA_REPO}/releases/download/"
                f"{tag}/{DATA_ASSET_NAME}")
        return base, f"{base}.sha256"
    base = (f"https://github.com/{DATA_REPO}/releases/latest/download/"
            f"{DATA_ASSET_NAME}")
    return base, f"{base}.sha256"


def _resolve_init_target(output: Optional[str]) -> Path:
    """Decide where `abyss init` should write.

    Prefers an existing writable data directory (so updates overwrite in
    place). Read-only locations are skipped, falling through to the
    ~/.abyss/data default."""
    if output:
        return Path(output).expanduser().resolve()

    env_dir = os.environ.get("ABYSS_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()

    for candidate in _get_candidates():
        try:
            has_data = (
                (candidate / "master" / "abyss_all.tsv").exists()
                or (candidate / "master" / "abyss_all.tsv.gz").exists()
            )
            if has_data and os.access(candidate, os.W_OK):
                return candidate
        except (OSError, PermissionError):
            continue

    return Path.home() / ".abyss" / "data"


def _installed_data_version(target: Path) -> str:
    """Installed data version: DATA_VERSION file first, then the manifest."""
    vf = target / "DATA_VERSION"
    if vf.exists():
        return vf.read_text().strip() or "unknown"
    manifest = read_manifest(target)
    return manifest.get("version") or manifest.get("data_version") or "unknown"


def cmd_init(argv):
    """Handle the `abyss init` subcommand."""
    output: Optional[str] = None
    version: Optional[str] = None
    force = False
    from_file: Optional[Path] = None
    quiet = False
    allow_unverified = "--allow-unverified" in argv

    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-o", "--output", "--path", "--data-dir"):
            output = argv[i + 1]
            i += 2
        elif a in ("-v", "--version"):
            version = argv[i + 1]
            i += 2
        elif a in ("-f", "--from-file"):
            from_file = Path(argv[i + 1]).expanduser()
            i += 2
        elif a in ("--force", "--allow-unverified"):
            if a == "--force":
                force = True
            i += 1
        elif a in ("-q", "--quiet"):
            quiet = True
            i += 1
        elif a in ("-h", "--help"):
            print("""Usage: abyss init [OPTIONS]

Download or refresh the ABYSS data bundle.

Where does it write?
  1. --output <path>
  2. $ABYSS_DATA_DIR
  3. Existing writable data location
  4. ~/.abyss/data (default for new installs)

Options:
  -o, --output PATH       Install to PATH (default: auto)
  -v, --version VERSION   Specific data version (default: latest); re-downloads
                          even when data is already installed
  -f, --from-file ZIP     Install from a local zip. The companion ZIP.sha256
                          must exist and match, otherwise the install is
                          refused.
  --force                 Overwrite without asking
  --allow-unverified      Proceed without checksum verification when the
                          checksum file is missing or cannot be downloaded
                          (checksum mismatch is always fatal)
  -q, --quiet             Suppress banner
""")
            return 0
        else:
            i += 1

    target = _resolve_init_target(output)

    if not quiet:
        print_banner(quiet=False)

    master_tsv = target / "master" / "abyss_all.tsv"
    master_gz = target / "master" / "abyss_all.tsv.gz"
    has_data = master_tsv.exists() or master_gz.exists()

    if has_data and not force and from_file is None and version is None:
        print(f"{C.GREEN}\u2713{C.RESET}  Data already installed at {target}",
              file=sys.stderr)
        print(f"    Installed version: {_installed_data_version(target)}",
              file=sys.stderr)
        print(
            f"    Use {C.CYAN}--force{C.RESET} to reinstall, "
            f"or {C.CYAN}-v <version>{C.RESET} to install a specific version.",
            file=sys.stderr,
        )
        print_footer(quiet, count_mode=True)
        return 0

    target.mkdir(parents=True, exist_ok=True)
    tmp_zip: Optional[Path] = None

    try:
        if from_file is not None:
            if not from_file.exists():
                log_error(f"Local zip not found: {from_file}")
                return 1
            zip_path = from_file
            print(f"{C.CYAN}\U0001F4E6{C.RESET}  Installing from local file: "
                  f"{zip_path}", file=sys.stderr)
            sidecar = Path(str(from_file) + ".sha256")
            if sidecar.exists():
                expected = sidecar.read_text().split()[0].strip()
                actual = _sha256(zip_path)
                if expected.lower() != actual.lower():
                    log_error("Checksum mismatch \u2014 file may be corrupted")
                    return 1
                print(f"{C.GREEN}\u2713{C.RESET}  Checksum verified",
                      file=sys.stderr)
            elif allow_unverified:
                log_warn(
                    f"No checksum sidecar ({sidecar.name}) \u2014 proceeding "
                    "without verification (--allow-unverified)"
                )
            else:
                log_error(f"No checksum sidecar ({sidecar.name}) \u2014 "
                          "refusing to install")
                print(
                    f"    Create it with: {C.CYAN}sha256sum {zip_path} > "
                    f"{sidecar}{C.RESET}",
                    file=sys.stderr,
                )
                print(
                    f"    Or re-run with {C.CYAN}--allow-unverified{C.RESET} "
                    "to install without verification.",
                    file=sys.stderr,
                )
                return 1
        else:
            zip_url, sha_url = _resolve_data_url(version)
            print(f"{C.CYAN}\U0001F4E5{C.RESET}  Downloading ABYSS data",
                  file=sys.stderr)
            print(f"    {C.DIM}URL:    {zip_url}{C.RESET}", file=sys.stderr)
            print(f"    {C.DIM}Target: {target}{C.RESET}", file=sys.stderr)
            print("", file=sys.stderr)

            tmp_dir = Path(tempfile.mkdtemp(prefix="abyss-init-"))
            zip_path = tmp_dir / DATA_ASSET_NAME

            try:
                _download_with_progress(zip_url, zip_path)
            except urllib.error.HTTPError as e:
                log_error(f"Download failed: HTTP {e.code}")
                if e.code == 404:
                    print("    The release or asset does not exist.",
                          file=sys.stderr)
                    print(f"    Check: https://github.com/{DATA_REPO}/releases",
                          file=sys.stderr)
                return 1
            except Exception as e:
                log_error(f"Download failed: {e}")
                return 1

            try:
                with urllib.request.urlopen(sha_url, timeout=30) as r:
                    expected = r.read().decode().split()[0].strip()
                actual = _sha256(zip_path)
                if expected.lower() != actual.lower():
                    log_error("Checksum mismatch \u2014 download may be corrupted")
                    return 1
                print(f"{C.GREEN}\u2713{C.RESET}  Checksum verified",
                      file=sys.stderr)
            except Exception:
                if allow_unverified:
                    log_warn("Checksum not available \u2014 proceeding "
                             "(--allow-unverified)")
                else:
                    log_error("Checksum file could not be downloaded \u2014 "
                              "aborting")
                    print(
                        f"    Re-run with {C.CYAN}--allow-unverified{C.RESET} "
                        f"to skip checksum verification.",
                        file=sys.stderr,
                    )
                    return 1

            tmp_zip = zip_path

        print(f"{C.CYAN}\U0001F4C2{C.RESET}  Extracting...", file=sys.stderr)
        with zipfile.ZipFile(zip_path, "r") as z:
            names = z.namelist()
            z.extractall(target)

        installed_version = _installed_data_version(target)

        if not master_tsv.exists() and not master_gz.exists():
            log_error("Zip extracted, but master/abyss_all.tsv is missing")
            return 1

        n_files = len([n for n in names if not n.endswith("/")])
        total_bytes = sum((target / n).stat().st_size
                          for n in names if (target / n).is_file())
        total_mb = total_bytes / 1_048_576

        print(
            f"{C.GREEN}\u2713{C.RESET}  Data installed \u2192 {target}\n"
            f"    Version: {installed_version}\n"
            f"    Files:   {n_files}\n"
            f"    Size:    {total_mb:.1f} MB",
            file=sys.stderr,
        )
        print_footer(quiet, count_mode=True)
        return 0

    except zipfile.BadZipFile:
        log_error("Downloaded file is not a valid zip")
        return 1
    except Exception as e:
        log_error(f"Unexpected error: {e}")
        return 1
    finally:
        if tmp_zip and tmp_zip.exists():
            try:
                tmp_zip.unlink()
                tmp_zip.parent.rmdir()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _cli_given_fields(argv):
    """Return the set of argparse dest names that were explicitly set on
    the command line.

    Used by `--config` loading to preserve the documented semantics that
    "any command-line flag overrides the corresponding config value".
    Handles long flags (--foo or --foo=bar), the short flags this CLI
    exposes (-f/--format, -o/--output, -q/--quiet, -c/--config, -h),
    and the negative-form flags (--not-*).
    """
    given = set()
    short_map = {
        "-f": "format", "-o": "output", "-q": "quiet",
        "-c": "config",
    }
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok.startswith("--"):
            name = tok[2:].split("=")[0].replace("-", "_")
            given.add(name)
        elif tok in short_map:
            given.add(short_map[tok])
        elif tok == "-h":
            given.add("help")
        i += 1
    return given


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]

    if argv and argv[0] in ("init", "setup"):
        sys.exit(cmd_init(argv[1:]))

    parser = argparse.ArgumentParser(
        description="ABYSS CLI — query A. baumannii genomes from your terminal.",
        epilog=HELP_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument("--config", "-c", help="JSON config file with query parameters.")
    parser.add_argument("--data-dir", default=None,
                        help="Path to ABYSS data directory (default: auto-detect)")
    parser.add_argument("--debug", action="store_true", help="Show row counts after each filter.")
    parser.add_argument("--lineage",
                        help="Pre-defined lineage shortcut (GC1, GC2, IC1-IC9, ST25, ST92, ST195, ST208, ST218)")
    parser.add_argument("--quiet", "-q", action="store_true",
                        help="Suppress banner and footer.")
    parser.add_argument("--examples", action="store_true",
                        help="Print example gallery and exit.")
    parser.add_argument("--about", action="store_true",
                        help="Print author and citation info and exit.")
    parser.add_argument("--list", metavar="FIELD",
                        help="List unique values for a field and exit. "
                             "Fields: ic, oxa, kl, ocl, st, oxford_st, combo, ksk, kso, "
                             "country, continent, region, source, host, super_group, year, "
                             "assembly_level, refseq_category.")
    parser.add_argument("--version", action="version", version=_version_str())

    grp_type = parser.add_argument_group("Typing filters")
    grp_type.add_argument("--st", help="MLST Pasteur sequence type (e.g., 2)")
    grp_type.add_argument("--oxford-st", help="MLST Oxford sequence type (e.g., 208)")
    grp_type.add_argument("--ic", help="International clone (IC1-IC9)")
    grp_type.add_argument("--kl", help="K-locus capsule (e.g., KL2, KL49)")
    grp_type.add_argument("--ocl", help="OC-locus (e.g., OCL1, OCL5)")
    grp_type.add_argument("--oxa", help="Intrinsic OXA variant (e.g., OXA-66, OXA-69); acquired carbapenemases such as OXA-23 are queried with --amr")
    grp_type.add_argument("--combo", help="Combined typing string ST-KL:OCL (e.g., ST1013-KL171:OCL4), exact match; comma = OR; see abyss --list combo")
    grp_type.add_argument("--ksk", help="Combined ST-KL pair (e.g., ST1013-KL171), exact match; comma = OR; see abyss --list ksk")
    grp_type.add_argument("--kso", help="Combined ST-OCL pair (e.g., ST1013-OCL4), exact match; comma = OR; see abyss --list kso")

    grp_meta = parser.add_argument_group("Epidemiological metadata")
    grp_meta.add_argument("--country", help="Country of origin")
    grp_meta.add_argument("--continent", help="Continent (Europe, Asia, Africa, ...)")
    grp_meta.add_argument("--region", help="Region or sub-country location")
    grp_meta.add_argument("--source", help="Isolation source (e.g., blood, urine)")
    grp_meta.add_argument("--host", help="Host species")
    grp_meta.add_argument("--year", help="Collection year or range (e.g., 2019, 2015-2023)")
    grp_meta.add_argument("--super-group", help="Super-group label (e.g., ICU, Environmental)")

    grp_gene = parser.add_argument_group("Gene content")
    grp_gene.add_argument("--amr", help="AMR gene(s), comma-separated")
    grp_gene.add_argument("--vfdb", help="Virulence gene(s), comma-separated")
    grp_gene.add_argument("--plasmid", help="Plasmid replicon(s), comma-separated")
    grp_gene.add_argument("--any", action="store_true",
                          help="Match ANY of the given genes (default: ALL)")
    grp_gene.add_argument("--crab", action="store_true",
                          help="Carbapenem-resistant: has any acquired carbapenemase "
                               "(OXA-23, OXA-24/40, OXA-58, NDM, KPC, etc.)")

    grp_qc = parser.add_argument_group("Quality filters")
    grp_qc.add_argument("--complete-only", action="store_true",
                        help="Only complete genomes (assembly_level == 'Complete Genome')")
    grp_qc.add_argument("--min-completeness", type=float,
                        help="Minimum CheckM completeness (genomes without CheckM are excluded)")
    grp_qc.add_argument("--max-contamination", type=float,
                        help="Maximum CheckM contamination (genomes without CheckM are excluded)")
    grp_qc.add_argument("--has-kl", action="store_true",
                        help="Only genomes with a Kaptive KL result")
    grp_qc.add_argument("--has-oxa", action="store_true",
                        help="Only genomes with an OXA variant called")
    grp_qc.add_argument("--has-sra", action="store_true",
                    help="Only genomes with retrievable SRA raw reads")

    grp_bool = parser.add_argument_group(
        "Boolean logic (comma = OR within a flag; --not-* excludes)",
        "Filters combine with AND. Commas in one filter mean OR "
        "(e.g., --ic IC1,IC2). --not-<field> drops genomes matching ANY "
        "listed value (e.g., --not-amr blaNDM,blaOXA-23).")
    for _bf in ("st", "oxford_st", "ic", "kl", "ocl", "oxa",
                "combo", "ksk", "kso",
                "country", "continent", "region", "source", "host", "year",
                "super_group", "amr", "vfdb", "plasmid"):
        grp_bool.add_argument(
            "--not-" + _bf.replace("_", "-"),
            dest="not_" + _bf, default=None,
            help="Exclude genomes whose --" + _bf.replace("_", "-") +
                 " matches any listed value (comma = OR)")
    grp_bool.add_argument("--not-crab", dest="not_crab", action="store_true",
                          help="Exclude genomes carrying any acquired carbapenemase")

    grp_out = parser.add_argument_group("Output options")
    grp_out.add_argument("--format", "-f", default="accession",
                         help="Output format(s), comma-separated: accession, tsv, csv, json, "
                              "sra, experiment, biosample, bioproject. Default: accession.")
    grp_out.add_argument("--output", "-o", default="stdout",
                         help="Output base path (extension added per format)")
    grp_out.add_argument("--count", action="store_true",
                         help="Only print the number of matching genomes")

    args = parser.parse_args(argv)

    # Load config file BEFORE format validation, lineage application, and
    # any other post-processing that depends on args fields the config
    # might set. (Previously the config was loaded AFTER `formats` was
    # computed, so `--config` with `"format": "sra"` was silently ignored.)
    if args.config:
        cp = Path(args.config)
        if not cp.exists():
            log_error(f"Config file {cp} not found.")
            sys.exit(1)
        with open(cp) as f:
            cfg = json.load(f)
        log_info(f"Loaded config from {cp}")
        _cli_given = _cli_given_fields(argv)
        for k, v in cfg.items():
            key = k.replace("-", "_")
            if key in _cli_given:
                # CLI explicitly set this field — CLI overrides config
                log_info(f"CLI flag overrides config for '{k}'")
                continue
            if hasattr(args, key):
                setattr(args, key, v)
            elif k == "any" and v:
                args.any = True
            else:
                log_warn(f"Unknown config key '{k}'")

    # Short-circuit flags
    if args.examples:
        print_banner(quiet=args.quiet)
        print(EXAMPLES_GALLERY)
        print_footer(args.quiet, count_mode=True)
        sys.exit(0)
    if args.about:
        print_banner(quiet=args.quiet)
        print(ABOUT_TEXT)
        print_footer(args.quiet, count_mode=True)
        sys.exit(0)

    # Resolve data directory
    data_dir = find_data_dir(args.data_dir)
    if data_dir is None:
        log_error("ABYSS data not found.")
        print("    Searched:", file=sys.stderr)
        for c in _get_candidates(args.data_dir):
            print(f"      • {c}", file=sys.stderr)
        print("", file=sys.stderr)
        print("    Fix one of these ways:", file=sys.stderr)
        print(f"      {C.CYAN}abyss init{C.RESET}  "
              "(download the data bundle)", file=sys.stderr)
        print(f"      {C.CYAN}abyss --data-dir /path/to/data ...{C.RESET}  "
              "(use a custom location)", file=sys.stderr)
        print(f"      {C.CYAN}export ABYSS_DATA_DIR=/path/to/data{C.RESET}  "
              "(env var)", file=sys.stderr)
        sys.exit(1)

    # --list command
    if args.list:
        sys.exit(cmd_list(args.list, data_dir))

    # Validate formats
    formats = [f.strip().lower() for f in str(args.format).split(",") if f.strip()]
    for f in formats:
        if f not in VALID_FORMATS:
            log_error(f"Unknown format '{f}'. Valid: {', '.join(sorted(VALID_FORMATS))}")
            sys.exit(1)
    if not formats:
        formats = ["accession"]

    # Apply lineage signature
    if args.lineage:
        key = args.lineage.upper().strip()
        sig = LINEAGE_SIGNATURES.get(key)
        if sig is None:
            log_error(f"Unknown lineage '{args.lineage}'.")
            print(f"    Available: {', '.join(sorted(LINEAGE_SIGNATURES))}", file=sys.stderr)
            sys.exit(1)
        log_info(f"Applying lineage signature: {args.lineage}")
        if not args.ic and "ic" in sig:
            args.ic = sig["ic"]
        if not args.st and "st" in sig:
            args.st = sig["st"]
        if not args.oxford_st and "oxford_st" in sig:
            args.oxford_st = sig["oxford_st"]
        if not args.kl and "kl" in sig:
            args.kl = sig["kl"]

    # Bare invocation: help
    has_filter = any([
        args.st, args.oxford_st, args.ic, args.kl, args.ocl, args.oxa,
        args.combo, args.ksk, args.kso,
        args.country, args.continent, args.region, args.source, args.host,
        args.year, args.super_group,
        args.amr, args.vfdb, args.plasmid, args.crab,
        args.complete_only, args.min_completeness, args.max_contamination,
        args.has_kl, args.has_oxa, args.has_sra,
        any(getattr(args, "not_" + f) for f in (
            "st", "oxford_st", "ic", "kl", "ocl", "oxa",
            "combo", "ksk", "kso",
            "country", "continent", "region", "source", "host", "year", "super_group",
            "amr", "vfdb", "plasmid")),
        args.not_crab,
    ])
    if not has_filter and not args.count and args.output == "stdout":
        print_banner(quiet=args.quiet)
        print(parser.format_help())
        print(f"\n{C.YELLOW}💡  Add a filter, e.g.:{C.RESET}", file=sys.stderr)
        print(f"      {C.CYAN}abyss --ic IC2 --count{C.RESET}", file=sys.stderr)
        print(f"      {C.CYAN}abyss --crab --continent Europe --count{C.RESET}", file=sys.stderr)
        print(f"\n   {C.CYAN}abyss --examples{C.RESET} for a full gallery.\n", file=sys.stderr)
        sys.exit(0)

    # Banner
    if not args.quiet and _supports_color(sys.stderr):
        print_banner(quiet=False)

    # Load data
    log_loading("Loading ABYSS master table...")
    df = load_master(data_dir)
    debug_step("Initial load", df, args.debug)

    # Apply filters
    for _f in ("ic", "st", "oxford_st", "kl", "ocl", "oxa",
               "combo", "ksk", "kso",
               "country", "continent", "region", "source", "host", "year", "super_group"):
        _val = getattr(args, _f)
        if _val:
            df = apply_or(df, _f, _val, debug=args.debug)

    if args.crab:        df = filter_crab(df, data_dir, args.debug)
    if args.amr:         df = filter_amr(df, data_dir, args.amr, match_all=not args.any, debug=args.debug)
    if args.vfdb:        df = filter_vfdb(df, data_dir, args.vfdb, match_all=not args.any, debug=args.debug)
    if args.plasmid:     df = filter_plasmid(df, data_dir, args.plasmid, match_all=not args.any, debug=args.debug)

    if args.complete_only:      df = filter_complete(df, args.debug)
    if args.min_completeness:   df = filter_min_completeness(df, args.min_completeness, args.debug)
    if args.max_contamination:  df = filter_max_contamination(df, args.max_contamination, args.debug)
    if args.has_kl:             df = filter_has_kl(df, args.debug)
    if args.has_oxa:            df = filter_has_oxa(df, args.debug)
    if args.has_sra:            df = filter_has_sra(df, args.debug)

    # Boolean NOT (applied last: positive matches, minus exclusions)
    for _f in ("ic", "st", "oxford_st", "kl", "ocl", "oxa",
               "combo", "ksk", "kso",
               "country", "continent", "region", "source", "host", "year", "super_group",
               "amr", "vfdb", "plasmid"):
        _val = getattr(args, "not_" + _f, None)
        if _val:
            df = apply_not(df, _f, _val, data_dir, debug=args.debug)
    if args.not_crab:
        df = apply_not(df, "crab", "", data_dir, debug=args.debug)

    # Count mode
    if args.count:
        print(f"{len(df):,}", flush=True)
        print_footer(args.quiet, count_mode=True)
        sys.exit(0)

    if len(df) == 0:
        log_zero()
        print_footer(args.quiet, count_mode=True)
        sys.exit(0)

    log_found(len(df))

    # Write output
    if args.output == "stdout" and len(formats) > 1:
        log_error("Please specify --output (-o) when requesting multiple formats.")
        sys.exit(1)

    if args.output == "stdout":
        print(serialize(df, formats[0]))
        if not args.quiet:
            print(f"{C.GRAY}    (streamed {len(df):,} rows to stdout · {formats[0]}){C.RESET}",
                  file=sys.stderr)
    else:
        paths = resolve_output_paths(args.output, formats)
        for fmt, path in paths.items():
            content = serialize(df, fmt)
            if fmt in SRA_FORMATS and not content.strip():
                log_warn(f"Skipping '{path}' — 0 {fmt} accessions in the selected rows")
                continue
            count = len(content.strip().split("\n")) if fmt in SRA_FORMATS else len(df)
            path.write_text(content)
            log_write(path, count, fmt)

    print_footer(args.quiet, count_mode=False)


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(0)
    except KeyboardInterrupt:
        print(f"\n{C.YELLOW}⚠️   Interrupted.{C.RESET}", file=sys.stderr)
        sys.exit(130)
