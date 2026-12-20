import { FormEvent, useEffect, useRef, useState } from "react";

interface AuthGateProps {
  error: string;
  onAuthenticate: (apiKey: string) => Promise<void>;
}

export function AuthGate({ error, onAuthenticate }: AuthGateProps) {
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const key = apiKeyInput.trim();
    if (!key) return;
    setSubmitting(true);
    try {
      await onAuthenticate(key);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section id="auth-gate" className="gate">
      <form id="auth-form" className="card" onSubmit={handleSubmit}>
        <h1>IG Archive Manager</h1>
        <p>
          Enter your passcode or <code>API_KEY</code> to list your posts and archive or unarchive
          items on your account.
        </p>
        <input
          ref={inputRef}
          id="api-key-input"
          className="field"
          type="password"
          placeholder="Passcode / API Key"
          autoComplete="current-password"
          required
          value={apiKeyInput}
          onChange={(e) => setApiKeyInput(e.target.value)}
        />
        {error && (
          <div
            id="auth-error"
            className="banner banner-error"
            style={{ marginTop: 12, marginBottom: 0 }}
          >
            {error}
          </div>
        )}
        <button
          id="auth-submit"
          className="btn btn-primary"
          type="submit"
          disabled={submitting}
          style={{ width: "100%", marginTop: 14 }}
        >
          Unlock
        </button>
      </form>
    </section>
  );
}
