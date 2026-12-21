# Databricks Performance Toolkit

A performance and cost advisor for Databricks lakehouse workloads. It reads what your workspace already records (Delta
table details, `system.query.history`, `system.compute.node_timeline`) and produces a ranked review with
ready-to-run SQL:

- **Liquid Clustering keys from real query patterns.** It parses query history with [sqlglot](https://github.com/tobymao/sqlglot), resolves table aliases and CTEs, and weights each filter or join column by the bytes those queries scanned.
- **Partitioned-to-clustered migrations, compaction (OPTIMIZE), VACUUM**, and schema-level **predictive optimization**.
- **Cluster right-sizing** from p95 CPU and memory, with an estimated $/month, plus Photon, runtime and auto-termination checks.

> **Reference implementation.** This is a from-scratch, open-source rebuild of the tuning playbook I applied to
> production Databricks platforms (Liquid Clustering, Auto-Optimize, Predictive I/O, cluster tuning). It contains no
> employer code or data. The examples are synthetic, and cost figures use illustrative list prices.

## How it works

```mermaid
flowchart LR
    QH[system.query.history] --> P[sqlglot parser<br/>filter/join columns<br/>weighted by bytes read]
    DD[DESCRIBE DETAIL / HISTORY] --> TA[Table advisor]
    P --> TA
    NT[system.compute.node_timeline] --> CA[Cluster advisor]
    BU[system.billing.usage<br/>+ list_prices] --> CA
    TA --> R[Ranked report<br/>+ SQL action script]
    CA --> R
```

| Check | Rule (defaults, all configurable) | Action |
|---|---|---|
| Clustering keys | Table ≥ 1 GB; columns each carrying ≥ 10 % of predicate scan weight, max 4; skipped if existing keys already cover them | `ALTER TABLE … CLUSTER BY` + `OPTIMIZE … FULL` |
| Partitioned table | Same, but table is partitioned | `CREATE OR REPLACE TABLE … CLUSTER BY … AS SELECT *` |
| Small files | Average file < 32 MB | `OPTIMIZE` (and suggest `optimizeWrite`) |
| VACUUM | Not run in 7 days, no predictive optimization | `VACUUM` |
| Predictive optimization | Any table in the schema needs manual maintenance | `ALTER SCHEMA … ENABLE PREDICTIVE OPTIMIZATION` |
| Right-sizing | p95 CPU < 42 % and memory < 50 % → scale max workers to land p95 at 70 % | Estimated $/month saved |
| Saturation | p95 CPU ≥ 90 % | Scale up, check skew |
| Photon / runtime / idle | Photon off; runtime < 14.3 LTS; all-purpose auto-termination > 30 min | Advice |

Join keys count half as much as filters, because they help data skipping less often. Unqualified columns in
multi-table queries are skipped rather than guessed.

## Quickstart

```bash
pip install -e ".[dev]"
pytest -q
dbxperf analyze --tables examples/tables.json --queries examples/query_history.json \
                --clusters examples/clusters.json --sql actions.sql
```

Example output (abridged):

```
12 recommendation(s). Estimated compute savings: $542/month
| HIGH   | layout     | main.sales.orders      | Replace partitioning by ingest_date with Liquid Clustering on (customer_id, order_date, status) |
| HIGH   | layout     | main.sales.order_items | Enable Liquid Clustering on (order_date, store_id) |
| MEDIUM | compute    | etl-nightly            | Right-size: max workers 24 -> 11 | 542 |
| MEDIUM | compaction | main.sales.orders      | Compact 48,210 files (avg 18.1 MB) |
```

## On Databricks

- [`sql/`](sql/) has the system-table queries that produce the inputs: expensive queries, cost by cluster and job at list price, and cluster utilization.
- [`notebooks/collect_and_analyze.py`](notebooks/collect_and_analyze.py) collects table statistics for chosen schemas and prints the report and action script. **Nothing is executed automatically.** Every statement is for review.
- For real costs, replace the illustrative `PriceBook` defaults with your rates from `system.billing.list_prices`.

## Layout

```
src/dbxperf/
  query_usage.py        sqlglot-based predicate extraction + scan weighting
  advisor/tables.py     clustering, compaction, vacuum, predictive optimization
  advisor/clusters.py   right-sizing, Photon, runtime, auto-termination, PriceBook
  report.py, cli.py
sql/                    system table queries
notebooks/              Databricks notebook (source format)
examples/               synthetic table, query and cluster statistics
```

## License

MIT
