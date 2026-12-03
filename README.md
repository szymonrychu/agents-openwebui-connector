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

## API

Service listener (orchestrator relay; `Authorization: Bearer <relay token>`, session from `X-Orch-Session`; the channel is ensured on first use), base `/openwebui/v1`:

| Route | Body / query | Result |
|---|---|---|
| `POST /post` | `text`, `buttons[]`, `embeds[]`, `reply_to_id` | `{message_id, etag}` |
| `POST /update` | `message_id`, optional `text`, `buttons`, `embeds` (omitted keep their value; own messages in the session channel only) | `{message_id, etag}` |
| `GET /read` | `limit` (1..100), `before` | `{messages[], next_cursor}` |
| `POST /buttons` | `message_id`, `buttons[]` (`label`, `action_id` or `url`, `context`) | `{message_id, etag}` |
| `POST /attach` | `name`, `text` or `base64`, `content_type`, `message` | `{version, url, message_id}` (download link posted) |
| `POST /artifact` | `name`, `files[]` (`path`, `text` or `base64`), `entry`, `title`, `announce` | `{version, url, message_id?}` |
| `POST /channel` | none | `{channel_id, url}` |

Web listener (behind the oauth2-proxy sidecar, user from `X-Forwarded-Email`): `GET /openwebui/api/sessions/{id}/channel` returns `{url}`, creating the channel and adding the user on first call (`409 user_unknown` when the user never signed in to Open WebUI). Artifacts listener: `GET /a/<token>/<version>/<path>`. App listener: Socket.IO on `/socket.io`. Probes `GET /healthz`, `GET /readyz` on every listener.

Users' messages and button presses in a session channel go to `POST /api/v1/sessions/{id}/messages` of the orchestrator (`from_user: true`), deduplicated by Open WebUI message id; events are best effort, so every channel is also polled.

## Registering the App in Open WebUI

Open WebUI needs `ENABLE_APPS=true`, `ENABLE_CHANNELS=true`, `ENABLE_API_KEYS=true`, a stable `WEBUI_SECRET_KEY` and, for an in-cluster http `OWUI_APP_URL`, its origin in `APP_ALLOWED_PRIVATE_ORIGINS`.

1. Create the bot service user (an ordinary account) and an `sk-` API key for it; set it as `OWUI_BOT_TOKEN`.
2. Generate the App identity: `openssl genpkey -algorithm ed25519` into `OWUI_SIGNING_KEY`, and a random `OWUI_APP_API_KEY`.
3. Automatic: set `OWUI_ADMIN_TOKEN` (an admin `sk-` key); at startup the connector lists the Apps, creates the one with slug `OWUI_APP_SLUG` when missing (scopes `channels:read`, `channels:messages:read`, `channels:messages:write`, read access for all users) and connects it unless already connected. Idempotent; it keeps trying until Open WebUI answers.
4. Manual: Admin Settings, Apps, add an App with the app URL, API key and the manifest above, grant the three scopes, then Connect. The connector must be running first.
