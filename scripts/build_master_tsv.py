#!/usr/bin/env python3
"""
build_master_tsv.py — ABYSS master table builder (v2).

Two-fold data architecture (ARGUS data-release model):

  1. THIS BUILDER — merges ONLY core typing + metadata into the master:
       MLST   (ST Pasteur/Oxford, IC, OXA-51 variant, profiles)
     + Kaptive (KL/OCL locus, name, confidence, coverage, identity)
     + abyss_metadata (country/region/continent/super-group, source, host,
       strain, year, platform, assembly QC, BioSample/Project, provenance)

  2. GENE ANNOTATIONS — amr / vfdb / plasmid tables are NOT merged in.
     They stay standalone under data/modules/ and are joined by accession
     at query time. abyss_cli.py reads them directly from the module files.

v2 changes vs the builder used for the 59,166-row build:
  • combo/ksk/kso fixed: full locus strings with prefixes
    ("ST2-KL3:OCL1"); placeholders "ST?"/"KL?"/"OCL?" only for missing parts.
  • New columns for Geography-page parity: super_group, strain, region,
    country_raw, source_raw, assembly_level, seq_rel_date, submitter,
    refseq_category.
  • Dropped 6 columns: amr_genes, amr_count, vfdb_genes, vfdb_count,
    plasmid_genes, plasmid_count (now standalone modules).

v3 changes (data release v1.1.0):
  • Added sra_run and sra_experiment columns from abyss_metadata.tsv.
    Schema extended 44 → 46 columns. Additive only — CLIs read by
    column name, no index changes. Enables --has-sra and --format sra
    for downstream fastq-dl / SRA Toolkit pipelines.
  • Kaptive confidence: trailing "?" stripped ("Trusted?" → "Trusted").
  • Ragged-row detection on EVERY input file — silently shifted fields are
    the #1 way a surveillance table lies.
  • Writes data/master/abyss_manifest.json AND prints the master sha256 —
    these feed the argus-data GitHub releases (abyss init downloads from
    https://github.com/bbeckley-hub/argus-data/releases).

Reads:  data/mlst/mlst_all.tsv
        data/capsule/kaptive_all.tsv   (auto-fallback: capsule_all.tsv, legacy)
        data/metadata/abyss_metadata.tsv
Writes: data/master/abyss_all.tsv
        data/master/abyss_manifest.json

Run from the repo root:   python3 scripts/build_master_tsv.py
"""

import argparse
import csv
import gzip
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

# ═══════════════════════════════════════════════════════════════════════════
# MASTER SCHEMA — 46 columns
# ═══════════════════════════════════════════════════════════════════════════
MASTER_COLUMNS = [
    # identity + sequencing IDs
    "accession", "biosample", "bioproject", "sra_run", "sra_experiment",
    # MLST typing
    "mlst_st", "mlst_ic", "oxa_variant", "mlst_st_oxford",
    "pasteur_profile", "oxford_profile",
    # capsule (Kaptive)
    "kl_locus", "kl_name", "kl_confidence", "kl_coverage", "kl_identity",
    "ocl_locus", "ocl_name", "ocl_confidence", "ocl_coverage", "ocl_identity",
    # combos
    "combo", "ksk", "kso", "typing_coverage",
    # geography & epidemiology
    "country", "country_raw", "region", "continent", "super_group",
    "source", "source_raw", "host", "strain", "year",
    # platform & assembly quality
    "platform", "assembly_level", "genome_length", "contigs", "contig_n50",
    "gc_content", "checkm_completeness", "checkm_contamination",
    # provenance
    "seq_rel_date", "submitter", "refseq_category",
]

# ── column aliases, first match with a non-empty value wins ──
MLST_ALIASES = {
    "accession":       ["accession", "Accession", "assembly_accession"],
    "st":              ["ST_pasteur", "Pasteur_ST", "pasteur_st", "st"],
    "st_oxford":       ["ST_oxford", "Oxford_ST", "oxford_st"],
    "ic":              ["IC", "ic"],
    "oxa":             ["OXA_variant", "OXA51_variant", "oxa_variant",
                        "OXA-51_variant", "oxa51_variant"],
    "pasteur_profile": ["Pasteur_allele", "Pasteur_profile", "pasteur_profile",
                        "ST_pasteur_profile", "profile_pasteur"],
    "oxford_profile":  ["Oxford_allele", "Oxford_profile", "oxford_profile",
                        "ST_oxford_profile", "profile_oxford"],
}

KAPTIVE_ALIASES = {
    "accession":       ["accession", "Accession", "assembly_accession"],
    "kl_locus":        ["KL_locus", "KL_type"],
    "kl_name":         ["KL_name", "KL_type_name"],
    "kl_confidence":   ["KL_confidence"],
    "kl_coverage":     ["KL_coverage"],
    "kl_identity":     ["KL_identity"],
    "ocl_locus":       ["OCL_locus", "OCL_type"],
    "ocl_name":        ["OCL_name", "OCL_type_name"],
    "ocl_confidence":  ["OCL_confidence"],
    "ocl_coverage":    ["OCL_coverage"],
    "ocl_identity":    ["OCL_identity"],
}

META_ALIASES = {
    "accession":      ["accession", "Accession"],
    "country":        ["country"],
    "country_raw":    ["country_raw"],
    "region":         ["region"],
    "source":         ["source"],
    "source_raw":     ["source_raw"],
    "host":           ["host"],
    "strain":         ["strain"],
    "year":           ["year"],
    "biosample":      ["biosample"],
    "bioproject":     ["bioproject"],
    "sra_run":        ["sra_run", "SRA_run", "sra"],
    "sra_experiment": ["sra_experiment", "SRA_experiment"],
    "assembly_level": ["assembly_level"],
    "seq_rel_date":   ["seq_rel_date"],
    "submitter":      ["submitter"],
    "refseq_category": ["refseq_category"],
    "total_length":   ["total_length", "genome_length", "total_len", "length"],
    "contigs":        ["contigs", "contig_count"],
    "contig_n50":     ["contig_n50", "n50"],
    "gc_percent":     ["gc_percent", "gc", "gc_content", "gc_pct"],
    "checkm_completeness":  ["checkm_completeness", "checkm_comp"],
    "checkm_contamination": ["checkm_contamination", "checkm_contam"],
    "sequencing_tech": ["sequencing_tech", "platform"],
}

# ═══════════════════════════════════════════════════════════════════════════
# CLEANING / MAPPING TABLES — must stay byte-identical with the web
# generators (generate_mlst.py, generate_capsule.py, generate_geography.py)
# and with abyss_cli.py. When in doubt, copy from generate_*.py.
# ═══════════════════════════════════════════════════════════════════════════
NA_VALUES = frozenset({
    "", "—", "-", "?", "NA", "ND", "N/A", "NONE", "NAN", "NULL",
    "NOT ASSIGNED", "NOT DETERMINED", "NOT COLLECTED", "NOT PROVIDED",
    "NOT APPLICABLE", "UNKNOWN", "MISSING",
})

CONTINENT = {
    "Algeria":"Africa","Angola":"Africa","Benin":"Africa","Botswana":"Africa",
    "Burkina Faso":"Africa","Burundi":"Africa","Cameroon":"Africa",
    "Cape Verde":"Africa","Central African Republic":"Africa","Chad":"Africa",
    "Comoros":"Africa","Congo":"Africa","DR Congo":"Africa",
    "Democratic Republic of the Congo":"Africa","Djibouti":"Africa",
    "Egypt":"Africa","Equatorial Guinea":"Africa","Eritrea":"Africa",
    "Eswatini":"Africa","Ethiopia":"Africa","Gabon":"Africa","Gambia":"Africa",
    "Ghana":"Africa","Guinea":"Africa","Guinea-Bissau":"Africa",
    "Ivory Coast":"Africa","Côte d'Ivoire":"Africa","Kenya":"Africa",
    "Lesotho":"Africa","Liberia":"Africa","Libya":"Africa","Madagascar":"Africa",
    "Malawi":"Africa","Mali":"Africa","Mauritania":"Africa","Mauritius":"Africa",
    "Morocco":"Africa","Mozambique":"Africa","Namibia":"Africa","Niger":"Africa",
    "Nigeria":"Africa","Rwanda":"Africa","Senegal":"Africa","Seychelles":"Africa",
    "Sierra Leone":"Africa","Somalia":"Africa","South Africa":"Africa",
    "South Sudan":"Africa","Sudan":"Africa","Tanzania":"Africa","Togo":"Africa",
    "Tunisia":"Africa","Uganda":"Africa","Zambia":"Africa","Zimbabwe":"Africa",
    "Afghanistan":"Asia","Armenia":"Asia","Azerbaijan":"Asia","Bahrain":"Asia",
    "Bangladesh":"Asia","Bhutan":"Asia","Brunei":"Asia","Cambodia":"Asia",
    "China":"Asia","Cyprus":"Asia","Georgia":"Asia","Hong Kong":"Asia",
    "India":"Asia","Indonesia":"Asia","Iran":"Asia"," Iraq":"Asia",
    "Israel":"Asia","Japan":"Asia","Jordan":"Asia","Kazakhstan":"Asia",
    "Kuwait":"Asia","Kyrgyzstan":"Asia","Laos":"Asia","Lebanon":"Asia",
    "Macau":"Asia","Malaysia":"Asia","Maldives":"Asia","Mongolia":"Asia",
    "Myanmar":"Asia","Nepal":"Asia","North Korea":"Asia","Oman":"Asia",
    "Pakistan":"Asia","Palestine":"Asia","Philippines":"Asia","Qatar":"Asia",
    "Saudi Arabia":"Asia","Singapore":"Asia","South Korea":"Asia",
    "Sri Lanka":"Asia","Syria":"Asia","Taiwan":"Asia","Tajikistan":"Asia",
    "Thailand":"Asia","Timor-Leste":"Asia","Turkey":"Asia","Turkmenistan":"Asia",
    "United Arab Emirates":"Asia","Uzbekistan":"Asia","Vietnam":"Asia",
    "Yemen":"Asia",
    "Albania":"Europe","Andorra":"Europe","Austria":"Europe","Belarus":"Europe",
    "Belgium":"Europe","Bosnia and Herzegovina":"Europe","Bulgaria":"Europe",
    "Croatia":"Europe","Czechia":"Europe","Denmark":"Europe","Estonia":"Europe",
    "Finland":"Europe","France":"Europe","Germany":"Europe","Greece":"Europe",
    "Hungary":"Europe","Iceland":"Europe","Ireland":"Europe","Italy":"Europe",
    "Kosovo":"Europe","Latvia":"Europe","Liechtenstein":"Europe",
    "Lithuania":"Europe","Luxembourg":"Europe","Malta":"Europe","Moldova":"Europe",
    "Monaco":"Europe","Montenegro":"Europe","Netherlands":"Europe",
    "North Macedonia":"Europe","Norway":"Europe","Poland":"Europe",
    "Portugal":"Europe","Romania":"Europe","Russia":"Europe","San Marino":"Europe",
    "Serbia":"Europe","Slovakia":"Europe","Slovenia":"Europe","Spain":"Europe",
    "Sweden":"Europe","Switzerland":"Europe","Ukraine":"Europe",
    "United Kingdom":"Europe","Vatican City":"Europe",
    "Antigua and Barbuda":"North America","Bahamas":"North America",
    "Barbados":"North America","Belize":"North America","Canada":"North America",
    "Costa Rica":"North America","Cuba":"North America","Dominica":"North America",
    "Dominican Republic":"North America","El Salvador":"North America",
    "Grenada":"North America","Guatemala":"North America","Haiti":"North America",
    "Honduras":"North America","Jamaica":"North America","Mexico":"North America",
    "Nicaragua":"North America","Panama":"North America",
    "Puerto Rico":"North America","Saint Kitts and Nevis":"North America",
    "Saint Lucia":"North America","Trinidad and Tobago":"North America",
    "United States":"North America",
    "Argentina":"South America","Bolivia":"South America","Brazil":"South America",
    "Chile":"South America","Colombia":"South America","Ecuador":"South America",
    "Guyana":"South America","Paraguay":"South America","Peru":"South America",
    "Suriname":"South America","Uruguay":"South America","Venezuela":"South America",
    "Australia":"Oceania","Fiji":"Oceania","Kiribati":"Oceania",
    "Marshall Islands":"Oceania","Micronesia":"Oceania","Nauru":"Oceania",
    "New Zealand":"Oceania","Palau":"Oceania","Papua New Guinea":"Oceania",
    "Samoa":"Oceania","Solomon Islands":"Oceania","Tonga":"Oceania",
    "Tuvalu":"Oceania","Vanuatu":"Oceania",
}

SUPER_GROUPS = {
    "respiratory":            "Clinical · ICU",
    "blood":                  "Clinical · ICU",
    "catheter/device":        "Clinical · ICU",
    "healthcare setting":     "Clinical · ICU",
    "skin/wound":             "Clinical · other",
    "urinary":                "Clinical · other",
    "gastrointestinal":       "Clinical · other",
    "clinical (unspecified)": "Clinical · other",
    "tissue (unspecified)":   "Clinical · other",
    "bodily fluid":           "Clinical · other",
    "nasal/screening":        "Clinical · other",
    "oral":                   "Clinical · other",
    "bone/joint":             "Clinical · other",
    "csf":                    "Clinical · other",
    "aspirate":               "Clinical · other",
    "ot":                     "Clinical · other",
    "operating theatre":      "Clinical · other",
    "surveillance":           "Surveillance",
    "environmental":          "Environmental",
    "food":                   "Food",
    "animal/livestock":       "Animal",
    "culture/lab":            "Lab",
}

PLATFORM_TOKENS = [
    ("ILLUMINA",         "Illumina"),
    ("OXFORD_NANOPORE",  "Oxford Nanopore"),
    ("NANOPORE",         "Oxford Nanopore"),
    ("PACBIO_SMRT",      "PacBio"),
    ("PACBIO",           "PacBio"),
    ("ION_TORRENT",      "Ion Torrent"),
    ("ABI_SOLID",        "SOLiD"),
    ("BGISEQ",           "BGI"),
    ("DNBSEQ",           "BGI"),
    ("CAPILLARY",        "Capillary"),
    ("LS454",            "454"),
    ("COMPLETE_GENOMICS","Complete Genomics"),
    ("ELEMENT",          "Element AVITI"),
]


# ═══════════════════════════════════════════════════════════════════════════
# CLEANING
# ═══════════════════════════════════════════════════════════════════════════
def _typed(raw):
    """Strip junk FIRST (Kaptive emits 'None-', 'KL3?-', 'IC2?'), then NA-guard."""
    s = str(raw or "").strip().rstrip("-?").strip()
    if not s or s.upper() in NA_VALUES:
        return None
    return s


def clean_st(raw):
    s = _typed(raw)
    if s is None:
        return ""
    m = re.match(r"^ST\s*(\d+)$", s, re.I)
    if m:
        return f"ST{m.group(1)}"
    if re.match(r"^\d+$", s):
        return f"ST{s}"
    return s


def clean_ic(raw):
    """'IC2?' → 'IC2'; bare digits → empty (NOIC is a CLI concept, not a value)."""
    s = str(raw or "").strip().upper().rstrip("?-").strip()
    if not s or s in NA_VALUES or s == "NOIC":
        return ""
    m = re.match(r"^IC\s*(\d+)$", s)
    return f"IC{m.group(1)}" if m else ""


def clean_kl(raw):
    s = _typed(raw)
    if s is None or s.upper() == "KL":
        return ""
    return s


def clean_ocl(raw):
    s = _typed(raw)
    if s is None or s.upper() == "OCL":
        return ""
    return s


def clean_str(raw):
    s = str(raw or "").strip()
    if not s or s.upper() in NA_VALUES:
        return ""
    return s


def clean_conf(raw):
    """Confidence: strip trailing '?' ('Trusted?' → 'Trusted')."""
    s = clean_str(raw)
    return s.rstrip("?").strip()


def clean_num(raw):
    s = str(raw or "").strip().rstrip("%").strip()
    if not s or s.upper() in NA_VALUES:
        return ""
    return s


def norm_platform(raw):
    """'ILLUMINA' → 'Illumina'; unknown values pass through; missing → ''."""
    v = clean_str(raw)
    if not v:
        return ""
    u = v.upper()
    for token, label in PLATFORM_TOKENS:
        if token in u:
            return label
    return v


def normalize_acc(raw):
    """Strip file suffixes and isolate the GCA/GCF accession part."""
    s = str(raw or "").strip()
    for ext in (".fna", ".fasta", ".fa", ".gz"):
        if s.endswith(ext):
            s = s[: -len(ext)]
    m = re.match(r"^(GC[AF]_\d+\.\d+)", s)
    return m.group(1) if m else s


def combo_full(st_seg, kl_seg, ocl_seg):
    return f"ST{st_seg or '?'}-{kl_seg or 'KL?'}:{ocl_seg or 'OCL?'}"


def ksk_of(st_seg, kl_seg):
    return f"ST{st_seg}-{kl_seg}" if st_seg and kl_seg else ""


def kso_of(st_seg, ocl_seg):
    return f"ST{st_seg}-{ocl_seg}" if st_seg and ocl_seg else ""


# ═══════════════════════════════════════════════════════════════════════════
# TSV READERS
# ═══════════════════════════════════════════════════════════════════════════
def _resolve_path(p):
    """Return p if it exists, else p + '.gz' if that exists, else None.
    Prefers uncompressed when both exist."""
    p = Path(p)
    if p.exists():
        return p
    gz = p.with_suffix(p.suffix + ".gz")
    if gz.exists():
        return gz
    return None


def read_tsv_rows(path):
    """Read a TSV or .tsv.gz. Returns (rows as dicts, header list, ragged as
    [(lineno, n_fields, expected)]). Ragged rows are SKIPPED and reported —
    a short row shifts every later field left by one, which corrupts data
    without any error."""
    resolved = _resolve_path(path)
    if resolved is None:
        return [], [], []
    if str(resolved).endswith(".gz"):
        f_ctx = gzip.open(resolved, "rt", encoding="utf-8", newline="")
    else:
        f_ctx = open(resolved, newline="", encoding="utf-8")
    with f_ctx as f:
        reader = csv.reader(f, delimiter="\t")
        try:
            header = next(reader)
        except StopIteration:
            return [], [], []
        header = [h.replace("\ufeff", "").strip() for h in header]
        ncol = len(header)
        rows, ragged = [], []
        for lineno, raw in enumerate(reader, start=2):
            if not raw or all(v.strip() == "" for v in raw):
                continue
            if len(raw) != ncol:
                ragged.append((lineno, len(raw), ncol))
                continue
            rows.append(dict(zip(header, raw)))
        return rows, header, ragged


def build_lookup(header):
    return {h.strip().lower(): h for h in header}


def getf(row, lut, *aliases):
    for a in aliases:
        key = lut.get(a.lower())
        if key is not None:
            v = (row.get(key) or "").strip()
            if v:
                return v
    return ""


def resolve_aliases(alias_map, header):
    """Which alias actually exists in this file's header; None if unresolved."""
    lut = build_lookup(header)
    resolved = {}
    for canon, alts in alias_map.items():
        resolved[canon] = next((a for a in alts if a.lower() in lut), None)
    return resolved


def _cells(row, lut, res, canon, cleaner):
    """clean field canon via its resolved alias (or '' if unresolved)."""
    a = res[canon]
    return cleaner(getf(row, lut, *(a and [a] or [])))


# ═══════════════════════════════════════════════════════════════════════════
# LOADERS
# ═══════════════════════════════════════════════════════════════════════════
def load_mlst(path):
    rows, header, ragged = read_tsv_rows(path)
    res = resolve_aliases(MLST_ALIASES, header)
    lut = build_lookup(header)
    missing = [c for c, a in res.items() if a is None]
    if missing:
        print(f"   ⚠️  mlst_all.tsv: columns not found (left empty): {', '.join(missing)}")
    out, dups = {}, Counter()
    for r in rows:
        acc = normalize_acc(_cells(r, lut, res, "accession", clean_str))
        if not acc:
            continue
        if acc in out:
            dups[acc] += 1
            continue
        out[acc] = {
            "st":   clean_st(_cells(r, lut, res, "st", clean_str)),
            "st_oxford":   clean_st(_cells(r, lut, res, "st_oxford", clean_str)),
            "ic":   clean_ic(_cells(r, lut, res, "ic", clean_str)),
            "oxa":  clean_str(_cells(r, lut, res, "oxa", clean_str)),
            "pasteur_profile": clean_str(_cells(r, lut, res, "pasteur_profile", clean_str)),
            "oxford_profile":  clean_str(_cells(r, lut, res, "oxford_profile", clean_str)),
        }
    return out, dups, ragged, len(rows)


def load_kaptive(path):
    rows, header, ragged = read_tsv_rows(path)
    res = resolve_aliases(KAPTIVE_ALIASES, header)
    lut = build_lookup(header)
    missing = [c for c, a in res.items() if a is None]
    if missing:
        print(f"   ⚠️  {path.name}: columns not found (left empty): {', '.join(missing)}")
    out, dups = {}, Counter()
    for r in rows:
        acc = normalize_acc(_cells(r, lut, res, "accession", clean_str))
        if not acc:
            continue
        if acc in out:
            dups[acc] += 1
            continue
        out[acc] = {
            "kl_locus":  clean_kl(_cells(r, lut, res, "kl_locus", clean_str)),
            "kl_name":   clean_str(_cells(r, lut, res, "kl_name", clean_str)),
            "kl_confidence": clean_conf(_cells(r, lut, res, "kl_confidence", clean_str)),
            "kl_coverage":   clean_num(_cells(r, lut, res, "kl_coverage", clean_str)),
            "kl_identity":   clean_num(_cells(r, lut, res, "kl_identity", clean_str)),
            "ocl_locus": clean_ocl(_cells(r, lut, res, "ocl_locus", clean_str)),
            "ocl_name":  clean_str(_cells(r, lut, res, "ocl_name", clean_str)),
            "ocl_confidence": clean_conf(_cells(r, lut, res, "ocl_confidence", clean_str)),
            "ocl_coverage":   clean_num(_cells(r, lut, res, "ocl_coverage", clean_str)),
            "ocl_identity":   clean_num(_cells(r, lut, res, "ocl_identity", clean_str)),
        }
    return out, dups, ragged, len(rows)


def load_metadata(path):
    rows, header, ragged = read_tsv_rows(path)
    res = resolve_aliases(META_ALIASES, header)
    lut = build_lookup(header)
    missing = [c for c, a in res.items() if a is None]
    if missing:
        print(f"   ⚠️  abyss_metadata.tsv: columns not found (left empty): {', '.join(missing)}")
    out, dups = {}, Counter()
    for r in rows:
        acc = normalize_acc(_cells(r, lut, res, "accession", clean_str))
        if not acc:
            continue
        if acc in out:
            dups[acc] += 1
            continue
        out[acc] = {canon: _cells(r, lut, res, canon, clean_str)
                    for canon in META_ALIASES if canon != "accession"}
    return out, dups, ragged, len(rows)


# ═══════════════════════════════════════════════════════════════════════════
# MERGE + REPORT
# ═══════════════════════════════════════════════════════════════════════════
def merge(mlst, kaptive, meta):
    all_accs = sorted(set(mlst) | set(kaptive) | set(meta))
    rows = []
    for acc in all_accs:
        m, k, d = mlst.get(acc, {}), kaptive.get(acc, {}), meta.get(acc, {})

        st   = m.get("st", "")
        ic   = m.get("ic", "")
        kl   = k.get("kl_locus", "")
        ocl  = k.get("ocl_locus", "")
        st_seg = st[2:] if st.startswith("ST") else st
        n = sum(bool(v) for v in (st, ic, kl, ocl))

        row = {c: "" for c in MASTER_COLUMNS}
        row.update({
            "accession": acc,
            "biosample": d.get("biosample", ""),
            "bioproject": d.get("bioproject", ""),
            "sra_run": d.get("sra_run", ""),
            "sra_experiment": d.get("sra_experiment", ""),
            "mlst_st": st,
            "mlst_ic": ic,
            "oxa_variant": m.get("oxa", ""),
            "mlst_st_oxford": m.get("st_oxford", ""),
            "pasteur_profile": m.get("pasteur_profile", ""),
            "oxford_profile": m.get("oxford_profile", ""),
            "kl_locus": kl,
            "kl_name": k.get("kl_name", ""),
            "kl_confidence": k.get("kl_confidence", ""),
            "kl_coverage": k.get("kl_coverage", ""),
            "kl_identity": k.get("kl_identity", ""),
            "ocl_locus": ocl,
            "ocl_name": k.get("ocl_name", ""),
            "ocl_confidence": k.get("ocl_confidence", ""),
            "ocl_coverage": k.get("ocl_coverage", ""),
            "ocl_identity": k.get("ocl_identity", ""),
            "combo": combo_full(st_seg, kl, ocl),
            "ksk": ksk_of(st_seg, kl),
            "kso": kso_of(st_seg, ocl),
            "typing_coverage": f"{n}/4",
            "country": d.get("country", ""),
            "country_raw": d.get("country_raw", ""),
            "region": d.get("region", ""),
            "continent": (CONTINENT.get(d["country"], "Other")
                          if d.get("country") else ""),
            "super_group": (SUPER_GROUPS.get(d["source"].lower(), "Other")
                            if d.get("source") else ""),
            "source": d.get("source", ""),
            "source_raw": d.get("source_raw", ""),
            "host": d.get("host", ""),
            "strain": d.get("strain", ""),
            "year": d.get("year", ""),
            "platform": norm_platform(d.get("sequencing_tech", "")),
            "assembly_level": d.get("assembly_level", ""),
            "genome_length": d.get("total_length", ""),
            "contigs": d.get("contigs", ""),
            "contig_n50": d.get("contig_n50", ""),
            "gc_content": d.get("gc_percent", ""),
            "checkm_completeness": d.get("checkm_completeness", ""),
            "checkm_contamination": d.get("checkm_contamination", ""),
            "seq_rel_date": d.get("seq_rel_date", ""),
            "submitter": d.get("submitter", ""),
            "refseq_category": d.get("refseq_category", ""),
        })
        rows.append(row)
    return rows


def report(rows, mlst, kaptive, meta, mcount, kcount, dcount):
    total = len(rows)
    if not total:
        return
    cov_h   = Counter(r["typing_coverage"] for r in rows)
    super_c = Counter(r["super_group"] for r in rows)
    cont_c  = Counter(r["continent"] for r in rows)
    plat_c  = Counter(r["platform"] for r in rows)
    combo_ok = sum(1 for r in rows if "?" not in r["combo"])
    full4   = cov_h.get("4/4", 0)

    def pct(n):
        return f"{n / total * 100:.1f}%"

    print("\n" + "═" * 64)
    print("VALIDATION REPORT")
    print("═" * 64)
    print(f"   Input rows:           mlst={mcount:,}  kaptive={kcount:,}  metadata={dcount:,}")
    print(f"   Merged accessions:    {total:,} (union)")
    print(f"   Typed but no metadata:{sum(1 for r in rows if r['mlst_st'] and not r['genome_length']):,}")
    print(f"   Metadata but no ST:   {sum(1 for r in rows if r['genome_length'] and not r['mlst_st']):,}")
    print(f"   Fully typed (4/4):    {full4:,}  ({pct(full4)})")
    print(f"   Full combo (no '?'):  {combo_ok:,}  ({pct(combo_ok)})")
    print(f"   Typing coverage:      " +
          "  ".join(f"{k}={v:,}" for k, v in sorted(cov_h.items(), reverse=True)))
    print(f"   Country coverage:     {pct(sum(1 for r in rows if r['country']))}")
    print(f"   Continent coverage:   {pct(sum(1 for r in rows if r['continent'] and r['continent'] != 'Other'))}")
    print(f"   Source coverage:      {pct(sum(1 for r in rows if r['source']))}")
    print(f"   Platform coverage:    {pct(sum(1 for r in rows if r['platform']))}")
    sra_n = sum(1 for r in rows if r["sra_run"])
    print(f"   SRA coverage:         {pct(sra_n)} ({sra_n:,} genomes with SRA run IDs)")
    print(f"   CheckM coverage:      {pct(sum(1 for r in rows if r['checkm_completeness']))}")
    print("   Super-groups:         " +
          "  ".join(f"{k}={v:,}" for k, v in super_c.most_common(8)))
    print("   Continents:           " +
          "  ".join(f"{k}={v:,}" for k, v in cont_c.most_common()))
    print("   Platforms (top 8):    " +
          "  ".join(f"{k}={v:,}" for k, v in plat_c.most_common(8)))
    unknown_super = super_c.get("Other", 0)
    if unknown_super:
        samples = [r["source"] for r in rows if r["super_group"] == "Other"][:5]
        print(f"   ⚠️  {unknown_super:,} rows have a source outside SUPER_GROUPS "
              f"(→ 'Other'); first few: {samples}")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ═══════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════
def main():
    script_dir = Path(__file__).resolve().parent
    default_root = script_dir.parent if (script_dir.parent / "data").exists() \
        else Path(".")

    ap = argparse.ArgumentParser(description="Build the ABYSS master TSV (v2)")
    ap.add_argument("--data-root", default=str(default_root),
                    help="directory containing data/ (default: repo root)")
    ap.add_argument("--mlst", default=None,
                    help="default: <data-root>/data/mlst/mlst_all.tsv")
    ap.add_argument("--kaptive", default=None,
                    help="default: <data-root>/data/capsule/kaptive_all.tsv "
                         "(falls back to capsule_all.tsv)")
    ap.add_argument("--metadata", default=None,
                    help="default: <data-root>/data/metadata/abyss_metadata.tsv")
    ap.add_argument("--out", default=None,
                    help="default: <data-root>/data/master/abyss_all.tsv")
    args = ap.parse_args()

    root = Path(args.data_root)
    mlst_path = Path(args.mlst) if args.mlst else root / "data/mlst/mlst_all.tsv"
    meta_path = Path(args.metadata) if args.metadata else root / "data/metadata/abyss_metadata.tsv"
    if args.kaptive:
        kap_path = Path(args.kaptive)
    else:
        kap_path = root / "data/capsule/kaptive_all.tsv"
        if not kap_path.exists() and (root / "data/capsule/capsule_all.tsv").exists():
            kap_path = root / "data/capsule/capsule_all.tsv"
            print("⚠️  kaptive_all.tsv not found — using legacy capsule_all.tsv")
    # Output path is now .tsv.gz (matches pyproject.toml data-files)
    out_path = Path(args.out) if args.out else root / "data/master/abyss_all.tsv.gz"
    if args.out and not str(out_path).endswith(".gz"):
        out_path = Path(str(out_path) + ".gz")
    manifest_path = out_path.parent / "abyss_manifest.json"

    # Resolve input paths to actual on-disk file (.tsv or .tsv.gz)
    mlst_path = _resolve_path(mlst_path) or mlst_path
    kap_path  = _resolve_path(kap_path)  or kap_path
    meta_path = _resolve_path(meta_path) or meta_path

    print("═" * 64)
    print("ABYSS MASTER TABLE BUILDER (v2 — typing + metadata, no genes)")
    print("═" * 64)

    if not mlst_path.exists():
        sys.exit(f"❌ Required file missing: {mlst_path}")
    if not meta_path.exists():
        print("⚠️  metadata file missing — building typing-only master")

    print(f"📖 {mlst_path}")
    mlst, mdup, mrag, mcount = load_mlst(mlst_path)
    print(f"   {len(mlst):,} unique accessions ({mcount:,} rows)")
    if mdup:
        print(f"   ⚠️  {len(mdup)} duplicate MLST accessions ignored (kept first)")
    if mrag:
        print(f"   ⚠️  {len(mrag)} RAGGED MLST rows skipped, e.g. {mrag[:3]}")

    if kap_path.exists():
        print(f"📖 {kap_path}")
        kk, kdup, krag, kcount = load_kaptive(kap_path)
        print(f"   {len(kk):,} unique accessions ({kcount:,} rows)")
        if kdup:
            print(f"   ⚠️  {len(kdup)} duplicate capsule accessions ignored")
        if krag:
            print(f"   ⚠️  {len(krag)} RAGGED kaptive rows skipped, e.g. {krag[:3]}")
    else:
        print("⚠️  no capsule table found — KL/OCL columns stay empty")
        kk, kdup, krag, kcount = {}, Counter(), [], 0

    if meta_path.exists():
        print(f"📖 {meta_path}")
        dd, ddup, drag, dcount = load_metadata(meta_path)
        print(f"   {len(dd):,} unique accessions ({dcount:,} rows)")
        if ddup:
            print(f"   ⚠️  {len(ddup)} duplicate metadata accessions ignored")
        if drag:
            print(f"   ⚠️  {len(drag)} RAGGED metadata rows skipped, e.g. {drag[:3]}")
            bad = sorted({ln for ln, nf, exp in drag})
            print(f"      → fix these in the metadata pipeline; line numbers: "
                  f"{', '.join(map(str, bad[:10]))}"
                  + (f" … (+{len(bad) - 10} more)" if len(bad) > 10 else ""))
    else:
        print("⚠️  metadata missing")
        dd, ddup, drag, dcount = {}, Counter(), [], 0

    print("🔗 Merging…")
    rows = merge(mlst, kk, dd)
    if not rows:
        sys.exit("❌ No rows merged — nothing written")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_path, "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(MASTER_COLUMNS)
        for r in rows:
            w.writerow([r[c] for c in MASTER_COLUMNS])

    report(rows, mlst, kk, dd, mcount, kcount, dcount)

    digest = sha256_of(out_path)
    size_mb = out_path.stat().st_size / 1024 / 1024

    sra_n = sum(1 for r in rows if r["sra_run"])
    manifest = {
        "dataset": "abyss",
        "schema": "v2",
        "schema_revision": "2.1",  # + sra_run, sra_experiment (data v1.1.0)
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "rows": len(rows),
        "columns": len(MASTER_COLUMNS),
        "sra_rows": sra_n,
        "sra_coverage_pct": round(sra_n / len(rows) * 100, 1) if rows else 0.0,
        "sha256": digest,
        "source_files": {
            str(p): sha256_of(p) for p in (mlst_path, kap_path, meta_path)
            if p.exists()
        },
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n",
                             encoding="utf-8")

    print("\n✅ Written: " + str(out_path) +
          f"  ({size_mb:.1f} MB, {len(rows):,} rows × {len(MASTER_COLUMNS)} cols)")
    print(f"✅ Manifest: {manifest_path}")
    print(f"   sha256: {digest}")
    print(f"\nVerify column count:  head -n 1 {out_path} | awk -F'\\t' '{{print NF}}'   # expect {len(MASTER_COLUMNS)}")


if __name__ == "__main__":
    main()