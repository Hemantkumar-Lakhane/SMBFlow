import asyncio
import json
from pathlib import Path


def test_daily_sales_report_dag_is_valid():
    dag_path = Path("workflows/dags/daily_sales_report.json")
    dag = json.loads(dag_path.read_text(encoding="utf-8"))

    assert dag["_meta"]["workflow_id"] == "daily_sales_report"
    assert dag["_meta"]["schedule_cron"] == "0 9 * * *"
    assert dag["nodes"][0]["tools"] == ["retail_get_daily_sales", "retail_get_inventory"]
    assert dag["edges"][3]["condition"] == "output.passed"


def test_daily_sales_tool_returns_reconciled_totals():
    from integrations.local_dev_tools import retail_get_daily_sales

    report = asyncio.run(retail_get_daily_sales(limit=30))

    assert report["currency"] == "USD"
    assert report["product_count"] > 0
    assert report["daily_revenue_estimate"] > 0
    assert report["daily_gross_profit_estimate"] >= 0
    assert len(report["top_products"]) <= 10
    assert report["report_basis"] == "estimated_daily_values_derived_from_rolling_7_day_sales"
