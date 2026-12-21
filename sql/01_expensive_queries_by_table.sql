-- Query history feeding the clustering-key analysis (last 30 days).
-- Export as JSON with columns statement_text, read_bytes, total_duration_ms, executions.
SELECT
  statement_text,
  SUM(read_bytes)          AS read_bytes,
  SUM(total_duration_ms)   AS total_duration_ms,
  COUNT(*)                 AS executions
FROM system.query.history
WHERE start_time >= current_timestamp() - INTERVAL 30 DAYS
  AND execution_status = 'FINISHED'
  AND statement_type = 'SELECT'
GROUP BY statement_text
ORDER BY read_bytes DESC
LIMIT 5000;
