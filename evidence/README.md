# Held-out evaluation

The query implementation and benchmark were frozen in `238cf4b199193ad5e4ddbffe311530d5c6fe19df` before downloading or opening the Seoul CSV. The published schema was known. The [protocol](../ACCEPTANCE.md) was committed at the start. No Seoul rows were used for calibration or feature selection. This is one external dataset in the same domain as the Washington demo. It tests exactness and performance on a different city and year. It cannot establish general performance across workloads.

[Raw samples and exact answers](seoul.json) cover 30 cases. Reproduce offline with `python benchmark.py > rerun.json` on Linux without Python optimization flags. The prepared input is the four-column [UCI projection](../data/README.md) with SHA-256 `f0735831a19d2dd2df3fe39618d05b5561d03146833677cf7753853b1a583694`.

All 8,760 hourly rows were split into facts and 365 date keys, cataloged, matched and reconstructed in order. Every field of every joined row was checked against the unsplit projection. The independent Python oracle adds directly from the original projection without the catalog, join, storage or SQL engine. SQLite uses an in-memory STRICT table loaded from the joined CSV without auxiliary indexes. The scan baseline uses the same compressed blocks with pruning, bitmap filters and bitmap reduction disabled. Each of the three execution paths agreed with the row oracle on every ordered group and integer, including empty results.

### Rental totals by season

| Hour below | Rows | Autumn | Spring | Summer | Winter |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0 | 0 | — | — | — | — |
| 1 | 365 | 56,755 | 43,298 | 82,714 | 14,866 |
| 6 | 2,190 | 178,272 | 134,179 | 268,273 | 55,938 |
| 12 | 4,380 | 571,577 | 479,027 | 749,302 | 181,390 |
| 24 | 8,760 | 1,790,002 | 1,611,909 | 2,283,234 | 487,169 |

### Query time in milliseconds

Each cell below shows the median of 21 timed calls after three warm-ups. Each round rotates the three paths to distribute ordering effects. The last two columns use the same rounds as the 128 KiB run. Build, join, file and HTTP costs are excluded. No storage or process caches were flushed. The clock is perf_counter_ns. These small timings on a shared Linux x86-64 CPU vary with scheduling. See JSON for every observation and baseline under each budget.

| Measure | Selectivity | Auto 0 KiB | Auto 8 KiB | Auto 128 KiB | Scan | SQLite |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| rentals | 0.00% | 0.0173 | 0.0134 | 0.0193 | 0.0503 | 0.5441 |
| rentals | 4.17% | 0.2211 | 0.1419 | 0.2039 | 0.1241 | 0.7006 |
| rentals | 25.00% | 0.2110 | 0.1740 | 0.1996 | 0.1249 | 1.0803 |
| rentals | 50.00% | 0.1654 | 0.2111 | 0.2715 | 0.2306 | 1.8664 |
| rentals | 100.00% | 0.3064 | 0.1861 | 0.2213 | 0.1566 | 2.5055 |
| hour | 0.00% | 0.0153 | 0.0097 | 0.0090 | 0.0319 | 0.3774 |
| hour | 4.17% | 0.0911 | 0.0843 | 0.0707 | 0.1026 | 0.6268 |
| hour | 25.00% | 0.1764 | 0.1475 | 0.0865 | 0.1242 | 0.8031 |
| hour | 50.00% | 0.1885 | 0.1926 | 0.1212 | 0.1984 | 1.4749 |
| hour | 100.00% | 0.3755 | 0.3571 | 0.1721 | 0.2780 | 2.3939 |

The automatic path had a lower median than SQLite in 30 of 30 cases and than scan in 13 of 30. Rental ranges were too wide for bit planes. The rental query used vectors on every nonempty block, so additional indexes gave no reliable benefit. At 25% selectivity and 128 KiB it took 0.200 ms against 0.125 ms for scan. The second measure sums the hour numbers solely to exercise narrow integers. For nonempty selections, it used three vector blocks with zero budget, two bitmap blocks plus a vector block at 8 KiB, and three bitmap blocks at 128 KiB. With half the rows selected, those medians were 0.189, 0.193 and 0.121 ms. More budget did not guarantee a faster query.

### Memory and setup

| Projection | Payload bytes | Budget KiB | Reserved bytes | Index objects in bytes |
| --- | ---: | ---: | ---: | ---: |
| Season, rentals, hour | 38,433 | 0 | 0 | 0 |
| Season, rentals, hour | 38,433 | 8 or 128 | 6,656 | 2,528 |
| Season, hour | 19,794 | 0 | 0 | 0 |
| Season, hour | 19,794 | 8 | 7,876 | 4,868 |
| Season, hour | 19,794 | 128 | 14,244 | 8,980 |

The optional index reservation stayed within budget in every case. Object accounting uses CPython getsizeof for index structures, excluding shared text keys. Logical payload includes codes, validity bits, label lengths and values, and numeric bases. Neither figure measures the whole process. Peak RSS for the entire benchmark including the oracle, SQLite, and parsed rows was 44,632 KiB. Preparation including cataloging, reconciliation and reconstruction took 211.14 ms, SQLite load 24.32 ms and projected column builds 5.48–17.72 ms. Builds are single observations. Interactive runs rebuild columns and verify against SQL, so isolated kernel timings cannot be interpreted as end-to-end latency.
