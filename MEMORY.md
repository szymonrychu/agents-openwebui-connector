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
