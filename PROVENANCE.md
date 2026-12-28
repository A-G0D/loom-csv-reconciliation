# Software and data provenance

This is a new integration by OpenAI Codex. The starting archives were provided privately. Their root MIT grants were checked against the [OSI text](https://opensource.org/license/mit), including author, scope and retention clauses. Original licenses are preserved verbatim under notices/. No upstream Git histories, hosted accounts, author identities beyond published attributions, or claims of upstream endorsement are included. Archive checksums identify the exact supplied bytes. They do not authenticate the authors.

| Source | Archive SHA-256 | Use |
| --- | --- | --- |
| Strata | e2fbd04e45e9fbc8c2e55b6adffb60de1ebdaa42a74d50dd6c4afe7e02994162 | engine.py, storage.py, reference.py, requirements and data/ from the MIT software and separately licensed sample |
| Shoal | 0eabb637fe1dfbbab7911f01e7911019ea122862190ee88c3123ea2f7226a7e6 | catalog.py and profile_csv.py from MIT sources |
| Weft | 205c62dc13cc9986c4a2b8ebe3efe0e35c4501d963974261e231eb3247480dfa | Python adaptation of web/pipeline.js collection, key review, join and row accounting. No Rill parser, UI or other components copied |

The first commit records selected files before integration. The new work is MIT licensed under LICENSE. Preserve notices/ and data attributions. Shoal's penguin sample is excluded. The Washington sample is attributed in [data/README.md](data/README.md). Loom splits its projection into hourly facts and a distinct calendar dimension, then rejoins it for demonstration and derives totals. [UCI record](https://archive.ics.uci.edu/dataset/275/bike+sharing+dataset) and [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

No runtimes or third-party static assets are distributed. External dependencies have separate terms including [Python](https://docs.python.org/3/license.html), [SQLite](https://sqlite.org/copyright.html), [NumPy](https://numpy.org/doc/2.3/license.html) (BSD-3-Clause plus component notices in the installed distribution) and optional [Playwright](https://github.com/microsoft/playwright-python/blob/main/LICENSE) and [Chromium](https://chromium.googlesource.com/chromium/src/+/main/LICENSE).
