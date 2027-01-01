#!/usr/bin/env bash
set -euo pipefail

# make_release_zip.sh — build abyss-data.zip + abyss-data.zip.sha256
#
# Usage:
#   scripts/make_release_zip.sh [data_dir] [out_dir]
# Defaults:
#   data_dir = <project>/data
#   out_dir  = <project>/dist

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

DATA_DIR="${1:-$PROJECT_ROOT/data}"
OUT_DIR="${2:-$PROJECT_ROOT/dist}"

ASSET_NAME="abyss-data.zip"
SHA_NAME="${ASSET_NAME}.sha256"

EXPECTED_FILES=(
    "DATA_VERSION"
    "master/abyss_all.tsv.gz"
    "master/abyss_manifest.json"
    "gene_annotations/amr_all.tsv.gz"
    "gene_annotations/vfdb_all.tsv.gz"
    "gene_annotations/plasmid_all.tsv.gz"
    "capsule/kaptive_all.tsv.gz"
    "mlst/mlst_all.tsv.gz"
)

# ---- colors ------------------------------------------------------------
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
    BOLD=$'\e[1m'; GOLD=$'\e[33m'; CYAN=$'\e[36m'; GREEN=$'\e[32m'
    RED=$'\e[91m'; GRAY=$'\e[90m'; RESET=$'\e[0m'
else
    BOLD=""; GOLD=""; CYAN=""; GREEN=""; RED=""; GRAY=""; RESET=""
fi

err()  { printf "%s❌  %s%s\n" "$RED$BOLD" "$*" "$RESET" >&2; }
ok()   { printf "%s✓  %s%s\n"  "$GREEN"    "$*" "$RESET"; }
info() { printf "%sℹ  %s%s\n"  "$CYAN"     "$*" "$RESET"; }
warn() { printf "%s⚠  %s%s\n"  "$GOLD"     "$*" "$RESET" >&2; }

# ---- header ------------------------------------------------------------
printf "%s%s━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━%s\n" \
    "$GOLD" "$BOLD" "$RESET"
printf "%s%s  ABYSS data release builder%s\n" "$GOLD" "$BOLD" "$RESET"
printf "%s%s━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━%s\n" \
    "$GOLD" "$BOLD" "$RESET"

# ---- 1. validate data dir ---------------------------------------------
if [ ! -d "$DATA_DIR" ]; then
    err "Data directory not found: $DATA_DIR"
    exit 1
fi
DATA_DIR="$(cd "$DATA_DIR" && pwd)"
echo "  Data dir:  $DATA_DIR"
mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"
echo "  Output:    $OUT_DIR"
echo

info "Checking required files..."
missing=()
for f in "${EXPECTED_FILES[@]}"; do
    [ -f "$DATA_DIR/$f" ] || missing+=("$f")
done

if [ "${#missing[@]}" -gt 0 ]; then
    err "Missing ${#missing[@]} required file(s):"
    for f in "${missing[@]}"; do echo "    • $f" >&2; done
    echo >&2
    echo "  Rebuild the master table first:" >&2
    echo "    python3 scripts/build_master_tsv.py" >&2
    exit 1
fi
ok "All ${#EXPECTED_FILES[@]} required files present"

# ---- 2. verify asset name matches CLI constant ------------------------
CLI_FILE="$PROJECT_ROOT/abyss_cli.py"
if [ -f "$CLI_FILE" ]; then
    CLI_ASSET=$(grep -oE 'DATA_ASSET_NAME\s*=\s*"[^"]+"' "$CLI_FILE" \
                | head -1 | sed -E 's/.*"([^"]+)".*/\1/' || true)
    if [ -n "$CLI_ASSET" ] && [ "$CLI_ASSET" != "$ASSET_NAME" ]; then
        warn "DATA_ASSET_NAME mismatch: CLI expects '$CLI_ASSET' but this script builds '$ASSET_NAME'"
        warn "Fix one or the other before publishing, or the CLI's 'abyss init' will 404."
    fi
fi

# ---- 3. read version --------------------------------------------------
VERSION="$(tr -d '[:space:]' < "$DATA_DIR/DATA_VERSION" 2>/dev/null || true)"
if [ -z "$VERSION" ]; then
    err "Could not read DATA_VERSION"
    exit 1
fi
TAG="abyss-data-v${VERSION}"
ok "Data version: $VERSION  →  release tag: $TAG"
echo

# ---- 4. build zip (deterministic) -------------------------------------
ZIP_PATH="$OUT_DIR/$ASSET_NAME"
SHA_PATH="$OUT_DIR/$SHA_NAME"
rm -f "$ZIP_PATH" "$SHA_PATH"

if ! command -v python3 >/dev/null 2>&1; then
    err "python3 not found in PATH"
    exit 1
fi

info "Creating $ASSET_NAME ..."

DATA_DIR="$DATA_DIR" \
ZIP_PATH="$ZIP_PATH" \
EXPECTED_FILES="${EXPECTED_FILES[*]}" \
python3 << 'PYEOF'
import os
import zipfile
from pathlib import Path

data_dir = Path(os.environ["DATA_DIR"])
out_zip = Path(os.environ["ZIP_PATH"])
expected = os.environ["EXPECTED_FILES"].split()

FIXED_MTIME = (1980, 1, 1, 0, 0, 0)

with zipfile.ZipFile(out_zip, "w",
                     compression=zipfile.ZIP_DEFLATED,
                     compresslevel=9) as zf:
    for rel in sorted(expected):
        full = data_dir / rel
        if not full.exists():
            raise SystemExit(f"Missing: {full}")
        zi = zipfile.ZipInfo(rel, date_time=FIXED_MTIME)
        zi.compress_type = zipfile.ZIP_DEFLATED
        zi.external_attr = 0o644 << 16
        with open(full, "rb") as fh:
            zf.writestr(zi, fh.read())

print(f"  wrote {out_zip} ({len(expected)} files)")
PYEOF

ZIP_SIZE="$(du -h "$ZIP_PATH" | awk '{print $1}')"
ok "Created $ZIP_PATH ($ZIP_SIZE)"
echo

# ---- 5. sha256 --------------------------------------------------------
info "Computing SHA-256 ..."
(
    cd "$OUT_DIR"
    sha256sum "$ASSET_NAME" > "$SHA_NAME"
)
ok "Wrote $SHA_PATH"
echo "  $(cat "$SHA_PATH")"
echo

# ---- 6. verify --------------------------------------------------------
info "Verifying zip integrity ..."
if ! python3 -c "import sys, zipfile; z=zipfile.ZipFile(sys.argv[1]); bad=z.testzip(); sys.exit(1 if bad else 0)" "$ZIP_PATH"; then
    err "zip integrity check failed"
    exit 1
fi
ok "Zip integrity: OK"

info "Verifying required files inside zip ..."
zip_listing="$(python3 -c "import sys, zipfile; z=zipfile.ZipFile(sys.argv[1]); print('\n'.join(z.namelist()))" "$ZIP_PATH")"
missing_in_zip=()
for f in "${EXPECTED_FILES[@]}"; do
    if ! printf '%s\n' "$zip_listing" | grep -qxF "$f"; then
        missing_in_zip+=("$f")
    fi
done
if [ "${#missing_in_zip[@]}" -gt 0 ]; then
    err "Zip is missing ${#missing_in_zip[@]} expected file(s):"
    for f in "${missing_in_zip[@]}"; do echo "    • $f" >&2; done
    exit 1
fi
ok "All ${#EXPECTED_FILES[@]} required files present in zip"
n_entries="$(printf '%s\n' "$zip_listing" | wc -l | tr -d ' ')"
ok "Zip contains $n_entries entries"
echo

# ---- 7. release instructions ------------------------------------------
printf "%s%s━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━%s\n" \
    "$GOLD" "$BOLD" "$RESET"
printf "%s%s  Release assets ready%s\n" "$GOLD" "$BOLD" "$RESET"
printf "%s%s━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━%s\n" \
    "$GOLD" "$BOLD" "$RESET"
echo "  $ZIP_PATH"
echo "  $SHA_PATH"
echo
echo "  ${BOLD}Create the GitHub release:${RESET}"
echo "  ${GRAY}──────────────────────────────────────────────────────${RESET}"
echo "  gh release create $TAG \\"
echo "      '$ZIP_PATH' \\"
echo "      '$SHA_PATH' \\"
echo "      --repo bbeckley-hub/argus-data \\"
echo "      --title 'ABYSS data v${VERSION}' \\"
echo "      --notes-file release_notes_data_v${VERSION}.md"
echo
echo "  ${BOLD}Users install it with:${RESET}"
echo "    abyss init                  ${GRAY}# downloads $ASSET_NAME from $TAG${GRAY}${RESET}"
echo "    abyss init -v ${VERSION}    ${GRAY}# pinned to this exact version${RESET}"
echo
