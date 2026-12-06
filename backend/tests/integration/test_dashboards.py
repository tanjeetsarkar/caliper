import uuid

import pytest
import yaml
from httpx import ASGITransport, AsyncClient

REVENUE_QUERY = {"model": "orders", "metrics": ["revenue"]}


def _chart(title: str = "Revenue") -> dict:
    return {"title": title, "viz_type": "kpi", "query": REVENUE_QUERY}


def _definition(chart_id: str) -> dict:
    return {
        "filters": [
            {"id": "region", "label": "Region", "kind": "dimension", "dimension": "region"}
        ],
        "tabs": [
            {
                "id": "main",
                "title": "Overview",
                "items": [
                    {
                        "id": "intro",
                        "type": "text",
                        "markdown": "Hello",
                        "x": 0,
                        "y": 0,
                        "w": 12,
                        "h": 2,
                    },
                    {
                        "id": "kpi",
                        "type": "chart",
                        "chart_id": chart_id,
                        "x": 0,
                        "y": 2,
                        "w": 4,
                        "h": 4,
                    },
                ],
            }
        ],
    }


@pytest.mark.asyncio
async def test_dashboards_are_drafts_until_published_and_only_owners_edit(
    query_app, authorization
) -> None:
    suffix = uuid.uuid4().hex[:8]
    owner = authorization(subject=f"owner_{suffix}", role="analyst")
    colleague = authorization(subject=f"colleague_{suffix}", role="analyst")
    viewer = authorization(subject=f"viewer_{suffix}")
    outsider = authorization(subject=f"outsider_{suffix}", tenant="globex_inc", role="analyst")
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        chart = await client.post("/api/v1/charts", headers=owner, json=_chart())
        assert chart.status_code == 201, chart.text
        chart_id = chart.json()["id"]
        assert (
            await client.post("/api/v1/charts", headers=viewer, json=_chart())
        ).status_code == 403
        unknown = await client.post(
            "/api/v1/charts",
            headers=owner,
            json={**_chart(), "query": {"model": "orders", "metrics": ["no_such_metric"]}},
        )
        assert unknown.status_code == 422

        bad_grid = _definition(chart_id)
        bad_grid["tabs"][0]["items"][1]["x"] = 10
        assert (
            await client.post(
                "/api/v1/dashboards",
                headers=owner,
                json={"title": "Broken", "definition": bad_grid},
            )
        ).status_code == 422

        created = await client.post(
            "/api/v1/dashboards",
            headers=owner,
            json={"title": f"Sales {suffix}", "definition": _definition(chart_id)},
        )
        assert created.status_code == 201, created.text
        dashboard = created.json()
        dashboard_id = dashboard["id"]
        assert dashboard["status"] == "draft"
        assert [c["id"] for c in dashboard["charts"]] == [chart_id]

        def ids(response) -> set[str]:
            return {item["id"] for item in response.json()["dashboards"]}

        assert dashboard_id in ids(await client.get("/api/v1/dashboards", headers=owner))
        assert dashboard_id not in ids(await client.get("/api/v1/dashboards", headers=viewer))
        assert (
            await client.get(f"/api/v1/dashboards/{dashboard_id}", headers=viewer)
        ).status_code == 404

        published = await client.put(
            f"/api/v1/dashboards/{dashboard_id}",
            headers=owner,
            json={
                "title": f"Sales {suffix}",
                "status": "published",
                "definition": _definition(chart_id),
            },
        )
        assert published.status_code == 200, published.text
        viewer_list = await client.get("/api/v1/dashboards", headers=viewer)
        assert dashboard_id in ids(viewer_list)
        summary = next(d for d in viewer_list.json()["dashboards"] if d["id"] == dashboard_id)
        assert summary["can_edit"] is False
        assert dashboard_id not in ids(await client.get("/api/v1/dashboards", headers=outsider))

        rejected = await client.put(
            f"/api/v1/dashboards/{dashboard_id}",
            headers=colleague,
            json={"title": "Not mine", "status": "published", "definition": _definition(chart_id)},
        )
        assert rejected.status_code == 403

        in_use = await client.delete(f"/api/v1/charts/{chart_id}", headers=owner)
        assert in_use.status_code == 409
        assert in_use.json()["detail"]["code"] == "chart_in_use"

        copy = await client.post(f"/api/v1/dashboards/{dashboard_id}/duplicate", headers=colleague)
        assert copy.status_code == 201
        assert copy.json()["title"] == f"Copy of Sales {suffix}"
        assert copy.json()["status"] == "draft"
        assert copy.json()["can_edit"] is True

        note = {
            "dashboard_id": dashboard_id,
            "target": {"metric": "revenue"},
            "note": "Revenue dipped in the west.",
            "filter_context": {"region": "west"},
        }
        assert (
            await client.post("/api/v1/annotations", headers=viewer, json=note)
        ).status_code == 403
        assert (
            await client.post("/api/v1/annotations", headers=owner, json=note)
        ).status_code == 201
        notes = await client.get(f"/api/v1/dashboards/{dashboard_id}/annotations", headers=viewer)
        assert notes.json()[0]["note"] == note["note"]
        assert (
            await client.post("/api/v1/annotations", headers=outsider, json=note)
        ).status_code == 404

        for target in (copy.json()["id"], dashboard_id):
            assert (
                await client.delete(
                    f"/api/v1/dashboards/{target}",
                    headers=owner if target == dashboard_id else colleague,
                )
            ).status_code == 204
        assert (await client.delete(f"/api/v1/charts/{chart_id}", headers=owner)).status_code == 204


@pytest.mark.asyncio
async def test_dashboard_export_imports_into_another_tenant_with_new_charts(
    query_app, authorization
) -> None:
    suffix = uuid.uuid4().hex[:8]
    acme = authorization(subject=f"acme_{suffix}", role="analyst")
    globex = authorization(subject=f"globex_{suffix}", tenant="globex_inc", role="analyst")
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        chart_id = (await client.post("/api/v1/charts", headers=acme, json=_chart())).json()["id"]
        dashboard_id = (
            await client.post(
                "/api/v1/dashboards",
                headers=acme,
                json={"title": f"Portable {suffix}", "definition": _definition(chart_id)},
            )
        ).json()["id"]

        exported = await client.get(f"/api/v1/dashboards/{dashboard_id}/export", headers=acme)
        assert exported.status_code == 200
        document = yaml.safe_load(exported.text)
        assert document["format"] == "caliper/dashboard@1"
        assert len(document["charts"]) == 1

        imported = await client.post(
            "/api/v1/dashboards/import", headers=globex, json={"yaml": exported.text}
        )
        assert imported.status_code == 201, imported.text
        result = imported.json()
        assert result["title"] == f"Portable {suffix}"
        assert result["owner"] == f"globex_{suffix}"
        new_chart_id = result["charts"][0]["id"]
        assert new_chart_id != chart_id
        items = result["definition"]["tabs"][0]["items"]
        assert [item.get("chart_id") for item in items] == [None, new_chart_id]

        assert (
            await client.post("/api/v1/dashboards/import", headers=globex, json={"yaml": "a: [1"})
        ).status_code == 422
        assert (
            await client.post(
                "/api/v1/dashboards/import", headers=globex, json={"yaml": "format: other"}
            )
        ).status_code == 422


@pytest.mark.asyncio
async def test_hand_written_dashboard_files_can_use_short_chart_refs(
    query_app, authorization
) -> None:
    analyst = authorization(subject=f"writer_{uuid.uuid4().hex[:8]}", role="analyst")
    document = {
        "format": "caliper/dashboard@1",
        "title": "Hand written",
        "definition": {
            "tabs": [
                {
                    "id": "main",
                    "title": "Overview",
                    "items": [
                        {"id": "trend", "type": "chart", "chart_id": "c1",
                         "x": 0, "y": 0, "w": 6, "h": 6},
                    ],
                }
            ]
        },
        "charts": [{"ref": "c1", **_chart()}],
    }
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        imported = await client.post(
            "/api/v1/dashboards/import", headers=analyst, json={"yaml": yaml.safe_dump(document)}
        )
        assert imported.status_code == 201, imported.text
        result = imported.json()
        assert result["definition"]["tabs"][0]["items"][0]["chart_id"] == result["charts"][0]["id"]

        document["definition"]["tabs"][0]["items"][0]["chart_id"] = "missing"
        rejected = await client.post(
            "/api/v1/dashboards/import", headers=analyst, json={"yaml": yaml.safe_dump(document)}
        )
        assert rejected.status_code == 422
        assert "not in the file" in rejected.text
