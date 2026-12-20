import { FormEvent, useEffect, useRef, useState } from "react";

interface FolderModalProps {
  open: boolean;
  initialName: string;
  isRename: boolean;
  onClose: () => void;
  onSave: (name: string) => Promise<void>;
}

export function FolderModal({
  open,
  initialName,
  isRename,
  onClose,
  onSave,
}: FolderModalProps) {
  const [name, setName] = useState(initialName);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setName(initialName);
      setError("");
      setSaving(false);
      setTimeout(() => inputRef.current?.focus(), 0);
    }
  }, [open, initialName]);

  if (!open) return null;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const cleaned = name.trim();
    if (!cleaned) return;
    setError("");
    setSaving(true);
    try {
      await onSave(cleaned);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save folder.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div id="folder-modal" className="modal-backdrop">
      <form
        id="folder-form"
        className="card"
        style={{ maxWidth: 420 }}
        onSubmit={handleSubmit}
      >
        <h1 id="folder-modal-title">{isRename ? "Rename Folder" : "New Folder"}</h1>
        <p>Organize your active and archived posts into named folders.</p>
        <input
          ref={inputRef}
          id="folder-name-input"
          className="field"
          type="text"
          maxLength={60}
          placeholder="e.g. Travel 2025"
          required
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        {error && (
          <div
            id="folder-error"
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
            justifyContent: "flex-end",
            marginTop: 14,
          }}
        >
          <button
            id="btn-cancel-folder"
            className="btn"
            type="button"
            onClick={onClose}
          >
            Cancel
          </button>
          <button
            id="btn-save-folder"
            className="btn btn-primary"
            type="submit"
            disabled={saving}
          >
            Save
          </button>
        </div>
      </form>
    </div>
  );
}
