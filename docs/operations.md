# Operations and release readiness

## Status

The implementation has local automated coverage for tenant isolation,
governance, actual MCP protocol calls, spreadsheet code handling, and SLO
calculations. GitHub provider calls and spreadsheet hosts are simulated in
tests. A real deployment target, GitHub branch protection and check
attachment, Excel/Google execution, production identity, and production
warehouse/network security have not been verified. Do not treat local test
success as launch sign-off.

Before any real rollout, owners must establish a deployment target, backups,
data retention, monitoring, access controls, incident response, and an
end-to-end acceptance environment. The Compose setup is a local demo, not a
production template.

## Identity, network, and configuration

`ENV=local` enables the demo token issuer; disable it outside local
development. A non-local `JWT_SECRET` must be a non-placeholder value of at
least 32 characters. The current backend verifies a configured JWT signature
and required claims (`sub`, `iat`, `exp`, `tenant_id`, `roles`,
`rls_attributes`, and scopes), but does not implement OIDC discovery,
issuer/audience validation, revocation lookup, or a production frontend sign-in
flow. Integrate and verify those boundaries before launch.

Use HTTPS, a managed secret store, and least-privilege database, deployment, and
GitHub identities. The default CORS policy permits the local frontend origin;
for a non-local browser deployment, provide a same-origin API proxy or an
appropriately reviewed deployment policy. Only
`POST /api/v1/spreadsheets/refresh` and its preflight permit any origin, with
no credentialed CORS; its short-lived single-use code is the bearer secret.
Ensure the proxy preserves this endpoint's `no-store` and CORS headers. The
code issuer and all other APIs remain authenticated and are not opened by
this exception.

The governance-check endpoint enforces the request scheme outside local mode;
other endpoints rely on the deployment to enforce HTTPS. Terminate TLS and
configure trusted proxy forwarding correctly; never trust arbitrary forwarded
headers from the public internet. Avoid logging tokens, refresh codes, webhook
payloads, or sensitive query data.

## Configure protected GitHub releases

Configure the backend with `GITHUB_REPOSITORY` (`owner/repo`),
`GITHUB_TOKEN`, `GITHUB_BASE_BRANCH`, `GITHUB_SEMANTIC_ROOT`,
`GITHUB_GOVERNANCE_TOKEN` (at least 32 characters), and
`GITHUB_CHECK_APP_ID`. The token needs the repository permissions required to
create branches and pull requests and read repository contents, pull requests,
check runs, and branch protection. Restrict its access to the intended
repository. `GITHUB_SEMANTIC_ROOT` is the repository-relative semantic root;
tenant files are placed below its `tenants/<tenant-hash>` directory.

Install the trusted-base [workflow](../.github/workflows/semantic-governance.yml)
on the base branch. Set GitHub Actions secrets `CALIPER_GOVERNANCE_URL` to the
reachable HTTPS application origin and `CALIPER_GOVERNANCE_TOKEN` to the same
secret as the backend's `GITHUB_GOVERNANCE_TOKEN`. The runner must reach that
origin; the default local Docker network does not provide external
masquerading. The workflow fails closed when the service or secrets are
unavailable, including for PRs that otherwise do not change semantic files.

Protect the base branch with all of these conditions, which activation checks:

- Require the **Caliper semantic governance** status check, pinned to the
  expected GitHub App ID, and require the branch to be up to date.
- Require at least one approving PR review and dismiss stale reviews.
- Enforce protection for administrators; disallow force pushes and deletion.

Verify the actual check's App ID and attachment to the PR head in the target
repository rather than assuming one. The check inspects only approved tenant
release changes under the semantic root; ordinary PRs cannot modify the shared
baseline through this workflow. Plan a separate, controlled platform-change
process before changing that baseline.

Optionally configure `GITHUB_WEBHOOK_SECRET` and a signed pull-request webhook
to `/api/v1/github/webhook` for merge events. The webhook records an eligible
merge but does not activate a release. Activation queries GitHub again and
does not rely on the webhook as its authority.

### Staging and activation

The maker requests approval; a different qualified checker reviews the exact
immutable files. After approval the maker opens the PR, the required trusted
check passes, and GitHub merges it. Stage the complete approved bundle at the
local semantic root's `tenants/<sha256(tenant_id)>` path, preserving exact
names and bytes and without symlinks. A steward with `semantic:activate` then
activates the release. All replicas must eventually read the same exact
approved bundle.

**Current limitation:** each tenant has one on-disk directory, not immutable
versioned directories. Staging a later release overwrites the active on-disk
files. A running process may still hold the old in-memory version, while a
new or restarted process fails closed until activation. There is no automated
atomic multi-replica rollout or rollback. Schedule controlled maintenance,
retain the previous exact bytes, coordinate staging and activation, and verify
each instance; restore the previous bytes if activation fails. The local
Compose semantic mount is read-only inside the container.

The shared baseline is also version-pinned. Changing it in place can make
tenants still pinned to the old baseline unavailable on restart; a safe
baseline migration process is not yet implemented. Never work around a
version mismatch by editing database pointers or disabling protection.
Operators with direct database, GitHub administration, workflow, or deployment
access remain outside application enforcement.

## Interpreting health

Except dead tiles, metrics use a rolling 30-day UTC window:

| Measure | Evidence and threshold |
| --- | --- |
| Live query p95 | Completed non-cache/non-rollup dashboard queries; target at most 3,000 ms. |
| Interactive slice p95 | Completed cached, coalesced, or rollup dashboard queries; target at most 250 ms. |
| Fast path | Cached/coalesced/rollup results divided by completed dashboard queries; target at least 75%. |
| Cancellation | Confirmed warehouse interruptions divided by client abort attempts using the current instrumentation; target at least 95%. A disconnect alone is not proof of interruption. |
| Semantic coverage | Certified current-bundle metrics in active dashboard inventories; targets 90% overall and 100% for executive inventories. Any missing inventory makes coverage unknown. Saving a legacy dashboard supplies its current inventory. |
| Freshness | Fresh results divided by completed dashboard results with freshness provenance; target at least 99%. |
| Reconciliation | Exact matches plus reviewer-signed explanations divided by runs; target 100%. |
| Security canary | Four latest synthetic compiler/in-memory DuckDB checks for the active version; target 100%. A missing, old, malformed, or different-version result is unknown. This does not certify production identity, warehouse, or network controls. |
| Time to first insight | Median elapsed milliseconds from dashboard session open to the first recorded region/cohort drill-down, Explorer run, saved annotation, or 10 consecutive seconds in a visible tab after a dashboard result loads and while neither workspace covers it. Only one client-reported event per session is included; old unbound insight events and sessions without a recorded insight are excluded. Timings over 24 hours are not recorded. |
| Spinner abandonment | Observed session closes while a displayed tile is fetching divided by observed closes; target strictly below 2%, so exactly 2% breaches. Unclosed sessions are excluded and reported. |
| CSV exports / views | CSV exports divided by dashboard opens; alert above 15%. |
| Dead tiles | Published, mature tiles with no visible-tile event in 60 days. Missing inventory, mature tiles, or a supported session at least 60 days old leaves it unknown. This assumes tile telemetry was continuously available; the first supported session alone does not prove that. |
| Draft conversion | Mature drafts activated within five weekdays divided by drafts mature for five weekdays; this is not merely PR merge. Weekends are excluded but there is no public-holiday calendar. |

Empty denominators and missing evidence are unknown, not zero or healthy.
The current dashboard API creates sandbox dashboards and has no publishing
workflow; a usable dead-tile measure therefore depends on separately
provisioned published dashboards and sufficient history. The UI also does not
currently mark dashboards for an executive audience.
Dashboard session close events can be lost when a browser or network terminates
abruptly; the unclosed count exposes the resulting blind spot. First-insight
events are also client-reported and may be lost; visible-tab dwell is a proxy
for attention, not proof that someone understood the data. Tile views record
viewport intersection, including loading placeholders, not proof that a person
saw the tile. On-demand canaries need a `semantic_steward` with `slo:canary`.

## Operational checks

- Check `/healthz`, database and warehouse availability, migrations, and the
  authoritative ingestion watermark. The producer must publish a new generation
  atomically with source and matching rollup data.
- Verify target-tenant REST, dashboard, MCP, CSV, and both spreadsheet clients
  against the same identity, including tenant isolation, masking, denied
  filters, expired credentials, and semantic-version changes.
- Exercise the protected release with real GitHub settings, failed/stale checks,
  independent approval, staged bytes, merge, activation, restart, and recovery.
- Verify SLO sources and sample sizes in the target deployment. Security
  canaries are synthetic and must be supplemented with real security testing.
- The Stage 1 cache, single-flight coordination, and worker bulkhead are
  process-local. Do not assume distributed guarantees across replicas.
