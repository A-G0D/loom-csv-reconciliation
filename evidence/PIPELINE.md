# Import through verified ZIP

**Median paired time fell by 25.6% from import through export, and by 14.1% including fresh service startup.** All 72 trials matched the independent SQLite answers, selected counts, joined records and parent positions. Performance varied on this shared Linux x86-64 host. The new pipeline finished sooner in 32 of 36 pairs, and the full cold run in 29 of 36. No claim of general speedup follows from one dataset.

[Paired observations](pipeline.json) · [Protocol](PIPELINE_PROTOCOL.md) · [Data and rights](../data/ENERGY.md)

## What changed

In a Washington development run, both inputs were profiled at import, audit, join and export. The new service computes a SHA-256 over the complete CSV every time but reuses the last two successful profile summaries. Serialized copies isolate callers. Changing a single byte changes the key. A two-input test now observes two full scans instead of eight. Eviction, invalid inputs, BOM and line endings, damaged source bytes and historical receipts are tested. Neither joined results nor query answers are reused to skip export verification.

The full pipeline still builds the joined relation, runs SQL checks, encodes the projection, checks all groups against SQLite, maps parents, then repeats verification for export. The earlier release embeds source fingerprints in receipts. An actual catalog and ZIP exported at ae3e0e2 were replayed by this build after adding newer versions to both datasets. The resulting ZIP was byte-identical. Historic runs preserve their original source identities. Unknown code fingerprints fail verification.

## Costs and limitations

Here are medians across 36 observations per build in milliseconds. Component medians need not add up. Paired savings above use the median of (prior − new) / prior for matching case and trial, which differs from dividing the column medians.

| Stage | Prior | New |
| --- | ---: | ---: |
| Startup including sample catalog | 612.20 | 574.42 |
| Imports and version reads | 163.94 | 186.50 |
| Audit | 138.20 | 53.50 |
| Join including SQL pair check | 203.29 | 95.74 |
| Query request including builds, checks and run record | 152.11 | 146.05 |
| Export replay, ZIP, download and sync | 477.86 | 360.76 |
| Import through sync | 1,146.31 | 804.87 |
| Cold start through sync | 1,766.90 | 1,400.13 |

Initial import was slower by the pooled median. The largest consistent savings came from avoiding redundant profile scans on audit and join. The query request itself was slower in 22 of 36 pairs. It now also estimates base memory. Median compressed warm kernel time was 0.492 ms in each build. In the new build, first projection and index construction took 32.87 ms, SQLite reference load 51.51 ms and warm SQLite aggregation 3.65 ms. Those costs are nested within the request. Export remains the largest post-startup stage.

For the simpler task of getting an aggregate alone, the independent SQLite path took a median 49.55 ms to parse and load the two active CSVs and 4.03 ms for one join and grouped sum. That path has no catalog, schema history, review, lineage, HTTP, repeated verification or ZIP output. The benchmark does not show a full-workflow advantage over bare SQL.

## Memory in bytes

| Index budget | Data payload | Logical index | Combined logical | Estimated base objects | Index objects | Index reservation |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 86,666 | 0 | 86,666 | 96,094–96,102 | 0 | 0 |
| 131,072 | 86,666 | 37,099 | 123,765 | 96,150–96,158 | 39,176 | 52,584 |

Base objects cover the projected table, containers, columns, validity bits, labels and owned array storage. The estimate deduplicates base objects by identity and charges optional indexes separately. Shared references can overlap. Logical and object figures are alternative views. No reservation caps total RAM. Active inputs were 390,513 and 457,772 bytes in v1 and v2. Joined CSVs alone were 921,314 and 1,106,718 bytes. Parsed records, SQLite, code, temporary objects and ZIP buffers also consume memory.

Median Linux service peak RSS was 65.27 MiB before and 65.32 MiB after. The new range was 60.71–69.64 MiB, including startup and seeded demo data. This is no material reduction. The client, external SQL oracle, browser and OS file cache are outside service RSS. Peaks are process high-water marks, not sums of component estimates.

## Method and reproduction

Protocol 2da6838, code 7417d6e and harness 66a23e5 preceded download of UCI 374. Only the published schema was known. Each case uses all 19,735 ten-minute readings from one building. The independent oracle loads the two fixture CSVs directly into separate STRICT SQLite tables, runs its own join and sum, and verifies each downloaded row and its source and group positions. The normalized fixture generation is shared, so this check cannot detect every preprocessing mistake. v2 simulates a revision by reordering fields, renaming appliances to wh, changing minute from integer to text, adding lights and revising the date lookup. The underlying observations are identical. The two schemas are not independent samples.

Five thresholds and one zero-budget repeat across two revisions give 12 cases. Each has three pairs in alternating order. Every trial launches a separate service with a fresh on-disk catalog on loopback. v2 includes importing v1 first. Timed work includes CSV reads, JSON, HTTP, all service operations, export and file fsync. Fixture creation, browser rendering and the harness's subsequent external verification are excluded. Cold means a new process and catalog. OS caches are not dropped. Startup also includes the standard Washington seed. The browser is tested separately.

Run on Linux with CPython 3.12 and NumPy 2.3.5. Recorded Python was 3.12.14 and SQLite was 3.53.1. The prior source can be checked out from the accompanying bundle. From its cloned repository run

```sh
git worktree add --detach ../loom-prior ae3e0e2
python pipeline_benchmark.py --baseline ../loom-prior > rerun.json
```

From the ZIP alone, use `python pipeline_benchmark.py --trials 1 > check.json` to verify all 12 current cases. Exact results should agree. Timings, memory and file sizes may vary.

## Timings by case

All times in milliseconds. Each entry is the median of three runs. Pipeline starts after startup. Build is nested in Query, which includes validation and reference checks. Export includes full replay, compression, download and sync. Direct SQL includes the independent join and aggregation on loaded tables.

| Schema | Hour below | Budget KiB | Rows selected | Prior pipeline | New pipeline | New cold | Build | Query | Export | Direct SQL |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v1 | 0 | 128 | 0 | 1005.93 | 637.73 | 1118.37 | 29.25 | 109.13 | 277.89 | 0.59 |
| v2 | 0 | 128 | 0 | 859.48 | 792.61 | 1270.53 | 38.33 | 119.26 | 323.20 | 0.78 |
| v1 | 1 | 128 | 822 | 1738.11 | 797.24 | 1749.33 | 30.42 | 138.47 | 399.25 | 1.96 |
| v2 | 1 | 128 | 822 | 1663.41 | 1413.43 | 2191.98 | 56.56 | 223.81 | 418.78 | 1.14 |
| v1 | 5 | 128 | 4,110 | 876.50 | 774.83 | 1371.07 | 37.90 | 145.83 | 337.51 | 3.37 |
| v2 | 5 | 128 | 4,110 | 1326.00 | 986.72 | 1591.26 | 30.22 | 152.48 | 387.95 | 3.28 |
| v1 | 13 | 128 | 10,686 | 948.16 | 810.20 | 1325.67 | 25.71 | 140.71 | 366.88 | 6.20 |
| v2 | 13 | 128 | 10,686 | 1190.65 | 768.26 | 1118.95 | 27.58 | 117.32 | 307.73 | 4.28 |
| v1 | 24 | 128 | 19,735 | 1105.54 | 784.93 | 1238.61 | 30.71 | 164.61 | 317.37 | 8.66 |
| v2 | 24 | 128 | 19,735 | 1522.87 | 1162.69 | 1869.86 | 55.29 | 235.05 | 445.12 | 9.93 |
| v1 | 13 | 0 | 10,686 | 1035.95 | 737.64 | 1429.20 | 33.91 | 146.27 | 335.03 | 4.72 |
| v2 | 13 | 0 | 10,686 | 1219.72 | 1003.86 | 1563.11 | 28.15 | 147.48 | 405.27 | 8.45 |

## Shared exact answers in Wh

Both schema versions and both builds matched the independent SQL result. Missing groups on empty input are shown with dashes.

| Hour below | Selectivity | Mon | Tue | Wed | Thu | Fri | Sat | Sun | Total |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 0.00% | — | — | — | — | — | — | — | — |
| 1 | 4.17% | 6,120 | 7,930 | 6,250 | 5,910 | 5,880 | 5,600 | 5,700 | 43,390 |
| 5 | 20.83% | 29,410 | 32,080 | 30,550 | 28,940 | 29,320 | 27,430 | 28,410 | 206,140 |
| 13 | 54.15% | 127,150 | 106,190 | 111,050 | 113,940 | 147,790 | 126,980 | 122,560 | 855,660 |
| 24 | 100.00% | 309,610 | 250,920 | 259,000 | 260,450 | 297,650 | 290,690 | 259,690 | 1,928,010 |
