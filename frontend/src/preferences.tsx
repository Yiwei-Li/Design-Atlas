import { useEffect, useRef, useState } from "react";
import { ChevronDown, Pause, Play, RefreshCw, Search } from "lucide-react";
import { api, message } from "./api";

type Provider = "OPENAI" | "ANTHROPIC" | "QWEN";

export type AnalysisSettingsState = {
  path: string;
  enabled: boolean;
  ready: boolean;
  active: Provider;
  providers: Record<Provider, { model: string; suffix: string }>;
};

type Model = { id: string; name: string };
type Catalog = {
  models: Model[];
  status: "idle" | "loading" | "loaded";
  error?: string;
};

const emptyCatalog: Catalog = { models: [], status: "idle" };
const providerNames: Record<Provider, string> = {
  OPENAI: "OpenAI",
  ANTHROPIC: "Claude",
  QWEN: "Qwen",
};

function ModelPicker({
  model,
  onSelect,
  catalog,
}: {
  model: string;
  onSelect: (id: string) => void;
  catalog: Catalog;
}) {
  const details = useRef<HTMLDetailsElement>(null);
  const summary = useRef<HTMLElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const text = query.trim().toLowerCase();
  const models = catalog.models.filter(({ name, id }) =>
    (name + " " + id).toLowerCase().includes(text),
  );
  const name =
    catalog.models.find((entry) => entry.id === model)?.name || model;

  function close() {
    if (details.current) details.current.open = false;
    setQuery("");
    summary.current?.focus();
  }

  return (
    <details
      className="model-picker"
      ref={details}
      onToggle={(event) => {
        if (event.currentTarget.open) search.current?.focus();
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape" && details.current?.open) {
          event.preventDefault();
          event.stopPropagation();
          close();
        }
      }}
    >
      <summary
        ref={summary}
        aria-label={"Choose model. Current model: " + (name || "none")}
      >
        <span>{name || "Choose a model"}</span>
        <ChevronDown aria-hidden="true" />
      </summary>
      <div className="model-menu">
        <label className="model-search">
          <Search aria-hidden="true" />
          <input
            type="search"
            ref={search}
            aria-label="Search available models"
            value={query}
            placeholder="Search models"
            onChange={(event) => setQuery(event.target.value)}
          />
        </label>
        {catalog.status === "loading" && <p role="status">Loading models…</p>}
        {catalog.status === "idle" && (
          <p>Use Refresh models to load choices for this key.</p>
        )}
        {catalog.status === "loaded" &&
          (models.length ? (
            <div className="model-options" aria-label="Available models">
              {models.map((entry) => (
                <button
                  type="button"
                  key={entry.id}
                  aria-pressed={entry.id === model}
                  onClick={() => {
                    onSelect(entry.id);
                    close();
                  }}
                >
                  <span>
                    {entry.name}
                    {entry.name !== entry.id && <small>{entry.id}</small>}
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <p>
              {query ? "No matching models." : "This key returned no models."}
            </p>
          ))}
      </div>
    </details>
  );
}

export function Preferences({
  s,
  refresh,
  autoPlay,
  setAutoPlay,
}: {
  s: AnalysisSettingsState;
  refresh: () => Promise<void>;
  autoPlay: boolean;
  setAutoPlay: (enabled: boolean) => void;
}) {
  const [provider, setProvider] = useState(s.active);
  const [model, setModel] = useState(s.providers[s.active].model);
  const [key, setKey] = useState("");
  const [catalog, setCatalog] = useState<Catalog>(emptyCatalog);
  const [status, setStatus] = useState("");
  const [saving, setSaving] = useState(false);
  const listVersion = useRef(0);
  const saved = s.providers[provider].suffix;
  const active = s.providers[s.active];

  async function loadModels(target: Provider, draftKey = "") {
    const version = ++listVersion.current;
    setCatalog({ models: [], status: "loading" });
    try {
      const data: { models: Model[] } = await api("models", {
        provider: target,
        key: draftKey,
      });
      if (version === listVersion.current)
        setCatalog({ models: data.models, status: "loaded" });
    } catch (error) {
      if (version === listVersion.current)
        setCatalog({ ...emptyCatalog, error: message(error) });
    }
  }

  useEffect(() => {
    if (s.providers[provider].suffix) void loadModels(provider);
    return () => {
      ++listVersion.current;
    };
  }, [provider]);

  async function perform(
    route: string,
    body: unknown,
    text: string,
    done?: () => void,
  ) {
    setSaving(true);
    setStatus("Working…");
    try {
      await api(route, body);
      await refresh();
      done?.();
      setStatus(text);
    } catch (error) {
      setStatus(message(error));
    } finally {
      setSaving(false);
    }
  }

  function save(remove = false) {
    if (remove && !confirm("Delete the API key saved on this Mac?")) return;
    void perform(
      "settings",
      {
        provider,
        model,
        key,
        enabled: s.ready && provider === s.active && !remove,
        delete: remove,
      },
      remove ? "Local key deleted." : "Settings saved.",
      () => {
        setKey("");
        if (remove) {
          ++listVersion.current;
          setCatalog(emptyCatalog);
        } else if (key) {
          void loadModels(provider);
        }
      },
    );
  }

  return (
    <div className="preferences">
      <section className="analysis-mode">
        <div>
          <h3>
            {s.ready
              ? "Analysis on"
              : active.suffix
                ? "Analysis paused"
                : "Local storage only"}
          </h3>
          <p>
            {s.ready
              ? "Pending and new images are analyzed by " +
                providerNames[s.active] +
                "."
              : "New imports save locally. Pending images wait for analysis to resume."}
          </p>
        </div>
        {active.suffix && (
          <button
            type="button"
            className="border"
            disabled={saving}
            onClick={() =>
              void perform(
                "analysis-status",
                { enabled: !s.ready },
                s.ready
                  ? "Analysis paused. An active request can finish."
                  : "Analysis resumed.",
              )
            }
          >
            {s.ready ? (
              <Pause aria-hidden="true" />
            ) : (
              <Play aria-hidden="true" />
            )}
            {s.ready ? "Pause analysis" : "Resume analysis"}
          </button>
        )}
      </section>

      <form
        onSubmit={(event) => {
          event.preventDefault();
          save();
        }}
      >
        <fieldset disabled={saving}>
          <div className="provider-fields">
            <label>
              Provider
              <select
                value={provider}
                onChange={(event) => {
                  const next = event.target.value as Provider;
                  ++listVersion.current;
                  setCatalog(emptyCatalog);
                  setProvider(next);
                  setKey("");
                  setStatus("");
                  setModel(s.providers[next].model);
                }}
              >
                {Object.entries(providerNames).map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              API key {saved && <small>{saved}</small>}
              <input
                type="password"
                autoComplete="off"
                value={key}
                placeholder={
                  saved ? "Paste to replace saved key" : "API key is optional"
                }
                onChange={(event) => {
                  ++listVersion.current;
                  setCatalog(emptyCatalog);
                  setKey(event.target.value);
                }}
              />
            </label>
          </div>

          <div className="model-settings">
            <div>
              <h3>Model</h3>
              <ModelPicker
                key={provider}
                model={model}
                catalog={catalog}
                onSelect={setModel}
              />
            </div>
            <button
              type="button"
              className="border"
              disabled={(!saved && !key) || catalog.status === "loading"}
              onClick={() => void loadModels(provider, key)}
            >
              <RefreshCw aria-hidden="true" />
              {catalog.status === "loading"
                ? "Loading models…"
                : "Refresh models"}
            </button>
          </div>
          {catalog.error && <p role="alert">{catalog.error}</p>}
          {catalog.status === "loaded" &&
            model &&
            !catalog.models.some((entry) => entry.id === model) && (
              <p>
                The selected model is absent from the latest list for this key.
              </p>
            )}
          <div className="row settings-actions">
            <button type="submit" className="primary" disabled={!model}>
              Save settings
            </button>
            <button
              type="button"
              className="border"
              disabled={
                !!key ||
                provider !== s.active ||
                active.model !== model ||
                !saved
              }
              onClick={() => void perform("test", {}, "Model accessible.")}
            >
              Test connection
            </button>
            {saved && (
              <button type="button" onClick={() => save(true)}>
                Delete local key
              </button>
            )}
          </div>
        </fieldset>
      </form>
      <output aria-live="polite">{status}</output>

      <hr />
      <h2>Library</h2>
      <label className="row">
        <input
          type="checkbox"
          checked={autoPlay}
          onChange={(event) => setAutoPlay(event.target.checked)}
        />
        Autoplay albums
      </label>

      <hr />
      <h2>Local data</h2>
      <p>
        Library folder <code>{s.path}</code>
      </p>
    </div>
  );
}
