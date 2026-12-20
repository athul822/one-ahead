import { FormEvent, useEffect, useState } from "react";
import type { Folder } from "../types";

interface AlphabetSettingsModalProps {
  open: boolean;
  folders: Folder[];
  alphabetFolderIds: string[];
  onClose: () => void;
  onSave: (folderIds: string[]) => Promise<void>;
}

const MAX_SLOTS = 15;

export function AlphabetSettingsModal({
  open,
  folders,
  alphabetFolderIds,
  onClose,
  onSave,
}: AlphabetSettingsModalProps) {
  const [slots, setSlots] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (open) {
      const next = Array.from({ length: MAX_SLOTS }, (_, idx) => {
        const fid = alphabetFolderIds[idx] ?? "";
        return folders.some((f) => f.id === fid) ? fid : "";
      });
      setSlots(next);
      setError("");
      setSaving(false);
    }
  }, [open, alphabetFolderIds, folders]);

  if (!open) return null;

  const handleSlotChange = (index: number, value: string) => {
    setSlots((prev) => {
      const next = [...prev];
      if (value) {
        // Clear any other slot currently using this folder so each folder maps to at most one letter position.
        for (let i = 0; i < next.length; i++) {
          if (i !== index && next[i] === value) {
            next[i] = "";
          }
        }
      }
      next[index] = value;
      return next;
    });
  };

  const handleAutoFill = () => {
    const next = Array.from(
      { length: MAX_SLOTS },
      (_, idx) => folders[idx]?.id ?? ""
    );
    setSlots(next);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setSaving(true);
    try {
      const compact = slots.filter(Boolean);
      await onSave(compact);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to save alphabet settings."
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <div id="alphabet-settings-modal" className="modal-backdrop">
      <form
        id="alphabet-settings-form"
        className="card alphabet-modal-card"
        onSubmit={handleSubmit}
      >
        <h1>Alphabet Folder Settings</h1>
        <p>
          Assign up to 15 ordered folders for word unarchiving (Slot 1 = 1st
          letter, Slot 2 = 2nd letter, etc.). Non-alphabet folders can be left
          unassigned.
        </p>

        <div className="alphabet-slots-list">
          {slots.map((selectedId, idx) => (
            <div key={idx} className="alphabet-slot-row">
              <span className="alphabet-slot-label">Letter {idx + 1}</span>
              <select
                className="select-field"
                aria-label={`Folder for letter ${idx + 1}`}
                value={selectedId}
                onChange={(e) => handleSlotChange(idx, e.target.value)}
              >
                <option value="">— Unassigned —</option>
                {folders.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name}
                  </option>
                ))}
              </select>
            </div>
          ))}
        </div>

        {error && (
          <div
            className="banner banner-error"
            style={{ marginTop: 12, marginBottom: 0 }}
          >
            {error}
          </div>
        )}

        <div
          style={{
            display: "flex",
            gap: 8,
            justifyContent: "space-between",
            alignItems: "center",
            marginTop: 14,
            flexWrap: "wrap",
          }}
        >
          <button
            type="button"
            className="btn btn-sm"
            disabled={folders.length === 0 || saving}
            onClick={handleAutoFill}
          >
            Auto-fill
          </button>
          <div style={{ display: "flex", gap: 8 }}>
            <button
              type="button"
              className="btn"
              disabled={saving}
              onClick={onClose}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={saving}
            >
              {saving ? "Saving..." : "Save"}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
