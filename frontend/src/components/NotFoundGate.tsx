import { useRef } from "react";

interface NotFoundGateProps {
  onUnlockSecret: () => void;
}

export function NotFoundGate({ onUnlockSecret }: NotFoundGateProps) {
  const lastTapRef = useRef<number>(0);

  const handleTap = () => {
    const now = Date.now();
    if (now - lastTapRef.current <= 450) {
      lastTapRef.current = 0;
      onUnlockSecret();
      return;
    }
    lastTapRef.current = now;
  };

  return (
    <section id="not-found-gate" className="not-found-gate">
      <div className="not-found-box">
        <button
          id="secret-login-btn"
          className="not-found-code"
          type="button"
          aria-label="404"
          onClick={handleTap}
        >
          404
        </button>
        <h1 className="not-found-title">Page Not Found</h1>
        <p className="not-found-desc">The requested URL was not found on this server.</p>
      </div>
    </section>
  );
}
