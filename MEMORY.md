# agents-openwebui-connector memory

Lessons that outlive a session. Newest first.

## 2026-12-03 - scaffold and shape (S-214 step 2, T-986)

- The repo was built locally: the GitHub repo does not exist yet (owner asked to create it, decision D-1155; tatara-bot cannot create repos). CI, chart and release job are copied from agents-taskboard with the slug szymonrychu/agents-openwebui-connector.
- One process, one replica (Recreate): Open WebUI keeps a single Socket.IO connection to us and the service listener must call Open WebUI over that same socket (the app API has no REST path for messages), so `serve` runs the web, service, app (Socket.IO) and artifacts listeners together. Rejected: separate deployments per listener (they cannot share the socket).
- Settings use the `OWUI_` prefix. Secrets: OWUI_RELAY_TOKEN, OWUI_BOT_TOKEN (sk- key of the bot service user), OWUI_ADMIN_TOKEN (registration only, optional), OWUI_APP_API_KEY (shared secret Open WebUI presents), OWUI_SIGNING_KEY (Ed25519 PEM, the App identity), plus the database URL and orchestrator token.
