import { useEffect, useState, useRef, ReactNode, DragEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  LibraryBig,
  BookOpen,
  SwatchBook,
  Heart,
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
} from "lucide-react";
import "./style.css";

type Cat = { id: number; name: string };
type Tag = {
  tag_id: string;
  term: string;
  chinese: string;
  definition: string;
  kind: string;
  aliases: string[];
};
type Photo = {
  image_id: string;
  upload_id: string;
  upload_order: number;
  category_id: number;
  original_filename: string;
  imported_at: string;
  source_url: string;
  title: string;
  favorite: number;
  deleted_at: string;
  analysis_text: string;
  analysis_status: string;
  analysis_error: string;
  palette: string[];
  tag_ids: string[];
};
type State = {
  opened: boolean;
  path: string;
  issue: string;
  warning: string;
  enabled: boolean;
  ready: boolean;
  active: string;
  providers: Record<string, { model: string; suffix: string }>;
  categories: Cat[];
  images: Photo[];
  vocabulary: Tag[];
};
type Result = { id?: string; error?: string };
const nav = {
  Library: LibraryBig,
  Vocabulary: BookOpen,
  Colors: SwatchBook,
  Favorites: Heart,
  Trash: Trash2,
  Settings,
};
type Page = keyof typeof nav;
const photo = (p: Photo) => "/api/image/" + p.image_id;
const label = (p: Photo) => p.title || p.original_filename;
const date = (p: Photo) =>
  new Date(p.imported_at).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
const message = (e: unknown) =>
  e instanceof Error ? e.message : "Please try again.";
async function api(route: string, body?: unknown) {
  const form = body instanceof FormData;
  const response = await fetch(
    "/api/" + route,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: form
            ? { "X-Atlas": "1" }
            : { "Content-Type": "application/json", "X-Atlas": "1" },
          body: form ? body : JSON.stringify(body),
        },
  );
  const result = await response.json();
  if (!response.ok) throw Error(result.detail || "Request failed.");
  return result;
}

function Modal({
  title,
  close,
  children,
  wide = false,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog
      ref={ref}
      className={wide ? "wide" : ""}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <section>
        <header>
          <h2>{title}</h2>
          <button aria-label="Close" onClick={close}>
            <X />
          </button>
        </header>
        {children}
      </section>
    </dialog>
  );
}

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
          <p>
            Your originals, database and catalogs stay together in this project.
          </p>
          {s.issue && <p role="alert">{s.issue}</p>}
          <Location s={s} opened={opened} />
        </section>
      </article>
    </div>
  );
}

function Preferences({
  s,
  refresh,
}: {
  s: State;
  refresh: () => Promise<void>;
}) {
  const [provider, select] = useState(s.active),
    [model, setModel] = useState(s.providers[s.active].model),
    [key, setKey] = useState(""),
    [enabled, enable] = useState(s.enabled),
    [status, setStatus] = useState("");
  const saved = s.providers[provider].suffix;
  async function perform(route: string, body: unknown, text: string) {
    setStatus("Working…");
    try {
      await api(route, body);
      setKey("");
      await refresh();
      setStatus(text);
    } catch (e) {
      setStatus(message(e));
    }
  }
  function save(remove = false) {
    if (
      remove &&
      !confirm(
        "Delete this local key? This does not revoke it at the provider.",
      )
    )
      return;
    perform(
      "settings",
      { provider, model, key, enabled, delete: remove },
      remove ? "Local key deleted." : "Settings saved.",
    );
  }
  return (
    <div className="preferences">
      <h2>Image analysis</h2>
      <p>
        When enabled, all pending and future images (resized copies), their
        categories, palettes and your complete vocabulary go to the selected
        provider. API charges are separate from chat subscriptions. An active
        request can finish after disabling.
      </p>
      <div className="row">
        <label>
          Provider
          <select
            value={provider}
            onChange={(e) => {
              select(e.target.value);
              enable(e.target.value === s.active && s.enabled);
              setModel(s.providers[e.target.value].model);
              setKey("");
              setStatus("");
            }}
          >
            <option value="OPENAI">OpenAI</option>
            <option value="ANTHROPIC">Claude</option>
          </select>
        </label>
        <label className="grow">
          Vision model
          <input value={model} onChange={(e) => setModel(e.target.value)} />
        </label>
      </div>
      <label>
        API key {saved || "· None saved"}
        <input
          type="password"
          autoComplete="off"
          placeholder={saved ? "Paste to replace saved key" : "Paste API key"}
          value={key}
          onChange={(e) => setKey(e.target.value)}
        />
      </label>
      <label className="row">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(e) => enable(e.target.checked)}
        />{" "}
        Enable automatic analysis
      </label>
      <div className="row">
        <button className="primary" onClick={() => save()}>
          Save settings
        </button>
        <button
          className="border"
          disabled={
            !!key ||
            provider !== s.active ||
            s.providers[provider].model !== model ||
            !saved
          }
          onClick={() =>
            perform("test", {}, "Model accessible. No image was sent.")
          }
        >
          Test connection
        </button>
        {saved && <button onClick={() => save(true)}>Delete local key</button>}
      </div>
      <p>
        Save to activate a provider before testing its model access. Deleting a
        key here doesn’t revoke it with the provider.
      </p>
      <output>{status}</output>
      <hr />
      <h2>Local data</h2>
      <p>
        Library folder <code>{s.path}</code>
      </p>
      <hr />
      <div className="row">
        <a className="border" href="/api/export" download>
          Export metadata (JSON)
        </a>
        <button
          className="border"
          onClick={() =>
            perform(
              "rebuild",
              {},
              "Rebuild finished. Check for any catalog warnings.",
            )
          }
        >
          Rebuild catalogs
        </button>
      </div>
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
  files,
  set,
  s,
  initial,
  close,
  refresh,
}: {
  files: File[];
  set: (f: File[]) => void;
  s: State;
  initial: number;
  close: () => void;
  refresh: () => Promise<void>;
}) {
  const [category, choose] = useState(initial),
    [source, url] = useState(""),
    [separate, split] = useState(false),
    [progress, show] = useState(""),
    [err, error] = useState("");
  async function upload() {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    form.append("category", String(category));
    form.append("source", source);
    form.append("separate", String(separate));
    show("Uploading…");
    error("");
    try {
      const results = await new Promise<Result[]>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/import");
        xhr.setRequestHeader("X-Atlas", "1");
        xhr.responseType = "json";
        xhr.upload.onprogress = (e) => {
          if (e.lengthComputable)
            show(
              e.loaded === e.total
                ? "Saving originals…"
                : Math.floor((100 * e.loaded) / e.total) + "%",
            );
        };
        xhr.onload = () =>
          xhr.status === 200
            ? resolve(xhr.response)
            : reject(Error(xhr.response?.detail || "Import failed."));
        xhr.onerror = () =>
          reject(Error("Connection lost. Check the library before retrying."));
        xhr.send(form);
      });
      const failed = files.filter((_, i) => results[i].error);
      if (failed.length) {
        error(
          files.length -
            failed.length +
            " saved. " +
            results
              .map((r, i) => (r.error ? files[i].name + " — " + r.error : ""))
              .filter(Boolean)
              .join(" · "),
        );
        set(failed);
      } else close();
      await refresh();
    } catch (e) {
      error(message(e));
    } finally {
      show("");
    }
  }
  return (
    <Modal
      title="Import images"
      close={() => {
        if (!progress) close();
      }}
    >
      <fieldset disabled={!!progress}>
        <label className="drop">
          <ImagePlus />
          Drop files, click to browse or paste with ⌘V
          <input
            type="file"
            multiple
            accept="image/jpeg,image/png,image/webp"
            onChange={(e) => {
              set([...files, ...Array.from(e.target.files || [])]);
              e.target.value = "";
            }}
          />
        </label>
        <div className="previews">
          {files.map((f, i) => (
            <button
              key={i}
              title={"Remove " + f.name}
              onClick={() => set(files.filter((_, j) => j !== i))}
            >
              <Preview file={f} />
              <X />
            </button>
          ))}
        </div>
        <label>
          Category
          <select value={category} onChange={(e) => choose(+e.target.value)}>
            <option value={0}>Choose category</option>
            {s.categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        {files.length > 1 && (
          <div className="row">
            {["One set", "Separate images"].map((t, i) => (
              <label key={t} className="row">
                <input
                  type="radio"
                  checked={separate === !!i}
                  onChange={() => split(!!i)}
                />
                {t}
              </label>
            ))}
          </div>
        )}
        <label>
          Source URL (optional)
          <input
            type="url"
            value={source}
            onChange={(e) => url(e.target.value)}
            placeholder="https://"
          />
        </label>
        <p>
          {s.ready
            ? "Automatic analysis via " + s.active
            : "Analysis pending until enabled with a key in Settings."}
        </p>
        {err && <p role="alert">{err}</p>}
        <button
          className="primary"
          disabled={!files.length || !category}
          onClick={upload}
        >
          <Upload />
          {progress ||
            "Import " +
              (files.length || "") +
              (files.length === 1 ? " image" : " images")}
        </button>
      </fieldset>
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
    [page, pageSet] = useState<Page>("Library"),
    [category, choose] = useState(0),
    [query, search] = useState(""),
    [tag, filter] = useState(""),
    [old, sort] = useState(false),
    [fav, favorite] = useState(false);
  const [files, setFiles] = useState<File[] | null>(null),
    [detail, view] = useState(""),
    [selected, select] = useState<string[]>([]),
    [selecting, mode] = useState(false),
    [cat, setCat] = useState<Cat>(),
    [term, setTerm] = useState<Tag>(),
    [merge, target] = useState(""),
    [drag, hover] = useState(0);
  const seq = useRef(0);
  async function refresh() {
    const n = ++seq.current;
    try {
      const data = await api("state");
      if (seq.current === n) state(data);
    } catch (e) {
      error(message(e));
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
      !s.images.some(
        (p) =>
          !p.deleted_at &&
          (p.analysis_status === "processing" ||
            (s.ready && p.analysis_status === "pending")),
      )
    )
      return;
    const id = setInterval(refresh, 2000);
    return () => clearInterval(id);
  }, [s]);
  function go(p: Page, c = 0, t = "") {
    pageSet(p);
    choose(c);
    search("");
    filter(t);
    favorite(false);
    view("");
    select([]);
    mode(false);
    setFiles(null);
    setTerm(undefined);
    setCat(undefined);
    error("");
  }
  async function opened() {
    go("Library");
    await refresh();
  }
  async function change(route: string, data: unknown, done?: () => void) {
    try {
      await api(route, data);
      done?.();
      await refresh();
      return true;
    } catch (e) {
      alert(message(e));
      return false;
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
  function add(f: File[]) {
    if (!f.length) {
      alert(
        "Save the image and drop its file, or paste the image itself. Remote URLs are not fetched.",
      );
      return;
    }
    setFiles((prev) => [...(prev || []), ...f]);
  }
  useEffect(() => {
    function paste(e: ClipboardEvent) {
      if (
        !s?.opened ||
        e.target instanceof HTMLInputElement ||
        detail ||
        term ||
        cat ||
        document.querySelector("fieldset:disabled")
      )
        return;
      const f = Array.from(e.clipboardData?.files || []);
      if (f.length) {
        e.preventDefault();
        add(f);
      } else if (e.clipboardData?.getData("text").startsWith("http")) add([]);
    }
    function drop(e: globalThis.DragEvent) {
      e.preventDefault();
      if (
        !s?.opened ||
        detail ||
        term ||
        cat ||
        document.querySelector("fieldset:disabled") ||
        e.dataTransfer?.types.includes("application/x-atlas")
      )
        return;
      add(Array.from(e.dataTransfer?.files || []));
    }
    const prevent = (e: Event) => e.preventDefault();
    window.addEventListener("dragover", prevent);
    window.addEventListener("drop", drop);
    window.addEventListener("paste", paste);
    return () => {
      window.removeEventListener("dragover", prevent);
      window.removeEventListener("drop", drop);
      window.removeEventListener("paste", paste);
    };
  }, [s, detail, term, cat]);
  if (!s)
    return (
      <main>
        {err || "Opening Design Atlas…"}
        {err && <button onClick={refresh}>Retry</button>}
      </main>
    );
  if (!s.opened) return <Welcome s={s} opened={opened} />;
  const active = s.images.filter((p) => !p.deleted_at),
    trash = s.images.filter((p) => p.deleted_at);
  const cats = s.categories,
    tags = s.vocabulary;
  const current = cats.find((c) => c.id === category);
  const p = s.images.find((i) => i.image_id === detail);
  const group = p
    ? active
        .filter((i) => i.upload_id === p.upload_id)
        .sort((a, b) => a.upload_order - b.upload_order)
    : [];
  const common = tags.filter((t) =>
    group.every((i) => i.tag_ids.includes(t.tag_id)),
  );
  const matches = (t: Tag) =>
    [t.term, t.chinese, ...t.aliases]
      .join(" ")
      .toLowerCase()
      .includes(query.trim().toLowerCase());
  const photos = (page === "Trash" ? trash : active).filter(
    (i) =>
      (!category || category === i.category_id) &&
      (!(page === "Favorites" || fav) || i.favorite) &&
      (!tag || i.tag_ids.includes(tag)) &&
      ([i.title, i.original_filename, i.analysis_text]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()) ||
        tags.some((t) => i.tag_ids.includes(t.tag_id) && matches(t))),
  );
  if (old) photos.reverse();
  const gallery = !["Vocabulary", "Settings"].includes(page);
  function toggle(id: string) {
    select(
      selected.includes(id)
        ? selected.filter((k) => k !== id)
        : [...selected, id],
    );
  }
  function destination(ids: string[]) {
    return (
      <select
        aria-label="Move to category"
        value=""
        onChange={(e) => move(ids, +e.target.value)}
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
  function heart(i: Photo) {
    return (
      <button
        className={"heart " + (i.favorite ? "liked" : "")}
        aria-label={i.favorite ? "Unfavorite" : "Favorite"}
        onClick={() => edit([i.image_id], "favorite")}
      >
        <Heart fill={i.favorite ? "currentColor" : "none"} />
      </button>
    );
  }
  function link(t: Tag) {
    return (
      <button key={t.tag_id} onClick={() => go("Library", 0, t.tag_id)}>
        {t.term}
      </button>
    );
  }
  function navItem(n: Page) {
    const Icon = nav[n];
    return (
      <button
        key={n}
        className={page === n && !category ? "active" : ""}
        onClick={() => go(n)}
      >
        <Icon />
        {n}
        {n === "Library" && <span>{active.length}</span>}
      </button>
    );
  }
  function dropOn(e: DragEvent, id: number) {
    hover(0);
    const data = e.dataTransfer.getData("application/x-atlas");
    if (data) {
      e.preventDefault();
      e.stopPropagation();
      move(data.split(","), id);
    } else {
      e.stopPropagation();
      e.preventDefault();
      go("Library", id);
      add(Array.from(e.dataTransfer.files));
    }
  }
  return (
    <div className="shell">
      <aside>
        <Brand />
        <nav>
          {(["Library", "Vocabulary", "Colors", "Favorites"] as Page[]).map(
            navItem,
          )}
        </nav>
        <header>
          <small>Categories</small>
          <button
            aria-label="Create category"
            onClick={() => setCat({ id: 0, name: "" })}
          >
            <Plus />
          </button>
        </header>
        <div className="cats">
          {cats.map((c) => (
            <div
              key={c.id}
              onDragOver={(e) => {
                e.preventDefault();
                hover(c.id);
              }}
              onDragLeave={() => hover(0)}
              onDrop={(e) => dropOn(e, c.id)}
              className={
                drag === c.id ? "over" : c.id === category ? "active" : ""
              }
            >
              <button onClick={() => go("Library", c.id)}>
                {c.name}
                <span>
                  {active.filter((i) => i.category_id === c.id).length}
                </span>
              </button>
              <button aria-label={"Edit " + c.name} onClick={() => setCat(c)}>
                <Ellipsis />
              </button>
            </div>
          ))}
        </div>
        <nav className="bottom">
          {navItem("Trash")}
          {navItem("Settings")}
        </nav>
      </aside>
      <main>
        <header>
          <h1>{current?.name || page}</h1>
          <button
            className="primary"
            onClick={() =>
              cats.length ? setFiles([]) : setCat({ id: 0, name: "" })
            }
          >
            <Plus />
            {cats.length ? "Import images" : "Create category"}
          </button>
        </header>
        {(err || s.warning) && (
          <p role="alert">
            {err || s.warning}
            <button onClick={opened}>Refresh</button>
          </p>
        )}
        {page === "Settings" ? (
          <Preferences s={s} refresh={refresh} />
        ) : (
          <>
            <div className="bar row">
              <label className="search grow">
                <Search />
                <input
                  type="search"
                  placeholder={
                    gallery
                      ? "Search titles, tags or analysis"
                      : "Search vocabulary"
                  }
                  value={query}
                  onChange={(e) => {
                    search(e.target.value);
                    select([]);
                  }}
                />
              </label>
              {gallery && (
                <>
                  {page === "Colors" && (
                    <select
                      aria-label="Category"
                      value={category}
                      onChange={(e) => choose(+e.target.value)}
                    >
                      <option value={0}>All categories</option>
                      {cats.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                  )}
                  <select
                    aria-label="Filter by tag"
                    value={tag}
                    onChange={(e) => {
                      filter(e.target.value);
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
                  {["Library", "Colors"].includes(page) && (
                    <button
                      aria-pressed={fav}
                      title="Favorites only"
                      onClick={() => {
                        favorite(!fav);
                        select([]);
                      }}
                    >
                      <Heart fill={fav ? "currentColor" : "none"} />
                    </button>
                  )}
                  <button onClick={() => sort(!old)}>
                    <ArrowDownUp />
                    {old ? "Oldest" : "Newest"}
                  </button>
                  {page === "Library" && (
                    <button
                      aria-pressed={selecting}
                      onClick={() => {
                        mode(!selecting);
                        select([]);
                      }}
                    >
                      <CheckSquare />
                      {selecting ? "Done" : "Select"}
                    </button>
                  )}
                </>
              )}
            </div>
            {selecting && (
              <div className="row">
                <p>{selected.length} selected</p>
                {selected.length > 0 && destination(selected)}
              </div>
            )}
            {!gallery ? (
              <div className="terms">
                {tags.filter(matches).map((t) => (
                  <article key={t.tag_id}>
                    <button onClick={() => go("Library", 0, t.tag_id)}>
                      <div>
                        <h2>
                          {t.term} <em>{t.chinese}</em>
                        </h2>
                        <p>{t.definition}</p>
                        <small>{t.kind}</small>
                      </div>
                      <span>
                        {
                          active.filter((i) => i.tag_ids.includes(t.tag_id))
                            .length
                        }{" "}
                        images
                      </span>
                      <ChevronRight />
                    </button>
                    <button
                      aria-label={"Edit " + t.term}
                      onClick={() => {
                        setTerm(t);
                        target("");
                      }}
                    >
                      <Ellipsis />
                    </button>
                  </article>
                ))}
                {!tags.some(matches) && (
                  <p>
                    {query
                      ? "No matching terms."
                      : "Terms appear here after image analysis."}
                  </p>
                )}
              </div>
            ) : !photos.length ? (
              <div className="empty">
                {page === "Library" && !tag && !query && !fav ? (
                  <button
                    onClick={() =>
                      cats.length ? setFiles([]) : setCat({ id: 0, name: "" })
                    }
                  >
                    <ImagePlus />
                    <h2>
                      {cats.length ? "Drop images here" : "Create a category"}
                    </h2>
                    <p>
                      {cats.length
                        ? "Click to browse or paste with ⌘V"
                        : "Choose where to save your first image."}
                    </p>
                    <small>JPEG · PNG · WebP</small>
                  </button>
                ) : (
                  <p>No matching images</p>
                )}
              </div>
            ) : (
              <div className={"grid " + (page === "Colors" ? "colors" : "")}>
                {photos.map((i) => (
                  <article key={i.image_id}>
                    <button
                      className={
                        "tile " +
                        (selected.includes(i.image_id) ? "chosen" : "")
                      }
                      draggable
                      onDragStart={(e) => {
                        e.dataTransfer.setData(
                          "application/x-atlas",
                          selected.includes(i.image_id)
                            ? selected.join(",")
                            : i.image_id,
                        );
                        e.dataTransfer.effectAllowed = "move";
                      }}
                      onDragEnd={() => hover(0)}
                      onClick={() =>
                        selecting ? toggle(i.image_id) : view(i.image_id)
                      }
                    >
                      <img
                        loading="lazy"
                        draggable={false}
                        src={photo(i)}
                        alt={label(i)}
                      />
                      {selecting && (
                        <b>{selected.includes(i.image_id) && <Check />}</b>
                      )}
                    </button>
                    <header>
                      <button
                        className="caption"
                        onClick={() =>
                          selecting ? toggle(i.image_id) : view(i.image_id)
                        }
                      >
                        {label(i)}
                      </button>
                      {!i.deleted_at && heart(i)}
                    </header>
                    {page === "Colors" ? (
                      <Palette p={i} />
                    ) : (
                      <small>
                        {date(i)}
                        {i.analysis_status !== "completed"
                          ? " · " + i.analysis_status
                          : ""}
                      </small>
                    )}
                  </article>
                ))}
              </div>
            )}
          </>
        )}
      </main>
      {files && (
        <Importer
          files={files}
          set={setFiles}
          initial={category}
          s={s}
          close={() => setFiles(null)}
          refresh={refresh}
        />
      )}
      {cat && (
        <Modal
          title={cat.id ? "Edit category" : "New category"}
          close={() => setCat(undefined)}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (cat.name.trim())
                change("category", { id: cat.id, name: cat.name }, () =>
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
                onChange={(e) => setCat({ ...cat, name: e.target.value })}
              />
            </label>
            <div className="row">
              <button className="primary" disabled={!cat.name.trim()}>
                Save category
              </button>
              {!!cat.id && (
                <button
                  type="button"
                  onClick={() => {
                    if (confirm("Delete this empty category?"))
                      change("category", { id: cat.id, confirm: true }, () =>
                        go("Library"),
                      );
                  }}
                >
                  Delete empty category
                </button>
              )}
            </div>
          </form>
        </Modal>
      )}
      {term && (
        <Modal title="Edit vocabulary" close={() => setTerm(undefined)}>
          <label>
            English name
            <input
              value={term.term}
              onChange={(e) => setTerm({ ...term, term: e.target.value })}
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
            <select value={merge} onChange={(e) => target(e.target.value)}>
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
            {["merge", "delete"].map((action) => (
              <button
                className="border"
                key={action}
                disabled={action === "merge" && !merge}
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
                      { id: term.tag_id, action, value: merge, confirm: true },
                      () => setTerm(undefined),
                    );
                }}
              >
                {action}
              </button>
            ))}
          </div>
        </Modal>
      )}
      {p && (
        <Modal wide title={label(p)} close={() => view("")}>
          <div className="detail">
            <div>
              <a href={photo(p)} target="_blank" rel="noreferrer">
                <img className="large" src={photo(p)} alt={label(p)} />
              </a>
              {group.length > 1 && (
                <>
                  <h3>
                    Set · {label(group[0])} · {group.length} images
                  </h3>
                  <div className="previews">
                    {group.map((i) => (
                      <button
                        key={i.image_id}
                        className={i === p ? "chosen" : ""}
                        onClick={() => view(i.image_id)}
                      >
                        <img src={photo(i)} alt={label(i)} />
                      </button>
                    ))}
                  </div>
                  {common.length > 0 && (
                    <div className="row">Shared {common.map(link)}</div>
                  )}
                </>
              )}
            </div>
            <div key={p.image_id}>
              <div className="row">
                <small>
                  {cats.find((c) => c.id === p.category_id)?.name} · {date(p)}
                </small>
                {heart(p)}
              </div>
              {p.source_url && /^https?:\/\//i.test(p.source_url) && (
                <a target="_blank" rel="noreferrer" href={p.source_url}>
                  View source ↗
                </a>
              )}
              <h3>Analysis · {p.analysis_status}</h3>
              <p className="analysis">
                {p.analysis_text ||
                  p.analysis_error ||
                  (!s.ready
                    ? "Set a key and enable analysis in Settings."
                    : "")}
              </p>
              {!p.deleted_at &&
                ["failed", "interrupted", "pending"].includes(
                  p.analysis_status,
                ) && (
                  <button
                    className="border"
                    onClick={() =>
                      s.ready ? edit([detail], "analyze") : go("Settings")
                    }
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
                      {link(t)}
                      <button
                        aria-label={"Remove " + t.term}
                        onClick={() =>
                          edit([detail], "tags", {
                            tags: p.tag_ids.filter((k) => k !== t.tag_id),
                          })
                        }
                      >
                        <X />
                      </button>
                    </div>
                  ))}
                <select
                  aria-label="Add tag"
                  value=""
                  onChange={(e) =>
                    edit([detail], "tags", {
                      tags: [...p.tag_ids, e.target.value],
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
              </div>
              <h3>Palette</h3>
              <Palette p={p} />
              <hr />
              <div className="row">
                {destination([detail])}
                {p.deleted_at ? (
                  <>
                    <button
                      onClick={() =>
                        edit([detail], "restore", {}, () => view(""))
                      }
                    >
                      Restore
                    </button>
                    <button
                      onClick={() => {
                        if (
                          confirm(
                            "Permanently delete this original and record?",
                          )
                        )
                          edit([detail], "erase", { confirm: true }, () =>
                            view(""),
                          );
                      }}
                    >
                      Delete permanently
                    </button>
                  </>
                ) : (
                  <button
                    onClick={() => edit([detail], "trash", {}, () => view(""))}
                  >
                    <Trash2 />
                    Move to trash
                  </button>
                )}
              </div>
              <div className="row">
                {[-1, 1].map((d) => {
                  const next = photos[photos.indexOf(p) + d];
                  return (
                    <button
                      key={d}
                      disabled={!next || !photos.includes(p)}
                      onClick={() => view(next.image_id)}
                    >
                      {d < 0 ? (
                        <>
                          <ChevronLeft />
                          Previous
                        </>
                      ) : (
                        <>
                          Next
                          <ChevronRight />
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
