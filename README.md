# Vibe-BI

**No drag-and-drop designer — only deliverable dashboard assets.** Vibe-BI is an AI-native BI platform for the data warehouse. It turns dashboards from black-box designer configs into versioned, reviewable code assets.

[English](README.md) | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-0a6cf5.svg)](LICENSE)
[![Status: Beta](https://img.shields.io/badge/Status-Beta-f59e0b.svg)](#status)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab.svg)](https://www.python.org/)
[![React 19](https://img.shields.io/badge/React-19-087ea4.svg)](https://react.dev/)
[![MCP native](https://img.shields.io/badge/MCP-native-0a6cf5.svg)](packages/vibe_mcp/README.md)

![Vibe-BI overview](doc/assets/cover.svg)

## Core value & trade-offs

Traditional BI is bound to its tooling: a change request usually means going back to the designer and rebuilding, complex layouts are constrained, and revision history is hard to trace. Vibe-BI replaces that loop with **"describe in natural language → AI writes the assets → the platform validates and publishes"**:

| Aspect | Traditional BI | Vibe-BI |
| --- | --- | --- |
| Authoring | Learn the designer, drag widgets | Describe the requirement; AI generates `asset.json` and `index.html` |
| Layout | Limited by the widget library | Code-level freedom: detail tables, merged cells and custom interactions |
| Change & traceability | Changes restored from backups; no record of what changed | Save = new version; publish, rollback and full audit |

## Dashboards as assets

Each dashboard lives in `reports/<id>/` and consists of two files:

- **`asset.json` (data contract)**: declares the data source, query SQL, parameters, row-filter mapping, export and insight settings — no business data inside.
- **`index.html` (self-contained page)**: owns layout and interaction; at runtime it only requests data through `window.vibeQuery(queryId, params)` — no direct database access, no SQL exposure.

An AI agent generates these two files from the requirement; the platform handles validation, SQL governance, permission injection, versioning and audit — fast delivery with deterministic release.

![Vibe-BI architecture](doc/assets/architecture.svg)

## Capabilities

### Authoring & delivery

- **Code assets & MCP access**: built-in `/mcp` (Streamable HTTP) endpoint; Qoder, Claude and other clients can explore tables, trial-run read-only SQL, read/write files and save versions directly.
- **Local & integration loop**: "fast local previewer iteration + platform gateway validation" — preview in a sandboxed `iframe` before publishing.
- **Portal & collaboration**: catalog, favorites, search, usage history, visibility scopes and owner transfer.

### Data & governance

- **Connection management**: Apache Doris and Oracle 12c+ (read-only accounts); queries bind to a named connection and connectivity can be tested.
- **Server-side SQL gateway**: SQL stays on the server and runs parameterized — read-only, single-statement and row-limited; never exposed to the browser.
- **Streaming export & sharing**: server-side batched CSV export (carrying current filters); published dashboards can generate no-login read-only links.
- **AI dashboard insights**: an `insights` summary query plus metric notes produce a written reading for the current filter (with caching and OpenAI-compatible local models).

### Lifecycle & audit

- **Version snapshots**: save = seamless replacement; publish, unpublish, rollback and soft delete; the latest 5 snapshots are kept by default (configurable).
- **End-to-end audit**: logins, queries, saves, publish actions, permission changes and token revocations are all recorded and queryable.

## Standard workflow

1. **Generate**: the developer has an agent explore table structures and definitions over MCP, trial-run SQL and write `asset.json` and `index.html` (uploading in the portal also works).
2. **Validate & publish**: the platform runs static and security checks and a sandboxed preview; the dashboard goes live only after the developer clicks "Publish" in the portal.
3. **Consume**: business users filter, view or export CSV in the portal; every query goes through the gateway for row-level filtering and audit.

## Preview

![Vibe-BI portal](doc/assets/preview.svg)

*Illustrative UI matching the actual portal catalog layout (Chinese UI) — report names and figures are synthetic sample data.*

## Roles & security model

| Role | Core permissions |
| --- | --- |
| `viewer` | View authorized published dashboards, filter, export CSV, open share links |
| `developer` | Everything in `viewer`, plus create/upload/preview, manage publish/unpublish/rollback of own dashboards, transfer ownership, issue MCP tokens |
| `admin` | Everything in `developer`, plus user and role management, visibility scopes, connection and model configuration, audit queries |

Four protection layers: **table-level** (read-only warehouse account), **row-level** (role and user attributes injected server-side), **dashboard-level** (visibility scope, developer/admin only by default), **operation-level** (critical changes and token revocations take effect immediately and are audited).

> **Share link risk notice**: no-login read-only links query under the creator's identity, **do not apply row-level filters**, and do not offer AI insights. Never use them for dashboards containing sensitive data.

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

## Deployment & architecture

- **Tech stack**: backend Python 3.11+ / FastAPI / SQLAlchemy async; frontend React 19 / TypeScript / Ant Design 5 / Vite; SQLite for development metadata, MySQL 8 recommended for production.
- **Deployment shape**: single-process same-origin hosting is recommended (one port, no Docker/Nginx — see [doc/deploy-test-server.md](doc/deploy-test-server.md)); split frontend/backend with CORS configuration is also supported (see [doc/configuration.md](doc/configuration.md)).

## Scope & boundaries

- **Fits**: organizations where data/IT teams take the lead on reporting, complex layouts and custom interactions, and intranet / local-model requirements.
- **Deliberate non-goals & not-yet-covered**: drag-and-drop self-service analyst designer (this project takes the AI-authored code-asset route), data-entry forms, the full-screen presentation entry for big screens (big-screen pages themselves can be produced by AI), built-in connectors beyond Doris/Oracle, enterprise SSO enabled by default (local username/password login is the default).

The contract format and APIs may change during Beta — pilot on a small scale first.

## Open source & commercial support

The core is MIT-licensed: free to self-host, modify and use commercially. Enterprise extensions (SSO integration, additional data-source connectors, architecture review / HA / migration, SLA-backed support and custom development) are available via GitHub Issues, Discussions, or the maintainer's profile.

## Documentation

| Document | Contents |
| --- | --- |
| [doc/product-manual.md](doc/product-manual.md) | Product manual (Chinese) |
| [doc/product-brief.md](doc/product-brief.md) | Product brief (Chinese, plain-language version for non-technical readers) |
| [doc/configuration.md](doc/configuration.md) | All environment variables, required settings, MySQL switch, security notes |
| [doc/deploy-test-server.md](doc/deploy-test-server.md) | Single-process same-origin deployment (no Docker / no Nginx) |
| [doc/ai_native_developer_dashboard_platform_architecture_document.md](doc/ai_native_developer_dashboard_platform_architecture_document.md) | Design document (may lag behind implementation; code is the source of truth) |
| [doc/portal_ui_guidelines.md](doc/portal_ui_guidelines.md) | Portal UI guidelines |
| [packages/vibe_mcp/README.md](packages/vibe_mcp/README.md) | MCP setup and development workflow |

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

## Status

Beta. Local account login works out of the box. Connecting an enterprise OAuth / SSO provider is recommended before a company-wide rollout, and is available as part of commercial engagement.

## License

[MIT](LICENSE)
