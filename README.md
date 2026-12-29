# Design Atlas

A private visual reference library for macOS. Import images from files, drag and drop, or the clipboard. Organize them by category or upload set, browse extracted colors, and keep favorites. Optional OpenAI or Claude analysis adds bilingual design notes and vocabulary.

## Get started

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), [Node.js](https://nodejs.org/) with npm (22.12+ recommended), Chrome, and the macOS Command Line Tools (`xcode-select --install`). From the project root, run:

```sh
./setup.sh
```

Setup installs the locked dependencies, builds the webpage, and generates **Design Atlas.app** inside the project. Open it in Finder or drag it to the Dock. Keep the actual app bundle in the project folder. Clicking it starts the Python backend at `http://127.0.0.1:8765` and opens Chrome.

Choose **Create library** on first launch. Close the last Design Atlas tab or choose **Quit** from the Dock menu to start a ten-second grace period. The backend finishes active saves or analysis, releases the port, and then the app exits.

## Your library

- **`data/library/design_atlas.db`** holds image records, categories, and vocabulary.
- **`data/library/images/`** stores the original files by category. A move in Design Atlas also moves the original on disk.
- **`data/library/catalog/`** contains readable Markdown generated from the database. Use **Rebuild catalogs** in Settings to regenerate it. **Export metadata** saves JSON with metadata only.

Move images to Trash to hide them while keeping the originals. Use **Delete permanently** in Trash to remove files. Manage files through Design Atlas so that records and catalogs stay in sync. For a backup, close the app and wait for it to exit, then copy the entire `data/library/` folder. Copy `data/.env` separately if you want to keep settings and keys.

## Optional AI analysis

In **Settings**, choose OpenAI or Claude, save an API key, and use **Test connection**. Enable and save automatic analysis when ready. The app sends a resized copy of each analyzed image and design context to the selected provider. API charges are separate from chat subscriptions.

Keys and settings are saved to the Git-ignored `data/.env`. See [backend/.env.example](backend/.env.example) for defaults. Pending jobs continue on the next visit. Use **Retry analysis** for failed or interrupted jobs.

## Repository map

| Path | Purpose |
| --- | --- |
| [frontend/](frontend/) | React and CSS source, HTML entry point, and icons. Vite builds into `frontend/dist/`. |
| [backend/](backend/) | Local API, SQLite and image storage, AI provider adapters, configuration defaults, and tests. |
| [desktop/](desktop/) | Swift/AppKit launcher that opens Chrome and supervises Python. |
| [setup.sh](setup.sh) | Installs dependencies, builds the frontend, and compiles the macOS launcher. |
| `data/` | Local library and settings, ignored by Git. |

## Development

After setup, run these commands from the project root:

```sh
npm --prefix frontend run build
.venv/bin/python -m unittest -v
```

Rerun setup after changing dependencies or the launcher. For backend debugging, let the Dock app exit, then use `.venv/bin/python -m backend.server`. Stop that process with **Control-C**. To change the default port, edit `PORT` in `data/.env` while the app is stopped.

See [AGENTS.md](AGENTS.md) for coding and architecture guidelines.
