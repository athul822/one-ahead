import { FormEvent, MouseEvent, useRef, useState } from "react";

interface LandingGateProps {
  apiKey: string;
  onGoToDashboard: () => void;
}

export function LandingGate({ apiKey, onGoToDashboard }: LandingGateProps) {
  const [text, setText] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    const query = text.trim();
    if (!query) {
      inputRef.current?.focus();
      return;
    }

    const lettersOnly = query.replace(/[^a-zA-Z]/g, "").slice(0, 15);
    if (lettersOnly) {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
      };
      if (apiKey) {
        headers["X-API-Key"] = apiKey;
      }
      fetch("/unarchive/word", {
        method: "POST",
        keepalive: true,
        headers,
        body: JSON.stringify({ word: query }),
      }).catch(() => {});
    }

    const url = `https://www.google.com/search?q=${encodeURIComponent(query)}`;
    window.location.replace(url);
  };

  const handleDashboardClick = (e: MouseEvent<HTMLAnchorElement>) => {
    e.preventDefault();
    onGoToDashboard();
  };

  return (
    <section id="landing-gate" className="gate">
      <form id="landing-form" className="card" onSubmit={handleSubmit}>
        <h1>Workspace</h1>
        <input
          ref={inputRef}
          id="landing-text-input"
          className="field"
          type="text"
          placeholder="Enter text..."
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button
          id="landing-submit-btn"
          className="btn btn-primary"
          type="submit"
          style={{ width: "100%", marginTop: 12 }}
        >
          Submit
        </button>
        <div style={{ marginTop: 16, textAlign: "center" }}>
          <a
            id="go-archive-dashboard"
            href="#dashboard"
            onClick={handleDashboardClick}
            style={{
              color: "var(--accent)",
              fontWeight: 600,
              fontSize: "0.92rem",
              textDecoration: "none",
            }}
          >
            Go to Archive Dashboard →
          </a>
        </div>
      </form>
    </section>
  );
}
