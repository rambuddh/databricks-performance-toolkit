-- List-price cost per cluster / job for the last 30 days.
SELECT
  u.usage_metadata.cluster_id                       AS cluster_id,
  u.usage_metadata.job_id                           AS job_id,
  u.sku_name,
  SUM(u.usage_quantity)                             AS dbus,
  SUM(u.usage_quantity * lp.pricing.default)        AS list_cost_usd
FROM system.billing.usage u
JOIN system.billing.list_prices lp
  ON u.sku_name = lp.sku_name
 AND u.usage_start_time >= lp.price_start_time
 AND (lp.price_end_time IS NULL OR u.usage_start_time < lp.price_end_time)
WHERE u.usage_date >= current_date() - 30
  AND u.usage_unit = 'DBU'
GROUP BY ALL
ORDER BY list_cost_usd DESC;
