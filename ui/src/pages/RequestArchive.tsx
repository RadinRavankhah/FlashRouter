import { useState } from "react";
import { Archive, Download, Trash2 } from "lucide-react";
import { api } from "../api";
import {
  Button,
  Field,
  Modal,
  Toggle,
  formatNumber,
  useToast,
} from "../components";
import type {
  DeleteRequestsResult,
  PurgePreview,
  PurgeResult,
} from "../types";

export type RequestFilters = Record<string, string | number>;

const DELETE_CHUNK_SIZE = 500;

class DeleteChunksError extends Error {
  result: DeleteRequestsResult;

  constructor(result: DeleteRequestsResult, cause: unknown) {
    super(cause instanceof Error ? cause.message : "Delete failed");
    this.name = "DeleteChunksError";
    this.result = result;
  }
}

async function deleteInChunks(
  requestIds: string[],
  onProgress: (done: number, total: number) => void,
): Promise<DeleteRequestsResult> {
  const result: DeleteRequestsResult = { requested: 0, deleted: 0, skipped: [] };
  for (let start = 0; start < requestIds.length; start += DELETE_CHUNK_SIZE) {
    const chunk = requestIds.slice(start, start + DELETE_CHUNK_SIZE);
    try {
      const part = await api.post<DeleteRequestsResult>(
        "/admin/api/requests/delete",
        { request_ids: chunk },
      );
      result.requested += part.requested;
      result.deleted += part.deleted;
      result.skipped.push(...part.skipped);
    } catch (error) {
      throw new DeleteChunksError(result, error);
    }
    onProgress(Math.min(start + chunk.length, requestIds.length), requestIds.length);
  }
  return result;
}

function defaultCutoff(): string {
  return new Date(Date.now() - 30 * 24 * 3600_000).toISOString().slice(0, 10);
}

function todayUtc(): string {
  return new Date().toISOString().slice(0, 10);
}

const CUTOFF_PRESETS = [
  { label: "Last 7 days", days: 7 },
  { label: "Last 30 days", days: 30 },
  { label: "Everything up to now", days: 0 },
];

function cutoffForDays(days: number): string {
  if (days === 0) return todayUtc();
  return new Date(Date.now() - days * 24 * 3600_000).toISOString().slice(0, 10);
}

function queryString(
  filters: RequestFilters,
  extra: Record<string, string | number | boolean>,
): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== "" && value !== undefined && value !== null) {
      params.set(key, String(value));
    }
  }
  for (const [key, value] of Object.entries(extra)) {
    params.set(key, String(value));
  }
  return params.toString();
}

function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function FilterNote({ filters }: { filters: RequestFilters }) {
  const entries = Object.entries(filters);
  if (entries.length === 0) {
    return <p className="muted">No filters — every stored request is in scope.</p>;
  }
  return (
    <p className="muted">
      Active filters: {entries.map(([key, value]) => `${key}=${value}`).join(", ")}
    </p>
  );
}

export function ExportDialog({
  onClose,
  filters,
  total,
}: {
  onClose: () => void;
  filters: RequestFilters;
  total: number;
}) {
  const toast = useToast();
  const [includePayloads, setIncludePayloads] = useState(true);
  const [busy, setBusy] = useState<"jsonl" | "csv" | null>(null);

  const run = async (format: "jsonl" | "csv") => {
    setBusy(format);
    try {
      const query = queryString(filters, {
        format,
        include_payloads: includePayloads,
      });
      const blob = await api.download(`/admin/api/requests/export?${query}`);
      saveBlob(blob, `requests-export.${format}`);
      toast(`${format.toUpperCase()} export downloaded`, "ok");
    } catch (error) {
      toast((error as Error).message || "Export failed", "error");
    } finally {
      setBusy(null);
    }
  };

  const disabled = busy !== null || total === 0;

  return (
    <Modal
      title="Export requests"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose} disabled={busy !== null}>
            Done
          </Button>
          <Button onClick={() => run("csv")} disabled={disabled}>
            <Download size={15} /> {busy === "csv" ? "Downloading…" : "Download CSV"}
          </Button>
          <Button variant="primary" onClick={() => run("jsonl")} disabled={disabled}>
            <Download size={15} /> {busy === "jsonl" ? "Downloading…" : "Download JSONL"}
          </Button>
        </>
      }
    >
      <div className="stack">
        <p className="muted">
          {formatNumber(total)} matching request{total === 1 ? "" : "s"} will be exported.
          Nothing is deleted. Each format downloads separately.
        </p>
        <FilterNote filters={filters} />
        <Toggle
          checked={includePayloads}
          onChange={setIncludePayloads}
          label="Include raw request/response payloads"
        />
        <p className="muted" style={{ fontSize: 12 }}>
          JSONL keeps every stored payload, including raw streams. CSV is a flat
          one-row-per-request summary and never includes payload bodies.
        </p>
      </div>
    </Modal>
  );
}

export function DeleteRequestsDialog({
  onClose,
  requestIds,
  onDone,
  onChanged,
}: {
  onClose: () => void;
  requestIds: string[];
  onDone: (result: DeleteRequestsResult) => void;
  onChanged?: () => void;
}) {
  const toast = useToast();
  const [loading, setLoading] = useState(false);
  const [progress, setProgress] = useState({ done: 0, total: requestIds.length });
  const [error, setError] = useState<string | null>(null);

  const run = async () => {
    setLoading(true);
    setError(null);
    setProgress({ done: 0, total: requestIds.length });
    try {
      const result = await deleteInChunks(requestIds, (done, total) =>
        setProgress({ done, total }),
      );
      onDone(result);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Delete failed";
      if (err instanceof DeleteChunksError && err.result.deleted > 0) {
        onChanged?.();
        setError(
          `Deleted ${formatNumber(err.result.deleted)} request${
            err.result.deleted === 1 ? "" : "s"
          } before the error: ${message}`,
        );
      } else {
        setError(message);
      }
      toast(message, "error");
      setLoading(false);
    }
  };

  const close = () => {
    if (!loading) onClose();
  };

  return (
    <Modal
      title="Delete selected requests"
      onClose={close}
      footer={
        <>
          <Button onClick={close} disabled={loading}>
            Cancel
          </Button>
          <Button variant="danger" onClick={run} disabled={loading}>
            <Trash2 size={15} />
            {loading
              ? "Deleting…"
              : `Delete ${formatNumber(requestIds.length)} request${requestIds.length === 1 ? "" : "s"}`}
          </Button>
        </>
      }
    >
      <div className="stack">
        <p>
          {formatNumber(requestIds.length)} selected request
          {requestIds.length === 1 ? "" : "s"} will be permanently deleted along
          with their attempts, payloads and usage records. This cannot be undone.
        </p>
        <p className="muted">
          In-flight (pending) requests are skipped automatically. Download an export
          or use Clean up first if you need to keep an archive.
        </p>
        {loading && (
          <p className="muted" style={{ margin: 0 }}>
            Deleting {formatNumber(progress.done)} of {formatNumber(progress.total)}…
          </p>
        )}
        {error && (
          <p style={{ color: "var(--danger)", margin: 0 }}>{error}</p>
        )}
      </div>
    </Modal>
  );
}

export function PurgeDialog({
  onClose,
  filters,
  hasDateFilter,
  onDone,
}: {
  onClose: () => void;
  filters: RequestFilters;
  hasDateFilter: boolean;
  onDone: () => void;
}) {
  const toast = useToast();
  const [cutoff, setCutoff] = useState(defaultCutoff);
  const [includePayloads, setIncludePayloads] = useState(true);
  const [vacuum, setVacuum] = useState(false);
  const [preview, setPreview] = useState<PurgePreview | null>(null);
  const [result, setResult] = useState<PurgeResult | null>(null);
  const [confirm, setConfirm] = useState("");
  const [loading, setLoading] = useState(false);
  const [downloading, setDownloading] = useState<string | null>(null);

  const body = (dryRun: boolean) => ({
    before: cutoff,
    format: "both",
    include_payloads: includePayloads,
    vacuum,
    dry_run: dryRun,
    ...filters,
  });

  const runPreview = async () => {
    setLoading(true);
    setResult(null);
    try {
      const data = await api.post<PurgePreview>(
        "/admin/api/requests/purge",
        body(true),
      );
      setPreview(data);
    } catch (error) {
      setPreview(null);
      toast((error as Error).message || "Preview failed", "error");
    } finally {
      setLoading(false);
    }
  };

  const applyCutoff = (value: string) => {
    setCutoff(value);
    setPreview(null);
    setResult(null);
    setConfirm("");
  };

  const runPurge = async () => {
    setLoading(true);
    try {
      const data = await api.post<PurgeResult>(
        "/admin/api/requests/purge",
        body(false),
      );
      setResult(data);
      onDone();
      toast(`Deleted ${formatNumber(data.deleted)} requests`, "ok");
    } catch (error) {
      toast((error as Error).message || "Clean up failed", "error");
    } finally {
      setLoading(false);
    }
  };

  const confirmed = confirm.trim().toUpperCase() === "DELETE";

  const canDelete =
    preview !== null && preview.matched > 0 && confirmed && !loading && result === null;

  const lockedReason = loading
    ? "Working…"
    : result !== null
      ? null
      : preview === null
        ? "Click Preview first to see how many requests match."
        : preview.matched === 0
          ? preview.in_scope > 0
            ? `All ${formatNumber(preview.in_scope)} matching request${preview.in_scope === 1 ? "" : "s"} are newer than the cutoff (${cutoff}). Move the cutoff forward or choose “Everything up to now”.`
            : "No requests match the active filters."
          : !confirmed
            ? "Type DELETE above to confirm."
            : null;

  return (
    <Modal
      title="Archive & clean up requests"
      onClose={onClose}
      wide
      footer={
        result ? (
          <Button variant="primary" onClick={onClose}>
            Done
          </Button>
        ) : (
          <>
            <Button onClick={onClose} disabled={loading}>
              Cancel
            </Button>
            <Button onClick={runPreview} disabled={loading || !cutoff}>
              Preview
            </Button>
            <Button
              variant="danger"
              onClick={runPurge}
              disabled={!canDelete}
              title={lockedReason ?? undefined}
            >
              <Trash2 size={15} /> Archive & delete
            </Button>
          </>
        )
      }
    >
      <div className="stack">
        <p className="muted">
          Requests older than the cutoff are archived as JSONL and CSV first, then
          permanently deleted from the database. Pending requests are never touched.
        </p>
        <FilterNote filters={filters} />
        {hasDateFilter && (
          <p className="muted" style={{ margin: 0, fontSize: 12 }}>
            The page date range is ignored here; only the cutoff below decides what
            is archived.
          </p>
        )}

        <div className="row">
          <Field label="Archive requests created before end of (UTC)">
            <input
              type="date"
              value={cutoff}
              max={todayUtc()}
              onChange={(event) => applyCutoff(event.target.value)}
            />
          </Field>
        </div>

        <div className="row" style={{ marginTop: -4 }}>
          {CUTOFF_PRESETS.map((preset) => {
            const value = cutoffForDays(preset.days);
            return (
              <Button
                key={preset.label}
                className="btn-sm"
                variant={cutoff === value ? "primary" : "secondary"}
                onClick={() => applyCutoff(value)}
                disabled={loading}
              >
                {preset.label}
              </Button>
            );
          })}
        </div>

        <Toggle
          checked={includePayloads}
          onChange={setIncludePayloads}
          label="Include raw payloads in the archive"
        />
        <Toggle
          checked={vacuum}
          onChange={setVacuum}
          label="VACUUM the database after deleting (reclaims disk, can be slow)"
        />

        {preview && (
          <div className="card" style={{ padding: 12 }}>
            <strong>
              {preview.matched === 0
                ? preview.in_scope > 0
                  ? "Nothing is older than the cutoff yet."
                  : "No requests match the active filters."
                : `${formatNumber(preview.matched)} request${preview.matched === 1 ? "" : "s"} will be archived and deleted.`}
            </strong>
            <p className="muted" style={{ margin: "6px 0 0" }}>
              The archive is written before anything is deleted.
            </p>
          </div>
        )}

        {result && (
          <div className="card" style={{ padding: 12 }}>
            <div className="row">
              <Archive size={16} />
              <strong>Archive complete</strong>
            </div>
            <p className="muted" style={{ margin: "6px 0 0" }}>
              Exported {formatNumber(result.exported)} · deleted{" "}
              {formatNumber(result.deleted)} · {formatNumber(result.bytes)} bytes
              {result.vacuumed ? " · database vacuumed" : ""}
            </p>
            <div className="stack" style={{ marginTop: 6, gap: 4 }}>
              {result.files.map((file) => (
                <p
                  key={file.file}
                  className="muted"
                  style={{ margin: 0, fontSize: 12 }}
                >
                  {file.format.toUpperCase()}: {file.path} ({formatNumber(file.bytes)} bytes)
                </p>
              ))}
            </div>
            <div className="row" style={{ marginTop: 10 }}>
              {result.files.map((file) => (
                <Button
                  key={file.file}
                  disabled={downloading !== null}
                  onClick={async () => {
                    setDownloading(file.file);
                    try {
                      const blob = await api.download(
                        `/admin/api/requests/exports/${encodeURIComponent(file.file)}`,
                      );
                      saveBlob(blob, file.file);
                    } catch (error) {
                      toast((error as Error).message || "Download failed", "error");
                    } finally {
                      setDownloading(null);
                    }
                  }}
                >
                  <Download size={15} />
                  {downloading === file.file
                    ? "Downloading…"
                    : `Download ${file.format.toUpperCase()}`}
                </Button>
              ))}
            </div>
          </div>
        )}

        {!result && (
          <Field
            label="Type DELETE to confirm"
            hint="Preview first, then confirm. This cannot be undone."
          >
            <input
              value={confirm}
              onChange={(event) => setConfirm(event.target.value)}
              placeholder="DELETE"
              autoComplete="off"
            />
          </Field>
        )}

        {!result && lockedReason && (
          <p className="muted" style={{ margin: 0, fontSize: 12 }}>
            {lockedReason}
          </p>
        )}
      </div>
    </Modal>
  );
}
