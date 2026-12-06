# Defense notes: what to understand before the live defense

These notes are for you, not the submission. Read them, then delete this file
before the final commit or fold the useful bits into SUBMISSION.md.

## 1. Why day counts matter
The same two dates give different "years" depending on the convention. 15 Jan to
15 Jul 2025 is 181 actual days:
- 30/360 → 180/360 = 0.5000
- ACT/360 → 181/360 = 0.5028
- ACT/365F → 181/365 = 0.4959
On ₹100 crore at 8%, the gap between ACT/360 and ACT/365F is about ₹2.8 lakh of
interest. That is why "high precision" starts with dates, not decimals.

## 2. ICMA vs ISDA (likely question)
- **ACT/ACT-ICMA**: days ÷ (frequency × days in the coupon period). It needs to know
  the coupon period, so every regular coupon is exactly C/f. It's used by US Treasuries
  and most government bonds.
- **ACT/ACT-ISDA**: splits the time at 1 January, counting leap-year days over 366 and
  others over 365. It needs no coupon period. It's used in swaps.

## 3. Why generate backward from maturity?
Maturity is fixed in every term sheet; issue dates are often irregular (bonds
are issued whenever the deal closes). Walking backward puts the irregular
"stub" at the front, which is market standard.

## 4. The drift bug, and why we anchor to maturity
If you step 6 months at a time: 31 Aug → 28 Feb → 28 Aug, and you've lost 3 days
forever. We compute every date as `maturity − k × 6 months` instead, so there is
no accumulated error. There's a test for this (`TestEndOfMonth`).

## 5. MODIFIED_FOLLOWING
"Roll to the next business day, unless that takes you into next month, then roll
back." Sat 31 Oct 2026 → Fri 30 Oct (not Mon 2 Nov). This stops month-end
coupons from slipping into the next month's accounting.

## 6. Why validation reports all errors at once
A CSV with 10,000 bonds and a bad row should tell the user everything wrong with
that row in one pass, and point to the line number (`bad.csv:3`).

## 7. What property-based testing is
Instead of only writing "this input gives that output", you state a rule
("payment dates are always business days") and Hypothesis generates hundreds of
random bonds trying to break it. `derandomize=True` makes it deterministic, so a
failure on your laptop fails identically in Docker.

## 8. A real bug caught while building (use in the AI audit log if you like)
The first version of the ACT/365F test expected the 2028–2029 coupon to include
29 Feb. Wrong: the period 15 Mar 2027 → 15 Mar 2028 contains 29 Feb 2028. The
code was right and the test's expectation was wrong. This is a good example of
why hand-computing the expected value matters, and of the fact that AI-written tests can be
confidently wrong.

## (Part 2 below)
`pricer.py` (dirty price, accrued, clean price) uses
`coupon_period_containing()` and `future_cash_flows()` from this part.

---

# Part 2: pricing, yield, risk

## 9. Dirty vs. clean, in one sentence
Dirty is what you actually pay (the present value of everything you'll receive). Clean = dirty
minus the slice of the next coupon the seller already earned. Markets quote clean
because it doesn't jump every coupon date, so you can compare prices day to day.

## 10. Why `w + k` as the exponent?
Discounting counts in coupon periods. If 0.3 of the current period is left, the next
coupon is 0.3 periods away, the one after is 1.3, then 2.3, and so on. `w` uses the bond's own day
count, which is why ICMA/30-360 match QuantLib exactly.

## 11. Why Newton + bisection (likely question)
Newton is fast (each step roughly doubles the correct digits) but can overshoot, for example
at deep-discount prices or with a bad starting guess. Bisection is slow but cannot fail. We keep a
bracket [lo, hi] where the answer must lie; if Newton's step stays inside it we take it,
otherwise we bisect. The result is Newton's speed with bisection's guarantee. It typically takes
3–5 iterations.

## 12. Why the solver always has exactly one answer
Every cash flow is positive and every discount time is positive, so price strictly
falls as yield rises: a smooth one-way curve from infinity (y → −f) down to 0 (y → ∞).
Any positive price therefore meets it exactly once.

## 13. Duration vs. DV01 vs. elasticity
- Modified duration 3.76 means a 1% yield rise gives roughly a 3.76% price fall.
- DV01 0.0378 means a 0.01% yield rise costs 0.0378 per 100 face. On ₹100 crore, that's about ₹3.8 lakh.
- Convexity: duration is a straight-line estimate and the real curve bends; convexity
  is the bend. Price change ≈ −D·Δy + ½·C·Δy².
- Elasticity (−D·y) is the economist's version. We report it because the brief
  literally says "price elasticity".

## 14. Why `math.fsum` and `log1p`?
Ordinary `sum()` loses digits when adding many numbers of different sizes; `fsum`
is exactly rounded. `log1p(x)` is accurate when x is tiny (e.g. y/f = 0.00005), while
`log(1 + x)` loses digits there.

## 15. Three real catches while building Part 2 (AI audit log material)
1. **The textbook formula was the imprecise one.** I first tested against the closed-form
   annuity formula. At y = 0.01% it disagreed with the engine by 9e-11. A 50-digit
   decimal calculation showed the engine was right; the closed form loses digits by
   subtracting two nearly equal numbers. We now test against the 50-digit reference.
2. **Hypothesis found a 30/360 edge case.** A bond settling on 30 Jan with the final payment
   on 31 Jan has *zero* days left under 30/360, so price can't depend on yield and the
   solver would have failed confusingly. It now raises a clear "yield is undefined" error,
   and there's a test for it.
3. **The QuantLib mismatch was my reference setup, not the engine.** The zero-coupon bond first
   disagreed with QuantLib. The cause: our engine applies the end-of-month rule (maturity
   30 June is a month end, so coupons fall on 31 Dec), but I hadn't told QuantLib to do the same.
   With the same rule, they agree to 12 decimal places.

## (Part 3 below)
Vectorized NumPy batch pricing plus benchmarks (bonds/sec, p50/p99 latency).

---

# Part 3: batch engine and benchmarks

## 16. The one idea behind the speed
Term sheets barely change; yields change every second. So we do the slow work (dates,
schedules) once and store the results as plain numbers in NumPy arrays. Then
repricing 100,000 bonds is a few array operations in C instead of 100,000 Python loops.

## 17. Why a flat array and not a matrix (likely question)
First version: a matrix with one row per bond and one column per cash flow. Problem:
one 30-year monthly bond has 360 flows, so *every* row got 360 columns, while most
bonds have ~30. About 90% of the work was multiplying zeros, and it was only 2× faster than
plain Python. Fix: put every cash flow in one long array, remember where each bond
starts (`offsets`), and let `np.add.reduceat` sum each bond's slice. Same answers, now
16× faster. Say this story in the defense; it shows you measured instead of assumed.

## 18. Why keep the slow scalar engine?
It's the reference. It uses `math.fsum` (exactly rounded). The fast engine must match it
for every bond, and tests enforce that. Max difference observed: 6e-14 per 100 face.

## 19. Vectorized Newton: how do you solve 100k equations at once?
The same safeguarded Newton as before, run on every row in lockstep. Each iteration,
rows whose Newton step stays inside their bracket take it; the rest bisect. Rows that
have converged stop changing. All 100k bonds are done in ~12 iterations.

## 20. Honest benchmarking (they may probe this)
- "Best of 3" timing removes OS noise.
- The latency test first clears the schedule cache and prices a *never-seen* bond each
  call. My first version re-priced the same cached bond and reported 18 µs, which was flattering
  and wrong. The honest number is 81 µs p50.
- The machine (CPU count, Python, NumPy) is written next to the results.
- The scalar loop is timed on a 20k subset because it's slow; rates are per bond, so that's fair.

## 21. Profiling found the real bottleneck
Before guessing, I profiled. The schedule was generated 3× per bond, and Python's
`calendar.monthrange` was slow (it also computes a weekday we never use). Fix: cache
schedules per bond (Bond is immutable, so it's safe to use as a cache key) and use a
12-entry month-length table. Setup went from 3.5k to 5.6k bonds/sec, and parallelising
over processes gives ~9.9k on 2 cores (more on bigger machines).

## 22. If they ask "what would you do at 10× scale?"
1. Setup: more processes now; later, rewrite schedule generation in Rust/Numba.
2. Memory: stream the book in chunks (`price_book_chunked`), already built.
3. Solver: drop converged rows from the active set each iteration.
4. Precision vs speed: keep fsum for end-of-day official prices, vectorized for intraday.

## 23. Part 4: why these choices
- **Hash-locked deps:** the brief says unpinned dependencies mean instant failure. Pinning versions isn't
  enough, because a package can be re-uploaded. Hashes make the build fail instead of silently changing.
  Hashes are included for both Intel/AMD and Apple-Silicon Linux, so Docker works on either.
- **Run as non-root:** standard container hygiene, which costs nothing.
- **Out-of-sample:** they will run your code on their data. `make run BONDS=... QUOTES=...` and the
  Docker `-e BONDS=...` path exist for exactly that. `make stress` proves it works on books
  it has never seen.
- **Why reject `7.5` as a coupon instead of guessing 7.5%?** A pricing engine that guesses is
  dangerous. A loud error is safer than a silently wrong price.

---

# FINAL SUBMISSION CHECKLIST (deadline Sunday 5:00 PM IST; aim for 4:00 PM)

1. **Run it locally:** `pip install -r requirements-dev.txt && make run` should show 224 passing.
2. **Docker on your laptop:** `docker build -t yubi-bond-engine . && docker run --rm yubi-bond-engine`
3. **Pin the base image:** `sh scripts/pin_base_image.sh` (rewrites the `FROM` line with a sha256 digest),
   then rebuild once to confirm.
4. **Fill in SUBMISSION.md:** your full name, roll number and repo URL (leave the SHA for step 7).
5. **Delete this file:** `rm DEFENSE_NOTES.md` (keep a copy outside the repo to study).
6. **Create the GitHub repo:** public, named `yubi-challenge-bond-engine`.
   ```
   git init && git add . && git commit -m "Bond pricing engine"
   git branch -M main
   git remote add origin https://github.com/<you>/yubi-challenge-bond-engine.git
   git push -u origin main
   ```
7. **The SHA:** a commit can't contain its own hash (adding the hash changes the commit). So:
   copy the SHA from step 6 (`git rev-parse HEAD`), put it in SUBMISSION.md, run
   `make check-submission` (must say "Ready to submit"), then commit and push again.
   **Give the coordinator the SHA of this final commit** (`git rev-parse HEAD` again). The SHA inside
   SUBMISSION.md names the code commit; the one you submit includes the write-up too. Both are before
   the deadline, and nothing changes after.
8. **Verify from a clean clone:** `git clone <url> /tmp/x && cd /tmp/x && make run`
9. **Send the coordinator:** full name and roll number; "Problem 1 – High-Precision Bond Pricing Engine";
   repo URL; final SHA.
10. **Do not push anything after 5:00 PM.**
