**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine
**Candidate Name:** Sakshi Mittal
**Institution & Roll Identifier:** VIT Bhopal University | 23BCE11231
**GitHub Repository Link:** https://github.com/mittalsaks/yubi-challenge-bond-engine
**Target Commit Hash:** 5f7431c496caf315d12ff5af059987cc60df5f64

## 1. Problem Definition
Turn a fixed-rate bond's term sheet plus market data (a yield or clean price, optionally a zero curve and observed demand) into an exact valuation: cash-flow schedule, dirty/clean price, accrued interest, yield, price sensitivity (duration, convexity, DV01, yield elasticity) and price elasticity of demand. It must be deterministic, convention-exact, and scale to whole books.

## 2. Solution Approach with Use Case
A desk loads term sheets and quotes and gets a valuation per bond:
1. `bonds.csv` is validated; errors cite `file:line`.
2. Schedules are generated backward from maturity (front stubs, end-of-month rule, holiday-adjusted payments).
3. Each quote is priced: yield→price or price→yield; `zspread` prices against a zero curve; `demand` estimates elasticity from (price, quantity) levels.
4. Output: table/JSON; the book reprices in one vectorized pass.

**Trade-offs:** two engines (scalar `math.fsum` is the precision reference; NumPy must match it, max diff 5.7e-14). Cash is discounted on adjusted payment dates (correct timing, 3 cents per 100 on a weekend-coupon bond) with `discount_on=SCHEDULED` to opt out.

## 3. User Interface Design 
CLI (`schedule`, `price`, `zspread`, `demand`, `generate`), JSON output, typed Python API. CSV accepts common spellings; ambiguous values (coupon `7.5` vs `0.075`) are rejected. Non-business-day settlement warns (`--strict-settlement` rejects).

## 4. System Architecture & Technical Approach
`daycount → calendar → instrument → schedule → pricer / solver / risk / curve / demand → batch`.
- **Pricing:** dirty = Σ CFₖ/(1+y/g)^(g·Tₖ); Tₖ sums each period's day-count year fraction from settlement to the payment date (QuantLib's rule); g defaults to the coupon frequency, or `yield_frequency`. Clean = dirty − accrued.
- **Coupons:** C/f per regular period (term sheet), except ACT/360 (rate × days/360); `coupon_basis` overrides.
- **Day counts:** 30/360, 30E/360, ACT/360, ACT/365F, ACT/ACT-ISDA, ACT/ACT-ICMA.
- **Solver:** price strictly decreases in yield: bracket, then Newton with bisection fallback.
- **Risk:** analytic duration, convexity, DV01, elasticity (−D·y).
- **Z-spread:** continuous zero curve, same bracketed solver; flat curve reproduces the yield price exactly.
- **Demand:** log-log least squares (Q = A·Pᵉ) and arc elasticities; × (−D·y) gives dlnQ/dlny.
- **Batch:** flat CSR-style arrays, `np.add.reduceat`; setup once per settlement date.

## 5. Invariants, Concurrency & Edge Conditions
Tested (320 tests, derandomized Hypothesis):
- dirty = clean + accrued; clean price continuous across coupon dates
- price strictly decreasing and convex in yield; yield→price→yield within 1e-9
- gap-free schedules, payments on business days, stub never above a full coupon
- ICMA / 30/360 par bond = 100; flat curve = yield price; Z-spread and demand fits round-trip
- batch = scalar for every bond; bitwise determinism across order, chunking, workers

**Edge cases:** Feb 29, month-ends, stubs, weekend/holiday rolls (3 rules), zero coupon, negative yields, prices 1–400, NaN/∞, percent coupons, unseen random books, impossible curves/demand data.

**External validation:** QuantLib to 1e-10 on 18 bonds: all 6 day counts, adjusted payments, month-end, yield compounding.

## 6. Empirical Benchmarks & Performance Metrics
100,000 synthetic bonds (seed 42; 4.2M cash flows); Python 3.12.3, NumPy 2.2.1, 1 CPU.

| Stage | Bonds/sec | vs scalar |
|---|---:|---:|
| Price, vectorized | 2.4M | ×16 |
| Risk, vectorized | 1.4M | ×20 |
| Yield solve, vectorized | 130k | ×10 |
| Setup (schedules) | 2.8k | once per day |

Single-bond p50/p99: 0.81/1.7 µs prebuilt; 198 µs/1.7 ms from an unseen term sheet. Reproduce: `make bench-full`.

## 7. Trade-Off Analysis & Scalability Limits
- **Space vs. time:** precomputed contexts make repricing pure array maths.
- **Precision vs. speed:** `fsum` for official prices, NumPy intraday.
- **At 10×:** setup (Python date maths) bottlenecks, so use more processes, daily schedule cache, then a Rust/Numba kernel; memory (~1.6 GB per 1M bonds) is bounded by `price_book_chunked`; the lockstep solver recomputes converged rows, so compact active rows.
- **Not covered:** ex-coupon/record dates, long stubs, floaters.

## 8. AI Assistance Audit Log
**Tool:** Claude (Anthropic) for code, tests and docs; verified against hand calculations, 50-digit decimals and QuantLib.
1. **Wrong discounting model:** it discounted on unadjusted dates with "whole periods + fraction" exponents. Cross-checking adjusted and month-end bonds against QuantLib exposed 3-cent gaps; times now sum day-count fractions to payment dates.
2. **Invented cash flow:** ACT/365F coupons followed actual days (92.75 in a leap year). Now the term-sheet amount, with `coupon_basis` to choose.
3. **Wrong test expectation:** it put 29 Feb 2028 in the wrong ACT/365F period; recounting showed the code was right.
4. **Unreliable reference:** the textbook annuity formula loses ~1e-10 to cancellation at tiny yields; a 50-digit `Decimal` check proved the engine right.
