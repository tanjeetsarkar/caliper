# Connect your Git repository

Metric definitions live in a Git repository that you own. Caliper reads it, and writes to
it only when an analyst submits a draft (to a separate `caliper/drafts/…` branch, never
to your main branch).

Any Git host works: GitHub, GitLab, Bitbucket, Azure Repos, Gitea, or a bare repository
on a server. Caliper uses only standard Git over SSH or HTTPS.

## 1. Create the repository

Start from this repository's [`semantic_models/`](../../semantic_models) folder:

```text
metrics-repo/
└── semantic_models/          ← SEMANTIC_ROOT (any folder name, or the repo root)
    ├── project.yaml          ← data sources and defaults
    ├── glossary.yaml         ← business terms
    └── models/
        ├── orders.yaml       ← one file per data set
        └── …
```

```bash
mkdir metrics-repo && cp -r caliper/semantic_models metrics-repo/
cd metrics-repo && git init -b main && git add . && git commit -m "Initial metrics"
git remote add origin git@git.example.com:analytics/metrics.git && git push -u origin main
```

Then edit the models for your tables (see [define metrics](define-metrics.md)).

## 2. Give Caliper access

Pick one:

**SSH deploy key** (recommended)

```bash
ssh-keygen -t ed25519 -N "" -f caliper_deploy_key -C caliper
```

Add `caliper_deploy_key.pub` to the repository as a deploy key. Grant **write** access
if analysts should be able to push drafts; read-only also works (they then use
**Download patch**). Then configure:

```bash
SEMANTIC_REPO_URL=git@git.example.com:analytics/metrics.git
GIT_SSH_KEY_PATH=/run/secrets/git_key       # where the private key is mounted
```

**HTTPS token**

```bash
SEMANTIC_REPO_URL=https://git.example.com/analytics/metrics.git
GIT_HTTPS_USERNAME=oauth2                   # what your host expects, e.g. x-access-token
GIT_HTTPS_TOKEN=…                           # a token with read (and optionally write) access
```

## 3. Other settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `SEMANTIC_REPO_BRANCH` | `main` | The branch whose commits can be made live. |
| `SEMANTIC_ROOT` | `semantic_models` | Folder holding `project.yaml`. Use `.` for the repository root. |
| `SEMANTIC_SYNC_INTERVAL` | `0` | Fetch new commits every N seconds. `0` = only when someone presses **Sync**. |
| `GIT_AUTHOR_NAME` / `GIT_AUTHOR_EMAIL` | `Caliper` | Committer of draft commits (the author is the analyst). |

## 4. What happens on first start

Caliper fetches the branch and makes its latest commit **live**, if it is valid. After
that, new commits only become live when a steward presses **Make live** on the
**Changes** page. The live version is stored in Caliper's database, so restarts and
multiple instances agree on it.

## Reviews and CI belong to your Git host

Caliper does not create pull requests or talk to any Git host's API. Use your host's
features the way your team prefers, for example:

- protect `main` and require a review for changes under `semantic_models/`
  (a CODEOWNERS file works well);
- run `caliper validate` in CI on every pull request (see the
  [command line reference](../reference/cli.md) for ready-to-copy CI snippets);
- open a pull/merge request from the `caliper/drafts/<metric>` branch that **Submit**
  pushed.

Caliper adds a second, independent safeguard on top: a change to a data set marked
`tier: regulated` needs a steward who did not write it to **Approve** before it can go live.
