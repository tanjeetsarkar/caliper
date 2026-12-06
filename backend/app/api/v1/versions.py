"""Versions of the semantic layer = commits on the tracked Git branch.

Caliper never merges anything. Teams review and merge with their own Git tooling;
Caliper lists the commits on the tracked branch, shows what each would change,
and lets a steward make one *live*. Changes that touch a regulated model need one
approval from a steward other than the author before they can go live.
"""

import asyncio
import re
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import text

from app.api.dependencies import require_scope, security_context_dependency
from app.core.contracts import SecurityContext
from app.core.errors import ModelValidationError, SemanticBundleUnavailable
from app.gitrepo import Commit, GitError, GitRepo
from app.semantic.loader import SemanticLoader
from app.semantic.state import SemanticState

router = APIRouter(prefix="/api/v1/versions", tags=["versions"])

_SUBJECT_TRAILER = re.compile(r"^Caliper-Subject:\s*(\S+)\s*$", re.MULTILINE)


class Approval(BaseModel):
    by: str
    at: datetime


class Version(BaseModel):
    sha: str
    short_sha: str
    subject: str
    author: str
    committed_at: datetime
    state: Literal["live", "available", "previous", "invalid"]
    regulated_change: bool
    approvals: list[Approval]
    approvals_required: Literal[0, 1]
    errors: list[str]


class VersionList(BaseModel):
    live: Version | None
    branch: str
    remote: str | None
    last_synced_at: datetime | None
    versions: list[Version]


class DiffFile(BaseModel):
    path: str
    status: Literal["added", "modified", "deleted"]
    diff: str


class DiffSummary(BaseModel):
    metrics_added: list[str]
    metrics_changed: list[str]
    metrics_removed: list[str]
    models_changed: list[str]


class VersionDiff(BaseModel):
    sha: str
    base_sha: str | None
    files: list[DiffFile]
    summary: DiffSummary


def _state(request: Request) -> SemanticState:
    state: SemanticState | None = getattr(request.app.state, "semantic_state", None)
    if state is None:
        raise HTTPException(status_code=503, detail="The semantic Git repository is not set up")
    return state


def _error(status: int, code: str, message: str, **extra: Any) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message, **extra})


class _Inspector:
    """Caches what a commit changes relative to the live version, per request."""

    def __init__(self, state: SemanticState, live: str) -> None:
        self.state = state
        self.repo: GitRepo = state.repo
        self.live = live
        # False when the live commit is missing from Git (e.g. history was rewritten);
        # every other commit is then compared with an empty repository.
        self.live_known = self.repo.resolve(live) is not None
        self._live_bundle: SemanticLoader | None = None

    @property
    def base(self) -> str | None:
        return self.live if self.live_known else None

    async def live_bundle(self) -> SemanticLoader | None:
        if self._live_bundle is None and self.live_known:
            self._live_bundle, _ = await self.bundle(self.live)
        return self._live_bundle

    async def bundle(self, sha: str) -> tuple[SemanticLoader | None, list[str]]:
        try:
            return await self.state.load(sha), []
        except (ModelValidationError, SemanticBundleUnavailable) as exc:
            return None, [str(exc)]

    async def regulated_change(self, sha: str, bundle: SemanticLoader | None) -> bool:
        if sha == self.live:
            return False
        changes = await asyncio.to_thread(self.repo.diff, self.base, sha)
        changed = {change.path for change in changes}
        if not changed:
            return False
        live = await self.live_bundle()
        for loader in (live, bundle):
            if loader is None:
                continue
            for model in loader.regulated_models():
                if loader.model_paths.get(model) in changed:
                    return True
        # An unreadable bundle cannot prove it leaves regulated models alone.
        return bundle is None


async def _approvals(request: Request, shas: list[str]) -> dict[str, list[Approval]]:
    if not shas:
        return {}
    async with request.app.state.metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT sha, approved_by, approved_at FROM version_approvals "
                "WHERE sha = ANY(:shas) ORDER BY approved_at"
            ),
            {"shas": shas},
        )
        result: dict[str, list[Approval]] = {}
        for row in rows.mappings():
            result.setdefault(row["sha"], []).append(
                Approval(by=row["approved_by"], at=row["approved_at"])
            )
        return result


async def _version(
    inspector: _Inspector,
    commit: Commit,
    approvals: list[Approval],
    *,
    validate: bool,
) -> Version:
    state: Literal["live", "available", "previous", "invalid"]
    errors: list[str] = []
    bundle: SemanticLoader | None = None
    if commit.sha == inspector.live:
        state = "live"
        bundle = await inspector.live_bundle()
    else:
        older = inspector.live_known and await asyncio.to_thread(
            inspector.repo.is_ancestor, commit.sha, inspector.live
        )
        state = "previous" if older else "available"
        if validate or state == "available":
            bundle, errors = await inspector.bundle(commit.sha)
            if errors:
                state = "invalid"
    regulated = (
        await inspector.regulated_change(commit.sha, bundle) if state != "live" else False
    )
    return Version(
        sha=commit.sha,
        short_sha=commit.sha[:8],
        subject=commit.subject,
        author=commit.author_name,
        committed_at=commit.committed_at,
        state=state,
        regulated_change=regulated,
        approvals=approvals,
        approvals_required=1 if regulated else 0,
        errors=errors,
    )


async def _list(request: Request) -> VersionList:
    state = _state(request)
    live = await state.live_sha()
    inspector = _Inspector(state, live)
    try:
        commits = await asyncio.to_thread(state.repo.log, None, 50)
    except GitError as exc:
        raise HTTPException(status_code=503, detail=f"Could not read Git history: {exc}") from exc
    if live not in {commit.sha for commit in commits}:
        try:
            commits.append(await asyncio.to_thread(state.repo.commit, live))
        except GitError:
            pass
    approvals = await _approvals(request, [commit.sha for commit in commits])
    versions = [
        await _version(inspector, commit, approvals.get(commit.sha, []), validate=False)
        for commit in commits
    ]
    return VersionList(
        live=next((version for version in versions if version.state == "live"), None),
        branch=state.repo.branch,
        remote=state.repo.safe_remote,
        last_synced_at=state.last_synced_at,
        versions=versions,
    )


async def _single(request: Request, sha: str) -> tuple[_Inspector, Version]:
    state = _state(request)
    try:
        resolved = await asyncio.to_thread(state.repo.resolve_sha, sha)
        commit = await asyncio.to_thread(state.repo.commit, resolved)
    except GitError as exc:
        raise _error(404, "unknown_version", str(exc)) from exc
    inspector = _Inspector(state, await state.live_sha())
    approvals = (await _approvals(request, [resolved])).get(resolved, [])
    return inspector, await _version(inspector, commit, approvals, validate=True)


@router.get("")
async def list_versions(
    request: Request, context: SecurityContext = security_context_dependency
) -> VersionList:
    require_scope(context, "catalog:read")
    return await _list(request)


@router.post("/sync")
async def sync_versions(
    request: Request, context: SecurityContext = security_context_dependency
) -> VersionList:
    require_scope(context, "catalog:read")
    try:
        await _state(request).sync()
    except GitError as exc:
        raise HTTPException(
            status_code=503, detail=f"Could not fetch from the Git remote: {exc}"
        ) from exc
    return await _list(request)


def _metrics(loader: SemanticLoader | None) -> dict[str, dict[str, Any]]:
    if loader is None:
        return {}
    return {
        f"{model}.{metric['name']}": metric
        for model, document in loader.models.items()
        for metric in document["model"].get("metrics", [])
    }


@router.get("/{sha}/diff")
async def version_diff(
    sha: str, request: Request, context: SecurityContext = security_context_dependency
) -> VersionDiff:
    require_scope(context, "catalog:read")
    state = _state(request)
    try:
        resolved = await asyncio.to_thread(state.repo.resolve_sha, sha)
        live = await state.live_sha()
        base: str | None = live if await asyncio.to_thread(state.repo.resolve, live) else None
        if resolved == live:
            base = await asyncio.to_thread(state.repo.resolve, f"{resolved}^")
        changes = await asyncio.to_thread(state.repo.diff, base, resolved)
    except GitError as exc:
        raise _error(404, "unknown_version", str(exc)) from exc
    inspector = _Inspector(state, live)
    new_bundle, _ = await inspector.bundle(resolved)
    old_bundle = (await inspector.bundle(base))[0] if base else None
    before, after = _metrics(old_bundle), _metrics(new_bundle)
    changed_paths = {change.path for change in changes}
    models = {
        model
        for loader in (old_bundle, new_bundle)
        if loader is not None
        for model, path in loader.model_paths.items()
        if path in changed_paths
    }
    return VersionDiff(
        sha=resolved,
        base_sha=base,
        files=[DiffFile(path=c.path, status=c.status, diff=c.diff) for c in changes],
        summary=DiffSummary(
            metrics_added=sorted(set(after) - set(before)),
            metrics_changed=sorted(
                name for name in set(after) & set(before) if after[name] != before[name]
            ),
            metrics_removed=sorted(set(before) - set(after)),
            models_changed=sorted(models),
        ),
    )


def is_author(commit: Commit, message: str, context: SecurityContext) -> bool:
    identities = {context.subject.casefold()}
    if context.display_name:
        identities.add(context.display_name.casefold())
    authors = {commit.author_name.casefold(), commit.author_email.casefold()}
    authors.add(commit.author_email.split("@", 1)[0].casefold())
    authors.update(match.casefold() for match in _SUBJECT_TRAILER.findall(message))
    return bool(identities & authors)


@router.post("/{sha}/approve")
async def approve_version(
    sha: str, request: Request, context: SecurityContext = security_context_dependency
) -> Version:
    require_scope(context, "versions:approve")
    inspector, version = await _single(request, sha)
    if not version.regulated_change:
        raise _error(
            409, "approval_not_needed", "This version does not change a regulated model"
        )
    commit = await asyncio.to_thread(inspector.repo.commit, version.sha)
    message = await asyncio.to_thread(inspector.repo.message, version.sha)
    if is_author(commit, message, context):
        raise _error(403, "self_approval", "Someone other than the author must approve this")
    async with request.app.state.metadata_engine.begin() as connection:
        await connection.execute(
            text(
                "INSERT INTO version_approvals (sha, approved_by) VALUES (:sha, :by) "
                "ON CONFLICT DO NOTHING"
            ),
            {"sha": version.sha, "by": context.display_name or context.subject},
        )
    return (await _single(request, version.sha))[1]


@router.post("/{sha}/make-live")
async def make_live(
    sha: str, request: Request, context: SecurityContext = security_context_dependency
) -> Version:
    require_scope(context, "versions:activate")
    inspector, version = await _single(request, sha)
    if version.state == "live":
        return version
    if version.state == "invalid":
        raise _error(
            422, "invalid_version", "This version has errors", errors=version.errors
        )
    if len(version.approvals) < version.approvals_required:
        raise _error(
            409,
            "approval_required",
            "This change touches a regulated model and needs a steward's approval first",
        )
    try:
        await inspector.state.make_live(version.sha, context.display_name or context.subject)
    except (ModelValidationError, SemanticBundleUnavailable) as exc:
        raise _error(422, "invalid_version", "This version has errors", errors=[str(exc)]) from exc
    return (await _single(request, version.sha))[1]
