from __future__ import annotations

import os
import stat

import pytest

from app import storage


def test_private_creation_and_repeated_sidecar_hardening(tmp_path):
    directory = tmp_path / "runtime"
    directory.mkdir(mode=0o775)
    directory.chmod(0o775)
    path = directory / "app.db"
    path.write_bytes(b"")
    for suffix in ("", "-wal", "-shm", "-journal"):
        file = directory / ("app.db" + suffix)
        file.touch()
        file.chmod(0o644)
    (directory / ".gitkeep").touch()
    assert storage.prepare_database_path(path) == path
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    for suffix in ("", "-wal", "-shm", "-journal"):
        assert stat.S_IMODE((directory / ("app.db" + suffix)).stat().st_mode) == 0o600
    assert storage.prepare_database_path(path, create=False) == path


def test_creates_private_leaf_without_changing_existing_ancestors(tmp_path):
    ancestor = tmp_path / "shared"
    ancestor.mkdir(mode=0o755)
    ancestor.chmod(0o755)
    path = ancestor / "private" / "app.db"
    storage.prepare_database_path(path)
    assert stat.S_IMODE(ancestor.stat().st_mode) == 0o755
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_shared_parent_is_refused_without_permission_changes(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o755)
    (shared / "unrelated.txt").write_text("preserve")
    with pytest.raises(storage.StorageError, match="unrelated"):
        storage.prepare_database_path(shared / "app.db")
    assert stat.S_IMODE(shared.stat().st_mode) == 0o755
    assert not (shared / "app.db").exists()


@pytest.mark.parametrize("location", ["database", "wal", "directory"])
def test_symlink_targets_are_never_followed_or_chmodded(tmp_path, location):
    target = tmp_path / "unrelated"
    target.write_text("preserve")
    target.chmod(0o640)
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    path = private / "app.db"
    if location == "directory":
        link = tmp_path / "linked"
        link.symlink_to(private, target_is_directory=True)
        path = link / "app.db"
    elif location == "database":
        path.symlink_to(target)
    else:
        (private / "app.db-wal").symlink_to(target)
    with pytest.raises(storage.StorageError):
        storage.prepare_database_path(path)
    assert target.read_text() == "preserve"
    assert stat.S_IMODE(target.stat().st_mode) == 0o640


def test_hard_links_and_nonregular_files_are_refused(tmp_path):
    target = tmp_path / "target.db"
    target.write_text("preserve")
    link = tmp_path / "linked.db"
    link.hardlink_to(target)
    with pytest.raises(storage.StorageError, match="hard links"):
        storage.prepare_database_path(link)
    fifo = tmp_path / "fifo.db"
    os.mkfifo(fifo)
    with pytest.raises(storage.StorageError, match="regular"):
        storage.prepare_database_path(fifo)


def test_wrong_owner_is_refused_without_permission_changes(tmp_path, monkeypatch):
    path = tmp_path / "app.db"
    path.write_text("preserve")
    path.chmod(0o644)
    monkeypatch.setattr(storage.os, "getuid", lambda: 999999)
    with pytest.raises(storage.StorageError, match="account"):
        storage.prepare_database_path(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o644


def test_read_only_validation_does_not_tighten_existing_files(tmp_path):
    path = tmp_path / "app.db"
    path.write_bytes(b"")
    path.chmod(0o644)
    with pytest.raises(storage.StorageError, match="private"):
        storage.validate_private_file(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    path.chmod(0o600)
    assert storage.validate_private_file(path) == path


def test_exclusive_outputs_and_parent_traversal_are_refused(tmp_path):
    path = tmp_path / "checkpoint.json"
    storage.create_private_file(path)
    with pytest.raises(storage.StorageError):
        storage.create_private_file(path)
    with pytest.raises(storage.StorageError, match="traversal"):
        storage.prepare_database_path(tmp_path / "missing" / ".." / "app.db")


def test_external_checkpoint_must_not_be_group_writable_or_a_symlink(tmp_path):
    path = tmp_path / "checkpoint.json"
    path.write_text("{}")
    path.chmod(0o644)
    assert storage.read_trusted_checkpoint(path) == b"{}"
    path.chmod(0o664)
    with pytest.raises(storage.StorageError, match="writable"):
        storage.read_trusted_checkpoint(path)
    path.chmod(0o600)
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(storage.StorageError):
        storage.read_trusted_checkpoint(link)
