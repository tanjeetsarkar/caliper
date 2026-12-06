"""Demo content for local mode: two tenants and a starter dashboard."""

import json
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

DEMO_TENANTS = {"acme_corp": "Acme Corporation", "globex_inc": "Globex Incorporated"}
DEMO_OWNER = "local_analyst"

_LAST_12_MONTHS = {"preset": "last_12_months"}


def _orders(metrics: list[str], dimensions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "model": "orders",
        "metrics": metrics,
        "dimensions": dimensions,
        "time_range": {"dimension": "order_date", **_LAST_12_MONTHS},
        "filters": [],
        "order_by": [],
        "limit": 1000,
    }


DEMO_CHARTS: list[tuple[str, str, str, dict[str, Any], dict[str, int]]] = [
    ("revenue", "Revenue", "kpi", _orders(["revenue"], []), {"x": 0, "y": 2, "w": 4, "h": 4}),
    ("orders", "Orders", "kpi", _orders(["order_count"], []), {"x": 4, "y": 2, "w": 4, "h": 4}),
    (
        "active",
        "Active volume",
        "kpi",
        {
            "model": "cohort_performance",
            "metrics": ["active_volume"],
            "dimensions": [],
            "time_range": {"dimension": "snapshot_month", **_LAST_12_MONTHS},
            "filters": [],
            "order_by": [],
            "limit": 1000,
        },
        {"x": 8, "y": 2, "w": 4, "h": 4},
    ),
    (
        "trend",
        "Revenue by month",
        "line",
        _orders(["revenue"], [{"name": "order_date", "granularity": "month"}]),
        {"x": 0, "y": 6, "w": 8, "h": 9},
    ),
    (
        "region",
        "Revenue by region",
        "bar",
        _orders(["revenue"], [{"name": "region"}]),
        {"x": 8, "y": 6, "w": 4, "h": 9},
    ),
    (
        "cohort",
        "Churn by cohort",
        "cohort",
        {
            "model": "cohort_performance",
            "metrics": ["cohort_loss_or_churn_rate", "active_volume"],
            "dimensions": [
                {"name": "origin_month", "granularity": "month"},
                {"name": "__cohort_age__"},
            ],
            "filters": [],
            "order_by": [],
            "limit": 2000,
        },
        {"x": 0, "y": 15, "w": 12, "h": 12},
    ),
]


async def seed_demo(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        for tenant_id, name in DEMO_TENANTS.items():
            await connection.execute(
                text("INSERT INTO tenants (id, name) VALUES (:id, :name) ON CONFLICT DO NOTHING"),
                {"id": tenant_id, "name": name},
            )
        existing = await connection.scalar(
            text("SELECT count(*) FROM dashboards WHERE tenant_id = 'acme_corp'")
        )
        if existing:
            return
        items: list[dict[str, Any]] = [
            {
                "id": "intro",
                "type": "text",
                "markdown": (
                    "**Welcome to Caliper.** Every number here comes from a metric defined "
                    "in Git. Press **Explain** on a chart to see where a number comes from."
                ),
                "x": 0,
                "y": 0,
                "w": 12,
                "h": 2,
            }
        ]
        for key, title, viz_type, query, position in DEMO_CHARTS:
            chart_id = uuid.uuid4()
            await connection.execute(
                text(
                    """
                    INSERT INTO charts (id, tenant_id, owner_id, title, viz_type, query)
                    VALUES (:id, 'acme_corp', :owner, :title, :viz_type, CAST(:query AS JSONB))
                    """
                ),
                {
                    "id": chart_id,
                    "owner": DEMO_OWNER,
                    "title": title,
                    "viz_type": viz_type,
                    "query": json.dumps(query),
                },
            )
            items.append({"id": key, "type": "chart", "chart_id": str(chart_id), **position})
        definition = {
            "version": 2,
            "theme": "default",
            "cross_filter": True,
            "filters": [
                {
                    "id": "region",
                    "label": "Region",
                    "kind": "dimension",
                    "dimension": "region",
                    "default": None,
                    "applies_to": None,
                }
            ],
            "tabs": [{"id": "main", "title": "Overview", "items": items}],
        }
        await connection.execute(
            text(
                """
                INSERT INTO dashboards
                    (id, tenant_id, owner_id, title, description, status, definition)
                VALUES (:id, 'acme_corp', :owner, 'Business overview',
                        'Revenue, orders and customer retention at a glance.', 'published',
                        CAST(:definition AS JSONB))
                """
            ),
            {"id": uuid.uuid4(), "owner": DEMO_OWNER, "definition": json.dumps(definition)},
        )
