# Design Atlas

Read [README.md](README.md) for the user workflow, setup commands, and repository map. Design Atlas is a private, local-first visual reference library for one person on macOS. Its core workflow is collecting and organizing images. Cloud analysis is optional.

## Stack and boundaries

- `frontend/` uses React, TypeScript, Vite, and plain CSS. The frontend calls the same-origin `/api/` routes.
- `backend/` uses Python, FastAPI, Uvicorn, SQLite, and Pillow. FastAPI serves both the API and the built frontend in `frontend/dist/` on loopback.
- `desktop/` is a small Swift/AppKit launcher. It starts Python, opens Chrome, and supervises backend shutdown. Keep product logic in the frontend and backend.

## Architecture rules

- Keep SQLite authoritative. Preserve original image bytes and stable IDs. Import and display each image independently. Category changes move originals into the matching folders.
- Keep disk changes consistent with SQLite updates. Validate input and paths and preserve rollback behavior. Store image metadata in SQLite. Omit original filenames and image titles for new records.
- Keep `data/`, keys, and generated artifacts out of Git. Serve private originals through the library API. Preserve loopback and same-origin request checks.
- Start AI work only after the user enables a configured provider. Process one image at a time with the selected provider. Resume pending work on open and leave failed or interrupted jobs for explicit retry.
- Send the image, its collection name, and the full Vocabulary as tag names. Request a short English critique grounded in visible design choices and up to eight reusable English tag names. Resolve normalized names to stable IDs in SQLite.
- When the last tab closes or the user chooses Dock Quit, allow a ten-second grace period and finish active work before exiting. Preserve on-demand startup and the terminal debugging entry point.

## Coding and UI

- Follow existing module boundaries and naming. Keep changes focused, reuse existing helpers, and add dependencies only for a clear need.
- Target desktop Chrome on macOS. Support ordinary desktop window resizing. Skip mobile layouts, touch-specific UI, and mobile-only assets.
- Preserve the image-first layout, warm neutrals, and existing typography and spacing. Use clear labels, keyboard-accessible controls, and visible focus. Keep empty, loading, and error states useful.
- Move trashed originals to the library's Trash folder and retain their category in SQLite for restore. Require explicit confirmation for permanent deletion.

## Verification and maintenance

- Choose the smallest set of checks that covers the changed behavior. Build frontend changes with `npm --prefix frontend run build`. When browser verification is needed, check the changed flow in desktop Chrome on macOS and skip mobile viewport and touch testing.
- For backend changes, run the affected tests with `.venv/bin/python -m unittest -v <test names>` from the project root. Run the full suite when a change spans multiple backend workflows or the user requests it.
- Use temporary libraries and mocked AI providers in tests. Verify launcher changes in an isolated app copy.
- Update README when setup, usage, or layout changes. Update this file when a durable project rule changes. Keep this file under 100 lines and keep implementation history in Git.
