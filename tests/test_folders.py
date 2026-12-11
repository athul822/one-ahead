import pytest

from app.config import Settings
from app.folders import (
    DuplicateFolderError,
    FolderNotFoundError,
    create_folder,
    delete_folder,
    get_folders_state,
    move_posts_to_folder,
    rename_folder,
    sync_folder_archive_status,
)
from app.models import MediaItem


def _sample_media(pk: str, archived: bool = True) -> MediaItem:
    return MediaItem(
        pk=pk,
        id=f"{pk}_42",
        code=f"code_{pk}",
        media_type=1,
        product_type="feed",
        thumbnail_url=None,
        caption="Test caption",
        taken_at="2025-01-01T00:00:00Z",
        archived=archived,
        permalink=f"https://www.instagram.com/p/code_{pk}/",
    )


def test_folder_lifecycle_in_memory(test_settings: Settings):
    empty = get_folders_state(test_settings)
    assert empty.folders == []
    assert empty.persistent is False

    created = create_folder("Travel", test_settings)
    assert len(created.folders) == 1
    fid = created.folders[0].id
    assert created.folders[0].name == "Travel"

    with pytest.raises(DuplicateFolderError):
        create_folder("travel", test_settings)

    renamed = rename_folder(fid, "Summer Trips", test_settings)
    assert renamed.folders[0].name == "Summer Trips"

    moved = move_posts_to_folder(
        folder_id=fid,
        post_ids=["101", "102"],
        posts_meta=[_sample_media("101", archived=True)],
        settings=test_settings,
    )
    assert moved.assignments == {"101": fid, "102": fid}
    assert moved.posts_meta["101"].archived is True

    sync_folder_archive_status(["101"], archived=False, settings=test_settings)
    synced = get_folders_state(test_settings)
    assert synced.posts_meta["101"].archived is False

    unfiled = move_posts_to_folder(
        folder_id=None,
        post_ids=["102"],
        posts_meta=[],
        settings=test_settings,
    )
    assert unfiled.assignments == {"101": fid}

    deleted = delete_folder(fid, test_settings)
    assert deleted.folders == []
    assert deleted.assignments == {}
    assert deleted.posts_meta == {}

    with pytest.raises(FolderNotFoundError):
        delete_folder(fid, test_settings)


def test_folder_upstash_persistence(test_settings: Settings):
    storage = {"raw": None}

    class FakeStore:
        def load_raw(self):
            return storage["raw"]

        def save_raw(self, payload: str):
            storage["raw"] = payload

    s1 = create_folder("Keep", test_settings, store_factory=lambda _cfg: FakeStore())
    assert s1.persistent is True
    assert storage["raw"] is not None

    fid = s1.folders[0].id
    move_posts_to_folder(
        folder_id=fid,
        post_ids=["999"],
        posts_meta=[_sample_media("999", archived=True)],
        settings=test_settings,
        store_factory=lambda _cfg: FakeStore(),
    )

    reloaded = get_folders_state(test_settings, store_factory=lambda _cfg: FakeStore())
    assert reloaded.persistent is True
    assert reloaded.assignments == {"999": fid}
    assert reloaded.posts_meta["999"].code == "code_999"

