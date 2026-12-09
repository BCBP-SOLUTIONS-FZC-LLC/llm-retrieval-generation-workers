# Impact assessment: renaming `llm-workers` (a proposal, not a decision)

Written 9 December 2026. **Nothing is renamed.** The Ingestion owner proposes a rename because the repository now serves Retrieval & Generation only (the decision that Ingestion has its own repository is the TL's, verbal, not yet written down). This is the cost of each choice so the owner of the decision can take it.

**The Worker Pool has never been deployed**: no environment, no image in a registry that anyone runs, no recorded production history. That removes most of the cost below. The costs left are churn in files, the runtime contract in `VERSIONING.md`, and what is not in this repository (Platform, the sibling repository, the Ingestion repository).

## Names in use, and the cost of changing each

| Name | Where | If renamed |
|---|---|---|
| GitHub repository `llm-workers` | `BCBP-SOLUTIONS-FZC-LLC/llm-workers`; `Dockerfile` source label; `.github/CODEOWNERS` points at the team `@BCBP-SOLUTIONS-FZC-LLC/llm-team`, not the repository | GitHub redirects the old URL for web and `git` while no new repository takes the old name. The org ruleset (required checks, code-owner approval) is attached to the repository and should be re-checked after the rename. Clones need `git remote set-url` |
| AWS OIDC trust policies | **Not found in this repository**: no `role-to-assume` or `arn:aws` appears in `.github`, `deploy` or the docs. The workflows sign the image with keyless signing (`--certificate-oidc-issuer` in `ci.yml` and `release.yml`) | **Not verified.** A trust policy that pins `repo:BCBP-SOLUTIONS-FZC-LLC/llm-workers:*` lives in Platform's AWS account and would stop matching after the rename. Platform must be asked. IRSA for the pods is by ServiceAccount, not by repository (`deploy/helm/llm-workers/values.yaml`, `irsaRoleArn` still empty, PL-2) |
| GHCR image path | `ghcr.io/bcbp-solutions-fzc-llc/llm-workers-generation` in `ci.yml`, `release.yml` and `values.yaml` (`image.repository`) | A new path; nothing runs the old one (never deployed). Verification of signatures that pin the certificate identity (the workflow path in the repository) would need the new identity; none found in this repository |
| Helm chart | `deploy/helm/llm-workers/`, `Chart.yaml name: llm-workers`, label `app.kubernetes.io/name: llm-workers`, Deployment names `llm-workers-<queue>`, NetworkPolicy and the Secrets `llm-workers-secrets`, `llm-workers-temporal-tls`, `llm-workers-codec-key` | Rename the directory, chart and labels together. **Secrets and the namespace are Platform's** (PL-1, PL-4): they must create them under the new names |
| Kubernetes namespace `llm-workers` | `values.yaml` (`namespace`), HLD §5.4 and §17 (diagram), Platform's provisioning | A Platform item. HLD names it in three places. Not created yet, so free to change now; costly once other teams' network policies name it (PL-3 is open) |
| Python packages | `llm-workers` (root `pyproject.toml`) and `llm-workers-generation` (`generation/pyproject.toml`); import package `llm_workers_generation` (23 source files, 36 test files import or name it) | Mechanical, but it changes every import and `uv.lock`. The sibling repository does not import this package |
| Metrics `llm_workers_*` | Prefix `PREFIX` in `observability/metrics.py`, `app_metrics.py`; dashboards, alert rules in the chart (`monitoring.yaml`), `docs/observability-registry-requests.md` | **A runtime-contract change: `VERSIONING.md` lists the `llm_workers_*` names as in scope, so renaming them is a MAJOR bump.** Before the first release it is only a change of the first line of the contract; after the first deploy it breaks every dashboard. The Observability Standard also says every metric is Tier 3 and named for its service; the registry would need the new prefix |
| Replay histories | `generation/tests/replay/histories/` (11 files). The name `llm-workers` appears in **one** of them only as a local file path in a recorded stack trace (`/Users/.../llm-workers/.venv/...`), not as a workflow, queue or activity name | **Never edited.** Renaming the repository does not break replay: no history carries the name as an identifier. The local path in that file is a separate small finding: a machine path was recorded; re-recording before the first deploy is allowed (CLAUDE.md), after it is not |
| Temporal | task queue names (`generation-*`, `extraction-*`) and the Worker Deployment names come from `queues.py` and `config.py`, not from the repository name; the namespace is `llm-generation-<env>` | **No change.** Nothing at runtime in Temporal carries `llm-workers` |
| Documents in other repositories | `llm-retrieval-generation` mentions `llm-workers` in 33 files by `grep -rIl` (including `VERSIONING.md`, `CHANGELOG.md`, `README.md`, `.claude/CLAUDE.md`, `docs/worker-pool-contract.md`, `docs/remaining-work.md`; some are untracked drafts); the HLD (§5.4, §18.2 and the namespace); the Ingestion repository (`ingestion-lld-reset-scope.md`, open items) | Each follows with a one-line change |
| This repository | **124 files** contain `llm-workers` or `llm_workers` (by `grep -rIl`, excluding `.git` and `.venv`): 36 under `generation/tests`, 23 in `generation/src`, 10 runbooks, 6 in `generation/real_engine`, 6 workflows, 5 in `deploy/helm`, 3 ADRs, the docs, `uv.lock` and both `pyproject.toml`. The "about 54" figure from the Ingestion owner and "about 30" in their own open item R16 do not match; most of the 124 are the Python package name `llm_workers_generation` in imports | Almost all are mechanical |

## The two candidate names

| | `llm-generation-workers` | `llm-retrieval-generation-workers` |
|---|---|---|
| Says | what the workers do (generation and extraction) | whose workers they are (R&G's, like the sibling `llm-retrieval-generation`) |
| Length and metric prefix | shorter; `llm_generation_workers_*` | longer; `llm_retrieval_generation_workers_*`, 33 characters of prefix before the metric name |
| Collides with | the Temporal namespace `llm-generation` and the queues `generation-*`: three things named "generation" with different meanings | nothing: it extends the sibling's repository name, which is also the envelope `source` of the subsystem's events (HLD §18.2) |
| Fit | accurate today, but retrieval work in these workers (if it ever came) would not fit | stays true if the pool gains a retrieval-side job; matches the sibling's name, so the pair reads as one service |
| Risk | the shorter name suggests it also serves "generation" elsewhere (R&G's own in-process path) | easily mistaken for the API repository without the suffix |

My view, not a decision: `llm-retrieval-generation-workers`, because it keeps the pair with its API repository and does not add a fourth meaning to "generation". Neither choice is urgent: the cost is lowest before the first deploy, and the Ingestion workers' own name (`llm-ingestion-workers`, proposed) does not depend on it.

## What to do if the rename goes ahead (order)

1. Decide, in writing (the TL). Until then every document keeps `llm-workers`.
2. Ask Platform: AWS OIDC trust policies, the Kubernetes namespace and the three Secrets, the GHCR path.
3. Rename in one PR in this repository (package, chart, image, docs), with a MAJOR line in `CHANGELOG.md` for the metric names and a new revision of the LLD.
4. Follow in the sibling repository and the HLD.

## Not verified

- AWS OIDC trust policies (not in this repository).
- Whether Platform has already created anything named `llm-workers` (namespace, Secrets, repository settings).
- Which of the sibling's 33 files are tracked and which only mention the name in prose.
