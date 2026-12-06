from pathlib import Path

import pytest

from app.gitrepo import GitError, GitRepo, seed_bare_repository


def _source(tmp_path: Path) -> Path:
    source = tmp_path / "source"
    (source / "models").mkdir(parents=True, exist_ok=True)
    (source / "models" / "orders.yaml").write_text("model:\n  name: orders\n")
    (source / "glossary.yaml").write_text("terms: []\n")
    return source


def _clone(tmp_path: Path, remote: Path, root: str = "semantic") -> GitRepo:
    repo = GitRepo(tmp_path / "cache.git", str(remote), root=root, author_name="Tester")
    repo.ensure()
    return repo


def test_reads_files_at_a_commit_relative_to_the_semantic_root(tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    assert seed_bare_repository(remote, _source(tmp_path), root="semantic")
    assert not seed_bare_repository(remote, _source(tmp_path), root="semantic")
    repo = _clone(tmp_path, remote)

    head = repo.head()
    assert repo.read_files(head) == {
        "glossary.yaml": b"terms: []\n",
        "models/orders.yaml": b"model:\n  name: orders\n",
    }
    assert [commit.sha for commit in repo.log()] == [head]


def test_draft_commit_push_and_diff_round_trip(tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    seed_bare_repository(remote, _source(tmp_path), root="semantic")
    repo = _clone(tmp_path, remote)
    base = repo.head()

    sha = repo.commit_files(
        base,
        {"models/orders.yaml": b"model:\n  name: orders\n  label: Orders\n"},
        "Add label",
        "caliper/drafts/orders",
        author_name="Ana Analyst",
        author_email="ana@example.com",
    )
    repo.push("caliper/drafts/orders")
    repo.fetch()

    assert repo.resolve("refs/remotes/origin/caliper/drafts/orders") == sha
    assert repo.is_ancestor(base, sha)
    commit = repo.commit(sha)
    assert (commit.subject, commit.author_name) == ("Add label", "Ana Analyst")
    [change] = repo.diff(base, sha)
    assert change.path == "models/orders.yaml"
    assert change.status == "modified"
    assert "+  label: Orders" in change.diff
    assert "Subject: [PATCH] Add label" in repo.format_patch(sha)


def test_rejects_unsafe_input_and_scrubs_credentials(tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    seed_bare_repository(remote, _source(tmp_path), root="semantic")
    repo = _clone(tmp_path, remote)

    with pytest.raises(GitError, match="not a commit id"):
        repo.read_files("--output=/tmp/x")
    with pytest.raises(GitError, match="invalid branch"):
        repo.commit_files(repo.head(), {}, "x", "../escape")
    with pytest.raises(GitError):
        GitRepo(tmp_path / "other.git", str(remote), root="../outside")

    secret = GitRepo(
        tmp_path / "secret.git", "https://user:hunter2@127.0.0.1:9/repo.git", https_token="tok3n"
    )
    assert secret.safe_remote == "https://***@127.0.0.1:9/repo.git"
    with pytest.raises(GitError) as failure:
        secret.ensure()
    assert "hunter2" not in str(failure.value)
    assert "tok3n" not in str(failure.value)
