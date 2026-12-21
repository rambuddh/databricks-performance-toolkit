import json

from dbxperf.advisor import ClusterAdvisor, PriceBook, TableAdvisor
from dbxperf.cli import main
from dbxperf.models import ClusterStats, Severity, TableStats

GB = 1024 ** 3


def by_cat(recs, cat):
    return [r for r in recs if r.category == cat]


def test_clustering_keys_take_top_share_and_cap():
    adv = TableAdvisor(max_cluster_keys=2, min_key_share=0.1)
    assert adv.clustering_keys({"a": 50, "b": 30, "c": 15, "d": 5}) == ["a", "b"]
    assert TableAdvisor().clustering_keys({"a": 95, "b": 5}) == ["a"]
    assert TableAdvisor().clustering_keys({}) == []


def test_unclustered_table_gets_alter_cluster_by():
    t = TableStats("c.s.t", 10 * GB, 80)
    [rec] = by_cat(TableAdvisor().analyze([t], {"c.s.t": {"d": 9, "k": 1}}), "layout")
    assert rec.severity == Severity.HIGH
    assert rec.action_sql.startswith("ALTER TABLE `c`.`s`.`t` CLUSTER BY (`d`, `k`);")


def test_partitioned_table_gets_rewrite_and_matching_keys_get_nothing():
    part = TableStats("c.s.p", 10 * GB, 80, partition_columns=["dt"])
    [rec] = by_cat(TableAdvisor().analyze([part], {"c.s.p": {"d": 1}}), "layout")
    assert "CREATE OR REPLACE TABLE" in rec.action_sql
    done = TableStats("c.s.q", 10 * GB, 80, clustering_columns=["d"])
    assert by_cat(TableAdvisor().analyze([done], {"c.s.q": {"d": 1}}), "layout") == []


def test_small_tables_are_left_alone():
    t = TableStats("c.s.tiny", 10 * 1024 ** 2, 500)
    assert TableAdvisor().analyze([t], {"c.s.tiny": {"x": 1}}) == []


def test_existing_keys_covering_hot_predicates_are_kept():
    t = TableStats("c.s.t", 10 * GB, 80, clustering_columns=["d", "e"], days_since_vacuum=1)
    assert TableAdvisor().analyze([t], {"c.s.t": {"d": 1}}) == []


def test_small_files_and_predictive_optimization_grouped_by_schema():
    tables = [TableStats("c.s.a", 10 * GB, 4000, days_since_vacuum=1),
              TableStats("c.s.b", 10 * GB, 50, days_since_vacuum=None),
              TableStats("c.s.po", 10 * GB, 9000, predictive_optimization=True)]
    recs = TableAdvisor().analyze(tables)
    assert [r.target for r in by_cat(recs, "compaction")] == ["c.s.a", "c.s.po"]
    po = [r for r in recs if r.title == "Enable predictive optimization"]
    assert len(po) == 1 and po[0].action_sql == "ALTER SCHEMA `c`.`s` ENABLE PREDICTIVE OPTIMIZATION;"


def cluster(**kw):
    base = dict(cluster_id="x", name="n", workload="jobs", node_type="m", min_workers=2, max_workers=20,
                avg_workers=15, avg_cpu_pct=20, p95_cpu_pct=28, avg_mem_pct=30, hours_per_month=100,
                dbu_per_node_hour=1.0, photon=True, runtime="15.4.x-scala2.12")
    base.update(kw)
    return ClusterStats(**base)


def test_overprovisioned_cluster_right_sized_with_savings():
    [rec] = ClusterAdvisor().analyze([cluster()])
    assert rec.title == "Right-size: max workers 20 -> 8"
    # avg 15 -> 6 workers, (+1 driver) * 100 h * 1 DBU * $0.15
    assert rec.est_monthly_savings_usd == round((16 - 7) * 100 * 0.15)


def test_busy_or_memory_bound_clusters_not_downsized():
    assert ClusterAdvisor().analyze([cluster(p95_cpu_pct=60)]) == []
    assert ClusterAdvisor().analyze([cluster(avg_mem_pct=80)]) == []
    [hot] = ClusterAdvisor().analyze([cluster(p95_cpu_pct=97)])
    assert hot.title == "Cluster is saturated"


def test_photon_runtime_and_autotermination_checks():
    recs = ClusterAdvisor().analyze([cluster(p95_cpu_pct=60, photon=False, runtime="12.2.x-scala2.12",
                                             workload="all_purpose", autotermination_minutes=None)])
    titles = {r.title for r in recs}
    assert titles == {"Benchmark with Photon enabled", "Upgrade runtime 12.2 -> 14.3 LTS or newer",
                      "Set auto-termination to 30 min (now disabled)"}


def test_pricebook_override():
    c = cluster(avg_workers=4, hours_per_month=10, dbu_per_node_hour=2)
    assert PriceBook({"jobs": 1.0}).monthly_cost(c) == 5 * 10 * 2 * 1.0


def test_cli_end_to_end(examples, tmp_path, capsys):
    sql = tmp_path / "actions.sql"
    assert main(["analyze", "--tables", str(examples / "tables.json"), "--queries",
                 str(examples / "query_history.json"), "--clusters", str(examples / "clusters.json"),
                 "--sql", str(sql)]) == 0
    out = capsys.readouterr().out
    assert "Replace partitioning by ingest_date with Liquid Clustering on (customer_id, order_date, status)" in out
    assert "main.ref" not in out  # 1 MB table: no advice at all
    assert "main.events.clickstream" not in out  # existing keys already cover the filters
    script = sql.read_text()
    assert "CREATE OR REPLACE TABLE `main`.`sales`.`orders` CLUSTER BY" in script
    assert "ALTER SCHEMA `main`.`sales` ENABLE PREDICTIVE OPTIMIZATION;" in script
