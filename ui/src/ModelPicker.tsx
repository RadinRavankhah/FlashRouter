import { Fragment, useEffect, useId, useMemo, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent } from "react";
import { Star } from "lucide-react";
import type { ModelEntry, Provider } from "./types";

type PickerGroup = "pinned" | "provider";

interface PickerEntry {
  model: ModelEntry;
  group: PickerGroup;
}

/**
 * Free-text model input with a suggestion dropdown. Pinned models are surfaced
 * first across every provider so a single click can fill a combo target.
 */
export default function ModelPicker({
  value,
  providerId,
  providers,
  models,
  placeholder = "model id",
  onModelChange,
  onSelectModel,
  onTogglePin,
}: {
  value: string;
  providerId: number;
  providers: Provider[];
  models: ModelEntry[];
  placeholder?: string;
  onModelChange: (model: string) => void;
  onSelectModel: (model: ModelEntry) => void;
  onTogglePin: (model: ModelEntry) => void;
}) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const listId = useId();

  const providerName =
    providers.find((provider) => provider.id === providerId)?.name ?? "Provider";

  const entries = useMemo<PickerEntry[]>(() => {
    const needle = value.trim().toLowerCase();
    const matches = (model: ModelEntry) =>
      !needle ||
      model.model.toLowerCase().includes(needle) ||
      (model.display_name ?? "").toLowerCase().includes(needle) ||
      model.provider_name.toLowerCase().includes(needle);

    const pinned = models
      .filter((model) => model.pinned && matches(model))
      .sort((a, b) => a.pin_position - b.pin_position)
      .map((model) => ({ model, group: "pinned" as const }));

    // Pinned entries are already listed above, so don't repeat them here.
    const providerModels = models
      .filter((model) => model.provider_id === providerId && !model.pinned && matches(model))
      .map((model) => ({ model, group: "provider" as const }));

    return [...pinned, ...providerModels];
  }, [models, providerId, value]);

  useEffect(() => {
    setActive(0);
  }, [entries]);

  useEffect(() => {
    if (!open) return;
    const handleClick = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, [open]);

  const choose = (model: ModelEntry) => {
    onSelectModel(model);
    setOpen(false);
  };

  const handleKeyDown = (event: ReactKeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") {
      if (open) {
        // Keep Escape from closing the whole combo dialog.
        event.stopPropagation();
        setOpen(false);
      }
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!open) {
        setOpen(true);
        return;
      }
      setActive((index) => Math.min(index + 1, entries.length - 1));
      return;
    }
    if (event.key === "ArrowUp") {
      if (!open) return;
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
      return;
    }
    if (event.key === "Enter" && open) {
      const entry = entries[Math.min(active, entries.length - 1)];
      if (entry) {
        event.preventDefault();
        choose(entry.model);
      }
    }
  };

  return (
    <div className="model-picker" ref={rootRef}>
      <input
        value={value}
        placeholder={placeholder}
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        onChange={(event) => {
          onModelChange(event.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onClick={() => setOpen(true)}
        onKeyDown={handleKeyDown}
      />
      {open && (
        <div className="model-picker-menu" id={listId} role="listbox">
          {entries.length === 0 ? (
            <div className="model-picker-empty">
              {value.trim() ? "No matching models — the text is used as-is." : "No models yet."}
            </div>
          ) : (
            entries.map((entry, index) => {
              const model = entry.model;
              const isActive = index === Math.min(active, entries.length - 1);
              return (
                <Fragment key={`${entry.group}-${model.id}`}>
                  {(index === 0 || entries[index - 1].group !== entry.group) && (
                    <div className="model-picker-group">
                      {entry.group === "pinned" ? (
                        <>
                          <Star size={11} fill="currentColor" /> Pinned
                        </>
                      ) : (
                        providerName
                      )}
                    </div>
                  )}
                  <div
                    className={`model-picker-option ${isActive ? "active" : ""}`}
                    role="option"
                    aria-selected={isActive}
                    onMouseDown={(event) => event.preventDefault()}
                    onMouseEnter={() => setActive(index)}
                    onClick={() => choose(model)}
                  >
                    <span className="model-picker-main">
                      {model.display_name || model.model}
                      {model.display_name && (
                        <span className="muted"> · {model.model}</span>
                      )}
                    </span>
                    <span className="model-picker-meta">{model.provider_name}</span>
                    <button
                      type="button"
                      className={`icon-btn pin-btn ${model.pinned ? "pin-on" : ""}`}
                      title={model.pinned ? "Unpin model" : "Pin model"}
                      aria-pressed={model.pinned}
                      onMouseDown={(event) => {
                        event.preventDefault();
                        event.stopPropagation();
                      }}
                      onClick={(event) => {
                        event.stopPropagation();
                        onTogglePin(model);
                      }}
                    >
                      <Star size={13} fill={model.pinned ? "currentColor" : "none"} />
                    </button>
                  </div>
                </Fragment>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
