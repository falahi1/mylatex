"""Detects edits made to project files by other programs (spec F.3)."""
import logging
import threading
from pathlib import Path

from watchfiles import Change, watch

from studio.api.events import EventHub
from studio.files.atomic import TMP_SUFFIX, hash_bytes
from studio.files.classify import classify
from studio.files.cloud import is_cloud_only
from studio.files.save import recent_writes

log = logging.getLogger(__name__)

_CHANGE_NAMES = {Change.added: "added", Change.modified: "modified", Change.deleted: "deleted"}
_RESTART_DELAY_S = 1.0


class _Watch:
    def __init__(self, hub: EventHub, project_id: str, root: Path) -> None:
        self.root = root
        self._hub = hub
        self._project_id = project_id
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name=f"watch-{project_id}", daemon=True
        )
        self._thread.start()

    def alive(self) -> bool:
        return self._thread.is_alive()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                if not self.root.is_dir():
                    self._missing()
                    return
                for changes in watch(
                    self.root, stop_event=self._stop, rust_timeout=2000,
                    yield_on_timeout=True, debounce=300,
                ):
                    if self._stop.is_set():
                        return
                    if not self.root.is_dir():
                        self._missing()
                        return
                    self._handle(changes)
                return
            except Exception:
                # For example, a name the Rust watcher can't decode. That batch of events is lost,
                # but the hash check at save still protects the file, so keep watching.
                log.exception("watcher for %s failed; restarting", self._project_id)
                self._stop.wait(_RESTART_DELAY_S)

    def _missing(self) -> None:
        self._hub.publish("project.missing", {"project_id": self._project_id})

    def _handle(self, changes) -> None:
        """Collapse a batch to one decision per path from the path's final state.

        os.replace (our own saves and most editors' saves) arrives as deleted + added for a
        path that still exists; that is a modification, not a deletion.
        """
        kinds: dict[Path, set[str]] = {}
        for change, raw in changes:
            kinds.setdefault(Path(raw), set()).add(_CHANGE_NAMES[change])
        tree_changed = False
        for path in sorted(kinds):
            try:
                rel = path.relative_to(self.root).as_posix()
            except ValueError:
                continue
            if path.name.endswith(TMP_SUFFIX) or classify(rel) == "generated":
                continue
            seen = kinds[path]
            if path.is_dir():
                tree_changed = tree_changed or bool(seen & {"added", "deleted"})
                continue
            if path.exists() and is_cloud_only(path):
                # "Free up space" reports modified, and reading would download the file straight
                # back [T]. Only an added or deleted file changes the tree.
                tree_changed = tree_changed or bool(seen & {"added", "deleted"})
                continue
            file_hash = None
            if path.exists():
                try:
                    file_hash = hash_bytes(path.read_bytes())
                except FileNotFoundError:
                    pass  # gone again: treated as deleted below
                except OSError:
                    log.warning("cannot read %s (locked?); skipping this batch", path)
                    continue
            if file_hash is None:
                kind = "deleted"
            elif seen == {"added"}:
                kind = "added"
            else:
                kind = "modified"  # includes deleted + added (replace) and modified
            if kind != "modified":
                tree_changed = True
            if file_hash is not None and recent_writes.was_own(path, file_hash):
                continue
            self._hub.publish(
                "file.changed",
                {"project_id": self._project_id, "path": rel, "hash": file_hash, "change": kind},
            )
        if tree_changed:
            self._hub.publish("file.tree_changed", {"project_id": self._project_id})

class WatchManager:
    def __init__(self, hub: EventHub, max_projects: int = 5) -> None:
        self._hub = hub
        self._max = max_projects
        self._lock = threading.Lock()
        self._watches: dict[str, _Watch] = {}  # insertion order = age

    def ensure(self, project_id: str, root: Path) -> None:
        root = Path(root).resolve()  # save_text notes resolved paths
        with self._lock:
            current = self._watches.get(project_id)
            if current is not None:
                if current.root == root and current.alive():
                    return
                self._watches.pop(project_id).stop()
            while len(self._watches) >= self._max:
                self._watches.pop(next(iter(self._watches))).stop()
            self._watches[project_id] = _Watch(self._hub, project_id, root)

    def stop(self, project_id: str) -> None:
        with self._lock:
            w = self._watches.pop(project_id, None)
        if w is not None:
            w.stop()

    def stop_all(self) -> None:
        with self._lock:
            ws, self._watches = list(self._watches.values()), {}
        for w in ws:
            w.stop()

    def watched(self) -> list[str]:
        with self._lock:
            return list(self._watches)