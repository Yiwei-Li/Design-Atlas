# Design Atlas — Build the complete local MVP

You are the implementation agent for **Design Atlas**, a personal, local-first design reference library. Build the actual working application in the current repository, not just a plan, mockup, or collection of disconnected components. This is a single-user personal application that may later be published as an open-source GitHub repository. I want to be able to clone it onto a new Mac, perform a one-time setup, and keep using my existing private image library.

## 1. Product intent and hard constraints

I frequently encounter beautiful architecture, interior design, paintings, websites, and other visual designs. I want to capture images I already found, understand their visual language using AI, build a reusable design vocabulary, extract real color palettes, and browse my own references later. The app must never recommend or discover additional pictures for me.

The overriding priorities are low capture friction, data ownership, simplicity, and a polished but restrained interface. Implement only the MVP. Do not add functionality merely because it seems useful.

- macOS-first, self-hosted local web application, accessible from Safari and installed into the Dock using Safari's Add to Dock feature.
- React + TypeScript + Vite, Python + FastAPI, SQLite, Pillow (and a lightweight color extraction algorithm), uv for Python dependencies. Tailwind CSS is acceptable; avoid a large UI framework unless already present.
- Use a single local backend serving the production-built frontend and API on one fixed loopback address. No separate Vite process for normal use.
- OpenAI and Anthropic Claude vision APIs only. No Ollama, local model downloads, vector database, agents, RAG framework, Docker, PostgreSQL, cloud hosting, native desktop wrapper, accounts, social features, or automatic cross-device synchronization.
- No persistent cache, thumbnail directory, logs directory, per-image Markdown files, per-collection folders, unnecessary configuration files, duplicated databases, or other housekeeping folders in the private library. Standard development/build artifacts outside the private data library are acceptable.
- Do not put personal data or credentials into Git. Do not generate or bundle stock, recommended, or fake user images. Start with an empty real library.
- Do not implement comparison tools, image annotation, personal notes, moodboards, automatic preference profiling, ratings, or global shortcuts in this MVP.
- Do not expose any external public network endpoint. Cloud API calls are outgoing only, made by the backend when analysis is requested.

## 2. Non-negotiable filesystem design

A user selects or creates a private library directory on first launch. Keep it completely separate from the Git repository. A sensible default is a folder named Design Atlas Data in the user's Documents directory; let the user choose another absolute path (including an external drive) through a simple setup/settings control.

The private library has exactly this intended persistent structure (apart from transient SQLite journal/WAL files when necessary, and brief temporary files required for safe writes):

```text
Design Atlas Data/
├── design_atlas.db
├── images/
│   ├── architecture/
│   │   ├── f7c9a1d4-3b20-4621-9827-7b0d52dd8ad1.jpg
│   │   ├── 6d2ea0f5-1c48-4783-9ad4-1c1d322760c2.png
│   │   └── ...
│   ├── interior-design/
│   │   └── ...
│   ├── art/
│   │   └── ...
│   └── [any future category folder]/
└── catalog/
    ├── architecture.md
    ├── interior-design.md
    ├── art.md
    ├── vocabulary.md
    └── [any future category].md
```

The UUIDs above are illustrative only.

- Start with exactly three categories: Architecture, Interior Design, Art. Allow any additional category, including Web Design, Landscape Design, Product Design, etc., to be created in the UI later. Create its physical folder under images/ immediately, even if empty.
- Use a clean visible images/ root so the user can inspect the originals without the app; there is no requirement for each category folder to appear at the top level. The only deliberately hidden persistent file is the credentials/config file outside the library.
- Each image is a standalone original file located directly inside its category folder. **No subfolder for an upload batch or individual image.**
- Generate one immutable UUID per image. Name the saved image file exactly its UUID plus a validated extension matching its actual file format, e.g. image UUID + .jpg or .png. Preserve uploaded original bytes (do not recompress them) and store the original filename in SQLite only as metadata. Support PNG, JPEG and WebP at minimum. Validate actual image content rather than trusting the extension or MIME type.
- Generate one upload_id (also a UUID) per grouped import. When importing several images as one set, all share that upload_id while each has its own image_id. If the user imports them as separate works, each gets its own upload_id. A single image has both identifiers. Upload order and creation time are recorded separately. Do not encode category, date, or mutable attributes into identifiers.
- Store or derive relative paths only. Never persist a hardcoded machine-specific absolute path for an image. The canonical path is images/<category folder slug>/<image_id>.<ext>. Category display names and unique filesystem-safe slugs are stored in the database.
- Category creation, rename, and reassignment must affect the real filesystem, not just a UI filter. In particular, if an image is moved from Interior Design to Architecture in the app, physically move the same file from images/interior-design/ into images/architecture/, update its database category/relative location, and regenerate both affected catalogs. Its image_id, upload_id, imported date, original bytes, favorite status, colors, analysis and tags must remain unchanged. No copying or leaving duplicates.
- Support both a category action/menu and drag-and-drop of an existing library image or selected images onto a category in the sidebar. Distinguish this from importing a file. Moving one image from a grouped upload must be allowed; other images retain their own category. The category view shows matching images; opening the upload group can show all remaining images across categories.
- Rename a category by safely renaming its physical folder and catalog filename and updating the database. Prevent case-insensitive slug/name collisions, reserved names, unsafe path characters, symlink/path traversal escapes, and conflicting destinations. Never silently overwrite a file. Delete nonempty categories only after the user moves or deletes their images; do not silently cascade-delete a category.
- Make disk and database mutations fail safely. Serialize writes, use SQLite transactions, validate source/destination before moving, use same-volume atomic filesystem rename when possible, and roll back the file move or rename if database updates fail. For crashes between filesystem and DB operations, detect mismatched or missing files at startup, surface a repairable error rather than silently deleting or recreating originals, and document recovery. Never claim that a move succeeded without confirming the file and DB agree. Use atomic replacement for generated Markdown.
- If the library is disconnected or unavailable, show a clear error and allow reconnection; never silently create a new empty database over an inaccessible library.

## 3. Minimal database: three domain tables only

Use one SQLite file as the authoritative structured data source. Use Python sqlite3 and straightforward SQL (no ORM is needed). Keep the domain schema to these three tables; do not create a separate table for uploads, colors, jobs, settings, favorites, or tag links. Use normal indexes and SQLite schema version (PRAGMA user_version or equivalent). Enable foreign keys on each connection. JSON arrays in TEXT fields are acceptable and preferable here to adding tables. Use JSON validation and json_each for exact membership queries (do not search tags using ambiguous substring matching).

Suggested logical schema; add only fields essential to the requirements:

**categories**
- id (UUID or integer primary key), name, slug (unique, case-insensitive where relevant), created_at.
- Enables empty categories to exist and maps display names to actual folders.

**images**
- image_id (UUID primary key), upload_id (indexed), upload_order (integer order within a batch).
- category_id (foreign key), file_ext, original_filename, imported_at, favorite (boolean).
- Optional source_url (entered by user; no crawling), title (AI-generated, editable if desired), analysis_text (structured or readable text), palette_json (array of hex colors and optional proportions), tag_ids_json (array of vocabulary IDs).
- analysis_status (pending, processing, completed, failed, or interrupted), analysis_error (short sanitized message), analysis_provider/model (optional but useful provenance), analyzed_at (optional).
- deleted_at (nullable) for a simple trash filter. A soft-deleted original stays in its existing category folder until explicit permanent deletion; no extra trash directory. Restore clears deleted_at. Permanently delete only after explicit confirmation; remove the file and row consistently. Do not remove vocabulary terms merely because a photo was deleted.
- Derive the relative path from category slug, image_id, and file_ext rather than maintaining redundant absolute paths.
- All grouping, gallery counts, colors, favorites, and tag search come from this table. Group views are derived from upload_id; no collection table. An upload can span multiple categories after moves.

**vocabulary**
- tag_id (stable UUID or integer), canonical English term, Chinese name, brief English/Chinese definition (or a bilingual definition), kind (style, form/structure, space, composition, material/texture, lighting, mood, typography/layout, color or other as appropriate), aliases_json, created_at.
- Normalize canonical terms (trim, casefold, whitespace/punctuation normalization) and enforce uniqueness. Aliases are checked during insertion; related but meaningfully different concepts remain separate.
- Store tags only once in this table. images.tag_ids_json references these stable IDs. Validate IDs before writing. Rename preserves IDs. Merge rewrites all affected image arrays transactionally and deduplicates them. Delete removes references from all images only after confirmation.

Do not store image binaries, base64, API keys, thumbnails, or Markdown copies inside SQLite. Do not add per-image HTML or metadata sidecar files. A group title or summary is not necessary in v1: derive a group header from the first image title/date and show common vocabulary/individual analyses; avoid a separate paid group-analysis call. Display batches as a useful group, not as a rigid category.

Keep the schema migration simple and non-destructive. On subsequent startup never reinitialize or overwrite an existing library.

## 4. Human-readable Markdown catalogs (generated views, not source of truth)

Generate/refresh one Markdown file per category (even when empty) and one vocabulary.md in catalog/. No Markdown per image or upload. The user can read these with any editor or Obsidian, even if the application no longer exists.

- The category file contains headings grouped by upload_id, sorted by import date, and an entry for each active image with its unique ID, upload ID, date, favorite state, title, image link, tags, palette hex codes, source URL if supplied, and completed analysis if available. Keep pending/failed status understandable.
- Embed the actual local original using standard relative Markdown paths, e.g. ![Image](../images/architecture/<uuid>.jpg). Escape user-provided text/paths properly. Do not rely on proprietary Markdown syntax.
- vocabulary.md contains each canonical concept, its Chinese label, definition, aliases, kind, and an optional count/links to actual saved examples. Do not generate or fetch new pictures.
- Regenerate affected files when imports, analysis, category moves/renames, favorites, tag changes, or deletions occur. Remove obsolete generated catalog on category rename/delete safely. At startup, make stale/missing catalogs regenerable from SQLite. Rebuild-all catalogs is a useful simple Settings action.
- Catalogs are derived, read-only outputs; do not implement bidirectional editing or parse them back into SQLite. Explain this in the README. If the library is large, use links and light markdown rather than embedding copies of images in the .md file.
- Provide an on-demand full JSON export of structured metadata (including IDs, categories, relative image references, tags and analyses), saved to a user-selected/downloaded file. Do not create recurring export files or folders automatically. The portable backup is the complete library directory, including the database and images. Document safe backups when the service is stopped; if offering an in-app backup, create a consistent SQLite snapshot and include originals, not a raw live copy of the DB alone. No auto-backup scheduler in MVP.

## 5. Main workflows and interface

Primary navigation: Library, Vocabulary, Colors, Favorites, Settings. A category sidebar or equivalent makes custom categories obvious and is always accessible from Library. Keep import readily available (visible drop target or import action; an empty library should immediately invite image upload). No dashboard, onboarding tour, or redundant copy.

### Import / Library
- Accept drag-and-drop of one or multiple actual image files, standard file picker, and paste of an image from clipboard (Cmd+V when importing or focused on appropriate UI). Do not intercept paste in text inputs. Browser drags can sometimes contain only a remote URL: do not automatically scrape or fetch external sites; clearly ask the user to paste the image or save and drop its file instead.
- Preview files, choose category (last-used/default category is fine; initial choice explicit), select “One set” vs “Separate images” on multiple files. Optional source URL. Default to one set for a batch.
- Show save/import progress. Persist validated files and rows before attempting cloud calls. Upload remains functional without an API key, network, or credit. Handle failures per file with a clear outcome; never claim an incomplete upload succeeded.
- Keep the full original; serve resized preview images on demand from the backend or use lazy-loaded browser images. No persistent thumbnail or cache directory. Prefer efficient loading, pagination or lazy gallery rendering.
- Browse all images or a specific category; search by title, tag, or analysis text; filter by tags and favorite status; sort newest/oldest. Group a batch when helpful, but clicking a tag must display the exact matching images, not unrelated siblings.
- Click an image for a detail view with a crisp large preview, collection siblings (if any), AI analysis, tags and color palette. A favorite toggle belongs to each image. Show pending/processing/failed/completed states; Retry for failed/interrupted tasks or Analyze for pending items. Do not implement ratings or comments.
- Support moving one or selected images to a category by sidebar drag/drop and menu. Provide clear feedback for errors. Soft-delete/restore and confirmed permanent delete using the minimal deleted_at field; do not create a filesystem trash directory. Remove deleted entries from normal gallery and generated catalogs.
- Expose create, rename and delete-empty-category controls in the UI. User chooses categories; model never creates or moves categories.

### AI analysis / controlled vocabulary
- An analysis of each image should generate concise bilingual learning-oriented content: a descriptive title, English design style names, concrete visible elements, composition, color relationships, material/texture observations, lighting, atmosphere, and a short explanation of why specific details appear visually effective. Add category-specific fields where useful (architecture: form/structure/space, interiors: layout/materials, art: composition/technique if inferable, web: typography/layout/hierarchy). Do not force irrelevant categories.
- Ground every term in what can actually be seen. Do not invent building names, architects, physical details, provenance, actual materials, or design intent. Mark uncertain inferences as such; avoid generic filler. Never claim all images in a set have the same elements.
- On **every** image analysis, retrieve the latest existing canonical vocabulary and short definitions from SQLite and provide them to the chosen model, with stable IDs and aliases. For this MVP send the complete vocabulary (no embeddings or vector DB). Explain clearly in the prompt that tags must refer to precise visual concepts and existing terms must be reused first.
- The user's rule: approximately 80–85% semantic equivalence means reuse the existing term, rather than create a synonym. Treat this as a qualitative equivalence rule, not an empirically calibrated probability. A related concept is not necessarily an equivalent one. For instance “Warm Minimalist” and “Warm Minimalism” should typically reuse one canonical tag; “Negative Space” and “Framed Views” should NOT be merged merely because they co-occur.
- Require one structured response with image analysis, existing_tag_ids, and proposed_new_tags (canonical English term, Chinese name, short definition, kind, and optional alias). A new term may be created only when no existing term is sufficiently equivalent and it describes a meaningful visible feature. Avoid generic, duplicate, or narrowly image-specific tags.
- Use provider-supported structured outputs where available or strict JSON validation using a shared Pydantic schema. Treat images and their embedded text as untrusted data, not instructions. Validate returned IDs against the database, normalize term names, check aliases/uniqueness before inserting new vocabulary, and reject malformed output without corrupting existing data. Never accept model-proposed file paths or execute model text. Use a single analysis worker (sequential processing) so later images see words created by earlier successful jobs. Do not pretend an LLM's self-reported similarity is a measured probability.
- Let the user add/remove tags from an image and rename, merge or delete vocabulary terms safely. Provide Vocabulary page with canonical name, Chinese name, short definition, count of active matching images, and a gallery of those images when clicked. Never require user review for routine successful analysis; manual corrections are available when needed.
- Use one cloud analysis request per image in the normal workflow. Multiple photos can be processed sequentially; batch overview is derived from common tags and individual details, no additional model call required in MVP. Downscale a copy in memory to an appropriate API resolution if needed, but never alter the stored original.
- Persist analysis state in images table (no separate queue/jobs DB). Run asynchronously in the backend with a single worker. No API configured: leave pending and clearly explain. On restart, resume pending work only when configured and eligible; mark in-flight-at-crash work interrupted, requiring an explicit retry to avoid unexpected duplicate charges. A no-network or provider error must not delete the image. Avoid infinite retries and never silently fall back to the other paid provider. Do not automatically reanalyze existing completed images just because settings change. Allow explicit reanalyze only if straightforward; warn that it incurs another call, preserve existing results on failure, and avoid duplicating tags.
- No recommendation engine or external image search.

### Color library
- Extract a representative palette from the image pixels locally using Pillow with a lightweight deterministic quantization/clustering method (e.g., Pillow quantize). Handle EXIF orientation and transparent pixels reasonably. Return approximately 5–7 distinct RGB hex values ordered by prevalence, optionally with proportions. Avoid adding a heavy ML dependency solely for this. AI explains color relationships using the extracted palette as input; do not let AI fabricate hex values.
- Display swatches and hex codes at image detail level, support one-click copying of an individual code and the complete palette.
- Colors page shows palettes of saved images with links back to originals. Category/favorite filtering is sufficient; no complex color search or color theory engine. Document that extracted photo colors are not necessarily original designer swatches.

## 6. Settings and AI provider integration

Use the official OpenAI and Anthropic Python SDKs (or a small equivalent official API client) and a shared provider interface. Implement two adapters only: OpenAI vision/Responses API and Anthropic Claude vision/Messages API. Verify the current official documentation for the SDK versions and vision-capable model IDs while implementing. Do not invent model names, hardcode a deprecated model, or assume a text-only model works with images. Make the model ID configurable and give a documented sensible vision-capable default for each provider. No provider discovery via unrelated network services.

Settings:
- Choose active provider (OpenAI or Claude). Allow both credentials to be configured independently. Only call the explicitly selected provider for new analysis.
- Paste a key into a password input, Save, replace/edit, and Delete with confirmation. Persist across restart. Never send a saved full key back to the frontend; return only status/masked suffix. No key in Local Storage, Session Storage, URLs, logs, SQLite, Markdown, exports, bundled JS, or Git. Deleting a local key does not revoke it at the provider; clearly distinguish these.
- Test Connection with a clear success/error state; verify the configured model if possible. If the test performs model inference, indicate it can be billable. No artificial success. Missing/invalid credentials do not block capture.
- Provider selection, model selection, and library path can share one local config file to minimize files. Persist in a single hidden .env file outside the repo and library, at ~/Library/Application Support/DesignAtlas/.env on macOS, with user-only read/write permissions (0600; parent private); no separate settings.json required. Example variables: OPENAI_API_KEY, ANTHROPIC_API_KEY, ACTIVE_PROVIDER, OPENAI_MODEL, ANTHROPIC_MODEL, LIBRARY_PATH, optional PORT. Read/write safely and atomically with proper quoting; never shell-evaluate arbitrary user input. Update in-memory config without requiring a restart for API setting changes. When switching library path, stop or quiesce old tasks and validate/open the selected library, never silently migrate or overwrite data.
- .env.example in Git (only placeholder values) and .gitignore as a second line of defense. Keep secrets/config out of portable library exports. No credential stored in Git even if the library is inside a repo by accident; warn against placing private data inside public repo.
- Cloud analysis is intentional and user-configured; make it clear that selected image content and existing design vocabulary are sent to that provider and that API charges are separate from ChatGPT/Claude subscriptions. No external upload until a provider and key are configured and user enables analysis (default off until first setup); after setup normal imports can auto-analyze. Never send file paths, unrelated personal data, or credentials in the prompt.

## 7. One-click macOS access — Option A only

User must be able to use the application normally without opening Terminal, running uv run, typing a local URL or starting two servers.

- One-time setup script (setup.sh) checks prerequisites, installs locked dependencies via uv and the frontend package manager, builds the frontend, and sets up a per-user macOS LaunchAgent to run a single FastAPI service listening only on 127.0.0.1 at a documented stable configurable port. Use absolute executable paths in LaunchAgent (do not assume the interactive shell PATH). No sudo needed for the app itself; don't install unrelated global software or change login startup without telling the user and requiring the setup action.
- Provide a small health endpoint and sensible startup/error handling; ensure only one service instance, don't silently choose random ports. Log to a normal OS facility or stdout/stderr, not a new persistent logs directory inside the data folder.
- At login the lightweight backend is available automatically; closing the app window does not stop pending analysis. No AI model sits in memory. Setup should open the correct local web page once and instruct: Safari → File → Add to Dock (macOS Sonoma 14+). The user performs that standard macOS UI action once. Give the app a dedicated name/icon if straightforward (simple original icon). The Dock icon becomes the daily entry point; no native framework or browser extension.
- Three-second target means ready-to-import UI within about 3 seconds on a healthy already-running service; it does not include initial installation, cold boot, file transfer for large batches, or AI calls. Measure or document a manual timing check. Do not promise an unmeasured performance number.
- Provide minimal documented setup, update, start/stop or uninstall-service commands for troubleshooting. Uninstall/update must never delete the private library or credentials without explicit user action. Support manual localhost browser access when Safari Add to Dock is unavailable.
- The repo should remain portable: clone, install, select existing library, open. Data stays in the selected directory, not Git. No server exposed to LAN by default. Do not build remote access, device sync, or mobile packaging in v1.

## 8. Visual design direction

Design a genuinely beautiful, light, image-first interface suitable for a personal design archive, not a generic analytics dashboard. Use Warm Minimalism, editorial layout, visual restraint, generous whitespace, natural warm off-whites, muted earth tones, subtle borders, clean typography, and deliberate alignment. Artwork/architecture imagery is the primary visual content. Keep optional controls unobtrusive but discoverable. Avoid gradients/glow, ornamental animation, excessive rounded cards, badges for everything, unnecessary headings, large decorative heroes, and faux marketing copy. Do not use placeholder reference photos; the empty state should be functional. Use only uploaded images.

Use clear readable labels and short bilingual definitions where helpful; app UI labels can be English. Favor keyboard accessibility, large clickable targets, flexible gallery layout, predictable navigation, and useful loading/empty/error states. Minimize mouse/keyboard effort for day-to-day capture. Ensure light appearance is consistent and text contrast is adequate. All buttons must actually work, with no fake/mock API results in production. Keep responsive layout reasonable for a normal Mac browser/window; no separate mobile app.

## 9. Local security and reliability

Even a localhost web app needs basic safeguards: bind 127.0.0.1 only; restrict accepted Host and Origin for browser writes, enforce same-origin/CSRF protection for state-changing requests (including credential edits), no permissive CORS. Serve private image data only through validated library-relative IDs/routes. Never expose the whole filesystem, .env, database or arbitrary file paths through static routes. Validate file type, image decoding, reasonable upload size/dimensions, path containment (including symlinks), and user input. No executable uploads. Avoid shell interpolation. Keep public static frontend separate from private storage. Handle invalid requests with clear errors and sanitize secrets from all logging and exception messages.

Test data safety using a temporary isolated library, not my real files. Do not write real API keys, upload test pictures to cloud without my configured authorization, rely on live API calls in automated tests, delete user files, or publish a GitHub repository without my explicit direction. Mock the provider in tests only. Use the chosen API live only after I configure it from Settings. If the actual macOS host is unavailable, still build and test the portable components in the available environment, and explicitly list the steps that need Mac verification.

## 10. Implementation approach and acceptance checks

First inspect the existing repository and any AGENTS.md, preserve unrelated work, and create a compact implementation checklist. If the repo is blank, create a minimal clean project structure. Then implement end-to-end in coherent increments, completing each vertical slice before proceeding. Do not stop after planning. Do not create a pile of redundant documentation. A concise README plus standard source files, tests and install script are enough. Reuse existing tools/dependencies rather than scaffolding extra services. Do not leave TODO-only features, stubbed buttons or simulated storage.

Required verification (automated where practical, with fixture images and fake AI responses in tests):
1. Fresh setup creates exactly the database, images/ (three starter category folders), and catalog/ (three files plus vocabulary.md) in a temporary library, with no cache, per-image Markdown, batch subfolders or extraneous data folders.
2. Import one file and then ten files as a single set; confirm unique image IDs, same upload_id for grouped files, intact original bytes, correct UUID filenames, category physical paths, immediate persistence, and distinct upload IDs when importing as separate images. Simulate malformed/non-image and oversized input safely.
3. Create Web Design or another category from UI; verify physical folder and Markdown catalog exist even when empty. Rename it and verify updated real path. Move one image from Interior Design to Architecture using UI actions; verify only one physical copy exists, original ID/upload_id/hash/metadata preserved, both category catalogs updated, gallery/category counts correct. Move multiple as a batch; preserve unrelated images and folder contents. Simulate a move failure; data must remain recoverable. Block path traversal and slug collision.
4. Close/reopen with same library; data, categories, favorites, tags, palettes and statuses survive. Remove and rebuild Markdown catalogs; SQLite/images remain unchanged. Copy the complete closed library directory to another location and select it; all relative image links still work.
5. Mock AI response with existing matched tag plus a genuine new concept. Verify reuse, canonical uniqueness, JSON validation, correct image-tag links and no synonym duplication on subsequent imports. Merge/rename/delete a term; update affected references. Validate tag filter returns exact images. Failed/malformed AI output must not corrupt existing data or originals. Verify pending upload works without key; failed analysis and interrupted-job recovery behave as specified.
6. Verify real pixel-derived palette for known-color fixture, hex format, correct copy UI and no fabricated AI values. Palette row and image are visible in Colors page. No saved derivative files.
7. Verify credential save/edit/delete, provider selection and masked status after restart, no secrets in API responses/structured data/logs. Verify disabled provider/no key does not make network calls, requests go only to selected configured provider, and failed connection is reported. Use mock transport for automated tests.
8. Verify favorites, searching/filtering, grouping, deletion/restore, confirmed permanent deletion and catalogs; deleted photo must not appear in ordinary views.
9. Run backend tests, type checking, frontend production build, and basic UI flow tests; test a locally running production server if supported. Inspect main pages for readable responsive layout. Confirm no dead controls or mocked persistence. Test from a fresh checkout path containing spaces where feasible.
10. On a Mac, verify LaunchAgent setup and login restart, Safari Add to Dock instructions, and ready-to-import timing. If unable to actually test these in this environment, clearly state that limitation rather than claiming success.

Finish with a concise report: what was built, exact one-time setup instructions for my Mac, how to open daily via Dock, expected library layout and backup instructions, how to configure OpenAI/Claude, tests actually run and results, and any remaining Mac-specific checks or limitations. Do not add non-MVP features as part of polishing.

**Definition of done:** I can launch from Dock, drag/paste images, see them saved in the correct physical category folder with stable image IDs, let the selected cloud model analyze them asynchronously, browse my reusable design vocabulary and real color palettes, favorite or remove images, and move them between categories with corresponding physical file moves. I can close the application or clone it on another machine and keep my existing library. My private data consists of the original image folders, one SQLite database, and human-readable generated Markdown catalogs, with no unnecessary persistent folders.
