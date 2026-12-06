import asyncio
import csv
import io
import subprocess
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

MODELS = Path(__file__).resolve().parents[3] / "semantic_models"

DRAFT = {
    "model": "orders",
    "name": "average_order_value",
    "label": "Average order value",
    "aggregation": "avg",
    "source_metric": "revenue",
    "owner": "Finance",
    "stakeholder_summary": "Average order value for the selected period.",
    "analyst_guidance": "Average the order amount at order grain.",
    "glossary_refs": ["revenue"],
}


def _remote_branches(remote: Path) -> set[str]:
    output = subprocess.run(
        [
            "git",
            "--git-dir",
            str(remote),
            "for-each-ref",
            "--format=%(refname:short)",
            "refs/heads",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return set(output.split())


async def _push_to_main(app, files: dict[str, bytes], message: str, author: str) -> str:
    """Simulate someone merging a change into the remote's main branch."""
    repo = app.state.semantic_state.repo
    await asyncio.to_thread(repo.fetch)
    head = await asyncio.to_thread(repo.head)
    sha = await asyncio.to_thread(
        repo.commit_files, head, files, message, "main", author_name=author
    )
    await asyncio.to_thread(repo.push, "main")
    return sha


@pytest.mark.asyncio
async def test_metric_draft_is_previewed_then_pushed_as_a_git_branch(
    query_app, semantic_remote, authorization
) -> None:
    author = authorization(subject="ana", role="analyst")
    colleague = authorization(subject="ben", role="analyst")
    viewer = authorization(subject="vic")
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        assert (await client.post("/api/v1/drafts", headers=viewer, json=DRAFT)).status_code == 403
        duplicate = {**DRAFT, "name": "revenue"}
        assert (
            await client.post("/api/v1/drafts", headers=author, json=duplicate)
        ).status_code == 409

        created = await client.post("/api/v1/drafts", headers=author, json=DRAFT)
        assert created.status_code == 201, created.text
        draft = created.json()
        assert draft["status"] == "draft"
        assert draft["definition"]["name"] == "average_order_value"

        preview = await client.post(f"/api/v1/drafts/{draft['id']}/preview", headers=author)
        assert preview.status_code == 200, preview.text
        assert "average_order_value" in preview.json()["data"]["columns"]
        assert (
            await client.get(f"/api/v1/drafts/{draft['id']}/patch", headers=author)
        ).status_code == 409

        assert (
            await client.post(f"/api/v1/drafts/{draft['id']}/submit", headers=colleague)
        ).status_code == 403
        assert (
            await client.delete(f"/api/v1/drafts/{draft['id']}", headers=colleague)
        ).status_code == 403

        submitted = await client.post(f"/api/v1/drafts/{draft['id']}/submit", headers=author)
        assert submitted.status_code == 200, submitted.text
        result = submitted.json()
        assert result["pushed"] is True
        assert result["branch"] == "caliper/drafts/average_order_value"
        assert result["branch"] in _remote_branches(semantic_remote)

        listing = (await client.get("/api/v1/drafts", headers=author)).json()["drafts"]
        assert listing[0]["status"] == "submitted"

        patch = await client.get(f"/api/v1/drafts/{draft['id']}/patch", headers=author)
        assert patch.status_code == 200
        assert "Caliper-Subject: ana" in patch.text
        assert "+    name: average_order_value" in patch.text

        # The live version is unchanged until the branch is merged and made live.
        live = (await query_app.state.query_executor.semantic()).semantic_version
        versions = (await client.get("/api/v1/versions", headers=viewer)).json()
        assert versions["live"]["sha"] == live
        assert result["commit"] not in {v["sha"] for v in versions["versions"]}


@pytest.mark.asyncio
async def test_regulated_change_needs_another_stewards_approval_before_going_live(
    query_app, authorization
) -> None:
    author = authorization(subject="sam", role="steward", name="Sam Steward")
    reviewer = authorization(subject="rita", role="steward")
    analyst = authorization(subject="ana", role="analyst")
    viewer = authorization(subject="vic")
    original_live = (await query_app.state.query_executor.semantic()).semantic_version
    orders = (MODELS / "models/orders.yaml").read_text()
    regulated = orders.replace("tier: operational", "tier: regulated", 1).encode()
    sha = await _push_to_main(
        query_app,
        {"models/orders.yaml": regulated},
        "Mark orders as regulated\n\nCaliper-Subject: sam\n",
        "Caliper",
    )
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        synced = await client.post("/api/v1/versions/sync", headers=viewer)
        assert synced.status_code == 200
        by_sha = {v["sha"]: v for v in synced.json()["versions"]}
        candidate = by_sha[sha]
        assert candidate["state"] == "available"
        assert candidate["regulated_change"] is True
        assert candidate["approvals_required"] == 1
        assert by_sha[original_live]["state"] == "live"

        diff = (await client.get(f"/api/v1/versions/{sha}/diff", headers=viewer)).json()
        assert diff["base_sha"] == original_live
        assert diff["summary"]["models_changed"] == ["orders"]
        assert [f["path"] for f in diff["files"]] == ["models/orders.yaml"]

        blocked = await client.post(f"/api/v1/versions/{sha}/make-live", headers=author)
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "approval_required"
        assert (
            await client.post(f"/api/v1/versions/{sha}/approve", headers=analyst)
        ).status_code == 403
        own = await client.post(f"/api/v1/versions/{sha}/approve", headers=author)
        assert own.status_code == 403
        assert own.json()["detail"]["code"] == "self_approval"

        approved = await client.post(f"/api/v1/versions/{sha}/approve", headers=reviewer)
        assert approved.status_code == 200
        assert approved.json()["approvals"][0]["by"] == "rita"

        live = await client.post(f"/api/v1/versions/{sha}/make-live", headers=author)
        assert live.status_code == 200, live.text
        assert live.json()["state"] == "live"
        assert (await query_app.state.query_executor.semantic()).semantic_version == sha
        listing = (await client.get("/api/v1/versions", headers=viewer)).json()
        states = {v["sha"]: v["state"] for v in listing["versions"]}
        assert states[original_live] == "previous"

        # Rolling back also touches a regulated model, so it needs approval too.
        rollback = await client.post(f"/api/v1/versions/{original_live}/make-live", headers=author)
        assert rollback.status_code == 409
        await client.post(f"/api/v1/versions/{original_live}/approve", headers=reviewer)
        rolled_back = await client.post(
            f"/api/v1/versions/{original_live}/make-live", headers=author
        )
        assert rolled_back.status_code == 200
        current = await query_app.state.query_executor.semantic()
        assert current.semantic_version == original_live


@pytest.mark.asyncio
async def test_invalid_versions_cannot_go_live(query_app, authorization) -> None:
    steward = authorization(subject="sam", role="steward")
    sha = await _push_to_main(
        query_app,
        {"models/orders.yaml": b"model: [this is not a model\n"},
        "Break the orders model",
        "Someone",
    )
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        listing = (await client.post("/api/v1/versions/sync", headers=steward)).json()
        version = next(v for v in listing["versions"] if v["sha"] == sha)
        assert version["state"] == "invalid"
        assert version["errors"]
        rejected = await client.post(f"/api/v1/versions/{sha}/make-live", headers=steward)
        assert rejected.status_code == 422
        assert rejected.json()["detail"]["code"] == "invalid_version"
        unknown = await client.post("/api/v1/versions/0123456789abcdef/make-live", headers=steward)
        assert unknown.status_code == 404


@pytest.mark.asyncio
async def test_csv_export_needs_the_export_permission(query_app, authorization) -> None:
    intent = {"model": "orders", "metrics": ["revenue"], "limit": 10}
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        viewer = authorization(subject="vic")
        assert (
            await client.post("/api/v1/exports/csv", headers=viewer, json=intent)
        ).status_code == 403
        analyst = authorization(subject="ana", role="analyst")
        exported = await client.post("/api/v1/exports/csv", headers=analyst, json=intent)
        assert exported.status_code == 200, exported.text
        assert exported.headers["content-type"].startswith("text/csv")
        rows = list(csv.reader(io.StringIO(exported.text)))
        assert len(rows) == 2
        assert float(rows[1][0]) > 0


@pytest.mark.asyncio
async def test_a_replica_fetches_a_version_made_live_elsewhere(
    query_app, metadata_engine, semantic_remote, tmp_path
) -> None:
    from app.gitrepo import GitRepo
    from app.semantic.state import SemanticState

    replica = SemanticState(
        GitRepo(tmp_path / "replica.git", str(semantic_remote), root="semantic_models"),
        metadata_engine,
        ttl_seconds=0,
    )
    await replica.start()
    orders = (MODELS / "models" / "orders.yaml").read_bytes()
    sha = await _push_to_main(
        query_app,
        {"models/orders.yaml": orders.replace(b"Multi-tenant", b"Replicated")},
        "Reword the orders description",
        "Someone",
    )
    await query_app.state.semantic_state.make_live(sha, "sam")

    semantic = await replica.current()
    assert semantic.semantic_version == sha
    assert "Replicated" in semantic.get_model("orders")["model"]["description"]


@pytest.mark.asyncio
async def test_a_missing_live_commit_can_be_replaced_from_changes(
    query_app, metadata_engine, authorization
) -> None:
    from sqlalchemy import text

    state = query_app.state.semantic_state
    head = await asyncio.to_thread(state.repo.head)
    async with metadata_engine.begin() as connection:
        await connection.execute(
            text("UPDATE semantic_state SET live_sha = :sha WHERE id = 1"), {"sha": "ab" * 20}
        )
    state._bundles.clear()
    await state.start()

    steward = authorization(subject="sam", role="steward")
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        listing = await client.get("/api/v1/versions", headers=steward)
        assert listing.status_code == 200, listing.text
        assert head in {v["sha"] for v in listing.json()["versions"]}
        made_live = await client.post(f"/api/v1/versions/{head}/make-live", headers=steward)
        assert made_live.status_code == 200, made_live.text
    assert (await state.current()).semantic_version == head


@pytest.mark.asyncio
async def test_a_recreated_demo_repository_makes_its_newest_commit_live(
    query_app, metadata_engine
) -> None:
    from sqlalchemy import text

    state = query_app.state.semantic_state
    async with metadata_engine.begin() as connection:
        await connection.execute(
            text("UPDATE semantic_state SET live_sha = :sha WHERE id = 1"), {"sha": "cd" * 20}
        )
    await state.start(demo=True)
    head = await asyncio.to_thread(state.repo.head)
    assert (await state.current()).semantic_version == head
