import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  useRef,
  type DragEvent,
} from "react";
import { createRoot } from "react-dom/client";
import {
  Settings,
  Plus,
  Trash2,
  Ellipsis,
  Search,
  ImagePlus,
  X,
  ArrowRight,
  FolderOpen,
  Check,
  Copy,
  ChevronLeft,
  ChevronRight,
  Upload,
  CheckSquare,
  ArrowDownUp,
  Pencil,
} from "lucide-react";
import {
  Album,
  ImagePage,
  Modal,
  from,
  internalDrag,
  reducedMotionQuery,
  type Origin,
} from "./canvas";
import { api, message } from "./api";
import { listenForImagePaste } from "./clipboard";
import { photo, type Photo } from "./images";
import { Preferences, type AnalysisSettingsState } from "./preferences";
import "./style.css";

type Cat = { id: number; name: string };
type Tag = {
  tag_id: string;
  term: string;
  definition: string;
  kind: string;
};
type State = AnalysisSettingsState & {
  opened: boolean;
  issue: string;
  warning: string;
  categories: Cat[];
  images: Photo[];
  vocabulary: Tag[];
};
type Page = "Library" | "Vocabulary";
type DraftFile = { id: number; file: File };
type Draft = { category: number; files: DraftFile[]; origin?: Origin };
type Window = { kind: "Settings" | "Trash" | "Browse"; origin?: Origin };
type OpenCollection = { id: number; origin: Origin };
type Detail = { id: string; origin: Origin };

const hasFiles = (event: DragEvent) =>
  event.dataTransfer.types.includes("Files");
const tagKinds = [
  "Style",
  "Regional influence",
  "Spatial strategy",
  "Visual language",
];
const date = (p: Photo) =>
  new Date(p.imported_at).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
function Location({ s, opened }: { s: State; opened: () => Promise<void> }) {
  const [err, error] = useState(""),
    [loading, busy] = useState(false);
  async function choose(create: boolean) {
    busy(true);
    error("");
    try {
      await api("open", { create });
      await opened();
    } catch (e) {
      error(message(e));
    } finally {
      busy(false);
    }
  }
  return (
    <div className="location">
      <p>
        Library folder <code>{s.path}</code>
      </p>
      {err && <p role="alert">{err}</p>}
      <div className="row">
        <button
          disabled={loading}
          className="primary"
          onClick={() => choose(true)}
        >
          Create library <ArrowRight />
        </button>
        <button
          className="border"
          disabled={loading}
          onClick={() => choose(false)}
        >
          <FolderOpen />
          Reopen library
        </button>
      </div>
    </div>
  );
}

function Brand() {
  return (
    <div className="brand">
      <img src="/icon.svg" alt="" />
      Design Atlas
    </div>
  );
}
function Welcome({ s, opened }: { s: State; opened: () => Promise<void> }) {
  return (
    <div className="welcome">
      <Brand />
      <article>
        <svg
          aria-hidden="true"
          viewBox="0 0 400 500"
          preserveAspectRatio="xMidYMid slice"
        >
          <path fill="#e9d6bc" d="M0 0H400V500H0Z" />
          <circle cx="257" cy="163" r="44" fill="#bb5937" />
          <path fill="#c5946e" d="M0 310Q180 277 255 240T400 220V400H0" />
          <path fill="#797c5c" d="M0 310Q100 260 248 294T400 260V400H0" />
          <path fill="#555c44" d="M0 338Q137 352 400 289V400H0" />
          <path fill="#d4ac88" d="M0 363H400V500H0" />
          <path
            fill="#874630"
            d="M0 0H400V363H350V184A106 106 0 0 0 138 184V363H0Z"
          />
          <path
            fill="#c27652"
            d="M0 0H400V363H384V176A145 145 0 0 0 94 176V363H0Z"
          />
          <path fill="#f3dfbe" d="M94 363H384L211 500H0V442Z" />
          <path fill="#a35d41" d="M0 363H94L0 442Z" />
          <path
            fill="none"
            stroke="#72432c"
            opacity=".45"
            d="M0 395H400M0 452H400M182 363L46 500M270 363L240 500M349 363L400 485"
          />
          <path fill="#f6e9d2" d="M0 0H109Q28 55 28 169V416L0 442Z" />
        </svg>
        <section>
          <small>YOUR PERSONAL ARCHIVE</small>
          <h1>Set up your library</h1>
          <p>Your originals and database stay together in this project.</p>
          {s.issue && <p role="alert">{s.issue}</p>}
          <Location s={s} opened={opened} />
        </section>
      </article>
    </div>
  );
}

function Preview({ file }: { file: File }) {
  const [url, set] = useState("");
  useEffect(() => {
    const u = URL.createObjectURL(file);
    set(u);
    return () => URL.revokeObjectURL(u);
  }, [file]);
  return <img src={url} alt={file.name} />;
}

function Importer({
  draft,
  append,
  remove,
  s,
  close,
  refresh,
  createCollection,
  collectionDialogOpen,
}: {
  draft: Draft;
  append: (files: File[]) => void;
  remove: (id: number) => void;
  s: State;
  close: () => void;
  refresh: () => Promise<void>;
  createCollection: (element: HTMLElement) => void;
  collectionDialogOpen: boolean;
}) {
  const [selectedCategory, choose] = useState<number>(),
    [source, url] = useState(""),
    [progress, show] = useState(""),
    [err, error] = useState(""),
    [over, setOver] = useState(false);
  const saving = useRef(false);
  const category =
    selectedCategory ??
    (draft.category || (s.categories.length === 1 ? s.categories[0].id : 0));

  useEffect(() => {
    if (collectionDialogOpen) return;
    return listenForImagePaste(
      append,
      () => error("Clipboard access is blocked. Try pasting with ⌘V."),
      () => !saving.current,
    );
  }, [append, collectionDialogOpen]);

  async function upload() {
    if (saving.current || !category || !draft.files.length) return;
    saving.current = true;
    const form = new FormData();
    draft.files.forEach(({ file }) => form.append("files", file));
    form.append("category", String(category));
    form.append("source", source);
    form.append("atomic_batch", "true");
    show("Uploading…");
    error("");
    try {
      await new Promise<void>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/import");
        xhr.setRequestHeader("X-Atlas", "1");
        xhr.responseType = "json";
        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable) {
            show(
              event.loaded === event.total
                ? "Saving originals…"
                : Math.floor((100 * event.loaded) / event.total) + "%",
            );
          }
        };
        xhr.onload = () =>
          xhr.status === 200
            ? resolve()
            : reject(Error(xhr.response?.detail || "Import failed."));
        xhr.onerror = () =>
          reject(
            Error("Connection lost. Check the collection before retrying."),
          );
        xhr.send(form);
      });
      await refresh();
      close();
    } catch (e) {
      error(message(e));
    } finally {
      saving.current = false;
      show("");
    }
  }
  return (
    <Modal
      title="Import images"
      origin={draft.origin}
      close={close}
      canClose={() =>
        !saving.current &&
        (!draft.files.length || confirm("Discard this import draft?"))
      }
      over={over}
      onDragOver={(event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = saving.current ? "none" : "copy";
        if (!saving.current) setOver(true);
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node))
          setOver(false);
      }}
      onDrop={(event) => {
        event.preventDefault();
        event.stopPropagation();
        setOver(false);
        if (!saving.current) append(Array.from(event.dataTransfer.files));
      }}
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void upload();
        }}
      >
        <fieldset disabled={!!progress}>
          <label className="drop">
            <ImagePlus aria-hidden="true" />
            Drop images, browse files or paste with ⌘V
            <input
              type="file"
              multiple
              accept="image/jpeg,image/png,image/webp"
              aria-label="Choose images"
              onChange={(event) => {
                append(Array.from(event.target.files || []));
                event.target.value = "";
              }}
            />
          </label>
          {!!draft.files.length && (
            <div className="previews draft-previews">
              {draft.files.map(({ file, id }, index) => (
                <button
                  key={id}
                  type="button"
                  aria-label={"Remove image " + (index + 1) + ": " + file.name}
                  onClick={() => remove(id)}
                >
                  <Preview file={file} />
                  <X aria-hidden="true" />
                </button>
              ))}
            </div>
          )}
          {s.categories.length ? (
            <label>
              Collection
              <select
                value={category || ""}
                required
                onChange={(event) => choose(+event.target.value)}
              >
                <option value="" disabled>
                  Choose collection
                </option>
                {s.categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <button
              type="button"
              className="border"
              onClick={(event) => createCollection(event.currentTarget)}
            >
              <Plus aria-hidden="true" /> New collection
            </button>
          )}
          <label>
            Source URL <small>Optional</small>
            <input
              type="url"
              value={source}
              onChange={(event) => url(event.target.value)}
            />
          </label>
          {err && <p role="alert">{err}</p>}
          <div className="row import-actions">
            <button
              type="submit"
              className="primary"
              disabled={!draft.files.length || !category}
            >
              <Upload aria-hidden="true" />
              {s.ready ? "Run Analysis" : "Import images"}
            </button>
            <span className="import-status" role="status" data-active={s.ready}>
              <span className="import-status-dot" aria-hidden="true" />
              {s.ready ? "Analysis on · API charges apply" : "Analysis paused"}
            </span>
          </div>
        </fieldset>
        <output aria-live="polite">{progress}</output>
      </form>
    </Modal>
  );
}

function Palette({ p }: { p: Photo }) {
  const [status, set] = useState("");
  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      set("Copied " + text);
    } catch {
      set("Copy manually: " + text);
    }
  }
  return (
    <>
      <div className="palette">
        {p.palette.map((hex) => (
          <button key={hex} title={"Copy " + hex} onClick={() => copy(hex)}>
            <i style={{ backgroundColor: hex }} />
            {hex}
          </button>
        ))}
      </div>
      <button onClick={() => copy(p.palette.join(" "))}>
        <Copy />
        Copy palette
      </button>
      <output>{status}</output>
    </>
  );
}
function App() {
  const [s, state] = useState<State>(),
    [err, error] = useState(""),
    [pasteNotice, setPasteNotice] = useState(""),
    [page, setPage] = useState<Page>("Library"),
    [autoPlay, setAutoPlay] = useState(
      () => !matchMedia(reducedMotionQuery).matches,
    ),
    [panel, setPanel] = useState<Window>(),
    [collection, setCollection] = useState<OpenCollection>(),
    [draft, setDraft] = useState<Draft>(),
    [detail, setDetail] = useState<Detail>(),
    [cat, setCat] = useState<Cat>(),
    [catOrigin, setCatOrigin] = useState<Origin>(),
    [term, setTerm] = useState<Tag>(),
    [termOrigin, setTermOrigin] = useState<Origin>(),
    [merge, setMerge] = useState(""),
    [drag, setDrag] = useState(0);
  const [query, search] = useState(""),
    [vocabQuery, searchVocabulary] = useState(""),
    [tag, filter] = useState(""),
    [old, sort] = useState(false),
    [colors, showColors] = useState(false),
    [categoryFilter, filterCategory] = useState(0),
    [selected, select] = useState<string[]>([]),
    [selecting, mode] = useState(false);
  const seq = useRef(0);
  const nextFileId = useRef(0);
  const draftOpen = !!draft;
  const tabButtons = useRef<Record<Page, HTMLButtonElement | null>>({
    Library: null,
    Vocabulary: null,
  });
  const catalog = useMemo(() => {
    const active = (s?.images || []).filter((image) => !image.trashed);
    const byCategory = new Map<number, Photo[]>();
    const tagCounts = new Map<string, number>();
    for (const image of active) {
      const images = byCategory.get(image.category_id);
      if (images) images.push(image);
      else byCategory.set(image.category_id, [image]);
      for (const id of image.tag_ids)
        tagCounts.set(id, (tagCounts.get(id) || 0) + 1);
    }
    return {
      active,
      trash: (s?.images || []).filter((image) => image.trashed),
      albums: byCategory,
      tagCounts,
    };
  }, [s?.images]);

  async function refresh() {
    const n = ++seq.current;
    try {
      const data = await api("state");
      if (seq.current === n) {
        state(data);
        error("");
      }
    } catch (e) {
      if (seq.current === n) error(message(e));
    }
  }

  useEffect(() => {
    let connection: EventSource | undefined;
    let connectedBefore = false;
    function connect() {
      if (connection) return;
      connection = new EventSource("/api/session");
      connection.onopen = () => {
        if (connectedBefore) refresh();
        connectedBefore = true;
      };
    }
    function disconnect() {
      connection?.close();
      connection = undefined;
    }
    connect();
    refresh();
    window.addEventListener("pagehide", disconnect);
    window.addEventListener("pageshow", connect);
    return () => {
      disconnect();
      window.removeEventListener("pagehide", disconnect);
      window.removeEventListener("pageshow", connect);
    };
  }, []);

  useEffect(() => {
    if (
      !s?.opened ||
      !catalog.active.some(
        (p) =>
          p.analysis_status === "processing" ||
          (s.ready && p.analysis_status === "pending"),
      )
    )
      return;
    const id = setInterval(refresh, 2000);
    return () => clearInterval(id);
  }, [s, catalog.active]);

  useEffect(() => {
    if (draftOpen) void refresh();
  }, [draftOpen]);

  useEffect(() => {
    const preference = matchMedia(reducedMotionQuery);
    function change(event: MediaQueryListEvent) {
      if (event.matches) setAutoPlay(false);
    }
    preference.addEventListener("change", change);
    return () => preference.removeEventListener("change", change);
  }, []);

  async function change(route: string, data: unknown, done?: () => void) {
    try {
      await api(route, data);
      await refresh();
      done?.();
    } catch (e) {
      alert(message(e));
    }
  }

  function edit(ids: string[], action: string, extra = {}, done?: () => void) {
    return change("edit", { ids, action, ...extra }, done);
  }

  function move(ids: string[], category: number) {
    edit(ids, "move", { category }, () => {
      select([]);
      mode(false);
    });
  }

  const batch = useCallback(
    (files: File[]) =>
      files.map((file) => ({ id: ++nextFileId.current, file })),
    [],
  );

  const add = useCallback(
    (category: number, files: File[], origin?: Origin) => {
      setPasteNotice("");
      setDraft({ category, files: batch(files), origin });
    },
    [batch],
  );

  const append = useCallback(
    (files: File[]) => {
      if (!files.length) return;
      const additions = batch(files);
      setDraft(
        (previous) =>
          previous && { ...previous, files: [...previous.files, ...additions] },
      );
    },
    [batch],
  );

  const canStage = s?.opened && !draft && !detail && !panel && !cat && !term;
  useEffect(() => {
    if (!canStage || page !== "Library") return;
    return listenForImagePaste(
      (files) => add(collection?.id || 0, files, collection?.origin),
      () => setPasteNotice("Clipboard access is blocked. Try pasting with ⌘V."),
    );
  }, [canStage, page, collection, add]);

  useEffect(() => {
    function drop(event: globalThis.DragEvent) {
      event.preventDefault();
      if (
        !canStage ||
        collection ||
        event.dataTransfer?.types.includes(internalDrag)
      )
        return;
      const files = Array.from(event.dataTransfer?.files || []);
      if (files.length) {
        setPage("Library");
        add(0, files);
      }
    }
    const prevent = (event: Event) => event.preventDefault();
    window.addEventListener("dragover", prevent);
    window.addEventListener("drop", drop);
    function clearDrag() {
      setDrag(0);
    }
    window.addEventListener("dragend", clearDrag);
    return () => {
      window.removeEventListener("dragover", prevent);
      window.removeEventListener("drop", drop);
      window.removeEventListener("dragend", clearDrag);
    };
  }, [canStage, collection, add]);

  if (!s)
    return (
      <main className="loading">
        {err || "Opening Design Atlas…"}{" "}
        {err && <button onClick={refresh}>Retry</button>}
      </main>
    );
  if (!s.opened) return <Welcome s={s} opened={refresh} />;

  const cats = s.categories;
  const tags = s.vocabulary;
  const shouldTurnAlbums =
    autoPlay && page === "Library" && canStage && !collection;
  const current = cats.find((c) => c.id === collection?.id);
  const p = detail && s.images.find((image) => image.image_id === detail.id);
  const tagLookup = new Map(
    tags.map((t) => [
      t.tag_id,
      t.term.toLowerCase(),
    ]),
  );
  const searchTerm = query.trim().toLowerCase();
  const photos =
    panel?.kind === "Browse"
      ? catalog.active.filter(
          (image) =>
            (!categoryFilter || image.category_id === categoryFilter) &&
            (!tag || image.tag_ids.includes(tag)) &&
            (!searchTerm ||
              image.analysis_text?.toLowerCase().includes(searchTerm) ||
              image.tag_ids.some((id) =>
                tagLookup.get(id)?.includes(searchTerm),
              )),
        )
      : [];
  if (old) photos.reverse();
  const neighbors =
    panel?.kind === "Trash"
      ? catalog.trash
      : panel?.kind === "Browse"
        ? photos
        : catalog.active.filter(
            (image) => image.category_id === (current?.id || p?.category_id),
          );
  const termGroups = new Map<string, Tag[]>(
    [...tagKinds, "Other tags"].map((kind) => [kind, []]),
  );
  const termSearch = vocabQuery.trim().toLowerCase();
  for (const term of tags) {
    if (!tagLookup.get(term.tag_id)?.includes(termSearch)) continue;
    const facet = tagKinds.find(
      (kind) => kind.toLowerCase() === term.kind?.toLowerCase(),
    );
    termGroups.get(facet ?? "Other tags")?.push(term);
  }
  const visibleGroups = [...termGroups].filter(([, terms]) => terms.length > 0);

  function openImage(image: Photo, element: HTMLElement) {
    setDetail({ id: image.image_id, origin: from(element) });
  }

  function revealImage(image: Photo) {
    setDetail((previous) => previous && { ...previous, id: image.image_id });
  }

  function browse(origin: Origin, id = "") {
    search("");
    filter(id);
    filterCategory(0);
    showColors(false);
    mode(false);
    select([]);
    setPanel({ kind: "Browse", origin });
  }

  function tagLink(t: Tag) {
    return (
      <button
        key={t.tag_id}
        onClick={(event) => {
          const origin = detail?.origin || from(event.currentTarget);
          setDetail(undefined);
          browse(origin, t.tag_id);
        }}
      >
        {t.term}
      </button>
    );
  }

  function destination(ids: string[]) {
    return (
      <select
        aria-label="Move to collection"
        value=""
        onChange={(event) => move(ids, +event.target.value)}
      >
        <option disabled value="">
          Move to…
        </option>
        {cats.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
          </option>
        ))}
      </select>
    );
  }

  function editCollection(value: Cat, element: HTMLElement) {
    setCat(value);
    setCatOrigin(from(element));
  }

  function dropHandlers(id: number) {
    return {
      onDragOver(event: DragEvent<HTMLElement>) {
        if (
          !hasFiles(event) &&
          !event.dataTransfer.types.includes(internalDrag)
        )
          return;
        event.preventDefault();
        event.dataTransfer.dropEffect = hasFiles(event) ? "copy" : "move";
        setDrag(id);
      },
      onDragLeave(event: DragEvent<HTMLElement>) {
        if (!event.currentTarget.contains(event.relatedTarget as Node)) {
          setDrag((previous) => (previous === id ? 0 : previous));
        }
      },
      onDrop(event: DragEvent<HTMLElement>) {
        event.preventDefault();
        event.stopPropagation();
        setDrag(0);
        const files = Array.from(event.dataTransfer.files);
        if (files.length) add(id, files, from(event.currentTarget));
        else {
          const keys = event.dataTransfer.getData(internalDrag);
          if (keys) {
            const ids = keys
              .split(",")
              .filter((key) =>
                catalog.active.some(
                  (image) => image.image_id === key && image.category_id !== id,
                ),
              );
            if (ids.length) move(ids, id);
          }
        }
      },
    };
  }

  function erase(ids: string[], done?: () => void) {
    const prompt =
      ids.length === 1
        ? "Permanently delete this original and record?"
        : "Permanently delete all " + ids.length + " originals in Trash?";
    if (confirm(prompt)) edit(ids, "erase", { confirm: true }, done);
  }

  function toggle(id: string) {
    select((previous) =>
      previous.includes(id)
        ? previous.filter((key) => key !== id)
        : [...previous, id],
    );
  }

  function imageTile(image: Photo, index: number, inTrash = false) {
    return (
      <article key={image.image_id}>
        <button
          type="button"
          className={
            "tile " + (selected.includes(image.image_id) ? "chosen" : "")
          }
          draggable={!inTrash}
          onDragStart={(event) => {
            event.dataTransfer.setData(
              internalDrag,
              selected.includes(image.image_id)
                ? selected.join(",")
                : image.image_id,
            );
            event.dataTransfer.effectAllowed = "move";
          }}
          onClick={(event) =>
            !inTrash && selecting
              ? toggle(image.image_id)
              : openImage(image, event.currentTarget)
          }
          aria-label={
            (!inTrash && selecting ? "Select image " : "Open image ") +
            (index + 1)
          }
          aria-pressed={
            !inTrash && selecting
              ? selected.includes(image.image_id)
              : undefined
          }
        >
          <img
            src={photo(image)}
            alt=""
            loading="lazy"
            decoding="async"
            draggable={false}
          />
          {!inTrash && selecting && (
            <b>{selected.includes(image.image_id) && <Check />}</b>
          )}
        </button>
        {inTrash ? (
          <div className="row trash-actions">
            <button onClick={() => edit([image.image_id], "restore")}>
              Restore
            </button>
            <button className="danger" onClick={() => erase([image.image_id])}>
              Delete permanently
            </button>
          </div>
        ) : (
          colors && <Palette p={image} />
        )}
      </article>
    );
  }

  return (
    <div className="atlas-shell">
      <header className="masthead">
        <div className="masthead-brand">
          <Brand />
        </div>
        <nav role="tablist" aria-label="Canvas" className="canvas-tabs">
          {(["Library", "Vocabulary"] as const).map((name) => (
            <button
              key={name}
              type="button"
              role="tab"
              ref={(element) => {
                tabButtons.current[name] = element;
              }}
              id={name + "-tab"}
              aria-label={name}
              aria-selected={page === name}
              aria-controls={name + "-canvas"}
              tabIndex={page === name ? 0 : -1}
              className="canvas-tab"
              onClick={() => setPage(name)}
              onKeyDown={(event) => {
                if (
                  !["ArrowLeft", "ArrowRight", "Home", "End"].includes(
                    event.key,
                  )
                )
                  return;
                event.preventDefault();
                const target =
                  event.key === "Home"
                    ? "Library"
                    : event.key === "End"
                      ? "Vocabulary"
                      : name === "Library"
                        ? "Vocabulary"
                        : "Library";
                setPage(target);
                tabButtons.current[target]?.focus();
              }}
            >
              <span className="tab-dot" aria-hidden="true" />
              <span className="tab-name" aria-hidden="true">
                {name}
              </span>
            </button>
          ))}
        </nav>
        <div className="masthead-actions">
          <button
            className="icon-button"
            aria-label="Search library"
            title="Search library"
            onClick={(event) => browse(from(event.currentTarget))}
          >
            <Search />
          </button>
          <button
            className="icon-button"
            aria-label="Trash"
            title="Trash"
            onClick={(event) =>
              setPanel({ kind: "Trash", origin: from(event.currentTarget) })
            }
          >
            <Trash2 />
          </button>
          <button
            className="icon-button"
            aria-label="Settings"
            title="Settings"
            onClick={(event) =>
              setPanel({ kind: "Settings", origin: from(event.currentTarget) })
            }
          >
            <Settings />
          </button>
        </div>
      </header>

      <main
        className="canvas library-canvas"
        id="Library-canvas"
        role="tabpanel"
        aria-labelledby="Library-tab"
        hidden={page !== "Library"}
      >
        {(err || s.warning) && (
          <p className="canvas-warning" role="alert">
            {err || s.warning}
            <button onClick={refresh}>Refresh</button>
          </p>
        )}
        {pasteNotice && (
          <p className="canvas-warning" role="status">
            {pasteNotice}
          </p>
        )}
        <div className="albums">
          {cats.map((c) => (
            <Album
              key={c.id}
              categoryId={c.id}
              name={c.name}
              images={catalog.albums.get(c.id) || []}
              autoPlay={!!shouldTurnAlbums}
              expand={(origin) => setCollection({ id: c.id, origin })}
              open={openImage}
              add={(element) => add(c.id, [], from(element))}
              over={drag === c.id && !collection}
              {...dropHandlers(c.id)}
            />
          ))}
          <button
            className="album-add"
            aria-label="New collection"
            onClick={(event) =>
              editCollection({ id: 0, name: "" }, event.currentTarget)
            }
          >
            <Plus aria-hidden="true" />
            <span>New collection</span>
          </button>
        </div>
      </main>

      <main
        className="canvas vocabulary-canvas"
        id="Vocabulary-canvas"
        role="tabpanel"
        aria-labelledby="Vocabulary-tab"
        hidden={page !== "Vocabulary"}
      >
        <header className="vocabulary-heading">
          <h1>Vocabulary</h1>
          <label className="search">
            <Search aria-hidden="true" />
            <input
              type="search"
              aria-label="Search vocabulary"
              placeholder="Search vocabulary"
              value={vocabQuery}
              onChange={(event) => searchVocabulary(event.target.value)}
            />
          </label>
        </header>
        <div className="terms">
          {visibleGroups.map(([kind, terms]) => (
            <section className="term-group" key={kind}>
              <h2 className="term-kind">{kind}</h2>
              {terms.map((t) => (
                <article key={t.tag_id}>
                  <button
                    onClick={(event) =>
                      browse(from(event.currentTarget), t.tag_id)
                    }
                  >
                    <div>
                      <h3 className="term-name">{t.term}</h3>
                      {t.definition && <p>{t.definition}</p>}
                    </div>
                    <span>{catalog.tagCounts.get(t.tag_id) || 0} images</span>
                    <ChevronRight aria-hidden="true" />
                  </button>
                  <button
                    className="icon-button"
                    aria-label={"Edit " + t.term}
                    onClick={(event) => {
                      setTerm(t);
                      setTermOrigin(from(event.currentTarget));
                      setMerge("");
                    }}
                  >
                    <Ellipsis />
                  </button>
                </article>
              ))}
            </section>
          ))}
          {!visibleGroups.length && (
            <p>
              {vocabQuery
                ? "No matching terms."
                : "Terms appear here after image analysis."}
            </p>
          )}
        </div>
      </main>

      {collection && current && (
        <Modal
          title={current.name}
          size="collection"
          origin={collection.origin}
          close={() => {
            setDrag(0);
            setCollection(undefined);
          }}
          over={drag === current.id}
          {...dropHandlers(current.id)}
        >
          <div className="collection-actions row">
            <button
              className="border"
              onClick={(event) =>
                add(current.id, [], from(event.currentTarget))
              }
            >
              <Plus /> Import images
            </button>
            <button
              className="icon-button"
              aria-label={"Edit " + current.name}
              title="Edit collection"
              onClick={(event) => editCollection(current, event.currentTarget)}
            >
              <Pencil />
            </button>
          </div>
          <div className="collection-pages">
            {(catalog.albums.get(current.id) || []).map((image, index) => (
              <ImagePage
                key={image.image_id}
                image={image}
                position={index + 1}
                open={openImage}
              />
            ))}
          </div>
          {!catalog.albums.get(current.id)?.length && (
            <button
              className="collection-empty"
              onClick={(event) =>
                add(current.id, [], from(event.currentTarget))
              }
            >
              <ImagePlus aria-hidden="true" />
              Drop images here or browse files
            </button>
          )}
        </Modal>
      )}

      {panel && (
        <Modal
          key={panel.kind}
          title={panel.kind === "Browse" ? "Search library" : panel.kind}
          origin={panel.origin}
          size={panel.kind === "Settings" ? "settings" : "collection"}
          close={() => setPanel(undefined)}
        >
          {panel.kind === "Settings" ? (
            <Preferences
              s={s}
              refresh={refresh}
              autoPlay={autoPlay}
              setAutoPlay={setAutoPlay}
            />
          ) : panel.kind === "Trash" ? (
            catalog.trash.length ? (
              <>
                <div className="row trash-toolbar">
                  <button
                    className="border"
                    onClick={() =>
                      edit(
                        catalog.trash.map((image) => image.image_id),
                        "restore",
                      )
                    }
                  >
                    Restore all
                  </button>
                  <button
                    className="danger border"
                    onClick={() =>
                      erase(catalog.trash.map((image) => image.image_id))
                    }
                  >
                    Empty Trash
                  </button>
                </div>
                <div className="grid">
                  {catalog.trash.map((image, index) =>
                    imageTile(image, index, true),
                  )}
                </div>
              </>
            ) : (
              <p className="quiet-empty">
                Trash is empty. Images you move here can be restored.
              </p>
            )
          ) : (
            <>
              <div className="bar row">
                <label className="search grow">
                  <Search aria-hidden="true" />
                  <input
                    type="search"
                    aria-label="Search tags or analysis"
                    placeholder="Search tags or analysis"
                    value={query}
                    onChange={(event) => {
                      search(event.target.value);
                      select([]);
                    }}
                  />
                </label>
                <select
                  aria-label="Filter by collection"
                  value={categoryFilter}
                  onChange={(event) => {
                    filterCategory(+event.target.value);
                    select([]);
                  }}
                >
                  <option value={0}>All collections</option>
                  {cats.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filter by tag"
                  value={tag}
                  onChange={(event) => {
                    filter(event.target.value);
                    select([]);
                  }}
                >
                  <option value="">All tags</option>
                  {tags.map((t) => (
                    <option key={t.tag_id} value={t.tag_id}>
                      {t.term}
                    </option>
                  ))}
                </select>
                <button
                  aria-pressed={colors}
                  onClick={() => showColors(!colors)}
                >
                  Colors
                </button>
                <button onClick={() => sort(!old)}>
                  <ArrowDownUp /> {old ? "Oldest" : "Newest"}
                </button>
                <button
                  aria-pressed={selecting}
                  onClick={() => {
                    mode(!selecting);
                    select([]);
                  }}
                >
                  <CheckSquare /> {selecting ? "Done" : "Select"}
                </button>
              </div>
              {selecting && (
                <div className="row">
                  <p>{selected.length} selected</p>
                  {!!selected.length && destination(selected)}
                </div>
              )}
              {photos.length ? (
                <div className={"grid" + (colors ? " colors" : "")}>
                  {photos.map((image, index) => imageTile(image, index))}
                </div>
              ) : (
                <p className="quiet-empty">No matching images.</p>
              )}
            </>
          )}
        </Modal>
      )}

      {draft && (
        <Importer
          draft={draft}
          append={append}
          remove={(id) =>
            setDraft(
              (previous) =>
                previous && {
                  ...previous,
                  files: previous.files.filter((entry) => entry.id !== id),
                },
            )
          }
          s={s}
          close={() => setDraft(undefined)}
          refresh={refresh}
          createCollection={(element) =>
            editCollection({ id: 0, name: "" }, element)
          }
          collectionDialogOpen={!!cat}
        />
      )}

      {cat && (
        <Modal
          title={cat.id ? "Edit collection" : "New collection"}
          origin={catOrigin}
          close={() => setCat(undefined)}
        >
          <form
            onSubmit={(event) => {
              event.preventDefault();
              if (cat.name.trim())
                change("category", { id: cat.id, name: cat.name.trim() }, () =>
                  setCat(undefined),
                );
            }}
          >
            <label>
              Name
              <input
                required
                autoFocus
                maxLength={60}
                value={cat.name}
                onChange={(event) =>
                  setCat({ ...cat, name: event.target.value })
                }
              />
            </label>
            <div className="row">
              <button
                type="submit"
                className="primary"
                disabled={!cat.name.trim()}
              >
                Save collection
              </button>
              {!!cat.id && (
                <button
                  type="button"
                  className="danger"
                  onClick={() => {
                    if (confirm("Delete this empty collection?"))
                      change("category", { id: cat.id, confirm: true }, () => {
                        setCat(undefined);
                        setCollection(undefined);
                      });
                  }}
                >
                  Delete empty collection
                </button>
              )}
            </div>
          </form>
        </Modal>
      )}

      {term && (
        <Modal
          title="Edit vocabulary"
          origin={termOrigin}
          close={() => setTerm(undefined)}
        >
          <label>
            English name
            <input
              value={term.term}
              onChange={(event) =>
                setTerm({ ...term, term: event.target.value })
              }
            />
          </label>
          <button
            className="primary"
            onClick={() =>
              change(
                "vocabulary",
                { id: term.tag_id, action: "rename", value: term.term },
                () => setTerm(undefined),
              )
            }
          >
            Rename
          </button>
          <label>
            Merge into
            <select
              value={merge}
              onChange={(event) => setMerge(event.target.value)}
            >
              <option value="">Choose term</option>
              {tags
                .filter((t) => t.tag_id !== term.tag_id)
                .map((t) => (
                  <option key={t.tag_id} value={t.tag_id}>
                    {t.term}
                  </option>
                ))}
            </select>
          </label>
          <div className="row">
            {(["Merge", "Delete"] as const).map((text) => {
              const action = text.toLowerCase();
              return (
                <button
                  className={"border" + (text === "Delete" ? " danger" : "")}
                  key={text}
                  disabled={text === "Merge" && !merge}
                  onClick={() => {
                    if (
                      confirm(
                        "This will " +
                          action +
                          " the term across all images. Continue?",
                      )
                    )
                      change(
                        "vocabulary",
                        {
                          id: term.tag_id,
                          action,
                          value: merge,
                          confirm: true,
                        },
                        () => setTerm(undefined),
                      );
                  }}
                >
                  {text}
                </button>
              );
            })}
          </div>
        </Modal>
      )}

      {p && detail && (
        <Modal
          size="wide"
          title="Image details"
          hideTitle
          origin={detail.origin}
          close={() => setDetail(undefined)}
        >
          <div className="detail">
            <div>
              <a
                href={photo(p)}
                target="_blank"
                rel="noreferrer"
                aria-label="Open original image"
              >
                <img className="large" src={photo(p)} alt="" />
              </a>
            </div>
            <div key={p.image_id} className="image-notes">
              <div className="row image-meta">
                <small>
                  {cats.find((c) => c.id === p.category_id)?.name} · {date(p)}
                </small>
              </div>
              {p.source_url && /^https?:\/\//i.test(p.source_url) && (
                <a target="_blank" rel="noreferrer" href={p.source_url}>
                  View source ↗
                </a>
              )}
              <h3>
                Analysis <small>{p.analysis_status}</small>
              </h3>
              <p className="analysis">
                {p.analysis_text ||
                  p.analysis_error ||
                  (!s.ready
                    ? "Enable analysis in Settings to generate notes and tags."
                    : "")}
              </p>
              {!p.trashed &&
                ["failed", "interrupted", "pending"].includes(
                  p.analysis_status,
                ) && (
                  <button
                    className="border"
                    onClick={(event) => {
                      if (s.ready) edit([p.image_id], "analyze");
                      else {
                        const origin = from(event.currentTarget);
                        setDetail(undefined);
                        setPanel({ kind: "Settings", origin });
                      }
                    }}
                  >
                    {!s.ready
                      ? "Analysis settings"
                      : p.analysis_status === "pending"
                        ? "Analyze"
                        : "Retry analysis"}
                  </button>
                )}
              <h3>Vocabulary</h3>
              <div className="row">
                {tags
                  .filter((t) => p.tag_ids.includes(t.tag_id))
                  .map((t) => (
                    <div className="chip" key={t.tag_id}>
                      {tagLink(t)}
                      {!p.trashed && (
                        <button
                          aria-label={"Remove " + t.term}
                          onClick={() =>
                            edit([p.image_id], "tags", {
                              tags: p.tag_ids.filter((id) => id !== t.tag_id),
                            })
                          }
                        >
                          <X />
                        </button>
                      )}
                    </div>
                  ))}
                {!p.trashed && (
                  <select
                    aria-label="Add tag"
                    value=""
                    disabled={tags.every((t) => p.tag_ids.includes(t.tag_id))}
                    onChange={(event) =>
                      edit([p.image_id], "tags", {
                        tags: [...p.tag_ids, event.target.value],
                      })
                    }
                  >
                    <option value="" disabled>
                      Add tag
                    </option>
                    {tags
                      .filter((t) => !p.tag_ids.includes(t.tag_id))
                      .map((t) => (
                        <option key={t.tag_id} value={t.tag_id}>
                          {t.term}
                        </option>
                      ))}
                  </select>
                )}
              </div>
              <h3>Palette</h3>
              <Palette p={p} />
              <details className="image-id">
                <summary>Image ID</summary>
                <code>{p.image_id}</code>
              </details>
              <hr />
              <div className="row">
                {p.trashed ? (
                  <>
                    <button
                      onClick={() =>
                        edit([p.image_id], "restore", {}, () =>
                          setDetail(undefined),
                        )
                      }
                    >
                      Restore
                    </button>
                    <button
                      className="danger"
                      onClick={() =>
                        erase([p.image_id], () => setDetail(undefined))
                      }
                    >
                      Delete permanently
                    </button>
                  </>
                ) : (
                  <>
                    {destination([p.image_id])}
                    <button
                      onClick={() =>
                        edit([p.image_id], "trash", {}, () =>
                          setDetail(undefined),
                        )
                      }
                    >
                      <Trash2 /> Move to trash
                    </button>
                  </>
                )}
              </div>
              <div className="row">
                {[-1, 1].map((offset) => {
                  const index = neighbors.indexOf(p);
                  const next =
                    index < 0 ? undefined : neighbors[index + offset];
                  return (
                    <button
                      key={offset}
                      disabled={!next}
                      onClick={() => next && revealImage(next)}
                    >
                      {offset < 0 ? (
                        <>
                          <ChevronLeft /> Previous
                        </>
                      ) : (
                        <>
                          Next <ChevronRight />
                        </>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
