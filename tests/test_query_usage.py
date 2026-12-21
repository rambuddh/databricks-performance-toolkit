from dbxperf.models import QueryRecord
from dbxperf.query_usage import ColumnUsage, extract_usage, predicate_scores


def test_filters_and_joins_resolved_through_aliases_and_ctes():
    sql = """WITH recent AS (SELECT * FROM main.sales.orders WHERE order_date >= '2026-01-01')
             SELECT c.region FROM recent r JOIN main.crm.customers c ON r.customer_id = c.customer_id
             WHERE c.region = 'GCC' AND r.status = 'PAID'"""
    assert extract_usage(sql) == {
        ColumnUsage("main.sales.orders", "order_date", "filter"),
        ColumnUsage("main.sales.orders", "status", "filter"),
        ColumnUsage("main.sales.orders", "customer_id", "join"),
        ColumnUsage("main.crm.customers", "customer_id", "join"),
        ColumnUsage("main.crm.customers", "region", "filter"),
    }


def test_projection_only_columns_are_ignored():
    assert extract_usage("SELECT a, b FROM t") == set()


def test_unqualified_column_in_multi_table_query_is_skipped():
    usage = extract_usage("SELECT * FROM a JOIN b ON a.id = b.id WHERE flag = 1")
    assert {u.column for u in usage} == {"id"}


def test_unparseable_sql_returns_nothing():
    assert extract_usage("this is (( not sql") == set()


def test_scores_weight_by_bytes_and_executions_and_halve_joins():
    hist = [QueryRecord("SELECT * FROM t WHERE x = 1", read_bytes=100, executions=2),
            QueryRecord("SELECT * FROM t JOIN u ON t.y = u.y", read_bytes=100)]
    s = predicate_scores(hist)
    assert s["t"] == {"x": 200.0, "y": 50.0}
