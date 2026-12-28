# Release gates

One local workbench. Import two UTF-8 CSV datasets, pin immutable versions, inspect schema drift and audit a many-to-one join. Resolve duplicate lookup keys explicitly or quarantine them. Preserve or hold unmatched facts. Query the audited rows with one optional grouping and one optional predicate. Export a deterministic archive with original fingerprints, row parents, exceptions, query, plan and results. Replay from the exact originals after catalog changes. Reject tampering. No remote service, arbitrary SQL, distributed processing or general ETL.

Required checks

* Agree exactly on ordered groups, nulls and integer results with SQLite before export. Check join independently, including dirty keys. Test rollback, schema drift, replay, invalid requests and overflow boundaries.
* Exercise real browser uploads, joins, queries, export, reload and narrow layout against a fresh catalog. Test a clean source extraction and a fresh Git bundle clone.
* Freeze execution and benchmark protocol before opening the external Seoul hourly CSV. Hold that entire dataset out from development. Split facts from a date lookup containing season. Check reconstruction against the unsplit original. Sum hourly rentals by joined season at hours below 0, 1, 6, 12 and 24 with optional index budgets 0, 8 and 128 KiB. Include an additional bounded integer sum (hour by season) for bit-plane coverage if rentals have too wide a range. Compare auto, forced scan, and SQLite without auxiliary indexes. Use warm repeated medians, publish actual values, timing samples, build costs, logical and reserved memory, and losses. No speed threshold or calibration on holdout.
