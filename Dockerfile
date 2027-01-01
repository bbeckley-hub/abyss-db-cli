# syntax=docker/dockerfile:1

# ============================================================
# Stage 1 - build the wheel (with bundled data)
# ============================================================
FROM python:3.12-slim AS builder

WORKDIR /build
COPY pyproject.toml MANIFEST.in LICENSE README.md abyss_cli.py ./
COPY data ./data

RUN test -f data/master/abyss_all.tsv.gz && \
    test -f data/DATA_VERSION || \
    (echo "ERROR: data files missing from build context. Check .dockerignore." && \
     ls -la data/ && exit 1)

RUN pip install --no-cache-dir build && \
    python -m build --wheel && \
    python -c "import glob, zipfile, sys; \
w = glob.glob('dist/*.whl')[0]; \
f = zipfile.ZipFile(w); \
n = sum(1 for x in f.namelist() if 'share/abyss/data' in x); \
print(f'Data files in wheel: {n}'); \
sys.exit(0 if n >= 8 else 1)"

# ============================================================
# Stage 2 - runtime
# ============================================================
FROM python:3.12-slim

LABEL org.opencontainers.image.title="abyss-db-cli" \
      org.opencontainers.image.description="Command-line interface for querying the ABYSS Acinetobacter baumannii genomic surveillance database (data bundled)" \
      org.opencontainers.image.authors="Brown Beckley <brownbeckley94@gmail.com>" \
      org.opencontainers.image.source="https://github.com/bbeckley-hub/abyss-db-cli" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="0.2.0" \
      org.opencontainers.image.documentation="https://abyss-db.org"

RUN apt-get update && \
    apt-get install -y --no-install-recommends unzip && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

COPY --from=builder /build/dist/*.whl /tmp/
RUN ls -lh /tmp/*.whl && \
    unzip -l /tmp/*.whl | grep -c "share/abyss/data" && \
    pip install --no-cache-dir /tmp/*.whl && rm -f /tmp/*.whl

RUN test -d /usr/local/share/abyss/data/master && \
    test -d /usr/local/share/abyss/data/gene_annotations && \
    test -d /usr/local/share/abyss/data/capsule && \
    test -d /usr/local/share/abyss/data/mlst && \
    test -f /usr/local/share/abyss/data/DATA_VERSION || \
    (echo "Data bundle incomplete - check pyproject.toml data-files entries" && exit 1)

RUN abyss --ic IC2 --count --quiet > /tmp/count.txt && \
    test -s /tmp/count.txt && \
    test "$(cat /tmp/count.txt)" = "33,164" || \
    (echo "CLI smoke test failed: got '$(cat /tmp/count.txt)', expected 33,164 (data v1.1.0)" && exit 1) && \
    rm -f /tmp/count.txt

RUN abyss --has-sra --count --quiet > /tmp/sra.txt && \
    test -s /tmp/sra.txt && \
    test "$(cat /tmp/sra.txt)" = "28,796" || \
    (echo "SRA smoke test failed: got '$(cat /tmp/sra.txt)', expected 28,796" && exit 1) && \
    rm -f /tmp/sra.txt

COPY entrypoint.sh /usr/local/bin/abyss-entrypoint
RUN chmod +x /usr/local/bin/abyss-entrypoint

WORKDIR /work
ENTRYPOINT ["abyss-entrypoint"]
CMD ["--version"]
