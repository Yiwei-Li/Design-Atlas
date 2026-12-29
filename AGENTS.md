# Design Atlas

Read [README.md](README.md) for the user workflow, setup commands, and repository map. Design Atlas is a private, local-first visual reference library for one person on macOS. Its core workflow is collecting and organizing images. Cloud analysis is optional.

## Stack and boundaries

- `frontend/` uses React, TypeScript, Vite, and plain CSS. The frontend calls the same-origin `/api/` routes.
- `backend/` uses Python, FastAPI, Uvicorn, SQLite, and Pillow. FastAPI serves both the API and the built frontend in `frontend/dist/` on loopback.
- `desktop/` is a small Swift/AppKit launcher. It starts Python, opens Chrome, and supervises backend shutdown. Keep product logic in the frontend and backend.

## Architecture rules

- Keep SQLite authoritative. Preserve original image bytes, stable IDs, and library-relative paths. Category changes move originals into the matching folders. Upload sets use a shared ID.
- Keep disk changes consistent with database updates. Validate input and paths, preserve rollback behavior, and write Markdown catalogs atomically. Catalogs are generated from SQLite.
- Keep `data/`, keys, and generated artifacts out of Git. Serve private originals through the library API. Preserve loopback and same-origin request checks.
- Start AI work only after the user enables a configured provider. Process one image at a time with the selected provider. Resume pending work on open and leave failed or interrupted jobs for explicit retry.
- When the last tab closes or the user chooses Dock Quit, allow a ten-second grace period and finish active work before exiting. Preserve on-demand startup and the terminal debugging entry point.

## Coding and UI

- Follow existing module boundaries and naming. Keep changes focused, reuse existing helpers, and add dependencies only for a clear need.
- Preserve the image-first layout, warm neutrals, and existing typography and spacing. Use clear labels, keyboard-accessible controls, and visible focus. Keep empty, loading, and error states useful.
- Keep Trash reversible. Require explicit confirmation for permanent deletion.

## Verification and maintenance

- Build with `npm --prefix frontend run build` and run backend tests with `.venv/bin/python -m unittest -v` from the project root.
- Use temporary libraries and mocked AI providers in tests. Verify launcher changes in an isolated app copy.
- Update README when setup, usage, or layout changes. Update this file when a durable project rule changes. Keep this file under 100 lines and keep implementation history in Git.
