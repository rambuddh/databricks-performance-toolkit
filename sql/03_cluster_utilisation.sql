-- Per-cluster CPU / memory utilisation (worker nodes) for the right-sizing advisor.
WITH per_minute AS (
  SELECT
    cluster_id,
    start_time,
    COUNT(DISTINCT instance_id)                        AS workers,
    AVG(cpu_user_percent + cpu_system_percent)         AS cpu_pct,
    AVG(mem_used_percent)                              AS mem_pct
  FROM system.compute.node_timeline
  WHERE start_time >= current_timestamp() - INTERVAL 30 DAYS
    AND NOT driver
  GROUP BY cluster_id, start_time
)
SELECT
  cluster_id,
  AVG(workers)                    AS avg_workers,
  AVG(cpu_pct)                    AS avg_cpu_pct,
  PERCENTILE(cpu_pct, 0.95)       AS p95_cpu_pct,
  AVG(mem_pct)                    AS avg_mem_pct,
  COUNT(*) / 60.0                 AS hours_in_window
FROM per_minute
GROUP BY cluster_id;
