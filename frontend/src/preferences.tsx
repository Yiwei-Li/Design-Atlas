import { useEffect, useRef, useState } from "react";
import { ChevronDown, Pause, Play, RefreshCw, Search } from "lucide-react";
import { api, message } from "./api";
import {
  formatRate,
  formatSampleCost,
  modelPrice,
  priceDate,
  priceSources,
  sampleOutputTokens,
  type Provider,
} from "./model-prices";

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
type Estimate = {
  status: "loading" | "done";
  inputTokens?: number;
  error?: string;
};

const emptyCatalog: Catalog = { models: [], status: "idle" };
const providerNames: Record<Provider, string> = {
  OPENAI: "OpenAI",
  ANTHROPIC: "Claude",
};

function ModelPicker({
  provider,
  model,
  onSelect,
  catalog,
}: {
  provider: Provider;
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
            <>
              <small className="model-menu-label">
                {models.length} models · USD / 1M input and output tokens
              </small>
              <div className="model-options" aria-label="Available models">
                {models.map((entry) => {
                  const price = modelPrice(provider, entry.id);
                  return (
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
                      <small>
                        {price
                          ? price.map(formatRate).join(" / ")
                          : "See official pricing"}
                      </small>
                    </button>
                  );
                })}
              </div>
            </>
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
  const [estimate, setEstimate] = useState<Estimate>();
  const [status, setStatus] = useState("");
  const [saving, setSaving] = useState(false);
  const listVersion = useRef(0);
  const estimateVersion = useRef(0);
  const saved = s.providers[provider].suffix;
  const active = s.providers[s.active];
  const price = modelPrice(provider, model);

  function resetEstimate() {
    ++estimateVersion.current;
    setEstimate(undefined);
  }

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
      ++estimateVersion.current;
    };
  }, [provider]);

  async function estimateSample() {
    const version = ++estimateVersion.current;
    setEstimate({ status: "loading" });
    try {
      const data: { input_tokens: number } = await api("models/estimate", {
        provider,
        model,
        key,
      });
      if (version === estimateVersion.current) {
        setEstimate({ status: "done", inputTokens: data.input_tokens });
      }
    } catch (error) {
      if (version === estimateVersion.current)
        setEstimate({ status: "done", error: message(error) });
    }
  }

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
          resetEstimate();
        } else if (key) {
          void loadModels(provider);
        }
      },
    );
  }

  function chooseModel(id: string) {
    resetEstimate();
    setModel(id);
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
                  chooseModel(s.providers[next].model);
                }}
              >
                <option value="OPENAI">OpenAI</option>
                <option value="ANTHROPIC">Claude</option>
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
                  resetEstimate();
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
                provider={provider}
                model={model}
                catalog={catalog}
                onSelect={chooseModel}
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
          <details className="manual-model">
            <summary>Enter a model ID</summary>
            <label>
              Model ID
              <input
                value={model}
                maxLength={240}
                onChange={(event) => chooseModel(event.target.value.trim())}
              />
            </label>
          </details>

          <section className="model-cost">
            {price ? (
              <>
                <p>
                  <strong>{formatRate(price[0])}</strong> input ·{" "}
                  <strong>{formatRate(price[1])}</strong> output{" "}
                  <small>USD / 1M tokens</small>
                </p>
                <div className="row">
                  <button
                    type="button"
                    className="border"
                    disabled={
                      (!key && !saved) || estimate?.status === "loading"
                    }
                    onClick={() => void estimateSample()}
                  >
                    {estimate?.status === "loading"
                      ? "Counting sample tokens…"
                      : "Estimate sample image"}
                  </button>
                  {estimate?.inputTokens && (
                    <output aria-live="polite">
                      {formatSampleCost(price, estimate.inputTokens)} USD /
                      image
                    </output>
                  )}
                </div>
                {estimate?.error && <p role="alert">{estimate.error}</p>}
                <p className="cost-note">
                  {estimate?.inputTokens
                    ? `${estimate.inputTokens.toLocaleString()} input tokens for the sample · ${sampleOutputTokens.join("–")} assumed output tokens. Your vocabulary and response length affect actual cost.`
                    : "The provider counts tokens for a generated 512 × 384 sample. The estimate uses a short analysis response."}
                </p>
              </>
            ) : (
              <p>
                Standard token rates for this model are unavailable in the local
                price table.
              </p>
            )}
            <small>
              Rates checked {priceDate}.{" "}
              <a href={priceSources[provider]} target="_blank" rel="noreferrer">
                Official pricing ↗
              </a>
            </small>
          </section>

          <div className="row">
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
      <div className="row">
        <a className="border" href="/api/export" download>
          Export metadata (JSON)
        </a>
      </div>
    </div>
  );
}
