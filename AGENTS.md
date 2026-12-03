# agents-openwebui-connector

Component `agents-openwebui-connector` (python) of the workdir project. Its own tests, `MEMORY.md` and `ROADMAP.md` live here.

Run `mise run test`, `mise run lint` and `mise run fmt` from this directory.

## Commands

- `mise run test` / `test:critical` / `lint` / `fmt`; `mise run lint:chart` (`helm lint`).
- `openwebui-connector migrate | serve` (see README); the image entrypoint is `openwebui-connector`. `serve` is one process: it holds the single Open WebUI Socket.IO connection, so it runs as one replica (Recreate) and serves the web, service, app and artifacts listeners together.
- Protocol facts (Open WebUI v0.13.5 Apps) are in MEMORY.md; re-verify them when the Open WebUI pin moves.
- Release: the `release` job of `.github/workflows/ci.yaml` runs last on a push to main and tags the image and the repo `vX.Y.Z` from conventional commits (the `next-version` command of agents-common, pinned to its release tag in the job). Deploy only semver tags.
