import asyncio
import base64
import binascii
import hmac
import logging
import re
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.api.dependencies import require_scope, security_context_dependency
from app.api.v1.phase4 import _decode_release_files, _github_request, _record_event
from app.core.contracts import SecurityContext
from app.core.errors import ModelValidationError
from app.router.executor import QueryExecutor
from app.semantic.loader import SemanticLoader, semantic_version_for_files
from app.semantic.registry import tenant_bundle_path, validate_tenant_bundle

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["semantic releases"])
_CHECK_NAME = "Caliper semantic governance"
_SHA = re.compile(r"^[0-9a-f]{40}$")


class GitHubReleaseCheck(BaseModel):
    repository: str = Field(min_length=3, max_length=256)
    pull_number: int = Field(ge=1)
    head_sha: str = Field(pattern=r"^[0-9a-f]{40}$")


async def _github(token: str, repository: str, path: str) -> Any:
    try:
        return await asyncio.to_thread(_github_request, token, "GET", f"/repos/{repository}{path}")
    except RuntimeError as exc:
        logger.warning("GitHub release verification failed: %s", exc)
        raise HTTPException(status_code=502, detail="GitHub verification failed") from exc


async def _pull(token: str, repository: str, base_branch: str, number: int) -> dict[str, Any]:
    pull = await _github(token, repository, f"/pulls/{number}")
    if not isinstance(pull, dict):
        raise HTTPException(status_code=502, detail="GitHub pull request response is invalid")
    head, base = pull.get("head"), pull.get("base")
    if (
        not isinstance(head, dict)
        or not isinstance(base, dict)
        or not isinstance(head.get("repo"), dict)
        or not isinstance(base.get("repo"), dict)
        or head["repo"].get("full_name") != repository
        or base["repo"].get("full_name") != repository
        or base.get("ref") != base_branch
        or not isinstance(head.get("sha"), str)
        or not _SHA.fullmatch(head["sha"])
    ):
        raise HTTPException(status_code=409, detail="Pull request repository or branch is invalid")
    return pull


async def _changed_files(token: str, repository: str, number: int) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for page in range(1, 4):
        result = await _github(token, repository, f"/pulls/{number}/files?per_page=100&page={page}")
        if not isinstance(result, list) or not all(isinstance(item, dict) for item in result):
            raise HTTPException(status_code=502, detail="GitHub pull request files are invalid")
        files.extend(result)
        if len(result) < 100:
            return files
    raise HTTPException(status_code=409, detail="Pull request has too many changed files")


async def _verify_files(
    token: str,
    repository: str,
    tenant_path: str,
    revision: str,
    files: dict[str, bytes],
) -> None:
    ref = urllib.parse.quote(revision, safe="")
    for name, expected in files.items():
        path = urllib.parse.quote(f"{tenant_path}/{name}", safe="/")
        item = await _github(token, repository, f"/contents/{path}?ref={ref}")
        if (
            not isinstance(item, dict)
            or item.get("type") != "file"
            or item.get("encoding") != "base64"
            or not isinstance(item.get("content"), str)
        ):
            raise HTTPException(status_code=409, detail="GitHub semantic file is invalid")
        try:
            actual = base64.b64decode(item["content"].replace("\n", ""), validate=True)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(status_code=409, detail="GitHub semantic file is invalid") from exc
        if not hmac.compare_digest(actual, expected):
            raise HTTPException(status_code=409, detail="GitHub content differs from approval")
    models_path = urllib.parse.quote(f"{tenant_path}/models", safe="/")
    listing = await _github(token, repository, f"/contents/{models_path}?ref={ref}")
    if not isinstance(listing, list):
        raise HTTPException(status_code=409, detail="GitHub semantic model directory is invalid")
    expected_models = {name.removeprefix("models/") for name in files if name.startswith("models/")}
    actual_models = set()
    for item in listing:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise HTTPException(
                status_code=409, detail="GitHub semantic model directory is invalid"
            )
        if item["name"].endswith(".yaml"):
            if item.get("type") != "file":
                raise HTTPException(status_code=409, detail="GitHub semantic model is not a file")
            actual_models.add(item["name"])
    if actual_models != expected_models:
        raise HTTPException(status_code=409, detail="GitHub semantic model inventory differs")


def _validate_release(row: dict[str, Any]) -> dict[str, bytes]:
    files = _decode_release_files(row["source_files"])
    version = row["candidate_version"]
    if (
        row["approval_status"] != "approved"
        or row["artifact_type"] != "semantic_model"
        or not row["checker_user_id"]
        or row["checker_user_id"] == row["maker_user_id"]
        or row["artifact_digest"] != version.removeprefix("sha256:")
        or semantic_version_for_files(files) != version
        or row["base_version"] != row["active_version"]
    ):
        raise HTTPException(status_code=409, detail="Semantic release is stale or unapproved")
    return files


async def _release_row(request: Request, draft_id: uuid.UUID) -> dict[str, Any] | None:
    async with request.app.state.metadata_engine.connect() as connection:
        result = await connection.execute(
            text(
                """
                SELECT r.*, a.status AS approval_status, a.artifact_type, a.artifact_digest,
                       a.maker_user_id, a.checker_user_id, b.semantic_version AS active_version
                FROM semantic_releases r
                JOIN approval_requests a ON a.id=r.approval_id AND a.tenant_id=r.tenant_id
                JOIN tenant_semantic_bundles b ON b.tenant_id=r.tenant_id
                WHERE r.draft_id=:draft
                """
            ),
            {"draft": draft_id},
        )
        row = result.mappings().first()
        return dict(row) if row is not None else None


def _check_changed_files(
    changed: list[dict[str, Any]], tenant_path: str, files: dict[str, bytes]
) -> None:
    expected = {f"{tenant_path}/{name}" for name in files}
    if not changed or any(
        not isinstance(item.get("filename"), str)
        or item["filename"] not in expected
        or item.get("status") not in {"added", "modified", "unchanged"}
        or item.get("previous_filename") is not None
        for item in changed
    ):
        raise HTTPException(status_code=409, detail="Pull request changes unapproved files")


@router.post("/github/check-release", include_in_schema=False)
async def check_semantic_release(payload: GitHubReleaseCheck, request: Request) -> dict[str, str]:
    settings = request.app.state.settings
    secret = settings.github_governance_token
    if not secret or not settings.github_repository or not settings.github_token:
        raise HTTPException(status_code=503, detail="Semantic governance check is not configured")
    supplied = request.headers.get("x-caliper-governance-token", "")
    if not supplied or not hmac.compare_digest(supplied, secret.get_secret_value()):
        raise HTTPException(status_code=401, detail="Semantic governance authentication failed")
    if settings.environment != "local" and request.url.scheme != "https":
        raise HTTPException(status_code=400, detail="Semantic governance requires HTTPS")
    if payload.repository != settings.github_repository:
        raise HTTPException(status_code=403, detail="Repository does not match configuration")
    token = settings.github_token.get_secret_value()
    pull = await _pull(token, payload.repository, settings.github_base_branch, payload.pull_number)
    if pull["head"]["sha"] != payload.head_sha:
        raise HTTPException(status_code=409, detail="Pull request head changed")
    changed = await _changed_files(token, payload.repository, payload.pull_number)
    root = settings.github_semantic_root.rstrip("/")
    if not any(
        isinstance(item.get("filename"), str)
        and (item["filename"] == root or item["filename"].startswith(f"{root}/"))
        for item in changed
    ):
        return {"status": "not_applicable"}
    branch = pull["head"].get("ref")
    match = re.fullmatch(r"caliper/metric-draft-([0-9a-f-]{36})", branch or "")
    if match is None:
        raise HTTPException(status_code=403, detail="Semantic changes require a Caliper release")
    try:
        draft_id = uuid.UUID(match.group(1))
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Semantic release branch is invalid") from exc
    row = await _release_row(request, draft_id)
    if row is None or row["activated_at"] is not None:
        raise HTTPException(status_code=409, detail="Semantic release is unavailable")
    if row["pull_number"] is not None and row["pull_number"] != payload.pull_number:
        raise HTTPException(status_code=409, detail="Pull request does not match release")
    files = _validate_release(row)
    tenant_path = f"{root}/{tenant_bundle_path(row['tenant_id'])}"
    _check_changed_files(changed, tenant_path, files)
    await _verify_files(token, payload.repository, tenant_path, payload.head_sha, files)
    async with request.app.state.metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                UPDATE semantic_releases SET checked_head=:head, checked_at=NOW(),
                    pull_number=:number
                WHERE draft_id=:draft AND tenant_id=:tenant AND activated_at IS NULL
                """
            ),
            {
                "head": payload.head_sha,
                "number": payload.pull_number,
                "draft": draft_id,
                "tenant": row["tenant_id"],
            },
        )
    return {"status": "verified"}


@router.get("/semantic-releases")
async def list_semantic_releases(
    request: Request, context: SecurityContext = security_context_dependency
) -> list[dict[str, Any]]:
    is_checker = "approval:read" in context.scopes
    if not is_checker:
        require_scope(context, "metric_draft:read")
    async with request.app.state.metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(
                """
                SELECT r.draft_id, r.approval_id, r.base_version, r.candidate_version,
                       r.provider_url, r.pull_number, r.checked_head, r.merge_commit,
                       r.activated_at, a.status AS approval_status, a.maker_user_id
                FROM semantic_releases r
                JOIN approval_requests a ON a.id=r.approval_id AND a.tenant_id=r.tenant_id
                WHERE r.tenant_id=:tenant AND (:checker OR a.maker_user_id=:subject)
                ORDER BY r.created_at DESC LIMIT 200
                """
            ),
            {"tenant": context.tenant_id, "subject": context.subject, "checker": is_checker},
        )
        return [dict(row) for row in rows.mappings()]


@router.get("/semantic-releases/{draft_id}/files")
async def semantic_release_files(
    draft_id: uuid.UUID, request: Request, context: SecurityContext = security_context_dependency
) -> dict[str, Any]:
    row = await _release_row(request, draft_id)
    if row is None or row["tenant_id"] != context.tenant_id:
        raise HTTPException(status_code=404, detail="Semantic release not found")
    if "approval:read" not in context.scopes and (
        row["maker_user_id"] != context.subject or "metric_draft:read" not in context.scopes
    ):
        raise HTTPException(status_code=404, detail="Semantic release not found")
    files = _decode_release_files(row["source_files"])
    if semantic_version_for_files(files) != row["candidate_version"]:
        raise HTTPException(status_code=409, detail="Semantic release artifact changed")
    try:
        decoded = {name: content.decode("utf-8") for name, content in files.items()}
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=409, detail="Semantic release artifact is invalid") from exc
    return {"candidate_version": row["candidate_version"], "files": decoded}


async def _verify_protection(
    token: str, repository: str, branch: str, head: str, check_app_id: int
) -> None:
    escaped_branch = urllib.parse.quote(branch, safe="")
    protection = await _github(token, repository, f"/branches/{escaped_branch}/protection")
    if not isinstance(protection, dict):
        raise HTTPException(status_code=409, detail="Branch protection is unavailable")
    checks = protection.get("required_status_checks") or {}
    reviews = protection.get("required_pull_request_reviews") or {}
    enforce_admins = protection.get("enforce_admins")
    force_pushes = protection.get("allow_force_pushes")
    deletions = protection.get("allow_deletions")
    expected_check = {"context": _CHECK_NAME, "app_id": check_app_id}
    check_list = checks.get("checks") if isinstance(checks, dict) else None
    pinned_check = isinstance(check_list, list) and any(
        isinstance(item, dict)
        and item.get("context") == expected_check["context"]
        and item.get("app_id") == check_app_id
        for item in check_list
    )
    approval_count = (
        reviews.get("required_approving_review_count") if isinstance(reviews, dict) else None
    )
    if (
        not isinstance(checks, dict)
        or checks.get("strict") is not True
        or not pinned_check
        or not isinstance(reviews, dict)
        or not isinstance(approval_count, int)
        or isinstance(approval_count, bool)
        or approval_count < 1
        or reviews.get("dismiss_stale_reviews") is not True
        or not isinstance(enforce_admins, dict)
        or enforce_admins.get("enabled") is not True
        or not isinstance(force_pushes, dict)
        or force_pushes.get("enabled") is not False
        or not isinstance(deletions, dict)
        or deletions.get("enabled") is not False
    ):
        raise HTTPException(status_code=409, detail="Required GitHub branch protection is missing")
    name = urllib.parse.quote(_CHECK_NAME, safe="")
    path = (
        f"/commits/{head}/check-runs?check_name={name}&filter=latest&per_page=100"
    )
    result = await _github(token, repository, path)
    runs = result.get("check_runs") if isinstance(result, dict) else None
    matching = []
    if isinstance(runs, list):
        matching = [
            run
            for run in runs
            if (
                isinstance(run, dict)
                and run.get("name") == _CHECK_NAME
                and isinstance(run.get("app"), dict)
                and run["app"].get("id") == check_app_id
                and isinstance(run.get("id"), int)
            )
        ]
    latest = max(matching, key=lambda run: run["id"]) if matching else None
    if (
        latest is None
        or latest.get("status") != "completed"
        or latest.get("conclusion") != "success"
    ):
        raise HTTPException(
            status_code=409, detail="Required semantic governance check did not pass"
        )


@router.post("/semantic-releases/{draft_id}/activate")
async def activate_semantic_release(
    draft_id: uuid.UUID, request: Request, context: SecurityContext = security_context_dependency
) -> dict[str, str]:
    require_scope(context, "semantic:activate")
    if "semantic_steward" not in context.roles:
        raise HTTPException(status_code=403, detail="A semantic steward role is required")
    settings = request.app.state.settings
    if (
        not settings.github_repository
        or not settings.github_token
        or not settings.github_check_app_id
    ):
        raise HTTPException(status_code=503, detail="Protected GitHub activation is not configured")
    row = await _release_row(request, draft_id)
    if row is None or row["tenant_id"] != context.tenant_id:
        raise HTTPException(status_code=404, detail="Semantic release not found")
    if row["activated_at"] is not None:
        if row["active_version"] != row["candidate_version"]:
            raise HTTPException(status_code=409, detail="Semantic release is no longer active")
        return {"status": "activated", "semantic_version": row["candidate_version"]}
    files = _validate_release(row)
    if not row["pull_number"] or not row["checked_head"] or row["checked_at"] is None:
        raise HTTPException(status_code=409, detail="Semantic release has not passed its check")
    token = settings.github_token.get_secret_value()
    repository = settings.github_repository
    pull = await _pull(token, repository, settings.github_base_branch, row["pull_number"])
    if not pull.get("merged") or pull["head"]["sha"] != row["checked_head"]:
        raise HTTPException(status_code=409, detail="Approved pull request is not merged")
    branch = pull["head"].get("ref")
    if branch != f"caliper/metric-draft-{draft_id}":
        raise HTTPException(status_code=409, detail="Pull request branch does not match release")
    merge_commit = pull.get("merge_commit_sha")
    if not isinstance(merge_commit, str) or not _SHA.fullmatch(merge_commit):
        raise HTTPException(status_code=409, detail="GitHub merge commit is unavailable")
    changed = await _changed_files(token, repository, row["pull_number"])
    tenant_path = (
        f"{settings.github_semantic_root.rstrip('/')}/{tenant_bundle_path(context.tenant_id)}"
    )
    _check_changed_files(changed, tenant_path, files)
    await _verify_protection(
        token,
        repository,
        settings.github_base_branch,
        row["checked_head"],
        settings.github_check_app_id,
    )
    await _verify_files(token, repository, tenant_path, merge_commit, files)
    executor: QueryExecutor = request.app.state.query_executor
    local_path = executor.platform_semantic.root / tenant_bundle_path(context.tenant_id)
    if local_path.resolve() != local_path:
        raise HTTPException(status_code=409, detail="Deployed tenant bundle path is invalid")
    try:
        deployed = SemanticLoader(Path(local_path)).load()
        validate_tenant_bundle(executor.platform_semantic, deployed)
    except ModelValidationError as exc:
        raise HTTPException(
            status_code=409, detail=f"Deployed semantic bundle is invalid: {exc}"
        ) from exc
    if deployed.semantic_version != row["candidate_version"]:
        raise HTTPException(status_code=409, detail="Deployed bundle differs from approved content")
    async with request.app.state.metadata_engine.begin() as connection:
        current = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT r.checked_head, r.activated_at, a.status, a.checker_user_id,
                           a.maker_user_id, a.artifact_digest, b.semantic_version
                    FROM semantic_releases r
                    JOIN approval_requests a ON a.id=r.approval_id AND a.tenant_id=r.tenant_id
                    JOIN tenant_semantic_bundles b ON b.tenant_id=r.tenant_id
                    WHERE r.draft_id=:draft AND r.tenant_id=:tenant
                    FOR UPDATE OF r, a, b
                    """
                    ),
                    {"draft": draft_id, "tenant": context.tenant_id},
                )
            )
            .mappings()
            .first()
        )
        if current is None or current["activated_at"] is not None:
            raise HTTPException(
                status_code=409, detail="Semantic release changed during activation"
            )
        if (
            current["checked_head"] != row["checked_head"]
            or current["semantic_version"] != row["base_version"]
            or current["status"] != "approved"
            or not current["checker_user_id"]
            or current["checker_user_id"] == current["maker_user_id"]
            or current["artifact_digest"] != row["candidate_version"].removeprefix("sha256:")
        ):
            raise HTTPException(
                status_code=409, detail="Semantic release changed during activation"
            )
        await connection.execute(
            text(
                """
                UPDATE semantic_releases SET merge_commit=:merge, activated_at=NOW()
                WHERE draft_id=:draft AND tenant_id=:tenant
                """
            ),
            {"merge": merge_commit, "draft": draft_id, "tenant": context.tenant_id},
        )
        await connection.execute(
            text(
                """
                UPDATE tenant_semantic_bundles
                SET relative_path=:path, semantic_version=:version, approval_id=:approval,
                    updated_at=NOW()
                WHERE tenant_id=:tenant
                """
            ),
            {
                "path": tenant_bundle_path(context.tenant_id),
                "version": row["candidate_version"],
                "approval": row["approval_id"],
                "tenant": context.tenant_id,
            },
        )
        await connection.execute(
            text(
                """
                UPDATE metric_drafts SET status='merged', official_at=NOW(), updated_at=NOW()
                WHERE id=:draft AND tenant_id=:tenant
                """
            ),
            {"draft": draft_id, "tenant": context.tenant_id},
        )
    await _record_event(
        request,
        context,
        "draft_promoted",
        source_surface="semantic_activation",
        attributes={"semantic_version": row["candidate_version"]},
    )
    return {"status": "activated", "semantic_version": row["candidate_version"]}
