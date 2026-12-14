import hashlib
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path

from studio.build import winacl
from studio.build.outputs import _MAX_OUT
from studio.errors import AppDataNotWritable, BuildFolderUnset, StudioError
from studio.files.atomic import atomic_write_bytes


@dataclass(frozen=True)
class AppPaths:
    root: Path  # the program folder: only read, for the notices about folders older versions left there
    data: Path
    output_root: Path | None  # the build root (build_root); None when the fallback was refused
    drafts: Path
    history: Path
    logs: Path
    previews: Path
    db_file: Path
    backups: Path
    session_file: Path
    marker_file: Path
    lock_file: Path
    instance_file: Path
    port_file: Path
    session_key_file: Path
    agent_key_file: Path
    build_root_reason: str | None = None  # why output_root is not data\builds (build_root), else None
    links: Path | None = None  # where a build's link to a non-ANSI-named project goes (link_root); None: refused


def default_data_dir() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "LocalLaTeXStudio"


# Room left under the build root for \<slug>\<subfolders> within outputs.py's _MAX_OUT.
_MAX_BUILD_ROOT = _MAX_OUT - 80


def _same_path(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


_FALLBACK_REASONS = ("not ascii", "too long")


def _is_real_folder(folder: Path) -> bool:
    """A folder with no link or junction on the way (resolve() follows any). OSError when it can't be read."""
    return (not folder.is_symlink() and not folder.is_junction() and folder.is_dir()
            and _same_path(folder.resolve(), folder))


def _is_ours(folder: Path) -> bool:
    """A real folder owned by the current user, or by the owner this process gives what it creates
    (BUILTIN\\Administrators when it runs elevated)."""
    try:
        return (_is_real_folder(folder)
                and winacl.owner_sid(folder) in (winacl.current_user_sid(), winacl.default_owner_sid()))
    except OSError:
        return False


def usable_build_folder(paths: "AppPaths", setting_value: str | None) -> Path:
    """The general.output_root value as the folder to build in or clear. Refused (BuildFolderUnset) when there
    is none, or when it is the shared ProgramData fallback and that is no longer a folder of this user's: it is
    checked again before each build and each removal, not only at start-up."""
    if setting_value is None:
        raise BuildFolderUnset("Choose a Build folder in Settings > General before building")
    folder = Path(setting_value)
    if (paths.build_root_reason in _FALLBACK_REASONS and paths.output_root is not None
            and _same_path(folder, paths.output_root) and not _is_ours(folder)):
        raise BuildFolderUnset("The build folder is no longer yours. Choose a Build folder in Settings > General",
                               {"reason": "not yours", "path": str(folder)})
    return folder


def build_root(data: Path) -> tuple[Path | None, str | None]:
    """Where builds go (spec 5.2), and why it isn't data\\builds when it isn't.

    data\\builds when that path is ASCII (latexmk/Perl and Biber need it) and short enough; else
    %PROGRAMDATA%\\LocalLaTeXStudio\\builds\\<12 hex of sha256(user SID)>, made owner-only when it is created.
    An existing fallback folder that is a link or junction (or lies under one), or that another user owns,
    is refused: (None, "not yours"), and Settings asks for a Build folder.
    """
    return _app_folder(data, "builds")


def link_root(data: Path) -> tuple[Path | None, str | None]:
    """Where a build's link to a project folder Perl cannot reach goes (build/links.py): data\\links, or
    %PROGRAMDATA%\\LocalLaTeXStudio\\links\\<12 hex of sha256(user SID)>, by the same rule as build_root."""
    return _app_folder(data, "links")


def links_in_app_data(paths: "AppPaths") -> bool:
    """The links folder is the user's own data\\links, not the shared ProgramData fallback."""
    return paths.links is not None and _same_path(paths.links, Path(paths.data) / "links")


def _app_folder(data: Path, name: str) -> tuple[Path | None, str | None]:
    usual = Path(data) / name
    if str(usual).isascii() and len(str(usual)) <= _MAX_BUILD_ROOT:
        return usual, None
    reason = "not ascii" if not str(usual).isascii() else "too long"
    try:
        sid = winacl.current_user_sid()
        base = Path(os.environ.get("PROGRAMDATA") or r"C:\ProgramData")
        folder = base / "LocalLaTeXStudio" / name / hashlib.sha256(sid.encode("utf-8")).hexdigest()[:12]
        if not str(folder).isascii():  # its length is checked at build time (check_path_limits)
            return None, "not available"
        if os.path.lexists(folder):
            if not _is_ours(folder):
                return None, "not yours"
            winacl.make_owner_only(folder)  # again: closes a folder left with an inherited DACL
            return folder, reason
        folder.parent.mkdir(parents=True, exist_ok=True)
        if not _same_path(folder.parent.resolve(), folder.parent):
            return None, "not yours"
        folder.mkdir()
        try:
            winacl.make_owner_only(folder)
        except OSError:
            folder.rmdir()
            raise
    except OSError:
        return None, "not available"
    return folder, reason


def instance_file(data: Path) -> Path:
    """The running backend's port and token; the `mylatex` command reads it without working out the build root."""
    return Path(data) / "instance.json"


BUILD_ROOT_MIGRATED = "build-root-migrated"  # in the data folder; holds the stored output folder it replaced


def migrated_output_root(paths: AppPaths) -> Path | None:
    """The output folder an earlier version had stored, as remembered by the one-time migration, if any."""
    try:
        text = (paths.data / BUILD_ROOT_MIGRATED).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return Path(text) if text else None


def legacy_output_folders(paths: AppPaths) -> list[Path]:
    """Where earlier versions put their PDFs: the stored folder first, then `<program folder>\\Compiled PDFs`.
    The app never deletes anything there (spec 5.2: they may hold PDFs the user relies on)."""
    stored = migrated_output_root(paths)
    return ([stored] if stored is not None else []) + [paths.root / "Compiled PDFs"]


def default_paths(root: Path, data: Path | None = None) -> AppPaths:
    """data defaults to root/data: for tests; the app passes default_data_dir()."""
    data = data if data is not None else root / "data"
    output_root, reason = build_root(data)
    return AppPaths(
        root=root,
        data=data,
        output_root=output_root,
        build_root_reason=reason,
        links=link_root(data)[0],
        drafts=data / "drafts",
        history=data / "history",
        logs=data / "logs",
        previews=data / "previews",
        db_file=data / "app.db",
        backups=data / "backups",
        session_file=data / "session.json",
        marker_file=data / "running.marker",
        lock_file=data / "instance.lock",
        instance_file=instance_file(data),
        port_file=data / "last_port.txt",
        session_key_file=data / "session.key",
        agent_key_file=data / "agent.key",
    )


def ensure_dirs(paths: AppPaths) -> None:
    for d in (paths.root, paths.data, paths.output_root, paths.drafts, paths.history, paths.logs, paths.previews,
              paths.backups):
        if d is not None:
            d.mkdir(parents=True, exist_ok=True)


def check_writable(paths: AppPaths) -> None:
    probe = paths.data / ".write-probe"
    try:
        atomic_write_bytes(probe, b"")
        probe.unlink()
    except (OSError, StudioError) as e:  # atomic_write_bytes raises StudioError subclasses
        raise AppDataNotWritable(f"Cannot write the data folder: {paths.data}", {"path": str(paths.data)}) from e


_SESSION_KEY = re.compile(r"[A-Za-z0-9_-]{43,}")


def load_session_key(paths: AppPaths, token: str) -> str:
    """The session cookie value, kept in the data folder so a window left open survives a restart.

    Random and independent of the launch token. Made when the file is missing, unreadable or malformed.
    """
    try:
        stored = paths.session_key_file.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        stored = ""
    if _SESSION_KEY.fullmatch(stored) and stored != token:
        return stored
    key = secrets.token_urlsafe(32)
    try:
        atomic_write_bytes(paths.session_key_file, key.encode("ascii"))
    except (OSError, StudioError):
        pass  # this run still works; a window left open will not survive the next restart
    return key


def load_agent_key(paths: AppPaths, *forbidden: str) -> str:
    """The agent token, kept in the data folder so the `mylatex` bridge survives a restart.

    Same rules as load_session_key: random, made when the file is missing, unreadable or malformed. Never equal
    to any of `forbidden` (the launch token and the session key), so none of the three opens another's door.
    """
    try:
        stored = paths.agent_key_file.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        stored = ""
    if _SESSION_KEY.fullmatch(stored) and stored not in forbidden:
        return stored
    key = secrets.token_urlsafe(32)
    try:
        atomic_write_bytes(paths.agent_key_file, key.encode("ascii"))
    except (OSError, StudioError):
        pass  # this run still works; the next start makes a new key
    return key
