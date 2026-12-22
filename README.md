# Vibe-BI

**AI-native BI for the data warehouse — no drag-and-drop designer, only deliverable dashboard assets.** Agents output self-contained HTML dashboards directly; the platform handles SQL governance, row-level access, versioning and audit, so every generation can be reviewed, rolled back and safely shipped.

[English](README.md) | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-0a6cf5.svg)](LICENSE)
[![Status: Beta](https://img.shields.io/badge/Status-Beta-f59e0b.svg)](#status)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab.svg)](https://www.python.org/)
[![React 19](https://img.shields.io/badge/React-19-087ea4.svg)](https://react.dev/)
[![MCP native](https://img.shields.io/badge/MCP-native-0a6cf5.svg)](packages/vibe_mcp/README.md)

![Vibe-BI overview](doc/assets/cover.svg)

## Why Vibe-BI

BI teams spend most of their time on the same loop: take a requirement, write SQL, drag widgets in a designer, assemble a chart, hand it over, then do it all over again for the next revision.

Vibe-BI changes who does the building — and cuts out the designer step entirely: dashboards are written as code assets by AI, while the platform guards every gate to production.

- **No designer, no layout ceiling.** Describe what you need in Qoder, Claude, or any MCP client, and the agent writes two files straight into the platform workspace: a data contract (`asset.json`) and a self-contained page (`index.html`). No widget library to learn — detail tables, merged cells, and any custom interaction or visual are just code.
- **AI builds, the platform governs.** Validation, sandboxed preview, publishing, versioning and rollback are all handled by the platform — generated output has to pass through these gates before reaching production.
- **SQL never leaves the server.** The browser only sends a dashboard ID, query ID and parameters; SQL lives on the platform side and is executed by the gateway, with table-level access bounded by a read-only warehouse account.
- **Access control down to the row.** Every query is filtered by the viewer's role and user attributes (e.g. department), so each business user sees only the data they are entitled to.
- **Dashboards are assets, not screenshots.** Every dashboard is managed like production code: versioned, published, rolled back, shared by link and audited — every AI change is traceable and reversible.

## How it works

![Vibe-BI architecture](doc/assets/architecture.svg)

1. **Author** — An AI agent connects to the built-in `/mcp` endpoint with a personal token, explores the warehouse schema, tests read-only SQL and writes the dashboard asset into the workspace. Developers can also upload and preview in the browser portal.
2. **Publish** — The platform validates the asset, previews it in a sandboxed iframe and swaps the live version without downtime. Previous versions remain available for rollback.
3. **Consume** — Business users open dashboards from the portal catalog, apply filters and export CSV. Every query passes through the gateway, where row-level filters are applied and the action is audited.

## Preview

![Vibe-BI portal](doc/assets/preview.svg)

*Illustrative UI matching the actual portal catalog layout (Chinese UI) — report names and figures are synthetic sample data.*

## Features

- **Dashboard as an asset** — one `asset.json` (data contract) + one self-contained `index.html`, rendered in a sandboxed iframe and querying data via `window.vibeQuery`.
- **MCP-native authoring** — the platform ships an MCP endpoint at `/mcp`. List tables, inspect columns and run read-only trial SQL (single statement, enforced `LIMIT`, fully audited) from any MCP-compatible client. No local Python, warehouse credentials or file transfers needed.
- **Secure SQL gateway** — parameterized queries executed server-side; the browser never receives SQL text.
- **Row-level permissions** — `viewer` / `developer` / `admin` roles combined with user attribute filters.
- **Versioning & lifecycle** — save-to-publish with seamless replacement, publish / unpublish, rollback, soft delete; the last N versions are retained.
- **Streaming CSV export** — batch-read on the server so memory stays flat regardless of row count.
- **Read-only share links** — publish-ready dashboards can generate no-login links for embedding in other catalogs.
- **Audit log** — logins, queries, permission changes, saves, publish actions and more are recorded and queryable.
- **Personal tokens** — scoped by the holder's account role, revocable at any time.
- **Portal** — catalog with favorites, usage history, and search for business users.

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11+ / FastAPI / SQLAlchemy async / aiomysql |
| Frontend | React 19 / TypeScript / Ant Design 5 / Vite |
| Data warehouse | Apache Doris (existing cluster, read-only account) |
| Metadata | SQLite for development, MySQL 8 recommended for production |

## Quick start

Prerequisites: Python 3.11+, Node 20+, pnpm. On Linux, install `python3-venv` first.

```bash
# Backend (from the repository root)
cd server
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ../packages/vibe_mcp -e ".[dev]"
cp .env.example .env             # fill in per doc/configuration.md, including DEV_ADMIN_PASSWORD
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

```bash
# Frontend (new terminal, from the repository root)
pnpm install
pnpm --filter @vibe/portal dev   # portal at http://localhost:5173
```

```bash
# Tests
cd server && python -m pytest -q
pnpm --filter @vibe/portal test
pnpm --filter @vibe/portal build
```

## Roles

| Role | Capabilities |
|---|---|
| viewer | View published dashboards they have access to, filter, export CSV, open share links |
| developer | Everything above, plus create dashboards, upload files, preview, publish / unpublish / roll back their own dashboards, and issue MCP tokens |
| admin | Everything above, plus user and role management, dashboard visibility scope, and audit log queries |

## Commercial & Enterprise

Vibe-BI's core is open source under [MIT](LICENSE) — free to self-host, modify and use commercially, including internal business use. For organizations that need more than the community edition, the following are available through commercial engagement with the maintainers:

| Need | Engagement scope |
|---|---|
| Enterprise identity | SSO integration with your IdP (OAuth2 / OIDC, WeCom, etc.) |
| Warehouse adapters | Connectors for warehouses beyond Apache Doris (MySQL, PostgreSQL, and others) |
| Production deployment | Architecture review, HA setup, upgrade and migration assistance |
| Managed support | SLA-backed support, custom development, feature sponsorship, training |

Have a commercial question, enterprise licensing inquiry, or partnership proposal? Open an issue or discussion on GitHub, or reach out to the maintainer through the GitHub profile.

## Documentation

| Document | Contents |
|---|---|
| [doc/product-manual.md](doc/product-manual.md) | Product manual (Chinese): positioning, capabilities, permission model, scope |
| [doc/configuration.md](doc/configuration.md) | All environment variables, required settings, MySQL switch, security notes |
| [doc/deploy-test-server.md](doc/deploy-test-server.md) | Single-process same-origin deployment (no Docker / no Nginx) |
| [doc/ai_native_developer_dashboard_platform_architecture_document.md](doc/ai_native_developer_dashboard_platform_architecture_document.md) | Design document (may lag behind implementation; code is the source of truth) |
| [doc/portal_ui_guidelines.md](doc/portal_ui_guidelines.md) | Portal UI guidelines |
| [packages/vibe_mcp/README.md](packages/vibe_mcp/README.md) | Remote MCP setup and development workflow |

## Repository layout

```
server/                  FastAPI backend (gateway, permissions, export, audit)
packages/dbt_connector/  dbt connector (optional tooling; not part of runtime)
packages/vibe_mcp/       MCP tool implementation (shared by /mcp and stdio)
apps/portal/             Portal SPA (React + AntD; dashboards run in sandboxed iframes)
apps/devpreview/         Local draft previewer (watches the workspace)
reports/                 Example dashboards and metadata
skill/                   Operating guide for AI agents
private/                 Local business data (gitignored)
```

## Deployment

For beta deployments, a single-process, same-origin setup is recommended: one Python process serves both the frontend and the API on a single port, with no Docker or Nginx required. See [doc/deploy-test-server.md](doc/deploy-test-server.md) for the full walkthrough.

## Status

Beta. Local account login works out of the box. Connecting an enterprise OAuth / SSO provider is recommended before a company-wide rollout, and is available as part of commercial engagement.

## License

[MIT](LICENSE)
