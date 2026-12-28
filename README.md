# Loom

Loom is a single-user CPU workbench for reconciling two CSV versions and checking a grouped query against SQLite. Start with the Washington sample or import your own data. Each run links aggregate groups to the exact source records that survived the join.

## Start

Use CPython 3.12 with SQLite 3.37+ including FTS5 and a current Chromium browser. The release was tested on Linux x86-64. Run from the extracted directory.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python service.py
```

Open [127.0.0.1:8768](http://127.0.0.1:8768/). Use `--port 8769` for a busy port and `--db /path/to/catalog.sqlite` for a separate workspace. Stop with Ctrl+C. The only runtime dependency outside Python is NumPy. No network access is needed after installation.

## What changed in this milestone

Repeated profiling now reuses the last two successfully validated profiles by SHA-256 of the original bytes. Each lookup still hashes the complete input. The process keeps small serialized summaries, and the cache retains no raw records. Each use gets an independent object. Replay still reads the pinned originals, rebuilds the join and query, checks SQLite and verifies every output. See the [end-to-end benchmark](evidence/PIPELINE.md) for cold startup, import through synced ZIP, measured peak service memory and paired comparisons against the previous build.

**Storage and build costs** reports both the logical size of projected data plus indexes and estimated Python/NumPy object sizes. The latter counts distinct reachable base objects with sys.getsizeof, including owned array storage. Index objects are charged separately and can share references. Neither is the full working set.

## A first run

The initial view joins 17,379 hourly records to 731 calendar dates. The 2012 filter keeps 8,734 rows. Look for Friday with **305,784 rides** in both columns. At 128 KiB, two blocks are skipped and three use bitmap sums. Change the index budget to zero and run again. The same groups use vector reductions. Compare the build costs and warm timings separately.

1. Choose **Import CSV**. Give your transactions a title and choose **Use as facts**. Import the dimension and choose **Use as lookup**. You can also search the catalog by table or field and open **View versions**. Each source card links to its pinned profile through the short hash.
2. Choose keys and matching policy. **Audit join** reports missing keys, ambiguous facts and extra rows that an unrestricted join would produce. Select one lookup row for each repeated key or hold it. **Build joined table** checks row pairs with SQLite. Inspect the first ten joined records and exceptions in **Row lineage**.
3. Select count, sum, minimum or maximum. Optionally group and filter. **Run query** validates the entire ordered answer against a separate SQLite aggregate. The page displays up to 100 groups. The complete answer is in **Export run**.
4. Under **Catalog**, use **Add version** and inspect the difference from its predecessor. Existing runs still use the earlier bytes. **Run history** lists the last 25 distinct recipes by first insertion. **Replay & verify** rebuilds the relation, plan, aggregates and manifest. Refresh restores the most recently inserted run. Unsaved selections are transient.

## Export and verification

Exports include **all joined rows**, even those excluded by a query predicate. The ZIP contains no complete copies of the original files. Keep both originals or retrieve their exact versions with **Save CSV**. All positions are one-based logical records excluding the header and skipped empty lines.

| Entry | Meaning |
| --- | --- |
| joined.csv | Audited table before filtering |
| parents.csv | One line per joined row in order. Fact and optional lookup positions, plus the result group position if selected |
| exceptions.csv | Every excluded input position and reason, including unused lookup rows |
| results.csv | All groups in ascending order with null first. An empty field represents null |
| reference.json | Independent SQLite key and value pairs, using JSON null and exact integers |
| manifest.json | Input and schema SHA-256, version pins, join policy, duplicate choices, projection, plan, query, code and payload digests |
| NOTICE.md | Sample and benchmark data attributions |

Use this release with the two originals in fact, lookup order.

```sh
python workflow.py run.zip facts.csv lookup.csv
```

Verification reconstructs all seven entries and prints the manifest SHA-256. Compare it with **Run fingerprint**. Timing observations are excluded because they vary. Input bytes and notices must match. Newly recorded runs pin the current seven processing modules. Replay also recognizes the exact code fingerprint set from ae3e0e2. For such receipts it reruns the current implementation and accepts the prior identity only when the reconstructed manifest with those original fingerprints matches the expected digest. No archived code is executed. ZIP compression may vary by implementation. SHA-256 here checks consistency. An actor who can rewrite an archive and its expected fingerprint can replace both.

## Behavior and limits

* Local trusted use only. One request at a time on IPv4 loopback. No accounts or encryption. The server stores full source bytes and run recipes in loom.sqlite. Stop the server before backing up this file. Keep the database, exports and original files private. Only import data you have rights to use. When opening untrusted CSV, disable spreadsheet formula evaluation and import as text.
* UTF-8 with optional BOM, commas and CSV double quotes. Each input allows 4 MiB, 100,000 rows, 500,000 cells, 16 printable trimmed headers of up to 72 characters, and 4,096 characters per field. Duplicate case-folded headers, NULs, wrong row widths and Python strict CSV parser errors stop import. Original hashes include encoding marks and line endings. Only identical consecutive versions of a given dataset are blocked. A stale version update rolls back.
* Empty cells are null. Every other value is preserved. A numeric column must contain at least one nonempty cell and every nonempty value must be a canonical signed integer in ±10¹². Leading zeros, plus signs, decimals, padded numbers and larger IDs stay text. Profile types use every row. Schema hashes cover ordered name and type pairs. Absolute sums stay within 10¹⁷. The browser receives exact integer strings.
* A blank or whitespace-only key never matches. Literal NA is a key. Optional trim and Unicode case folding affect comparisons only. Repeated fact keys are allowed. Each repeated lookup key consumes a decision in first-occurrence order. Zero holds the key. Otherwise the choice is a lookup row number. Missing matches are retained with null lookup values or held. Lookup fields have a lookup. prefix. Joins are limited to one million cells and 12 million characters. An entirely held result stops before query.
* One predicate and one grouping at most. Text supports equality, inequality and null checks. Integer columns also allow ranges. Count includes all selected rows. Numeric aggregates ignore nulls. Empty ungrouped count is zero, other empty aggregates are null. At most 10,000 groups.
* Each run builds only the required columns in blocks of 4,096 rows, using dictionary, offset or delta encoding. Optional group masks, filter masks and narrow integer bit planes share a per-query budget of 0–8 MiB. **This budget covers optional indexes only.** Parsed inputs, joined rows, SQLite, base vectors, temporaries and export buffers require additional RAM. An unfiltered count uses the first column to establish lengths. Block bounds can skip data even at zero budget. Full eligible dictionary blocks use Strata's inherited selectivity model. It can choose a slower path.
* SQL checks use the same validated types and key normalization. They independently check row matching and aggregation. The external benchmark also compares against a direct Python calculation from unsplit records. The service performs reference checks on every query, so warm timings exclude much of the interactive cost.

## Reproduce the checks

```sh
python -m unittest -v
python benchmark.py > rerun.json
```

For browser tests use a separate environment with Playwright Python 1.62.0 and an existing Chromium installation. No browser binaries are bundled. From that environment run

```sh
python tests/browser.py --python "$PWD/.venv/bin/python" --chromium /usr/bin/chromium
```

The browser harness starts a new loopback service, uses a temporary database and headless browser, checks invalid and valid uploads, duplicate decisions, drift, narrow layout, history, export and independent CLI replay. The [acceptance scope](ACCEPTANCE.md), [held-out timings and exact totals](evidence/README.md), [software provenance](PROVENANCE.md) and [data licenses](data/README.md) accompany the source.

Loom software is MIT licensed. Retain LICENSE, notices/ and applicable data attribution.
