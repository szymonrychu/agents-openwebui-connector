# agents-openwebui-connector

Part of the workdir project (python).

## What this is

A Python microservice with its own Postgres that registers as an Open WebUI App (Socket.IO server on `/apps`, which Open WebUI dials out to) and bridges one Open WebUI channel per agent session: agents post, update and read channel messages, attach files and publish HTML/JS bundles; users' messages in the channel are forwarded to the orchestrator session.

## Development

Run from this directory with mise:

- `mise run test:critical` - the critical fast lane
- `mise run test` - tests (the database tests start Postgres 18 through testcontainers and need Docker)
- `mise run lint` - ruff check and format check
- `mise run fmt` - ruff format
- `mise run lint:chart` - `helm lint` of the chart

## Commands

- `openwebui-connector migrate` - apply the schema migrations and exit.
- `openwebui-connector serve` - serve the web (`OWUI_HTTP_PORT`, 8000), service (`OWUI_SERVICE_PORT`, 8002), app (`OWUI_APP_PORT`, 8004) and artifacts (`OWUI_ARTIFACTS_PORT`, 8005) listeners in one process.

## Configuration

A bad or missing variable makes the process exit with code 78 and one line per variable. Secrets are never logged.

| Variable | Default | Meaning |
|---|---|---|
| `OWUI_DATABASE_URL` | required | Postgres DSN of the service's own database |
| `OWUI_ORCHESTRATOR_URL` / `OWUI_ORCHESTRATOR_TOKEN` | required | orchestrator service port and token (users' messages go to `POST /api/v1/sessions/{id}/messages`) |
| `OWUI_RELAY_TOKEN` | required | bearer token of the service listener (the orchestrator relay sends it) |
| `OWUI_ALLOWED_CIDRS` | `127.0.0.1/32` | CIDRs allowed on the web listener (the oauth2-proxy sidecar) |
| `OWUI_WEBUI_URL` | required | Open WebUI base URL for REST (in-cluster) |
| `OWUI_WEBUI_PUBLIC_URL` | required | Open WebUI base URL of the channel links users open |
| `OWUI_BOT_TOKEN` | required | `sk-` API key of the bot service user (creates channels, adds members, invites the App) |
| `OWUI_ADMIN_TOKEN` | empty | admin key used only for the idempotent App registration at startup; empty skips registration |
| `OWUI_APP_URL` | required | URL Open WebUI dials the app listener at |
| `OWUI_APP_API_KEY` | required | shared secret Open WebUI sends as `Authorization: Bearer` on connect |
| `OWUI_SIGNING_KEY` | required | Ed25519 private key PEM; the App identity (generate: `openssl genpkey -algorithm ed25519`) |
| `OWUI_APP_SLUG` / `OWUI_APP_NAME` | `agents` / `Agents` | slug and display name of the App |
| `OWUI_ARTIFACTS_BASE_URL` | required | public origin of the artifact bundles |
| `OWUI_MAX_BUNDLE_BYTES` | `8388608` | largest bundle or attachment |
| `OWUI_POLL_SECONDS` | `15` | list_messages polling backstop interval |
| `OWUI_HTTP_HOST`, `OWUI_HTTP_PORT`, `OWUI_LOG_LEVEL`, `OWUI_SHUTDOWN_GRACE_SECONDS` | see agents-common | common settings |
