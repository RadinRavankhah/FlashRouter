import { useCallback, useEffect, useState } from "react";
import { api, ApiError, getAdminToken, setAdminToken } from "../api";
import {
  Badge,
  Button,
  Card,
  Field,
  PageHeader,
  Spinner,
  Toggle,
  formatBytes,
  formatNumber,
  useToast,
} from "../components";
import type { Health } from "../types";

const GIB = 1024 ** 3;

function formatGb(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0";
  const gb = bytes / GIB;
  return String(Number(gb.toFixed(gb < 1 ? 3 : 2)));
}

type StorageTone = "ok" | "warn" | "danger";

function storageTone(usage: number, cap: number): StorageTone {
  if (cap <= 0) return "ok";
  const ratio = usage / cap;
  if (ratio >= 0.9) return "danger";
  if (ratio >= 0.7) return "warn";
  return "ok";
}

export default function Settings() {
  const toast = useToast();
  const [health, setHealth] = useState<Health | null>(null);
  const [tokenSaver, setTokenSaver] = useState(true);
  const [capGb, setCapGb] = useState("10");
  const [savingCap, setSavingCap] = useState(false);
  const [adminToken, setAdminTokenValue] = useState(getAdminToken());
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    const [healthData, settings] = await Promise.all([
      api.get<Health>("/admin/api/health"),
      api.get<{ token_saver: boolean; storage_cap_bytes: number }>("/admin/api/settings"),
    ]);
    setHealth(healthData);
    setTokenSaver(settings.token_saver);
    setCapGb(formatGb(settings.storage_cap_bytes));
  }, []);

  useEffect(() => {
    load()
      .catch(() => toast("Failed to load settings", "error"))
      .finally(() => setLoading(false));
  }, [load, toast]);

  const toggleSaver = async (value: boolean) => {
    setTokenSaver(value);
    try {
      await api.put("/admin/api/settings", { token_saver: value });
      toast(`Token saver ${value ? "enabled" : "disabled"}`);
    } catch (error) {
      setTokenSaver(!value);
      toast(error instanceof ApiError ? error.message : "Update failed", "error");
    }
  };

  const saveToken = () => {
    setAdminToken(adminToken.trim());
    toast(adminToken.trim() ? "Admin token saved locally" : "Admin token cleared");
  };

  const saveCap = async () => {
    const parsed = Number.parseFloat(capGb);
    if (!Number.isFinite(parsed) || parsed < 0) {
      toast("Enter a storage cap in GB (0 = no cap)", "error");
      return;
    }
    setSavingCap(true);
    try {
      const updated = await api.put<{ storage_cap_bytes: number }>("/admin/api/settings", {
        storage_cap_bytes: Math.round(parsed * GIB),
      });
      setCapGb(formatGb(updated.storage_cap_bytes));
      setHealth(await api.get<Health>("/admin/api/health"));
      toast("Storage cap updated");
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "Update failed", "error");
    } finally {
      setSavingCap(false);
    }
  };

  if (loading) return <Spinner label="Loading settings…" />;

  const storage = health
    ? (() => {
        const cap = health.storage_cap_bytes;
        const usage = health.storage_usage_bytes;
        const tone = storageTone(usage, cap);
        const pct = cap > 0 ? Math.min(100, (usage / cap) * 100) : 0;
        return {
          cap,
          usage,
          tone,
          pct,
          pctText:
            pct === 0
              ? "0%"
              : pct < 0.1
                ? "<0.1%"
                : pct >= 10
                  ? `${Math.round(pct)}%`
                  : `${pct.toFixed(1)}%`,
        };
      })()
    : null;

  return (
    <>
      <PageHeader title="Settings" subtitle="Runtime, token saving and connection details." />

      <div className="grid-2">
        <Card>
          <div className="section-head">
            <span className="section-title">Token saver (RTK)</span>
          </div>
          <p className="muted" style={{ marginTop: 0 }}>
            Compresses large tool outputs (git diff, grep, logs) before sending them upstream.
            Fails open and never inflates a payload.
          </p>
          <Toggle
            checked={tokenSaver}
            onChange={toggleSaver}
            label={tokenSaver ? "Enabled" : "Disabled"}
          />
        </Card>

        <Card>
          <div className="section-head">
            <span className="section-title">Admin token</span>
          </div>
          <p className="muted" style={{ marginTop: 0 }}>
            Only needed if you set <code>FLASHROUTER_ADMIN_TOKEN</code> on the server. Stored in
            this browser only.
          </p>
          <Field label="X-Admin-Token">
            <input
              type="password"
              value={adminToken}
              onChange={(event) => setAdminTokenValue(event.target.value)}
              placeholder="optional"
            />
          </Field>
          <Button onClick={saveToken}>Save locally</Button>
        </Card>
      </div>

      {health && storage && (
        <Card className="section">
          <div className="section-head">
            <span className="section-title">Storage & health</span>
          </div>

          <div className="storage-meter">
            <div className="row-between">
              <span className="storage-label">App storage used</span>
              <span className={`storage-figure storage-${storage.tone}`}>
                {formatBytes(storage.usage)} of{" "}
                {storage.cap > 0 ? formatBytes(storage.cap) : "unlimited"}
                {storage.cap > 0 && ` · ${storage.pctText}`}
              </span>
            </div>
            <div
              className={`storage-bar storage-${storage.tone}`}
              role="progressbar"
              aria-label="App storage used"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(storage.pct)}
            >
              <div
                className="storage-bar-fill"
                style={{ width: `${storage.cap > 0 ? Math.max(2, storage.pct) : 0}%` }}
              />
            </div>
            {storage.cap > 0 && storage.tone !== "ok" && (
              <p className={`storage-note storage-${storage.tone}`}>
                {storage.tone === "danger"
                  ? "Storage cap nearly reached — new payload capture will pause at 100%."
                  : "Over 70% of the storage cap is used."}
              </p>
            )}
            <div className="row" style={{ marginTop: 10, alignItems: "flex-start" }}>
              <div className="field" style={{ marginBottom: 0 }}>
                <span className="field-label">Storage cap (GB)</span>
                <input
                  type="number"
                  min="0"
                  step="0.5"
                  value={capGb}
                  onChange={(event) => setCapGb(event.target.value)}
                  style={{ width: 140 }}
                />
              </div>
              <div style={{ paddingTop: 24 }}>
                <Button onClick={saveCap} disabled={savingCap}>
                  {savingCap ? "Saving…" : "Save cap"}
                </Button>
              </div>
            </div>
            <p className="muted" style={{ margin: 0, fontSize: 12 }}>
              Covers the database, payloads, exports and backups. Payload capture pauses at the
              cap; 0 = no cap.
            </p>
          </div>

          <dl className="kv">
            <dt>Version</dt>
            <dd>{health.version}</dd>
            <dt>Database</dt>
            <dd>{health.database}</dd>
            <dt>Database size</dt>
            <dd>{formatBytes(health.database_bytes)}</dd>
            <dt>Free disk</dt>
            <dd>{formatBytes(health.free_bytes)}</dd>
            <dt>Write status</dt>
            <dd>
              <Badge tone={health.storage.status === "ok" ? "success" : "danger"}>
                {health.storage.status}
              </Badge>
              {health.storage.failures > 0 && (
                <span className="muted">
                  {" "}· {formatNumber(health.storage.failures)} failure
                  {health.storage.failures === 1 ? "" : "s"}
                </span>
              )}
            </dd>
            {health.storage.last_error && (
              <>
                <dt>Last storage failure</dt>
                <dd>
                  {health.storage.last_operation ?? "unknown"} ·{" "}
                  {health.storage.last_error_at ?? "unknown"}
                  <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
                    {health.storage.last_error}
                  </div>
                </dd>
              </>
            )}
            <dt>Providers</dt>
            <dd>{formatNumber(health.counts.providers)}</dd>
            <dt>Accounts</dt>
            <dd>{formatNumber(health.counts.accounts)}</dd>
            <dt>Combos</dt>
            <dd>{formatNumber(health.counts.combos)}</dd>
            <dt>API keys</dt>
            <dd>{formatNumber(health.counts.keys)}</dd>
          </dl>
          {health.counts_error && (
            <p className="muted" style={{ marginBottom: 0 }}>
              Counts unavailable: {health.counts_error}
            </p>
          )}
        </Card>
      )}

      <Card className="section">
        <div className="section-head">
          <span className="section-title">Maintenance</span>
        </div>
        <p className="muted" style={{ marginTop: 0 }}>
          Backups and restores are handled by the CLI.
        </p>
        <div className="code-block">{`flashrouter backup
flashrouter restore <file>
flashrouter doctor --probe`}</div>
      </Card>
    </>
  );
}
