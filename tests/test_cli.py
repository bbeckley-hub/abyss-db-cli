#!/usr/bin/env python3
"""
test_cli.py — comprehensive test suite for ABYSS-CLI v0.2.0.

Run against dev version (works from any directory):
    python tests/test_cli.py

Run against installed version:
    python tests/test_cli.py $(which abyss)

Exits non-zero if any assertion fails.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
_DEFAULT_CLI_SCRIPT = _REPO_ROOT / "abyss_cli.py"

if len(sys.argv) > 1:
    # Explicit CLI argument: `python test_cli.py $(which abyss)`
    CLI = sys.argv[1:]
elif shutil.which("abyss"):
    # Prefer the installed `abyss` console script — it lives in whatever
    # Python env has pandas, which sys.executable may not.
    CLI = [shutil.which("abyss")]
elif _DEFAULT_CLI_SCRIPT.exists():
    # Fall back to running abyss_cli.py with this interpreter
    # (requires pandas to be installed in sys.executable's env).
    CLI = [sys.executable, str(_DEFAULT_CLI_SCRIPT)]
else:
    sys.exit(
        f"Error: no `abyss` on PATH and abyss_cli.py not found at "
        f"{_DEFAULT_CLI_SCRIPT}\n"
        f"  Install the CLI:  pip install -e {_REPO_ROOT}\n"
        f"  Or pass an explicit CLI:  python {__file__} $(which abyss)"
    )

TMP = Path(tempfile.mkdtemp(prefix="abyss_test_"))
PASSED = 0
FAILED = 0
FAILURES = []
SNAPSHOT = {}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def run(args, timeout=180):
    """Run the CLI and return (stdout, stderr, returncode)."""
    try:
        r = subprocess.run(CLI + list(args), capture_output=True, text=True, timeout=timeout)
        return r.stdout, r.stderr, r.returncode
    except subprocess.TimeoutExpired:
        return "", "TIMEOUT", 124


def count(*args):
    """Return the count from a --count -q invocation, or None on failure."""
    out, _, _ = run(list(args) + ["--count", "-q"])
    try:
        return int(out.strip().split("\n")[0].replace(",", ""))
    except (ValueError, IndexError):
        return None


def check(desc, cond, detail=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
        print(f"  \u2713 {desc}")
    else:
        FAILED += 1
        FAILURES.append(f"{desc}  [{detail}]")
        print(f"  \u2717 {desc}  [{detail}]")


def eq(desc, a, b):
    check(desc, a == b, f"{a} != {b}")


def le(desc, a, b):
    check(desc, a is not None and b is not None and a <= b, f"{a} <= {b}?")


def gt(desc, a, n=0):
    check(desc, a is not None and a > n, f"{a} > {n}?")


def info(desc, value):
    print(f"  \u2139 {desc}: {value}")


def section(s):
    print(f"\n\u2501\u2501\u2501 {s} \u2501\u2501\u2501")


def file_lines(p):
    if not Path(p).exists():
        return 0
    txt = Path(p).read_text().rstrip("\n")
    return 0 if not txt else len(txt.split("\n"))


def file_prefixes(p, n=3):
    if not Path(p).exists():
        return set()
    return {ln[:n] for ln in Path(p).read_text().strip().split("\n") if ln}


# ---------------------------------------------------------------------------
# 1. Baseline
# ---------------------------------------------------------------------------
section("Baseline sanity")

out, err, _ = run(["--version"])
check("--version prints 0.2.0", "0.2.0" in (out + err))
check("--version prints data version 1.1.0", "1.1.0" in (out + err))
check("--version shows genome count", "59,166" in (out + err) or "59166" in (out + err))

out, err, _ = run([])
check("bare invocation prints help", "usage" in (out + err).lower())

out, err, rc = run(["--examples", "-q"])
check("--examples exits 0", rc == 0, f"rc={rc}")

out, err, rc = run(["--about", "-q"])
check("--about exits 0", rc == 0, f"rc={rc}")

out, err, rc = run(["--help"])
check("--help exits 0", rc == 0, f"rc={rc}")
check("--help mentions --crab", "--crab" in out)
check("--help mentions --list", "--list" in out)
check("--help mentions --has-sra", "--has-sra" in out)
check("--help mentions sra format", "sra" in out.lower())


# ---------------------------------------------------------------------------
# 2. Total genome count (landmark)
# ---------------------------------------------------------------------------
section("Total collection")

n_total = count()
SNAPSHOT["total_genomes"] = n_total
gt("Total genome count > 0", n_total, 0)
info("Total genomes", f"{n_total:,}")
if n_total and n_total != 59166:
    print(f"  \u2139 Note: total is {n_total:,}, not 59,166 (data may have grown)")


# ---------------------------------------------------------------------------
# 3. Determinism
# ---------------------------------------------------------------------------
section("Determinism (same query twice = same answer)")

for args in (
    ("--ic", "IC2"),
    ("--crab",),
    ("--kl", "KL2"),
    ("--continent", "Europe"),
    ("--lineage", "GC2", "--source", "blood"),
    ("--has-sra",),
    ("--ic", "IC2", "--has-sra"),
):
    a = count(*args)
    b = count(*args)
    eq(f"{' '.join(args)} deterministic", a, b)


# ---------------------------------------------------------------------------
# 4. Lineage shortcuts
# ---------------------------------------------------------------------------
section("Lineage shortcuts")

SHORTCUTS = [
    "GC1", "GC2",
    "IC1", "IC2", "IC3", "IC4", "IC5", "IC6", "IC7", "IC8", "IC9",
    "ST25", "ST92", "ST195", "ST208", "ST218",
]
shortcut_counts = {}
# Some shortcuts map to Oxford STs not present in the current data snapshot
# (ST25, ST92) — those legitimately return 0. Verify they resolve without
# error instead of demanding a positive count.
_SKIP_GT = {"ST25", "ST92"}
for lin in SHORTCUTS:
    n = count("--lineage", lin)
    shortcut_counts[lin] = n
    SNAPSHOT[f"lineage_{lin}"] = n
    if lin in _SKIP_GT:
        check(f"--lineage {lin} >= 0 (data-dependent)", n is not None and n >= 0, f"{n}")
    else:
        gt(f"--lineage {lin} > 0", n, 0)

eq("GC1 == IC1", shortcut_counts["GC1"], shortcut_counts["IC1"])
eq("GC2 == IC2", shortcut_counts["GC2"], shortcut_counts["IC2"])

out, err, rc = run(["--lineage", "NOTREAL", "--count", "-q"])
check("unknown --lineage rejected", rc != 0, f"rc={rc}")


# ---------------------------------------------------------------------------
# 5. Typing filters
# ---------------------------------------------------------------------------
section("Typing filters")

gt("--st 2 > 0", count("--st", "2"), 0)
gt("--oxford-st 208 > 0", count("--oxford-st", "208"), 0)
gt("--ic IC1 > 0", count("--ic", "IC1"), 0)
gt("--ic IC2 > 0", count("--ic", "IC2"), 0)
gt("--kl KL2 > 0", count("--kl", "KL2"), 0)
gt("--oxa OXA-66 > 0", count("--oxa", "OXA-66"), 0)
# OXA-23 is an acquired carbapenemase (in the AMR table as blaOXA-23).
# The --oxa flag queries the INTRINSIC oxa_variant column (OXA-51-like),
# so 0 is the correct answer. Query acquired carbapenemases via --amr.
eq("--oxa OXA-23 (acquired, not intrinsic) = 0", count("--oxa", "OXA-23"), 0)


# ---------------------------------------------------------------------------
# 6. Metadata filters
# ---------------------------------------------------------------------------
section("Metadata filters")

CONTINENTS = ["Africa", "Asia", "Europe", "North America", "Oceania", "South America"]
for cont in CONTINENTS:
    gt(f"--continent {cont} > 0", count("--continent", cont), 0)

gt("--country China > 0", count("--country", "China"), 0)
gt("--country Brazil > 0", count("--country", "Brazil"), 0)
gt("--source blood > 0", count("--source", "blood"), 0)
gt("--host Homo > 0", count("--host", "Homo"), 0)
gt("--year 2019 > 0", count("--year", "2019"), 0)
gt("--year 2015-2020 > 0", count("--year", "2015-2020"), 0)


# ---------------------------------------------------------------------------
# 7. Quality filters
# ---------------------------------------------------------------------------
section("Quality filters")

gt("--complete-only > 0", count("--complete-only"), 0)
gt("--has-kl > 0", count("--has-kl"), 0)
gt("--has-oxa > 0", count("--has-oxa"), 0)
gt("--min-completeness 95 > 0", count("--min-completeness", "95"), 0)
gt("--max-contamination 2 > 0", count("--max-contamination", "2"), 0)


# ---------------------------------------------------------------------------
# 7b. SRA filters (new in v0.2.0 / data v1.1.0)
# ---------------------------------------------------------------------------
section("SRA filters")

n_sra = count("--has-sra")
SNAPSHOT["has_sra"] = n_sra
eq("--has-sra = 28,796", n_sra, 28796)
gt("--has-sra > 0", n_sra, 0)
le("--has-sra <= total", n_sra, n_total)

n_ic2_sra = count("--ic", "IC2", "--has-sra")
SNAPSHOT["ic2_has_sra"] = n_ic2_sra
eq("--ic IC2 --has-sra = 16,345", n_ic2_sra, 16345)
le("--ic IC2 --has-sra <= --ic IC2", n_ic2_sra, count("--ic", "IC2"))

# --has-sra must be a subset of any other filter when combined
n_crab_sra = count("--crab", "--has-sra")
le("--crab --has-sra <= --has-sra", n_crab_sra, n_sra)
le("--crab --has-sra <= --crab", n_crab_sra, count("--crab"))

# --has-sra combined with a metadata filter
n_eu_sra = count("--has-sra", "--continent", "Europe")
le("--has-sra --continent Europe <= --has-sra", n_eu_sra, n_sra)
gt("--has-sra --continent Europe > 0", n_eu_sra, 0)

# Determinism on combined SRA filter
eq("--has-sra --continent Europe deterministic",
   count("--has-sra", "--continent", "Europe"),
   count("--has-sra", "--continent", "Europe"))


# ---------------------------------------------------------------------------
# 8. Gene filters
# ---------------------------------------------------------------------------
section("Gene filters")

n_crab = count("--crab")
SNAPSHOT["crab"] = n_crab
gt("--crab > 0", n_crab, 0)
check("--crab is smaller than total collection",
      n_crab is not None and n_total is not None and n_crab < n_total,
      f"crab={n_crab}, total={n_total}")

gt("--amr blaOXA-23 > 0", count("--amr", "blaOXA-23"), 0)
gt("--amr blaNDM > 0", count("--amr", "blaNDM"), 0)

n_oxa23_ndm_any = count("--amr", "blaOXA-23,blaNDM", "--any")
SNAPSHOT["amr_oxa23_ndm_any"] = n_oxa23_ndm_any
gt("--amr blaOXA-23,blaNDM (any) > 0", n_oxa23_ndm_any, 0)
check("--amr ... --any returns a subset, not the whole collection",
      n_oxa23_ndm_any is not None and n_total is not None
      and n_oxa23_ndm_any < n_total,
      f"any={n_oxa23_ndm_any}, total={n_total}")

n_oxa23_ndm_all = count("--amr", "blaOXA-23,blaNDM")
le("--amr ALL <= --amr ANY (same genes)",
   n_oxa23_ndm_all, n_oxa23_ndm_any)

n_oxa23_alone = count("--amr", "blaOXA-23")
le("--amr blaOXA-23 <= --crab", n_oxa23_alone, n_crab)

le("--crab --amr blaOXA-23 <= --crab",
   count("--crab", "--amr", "blaOXA-23"), n_crab)

gt("--vfdb ACICU > 0", count("--vfdb", "ACICU"), 0)
gt("--plasmid IncP1 > 0", count("--plasmid", "IncP1"), 0)


# ---------------------------------------------------------------------------
# 9. Subset invariants
# ---------------------------------------------------------------------------
section("Subset invariants (monotonicity)")

n_ic2 = count("--ic", "IC2")
le("--ic IC2 --crab <= --ic IC2", count("--ic", "IC2", "--crab"), n_ic2)
le("--ic IC2 --continent Europe <= --ic IC2",
   count("--ic", "IC2", "--continent", "Europe"), n_ic2)
le("--ic IC2 --source blood <= --ic IC2",
   count("--ic", "IC2", "--source", "blood"), n_ic2)
le("--ic IC2 --complete-only <= --ic IC2",
   count("--ic", "IC2", "--complete-only"), n_ic2)
le("--ic IC2 --has-sra <= --ic IC2",
   count("--ic", "IC2", "--has-sra"), n_ic2)

n_gc2 = count("--lineage", "GC2")
le("--lineage GC2 --source blood <= --lineage GC2",
   count("--lineage", "GC2", "--source", "blood"), n_gc2)

n_gc2_blood = count("--lineage", "GC2", "--source", "blood")
SNAPSHOT["gc2_blood"] = n_gc2_blood
info("--lineage GC2 --source blood", f"{n_gc2_blood:,}")

n_combined = count("--lineage", "GC2", "--source", "blood", "--crab", "--continent", "Europe")
le("GC2 blood crab Europe <= GC2 blood", n_combined, n_gc2_blood)


# ---------------------------------------------------------------------------
# 10. Empty result handling
# ---------------------------------------------------------------------------
section("Empty result handling")

eq("--st 99999 returns 0", count("--st", "99999"), 0)
eq("--ic IC999 returns 0", count("--ic", "IC999"), 0)
eq("--country Narnia returns 0", count("--country", "Narnia"), 0)

base = TMP / "empty_test"
for ext in (".tsv", ".txt", ".csv", ".json", "_biosamples.txt", "_bioprojects.txt",
            "_sra_runs.txt", "_sra_experiments.txt"):
    fp = Path(str(base) + ext)
    if fp.exists():
        fp.unlink()

run(["--st", "99999", "--format", "tsv,accession,biosample,bioproject,sra,experiment",
     "-o", str(base)])
check("empty result: no files created",
      not any(Path(str(base) + e).exists()
              for e in (".tsv", ".txt", "_biosamples.txt", "_bioprojects.txt",
                        "_sra_runs.txt", "_sra_experiments.txt")))


# ---------------------------------------------------------------------------
# 11. Format correctness
# ---------------------------------------------------------------------------
section("Format correctness")

TEST_ARGS = ["--ic", "IC2", "--continent", "Europe"]
n_test = count(*TEST_ARGS)
info(f"{' '.join(TEST_ARGS)}", f"{n_test:,} genomes")

if n_test and n_test > 0:
    # TSV
    base = TMP / "fmt_tsv"
    run(TEST_ARGS + ["--format", "tsv", "-o", str(base)])
    p = Path(str(base) + ".tsv")
    check("tsv file created", p.exists())
    if p.exists():
        eq("tsv lines = N + header", file_lines(p), n_test + 1)
        check("tsv has tab separator", "\t" in p.read_text()[:500])

    # CSV
    base = TMP / "fmt_csv"
    run(TEST_ARGS + ["--format", "csv", "-o", str(base)])
    p = Path(str(base) + ".csv")
    check("csv file created", p.exists())
    if p.exists():
        try:
            import csv as _csv
            with open(p, newline="", encoding="utf-8") as f:
                reader = _csv.reader(f)
                header = next(reader)
                n_csv_rows = sum(1 for _ in reader)
            check("csv header parsed", len(header) > 0)
            check("csv header contains accession",
                  any("accession" in c.lower() for c in header))
            eq("csv data rows = N", n_csv_rows, n_test)
        except Exception as e:
            check("csv parses", False, str(e))

    # JSON
    base = TMP / "fmt_json"
    run(TEST_ARGS + ["--format", "json", "-o", str(base)])
    p = Path(str(base) + ".json")
    check("json file created", p.exists())
    if p.exists():
        try:
            data = json.loads(p.read_text())
            eq("json is a list", isinstance(data, list), True)
            eq("json length = N", len(data), n_test)
        except Exception as e:
            check("json parses", False, str(e))

    # Accession
    base = TMP / "fmt_acc"
    run(TEST_ARGS + ["--format", "accession", "-o", str(base)])
    p = Path(str(base) + ".txt")
    check("accession file created", p.exists())
    if p.exists():
        eq("accession lines = N", file_lines(p), n_test)
        prefixes = file_prefixes(p)
        check("accession lines start GCA/GCF",
              all(pre in ("GCA", "GCF") for pre in prefixes),
              f"prefixes: {prefixes}")

    # BioSample
    base = TMP / "fmt_bio"
    run(TEST_ARGS + ["--format", "biosample", "-o", str(base)])
    p = Path(str(base) + "_biosamples.txt")
    if p.exists() and file_lines(p) > 0:
        prefixes = file_prefixes(p)
        check("biosample lines start SAM*",
              all(pre.startswith("SAM") for pre in prefixes),
              f"prefixes: {prefixes}")

    # BioProject
    base = TMP / "fmt_bp"
    run(TEST_ARGS + ["--format", "bioproject", "-o", str(base)])
    p = Path(str(base) + "_bioprojects.txt")
    if p.exists() and file_lines(p) > 0:
        prefixes = file_prefixes(p)
        check("bioproject lines start PRJ*",
              all(pre.startswith("PRJ") for pre in prefixes),
              f"prefixes: {prefixes}")


# ---------------------------------------------------------------------------
# 12. SRA format correctness (new in v0.2.0)
# ---------------------------------------------------------------------------
section("SRA format correctness")

# Use --ic IC2 as a known subset with SRA data (16,345 genomes have SRA)
SRA_ARGS = ["--ic", "IC2"]
n_ic2 = count(*SRA_ARGS)
n_sra_ic2 = count(*SRA_ARGS, "--has-sra")

# --format sra on IC2
base = TMP / "sra_only"
run(SRA_ARGS + ["--format", "sra", "-o", str(base)])
p = Path(str(base) + "_sra_runs.txt")
check("ic2 _sra_runs.txt created", p.exists())
if p.exists():
    n_sra_runs = file_lines(p)
    info("IC2 unique SRA runs", f"{n_sra_runs:,}")
    eq("ic2 unique SRA runs = 16,724", n_sra_runs, 16724)

    # No semicolons — split worked
    content = p.read_text()
    check("no semicolons in SRA output (split worked)", ";" not in content)
    check("no commas in SRA output", "," not in content)

    # All lines are SRA run accessions
    prefixes = file_prefixes(p, 3)
    check("all SRA runs start with SRR/ERR/DRR",
          prefixes.issubset({"SRR", "ERR", "DRR"}),
          f"prefixes: {prefixes}")

    # No duplicates — output is a set
    lines = p.read_text().strip().split("\n")
    eq("SRA runs deduplicated", len(lines), len(set(lines)))

    # SRA run count must be >= genome count with SRA (multiple runs per genome)
    check("SRA runs >= IC2 --has-sra genomes",
          n_sra_runs >= n_sra_ic2,
          f"runs={n_sra_runs}, genomes={n_sra_ic2}")

# --format experiment on IC2
base = TMP / "exp_only"
run(SRA_ARGS + ["--format", "experiment", "-o", str(base)])
p = Path(str(base) + "_sra_experiments.txt")
check("ic2 _sra_experiments.txt created", p.exists())
if p.exists():
    n_exp = file_lines(p)
    info("IC2 unique SRA experiments", f"{n_exp:,}")
    eq("ic2 unique SRA experiments = 16,716", n_exp, 16716)

    content = p.read_text()
    check("no semicolons in experiment output", ";" not in content)

    prefixes = file_prefixes(p, 3)
    check("all experiments start with SRX/ERX/DRX",
          prefixes.issubset({"SRX", "ERX", "DRX"}),
          f"prefixes: {prefixes}")

    lines = p.read_text().strip().split("\n")
    eq("experiments deduplicated", len(lines), len(set(lines)))

# --has-sra + --format sra on a smaller subset
base = TMP / "sra_eu"
run(["--has-sra", "--continent", "Europe", "--format", "sra", "-o", str(base)])
p = Path(str(base) + "_sra_runs.txt")
check("--has-sra --continent Europe --format sra produces output", p.exists())
if p.exists():
    check("Europe SRA output non-empty", file_lines(p) > 0)

# multi-format sra + experiment + accession
base = TMP / "multi_sra"
run(SRA_ARGS + ["--format", "sra,experiment,accession,biosample", "-o", str(base)])
expected = ["_sra_runs.txt", "_sra_experiments.txt", ".txt", "_biosamples.txt"]
for ext in expected:
    check(f"multi-format created {Path(str(base) + ext).name}",
          Path(str(base) + ext).exists())


# ---------------------------------------------------------------------------
# 13. Multi-format export (no collisions)
# ---------------------------------------------------------------------------
section("Multi-format export (no collisions)")

base = TMP / "multi"
run(TEST_ARGS + ["--format", "tsv,accession,csv,json,biosample,bioproject,sra,experiment",
                 "-o", str(base)])
expected = [".tsv", ".txt", ".csv", ".json", "_biosamples.txt", "_bioprojects.txt",
            "_sra_runs.txt", "_sra_experiments.txt"]
for ext in expected:
    check(f"multi-format created {Path(str(base) + ext).name}",
          Path(str(base) + ext).exists())


# ---------------------------------------------------------------------------
# 14. --list command
# ---------------------------------------------------------------------------
section("--list command")

for field in ("ic", "oxa", "kl", "continent", "country", "source"):
    out, err, rc = run(["--list", field])
    check(f"--list {field} exits 0", rc == 0, f"rc={rc}")
    check(f"--list {field} shows unique count", "unique values" in out)

out, err, rc = run(["--list", "not_a_real_field"])
check("--list <unknown> rejected", rc != 0, f"rc={rc}")


# ---------------------------------------------------------------------------
# 15. Config file reproducibility
# ---------------------------------------------------------------------------
section("Config file reproducibility")

config_path = TMP / "test_config.json"
config_data = {
    "ic": "IC2",
    "continent": "Europe",
    "crab": True,
    "format": "accession",
    "output": str(TMP / "config_out"),
}
config_path.write_text(json.dumps(config_data, indent=2))

n_config_expected = count("--ic", "IC2", "--continent", "Europe", "--crab")
run(["--config", str(config_path), "-q"])
n_config_actual = file_lines(str(TMP / "config_out.txt"))
eq(f"config produces same count as flags ({n_config_expected})",
   n_config_actual, n_config_expected)

# Config with SRA format
config_sra_path = TMP / "sra_config.json"
config_sra_path.write_text(json.dumps({
    "ic": "IC2",
    "format": "sra",
    "output": str(TMP / "config_sra_out"),
}, indent=2))
run(["--config", str(config_sra_path), "-q"])
p = TMP / "config_sra_out_sra_runs.txt"
check("config with sra format produces file", p.exists())
if p.exists():
    n_cfg_sra = file_lines(p)
    info("config sra file lines", f"{n_cfg_sra:,}")
    eq("config sra produces 16,724 runs", n_cfg_sra, 16724)

# CLI overrides config — documented behavior
override_cfg = TMP / "override_cfg.json"
override_cfg.write_text(json.dumps({
    "ic": "IC2",
    "country": "USA",
    "output": str(TMP / "override_out"),
}, indent=2))
run(["--config", str(override_cfg), "-q"])
n_cfg_usa = file_lines(str(TMP / "override_out.txt"))

run(["--config", str(override_cfg), "--country", "Brazil", "-q"])
n_cli_brazil = file_lines(str(TMP / "override_out.txt"))

check("CLI --country overrides config country",
      n_cfg_usa != n_cli_brazil,
      f"config-only USA={n_cfg_usa}, CLI Brazil={n_cli_brazil}")

# CLI overrides config format
override_fmt = TMP / "override_fmt.json"
override_fmt.write_text(json.dumps({
    "ic": "IC2",
    "format": "tsv",
    "output": str(TMP / "override_fmt_out"),
}, indent=2))
run(["--config", str(override_fmt), "--format", "sra", "-q"])
check("CLI --format overrides config format",
      Path(str(TMP / "override_fmt_out_sra_runs.txt")).exists(),
      "expected sra output, config wanted tsv")


# ---------------------------------------------------------------------------
# 16. Streaming (stdout)
# ---------------------------------------------------------------------------
section("Streaming (stdout)")

out, err, rc = run(["--ic", "IC2", "--continent", "Europe", "-q"])
lines = [l for l in out.strip().split("\n") if l]
if lines:
    check("stdout starts GCA_/GCF_",
          lines[0].startswith(("GCA_", "GCF_")),
          f"first line: {lines[0][:40]}")
    eq("streaming line count matches --count", len(lines), n_test)


# ---------------------------------------------------------------------------
# 17. Quiet mode
# ---------------------------------------------------------------------------
section("Quiet mode")

out1, err1, _ = run(["--ic", "IC2", "--count"])
out2, err2, _ = run(["--ic", "IC2", "--count", "-q"])
eq("-q does not change stdout", out1.strip(), out2.strip())
check("-q reduces stderr output", len(err2) < len(err1),
      f"quiet={len(err2)}, normal={len(err1)}")


# ---------------------------------------------------------------------------
# 18. Debug mode
# ---------------------------------------------------------------------------
section("Debug mode")

out, err, _ = run(["--ic", "IC2", "--crab", "--debug", "--count"])
check("--debug prints [debug] lines", "[debug]" in err)
check("--debug shows Initial load", "Initial load" in err)

# Debug on SRA filter
out, err, _ = run(["--has-sra", "--debug", "--count"])
check("--debug works with --has-sra", "[debug]" in err)


# ---------------------------------------------------------------------------
# 19. Error handling
# ---------------------------------------------------------------------------
section("Error handling")

out, err, rc = run(["--ic", "IC2", "--format", "parquet", "-q"])
check("unknown --format rejected", rc != 0, f"rc={rc}")

out, err, rc = run(["--ic", "IC2", "--format", "tsv,csv", "-q"])
check("multiple formats without -o rejected", rc != 0, f"rc={rc}")

out, err, rc = run(["--lineage", "NOTREAL", "--count", "-q"])
check("unknown --lineage rejected", rc != 0, f"rc={rc}")


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
print("\n" + "=" * 72)
print(f"  Result: {PASSED} passed, {FAILED} failed")
if FAILURES:
    print("\n  Failures:")
    for f in FAILURES:
        print(f"    \u2022 {f}")
print("=" * 72)

snapshot_path = TMP / "counts_snapshot.json"
snapshot_path.write_text(json.dumps(SNAPSHOT, indent=2, sort_keys=True))
print(f"\n  Snapshot saved: {snapshot_path}")

sys.exit(0 if FAILED == 0 else 1)
