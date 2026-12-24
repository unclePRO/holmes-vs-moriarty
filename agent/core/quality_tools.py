"""Approved synthetic practice reads for diagnosis and impact checks."""

# Only this aggregate query can reach Member D's SQL tool from the agent.
TOTALS_QUERY = """
SELECT day, raw_count, raw_total, unique_trimmed_keys, zero_amount_rows,
       (SELECT CAST(total_amount AS REAL) FROM sales_summary WHERE sales_summary.day = latest.day) AS summary_total,
       (SELECT CAST(order_count AS INTEGER) FROM sales_summary WHERE sales_summary.day = latest.day) AS summary_count
FROM (
    SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS raw_count,
           COUNT(DISTINCT trim(order_id)) AS unique_trimmed_keys,
           SUM(CASE WHEN CAST(amount AS REAL) = 0 THEN 1 ELSE 0 END) AS zero_amount_rows,
           ROUND(SUM(CAST(amount AS REAL)), 2) AS raw_total
    FROM sales_raw GROUP BY substr(created_at, 1, 10) ORDER BY day DESC LIMIT 1
) AS latest
""".strip()

QUALITY_READS = {
    "pipeline": ("read_logs", {"file": "logs/pipeline.log", "n": 20}),
    "dashboard": ("read_logs", {"file": "logs/dashboard.log", "n": 1}),
    "runs": ("read_runs", {"n": 3}),
    "lineage": ("lineage", {}),
    "metrics": ("read_metrics", {"name": "run_metrics", "window": 100}),
    "quality": ("read_metrics", {"name": "quality_checks", "window": 100}),
    "schema": ("check_schema", {"table": "sales_raw"}),
    "header": ("read_file_head", {"path": "data/incoming/sales.csv", "n": 1}),
    "config": ("read_config", {"path": "config/pipeline.yaml"}),
    "revision": ("git_log", {"n": 4}),
    "tickets": ("list_files", {"dir": "tickets"}),
    "totals": ("run_sql", {"query": TOTALS_QUERY}),
}
