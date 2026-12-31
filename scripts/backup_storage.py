"""Explicit retention for dated, automatic Source ID snapshots only."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
import gzip
from hashlib import sha256
import io
import os
from pathlib import Path
import re
import stat
import tempfile
import zlib

from atomic_io import atomic_write_json, load_json_state
from process_lock import VaultProcessLock, get_vault_lock_path
from workspace_paths import resolve_workspace_state_dir

_MAX_SIZE = 32 << 20
_DEFAULT = dict(days=7, automatic=False, last_run=None)


def _check(path, *, directory=False):
    """Reject redirected components and hard-linked files, including a stale lock."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR(info.st_mode) if directory else
                    stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise ValueError("Unsafe backup path. Check workspace links.")
    return True


def _local(path):
    for parent in reversed(path.parents):
        if not _check(parent, directory=True):
            return False
    return _check(path)


def _workspace(root):
    root = Path(root).absolute()
    if root == root.parent or ".." in root.parts:
        raise ValueError("Choose a local workspace.")
    _local(Path(get_vault_lock_path(root)))
    return root


def _config(root):
    return root / "scripts" / ".runtime" / "backup_retention.json"


def _options(days, automatic):
    if type(days) is not int or not 1 <= days <= 3650 or type(automatic) is not bool:
        raise ValueError("Choose between 1 and 3650 days and a valid backup setting.")


def _load(root):
    path = _config(root)
    if not _local(path):
        return _DEFAULT.copy()
    cfg = load_json_state(path, None, label="backup policy")
    if set(cfg) != set(_DEFAULT):
        raise ValueError("Check the backup policy.")
    _options(cfg["days"], cfg["automatic"])
    if cfg["last_run"] is not None:
        if not isinstance(cfg["last_run"], str):
            raise ValueError("Invalid backup policy date.")
        date.fromisoformat(cfg["last_run"])
    return cfg


def settings(root):
    cfg = _load(_workspace(root))
    return dict(days=cfg["days"], automatic=cfg["automatic"])


def disable(root):
    """Opt out without pruning, compressing, or inspecting any existing backup."""
    root = _workspace(root)
    with VaultProcessLock(root, "backup-policy"):
        cfg = _load(root)
        if cfg["automatic"]:
            atomic_write_json(_config(root), dict(cfg, automatic=False, last_run=None))
        return dict(status="ok", automatic=False, days=cfg["days"])


def _unpack(blob):
    if not blob.startswith(b"\x1f\x8b"):
        raise ValueError("Invalid compressed backup.")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(blob)) as stream:
            content = stream.read(_MAX_SIZE + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise ValueError("Damaged compressed backup. Restore a valid copy first.") from exc
    if len(content) > _MAX_SIZE:
        raise ValueError("Compressed backup exceeds the safety limit.")
    return content


def _read(path):
    if not _check(path):
        raise ValueError("Backup disappeared. Check the workspace.")
    with path.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        if size > _MAX_SIZE:
            raise ValueError("Backup exceeds the safety limit.")
        blob = stream.read(size + 1)
        if len(blob) != size:
            raise ValueError("Backup changed. Preview again.")
    return blob


def read_gzip(path):
    """Read the Markdown payload, checking size, UTF-8 and the gzip checksum."""
    return _unpack(_read(path)).decode("utf-8")


def _gzip(data):
    return gzip.compress(data, compresslevel=6, mtime=0)


def write_gzip(path, data, *, replace=False):
    """Publish only a verified, durable sibling. Leave the original on failure."""
    packed = _gzip(data)
    fd, tmp = tempfile.mkstemp(prefix=".a2t-save-", suffix=".md.gz", dir=path.parent)
    tmp = Path(tmp)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(packed)
            stream.flush()
            os.fsync(stream.fileno())
        if _unpack(_read(tmp)) != data:
            raise RuntimeError("Backup verification failed.")
        if _local(path) != replace:
            raise ValueError("Backup changed. Check the workspace.")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@dataclass(frozen=True)
class Snapshot:
    path: Path
    checksum: str
    size: int

    def read(self):
        if not _local(self.path):
            raise ValueError("Backup disappeared. Preview again.")
        data = _read(self.path)
        if sha256(data).hexdigest() != self.checksum:
            raise ValueError("Backup changed. Preview again.")
        return data

    def discard(self):
        self.read()
        self.path.unlink()


def _groups(root, days, today):
    state = resolve_workspace_state_dir(os.path.dirname(__file__), root)
    base = Path(state) / "source_id_backups" / "automatic"
    groups = defaultdict(list)
    skipped = 0
    for folder in (*reversed(base.parents), base):
        if not _check(folder, directory=True):
            return groups, skipped
    for batch in sorted(base.iterdir()):
        if not re.fullmatch(r"[0-9]{8}_[0-9]{6}_[0-9]{6}", batch.name):
            skipped += 1
            continue
        try:
            day = datetime.strptime(batch.name, "%Y%m%d_%H%M%S_%f").date()
        except ValueError:
            skipped += 1
            continue
        if (today - day).days < days:
            continue
        logs = batch / "Daily_Logs"
        if not _check(batch, directory=True) or not _check(logs, directory=True):
            skipped += 1
            continue
        folders = [logs]
        for directory in folders:
            for path in sorted(directory.iterdir()):
                if directory == logs and re.fullmatch(r"[0-9]{4}-[0-9]{2}", path.name):
                    if _check(path, directory=True):
                        folders.append(path)
                    continue
                name = path.name.removesuffix(".gz")
                if (not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\.md", name)
                        or (directory != logs and directory.name != name[:7])):
                    skipped += 1
                    continue
                try:
                    date.fromisoformat(name[:-3])
                except ValueError:
                    skipped += 1
                    continue
                _check(path)
                groups[day, directory.relative_to(logs), name].append(path)
    return groups, skipped


def _pending(root):
    import recording_queue
    import visibility
    with recording_queue._database(root) as db:
        return bool(visibility.get(db, "job"))


def _plan(root, days, automatic, current):
    enabled = current["automatic"] if automatic is None else automatic
    _options(days, enabled)
    if _pending(root):
        raise ValueError("Finish the interrupted privacy cleanup before managing backups.")
    today = date.today()
    groups, skipped = _groups(root, days, today)
    signature = sha256(str((str(root), today, days, automatic, sorted(current.items()))).encode())
    operations = []
    reclaimed = compress = remove = 0
    for paths in groups.values():
        # Timestamped batches sort oldest first. A verified .gz left beside
        # its original by an interrupted run supersedes only an identical file.
        snapshots = []
        previous = None
        for path in paths:
            raw = _read(path)
            data = _unpack(raw) if path.suffix == ".gz" else raw
            data.decode("utf-8")
            if b"\x00" in data:
                raise ValueError("Invalid backup text.")
            if snapshots and snapshots[-1].path == path.with_suffix("") and previous != data:
                raise ValueError("The compressed backup differs from its original.")
            snap = Snapshot(path, sha256(raw).hexdigest(), len(raw))
            signature.update(str(path).encode() + b"\0" + snap.checksum.encode())
            snapshots.append(snap)
            previous = data
        keep = snapshots.pop()
        if not previous.strip():
            # A truncated or privacy-emptied snapshot is never justification
            # for retiring the last readable copy of the day.
            skipped += len(paths)
            continue
        shrink = 0
        if keep.path.suffix == ".md":
            shrink = max(0, keep.size - len(_gzip(previous)))
        if shrink or snapshots:
            operations.append((keep, snapshots, bool(shrink)))
            remove += len(snapshots)
            compress += bool(shrink)
            reclaimed += shrink + sum(item.size for item in snapshots)
    result = dict(status="ok", days=days, automatic=enabled, token=signature.hexdigest()[:24],
                  remove_count=remove, compress_count=compress, reclaim_bytes=reclaimed,
                  skipped_count=skipped)
    return result, operations, today


def preview(root, days=7, *, automatic=None):
    root = _workspace(root)
    return _plan(root, days, automatic, _load(root))[0]


def _execute(root, plan, persist):
    result, operations, today = plan
    directories = set()
    # Finish and verify every archive before pruning. If a write fails, all
    # originals remain and a later preview recognizes the verified siblings.
    for keep, _, compress in operations:
        data = keep.read()
        if compress:
            dest = keep.path.with_suffix(".md.gz")
            write_gzip(dest, data)
            if _unpack(_read(dest)) != data:
                raise RuntimeError("Backup verification failed.")
    for keep, old, compress in operations:
        data = keep.read()
        if compress:
            dest = keep.path.with_suffix(".md.gz")
            if _unpack(_read(dest)) != data:
                raise RuntimeError("Backup changed before cleanup.")
            keep.discard()
        for item in old:
            item.discard()
            directories.add(item.path.parent)
    # Only remove emptied folders that held managed snapshots.
    for folder in directories:
        while folder.name != "automatic":
            try:
                folder.rmdir()
            except OSError:
                break
            folder = folder.parent
    if persist:
        _local(_config(root))
        atomic_write_json(_config(root), dict(days=result["days"], automatic=result["automatic"],
                                              last_run=today.isoformat()))
    return result


def apply(root, token, days=7, *, automatic=None):
    root = _workspace(root)
    with VaultProcessLock(root, "backup-cleanup"):
        plan = _plan(root, days, automatic, _load(root))
        if not token or token != plan[0]["token"]:
            raise ValueError("Backups or settings changed. Preview again.")
        return _execute(root, plan, persist=automatic is not None)


def maintain(root):
    """Run at most once per day after explicit opt-in. Caller owns the vault lock."""
    root = _workspace(root)
    cfg = _load(root)
    if (not cfg["automatic"] or cfg["last_run"] and date.fromisoformat(cfg["last_run"]) >= date.today()
            or _pending(root)):
        return None
    return _execute(root, _plan(root, cfg["days"], True, cfg), persist=True)
