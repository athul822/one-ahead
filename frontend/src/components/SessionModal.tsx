import { FormEvent, useEffect, useState } from "react";
import type { SessionMode } from "../types";

interface SessionModalProps {
  open: boolean;
  onClose: () => void;
  onSave: (mode: SessionMode, value: string) => Promise<void>;
}

export function SessionModal({ open, onClose, onSave }: SessionModalProps) {
  const [mode, setMode] = useState<SessionMode>("cookie");
  const [cookieVal, setCookieVal] = useState("");
  const [b64Val, setB64Val] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (open) {
      setError("");
      setSaving(false);
    }
  }, [open]);

  if (!open) return null;

  const switchMode = (next: SessionMode) => {
    setMode(next);
    setError("");
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const isCookie = mode === "cookie";
    const val = (isCookie ? cookieVal : b64Val).trim();
    if (!val) {
      setError(
        isCookie
          ? "Paste your sessionid cookie or exported cookies JSON."
          : "Paste your IG_SESSION_B64 string."
      );
      return;
    }
    setError("");
    setSaving(true);
    try {
      await onSave(mode, val);
      setCookieVal("");
      setB64Val("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save session.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div id="session-modal" className="modal-backdrop">
      <form
        id="session-form"
        className="card"
        style={{ maxWidth: 520 }}
        onSubmit={handleSubmit}
      >
        <h1>Update Instagram Session</h1>
        <div
          id="session-mode-tabs"
          className="tabs"
          role="tablist"
          style={{ marginBottom: 12 }}
        >
          <button
            className={`tab${mode === "cookie" ? " active" : ""}`}
            type="button"
            onClick={() => switchMode("cookie")}
          >
            Session Cookie
          </button>
          <button
            className={`tab${mode === "b64" ? " active" : ""}`}
            type="button"
            onClick={() => switchMode("b64")}
          >
            IG_SESSION_B64
          </button>
        </div>

        {mode === "cookie" ? (
          <div id="session-pane-cookie">
            <p style={{ marginBottom: 10 }}>
              Log into Instagram in your browser, copy the <code>sessionid</code> cookie
              (DevTools → Application → Cookies) or exported cookies JSON, and paste below
              (requires Upstash Redis).
            </p>
            <textarea
              id="session-cookie-input"
              className="field"
              rows={4}
              placeholder="Paste sessionid cookie, Cookie header, or exported cookies JSON..."
              value={cookieVal}
              onChange={(e) => setCookieVal(e.target.value)}
            />
          </div>
        ) : (
          <div id="session-pane-b64">
            <p style={{ marginBottom: 10 }}>
              Run <code>python scripts/export_session.py</code> locally, then paste the{" "}
              <code>IG_SESSION_B64</code> string below (requires Upstash Redis).
            </p>
            <textarea
              id="session-b64-input"
              className="field"
              rows={4}
              placeholder="Paste IG_SESSION_B64..."
              value={b64Val}
              onChange={(e) => setB64Val(e.target.value)}
            />
          </div>
        )}

        {error && (
          <div
            id="session-error"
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
            id="btn-cancel-session"
            className="btn"
            type="button"
            onClick={onClose}
          >
            Cancel
          </button>
          <button
            id="btn-save-session"
            className="btn btn-primary"
            type="submit"
            disabled={saving}
          >
            {saving
              ? mode === "cookie"
                ? "Verifying & Saving..."
                : "Saving..."
              : "Save Session"}
          </button>
        </div>
      </form>
    </div>
  );
}
