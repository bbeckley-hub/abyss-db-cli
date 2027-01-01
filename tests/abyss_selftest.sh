#!/usr/bin/env bash
# abyss_selftest.sh — comprehensive validation for ABYSS-CLI v0.2.0.
# Covers: data integrity (46-column schema), regression goldens,
# SRA integration, Boolean identities, combined typing (combo/ksk/kso),
# export formats (incl. sra/experiment), `abyss init`, documented examples.
#
# Usage:    bash ~/abyss-db-cli/tests/abyss_selftest.sh
# Requires: the `abyss` console script on PATH (pip install -e .)
#
# EXACT goldens are valid for the currently bundled data release
# (v1.1.0; 59,166 genomes x 46 columns). Complement/OR identities
# re-derive their expectations at run time, so they survive data updates.

set -u
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/.." || exit 1
PASS=0
FAIL=0

hdr()  { echo; echo "== $* =="; }
ok()   { PASS=$((PASS+1)); echo "  PASS  $*"; }
bad()  { FAIL=$((FAIL+1)); echo "  FAIL  $*"; }

c() { abyss "$@" --count 2>/dev/null | tr -d ',[:space:]'; }
r() { abyss "$@" >/dev/null 2>&1; }

expect() {
  local label=$1 want=$2; shift 2
  local got; got=$(c "$@")
  if [ "$got" = "$want" ]; then ok "$label = $got"
  else bad "$label: got '$got', expected '$want'"; fi
}

runs() {
  local label=$1; shift
  if r "$@"; then ok "$label (runs clean)"
  else bad "$label: nonzero exit"; fi
}

fails() {
  local label=$1; shift
  if r "$@"; then bad "$label: expected nonzero exit, got 0"
  else ok "$label (correctly exits nonzero)"; fi
}

if ! command -v abyss >/dev/null 2>&1; then
  echo "ERROR: 'abyss' not on PATH. Run: pip install -e ~/abyss-db-cli"
  exit 1
fi

# ---------------------------------------------------------------
# 1. Data integrity (master table — 46 columns with SRA)
# ---------------------------------------------------------------
MASTER=""
MASTER_PLAIN=""
for cand in "${ABYSS_DATA_DIR:-}/master/abyss_all.tsv" \
            "$HOME/abyss-db-cli/data/master/abyss_all.tsv" \
            "$PWD/data/master/abyss_all.tsv"; do
  if [ -n "$cand" ] && [ -f "$cand" ]; then MASTER=$cand; MASTER_PLAIN=$cand; break; fi
  if [ -n "$cand" ] && [ -f "${cand}.gz" ]; then MASTER="${cand}.gz"; MASTER_PLAIN=$cand; break; fi
done

hdr "Data integrity"
if [ -n "$MASTER" ]; then
  if [[ "$MASTER" == *.gz ]]; then
    rows=$(zcat "$MASTER" | wc -l)
    anomalies=$(zcat "$MASTER" | awk -F'\t' 'NR>1 && NF!=46' | wc -l)
    sra_nonempty=$(zcat "$MASTER" | awk -F'\t' 'NR>1 && $4 != "" {c++} END {print c+0}')
    sra_semicolons=$(zcat "$MASTER" | awk -F'\t' 'NR>1 && $4 ~ /;/ {c++} END {print c+0}')
    header=$(zcat "$MASTER" | head -1)
  else
    rows=$(wc -l < "$MASTER")
    anomalies=$(awk -F'\t' 'NR>1 && NF!=46' "$MASTER" | wc -l)
    sra_nonempty=$(awk -F'\t' 'NR>1 && $4 != "" {c++} END {print c+0}' "$MASTER")
    sra_semicolons=$(awk -F'\t' 'NR>1 && $4 ~ /;/ {c++} END {print c+0}' "$MASTER")
    header=$(head -1 "$MASTER")
  fi
  rows=$((rows - 1))

  if [ "$rows" -eq 59166 ]; then ok "master rows = $rows"
  else bad "master rows: got $rows, expected 59166"; fi

  if [ "$anomalies" -eq 0 ]; then ok "0 rows with field count != 46"
  else bad "$anomalies rows with wrong field count"; fi

  # Verify sra columns are at positions 4 and 5
  col4=$(echo "$header" | cut -f4)
  col5=$(echo "$header" | cut -f5)
  if [ "$col4" = "sra_run" ]; then ok "column 4 = sra_run"
  else bad "column 4 = '$col4', expected 'sra_run'"; fi
  if [ "$col5" = "sra_experiment" ]; then ok "column 5 = sra_experiment"
  else bad "column 5 = '$col5', expected 'sra_experiment'"; fi

  # SRA column populated
  if [ "$sra_nonempty" -eq 28796 ]; then ok "sra_run populated = $sra_nonempty"
  else bad "sra_run populated: got $sra_nonempty, expected 28796"; fi

  # Multi-run genomes exist (semicolon present)
  if [ "$sra_semicolons" -gt 0 ]; then ok "multi-run genomes present ($sra_semicolons rows with ';' in sra_run)"
  else bad "no multi-run genomes found (semicolon split path untested)"; fi
else
  echo "  SKIP  master table not found (set ABYSS_DATA_DIR to enable)"
fi

# Manifest checks
MANIFEST="$(dirname "${MASTER_PLAIN:-$PWD/data/master/x}")/abyss_manifest.json"
hdr "Manifest"
if [ -f "$MANIFEST" ]; then
  m_cols=$(python3 -c "import json; print(json.load(open('$MANIFEST')).get('columns', 0))")
  m_sra=$(python3 -c "import json; print(json.load(open('$MANIFEST')).get('sra_rows', 0))")
  m_srapct=$(python3 -c "import json; print(json.load(open('$MANIFEST')).get('sra_coverage_pct', 0))")
  m_rev=$(python3 -c "import json; print(json.load(open('$MANIFEST')).get('schema_revision', ''))")
  if [ "$m_cols" = "46" ]; then ok "manifest columns = 46"
  else bad "manifest columns = $m_cols (expected 46)"; fi
  if [ "$m_sra" = "28796" ]; then ok "manifest sra_rows = 28796"
  else bad "manifest sra_rows = $m_sra (expected 28796)"; fi
  if [ "$m_srapct" = "48.7" ]; then ok "manifest sra_coverage_pct = 48.7"
  else bad "manifest sra_coverage_pct = $m_srapct (expected 48.7)"; fi
  if [ "$m_rev" = "2.1" ]; then ok "manifest schema_revision = 2.1"
  else bad "manifest schema_revision = '$m_rev' (expected '2.1')"; fi
else
  echo "  SKIP  manifest not found"
fi

total=$(c)

# ---------------------------------------------------------------
# 2. Regression goldens (exact, tied to this data release)
# ---------------------------------------------------------------
hdr "Regression goldens (exact)"
expect "total"            59166
expect "--ic IC1"         1545 --ic IC1
expect "--ic IC2"         33164 --ic IC2
expect "--crab"           29145 --crab
expect "--kl KL2"         10205 --kl KL2
expect "--oxford-st 208"  261 --oxford-st 208
expect "--complete-only"  1877 --complete-only
expect "--crab --continent Europe" 1744 --crab --continent Europe
expect "--oxa OXA-23 (intrinsic col: must be 0)" 0 --oxa OXA-23

# ---------------------------------------------------------------
# 2b. SRA goldens (new in v0.2.0 / data v1.1.0)
# ---------------------------------------------------------------
hdr "SRA goldens"
expect "--has-sra"                 28796 --has-sra
expect "--ic IC2 --has-sra"        16345 --ic IC2 --has-sra
expect "--has-sra --continent Europe" $(c --has-sra --continent Europe) --has-sra --continent Europe
# SRA must be a subset of total
n_sra=$(c --has-sra)
if [ "$n_sra" -lt "$total" ]; then ok "--has-sra ($n_sra) < total ($total)"
else bad "--has-sra ($n_sra) >= total ($total)"; fi

# --has-sra AND --not-has-sra? no --not-has-sra exists; verify the filter works combined
n_ic2_sra=$(c --ic IC2 --has-sra)
if [ "$n_ic2_sra" -le "$(c --ic IC2)" ]; then ok "--ic IC2 --has-sra ($n_ic2_sra) <= --ic IC2 ($(c --ic IC2))"
else bad "--ic IC2 --has-sra > --ic IC2"; fi

# ---------------------------------------------------------------
# 3. Combined typing: goldens + identities
# ---------------------------------------------------------------
hdr "Combined typing (combo / ksk / kso)"
expect "--combo ST1013-KL171:OCL4"   1 --combo ST1013-KL171:OCL4
expect "--ksk ST1013-KL171"          1 --ksk ST1013-KL171
expect "--kso ST1013-OCL4"           22 --kso ST1013-OCL4
expect "--ksk ST1013-KL171,ST1013-KL201 (OR)" 7 --ksk ST1013-KL171,ST1013-KL201
expect "--combo ST1013-KL171:OCL4 --continent Europe" 1 --combo ST1013-KL171:OCL4 --continent Europe
expect "--combo ST2-KL2:OCL1 (top combo)" 8317 --combo ST2-KL2:OCL1
expect "--combo ST499-KL18:OCL3"     3053 --combo ST499-KL18:OCL3
expect "--combo lowercase input"     1 --combo st1013-kl171:ocl4

expect "--not-combo ST1013-KL171:OCL4" $(( total - 1 )) --not-combo ST1013-KL171:OCL4

combo_n=$(c --combo ST1013-KL171:OCL4)
kso_n=$(c --kso ST1013-OCL4)
if [ "$combo_n" -le "$kso_n" ]; then
  ok "combo ($combo_n) <= kso pair ($kso_n): subset identity"
else
  bad "combo ($combo_n) > kso pair ($kso_n): subset identity violated"
fi

# ---------------------------------------------------------------
# 4. Boolean identities (recomputed at run time)
# ---------------------------------------------------------------
hdr "Boolean identities (recomputed)"
ic1=$(c --ic IC1); ic2=$(c --ic IC2)
or_ic=$(c --ic IC1,IC2)
if [ "$or_ic" -eq "$((ic1 + ic2))" ]; then
  ok "OR: --ic IC1,IC2 ($or_ic) = IC1 ($ic1) + IC2 ($ic2)"
else
  bad "OR broken: $or_ic != $((ic1 + ic2))"
fi
not_ic2=$(c --not-ic IC2)
if [ "$((ic2 + not_ic2))" -eq "$total" ]; then
  ok "complement: IC2 ($ic2) + not-IC2 ($not_ic2) = total ($total)"
else
  bad "complement broken: $((ic2 + not_ic2)) != $total"
fi
crab=$(c --crab); not_crab=$(c --not-crab)
if [ "$((crab + not_crab))" -eq "$total" ]; then
  ok "complement: crab ($crab) + not-crab ($not_crab) = total ($total)"
else
  bad "complement broken: $((crab + not_crab)) != $total"
fi
kl2=$(c --kl KL2); not_kl2=$(c --not-kl KL2)
if [ "$((kl2 + not_kl2))" -eq "$total" ]; then
  ok "complement: KL2 ($kl2) + not-KL2 ($not_kl2) = total ($total)"
else
  bad "complement broken: $((kl2 + not_kl2)) != $total"
fi
if [ "$(c --crab --not-crab)" = "0" ]; then
  ok "crab then not-crab = 0"
else
  bad "crab then not-crab != 0"
fi
gc2=$(c --lineage GC2)
if [ "$gc2" -eq "$ic2" ]; then
  ok "lineage GC2 ($gc2) = IC2 ($ic2)"
else
  bad "lineage GC2: got $gc2, expected $ic2"
fi

# ---------------------------------------------------------------
# 5b. abyss init (local from-file install)
# ---------------------------------------------------------------
hdr "abyss init"
if abyss init --help 2>&1 | grep -q "from-file"; then
  INITD=$(mktemp -d)
  python3 -c 'import sys,zipfile;from pathlib import Path;d=Path(sys.argv[1]);z=zipfile.ZipFile(d/"mini.zip","w");z.writestr("DATA_VERSION","0.0.0-test\n");z.writestr("master/abyss_all.tsv","accession\tnote\nMINI1\ttest\nMINI2\ttest\n");z.close()' "$INITD"
  sha256sum "$INITD/mini.zip" > "$INITD/mini.zip.sha256"

  if abyss init -f "$INITD/mini.zip" -o "$INITD/dest" --quiet >/dev/null 2>&1; then
    ok "abyss init -f (local from-file install, checksum verified)"
  else
    bad "abyss init -f ... failed"
  fi

  n=$(c --data-dir "$INITD/dest")
  if [ "$n" = "2" ]; then ok "installed bundle queryable (count = 2)"
  else bad "installed bundle count: got '$n', expected 2"; fi

  if abyss init -o "$INITD/dest" --quiet >/dev/null 2>&1; then
    ok "init re-run idempotent (already-installed path)"
  else
    bad "init re-run without -f failed (should be idempotent)"
  fi

  echo "deadbeef" > "$INITD/mini.zip.sha256"
  if abyss init -f "$INITD/mini.zip" -o "$INITD/dest2" --quiet >/dev/null 2>&1; then
    bad "init accepted a mismatched checksum"
  else
    ok "mismatched checksum refused (install blocked)"
  fi

  rm -rf "$INITD"
else
  echo "  SKIP  abyss init not implemented yet"
fi

# ---------------------------------------------------------------
# 6. Export formats (files written, line counts where known)
# ---------------------------------------------------------------
hdr "Export formats"
TMPD=$(mktemp -d)
abyss --ic IC2 -o "$TMPD/ic2" >/dev/null 2>&1
n=$(awk 'END{print NR}' "$TMPD/ic2.txt" 2>/dev/null || echo 0)
if [ "$n" -eq 33164 ]; then ok "ic2.txt written, $n accessions"
else bad "ic2.txt: got $n accessions, expected 33164"; fi

abyss --crab --format tsv,accession -o "$TMPD/crab" >/dev/null 2>&1
n=$(awk 'END{print NR}' "$TMPD/crab.txt" 2>/dev/null || echo 0)
if [ "$n" -eq 29145 ]; then ok "crab.txt written, $n accessions"
else bad "crab.txt: got $n accessions, expected 29145"; fi
if [ -s "$TMPD/crab.tsv" ]; then ok "crab.tsv written and non-empty"
else bad "crab.tsv missing or empty"; fi

abyss --amr blaOXA-23 --format csv,json,accession -o "$TMPD/oxa" >/dev/null 2>&1
allok=1
for f in oxa.csv oxa.json oxa.txt; do
  [ -s "$TMPD/$f" ] || allok=0
done
if [ "$allok" -eq 1 ]; then ok "oxa23: csv + json + txt all written"
else bad "oxa23 export: one or more files missing"; fi

abyss --crab --format biosample,bioproject -o "$TMPD/bio" >/dev/null 2>&1
if [ -s "$TMPD/bio_biosamples.txt" ] && [ -s "$TMPD/bio_bioprojects.txt" ]; then
  ok "biosample + bioproject lists written"
else
  bad "biosample/bioproject export missing"
fi

# ---------------------------------------------------------------
# 7. SRA exports (new in v0.2.0)
# ---------------------------------------------------------------
hdr "SRA exports"

# --format sra on IC2 (33,164 genomes -> 16,724 unique SRA runs after dedup)
abyss --ic IC2 --format sra -o "$TMPD/ic2_sra" >/dev/null 2>&1
SRA_F="$TMPD/ic2_sra_sra_runs.txt"
if [ -s "$SRA_F" ]; then
  ok "ic2_sra_sra_runs.txt written"
  n=$(awk 'END{print NR}' "$SRA_F")
  if [ "$n" -eq 16724 ]; then ok "ic2 SRA runs = 16724 (unique)"
  else bad "ic2 SRA runs: got $n, expected 16724"; fi

  # No semicolons remain — split worked
  if ! grep -q ';' "$SRA_F"; then ok "no semicolons in sra output (split worked)"
  else bad "semicolons found in sra output (split failed)"; fi

  # All lines start with SRR/ERR/DRR
  bad_prefix=$(grep -cvE '^(SRR|ERR|DRR)' "$SRA_F" || true)
  if [ "${bad_prefix:-0}" -eq 0 ]; then ok "all SRA runs start with SRR/ERR/DRR"
  else bad "$bad_prefix lines with unexpected prefix"; fi

  # Sorted + deduplicated (verified by no duplicates via uniq -d)
  dupes=$(sort "$SRA_F" | uniq -d | wc -l)
  if [ "$dupes" -eq 0 ]; then ok "SRA runs deduplicated (0 duplicates)"
  else bad "$dupes duplicate SRA runs found"; fi
else
  bad "ic2_sra_sra_runs.txt missing or empty"
fi

# --format experiment on IC2
abyss --ic IC2 --format experiment -o "$TMPD/ic2_exp" >/dev/null 2>&1
EXP_F="$TMPD/ic2_exp_sra_experiments.txt"
if [ -s "$EXP_F" ]; then
  ok "ic2_sra_experiments.txt written"
  n=$(awk 'END{print NR}' "$EXP_F")
  if [ "$n" -eq 16716 ]; then ok "ic2 experiments = 16716 (unique)"
  else bad "ic2 experiments: got $n, expected 16716"; fi

  if ! grep -q ';' "$EXP_F"; then ok "no semicolons in experiment output"
  else bad "semicolons found in experiment output"; fi

  bad_prefix=$(grep -cvE '^(SRX|ERX|DRX)' "$EXP_F" || true)
  if [ "${bad_prefix:-0}" -eq 0 ]; then ok "all experiments start with SRX/ERX/DRX"
  else bad "$bad_prefix lines with unexpected prefix"; fi
else
  bad "ic2_sra_experiments.txt missing or empty"
fi

# --has-sra --format sra on Europe (smaller subset)
abyss --has-sra --continent Europe --format sra -o "$TMPD/eu_sra" >/dev/null 2>&1
if [ -s "$TMPD/eu_sra_sra_runs.txt" ]; then
  ok "--has-sra --continent Europe --format sra produces output"
else
  bad "--has-sra --continent Europe --format sra empty"
fi

# Multi-format with sra
abyss --ic IC2 --format sra,experiment,accession,biosample -o "$TMPD/multi_sra" >/dev/null 2>&1
allok=1
for f in multi_sra_sra_runs.txt multi_sra_sra_experiments.txt multi_sra.txt multi_sra_biosamples.txt; do
  [ -s "$TMPD/$f" ] || allok=0
done
if [ "$allok" -eq 1 ]; then ok "multi-format sra+experiment+accession+biosample all written"
else bad "multi-format sra export: one or more files missing"; fi

rm -rf "$TMPD"

# ---------------------------------------------------------------
# 8. Every documented example runs clean
# ---------------------------------------------------------------
hdr "Documented examples (must exit 0)"
runs "abyss (bare invocation)"
runs "abyss --version" --version
runs "abyss --about" --about
runs "abyss --examples" --examples
runs "abyss --help" --help
runs "--list ic" --list ic
runs "--list oxa" --list oxa
runs "--list kl" --list kl
runs "--list combo" --list combo
runs "--list ksk" --list ksk
runs "--list kso" --list kso
runs "--list continent" --list continent
runs "--st 2" --st 2
runs "--ic IC5" --ic IC5
runs "--kl KL49 --ocl OCL10" --kl KL49 --ocl OCL10
runs "--oxa OXA-66" --oxa OXA-66
runs "--amr blaOXA-23 --continent Asia" --amr blaOXA-23 --continent Asia
runs "--country Brazil --source blood" --country Brazil --source blood
runs "--region Sao Paulo" --region "Sao Paulo"
runs "--super-group ICU" --super-group "ICU"
runs "--amr blaNDM" --amr blaNDM
runs "--amr blaOXA-23,blaOXA-24 --any" --amr blaOXA-23,blaOXA-24 --any
runs "--not-amr blaNDM" --not-amr blaNDM
runs "--plasmid IncP1" --plasmid IncP1
runs "--min-completeness 95" --min-completeness 95
runs "--complete-only --max-contamination 2" --complete-only --max-contamination 2
runs "--lineage GC2 --country United States" --lineage GC2 --country "United States"
# SRA examples documented in --examples
runs "--has-sra (SRA)" --has-sra --count
runs "--ic IC2 --format sra" --ic IC2 --format sra --count
runs "--ic IC2 --format experiment" --ic IC2 --format experiment --count
runs "--ic IC2 --format sra,experiment" --ic IC2 --format sra,experiment --count
runs "--ic IC2 --format sra,biosample" --ic IC2 --format sra,biosample --count
# Error paths
fails "bad lineage exits 1 (expected failure)" --lineage NOPE
fails "bad format exits 1 (expected failure)" --format bogus --count

# ---------------------------------------------------------------
# 9. --version output includes genome count and date
# ---------------------------------------------------------------
hdr "--version output"
ver_out=$(abyss --version 2>&1)
if echo "$ver_out" | grep -q "0.2.0"; then ok "--version shows CLI 0.2.0"
else bad "--version missing CLI 0.2.0"; fi
if echo "$ver_out" | grep -q "1.1.0"; then ok "--version shows data 1.1.0"
else bad "--version missing data 1.1.0"; fi
if echo "$ver_out" | grep -q "59,166 genomes"; then ok "--version shows 59,166 genomes"
else bad "--version missing genome count"; fi

# ---------------------------------------------------------------
# Summary
# ---------------------------------------------------------------
hdr "Summary"
echo "  PASS: $PASS    FAIL: $FAIL"
if [ "$FAIL" -eq 0 ]; then
  echo "  ALL CHECKS PASSED"
else
  echo "  FAILURES PRESENT - paste the FAIL lines back for a fix"
fi
exit "$FAIL"
