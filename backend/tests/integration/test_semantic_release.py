import base64
import hashlib
import hmac
import json
import shutil
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.api.v1 import phase4, releases
from app.semantic.loader import SemanticLoader
from app.semantic.registry import TenantSemanticRegistry, tenant_bundle_path


@pytest.mark.asyncio
async def test_release_requires_approved_exact_content_protected_check_and_activation(
    query_app, metadata_engine, semantic_loader, authorization, tmp_path, monkeypatch
):
    root = tmp_path / "semantic_models"
    shutil.copytree(semantic_loader.root, root, ignore=shutil.ignore_patterns("tenants"))
    baseline = SemanticLoader(root).load()
    registry = TenantSemanticRegistry(baseline, metadata_engine)
    await registry.bootstrap()
    executor = query_app.state.query_executor
    previous_semantic = executor._semantic
    executor._semantic = registry
    settings = query_app.state.settings
    settings.github_repository = "example/caliper"
    settings.github_token = SecretStr("github-test-token")
    settings.github_webhook_secret = SecretStr("webhook-test-secret")
    settings.github_governance_token = SecretStr("governance-test-token-at-least-32-characters")
    settings.github_check_app_id = 12345
    maker = authorization(
        subject="release-maker",
        scopes=["query:execute", "metric_draft:create", "metric_draft:read"],
    )
    checker = authorization(
        subject="release-checker",
        roles=["semantic_steward"],
        scopes=["approval:read", "approval:decide", "semantic:activate", "query:execute"],
    )
    other_tenant = authorization(
        subject="release-checker",
        tenant="globex_inc",
        roles=["semantic_steward"],
        scopes=["approval:read", "semantic:activate"],
    )
    draft = {
        "model": "orders",
        "name": "release_average_order",
        "label": "Average order",
        "source_metric": "revenue",
        "aggregation": "avg",
        "owner": "Finance",
        "stakeholder_summary": "Average order value.",
        "analyst_guidance": "Average the approved order amount.",
        "glossary_refs": ["revenue"],
    }
    proposal_headers = {**maker, "Idempotency-Key": "release-test-key"}
    captured = {"proposal_attempts": 0}

    def propose(token, repository, branch, tenant_path, draft_id, title, files):
        captured["proposal_attempts"] += 1
        if captured["proposal_attempts"] == 1:
            raise RuntimeError("Simulated provider outage")
        captured.update(path=tenant_path, files=files, draft_id=draft_id)
        return "https://github.com/example/caliper/pull/42"

    monkeypatch.setattr(phase4, "_github_propose", propose)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=query_app), base_url="http://test"
        ) as client:
            created = await client.post("/api/v1/drafts", headers=maker, json=draft)
            assert created.status_code == 201
            draft_id = created.json()["id"]
            proposed = await client.post(
                f"/api/v1/drafts/{draft_id}/propose",
                headers=proposal_headers,
                json={"title": "Average order"},
            )
            assert proposed.status_code == 200
            assert proposed.json()["status"] == "pending_approval"
            approval_id = proposed.json()["approval_id"]
            drafts = (await client.get("/api/v1/drafts", headers=maker)).json()
            assert drafts[0]["provider_key"] == "release-test-key"
            artifact = await client.get(
                f"/api/v1/semantic-releases/{draft_id}/files", headers=maker
            )
            assert artifact.status_code == 200
            assert "release_average_order" in artifact.json()["files"]["models/orders.yaml"]
            assert (
                await client.get(
                    f"/api/v1/semantic-releases/{draft_id}/files", headers=other_tenant
                )
            ).status_code == 404
            assert (
                await client.post(
                    f"/api/v1/approvals/{approval_id}/decision",
                    headers=authorization(
                        subject="release-maker",
                        roles=["semantic_steward"],
                        scopes=["approval:decide"],
                    ),
                    json={"decision": "approved", "note": "Self approval"},
                )
            ).status_code == 403
            approved = await client.post(
                f"/api/v1/approvals/{approval_id}/decision",
                headers=checker,
                json={"decision": "approved", "note": "Reviewed exact model and file hashes."},
            )
            assert approved.status_code == 200
            async with metadata_engine.begin() as connection:
                async with connection.begin_nested() as savepoint:
                    with pytest.raises(DBAPIError, match="semantic release artifact is immutable"):
                        await connection.execute(
                            text(
                                "UPDATE semantic_releases SET source_files='{}' "
                                "WHERE draft_id=:draft"
                            ),
                            {"draft": uuid.UUID(draft_id)},
                        )
                    await savepoint.rollback()
            failed = await client.post(
                f"/api/v1/drafts/{draft_id}/propose",
                headers=proposal_headers,
                json={"title": "Average order"},
            )
            assert failed.status_code == 502
            opened = await client.post(
                f"/api/v1/drafts/{draft_id}/propose",
                headers=proposal_headers,
                json={"title": "Average order"},
            )
            assert opened.json() == {
                "status": "proposed",
                "pull_request_url": "https://github.com/example/caliper/pull/42",
            }
            assert captured["path"] == f"semantic_models/{tenant_bundle_path('acme_corp')}"
            assert "models/orders.yaml" in captured["files"]
            repeated = await client.post(
                f"/api/v1/drafts/{draft_id}/propose",
                headers=proposal_headers,
                json={"title": "Average order"},
            )
            assert repeated.json() == opened.json()
            assert captured["proposal_attempts"] == 2

            head = "a" * 40
            merge = "b" * 40
            state = {
                "merged": False, "tampered": False, "protected": False,
                "latest_failed": False, "malformed_protection": False,
            }
            tenant_path = captured["path"]
            files = captured["files"]

            async def github(token, repository, path):
                if path == "/pulls/42":
                    return {
                        "head": {
                            "sha": head,
                            "ref": f"caliper/metric-draft-{draft_id}",
                            "repo": {"full_name": repository},
                        },
                        "base": {"ref": "main", "repo": {"full_name": repository}},
                        "merged": state["merged"],
                        "merge_commit_sha": merge,
                    }
                if path.startswith("/pulls/42/files?"):
                    return [
                        {"filename": f"{tenant_path}/{name}", "status": "added"} for name in files
                    ]
                if path.startswith(f"/contents/{tenant_path}/models?"):
                    return [
                        {"name": name.removeprefix("models/"), "type": "file"}
                        for name in files
                        if name.startswith("models/")
                    ]
                if path.startswith(f"/contents/{tenant_path}/"):
                    name = path.split(f"/contents/{tenant_path}/", 1)[1].split("?", 1)[0]
                    content = (
                        b"tampered"
                        if state["tampered"] and name == "models/orders.yaml"
                        else files[name]
                    )
                    return {
                        "type": "file",
                        "encoding": "base64",
                        "content": base64.b64encode(content).decode(),
                    }
                if path == "/branches/main/protection":
                    if state["malformed_protection"]:
                        return {"required_status_checks": {"checks": None}}
                    return {
                        "required_status_checks": {
                            "strict": True,
                            "checks": [{"context": "Caliper semantic governance", "app_id": 12345}]
                            if state["protected"]
                            else [],
                        },
                        "required_pull_request_reviews": {
                            "required_approving_review_count": 1,
                            "dismiss_stale_reviews": True,
                        },
                        "enforce_admins": {"enabled": True},
                        "allow_force_pushes": {"enabled": False},
                        "allow_deletions": {"enabled": False},
                    }
                if path.startswith(f"/commits/{head}/check-runs?"):
                    latest = {
                        "id": 101,
                        "name": "Caliper semantic governance",
                        "status": "completed",
                        "conclusion": "failure",
                        "app": {"id": 12345},
                    }
                    return {
                        "check_runs": [
                            {
                                "id": 100,
                                "name": "Caliper semantic governance",
                                "status": "completed",
                                "conclusion": "success",
                                "app": {"id": 12345},
                            },
                            *([latest] if state["latest_failed"] else []),
                        ]
                    }
                raise AssertionError(f"Unexpected GitHub request: {path}")

            monkeypatch.setattr(releases, "_github", github)
            ci_payload = {"repository": "example/caliper", "pull_number": 42, "head_sha": head}
            ci_headers = {
                "X-Caliper-Governance-Token": settings.github_governance_token.get_secret_value()
            }
            assert (
                await client.post("/api/v1/github/check-release", json=ci_payload)
            ).status_code == 401
            state["tampered"] = True
            assert (
                await client.post(
                    "/api/v1/github/check-release", headers=ci_headers, json=ci_payload
                )
            ).status_code == 409
            state["tampered"] = False
            verified = await client.post(
                "/api/v1/github/check-release", headers=ci_headers, json=ci_payload
            )
            assert verified.json() == {"status": "verified"}
            assert (
                await client.post(f"/api/v1/semantic-releases/{draft_id}/activate", headers=checker)
            ).status_code == 409
            state["merged"] = True
            assert (
                await client.post(f"/api/v1/semantic-releases/{draft_id}/activate", headers=checker)
            ).status_code == 409
            state["protected"] = True
            state["malformed_protection"] = True
            assert (
                await client.post(f"/api/v1/semantic-releases/{draft_id}/activate", headers=checker)
            ).status_code == 409
            state["malformed_protection"] = False
            assert (
                await client.post(f"/api/v1/semantic-releases/{draft_id}/activate", headers=checker)
            ).status_code == 409
            event = {
                "action": "closed",
                "repository": {"full_name": "example/caliper"},
                "pull_request": {
                    "head": {"ref": f"caliper/metric-draft-{draft_id}", "sha": head},
                    "merged": True,
                },
            }
            body = json.dumps(event, separators=(",", ":")).encode()
            signature = hmac.new(
                settings.github_webhook_secret.get_secret_value().encode(), body, hashlib.sha256
            ).hexdigest()
            webhook_headers = {
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": f"sha256={signature}",
            }
            webhook = await client.post(
                "/api/v1/github/webhook", content=body, headers=webhook_headers
            )
            assert webhook.json() == {"status": "recorded"}
            async with metadata_engine.connect() as connection:
                status = (
                    await connection.execute(
                        text("SELECT status, official_at FROM metric_drafts WHERE id=:id"),
                        {"id": uuid.UUID(draft_id)},
                    )
                ).one()
                assert status.status == "merged"
                assert status.official_at is None
            assert (await registry.get("acme_corp")).semantic_version == baseline.semantic_version
            deployed_root = root / tenant_bundle_path("acme_corp")
            for name, content in files.items():
                target = deployed_root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
            assert (
                await client.post(
                    f"/api/v1/semantic-releases/{draft_id}/activate", headers=other_tenant
                )
            ).status_code == 404
            state["latest_failed"] = True
            assert (
                await client.post(f"/api/v1/semantic-releases/{draft_id}/activate", headers=checker)
            ).status_code == 409
            state["latest_failed"] = False
            activated = await client.post(
                f"/api/v1/semantic-releases/{draft_id}/activate", headers=checker
            )
            assert activated.status_code == 200, activated.text
            assert activated.json()["semantic_version"] == artifact.json()["candidate_version"]
            assert any(
                metric["name"] == "release_average_order"
                for metric in (await registry.get("acme_corp")).models["orders"]["metrics"]
            )
            assert not any(
                metric["name"] == "release_average_order"
                for metric in (await registry.get("globex_inc")).models["orders"]["metrics"]
            )

            webhook = await client.post(
                "/api/v1/github/webhook", content=body, headers=webhook_headers
            )
            assert webhook.json() == {"status": "already_recorded"}
    finally:
        executor._semantic = previous_semantic
