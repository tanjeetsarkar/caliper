"""A small, host-agnostic wrapper around the ``git`` command line.

Caliper keeps a bare clone of the semantic repository. Reads always target an
explicit commit (``git show``-style), so every replica can load exactly the same
version without a working tree. Draft commits are written with a temporary
index, so no checkout is ever modified.
"""

import base64
import os
import re
import shlex
import subprocess
import tempfile
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_SHA = re.compile(r"[0-9a-f]{7,40}")
_BRANCH = re.compile(r"[A-Za-z0-9._/-]+")
_URL_CREDENTIALS = re.compile(r"(://)[^/@\s]+@")


class GitError(RuntimeError):
    pass


@dataclass(frozen=True)
class Commit:
    sha: str
    subject: str
    author_name: str
    author_email: str
    committed_at: datetime


@dataclass(frozen=True)
class FileChange:
    path: str
    status: Literal["added", "modified", "deleted"]
    diff: str


def _validate_branch(branch: str) -> str:
    if (
        not _BRANCH.fullmatch(branch)
        or branch.startswith(("-", "/"))
        or branch.endswith(("/", ".lock"))
        or ".." in branch
        or "//" in branch
    ):
        raise GitError(f"invalid branch name: {branch}")
    return branch


def _validate_root(root: str) -> str:
    cleaned = root.strip().strip("/")
    if cleaned in {"", "."}:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", cleaned) or any(
        part in {"", ".", ".."} for part in cleaned.split("/")
    ):
        raise GitError("SEMANTIC_ROOT must be a relative path inside the repository")
    return cleaned


class GitRepo:
    def __init__(
        self,
        path: str | Path,
        remote_url: str,
        *,
        branch: str = "main",
        root: str = "",
        author_name: str = "Caliper",
        author_email: str = "caliper@localhost",
        ssh_key_path: str | None = None,
        https_username: str = "oauth2",
        https_token: str | None = None,
    ) -> None:
        self.path = Path(path).resolve()
        self.remote_url = remote_url
        self.branch = _validate_branch(branch)
        self.root = _validate_root(root)
        self.author_name = author_name
        self.author_email = author_email
        self._ssh_key_path = ssh_key_path
        self._https_username = https_username
        self._https_token = https_token
        self._lock = threading.RLock()

    @property
    def tracking_ref(self) -> str:
        return f"refs/remotes/origin/{self.branch}"

    @property
    def safe_remote(self) -> str:
        return _URL_CREDENTIALS.sub(r"\1***@", self.remote_url)

    def ensure(self) -> None:
        """Create the bare clone if needed, point it at the configured remote and fetch."""
        with self._lock:
            if not (self.path / "HEAD").is_file():
                self.path.mkdir(parents=True, exist_ok=True)
                self._git("init", "--bare", "--quiet")
                self._git("remote", "add", "origin", self.remote_url)
            else:
                self._git("remote", "set-url", "origin", self.remote_url)
            self._git(
                "config", "--replace-all", "remote.origin.fetch",
                "+refs/heads/*:refs/remotes/origin/*",
            )
            self.fetch()

    def fetch(self) -> None:
        with self._lock:
            self._git("fetch", "--prune", "--quiet", "origin", network=True)

    def head(self) -> str:
        sha = self.resolve(self.tracking_ref)
        if sha is None:
            raise GitError(f"branch '{self.branch}' was not found on the remote")
        return sha

    def resolve(self, revision: str) -> str | None:
        if revision.startswith("-"):
            return None
        result = self._run(["rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}"])
        if result.returncode != 0:
            return None
        return result.stdout.decode().strip()

    def resolve_sha(self, sha: str) -> str:
        if not _SHA.fullmatch(sha):
            raise GitError("not a commit id")
        resolved = self.resolve(sha)
        if resolved is None:
            raise GitError(f"commit {sha} is not known; try Sync first")
        return resolved

    def log(self, revision: str | None = None, limit: int = 50) -> list[Commit]:
        output = self._git(
            "log",
            f"--max-count={limit}",
            "--format=%H%x1f%s%x1f%an%x1f%ae%x1f%cI%x1e",
            revision or self.tracking_ref,
            "--",
            self.root or ".",
        )
        return [_parse_commit(record) for record in output.split("\x1e") if record.strip()]

    def commit(self, sha: str) -> Commit:
        output = self._git(
            "show", "-s", "--format=%H%x1f%s%x1f%an%x1f%ae%x1f%cI", self.resolve_sha(sha)
        )
        return _parse_commit(output)

    def message(self, sha: str) -> str:
        return self._git("show", "-s", "--format=%B", self.resolve_sha(sha))

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        result = self._run(["merge-base", "--is-ancestor", ancestor, descendant])
        return result.returncode == 0

    def read_files(self, sha: str) -> dict[str, bytes]:
        """Return every file below the semantic root at ``sha``, keyed by root-relative path."""
        commit = self.resolve_sha(sha)
        listing = self._git_bytes(
            "ls-tree", "-r", "-z", "--full-tree", commit, "--", self.root or "."
        )
        files: dict[str, bytes] = {}
        prefix = f"{self.root}/" if self.root else ""
        for entry in listing.split(b"\0"):
            if not entry:
                continue
            meta, _, raw_path = entry.partition(b"\t")
            _mode, kind, object_id = meta.decode().split()
            path = raw_path.decode("utf-8")
            if kind != "blob" or not path.startswith(prefix):
                continue
            files[path[len(prefix) :]] = self._git_bytes("cat-file", "blob", object_id)
        return files

    def diff(self, base: str | None, sha: str) -> list[FileChange]:
        head = self.resolve_sha(sha)
        start = self.resolve_sha(base) if base else EMPTY_TREE
        names = self._git_bytes(
            "diff", "--no-renames", "--name-status", "-z", start, head, "--", self.root or "."
        ).split(b"\0")
        statuses = {"A": "added", "M": "modified", "D": "deleted"}
        changes: list[FileChange] = []
        prefix = f"{self.root}/" if self.root else ""
        for index in range(0, len(names) - 1, 2):
            code, path = names[index].decode(), names[index + 1].decode("utf-8")
            patch = self._git("diff", "--no-renames", start, head, "--", path)
            changes.append(
                FileChange(
                    path=path[len(prefix) :] if path.startswith(prefix) else path,
                    status=statuses.get(code[:1], "modified"),  # type: ignore[arg-type]
                    diff=patch,
                )
            )
        return changes

    def commit_files(
        self,
        base: str,
        files: Mapping[str, bytes],
        message: str,
        branch: str,
        *,
        author_name: str | None = None,
        author_email: str | None = None,
    ) -> str:
        """Commit ``files`` (root-relative paths) on top of ``base`` and point ``branch`` at it."""
        branch = _validate_branch(branch)
        parent = self.resolve_sha(base)
        prefix = f"{self.root}/" if self.root else ""
        with self._lock, tempfile.TemporaryDirectory(prefix="caliper-index-") as scratch:
            env = {"GIT_INDEX_FILE": str(Path(scratch) / "index")}
            self._git("read-tree", parent, env=env)
            for relative, content in files.items():
                _validate_root(relative)
                blob = self._git("hash-object", "-w", "--stdin", input=content).strip()
                self._git(
                    "update-index", "--add", "--cacheinfo", f"100644,{blob},{prefix}{relative}",
                    env=env,
                )
            tree = self._git("write-tree", env=env).strip()
            name = author_name or self.author_name
            email = author_email or self.author_email
            identity = {
                "GIT_AUTHOR_NAME": name,
                "GIT_AUTHOR_EMAIL": email,
                "GIT_COMMITTER_NAME": self.author_name,
                "GIT_COMMITTER_EMAIL": self.author_email,
            }
            commit = self._git(
                "commit-tree", tree, "-p", parent, "-F", "-",
                env=identity, input=message.encode("utf-8"),
            ).strip()
            self._git("update-ref", f"refs/heads/{branch}", commit)
            return commit

    def push(self, branch: str) -> None:
        branch = _validate_branch(branch)
        with self._lock:
            self._git(
                "push", "--quiet", "origin", f"+refs/heads/{branch}:refs/heads/{branch}",
                network=True,
            )

    def format_patch(self, sha: str) -> str:
        return self._git("format-patch", "-1", "--stdout", self.resolve_sha(sha))

    def _environment(self) -> dict[str, str]:
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("GIT_", "SSH_ASKPASS"))
        }
        env.update(
            {
                "GIT_DIR": str(self.path),
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_CONFIG_NOSYSTEM": "1",
                "LC_ALL": "C",
            }
        )
        if self._ssh_key_path:
            env["GIT_SSH_COMMAND"] = (
                f"ssh -i {shlex.quote(self._ssh_key_path)} -o IdentitiesOnly=yes "
                "-o StrictHostKeyChecking=accept-new -o BatchMode=yes"
            )
        if self._https_token:
            credentials = base64.b64encode(
                f"{self._https_username}:{self._https_token}".encode()
            ).decode()
            env.update(
                {
                    "GIT_CONFIG_COUNT": "1",
                    "GIT_CONFIG_KEY_0": "http.extraHeader",
                    "GIT_CONFIG_VALUE_0": f"Authorization: Basic {credentials}",
                }
            )
        return env

    def _run(
        self,
        args: list[str],
        *,
        env: Mapping[str, str] | None = None,
        input: bytes | None = None,
        network: bool = False,
    ) -> subprocess.CompletedProcess[bytes]:
        environment = self._environment()
        if env:
            environment.update(env)
        try:
            return subprocess.run(
                ["git", *args],
                env=environment,
                input=input,
                capture_output=True,
                timeout=120 if network else 30,
                check=False,
            )
        except FileNotFoundError as exc:
            raise GitError("the git command is not installed") from exc
        except subprocess.TimeoutExpired as exc:
            raise GitError(f"git {args[0]} timed out") from exc

    def _git_bytes(
        self,
        *args: str,
        env: Mapping[str, str] | None = None,
        input: bytes | None = None,
        network: bool = False,
    ) -> bytes:
        result = self._run(list(args), env=env, input=input, network=network)
        if result.returncode != 0:
            detail = self._scrub(result.stderr.decode(errors="replace"))
            raise GitError(f"git {args[0]} failed: {detail}")
        return result.stdout

    def _git(
        self,
        *args: str,
        env: Mapping[str, str] | None = None,
        input: bytes | None = None,
        network: bool = False,
    ) -> str:
        return self._git_bytes(*args, env=env, input=input, network=network).decode(
            "utf-8", errors="replace"
        )

    def _scrub(self, message: str) -> str:
        cleaned = _URL_CREDENTIALS.sub(r"\1***@", message.strip())
        if self._https_token:
            cleaned = cleaned.replace(self._https_token, "***")
        return cleaned[:500]


def _parse_commit(record: str) -> Commit:
    sha, subject, author_name, author_email, committed_at = record.strip().split("\x1f")
    return Commit(
        sha=sha,
        subject=subject,
        author_name=author_name,
        author_email=author_email,
        committed_at=datetime.fromisoformat(committed_at),
    )


def seed_bare_repository(
    path: str | Path, source_dir: str | Path, *, root: str = "", branch: str = "main"
) -> bool:
    """Create a local bare repository holding ``source_dir`` (used by the offline demo).

    Returns ``False`` when the repository already exists.
    """
    target = Path(path).resolve()
    if (target / "HEAD").is_file():
        return False
    source = Path(source_dir).resolve()
    files = {
        file.relative_to(source).as_posix(): file.read_bytes()
        for file in sorted(source.rglob("*"))
        if file.is_file() and "__pycache__" not in file.parts
    }
    target.mkdir(parents=True, exist_ok=True)
    repo = GitRepo(target, str(target), branch=branch, root=root, author_name="Caliper demo")
    repo._git("init", "--bare", "--quiet")
    prefix = f"{repo.root}/" if repo.root else ""
    with tempfile.TemporaryDirectory(prefix="caliper-index-") as scratch:
        env = {"GIT_INDEX_FILE": str(Path(scratch) / "index")}
        for relative, content in files.items():
            blob = repo._git("hash-object", "-w", "--stdin", input=content).strip()
            repo._git(
                "update-index", "--add", "--cacheinfo", f"100644,{blob},{prefix}{relative}",
                env=env,
            )
        tree = repo._git("write-tree", env=env).strip()
    identity = {
        "GIT_AUTHOR_NAME": "Caliper demo",
        "GIT_AUTHOR_EMAIL": "demo@caliper.local",
        "GIT_COMMITTER_NAME": "Caliper demo",
        "GIT_COMMITTER_EMAIL": "demo@caliper.local",
        # Fixed dates make the commit id depend only on the content, so a re-seeded demo
        # repository keeps the version that is already live in the database.
        "GIT_AUTHOR_DATE": "2024-01-01T00:00:00+0000",
        "GIT_COMMITTER_DATE": "2024-01-01T00:00:00+0000",
    }
    commit = repo._git(
        "commit-tree", tree, "-F", "-", env=identity,
        input=b"Add demo semantic models\n",
    ).strip()
    repo._git("update-ref", f"refs/heads/{_validate_branch(branch)}", commit)
    repo._git("symbolic-ref", "HEAD", f"refs/heads/{branch}")
    return True
