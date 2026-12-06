"""Which Git commit of the semantic repository is live.

The live commit SHA is stored in the metadata database, so every API replica
serves the same version and a restart never changes what users see. Making a
commit live is the only way the served semantic layer changes.
"""

import asyncio
import logging
import time
from collections import OrderedDict
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import ModelValidationError, SemanticBundleUnavailable
from app.gitrepo import GitError, GitRepo
from app.semantic.loader import SemanticLoader
from app.semantic.validation import load_and_validate

logger = logging.getLogger(__name__)


class SemanticState:
    def __init__(self, repo: GitRepo, engine: AsyncEngine, *, ttl_seconds: float = 5.0) -> None:
        self.repo = repo
        self._engine = engine
        self._ttl = ttl_seconds
        self._live_sha: str | None = None
        self._checked_at = 0.0
        self._bundles: OrderedDict[str, SemanticLoader] = OrderedDict()
        self._lock = asyncio.Lock()
        self.last_synced_at: datetime | None = None

    async def start(self, *, demo: bool = False) -> None:
        """Fetch the repository and load the live version.

        ``demo`` (the seeded local repository): if the live commit no longer exists because
        the demo repository was recreated, its newest commit is made live instead.
        """
        await asyncio.to_thread(self.repo.ensure)
        self.last_synced_at = datetime.now(UTC)
        async with self._engine.begin() as connection:
            row = (
                await connection.execute(text("SELECT live_sha FROM semantic_state WHERE id = 1"))
            ).first()
            if row is None:
                head = await asyncio.to_thread(self.repo.head)
                await self.load(head)
                await connection.execute(
                    text(
                        """
                        INSERT INTO semantic_state (id, live_sha, activated_by)
                        VALUES (1, :sha, 'caliper:first-start')
                        ON CONFLICT (id) DO NOTHING
                        """
                    ),
                    {"sha": head},
                )
        live = await self.live_sha()
        if demo and await asyncio.to_thread(self.repo.resolve, live) is None:
            await self.make_live(await asyncio.to_thread(self.repo.head), "caliper:demo-reseed")
        try:
            await self.current()
        except (SemanticBundleUnavailable, ModelValidationError) as exc:
            # Keep serving so a steward can make another version live from Changes.
            logger.error("The live metric version cannot be loaded: %s", exc)

    async def live_sha(self) -> str:
        now = time.monotonic()
        if self._live_sha is None or now - self._checked_at > self._ttl:
            async with self._engine.connect() as connection:
                sha = await connection.scalar(
                    text("SELECT live_sha FROM semantic_state WHERE id = 1")
                )
            if not isinstance(sha, str):
                raise SemanticBundleUnavailable("no semantic version is live yet")
            self._live_sha = sha
            self._checked_at = now
        return self._live_sha

    async def current(self) -> SemanticLoader:
        return await self.load(await self.live_sha())

    async def load(self, sha: str) -> SemanticLoader:
        cached = self._bundles.get(sha)
        if cached is not None:
            self._bundles.move_to_end(sha)
            return cached
        async with self._lock:
            cached = self._bundles.get(sha)
            if cached is not None:
                return cached
            try:
                files = await asyncio.to_thread(self.repo.read_files, sha)
            except GitError:
                # Another replica may have made a commit live that this one has not fetched.
                try:
                    await self.sync()
                    files = await asyncio.to_thread(self.repo.read_files, sha)
                except GitError as exc:
                    raise SemanticBundleUnavailable(str(exc)) from exc
            semantic = await asyncio.to_thread(load_and_validate, files, sha)
            self._bundles[sha] = semantic
            while len(self._bundles) > 8:
                self._bundles.popitem(last=False)
            return semantic

    async def sync(self) -> str:
        await asyncio.to_thread(self.repo.fetch)
        self.last_synced_at = datetime.now(UTC)
        return await asyncio.to_thread(self.repo.head)

    async def make_live(self, sha: str, activated_by: str) -> SemanticLoader:
        try:
            resolved = await asyncio.to_thread(self.repo.resolve_sha, sha)
        except GitError as exc:
            raise ModelValidationError(str(exc)) from exc
        semantic = await self.load(resolved)
        async with self._engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    UPDATE semantic_state
                    SET previous_sha = live_sha, live_sha = :sha,
                        activated_by = :by, activated_at = now()
                    WHERE id = 1 AND live_sha <> :sha
                    """
                ),
                {"sha": resolved, "by": activated_by},
            )
        self._live_sha = resolved
        self._checked_at = time.monotonic()
        return semantic

    async def details(self) -> dict[str, str | datetime | None]:
        async with self._engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        """
                        SELECT live_sha, previous_sha, activated_by, activated_at
                        FROM semantic_state WHERE id = 1
                        """
                    )
                )
            ).mappings().first()
        if row is None:
            raise SemanticBundleUnavailable("no semantic version is live yet")
        return dict(row)
