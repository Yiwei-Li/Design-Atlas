# Design Atlas

A private design reference library for one Mac. You can import, organize and browse offline. Cloud analysis starts off.

## Set up once

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Node.js](https://nodejs.org/) with npm (22.12+ recommended). In Terminal, run `./setup.sh` from this project folder.

Setup installs the dependencies, builds the website and creates **Design Atlas.app** in the project. In Finder, drag that app to the applications section of your Dock. Clicking it starts the backend on `127.0.0.1:8765` and opens the interface in Safari. Keep the app inside the project. macOS stores your Dock shortcut as usual.

Close the last Design Atlas window or tab and the backend exits after a ten-second grace period, once any active save or current analysis finishes. Queued images wait for the next visit. Refreshing or keeping another Design Atlas tab open keeps the backend running.

Choose **Create library** on first launch. The fixed location is `data/library/`. An existing library copied there opens automatically. The app keeps its files under the project folder and uses your browser's normal download location when you explicitly export JSON.

## Capture and browse

Drop, paste with ⌘V or pick JPEG, PNG or WebP files. Choose a category and optionally a source URL. The app never visits that URL automatically. Choose **One set** to keep images related even after moving them. Limits are 32 MiB and 40 megapixels per image, 16,000 pixels per side, about 320 MiB per import.

Click an image for the original, siblings, tags and colors. Use **Move to** or drag images onto a category. Use **Select** for multiple moves. The sidebar + and … manage categories. Empty the category including trashed entries before deleting it. Trash keeps the original in place until confirmed permanent deletion. Colors are sampled from the photo and can differ from designer swatches.

## Optional analysis

In **Settings**, select OpenAI or Claude, paste an API key and save with analysis off. **Test connection** checks model access without inference. Then enable analysis and save to process **all pending and future images**. The app sends a resized image, category, extracted palette and full vocabulary to that provider. API billing is separate from chat subscriptions. One image runs at a time. Failed or interrupted jobs require explicit retry, which may incur a charge. Completed images stay unchanged.

The default vision models are [gpt-5-mini](https://developers.openai.com/api/docs/models/gpt-5-mini) and [claude-haiku-4-5](https://platform.claude.com/docs/en/models/haiku-4-5/overview). You can change each ID. Keys and settings are stored in the Git-ignored `data/.env` file (0600). Deleting a local key leaves it valid at the provider.

## Backup and recovery

Close every Design Atlas page and wait for the backend to exit before copying files. Back up the whole `data/library/` directory together. On another Mac or checkout, put the copy in `data/library/`, run setup and launch the app. Copy `data/.env` separately if you want to take your settings and API keys with you.

- `design_atlas.db` holds categories, image records and vocabulary.
- `images/architecture/`, `images/interior-design/`, `images/art/` and your custom folders hold unchanged originals with UUID filenames.
- `catalog/` holds one generated Markdown file per category and `vocabulary.md`. Read these freely. Edits get overwritten. Reopen or use **Rebuild catalogs** to regenerate them. JSON export contains metadata only.

If files disagree with the database, stop the service and copy the whole folder before repairs. Restore a known good backup or compare filenames against this read-only query from the library folder.

```sh
sqlite3 -readonly design_atlas.db "SELECT 'images/'||slug||'/'||image_id||'.'||file_ext FROM images JOIN categories ON categories.id=images.category_id;"
```

Return misplaced originals to the listed paths. A leftover `.deleting` file can be renamed back if its UUID is still listed. Preserve unlisted files separately outside the library for inspection. Avoid overwriting originals. Reopen after repairs and check the catalogs.

## Upgrading from the previous version

If you previously installed the LaunchAgent, stop and remove its configuration before using the new Dock launcher. Only run these commands if the old LaunchAgent exists. Remove the old Safari web app icon from the Dock and drag in the new `Design Atlas.app`.

```sh
launchctl bootout "gui/$(id -u)/local.designatlas"
rm "$HOME/Library/LaunchAgents/local.designatlas.plist"
```

While the old backend is stopped, copy your existing library (including `design_atlas.db`, `images/` and `catalog/`) to `data/library/`. Copy the old `~/Library/Application Support/DesignAtlas/.env` to `data/.env` if you want to keep the keys and settings. The current app uses its fixed project library path. Keep the old files as a backup until you verify the copy. The installer does not migrate these files.

## Service controls

Rerun `./setup.sh` after updating dependencies or moving the project. After frontend-only edits, `npm run build` updates the browser files. If the port is occupied, close the other service or set a different integer `PORT` in `data/.env`. If you have no local settings file yet, create `data/` and copy `.env.example` to `data/.env`. Close all pages and let the old instance exit before opening the app with the new port.

```sh
# Check whether the current backend responds
curl http://127.0.0.1:8765/health
# Start from Terminal and view errors
.venv/bin/python server.py
```

In manual mode the service runs until you press Control-C. Close the Dock-launched instance first to free its port. After a project move, drag the launcher from its new location back into the Dock if needed.

## File guide

| File | Purpose |
| --- | --- |
| server.py | Starts the local server, handles requests, protects settings and runs the analysis queue. |
| library.py | Manages SQLite, file moves, image validation, palettes and Markdown. |
| analysis.py | Builds the bilingual prompt, calls the two official APIs directly over HTTPS and checks their replies. |
| main.tsx | Contains the screens, buttons and browser interactions. |
| style.css | Controls typography, color, spacing and window layouts. |
| index.html | Loads the app in the browser. |
| public/icon.svg / public/Atlas.icns | Supply the web icon and the native Dock icon. |
| setup.sh | Installs dependencies, builds the site and creates the local Dock launcher. |
| .env.example | Supplies safe defaults. Leave real keys out of it. |
| .gitignore | Keeps local secrets, library files and generated builds out of Git. |
| pyproject.toml / uv.lock | List Python requirements and pin the exact versions. |
| package.json / package-lock.json | Define the frontend build and pin JavaScript packages. |
| tsconfig.json | Defines how TypeScript checks the interface. |
| test_atlas.py | Tests with disposable libraries and fake API responses. |
| README.md | This guide. |

After installation, run `uv run --locked python -m unittest -v` for backend checks and `npm run build` for type checking and a production build. The generated .venv, node_modules and dist folders can be rebuilt with setup.
