# Design Atlas

A private visual reference library for macOS. Browse collections as albums, import images from files or the clipboard, and explore extracted colors and vocabulary. Optional OpenAI, Claude, or Qwen analysis adds English design notes and tags.

## Get started

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), [Node.js 22 LTS](https://nodejs.org/) (22.12 or later) with npm, Chrome, and the macOS Command Line Tools (`xcode-select --install`). Design Atlas targets desktop Chrome on macOS. Run setup from the project root.

```sh
./setup.sh
```

Setup installs the locked dependencies, builds the webpage, and generates **Design Atlas.app** inside the project. Open it in Finder or drag it to the Dock. Keep the actual app bundle in the project folder. Clicking it starts the Python backend at `http://127.0.0.1:8765` and opens Chrome.

Choose **Create library** on first launch. Close the last Design Atlas tab or choose **Quit** from the Dock menu to start a ten-second grace period. The backend finishes active saves or analysis, releases the port, and then the app exits.

## Browse and import

- **Library** and **Vocabulary** are the two dots at the top of the canvas. Hover or focus a dot to reveal its name. The magnifying glass on the right opens library search and colors.
- Hover an album to reveal the paging bars along its edges. Click either bar, scroll over the preview, or focus the preview and press the left or right arrow key to cycle through its images. The canvas adds columns as the desktop window widens. Click the collection name to open the full collection. The dashed **+** creates a collection.
- Each album shuffles its photos into a queue when the library page loads. Auto-play and manual navigation share that order, so scrolling back returns to the photos you just saw. With browser storage enabled, albums with multiple photos skip the previous starting photo. Visible albums turn at independent intervals of about 5–15 seconds. Hover or focus an album to hold its current photo. Use **Autoplay albums** in Settings to control automatic paging.
- In Library, paste an image with **⌘V** or **Ctrl+V** to open the import draft. You can also drop images onto an album or its expanded view. Add files and an optional source URL in the draft. Its status indicates whether the import will queue paid analysis.
- Each album previews one photo at a time in a fixed landscape frame, cropping to fill it. The current image's color palette appears below the preview. Use **Detail** to see its tags, colors, and notes. The expanded collection shows images at their original proportions.
- Hover an album preview to enlarge the image and tilt it around its center. The tilt follows the pointer with a slight delay, then settles back when the pointer leaves. Reduced motion keeps the preview still.

## Your library

- **`data/library/design_atlas.db`** holds image IDs, import dates, categories, analysis, vocabulary, colors, and analysis status.
- **`data/library/images/`** stores the original files by category. A move in Design Atlas also moves the original on disk.
- **`data/library/trash/`** holds trashed originals. Restoring an image returns it to its collection.

When an older library is opened, the app migrates SQLite records to the current schema and moves previously trashed originals into the Trash folder.

Use **Restore all** or **Empty Trash** to act on the entire Trash. Permanent deletion always requires confirmation. Manage files through Design Atlas so that records and originals stay in sync.

To move to another Mac, quit Design Atlas and wait for it to exit. Clone the project on the new Mac and run `./setup.sh`. Before the first launch, copy `data/library/` into the new project to restore the SQLite records and originals. Copy `data/.env` too if you want to transfer provider settings and keys.

## Optional AI analysis

You can import and browse images without an API key. In **Settings**, choose OpenAI, Claude, or Qwen, enter a key, and use **Refresh models** to see and search the provider's model catalog. Save the chosen model and key, then use **Resume analysis** when ready.

For **Qwen**, create a pay-as-you-go [Alibaba Cloud Model Studio API key](https://www.alibabacloud.com/help/en/model-studio/get-api-key) in **US (Virginia)**. Start with `qwen3.7-flash`, the default. The picker shows Qwen models with vision input, text output, and structured output in the catalog.

**Pause analysis** stops new analysis requests and keeps imports local. An active request can finish, and pending images wait until you resume. Actual analysis sends a resized copy of each image and design context to the selected provider. API charges are separate from chat subscriptions.

Each analysis receives the photo, its collection name, and the names of all existing Vocabulary tags. The provider writes three to five short English sentences that explain visible design choices and returns up to eight reusable tag names. Design Atlas reuses matching tags across collections and resolves their IDs locally in SQLite. Newly generated tags appear under **Other tags**.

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

Check `node -v` in the terminal where you build. If Node 22 is already installed through nvm, run `nvm use 22` in that terminal to select it.

Build frontend changes from the project root.

```sh
npm --prefix frontend run build
```

For backend changes, run the relevant tests. For example, to check import drafts, run `.venv/bin/python -m unittest -v backend.test_atlas.Atlas.test_import_draft_saves_atomically`.

Rerun setup after changing dependencies or the launcher. For backend debugging, let the Dock app exit, then use `.venv/bin/python -m backend.server`. Stop that process with **Control-C**. To change the default port, edit `PORT` in `data/.env` while the app is stopped.

See [AGENTS.md](AGENTS.md) for coding and architecture guidelines.
