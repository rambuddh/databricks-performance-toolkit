# Databricks notebook source
# MAGIC %md
# MAGIC # Collect statistics and run the advisor
# MAGIC Gathers table details (`DESCRIBE DETAIL` / `DESCRIBE HISTORY`) and query history from system
# MAGIC tables, then prints the dbxperf report and SQL action script. Nothing is executed automatically.

# COMMAND ----------

# MAGIC %pip install /Workspace/Repos/<you>/databricks-performance-toolkit

# COMMAND ----------

dbutils.widgets.text("schemas", "main.sales,main.crm")
schemas = [s.strip() for s in dbutils.widgets.get("schemas").split(",") if s.strip()]

# COMMAND ----------

from datetime import datetime, timezone
from dbxperf.models import TableStats, QueryRecord


def days_since(op: str, fqn: str):
    rows = spark.sql(f"DESCRIBE HISTORY {fqn}").where(f"operation = '{op}'").select("timestamp").limit(1).collect()
    return (datetime.now(timezone.utc) - rows[0].timestamp.replace(tzinfo=timezone.utc)).days if rows else None


tables = []
for schema in schemas:
    for t in spark.sql(f"SHOW TABLES IN {schema}").collect():
        fqn = f"{schema}.{t.tableName}"
        d = spark.sql(f"DESCRIBE DETAIL {fqn}").first()
        if d.format != "delta":
            continue
        tables.append(TableStats(
            fqn=fqn, size_bytes=d.sizeInBytes or 0, num_files=d.numFiles or 0,
            partition_columns=list(d.partitionColumns or []),
            clustering_columns=list(getattr(d, "clusteringColumns", None) or []),
            days_since_optimize=days_since("OPTIMIZE", fqn), days_since_vacuum=days_since("VACUUM END", fqn),
        ))

queries = [QueryRecord(**r.asDict()) for r in spark.sql(open("../sql/01_expensive_queries_by_table.sql").read()).collect()]

# COMMAND ----------

from dbxperf.advisor import TableAdvisor
from dbxperf.query_usage import predicate_scores
from dbxperf import report

recs = TableAdvisor().analyze(tables, predicate_scores(queries))
displayHTML(f"<pre>{report.render(recs)}</pre>")
print(report.action_script(recs))
