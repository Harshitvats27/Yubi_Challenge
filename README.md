# yubi-challenge-bond-engine: High-Precision Bond Pricing Engine

Yubi Engineering Campus Challenge, Problem 1. A deterministic engine that
turns a bond's term sheet and market data into prices, accrued interest and
risk numbers.

It generates cash-flow schedules, prices bonds, solves yields, and computes duration, convexity, DV01
and elasticity across 6 day-count conventions, discounts on business-day-adjusted payment dates, prices off a
zero curve (Z-spread), and estimates price elasticity of demand. All 6 day counts, adjusted payment dates and
separate yield compounding agree with QuantLib to 1e-10 (11 bonds, 3 checks each, plus the original 7).
It reprices about 2.4 million bonds per second and is backed by 320 tests. The technical write-up is in [SUBMISSION.md](SUBMISSION.md).

## Run it: one command

```bash
make run
```

This runs the full test suite, prices the sample quotes, shows Z-spreads and demand elasticity, and runs a 20k-bond benchmark, end to end in about 20 s.
It needs Python 3.11+ and `pip install -r requirements-dev.txt` first. Or, with no local setup:

```bash
docker build -t yubi-bond-engine . && docker run --rm yubi-bond-engine
```

**Run on your own (out-of-sample) data:**

```bash
make run BONDS=path/to/bonds.csv QUOTES=path/to/quotes.csv            # optionally ENGINE=vectorized CURVE=.. DEMAND=..
docker run --rm -v "$PWD/eval:/data" -e BONDS=/data/bonds.csv -e QUOTES=/data/quotes.csv yubi-bond-engine
make stress N=100000 SEED=7     # generate a never-seen random book and price it
```

| Command | What it does |
|---|---|
| `make test` | 320 tests: unit, edge-case, Hypothesis invariants, QuantLib cross-check |
| `python -m bondengine zspread BONDS QUOTES CURVE` | Z-spread and rich/cheap versus a zero curve |
| `python -m bondengine demand DEMAND [--bonds B --quotes Q]` | Price elasticity of demand, and its yield version |
| `make price` / `make schedule` | Pricing table / cash-flow schedules for `BONDS`, `QUOTES` |
| `make bench` / `make bench-full` | 20k / 100k-bond benchmark (full run writes `bench/results.md`) |
| `make stress` | Random unseen book (`N`, `SEED`), priced with the vectorized engine |
| `make check-submission` | Pre-submission gate: placeholders, 800-word limit, required files |

### Input format

Headers are matched leniently: an Excel UTF-8 BOM, CRLF line endings, blank lines, header case/spaces and common synonyms
(`ISIN`, `Par`, `Coupon`, `Maturity`, `YTM`, `Price`, `Qty` ...) are accepted (see `csvio.py`). Values are never guessed:
every value is still validated and errors cite `file:line`.

`bonds.csv` (one row per bond; columns after `day_count` are optional):

| Column | Example | Notes |
|---|---|---|
| `bond_id` | `GSEC-2030` | unique |
| `face_value` | `100` | > 0 |
| `coupon_rate` | `0.0718` | annual, **decimal** (7.18% = 0.0718); `7.18` is rejected |
| `frequency` | `2` or `Semiannual` | 1, 2, 4, 12 |
| `issue_date`, `maturity_date` | `2025-07-24` | ISO dates |
| `day_count` | `30/360`, `ACT/ACT-ICMA`, `Actual/365 Fixed` … | 6 conventions, common spellings accepted |
| `business_day` | `FOLLOWING` | default FOLLOWING; also MODIFIED_FOLLOWING, PRECEDING, UNADJUSTED |
| `calendar` | `INDIA_SAMPLE` | default WEEKENDS_ONLY |
| `redemption` | `100` | % of face repaid; default 100 |
| `yield_frequency` | `1` | yield compounding per year; default = coupon frequency |
| `coupon_basis` | `FIXED` | `FIXED` = C/f each regular period, `ACCRUAL` = rate × year fraction; default `AUTO` = ACCRUAL for ACT/360, FIXED otherwise |
| `discount_on` | `PAYMENT` | `PAYMENT` = business-day-adjusted pay dates (default); `SCHEDULED` = coupon dates |

`quotes.csv`: `bond_id, settlement_date, yield, clean_price`. Give **exactly one** of `yield` (decimal) or
`clean_price` (per 100 face) per row. A settlement on a weekend or holiday prints a warning; `--strict-settlement` rejects it.

`curve.csv`: `tenor_years, zero_rate` (continuously compounded, decimal; linear interpolation, flat beyond the ends).
`demand.csv`: `bond_id, price, quantity` (two or more distinct price levels per bond).

Example output (prices per 100 face):

```
bond                 settle     in        YTM %      clean   accrued      dirty  MacDur  ModDur   Convex    DV01
UST-2031             2026-12-07 yield   4.30000   99.33030   1.27785  100.60815   3.842   3.761   16.828  0.0378
GSEC-2035-EOM        2026-12-07 price   6.97094   99.85000   1.89368  101.74368   6.564   6.343   51.271  0.0645
```

Each quote gives either a yield (we compute the price) or a clean price (we solve for the yield).

## Architecture

```
CSV term sheets ──> loader ──> Bond (validated, immutable)
                                  │
            daycount  ◄───────────┤  year fractions (30/360, 30E/360, ACT/360,
                                  │  ACT/365F, ACT/ACT-ISDA, ACT/ACT-ICMA)
            calendar  ◄───────────┤  business days + roll rules
                                  ▼
                              schedule ──> [CashFlow]
                                  ▼
CSV quotes ──> quotes ──> PricingContext (built once per bond + settlement date)
                           │        │          │
                        pricer    solver      risk
                     yield→price  price→yield  duration, convexity, DV01, elasticity
                                  ▼
                           CLI table / JSON
                                  │
         batch: many PricingContexts ──> BatchBook (flat NumPy arrays, built once)
                 └─ dirty / risk / solve_yield for the whole book in one pass
```

| Module | Responsibility |
|---|---|
| `daycount.py` | Year fraction between two dates for 6 conventions (ISDA 2006 §4.16, ICMA Rule 251) |
| `calendar.py` | Weekend/holiday calendars; FOLLOWING, MODIFIED_FOLLOWING, PRECEDING, UNADJUSTED |
| `instrument.py` | `Bond` dataclass; rejects bad input at the boundary, reporting all errors at once |
| `schedule.py` | Coupon dates generated backward from maturity, short front stubs, end-of-month rule, payment-date adjustment |
| `pricer.py` | Dirty price, accrued interest, clean price; cash-flow times from day-count year fractions |
| `solver.py` | Yield from price: bracketed Newton-Raphson with bisection fallback |
| `risk.py` | Macaulay/modified duration, convexity, DV01, yield elasticity (all analytic) |
| `quotes.py` | Values a quote given as either a yield or a price (scalar or vectorized); settlement check |
| `curve.py` | Zero curve, curve pricing, Z-spread solver, rich/cheap |
| `demand.py` | Arc and constant-elasticity (log-log) price elasticity of demand, chained to yield |
| `batch.py` | Vectorized engine: flat (ragged) cash-flow arrays, batch price/risk/yield solve, parallel setup |
| `synthetic.py` | Deterministic random bond book (fixed seed) for benchmarks and stress tests |
| `csvio.py` | Tolerant CSV header matching (BOM, case, synonyms) shared by all loaders |
| `loader.py`, `cli.py` | CSV input with `file:line` errors; table/JSON output |

## The maths

```
dirty = Σ CF_k / (1 + y/g)^(g·T_k)        g = yield compounding per year (default: coupon frequency)
T_k   = yf(settlement → first pay date) + Σ yf(pay date j-1 → pay date j), in the bond's day count
clean = dirty − accrued
```

| Measure | Formula | Meaning |
|---|---|---|
| Macaulay duration | Σ (t_k/f)·PV_k / P | PV-weighted average time to cash flows (years) |
| Modified duration | Mac / (1 + y/f) | % price change per unit change in yield |
| Convexity | Σ PV_k·t_k(t_k+1)/f² / (P(1+y/f)²) | curvature; corrects duration for large moves |
| DV01 | ModDur × P × 0.0001 | price change for a 1 basis-point move |
| Yield elasticity | −ModDur × y | (dP/P)/(dy/y); equals 0 at y = 0, so read it with duration, not alone |
| Demand elasticity | dlnQ/dlnP | log-log fit of observed (price, quantity); × yield elasticity gives dlnQ/dlny |

"Price elasticity" in the brief is answered two ways: price sensitivity to yield (duration, DV01, yield
elasticity) and demand sensitivity to price (`demand.py`, from observed price/quantity levels).

## Key design decisions

1. **Backward generation, anchored to maturity.** Each coupon date is
   `maturity − k × step`, never `previous − step`. Stepping drifts
   (31 Aug → 28 Feb → 28 Aug); anchoring keeps month-end bonds on month-ends.
2. **Accrual dates unadjusted, payment dates adjusted, and cash is discounted where it lands.** A weekend roll
   changes *when* cash moves, so it changes the price (3 cents per 100 on a 5-year 6% bond with weekend coupons).
   `discount_on=SCHEDULED` gives the old behaviour.
3. **Coupon amount follows the term sheet.** Regular periods pay exactly C/f (`FIXED`), except ACT/360, which
   pays face × rate × days/360. `coupon_basis=ACCRUAL` forces rate × year fraction (QuantLib's default).
4. **Accrued interest is linear in day-count time within the period.** At the period end it equals
   the full coupon, so the clean price doesn't jump across coupon dates. This is tested.
5. **The PricingContext separates yield-independent work.** The schedule and discount times are built
   once, and the solver's ~5 iterations only redo the cheap discounting.
   Times are the sum of each period's day-count year fraction (QuantLib's rule), not "whole periods + a
   fraction". That is what makes month-end 30/360 and every ACT/x convention match QuantLib. A consequence:
   price at yield = coupon is exactly 100 only when every period is exactly 1/f year (ICMA, 30/360 off month-ends).
6. **Solver safety.** Price is strictly decreasing in yield, so we bracket the root first, then take
   Newton steps and fall back to bisection if a step leaves the bracket. It converges for any
   positive price (tested from 1 to 400) and any starting guess, typically in 3–5 iterations.
7. **Precision.** Sums use `math.fsum` (exactly rounded), discounting uses `log1p`/`exp`, and
   overflow near y → −f is caught and treated as infinity. Prices match a 50-digit decimal
   reference to 1e-12 and QuantLib to 1e-10 on every convention.
8. **Pure standard library core.** The scalar engine uses only the standard library. NumPy powers the batch engine,
   and QuantLib is used only in tests.
9. **Split static from dynamic work.** Term sheets change rarely; yields change every tick. Schedules
   and discount times are built once per settlement date, then the whole book is repriced with array
   maths. This is why repricing runs at millions of bonds/sec while setup is ~2.8k bonds/sec.
10. **Flat ("ragged") layout, not a padded matrix.** All cash flows of all bonds sit in one array, and
    `np.add.reduceat` sums each bond's slice. My first version used a padded 2-D matrix: one 30-year
    monthly bond (360 flows) forced every row to 360 columns, and it was only 2× faster than the
    scalar loop. Switching to the flat layout made it 16×.
11. **Two engines, one truth.** The scalar engine (`math.fsum`) is the precision reference. The vectorized
    engine must match it for every bond (tests check 3,000 synthetic bonds and random books). The
    observed max difference is 6e-14 per 100 face.

## Performance

100,000 synthetic bonds (seed 42, mixed conventions/frequencies/business-day rules, 0.5–30 years; 4.2 million
cash flows), Python 3.12.3, NumPy 2.2.1, 1 CPU, Linux x86_64. Full table in [`bench/results.md`](bench/results.md);
reproduce with `make bench-full`. Re-run it on your own machine or in the Docker image before quoting numbers.

| Stage | Bonds/sec | vs scalar |
|---|---:|---:|
| Price from yield, vectorized | **2.4 million** | ×16 |
| Risk (duration, convexity, DV01), vectorized | **1.4 million** | ×20 |
| Yield from price, vectorized | **130,000** | ×10 |
| Setup (schedules), 1 process | 2,800 | one-off per settlement date |

| Single-bond latency | p50 | p99 |
|---|---:|---:|
| Price, prebuilt context | 0.81 µs | 1.7 µs |
| Price, from a never-seen term sheet | 198 µs | 1.7 ms (30-year monthly bonds) |

Accuracy at that speed: the max vectorized-vs-scalar price difference is 5.7e-14, and the max yield round-trip error is 2.2e-14.

**What breaks at 10× scale (1M+ bonds):**
- Setup is the bottleneck (pure-Python date maths). It is embarrassingly parallel, so `build_contexts(workers=N)`
  scales with cores (not measured on this 1-CPU run), and schedules only change when the settlement date does, so they can be cached across a day.
  A native extension (Rust/Numba) for schedule generation would be the next step.
- Memory: about 8 bytes × 4 arrays per cash flow, so 1M bonds × 50 flows ≈ 1.6 GB. `price_book_chunked`
  bounds this by streaming the book in chunks.
- The vectorized solver runs all rows in lockstep, so one slow-converging bond keeps the loop going (at most
  ~12 iterations observed). Converged rows stop changing but are still computed; compacting active rows would help.

## Reproducibility

- `requirements.lock`: every dependency, including transitive ones, pinned **and SHA-256 hash-locked** for
  Linux x86_64 and arm64; Docker installs with `--require-hashes --only-binary=:all:`.
- The base image is pinned to an exact Python patch version (`scripts/pin_base_image.sh` adds the immutable digest).
- Hypothesis runs derandomized, benchmarks use fixed seeds, `PYTHONHASHSEED=0`, and the container runs as a non-root user.

## Tests: 320 passing

- **Worked examples:** ISDA ACT/ACT example, hand-calculated accrued interest for 3 conventions,
  a 50-digit decimal reference price, par bond = 100, zero-coupon closed form.
- **QuantLib cross-check:** 7 unadjusted ICMA/30-360 bonds, plus 11 bonds covering all 6 day counts, month-end,
  weekend/holiday-adjusted payment dates under all 3 roll rules, stubs, negative yield and a separate yield
  compounding frequency. Dirty, clean, accrued, both durations, convexity and yield agree to 1e-10 (1e-7 for convexity).
- **Curve and demand:** a flat curve reproduces the yield price exactly at every compounding frequency; Z-spread
  round trips to 1e-12; the demand fit recovers a planted constant elasticity to 1e-9.
- **Out-of-sample:** random unseen books (3 seeds) priced by both engines; quoted prices are reproduced
  exactly by the solved yields. Hostile rows (percent coupons, bad dates, NaN, reversed dates) fail with `file:line`.
- **Batch vs scalar:** 3,000 synthetic bonds plus random Hypothesis books. Prices, risk and solved yields all agree.
  Results are bitwise deterministic, independent of book order, chunking or worker count.
- **Hypothesis property tests** on hundreds of random bonds, settlement dates and yields (fixed seed):
  - dirty = clean + accrued
  - price strictly decreases and is convex in yield
  - yield → price → yield round trip within 1e-9
  - analytic duration matches a finite-difference bump
  - pricing and schedules are fully deterministic
  - schedules chain without gaps, only the first period can be a stub, and payment dates are business days
- **Edge cases:** leap years, Feb 29, month-ends, stubs, holidays after weekends, negative yields,
  extreme prices, impossible yields, invalid input.

## Known limitations

- Only short *front* stubs are supported; long stubs and back stubs are not.
- No ex-coupon / record-date handling (for example India's 15-day record date): a buyer settling just before a
  coupon date is treated as receiving it.
- ACT/ACT-ICMA with adjusted payment dates is not QuantLib-verified (QuantLib's ISMA counter rejects payment
  dates past the reference period); it uses a linear day ratio.
- The sample zero curve and order data are illustrative, not market data.
- `INDIA_SAMPLE` is an illustrative holiday list, not the official RBI/NSE calendar.
- Fixed-rate bullet bonds only: no floaters, callables or amortising bonds.
- Under 30/360, settling on the 30th with the final payment on the 31st leaves zero days to
  discount, so the yield is mathematically undefined. The solver reports this explicitly.
