import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, AuthLockError, clearThumbnailCache } from "./api";
import { AlphabetSettingsModal } from "./components/AlphabetSettingsModal";
import { AuthGate } from "./components/AuthGate";
import { Dashboard } from "./components/Dashboard";
import { FolderModal } from "./components/FolderModal";
import { LandingGate } from "./components/LandingGate";
import { NotFoundGate } from "./components/NotFoundGate";
import { SessionModal } from "./components/SessionModal";
import type {
  ErrorBannerState,
  FilterTab,
  Folder,
  FoldersState,
  MediaItem,
  PostsResponse,
  ScreenMode,
  SessionMode,
  SessionUpdateResponse,
  UnarchiveResponse,
} from "./types";

const STORAGE_KEY = "ig_unarchive_api_key";
const SESSION_VERIFIED_KEY = "ig_unarchive_session_verified";
const BATCH_LIMIT = 10;

export function App() {
  const initialKey = localStorage.getItem(STORAGE_KEY) || "";
  const [apiKey, setApiKey] = useState<string>(initialKey);
  const [screen, setScreen] = useState<ScreenMode>(
    initialKey ? "booting" : "not_found"
  );
  const [authError, setAuthError] = useState<string>("");

  const [filter, setFilter] = useState<FilterTab>("all");
  const [openFolderId, setOpenFolderId] = useState<string | null>(null);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [assignments, setAssignments] = useState<Record<string, string>>({});
  const [postsMeta, setPostsMeta] = useState<Record<string, MediaItem>>({});
  const [folderOrders, setFolderOrders] = useState<Record<string, string[]>>({});
  const [alphabetFolderIds, setAlphabetFolderIds] = useState<string[]>([]);
  const [postsMap, setPostsMap] = useState<Map<string, MediaItem>>(
    () => new Map()
  );
  const [selected, setSelected] = useState<Set<string>>(() => new Set());

  const [activeCursor, setActiveCursor] = useState<string>("");
  const [archivedCursor, setArchivedCursor] = useState<string>("");
  const [hasMoreActive, setHasMoreActive] = useState<boolean>(false);
  const [hasMoreArchived, setHasMoreArchived] = useState<boolean>(false);

  const [busy, setBusy] = useState<boolean>(false);
  const [loadingMsg, setLoadingMsg] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<ErrorBannerState | null>(null);
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const [folderModalOpen, setFolderModalOpen] = useState<boolean>(false);
  const [editingFolderId, setEditingFolderId] = useState<string | null>(null);
  const [alphabetModalOpen, setAlphabetModalOpen] = useState<boolean>(false);
  const [sessionModalOpen, setSessionModalOpen] = useState<boolean>(false);

  useEffect(() => {
    if (screen === "not_found") {
      document.title = "404 Not Found";
    } else if (screen === "landing") {
      document.title = "Workspace";
    } else {
      document.title = "IG Archive Manager";
    }
  }, [screen]);

  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    toastTimerRef.current = window.setTimeout(() => {
      setToastMsg(null);
    }, 3500);
  }, []);

  const showError = useCallback((message: string, includeSessionBtn = false) => {
    setErrorBanner({ message, includeSessionBtn });
  }, []);

  const lockApp = useCallback(
    (errorMsg = "", showNotFound = false) => {
      setLoadingMsg(null);
      setApiKey("");
      localStorage.removeItem(STORAGE_KEY);
      sessionStorage.removeItem(SESSION_VERIFIED_KEY);
      clearThumbnailCache();
      setPostsMap(new Map());
      setSelected(new Set());
      setOpenFolderId(null);
      setFolderModalOpen(false);
      setAlphabetModalOpen(false);
      setSessionModalOpen(false);
      if (showNotFound) {
        setAuthError("");
        setScreen("not_found");
        return;
      }
      setAuthError(errorMsg);
      setScreen("auth");
    },
    []
  );

  const request = useCallback(
    <T,>(path: string, keyOverride?: string, options?: RequestInit) => {
      const effectiveKey = keyOverride ?? apiKey;
      return apiFetch<T>(path, effectiveKey, options, (reason) => {
        lockApp(reason, false);
      });
    },
    [apiKey, lockApp]
  );

  const verifySessionLogin = useCallback(
    async (forceNotify = false, keyOverride?: string) => {
      if (
        !forceNotify &&
        sessionStorage.getItem(SESSION_VERIFIED_KEY) === "1"
      ) {
        return;
      }
      await request("/auth/verify", keyOverride, { method: "POST" });
      sessionStorage.setItem(SESSION_VERIFIED_KEY, "1");
    },
    [request]
  );

  const applyFoldersState = useCallback((data: FoldersState) => {
    const nextFolders = data.folders || [];
    setFolders(nextFolders);
    setAssignments(data.assignments || {});
    setPostsMeta(data.posts_meta || {});
    setFolderOrders(data.folder_orders || {});
    setAlphabetFolderIds(data.alphabet_folder_ids || []);
    setOpenFolderId((prev) =>
      prev && !nextFolders.some((f) => f.id === prev) ? null : prev
    );
  }, []);

  const fetchPage = useCallback(
    async (
      tab: "active" | "archived",
      cursor = "",
      keyOverride?: string
    ): Promise<boolean> => {
      const res = await request<PostsResponse>(
        `/posts?tab=${encodeURIComponent(tab)}&cursor=${encodeURIComponent(
          cursor
        )}&limit=18`,
        keyOverride
      );
      setPostsMap((prev) => {
        const next = new Map(prev);
        for (const item of res.items || []) {
          next.set(item.pk, item);
        }
        return next;
      });
      if (tab === "active") {
        setActiveCursor(res.next_cursor || "");
        setHasMoreActive(Boolean(res.next_cursor));
      } else {
        setArchivedCursor(res.next_cursor || "");
        setHasMoreArchived(Boolean(res.next_cursor));
      }
      if (res.aborted) {
        showError(
          `Stopped (${res.abort_reason}): ${
            res.error || "Session or rate-limit issue."
          }`,
          res.abort_reason === "session_invalid"
        );
        return false;
      }
      if (res.error) {
        showError(`Could not load ${tab} posts: ${res.error}`);
      }
      return true;
    },
    [request, showError]
  );

  const loadInitialPosts = useCallback(
    async (keyOverride?: string) => {
      if (busy) return;
      setBusy(true);
      setErrorBanner(null);
      setLoadingMsg("Loading folders and posts...");
      try {
        setPostsMap(new Map());
        setSelected(new Set());
        setActiveCursor("");
        setArchivedCursor("");
        const foldersData = await request<FoldersState>("/folders", keyOverride);
        applyFoldersState(foldersData);
        const okActive = await fetchPage("active", "", keyOverride);
        if (okActive) {
          await fetchPage("archived", "", keyOverride);
        }
      } catch (err) {
        if (!(err instanceof AuthLockError)) {
          showError(err instanceof Error ? err.message : "Failed to load posts.");
        }
      } finally {
        setLoadingMsg(null);
        setBusy(false);
      }
    },
    [busy, request, applyFoldersState, fetchPage, showError]
  );

  const openArchiveDashboard = useCallback(
    async (keyOverride?: string) => {
      setScreen("dashboard");
      await loadInitialPosts(keyOverride);
    },
    [loadInitialPosts]
  );

  useEffect(() => {
    if (!initialKey) return;
    verifySessionLogin(false, initialKey)
      .then(() => openArchiveDashboard(initialKey))
      .catch(() => lockApp("", true));
    // Run once on initial mount when a stored API key exists.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleAuthenticate = async (key: string) => {
    setAuthError("");
    try {
      await verifySessionLogin(true, key);
      localStorage.setItem(STORAGE_KEY, key);
      setApiKey(key);
      await openArchiveDashboard(key);
    } catch (err) {
      lockApp(
        err instanceof Error ? err.message : "Authentication failed.",
        false
      );
    }
  };

  const handleGoToDashboardFromLanding = async () => {
    if (apiKey) {
      try {
        await verifySessionLogin(false);
        await openArchiveDashboard();
      } catch {
        setAuthError("");
        setScreen("auth");
      }
      return;
    }
    setAuthError("");
    setScreen("auth");
  };

  const visiblePosts = useMemo(() => {
    const merged = new Map<string, MediaItem>();
    if (openFolderId) {
      for (const [pk, fid] of Object.entries(assignments)) {
        if (fid === openFolderId && postsMeta[pk]) {
          merged.set(pk, postsMeta[pk]);
        }
      }
      for (const [pk, item] of postsMap.entries()) {
        if (assignments[pk] === openFolderId) {
          merged.set(pk, item);
        }
      }
    } else {
      for (const [pk, item] of postsMap.entries()) {
        if (!assignments[pk]) {
          merged.set(pk, item);
        }
      }
    }

    const list = Array.from(merged.values()).filter((p) => {
      if (filter === "active") return !p.archived;
      if (filter === "archived") return p.archived;
      return true;
    });
    if (openFolderId) {
      const orderArr = folderOrders[openFolderId] || [];
      const orderIndex = new Map<string, number>();
      orderArr.forEach((pk, idx) => orderIndex.set(pk, idx));
      list.sort((a, b) => {
        const ia = orderIndex.get(a.pk);
        const ib = orderIndex.get(b.pk);
        if (ia !== undefined && ib !== undefined) return ia - ib;
        if (ia !== undefined) return -1;
        if (ib !== undefined) return 1;
        return (b.taken_at || "").localeCompare(a.taken_at || "");
      });
    } else {
      list.sort((a, b) => (b.taken_at || "").localeCompare(a.taken_at || ""));
    }
    return list;
  }, [openFolderId, assignments, postsMeta, postsMap, folderOrders, filter]);

  const allPostsCount = useMemo(() => {
    let active = 0;
    let archived = 0;
    for (const p of postsMap.values()) {
      if (p.archived) archived++;
      else active++;
    }
    return { active, archived };
  }, [postsMap]);

  const handleOpenFolder = async (folderId: string) => {
    const folder = folders.find((f) => f.id === folderId);
    setOpenFolderId(folderId);
    setSelected(new Set());
    setLoadingMsg(`Opening ${folder ? folder.name : ""}...`);
    try {
      const data = await request<FoldersState>("/folders");
      applyFoldersState(data);
    } catch (err) {
      if (!(err instanceof AuthLockError)) {
        showError(err instanceof Error ? err.message : "Failed to open folder.");
      }
    } finally {
      setLoadingMsg(null);
    }
  };

  const handleBatchAction = async (
    endpoint: "/unarchive" | "/archive",
    ids: string[],
    label: string
  ) => {
    if (!ids.length || busy) return;
    setBusy(true);
    setErrorBanner(null);

    const chunks: string[][] = [];
    for (let i = 0; i < ids.length; i += BATCH_LIMIT) {
      chunks.push(ids.slice(i, i + BATCH_LIMIT));
    }

    let doneCount = 0;
    let failedCount = 0;
    let skippedCount = 0;
    let abortedReason: string | null = null;
    const isArchiving = endpoint === "/archive";

    try {
      for (let i = 0; i < chunks.length; i++) {
        setLoadingMsg(
          `${label}: batch ${i + 1} of ${chunks.length} (${chunks[i].length} posts)...`
        );
        const res = await request<UnarchiveResponse>(endpoint, undefined, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ post_ids: chunks[i] }),
        });

        const doneIds = new Set<string>();
        for (const r of res.results || []) {
          if (r.status === "done") {
            doneCount++;
            doneIds.add(r.id);
          } else if (r.status === "skipped") {
            skippedCount++;
          } else {
            failedCount++;
          }
        }

        if (doneIds.size > 0) {
          setPostsMap((prev) => {
            const next = new Map(prev);
            for (const id of doneIds) {
              const item = next.get(id);
              if (item) next.set(id, { ...item, archived: isArchiving });
            }
            return next;
          });
          setPostsMeta((prev) => {
            const next = { ...prev };
            for (const id of doneIds) {
              if (next[id]) next[id] = { ...next[id], archived: isArchiving };
            }
            return next;
          });
          setSelected((prev) => {
            const next = new Set(prev);
            for (const id of doneIds) next.delete(id);
            return next;
          });
        }

        if (res.aborted) {
          abortedReason = res.abort_reason || "aborted";
          break;
        }
      }

      if (abortedReason) {
        showError(
          `${label} aborted (${abortedReason}). Done: ${doneCount}, Failed: ${failedCount}, Skipped: ${skippedCount}.`,
          abortedReason === "session_invalid"
        );
      } else if (failedCount > 0) {
        showError(
          `${label} finished with errors. Done: ${doneCount}, Failed: ${failedCount}.`
        );
      } else {
        showToast(`${label} finished (${doneCount} done).`);
      }
    } catch (err) {
      if (!(err instanceof AuthLockError)) {
        showError(
          `${label} error: ${err instanceof Error ? err.message : "Unknown error"}`
        );
      }
    } finally {
      setLoadingMsg(null);
      setBusy(false);
    }
  };

  const handleSaveFolder = async (name: string) => {
    const isRename = Boolean(editingFolderId);
    const url = isRename
      ? `/folders/${encodeURIComponent(editingFolderId!)}`
      : "/folders";
    const data = await request<FoldersState>(url, undefined, {
      method: isRename ? "PATCH" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    applyFoldersState(data);
    setFolderModalOpen(false);
    showToast(isRename ? `Renamed to "${name}".` : `Created folder "${name}".`);
  };

  const handleDeleteFolder = async () => {
    const current = folders.find((f) => f.id === openFolderId);
    if (
      !current ||
      !window.confirm(`Delete folder "${current.name}"? Posts stay on Instagram.`)
    ) {
      return;
    }
    setLoadingMsg("Deleting folder...");
    try {
      const data = await request<FoldersState>(
        `/folders/${encodeURIComponent(current.id)}`,
        undefined,
        { method: "DELETE" }
      );
      setOpenFolderId(null);
      applyFoldersState(data);
      showToast(`Deleted "${current.name}".`);
    } catch (err) {
      if (!(err instanceof AuthLockError)) {
        showError(
          err instanceof Error ? err.message : "Failed to delete folder."
        );
      }
    } finally {
      setLoadingMsg(null);
    }
  };

  const handleMoveToFolder = async (targetId: string | null) => {
    const ids = Array.from(selected);
    if (!ids.length) return;
    if (folders.length === 0) {
      showToast("Create a folder first using '+ New Folder'.");
      return;
    }
    if (targetId === null && !openFolderId) return;

    const meta = ids
      .map((pk) => postsMap.get(pk) || postsMeta[pk])
      .filter((item): item is MediaItem => Boolean(item));

    setBusy(true);
    setLoadingMsg("Moving posts...");
    try {
      const data = await request<FoldersState>("/folders/move", undefined, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          folder_id: targetId,
          post_ids: ids,
          posts_meta: meta,
        }),
      });
      applyFoldersState(data);
      setSelected(new Set());
      const targetName = folders.find((f) => f.id === targetId)?.name || "";
      showToast(
        targetId
          ? `Moved ${ids.length} post(s) to "${targetName}".`
          : `Removed ${ids.length} post(s) from folder.`
      );
    } catch (err) {
      if (!(err instanceof AuthLockError)) {
        showError(err instanceof Error ? err.message : "Failed to move posts.");
      }
    } finally {
      setLoadingMsg(null);
      setBusy(false);
    }
  };

  const handleLoadMore = async (tab: "active" | "archived") => {
    const cursor = tab === "active" ? activeCursor : archivedCursor;
    if (busy || !cursor) return;
    setBusy(true);
    setLoadingMsg(`Loading more ${tab} posts...`);
    try {
      await fetchPage(tab, cursor);
    } catch (err) {
      if (!(err instanceof AuthLockError)) {
        showError(err instanceof Error ? err.message : "Failed to load more.");
      }
    } finally {
      setLoadingMsg(null);
      setBusy(false);
    }
  };

  const handleReorderFolder = async (folderId: string, orderedPks: string[]) => {
    setFolderOrders((prev) => ({ ...prev, [folderId]: orderedPks }));
    try {
      const data = await request<FoldersState>(
        `/folders/${encodeURIComponent(folderId)}/order`,
        undefined,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ post_ids: orderedPks }),
        }
      );
      applyFoldersState(data);
    } catch (err) {
      if (!(err instanceof AuthLockError)) {
        showError(
          err instanceof Error ? err.message : "Failed to save post order."
        );
      }
    }
  };

  const handleSaveAlphabetSettings = async (folderIds: string[]) => {
    const data = await request<FoldersState>("/settings/alphabet", undefined, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ alphabet_folder_ids: folderIds }),
    });
    applyFoldersState(data);
    setAlphabetModalOpen(false);
    showToast(`Saved ${folderIds.length} alphabet folder slot(s).`);
  };

  const handleSaveSession = async (mode: SessionMode, val: string) => {
    const res = await request<SessionUpdateResponse>("/session", undefined, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(
        mode === "cookie" ? { session_cookie: val } : { session_b64: val }
      ),
    });
    setSessionModalOpen(false);
    const who = res && res.username ? ` for @${res.username}` : "";
    showToast(`Session updated${who}. Refreshing posts...`);
    await loadInitialPosts();
  };

  const editingFolder = editingFolderId
    ? folders.find((f) => f.id === editingFolderId)
    : null;

  return (
    <>
      {screen === "not_found" && (
        <NotFoundGate onUnlockSecret={() => setScreen("landing")} />
      )}

      {screen === "landing" && (
        <LandingGate
          apiKey={apiKey}
          onGoToDashboard={handleGoToDashboardFromLanding}
        />
      )}

      {screen === "auth" && (
        <AuthGate error={authError} onAuthenticate={handleAuthenticate} />
      )}

      {screen === "dashboard" && (
        <Dashboard
          apiKey={apiKey}
          folders={folders}
          assignments={assignments}
          alphabetFolderIds={alphabetFolderIds}
          openFolderId={openFolderId}
          filter={filter}
          allPostsCount={allPostsCount}
          visiblePosts={visiblePosts}
          selected={selected}
          hasMoreActive={hasMoreActive}
          hasMoreArchived={hasMoreArchived}
          busy={busy}
          errorBanner={errorBanner}
          onFilterChange={setFilter}
          onOpenFolder={handleOpenFolder}
          onBackRoot={() => {
            setOpenFolderId(null);
            setSelected(new Set());
          }}
          onNewFolder={() => {
            setEditingFolderId(null);
            setFolderModalOpen(true);
          }}
          onRenameFolder={() => {
            if (!openFolderId) return;
            setEditingFolderId(openFolderId);
            setFolderModalOpen(true);
          }}
          onDeleteFolder={handleDeleteFolder}
          onOpenAlphabetSettings={() => setAlphabetModalOpen(true)}
          onReorderFolder={handleReorderFolder}
          onRefresh={() => loadInitialPosts()}
          onOpenSession={() => setSessionModalOpen(true)}
          onLock={() => lockApp("", true)}
          onToggleSelect={(pk) => {
            setSelected((prev) => {
              const next = new Set(prev);
              if (next.has(pk)) next.delete(pk);
              else next.add(pk);
              return next;
            });
          }}
          onSelectVisible={() => {
            setSelected((prev) => {
              const next = new Set(prev);
              for (const p of visiblePosts) next.add(p.pk);
              return next;
            });
          }}
          onClearSelection={() => setSelected(new Set())}
          onMoveToFolder={handleMoveToFolder}
          onBatchAction={handleBatchAction}
          onLoadMore={handleLoadMore}
        />
      )}

      <FolderModal
        open={folderModalOpen}
        initialName={editingFolder?.name ?? ""}
        isRename={Boolean(editingFolderId)}
        onClose={() => setFolderModalOpen(false)}
        onSave={handleSaveFolder}
      />

      <AlphabetSettingsModal
        open={alphabetModalOpen}
        folders={folders}
        alphabetFolderIds={alphabetFolderIds}
        onClose={() => setAlphabetModalOpen(false)}
        onSave={handleSaveAlphabetSettings}
      />

      <SessionModal
        open={sessionModalOpen}
        onClose={() => setSessionModalOpen(false)}
        onSave={handleSaveSession}
      />

      {loadingMsg && (
        <div
          id="loading-popup"
          className="loading-popup"
          role="status"
          aria-live="polite"
        >
          <div className="loading-box">
            <span className="spinner" aria-hidden="true" />
            <span id="loading-text">{loadingMsg}</span>
          </div>
        </div>
      )}

      {toastMsg && (
        <div id="toast" className="toast">
          {toastMsg}
        </div>
      )}
    </>
  );
}

export default App;
