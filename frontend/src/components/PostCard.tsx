import { useEffect, useState } from "react";
import { fetchThumbnailObjectUrl } from "../api";
import type { MediaItem } from "../types";

interface PostCardProps {
  item: MediaItem;
  apiKey: string;
  selected: boolean;
  onToggleSelect: (pk: string) => void;
}

function mediaTypeLabel(item: MediaItem): string {
  if (item.product_type === "clips") return "Reel";
  if (item.media_type === 8) return "Album";
  if (item.media_type === 2) return "Video";
  return "Photo";
}

function formatDate(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString();
}

export function PostCard({
  item,
  apiKey,
  selected,
  onToggleSelect,
}: PostCardProps) {
  const [thumbSrc, setThumbSrc] = useState<string | null>(null);
  const [thumbFailed, setThumbFailed] = useState(false);

  useEffect(() => {
    let active = true;
    setThumbSrc(null);
    setThumbFailed(false);

    if (!item.thumbnail_url) return;

    fetchThumbnailObjectUrl(item.thumbnail_url, apiKey)
      .then((objUrl) => {
        if (active) setThumbSrc(objUrl);
      })
      .catch(() => {
        if (active) setThumbFailed(true);
      });

    return () => {
      active = false;
    };
  }, [item.thumbnail_url, apiKey]);

  const placeholderText = !item.thumbnail_url
    ? mediaTypeLabel(item)
    : thumbFailed
      ? "Preview unavailable"
      : "Loading...";

  return (
    <article
      className={`post-card${selected ? " selected" : ""}`}
      onClick={(e) => {
        if ((e.target as HTMLElement).closest("a")) return;
        onToggleSelect(item.pk);
      }}
    >
      <div className="thumb-wrap">
        {thumbSrc ? (
          <img src={thumbSrc} alt={item.code || item.pk} />
        ) : (
          <div className="thumb-placeholder">{placeholderText}</div>
        )}
        <span
          className={`badge-top-left ${
            item.archived ? "badge-archived" : "badge-active"
          }`}
        >
          {item.archived ? "Archived" : "Active"}
        </span>
        <span className="badge-top-right">{selected ? "✓" : ""}</span>
      </div>
      <div className="post-meta">
        <div className="post-meta-row">
          <span>
            {mediaTypeLabel(item)} · {formatDate(item.taken_at)}
          </span>
          {item.permalink && (
            <a
              href={item.permalink}
              target="_blank"
              rel="noopener noreferrer"
              className="post-link"
            >
              Open
            </a>
          )}
        </div>
        <div className="post-caption">{item.caption || item.code || item.pk}</div>
      </div>
    </article>
  );
}
