import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Coins,
  Pencil,
  Plus,
  RefreshCw,
  Star,
  Trash2,
} from "lucide-react";
import { api, ApiError } from "../api";
import {
  Button,
  Card,
  EmptyState,
  Field,
  Modal,
  PageHeader,
  Spinner,
  Toggle,
  formatNumber,
  formatRelative,
  useToast,
} from "../components";
import type { ModelEntry, Provider } from "../types";

interface ModelForm {
  provider_id: number;
  model: string;
  display_name: string;
  price_in: string;
  price_out: string;
  price_cache_in: string;
  price_cache_write: string;
  cache_policy: string;
  cache_ttl: string;
}

const EMPTY_FORM: ModelForm = {
  provider_id: 0,
  model: "",
  display_name: "",
  price_in: "0",
  price_out: "0",
  price_cache_in: "",
  price_cache_write: "",
  cache_policy: "auto",
  cache_ttl: "",
};

function price(value: number | null): string {
  if (value === null) return "same as input";
  return `$${value.toFixed(value === 0 ? 0 : 4)}`;
}

type PriceField = "price_in" | "price_out" | "price_cache_in" | "price_cache_write";

interface PriceChange {
  provider_id: number;
  provider: string;
  model_id: number;
  model: string;
  field: PriceField;
  old: number | null;
  new: number;
}

interface ProviderRefresh {
  provider_id: number;
  provider: string;
  fetched: number;
  priced: number;
  matched: number;
  changed: number;
  manual_skipped: number;
  unchanged: number;
  not_in_upstream: number;
  error: string | null;
}

interface PriceRefreshResult {
  apply: boolean;
  applied: number;
  providers: ProviderRefresh[];
  changes: PriceChange[];
}

const PRICE_FIELD_LABELS: Record<PriceField, string> = {
  price_in: "Input",
  price_out: "Output",
  price_cache_in: "Cache read",
  price_cache_write: "Cache write",
};

function formatPriceValue(value: number | null): string {
  if (value === null) return "default";
  return `$${value.toFixed(value === 0 ? 0 : 4)}`;
}

function providerRefreshSummary(item: ProviderRefresh): string {
  if (item.error) return `${item.provider}: ${item.error}`;
  if (item.fetched === 0) return `${item.provider}: no models returned`;
  if (item.priced === 0) return `${item.provider}: no prices in /models`;
  const parts: string[] = [];
  if (item.changed > 0) {
    parts.push(`${item.changed} model${item.changed === 1 ? "" : "s"} to update`);
  }
  if (item.unchanged > 0) parts.push(`${item.unchanged} unchanged`);
  if (item.manual_skipped > 0) parts.push(`${item.manual_skipped} manual kept`);
  if (item.not_in_upstream > 0) parts.push(`${item.not_in_upstream} not in upstream`);
  return `${item.provider}: ${parts.join(" · ") || "nothing to change"}`;
}

function numberOrZero(value: string): number {
  const parsed = Number.parseFloat(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function optionalNumber(value: string): number | null {
  if (!value.trim()) return null;
  const parsed = Number.parseFloat(value);
  return Number.isFinite(parsed) ? parsed : null;
}

const PAGE_SIZE = 25;

export default function Models() {
  const toast = useToast();
  const [models, setModels] = useState<ModelEntry[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<ModelEntry | null>(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<ModelForm>(EMPTY_FORM);
  const [query, setQuery] = useState("");
  const [providerFilter, setProviderFilter] = useState("");
  const [pinnedOnly, setPinnedOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const [refreshOpen, setRefreshOpen] = useState(false);
  const [refreshPreview, setRefreshPreview] = useState<PriceRefreshResult | null>(null);
  const [refreshLoading, setRefreshLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const [includeManual, setIncludeManual] = useState(false);
  const [manualAvailable, setManualAvailable] = useState(0);

  const load = useCallback(async () => {
    try {
      const [modelList, providerList] = await Promise.all([
        api.get<ModelEntry[]>("/admin/api/models"),
        api.get<Provider[]>("/admin/api/providers"),
      ]);
      setModels(modelList);
      setProviders(providerList);
    } catch {
      toast("Failed to load models", "error");
    } finally {
      setLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    void load();
  }, [load]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const rows = models.filter((model) => {
      if (pinnedOnly && !model.pinned) return false;
      if (providerFilter && String(model.provider_id) !== providerFilter) return false;
      if (!needle) return true;
      return (
        model.model.toLowerCase().includes(needle) ||
        (model.display_name ?? "").toLowerCase().includes(needle) ||
        model.provider_name.toLowerCase().includes(needle)
      );
    });
    // Pinned models float to the top in the order they were pinned; everything
    // else keeps the catalog order returned by the API (stable sort).
    return [...rows].sort((a, b) => {
      if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
      if (a.pinned && b.pinned && a.pin_position !== b.pin_position) {
        return a.pin_position - b.pin_position;
      }
      return 0;
    });
  }, [models, pinnedOnly, providerFilter, query]);

  const pinnedCount = useMemo(() => models.filter((model) => model.pinned).length, [models]);

  const lastPriceUpdate = useMemo(() => {
    let latest: string | null = null;
    for (const model of models) {
      if (model.price_updated_at && (!latest || model.price_updated_at > latest)) {
        latest = model.price_updated_at;
      }
    }
    return latest;
  }, [models]);

  useEffect(() => {
    setOffset(0);
  }, [query, providerFilter, pinnedOnly]);

  const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const page = Math.min(Math.floor(offset / PAGE_SIZE) + 1, pages);
  const pageItems = filtered.slice(offset, offset + PAGE_SIZE);

  useEffect(() => {
    if (offset > 0 && offset >= filtered.length) {
      setOffset(Math.max(0, (pages - 1) * PAGE_SIZE));
    }
  }, [offset, filtered.length, pages]);

  const clearFilters = () => {
    setQuery("");
    setProviderFilter("");
    setPinnedOnly(false);
  };

  const openCreate = () => {
    setForm({ ...EMPTY_FORM, provider_id: providers[0]?.id ?? 0 });
    setCreating(true);
  };

  const openEdit = (model: ModelEntry) => {
    setForm({
      provider_id: model.provider_id,
      model: model.model,
      display_name: model.display_name ?? "",
      price_in: String(model.price_in),
      price_out: String(model.price_out),
      price_cache_in: model.price_cache_in === null ? "" : String(model.price_cache_in),
      price_cache_write:
        model.price_cache_write === null ? "" : String(model.price_cache_write),
      cache_policy: model.cache_policy,
      cache_ttl: model.cache_ttl,
    });
    setEditing(model);
  };

  const close = () => {
    setEditing(null);
    setCreating(false);
    setForm(EMPTY_FORM);
  };

  const save = async () => {
    if (!editing && (!form.provider_id || !form.model.trim())) {
      toast("Pick a provider and enter a model id", "error");
      return;
    }
    try {
      if (editing) {
        await api.put(`/admin/api/models/${editing.id}`, {
          price_in: numberOrZero(form.price_in),
          price_out: numberOrZero(form.price_out),
          price_cache_in: optionalNumber(form.price_cache_in),
          price_cache_write: optionalNumber(form.price_cache_write),
          cache_policy: form.cache_policy,
          cache_ttl: form.cache_ttl,
        });
        toast("Pricing updated");
      } else {
        await api.post("/admin/api/models", {
          provider_id: form.provider_id,
          model: form.model.trim(),
          display_name: form.display_name.trim() || null,
          price_in: numberOrZero(form.price_in),
          price_out: numberOrZero(form.price_out),
          price_cache_in: optionalNumber(form.price_cache_in),
          price_cache_write: optionalNumber(form.price_cache_write),
          cache_policy: form.cache_policy,
          cache_ttl: form.cache_ttl,
        });
        toast("Model added");
      }
      close();
      await load();
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "Save failed", "error");
    }
  };

  const remove = async (model: ModelEntry) => {
    if (!window.confirm(`Remove ${model.model} from ${model.provider_name}?`)) return;
    try {
      await api.del(`/admin/api/models/${model.id}`);
      toast("Model removed");
      await load();
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "Delete failed", "error");
    }
  };

  const togglePin = async (model: ModelEntry) => {
    const next = !model.pinned;
    const label = model.display_name || model.model;
    setModels((prev) => {
      const position = next
        ? prev.reduce((max, entry) => Math.max(max, entry.pin_position), 0) + 1
        : 0;
      return prev.map((entry) =>
        entry.id === model.id
          ? { ...entry, pinned: next, pin_position: position }
          : entry,
      );
    });
    try {
      const updated = await api.post<ModelEntry>(`/admin/api/models/${model.id}/pin`, {
        pinned: next,
      });
      setModels((prev) =>
        prev.map((entry) => (entry.id === model.id ? { ...entry, ...updated } : entry)),
      );
      toast(next ? `${label} pinned` : `${label} unpinned`);
    } catch (error) {
      setModels((prev) =>
        prev.map((entry) =>
          entry.id === model.id
            ? { ...entry, pinned: model.pinned, pin_position: model.pin_position }
            : entry,
        ),
      );
      toast(error instanceof ApiError ? error.message : "Pin failed", "error");
    }
  };

  const refreshScope = providerFilter ? [Number(providerFilter)] : undefined;

  const loadRefreshPreview = async (withManual: boolean) => {
    setRefreshLoading(true);
    setRefreshError(null);
    try {
      const result = await api.post<PriceRefreshResult>("/admin/api/prices/refresh", {
        ...(refreshScope ? { provider_ids: refreshScope } : {}),
        include_manual: withManual,
      });
      setRefreshPreview(result);
      if (!withManual) {
        setManualAvailable(
          result.providers.reduce((sum, provider) => sum + provider.manual_skipped, 0),
        );
      }
    } catch (error) {
      setRefreshPreview(null);
      setRefreshError(error instanceof ApiError ? error.message : "Refresh failed");
    } finally {
      setRefreshLoading(false);
    }
  };

  const openRefresh = () => {
    setIncludeManual(false);
    setManualAvailable(0);
    setRefreshPreview(null);
    setRefreshError(null);
    setRefreshOpen(true);
    void loadRefreshPreview(false);
  };

  const closeRefresh = () => {
    if (refreshing) return;
    setRefreshOpen(false);
  };

  const toggleIncludeManual = (value: boolean) => {
    setIncludeManual(value);
    void loadRefreshPreview(value);
  };

  const applyRefresh = async () => {
    setRefreshing(true);
    try {
      const result = await api.post<PriceRefreshResult>("/admin/api/prices/refresh", {
        ...(refreshScope ? { provider_ids: refreshScope } : {}),
        include_manual: includeManual,
        apply: true,
      });
      toast(
        result.applied > 0
          ? `Updated ${result.applied} model${result.applied === 1 ? "" : "s"}`
          : "Prices already up to date",
      );
      setRefreshOpen(false);
      await load();
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "Refresh failed", "error");
    } finally {
      setRefreshing(false);
    }
  };

  if (loading) return <Spinner label="Loading models…" />;

  const dialogOpen = creating || editing !== null;
  const totalChanges = refreshPreview?.changes.length ?? 0;
  const changedModels = (refreshPreview?.providers ?? []).reduce(
    (sum, provider) => sum + provider.changed,
    0,
  );
  const providersWithChanges = (refreshPreview?.providers ?? []).filter(
    (provider) => provider.changed > 0,
  ).length;

  return (
    <>
      <PageHeader
        title="Models"
        subtitle="Per-model pricing drives the estimated cost. Prompt cache controls whether FlashRouter sends cache hints for this model."
        actions={
          <>
            <Button onClick={openRefresh} disabled={providers.length === 0}>
              <RefreshCw size={14} /> Refresh prices
            </Button>
            <Button variant="primary" onClick={openCreate}>
              <Plus size={14} /> Add model
            </Button>
          </>
        }
      />

      <Card className="section">
        <div className="row">
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search models…"
            style={{ maxWidth: 280 }}
          />
          <select
            value={providerFilter}
            onChange={(event) => setProviderFilter(event.target.value)}
            style={{ width: 200 }}
          >
            <option value="">All providers</option>
            {providers.map((provider) => (
              <option key={provider.id} value={provider.id}>
                {provider.name}
              </option>
            ))}
          </select>
          {(query || providerFilter || pinnedOnly) && (
            <Button variant="ghost" onClick={clearFilters}>
              Clear
            </Button>
          )}
          <button
            className={`chip ${pinnedOnly ? "chip-active" : ""}`}
            onClick={() => setPinnedOnly((value) => !value)}
            title="Show pinned models only"
          >
            <Star size={12} fill={pinnedOnly ? "currentColor" : "none"} /> Pinned
          </button>
          <span className="muted">
            {formatNumber(filtered.length)} of {formatNumber(models.length)} models
            {pinnedCount > 0 && ` · ${formatNumber(pinnedCount)} pinned`}
            {lastPriceUpdate && ` · prices updated ${formatRelative(lastPriceUpdate)}`}
          </span>
        </div>
      </Card>

      <div className="section">
        {models.length === 0 ? (
          <EmptyState
            title="No models yet"
            description="Add an account and use Discover in Connections, or add a model manually."
          />
        ) : filtered.length === 0 ? (
          <EmptyState
            title="No matching models"
            description="Try a different search term or provider."
            action={<Button onClick={clearFilters}>Clear filters</Button>}
          />
        ) : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th className="pin-col" aria-label="Pinned" />
                    <th>Provider</th>
                    <th>Model</th>
                    <th>Input / 1M</th>
                    <th>Output / 1M</th>
                    <th>Cached / 1M</th>
                    <th>Cache write / 1M</th>
                    <th>Prompt cache</th>
                    <th>Source</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {pageItems.map((model) => (
                    <tr key={model.id} className={model.pinned ? "pinned-row" : undefined}>
                      <td className="pin-col">
                        <button
                          className={`icon-btn pin-btn ${model.pinned ? "pin-on" : ""}`}
                          onClick={() => togglePin(model)}
                          title={model.pinned ? "Unpin model" : "Pin model"}
                          aria-pressed={model.pinned}
                        >
                          <Star size={14} fill={model.pinned ? "currentColor" : "none"} />
                        </button>
                      </td>
                      <td>{model.provider_name}</td>
                      <td>
                        <span>{model.display_name || model.model}</span>
                        {model.display_name && <span className="muted"> · {model.model}</span>}
                      </td>
                      <td>{price(model.price_in)}</td>
                      <td>{price(model.price_out)}</td>
                      <td className={model.price_cache_in === null ? "muted" : ""}>
                        {price(model.price_cache_in)}
                      </td>
                      <td className={model.price_cache_write === null ? "muted" : ""}>
                        {model.price_cache_write === null
                          ? "2x input"
                          : price(model.price_cache_write)}
                      </td>
                      <td className={model.cache_policy === "off" ? "muted" : ""}>
                        {model.cache_policy}
                        {model.cache_ttl ? ` · ${model.cache_ttl}` : ""}
                      </td>
                      <td className="muted">{model.source}</td>
                      <td>
                        <div className="row" style={{ justifyContent: "flex-end" }}>
                          <Button
                            variant="ghost"
                            onClick={() => openEdit(model)}
                            title="Edit pricing"
                          >
                            <Pencil size={14} />
                          </Button>
                          <Button
                            variant="ghost"
                            onClick={() => remove(model)}
                            title="Remove model"
                          >
                            <Trash2 size={14} />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="row-between" style={{ marginTop: 14 }}>
              <span className="muted">
                Page {page} of {pages} · showing {formatNumber(pageItems.length)} of{" "}
                {formatNumber(filtered.length)}
              </span>
              <div className="row">
                <Button onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))} disabled={offset === 0}>
                  <ChevronLeft size={15} /> Prev
                </Button>
                <Button
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                  disabled={offset + PAGE_SIZE >= filtered.length}
                >
                  Next <ChevronRight size={15} />
                </Button>
              </div>
            </div>
          </>
        )}
      </div>

      {dialogOpen && (
        <Modal
          title={editing ? "Edit model" : "Add model"}
          onClose={close}
          footer={
            <>
              <Button onClick={close}>Cancel</Button>
              <Button variant="primary" onClick={save}>
                <Coins size={14} /> Save
              </Button>
            </>
          }
        >
          <div className="stack">
            {editing ? (
              <p className="muted">
                {editing.provider_name} · {editing.model}
              </p>
            ) : (
              <>
                <Field label="Provider">
                  <select
                    value={form.provider_id}
                    onChange={(event) =>
                      setForm({ ...form, provider_id: Number(event.target.value) })
                    }
                  >
                    {providers.map((provider) => (
                      <option key={provider.id} value={provider.id}>
                        {provider.name}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Model id" hint="Exactly what the provider expects upstream.">
                  <input
                    value={form.model}
                    onChange={(event) => setForm({ ...form, model: event.target.value })}
                    placeholder="e.g. gpt-4o-mini"
                  />
                </Field>
                <Field label="Display name (optional)">
                  <input
                    value={form.display_name}
                    onChange={(event) => setForm({ ...form, display_name: event.target.value })}
                  />
                </Field>
              </>
            )}
            <Field label="Input price (USD per 1M tokens)">
              <input
                type="number"
                min="0"
                step="0.0001"
                value={form.price_in}
                onChange={(event) => setForm({ ...form, price_in: event.target.value })}
              />
            </Field>
            <Field label="Output price (USD per 1M tokens)">
              <input
                type="number"
                min="0"
                step="0.0001"
                value={form.price_out}
                onChange={(event) => setForm({ ...form, price_out: event.target.value })}
              />
            </Field>
            <Field
              label="Cache-read price (USD per 1M tokens)"
              hint="Leave blank to bill cached input at the normal input price."
            >
              <input
                type="number"
                min="0"
                step="0.0001"
                value={form.price_cache_in}
                onChange={(event) => setForm({ ...form, price_cache_in: event.target.value })}
                placeholder="same as input"
              />
            </Field>
            <Field
              label="Cache-write price (USD per 1M tokens)"
              hint="Leave blank to bill cache writes at 2x the input price."
            >
              <input
                type="number"
                min="0"
                step="0.0001"
                value={form.price_cache_write}
                onChange={(event) =>
                  setForm({ ...form, price_cache_write: event.target.value })
                }
                placeholder="2x input"
              />
            </Field>
            <Field
              label="Prompt cache"
              hint="Off guarantees no cache markers, prompt_cache_key, or cache headers reach the provider."
            >
              <select
                value={form.cache_policy}
                onChange={(event) =>
                  setForm({ ...form, cache_policy: event.target.value })
                }
              >
                <option value="auto">Auto — inherit key/provider</option>
                <option value="force">Force — inject cache hints</option>
                <option value="off">Off — disable cache entirely</option>
              </select>
            </Field>
            <Field
              label="Cache TTL"
              hint="Applies to this model. Default is 5 minutes."
            >
              <select
                value={form.cache_ttl}
                onChange={(event) =>
                  setForm({ ...form, cache_ttl: event.target.value })
                }
              >
                <option value="">Default</option>
                <option value="5m">5 minutes</option>
                <option value="1h">1 hour</option>
              </select>
            </Field>
            <p className="muted" style={{ fontSize: 12 }}>
              Cached tokens are already included in the reported input count; FlashRouter bills the
              cached portion at the cache-read price and the remainder at the input price.
            </p>
          </div>
        </Modal>
      )}

      {refreshOpen && (
        <Modal
          title="Refresh prices"
          onClose={closeRefresh}
          wide
          footer={
            <>
              <Button onClick={closeRefresh} disabled={refreshing}>
                Cancel
              </Button>
              <Button
                variant="primary"
                onClick={applyRefresh}
                disabled={refreshing || refreshLoading || totalChanges === 0}
              >
                <RefreshCw size={14} />
                {refreshing
                  ? "Applying…"
                  : totalChanges > 0
                    ? `Apply ${totalChanges} change${totalChanges === 1 ? "" : "s"}`
                    : "Apply"}
              </Button>
            </>
          }
        >
          <div className="stack">
            <p className="muted" style={{ margin: 0 }}>
              Re-reads /models pricing for models already in the catalog. Nothing is added or
              removed. Manual prices stay unless you choose to overwrite them.
            </p>
            {refreshLoading && <Spinner label="Fetching upstream prices…" />}
            {refreshError && (
              <p style={{ margin: 0, color: "var(--danger)" }}>{refreshError}</p>
            )}
            {refreshPreview && !refreshError && (
              <>
                <div className="card" style={{ padding: 12 }}>
                  <strong>
                    {totalChanges === 0
                      ? "Prices are up to date."
                      : `${totalChanges} price change${totalChanges === 1 ? "" : "s"} across ${changedModels} model${changedModels === 1 ? "" : "s"} in ${providersWithChanges} provider${providersWithChanges === 1 ? "" : "s"}.`}
                  </strong>
                  <div className="stack" style={{ marginTop: 8, gap: 4 }}>
                    {refreshPreview.providers.map((provider) => (
                      <p
                        key={provider.provider_id}
                        className="muted"
                        style={{
                          margin: 0,
                          fontSize: 12,
                          color: provider.error ? "var(--danger)" : undefined,
                        }}
                      >
                        {providerRefreshSummary(provider)}
                      </p>
                    ))}
                  </div>
                </div>
                {(manualAvailable > 0 || includeManual) && (
                  <Toggle
                    checked={includeManual}
                    onChange={toggleIncludeManual}
                    label={`Also overwrite ${manualAvailable} manually-set price${manualAvailable === 1 ? "" : "s"}`}
                  />
                )}
                {refreshPreview.changes.length > 0 && (
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Provider</th>
                          <th>Model</th>
                          <th>Field</th>
                          <th>Old</th>
                          <th>New</th>
                        </tr>
                      </thead>
                      <tbody>
                        {refreshPreview.changes.slice(0, 50).map((change) => (
                          <tr key={`${change.model_id}-${change.field}`}>
                            <td>{change.provider}</td>
                            <td>{change.model}</td>
                            <td>{PRICE_FIELD_LABELS[change.field]}</td>
                            <td className="muted">{formatPriceValue(change.old)}</td>
                            <td>{formatPriceValue(change.new)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {refreshPreview.changes.length > 50 && (
                  <p className="muted" style={{ margin: 0, fontSize: 12 }}>
                    Showing the first 50 of {refreshPreview.changes.length} changes; applying
                    updates all of them.
                  </p>
                )}
              </>
            )}
          </div>
        </Modal>
      )}
    </>
  );
}
