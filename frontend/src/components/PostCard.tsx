import { useEffect, useState } from "react";
import { fetchThumbnailObjectUrl } from "../api";
import type { MediaItem } from "../types";

interface PostCardProps {
  item: MediaItem;
  apiKey: string;
  selected: boolean;
  onToggleSelect: (pk: string) => void;
  letterBadge?: string;
  positionIndex?: number;
  totalCount?: number;
  reorderable?: boolean;
  isDragging?: boolean;
  isDragOver?: boolean;
  canMoveUp?: boolean;
  canMoveDown?: boolean;
  onDragStart?: (pk: string) => void;
  onDragEnter?: (pk: string) => void;
  onDragOver?: (e: React.DragEvent, pk: string) => void;
  onDrop?: (pk: string) => void;
  onDragEnd?: () => void;
  onMoveUp?: (pk: string) => void;
  onMoveDown?: (pk: string) => void;
  onMoveToIndex?: (pk: string, toIndex: number) => void;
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
  positionIndex = 0,
  totalCount = 0,
  reorderable = false,
  isDragging = false,
  isDragOver = false,
  canMoveUp = false,
  canMoveDown = false,
  onDragStart,
  onDragEnter,
  onDragOver,
  onDrop,
  onDragEnd,
  onMoveUp,
  onMoveDown,
  onMoveToIndex,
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
      }${isDragging ? " dragging" : ""}${isDragOver ? " drag-over" : ""}`}
      draggable={reorderable}
      onDragStart={(e) => {
        if (!reorderable) return;
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", item.pk);
        onDragStart?.(item.pk);
      }}
      onDragEnter={(e) => {
        if (!reorderable) return;
        e.preventDefault();
        onDragEnter?.(item.pk);
      }}
      onDragOver={(e) => {
        if (!reorderable) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
        onDragOver?.(e, item.pk);
      }}
      onDrop={(e) => {
        if (!reorderable) return;
        e.preventDefault();
        onDrop?.(item.pk);
      }}
      onDragEnd={() => reorderable && onDragEnd?.()}
      onClick={(e) => {
        if ((e.target as HTMLElement).closest("a, button, select")) return;
        onToggleSelect(item.pk);
      }}
    >
      <div className="thumb-wrap">
        {thumbSrc ? (
          <img src={thumbSrc} alt={item.code || item.pk} draggable={false} />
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
              draggable={false}
            >
              Open
            </a>
          )}
        </div>
        <div className="post-caption">{item.caption || item.code || item.pk}</div>
        {reorderable && (
          <div className="reorder-controls">
            {totalCount > 1 && (
              <select
                className="select-field reorder-select"
                aria-label="Position"
                value={positionIndex}
                onChange={(e) =>
                  onMoveToIndex?.(item.pk, Number(e.target.value))
                }
              >
                {Array.from({ length: totalCount }, (_, i) => (
                  <option key={i} value={i}>
                    {i < 26
                      ? `${i + 1} · ${String.fromCharCode(65 + i)}`
                      : `#${i + 1}`}
                  </option>
                ))}
              </select>
            )}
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
