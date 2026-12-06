PY ?= python3
export PYTHONPATH := src

# Override to run on any data:  make run BONDS=path/bonds.csv QUOTES=path/quotes.csv
BONDS ?= data/sample_bonds.csv
QUOTES ?= data/sample_quotes.csv
ENGINE ?= scalar
SEED ?= 2026
N ?= 10000
IMAGE ?= yubi-bond-engine

.PHONY: run install test schedule price bench bench-full stress check-submission docker-build docker-run clean

# One command: tests -> price the quotes -> quick benchmark
run:
	BONDS=$(BONDS) QUOTES=$(QUOTES) ENGINE=$(ENGINE) PY=$(PY) sh scripts/run.sh

install:
	$(PY) -m pip install -r requirements-dev.txt

test:
	$(PY) -m pytest

schedule:
	$(PY) -m bondengine schedule $(BONDS)

price:
	$(PY) -m bondengine price $(BONDS) $(QUOTES) --engine $(ENGINE)

# Quick benchmark (20k bonds) and the full one (100k bonds, writes bench/results.md)
bench:
	$(PY) bench/benchmark.py --n 20000 --quick

bench-full:
	$(PY) bench/benchmark.py --n 100000

# Out-of-sample stress: a never-seen random book (change SEED for another one)
stress:
	$(PY) -m bondengine generate --n $(N) --seed $(SEED) --out out/stress
	$(PY) -m bondengine price out/stress/bonds.csv out/stress/quotes.csv --engine vectorized --json > out/stress/results.json
	@echo "priced $(N) unseen bonds -> out/stress/results.json"

# Pre-submission gate: placeholders filled, word limit, required files
check-submission:
	$(PY) scripts/check_submission.py

docker-build:
	docker build -t $(IMAGE) .

docker-run: docker-build
	docker run --rm $(IMAGE)

clean:
	rm -rf .pytest_cache .hypothesis out
	find . -name __pycache__ -prune -exec rm -rf {} +
