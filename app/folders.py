import json
import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from typing import Callable

import httpx

from app.config import Settings
from app.models import Folder, FoldersState, MediaItem

logger = logging.getLogger(__name__)

_FOLDERS_LOCK = threading.Lock()
_FOLDERS_REDIS_KEY = "ig_unarchive:folders_v1"

# Fallback store when Upstash Redis is not configured (primarily local dev/tests).
_MEMORY_STATE: dict | None = None


class FolderNotFoundError(Exception):
    """Raised when referencing a folder_id that does not exist."""


class DuplicateFolderError(Exception):
    """Raised when creating or renaming a folder to an existing name."""


def reset_memory_folders() -> None:
    """Clear in-memory folders state (used by tests)."""
    global _MEMORY_STATE
    with _FOLDERS_LOCK:
        _MEMORY_STATE = None


class UpstashFolderStore:
    """Read and write FoldersState JSON via Upstash Redis REST API."""

    def __init__(self, rest_url: str, rest_token: str, key: str = _FOLDERS_REDIS_KEY) -> None:
        self.rest_url = rest_url.rstrip("/")
        self.rest_token = rest_token
        self.key = key

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.rest_token}"}

    def load_raw(self) -> str | None:
        with httpx.Client(timeout=10.0) as http:
            resp = http.post(
                self.rest_url,
                headers=self._headers(),
                json=["GET", self.key],
            )
            resp.raise_for_status()
            result = resp.json().get("result")
        return result if isinstance(result, str) and result.strip() else None

    def save_raw(self, payload: str) -> None:
        with httpx.Client(timeout=10.0) as http:
            resp = http.post(
                self.rest_url,
                headers=self._headers(),
                json=["SET", self.key, payload],
            )
            resp.raise_for_status()


def _make_folder_store(
    settings: Settings,
    store_factory: Callable[[Settings], UpstashFolderStore] | None = None,
) -> UpstashFolderStore | None:
    if store_factory is not None:
        return store_factory(settings)
    if settings.has_upstash:
        return UpstashFolderStore(
            settings.upstash_redis_rest_url or "",
            settings.upstash_redis_rest_token or "",
        )
    return None


def _load_state_unlocked(
    settings: Settings,
    store: UpstashFolderStore | None,
) -> FoldersState:
    if store is not None:
        raw = store.load_raw()
        if not raw:
            return FoldersState(persistent=True)
        data = json.loads(raw)
        state = FoldersState.model_validate(data)
        state.persistent = True
        return state

    if _MEMORY_STATE is None:
        return FoldersState(persistent=False)
    state = FoldersState.model_validate(_MEMORY_STATE)
    state.persistent = False
    return state


def _save_state_unlocked(
    state: FoldersState,
    store: UpstashFolderStore | None,
) -> FoldersState:
    global _MEMORY_STATE
    payload_dict = state.model_dump(exclude={"persistent"})
    if store is not None:
        store.save_raw(json.dumps(payload_dict, separators=(",", ":")))
        state.persistent = True
    else:
        _MEMORY_STATE = payload_dict
        state.persistent = False
    return state


def _trim_media_meta(item: MediaItem) -> MediaItem:
    """Keep folder post metadata compact."""
    return item.model_copy(update={"caption": (item.caption or "")[:140]})


def get_folders_state(
    settings: Settings,
    store_factory: Callable[[Settings], UpstashFolderStore] | None = None,
) -> FoldersState:
    """Return the current folders, post assignments, and cached post metadata."""
    store = _make_folder_store(settings, store_factory=store_factory)
    with _FOLDERS_LOCK:
        return _load_state_unlocked(settings, store)


def create_folder(
    name: str,
    settings: Settings,
    store_factory: Callable[[Settings], UpstashFolderStore] | None = None,
) -> FoldersState:
    """Create a new uniquely named folder."""
    store = _make_folder_store(settings, store_factory=store_factory)
    with _FOLDERS_LOCK:
        state = _load_state_unlocked(settings, store)
        if any(f.name.lower() == name.lower() for f in state.folders):
            raise DuplicateFolderError(f"Folder '{name}' already exists")
        folder = Folder(
            id=uuid.uuid4().hex[:10],
            name=name,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        state.folders.append(folder)
        return _save_state_unlocked(state, store)


def rename_folder(
    folder_id: str,
    new_name: str,
    settings: Settings,
    store_factory: Callable[[Settings], UpstashFolderStore] | None = None,
) -> FoldersState:
    """Rename an existing folder."""
    store = _make_folder_store(settings, store_factory=store_factory)
    with _FOLDERS_LOCK:
        state = _load_state_unlocked(settings, store)
        target = next((f for f in state.folders if f.id == folder_id), None)
        if target is None:
            raise FolderNotFoundError("Folder not found")
        if any(
            f.id != folder_id and f.name.lower() == new_name.lower()
            for f in state.folders
        ):
            raise DuplicateFolderError(f"Folder '{new_name}' already exists")
        target.name = new_name
        return _save_state_unlocked(state, store)


def delete_folder(
    folder_id: str,
    settings: Settings,
    store_factory: Callable[[Settings], UpstashFolderStore] | None = None,
) -> FoldersState:
    """Delete a folder and unfile any posts assigned to it."""
    store = _make_folder_store(settings, store_factory=store_factory)
    with _FOLDERS_LOCK:
        state = _load_state_unlocked(settings, store)
        before = len(state.folders)
        state.folders = [f for f in state.folders if f.id != folder_id]
        if len(state.folders) == before:
            raise FolderNotFoundError("Folder not found")
        removed_pks = [pk for pk, fid in state.assignments.items() if fid == folder_id]
        for pk in removed_pks:
            state.assignments.pop(pk, None)
            state.posts_meta.pop(pk, None)
        state.folder_orders.pop(folder_id, None)
        state.alphabet_folder_ids = [
            fid for fid in state.alphabet_folder_ids if fid != folder_id
        ]
        return _save_state_unlocked(state, store)


def move_posts_to_folder(
    folder_id: str | None,
    post_ids: list[str],
    posts_meta: list[MediaItem],
    settings: Settings,
    store_factory: Callable[[Settings], UpstashFolderStore] | None = None,
) -> FoldersState:
    """Assign posts to a folder (or remove from any folder when folder_id is None)."""
    store = _make_folder_store(settings, store_factory=store_factory)
    with _FOLDERS_LOCK:
        state = _load_state_unlocked(settings, store)
        if folder_id is not None and not any(f.id == folder_id for f in state.folders):
            raise FolderNotFoundError("Target folder not found")

        meta_by_pk = {m.pk: _trim_media_meta(m) for m in posts_meta}
        for pk in post_ids:
            old_fid = state.assignments.get(pk)
            if old_fid and old_fid != folder_id and old_fid in state.folder_orders:
                state.folder_orders[old_fid] = [
                    item for item in state.folder_orders[old_fid] if item != pk
                ]
            if folder_id is None:
                state.assignments.pop(pk, None)
                state.posts_meta.pop(pk, None)
            else:
                state.assignments[pk] = folder_id
                order_list = state.folder_orders.setdefault(folder_id, [])
                if pk not in order_list:
                    order_list.append(pk)
                if pk in meta_by_pk:
                    state.posts_meta[pk] = meta_by_pk[pk]
        return _save_state_unlocked(state, store)


def _ordered_pks_for_folder(state: FoldersState, folder_id: str) -> list[str]:
    """Return all post PKs assigned to folder_id in their persisted order."""
    assigned_set = {pk for pk, fid in state.assignments.items() if fid == folder_id}
    ordered: list[str] = []
    seen: set[str] = set()
    for pk in state.folder_orders.get(folder_id, []):
        if pk in assigned_set and pk not in seen:
            seen.add(pk)
            ordered.append(pk)
    for pk, fid in state.assignments.items():
        if fid == folder_id and pk not in seen:
            seen.add(pk)
            ordered.append(pk)
    return ordered


def reorder_folder_posts(
    folder_id: str,
    post_ids: list[str],
    settings: Settings,
    store_factory: Callable[[Settings], UpstashFolderStore] | None = None,
) -> FoldersState:
    """Persist a custom post order (index 0=A..25=Z) for a folder."""
    store = _make_folder_store(settings, store_factory=store_factory)
    with _FOLDERS_LOCK:
        state = _load_state_unlocked(settings, store)
        if not any(f.id == folder_id for f in state.folders):
            raise FolderNotFoundError("Folder not found")

        assigned_set = {pk for pk, fid in state.assignments.items() if fid == folder_id}
        ordered: list[str] = []
        seen: set[str] = set()
        for pk in post_ids:
            if pk in assigned_set and pk not in seen:
                seen.add(pk)
                ordered.append(pk)
        for pk in _ordered_pks_for_folder(state, folder_id):
            if pk not in seen:
                seen.add(pk)
                ordered.append(pk)

        state.folder_orders[folder_id] = ordered
        return _save_state_unlocked(state, store)


def update_alphabet_folders(
    folder_ids: list[str],
    settings: Settings,
    store_factory: Callable[[Settings], UpstashFolderStore] | None = None,
) -> FoldersState:
    """Assign up to 15 ordered folder IDs for letter positions 1..15."""
    store = _make_folder_store(settings, store_factory=store_factory)
    with _FOLDERS_LOCK:
        state = _load_state_unlocked(settings, store)
        valid_ids = {f.id for f in state.folders}
        for fid in folder_ids:
            if fid not in valid_ids:
                raise FolderNotFoundError(f"Folder not found: {fid}")
        state.alphabet_folder_ids = list(dict.fromkeys(folder_ids))[:15]
        return _save_state_unlocked(state, store)


def normalize_search_word(word: str) -> str:
    """Strip spaces/non-letters, uppercase, and cap at 15 characters."""
    return re.sub(r"[^A-Za-z]", "", word or "").upper()[:15]


def resolve_word_post_ids(
    word: str,
    settings: Settings,
    store_factory: Callable[[Settings], UpstashFolderStore] | None = None,
) -> tuple[str, list[str]]:
    """Map each letter of the normalized word to the corresponding post PK in folder i."""
    normalized = normalize_search_word(word)
    if not normalized:
        return "", []

    store = _make_folder_store(settings, store_factory=store_factory)
    with _FOLDERS_LOCK:
        state = _load_state_unlocked(settings, store)
        post_ids: list[str] = []
        seen: set[str] = set()
        for idx, ch in enumerate(normalized):
            if idx >= len(state.alphabet_folder_ids):
                break
            fid = state.alphabet_folder_ids[idx]
            ordered = _ordered_pks_for_folder(state, fid)
            letter_idx = ord(ch) - ord("A")
            if 0 <= letter_idx < len(ordered):
                pk = ordered[letter_idx]
                if pk not in seen:
                    seen.add(pk)
                    post_ids.append(pk)
        return normalized, post_ids


def sync_folder_archive_status(
    post_ids: list[str],
    archived: bool,
    settings: Settings,
    store_factory: Callable[[Settings], UpstashFolderStore] | None = None,
) -> None:
    """Update cached archived flag for any foldered posts after archive/unarchive."""
    if not post_ids:
        return
    store = _make_folder_store(settings, store_factory=store_factory)
    with _FOLDERS_LOCK:
        try:
            state = _load_state_unlocked(settings, store)
        except Exception as exc:
            logger.warning("Failed to load folders state for status sync (%s)", type(exc).__name__)
            return
        changed = False
        for pk in post_ids:
            meta = state.posts_meta.get(pk)
            if meta is not None and meta.archived != archived:
                meta.archived = archived
                changed = True
        if changed:
            try:
                _save_state_unlocked(state, store)
            except Exception as exc:
                logger.warning("Failed to save synced folder status (%s)", type(exc).__name__)

