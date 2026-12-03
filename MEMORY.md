# agents-openwebui-connector memory

Lessons that outlive a session. Newest first.

## 2026-12-03 - scaffold and shape (S-214 step 2, T-986)

- The repo was built locally: the GitHub repo does not exist yet (owner asked to create it, decision D-1155; tatara-bot cannot create repos). CI, chart and release job are copied from agents-taskboard with the slug szymonrychu/agents-openwebui-connector.
- One process, one replica (Recreate): Open WebUI keeps a single Socket.IO connection to us and the service listener must call Open WebUI over that same socket (the app API has no REST path for messages), so `serve` runs the web, service, app (Socket.IO) and artifacts listeners together. Rejected: separate deployments per listener (they cannot share the socket).
- Settings use the `OWUI_` prefix. Secrets: OWUI_RELAY_TOKEN, OWUI_BOT_TOKEN (sk- key of the bot service user), OWUI_ADMIN_TOKEN (registration only, optional), OWUI_APP_API_KEY (shared secret Open WebUI presents), OWUI_SIGNING_KEY (Ed25519 PEM, the App identity), plus the database URL and orchestrator token.

## 2026-12-03 - bridge protocol facts (Open WebUI v0.13.5, S-214 step 2)

- Open WebUI dials us: we are the Socket.IO server (ASGI, namespace `/apps`, path `/socket.io`, websocket only). Handshake: `app:connect` returns `{connection_token, installation_id, proof}` (EdDSA JWT, typ `oix-connect+jwt`, aud `oix:connect`, token_hash = sha256 of the token, exp-iat <= 60); `app:ready` must return exactly `{status:200,data:{received:true}}`. A first connect (no token presented) stores a fresh identity in `app_state`; a presented token must equal the stored one, else 403. The signing key is env (OWUI_SIGNING_KEY), so the identity survives a DB wipe only when the App is re-registered.
- We call Open WebUI with `sio.call("app:request", {operation, arguments})`; there is no REST path for messages, hence the single process. Channels, members and the app invite go over REST with the bot user's `sk-` key (the app API has no create_channel).
- Events are best effort, so every channel is also polled (`list_messages`, 50 newest, OWUI_POLL_SECONDS); events and polling share the `inbound` dedup table (insert-first; the row is deleted when the orchestrator forward fails so the next poll retries). Only `author.type == user` is forwarded; the app's own messages and other authors are ignored. A `channel.action` (button press) is forwarded as text and acked with `{type: ack}`; `channel.mention` needs no handling because the same message also arrives as `channel.message.created`.
- `update_message` replaces content, actions and embeds wholesale, so update/buttons first find the message in the session's own channel (up to 5 pages of 100), refuse non-app authors (403) and foreign ids (404), and resend the omitted fields. That lookup is also what stops an agent from editing a message of another session.
- Web channel route trusts `X-Forwarded-Email` because the web listener only accepts the oauth2-proxy sidecar's loopback peer; a user who never signed in to Open WebUI answers 409 `user_unknown` (trusted-header SSO creates users at first login).
- A channel created before the app invite or the DB insert fails stays orphaned in Open WebUI (create, invite, insert are not one transaction); `ensure_channel` fails before creating when the app socket is not connected to keep that rare.

## 2026-12-03 - artifacts (S-214 step 2)

- Bundles and attachments live in Postgres (`bytea`, immutable per version, 8 MiB cap by default), not on a PVC: own database, one writer, no extra volume. One artifact per (session, name) keeps one capability token; each upload is the next version, old versions stay served. URL: `<OWUI_ARTIFACTS_BASE_URL>/a/<token>/<version>/<path>`; a bare `/a/<token>/<version>` redirects to the trailing slash so relative links resolve; an empty path serves `index.html`.
- Origin: its own listener and host (artifacts.szymonrichert.pl), read-only, GET only, no cookies. No SSO in the MVP: the unguessable token (24 random bytes) is the access control, so a link shared outside the channel is readable by whoever holds it. Revisit with owner approval before putting anything secret in a bundle. Responses carry `nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: private`; attachments add `Content-Disposition: attachment`.
- Channel messages cannot run scripts (Open WebUI renders iframes in an empty sandbox), so an artifact is announced as a link that opens in a new tab on the artifact origin, where HTML, JS, CSS and nested pages/iframes work by relative path. No inline iframe preview in the MVP; no interactive editor (owner m4329).
- Paths are validated (relative, no dot or empty segments, no backslash, <= 300 chars, <= 200 files, distinct); lookup is by exact stored key, so traversal cannot reach another bundle.

## 2026-12-03 - review fixes (S-214)

- Web channel access: the orchestrator authorizes no per-user check for viewing a session in the web UI (`GET /api/v1/sessions/{id}` is open to every signed-in user behind oauth2-proxy; no owner or project check). The connector applies the same rule: any signed-in user (X-Forwarded-Email) may open the channel of any session that exists in the orchestrator; unknown sessions answer 404. A per-session "openwebui enabled" check cannot be made yet (SessionSpec.openwebui lands with the orchestrator step); revisit then. Why: stricter rules here would show a user a different set of sessions than the rest of the UI.
- The artifacts listener runs with the uvicorn access log off (the capability token is in the path); upload bodies on /artifact and /attach are capped by OWUI_MAX_REQUEST_BYTES (25 MiB, 413 before parsing); X-Orch-Session must be a UUID (400); content_type must be a type/subtype token (422); artifact version path is 1..2^31-1.
- Artifact responses carry a CSP (`default-src 'self' 'unsafe-inline' 'unsafe-eval' data: blob:; connect-src 'self'; frame-ancestors *`): inline JS and nested same-origin iframes work, cross-origin fetches do not. Startup refuses an artifacts host equal to the Open WebUI hosts or to OWUI_SHARED_HOSTS (the chart passes the lab host).
- A connect without a token never overwrites a stored identity (refused); re-enrolling the App needs `DELETE FROM app_state` first.
- Known MVP limit: inbound polling reads only the newest 50 top-level messages per channel with no cursor (a backlog over 50 while events fail is lost), thread replies are never polled, and the `inbound` table has no retention.
- Known MVP limit: bridge update/buttons find a message only among the newest 500 of the channel; older own messages answer 404. No per-session artifact quota or version GC either.
- 2026-12-03: Artifact CSP now lets script, style, img, font, media and frames load from https: (user-designed web UIs need CDN assets); connect-src and form-action stay 'self'. Why: bundles are UIs with third-party libraries. Artifact JS never sees HttpOnly cookies of sibling hosts, and cross-origin fetch/XHR/WebSocket stays blocked.

## 2026-12-03 - per-session enabled check (S-214)

- The web `GET /openwebui/api/sessions/{id}/channel` and the service `POST /openwebui/v1/channel` (ensure) answer 403 `openwebui_not_enabled` when the orchestrator SessionView has `openwebui` null (set: "on_top" or "instead", orchestrator PR 216). It replaces the earlier "pending" note above. The check reuses the session-exists GET (404 unknown, 503 orchestrator down) in `enabled.py`.
- agents-common v1.0.0 `Session` drops the `openwebui` field (extra=ignore), so `enabled.py` reads the raw view through the client's `_request`. Replace it with a typed field once agents-common exposes it.
- Only channel creation is gated: post/read/buttons/artifact on an existing channel are not re-checked (a channel exists only for enabled sessions).
