import { useEffect, useState } from "react";
import type { ErrorBannerState, FilterTab, Folder, MediaItem } from "../types";
import { PostCard } from "./PostCard";

interface DashboardProps {
  apiKey: string;
  folders: Folder[];
  assignments: Record<string, string>;
  alphabetFolderIds: string[];
  openFolderId: string | null;
  filter: FilterTab;
  allPostsCount: { active: number; archived: number };
  visiblePosts: MediaItem[];
  selected: Set<string>;
  hasMoreActive: boolean;
  hasMoreArchived: boolean;
  busy: boolean;
  errorBanner: ErrorBannerState | null;
  onFilterChange: (filter: FilterTab) => void;
  onOpenFolder: (folderId: string) => void;
  onBackRoot: () => void;
  onNewFolder: () => void;
  onRenameFolder: () => void;
  onDeleteFolder: () => void;
  onOpenAlphabetSettings: () => void;
  onReorderFolder: (folderId: string, orderedPks: string[]) => void;
  onRefresh: () => void;
  onOpenSession: () => void;
  onLock: () => void;
  onToggleSelect: (pk: string) => void;
  onSelectVisible: () => void;
  onClearSelection: () => void;
  onMoveToFolder: (targetFolderId: string | null) => void;
  onBatchAction: (endpoint: "/unarchive" | "/archive", ids: string[], label: string) => void;
  onLoadMore: (tab: "active" | "archived") => void;
}

export function Dashboard({
  apiKey,
  folders,
  assignments,
  alphabetFolderIds,
  openFolderId,
  filter,
  allPostsCount,
  visiblePosts,
  selected,
  hasMoreActive,
  hasMoreArchived,
  busy,
  errorBanner,
  onFilterChange,
  onOpenFolder,
  onBackRoot,
  onNewFolder,
  onRenameFolder,
  onDeleteFolder,
  onOpenAlphabetSettings,
  onReorderFolder,
  onRefresh,
  onOpenSession,
  onLock,
  onToggleSelect,
  onSelectVisible,
  onClearSelection,
  onMoveToFolder,
  onBatchAction,
  onLoadMore,
}: DashboardProps) {
  const [manualOpen, setManualOpen] = useState(false);
  const [manualInput, setManualInput] = useState("");
  const [moveTarget, setMoveTarget] = useState<string>("");
  const [draggingPk, setDraggingPk] = useState<string | null>(null);
  const [dragOverPk, setDragOverPk] = useState<string | null>(null);

  const currentFolder = openFolderId
    ? folders.find((f) => f.id === openFolderId) ?? null
    : null;

  const moveOptions: Array<{ value: string; label: string }> = [];
  if (openFolderId) {
    moveOptions.push({ value: "", label: "Remove from folder" });
  }
  for (const f of folders) {
    if (f.id === openFolderId) continue;
    moveOptions.push({ value: f.id, label: `Move to: ${f.name}` });
  }

  useEffect(() => {
    if (moveOptions.length === 0) {
      setMoveTarget("");
      return;
    }
    if (!moveOptions.some((o) => o.value === moveTarget)) {
      setMoveTarget(moveOptions[0].value);
    }
  }, [folders, openFolderId]);

  const folderItemCount = (fid: string) => {
    let count = 0;
    for (const assignedId of Object.values(assignments)) {
      if (assignedId === fid) count++;
    }
    return count;
  };

  const parseManualIds = (): string[] =>
    Array.from(
      new Set(
        manualInput
          .split(/[\s,]+/)
          .map((s) => s.trim())
          .filter(Boolean)
      )
    );

  const selectedIds = Array.from(selected);
  const atRoot = !openFolderId;
  const renderedFolderCount = atRoot ? folders.length : 0;
  const canReorder = Boolean(openFolderId) && filter === "all" && !busy;

  const formatLetterBadge = (index: number): string => {
    if (index < 26) {
      return `${index + 1} · ${String.fromCharCode(65 + index)}`;
    }
    return `#${index + 1}`;
  };

  const handleReorderMove = (fromIndex: number, toIndex: number) => {
    if (!openFolderId || fromIndex === toIndex) return;
    if (toIndex < 0 || toIndex >= visiblePosts.length) return;
    const ids = visiblePosts.map((p) => p.pk);
    const [moved] = ids.splice(fromIndex, 1);
    ids.splice(toIndex, 0, moved);
    onReorderFolder(openFolderId, ids);
  };

  const handleDropOnPost = (targetPk: string) => {
    if (!canReorder || !draggingPk || draggingPk === targetPk) {
      setDraggingPk(null);
      setDragOverPk(null);
      return;
    }
    const fromIdx = visiblePosts.findIndex((p) => p.pk === draggingPk);
    const toIdx = visiblePosts.findIndex((p) => p.pk === targetPk);
    setDraggingPk(null);
    setDragOverPk(null);
    if (fromIdx !== -1 && toIdx !== -1) {
      handleReorderMove(fromIdx, toIdx);
    }
  };

  return (
    <>
      <main id="app-shell" className="shell">
        <header className="topbar">
          <div className="brand">
            <h1>IG Archive Manager</h1>
            <span id="counts-pill" className="pill-muted">
              {folders.length} folders · {allPostsCount.active} active ·{" "}
              {allPostsCount.archived} archived
            </span>
          </div>
          <div className="toolbar-actions">
            <button
              id="btn-new-folder"
              className="btn btn-primary"
              type="button"
              onClick={onNewFolder}
            >
              + New Folder
            </button>
            <button
              id="btn-alphabet-settings"
              className="btn"
              type="button"
              onClick={onOpenAlphabetSettings}
            >
              Alphabet Settings
            </button>
            <button
              id="btn-refresh"
              className="btn"
              type="button"
              onClick={onRefresh}
            >
              Refresh
            </button>
            <button
              id="btn-toggle-manual"
              className="btn"
              type="button"
              onClick={() => setManualOpen((v) => !v)}
            >
              Paste URLs / IDs
            </button>
            <button
              id="btn-open-session"
              className="btn"
              type="button"
              onClick={onOpenSession}
            >
              Update Session
            </button>
            <button
              id="btn-signout"
              className="btn btn-danger"
              type="button"
              onClick={onLock}
            >
              Lock
            </button>
          </div>
        </header>

        {errorBanner && (
          <div id="error-banner" className="banner banner-error">
            <span>{errorBanner.message}</span>
            {errorBanner.includeSessionBtn && (
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={onOpenSession}
              >
                Update Session
              </button>
            )}
          </div>
        )}

        {manualOpen && (
          <section id="manual-drawer" className="drawer">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 8,
              }}
            >
              <strong>
                Manual Batch (URLs, shortcodes, or media PKs — one per line or
                comma-separated)
              </strong>
              <button
                id="btn-close-manual"
                className="btn btn-sm"
                type="button"
                onClick={() => setManualOpen(false)}
              >
                Close
              </button>
            </div>
            <textarea
              id="manual-input"
              className="field"
              placeholder={
                "https://www.instagram.com/p/Co-UES7P8BW.../\nB1LbfVPlwIA"
              }
              value={manualInput}
              onChange={(e) => setManualInput(e.target.value)}
            />
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                id="btn-manual-unarchive"
                className="btn btn-green"
                type="button"
                disabled={busy}
                onClick={() =>
                  onBatchAction("/unarchive", parseManualIds(), "Unarchive")
                }
              >
                Unarchive Entered
              </button>
              <button
                id="btn-manual-archive"
                className="btn btn-amber"
                type="button"
                disabled={busy}
                onClick={() =>
                  onBatchAction("/archive", parseManualIds(), "Archive")
                }
              >
                Archive Entered
              </button>
            </div>
          </section>
        )}

        <div className="filters-row">
          <div className="filters-left">
            {currentFolder && (
              <div id="folder-crumb" className="folder-crumb">
                <button
                  id="btn-back-root"
                  className="btn btn-sm"
                  type="button"
                  onClick={onBackRoot}
                >
                  ← All
                </button>
                <span id="folder-crumb-name" className="folder-crumb-title">
                  📁 {currentFolder.name}
                </span>
                <button
                  id="btn-rename-folder"
                  className="btn btn-sm"
                  type="button"
                  onClick={onRenameFolder}
                >
                  Rename
                </button>
                <button
                  id="btn-delete-folder"
                  className="btn btn-sm btn-danger"
                  type="button"
                  onClick={onDeleteFolder}
                >
                  Delete
                </button>
              </div>
            )}
            <div className="tabs" role="tablist">
              {(["all", "active", "archived"] as FilterTab[]).map((tab) => (
                <button
                  key={tab}
                  className={`tab${filter === tab ? " active" : ""}`}
                  type="button"
                  onClick={() => onFilterChange(tab)}
                >
                  {tab === "all" ? "All" : tab === "active" ? "Active" : "Archived"}
                </button>
              ))}
            </div>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              id="btn-select-visible"
              className="btn btn-sm"
              type="button"
              onClick={onSelectVisible}
            >
              Select Visible
            </button>
            <button
              id="btn-clear-selection"
              className="btn btn-sm"
              type="button"
              onClick={onClearSelection}
            >
              Clear
            </button>
          </div>
        </div>

        <div id="posts-grid" className="grid">
          {atRoot &&
            folders.map((folder) => {
              const count = folderItemCount(folder.id);
              const slotIdx = alphabetFolderIds.indexOf(folder.id);
              return (
                <article
                  key={folder.id}
                  className="folder-card"
                  onClick={() => onOpenFolder(folder.id)}
                >
                  <div className="folder-cover">
                    <div className="folder-icon">📁</div>
                    <div className="folder-title">{folder.name}</div>
                    {slotIdx !== -1 && (
                      <span className="folder-slot-pill">
                        Letter {slotIdx + 1}
                      </span>
                    )}
                  </div>
                  <div className="folder-sub">
                    <span>
                      {count} post{count === 1 ? "" : "s"}
                    </span>
                    <span>Open →</span>
                  </div>
                </article>
              );
            })}

          {visiblePosts.map((item, idx) => (
            <PostCard
              key={item.pk}
              item={item}
              apiKey={apiKey}
              selected={selected.has(item.pk)}
              onToggleSelect={onToggleSelect}
              letterBadge={canReorder ? formatLetterBadge(idx) : undefined}
              positionIndex={idx}
              totalCount={visiblePosts.length}
              reorderable={canReorder}
              isDragging={draggingPk === item.pk}
              isDragOver={dragOverPk === item.pk && draggingPk !== item.pk}
              canMoveUp={canReorder && idx > 0}
              canMoveDown={canReorder && idx < visiblePosts.length - 1}
              onDragStart={(pk) => {
                setDraggingPk(pk);
                setDragOverPk(null);
              }}
              onDragEnter={(pk) => setDragOverPk(pk)}
              onDrop={handleDropOnPost}
              onDragEnd={() => {
                setDraggingPk(null);
                setDragOverPk(null);
              }}
              onMoveUp={() => handleReorderMove(idx, idx - 1)}
              onMoveDown={() => handleReorderMove(idx, idx + 1)}
              onMoveToIndex={(_pk, toIdx) => handleReorderMove(idx, toIdx)}
            />
          ))}
        </div>

        {renderedFolderCount + visiblePosts.length === 0 && (
          <div id="empty-state" className="empty">
            No posts here yet.
          </div>
        )}

        <div id="pagination-row" className="pagination">
          {atRoot && hasMoreActive && (
            <button
              id="btn-more-active"
              className="btn"
              type="button"
              disabled={busy}
              onClick={() => onLoadMore("active")}
            >
              Load more Active posts
            </button>
          )}
          {atRoot && hasMoreArchived && (
            <button
              id="btn-more-archived"
              className="btn"
              type="button"
              disabled={busy}
              onClick={() => onLoadMore("archived")}
            >
              Load more Archived posts
            </button>
          )}
        </div>
      </main>

      {selected.size > 0 && (
        <div id="action-bar" className="action-bar">
          <span id="selection-summary" style={{ fontWeight: 600 }}>
            {selected.size} post{selected.size === 1 ? "" : "s"} selected
          </span>
          <div
            style={{
              display: "flex",
              gap: 8,
              flexWrap: "wrap",
              alignItems: "center",
            }}
          >
            <select
              id="move-folder-select"
              className="select-field"
              aria-label="Target folder"
              value={moveTarget}
              onChange={(e) => setMoveTarget(e.target.value)}
            >
              {moveOptions.length === 0 ? (
                <option value="">No folders yet</option>
              ) : (
                moveOptions.map((opt) => (
                  <option key={opt.value || "__remove__"} value={opt.value}>
                    {opt.label}
                  </option>
                ))
              )}
            </select>
            <button
              id="btn-move-folder"
              className="btn btn-primary"
              type="button"
              disabled={busy}
              onClick={() => onMoveToFolder(moveTarget || null)}
            >
              Move
            </button>
            <button
              id="btn-unarchive-selected"
              className="btn btn-green"
              type="button"
              disabled={busy}
              onClick={() => onBatchAction("/unarchive", selectedIds, "Unarchive")}
            >
              Unarchive
            </button>
            <button
              id="btn-archive-selected"
              className="btn btn-amber"
              type="button"
              disabled={busy}
              onClick={() => onBatchAction("/archive", selectedIds, "Archive")}
            >
              Archive
            </button>
          </div>
        </div>
      )}
    </>
  );
}
