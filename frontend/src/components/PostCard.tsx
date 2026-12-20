import { useEffect, useState } from "react";
import { fetchThumbnailObjectUrl } from "../api";
import type { MediaItem } from "../types";

interface PostCardProps {
  item: MediaItem;
  apiKey: string;
  selected: boolean;
  onToggleSelect: (pk: string) => void;
  letterBadge?: string;
  reorderable?: boolean;
  isDragging?: boolean;
  canMoveUp?: boolean;
  canMoveDown?: boolean;
  onDragStart?: (pk: string) => void;
  onDragOver?: (e: React.DragEvent, pk: string) => void;
  onDrop?: (pk: string) => void;
  onDragEnd?: () => void;
  onMoveUp?: (pk: string) => void;
  onMoveDown?: (pk: string) => void;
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
  letterBadge,
  reorderable = false,
  isDragging = false,
  canMoveUp = false,
  canMoveDown = false,
  onDragStart,
  onDragOver,
  onDrop,
  onDragEnd,
  onMoveUp,
  onMoveDown,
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
      className={`post-card${selected ? " selected" : ""}${
        reorderable ? " reorderable" : ""
      }${isDragging ? " dragging" : ""}`}
      draggable={reorderable}
      onDragStart={() => reorderable && onDragStart?.(item.pk)}
      onDragOver={(e) => {
        if (!reorderable) return;
        e.preventDefault();
        onDragOver?.(e, item.pk);
      }}
      onDrop={(e) => {
        if (!reorderable) return;
        e.preventDefault();
        onDrop?.(item.pk);
      }}
      onDragEnd={() => reorderable && onDragEnd?.()}
      onClick={(e) => {
        if ((e.target as HTMLElement).closest("a, button")) return;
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
        {letterBadge && <span className="badge-letter">{letterBadge}</span>}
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
        {reorderable && (
          <div className="reorder-controls">
            <button
              type="button"
              className="btn btn-sm"
              disabled={!canMoveUp}
              title="Move earlier"
              onClick={() => onMoveUp?.(item.pk)}
            >
              ↑
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={!canMoveDown}
              title="Move later"
              onClick={() => onMoveDown?.(item.pk)}
            >
              ↓
            </button>
          </div>
        )}
      </div>
    </article>
  );
}
