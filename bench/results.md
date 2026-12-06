# Benchmark results

100,000 synthetic bonds (seed 42), 4,217,461 cash flows in total. Python 3.12.3, NumPy 2.2.1, 1 CPUs, Linux-6.18.44-fc-v1252-x86_64-with-glibc2.39.

| Stage | Bonds/sec | Time | Note |
|---|---:|---:|---|
| context build, 1 process | 2,789 | 35.853s for 100,000 | one-off per settlement date |
| pack into arrays (once) | 151,071 | 0.662s for 100,000 |  |
| price, scalar loop | 144,445 | 0.138s for 20,000 |  |
| price, vectorized | 2,355,943 | 0.042s for 100,000 |  |
| risk (dur/conv/DV01), scalar loop | 72,231 | 0.277s for 20,000 |  |
| risk (dur/conv/DV01), vectorized | 1,415,288 | 0.071s for 100,000 |  |
| yield solve, scalar loop | 12,986 | 0.385s for 5,000 |  |
| yield solve, vectorized | 129,722 | 0.771s for 100,000 | 12 lockstep iterations |

| Single-bond latency | p50 | p99 |
|---|---:|---:|
| Price, prebuilt context | 0.81 µs | 1.71 µs |
| Price, from term sheet | 197.82 µs | 1741.58 µs |

Vectorized speed-up: **price ×16**, **yield solve ×10**.  
Max vectorized-vs-scalar price difference: 5.7e-14 per 100 face. Max yield round-trip error: 2.2e-14.
