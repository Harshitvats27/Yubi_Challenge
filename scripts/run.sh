#!/bin/sh
# One end-to-end run: tests -> price the quotes -> quick benchmark.
# Point it at any data with BONDS=... QUOTES=... (defaults: the bundled samples).
set -eu
BONDS="${BONDS:-data/sample_bonds.csv}"
QUOTES="${QUOTES:-data/sample_quotes.csv}"
ENGINE="${ENGINE:-scalar}"
PY="${PY:-python3}"
export PYTHONPATH="${PYTHONPATH:-src}"

echo "== 1/5 test suite (unit, edge-case, invariant, QuantLib cross-check) =="
"$PY" -m pytest

echo
echo "== 2/5 pricing $QUOTES against $BONDS (engine: $ENGINE) =="
"$PY" -m bondengine price "$BONDS" "$QUOTES" --engine "$ENGINE"

echo
echo "== 3/5 Z-spread versus the sample zero curve =="
"$PY" -m bondengine zspread "$BONDS" "$QUOTES" "${CURVE:-data/sample_curve.csv}" || echo "(Z-spread step skipped for this data)"
echo "(sample curve is a single illustrative ~6% curve; the sample book mixes INR, USD and EUR-style bonds, so the USD/EUR names show large negative spreads by construction)"

echo
echo "== 4/5 price elasticity of demand (sample order data) =="
"$PY" -m bondengine demand "${DEMAND:-data/sample_demand.csv}" --bonds "$BONDS" --quotes "$QUOTES" || echo "(demand step skipped for this data)"

echo
echo "== 5/5 quick benchmark (20k synthetic bonds) =="
"$PY" bench/benchmark.py --n 20000 --quick
