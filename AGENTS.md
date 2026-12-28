# Design Atlas

- Local Mac design library. One FastAPI process serves the API and the built React UI in `dist/`. See `README.md` for setup and the file guide. Keep changes small and avoid extra dependencies.
- Keep the private library in Git-ignored `data/library/`. SQLite is authoritative. Preserve original image bytes and stable IDs, use library-relative paths, and keep filesystem moves consistent with database updates. Markdown catalogs are generated views.
- Keep settings and API keys in `data/.env`. Analyze only when enabled and only through the selected provider. Use temporary libraries and mocked providers in tests.
- `setup.sh` generates the project-local Dock launcher. The backend only listens on loopback. After the last page closes, wait ten seconds and finish active work before exiting. Leave queued analysis for the next visit. Keep manual troubleshooting mode available.
- Verify behavior changes with `uv run --locked python -m unittest -v` and `npm run build`. Verify launcher changes in an isolated project copy.
