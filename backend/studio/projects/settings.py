"""Layered settings: default < global < project. Values are validated on write and on read."""
import json
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Callable, Literal

from pydantic import AfterValidator, Field, TypeAdapter, ValidationError

from studio.config import BUILD_ROOT_MIGRATED, AppPaths, legacy_output_folders
from studio.errors import InvalidSetting
from studio.files.atomic import atomic_write_bytes
from studio.files.pathguard import is_absolute_with_drive
from studio.projects.overlap import is_drive_root, overlaps


def _absolute(v: str) -> str:
    if not is_absolute_with_drive(v):
        raise ValueError("must be an absolute path")
    return v


def _ascii(v: str) -> str:
    # Biber fails on a non-ASCII output path.
    if not v.isascii():
        raise ValueError("must be ASCII")
    return v


_Abs = Annotated[str, Field(strict=True), AfterValidator(_absolute)]
_AbsAscii = Annotated[_Abs, AfterValidator(_ascii)]


def _int(lo: int, hi: int):
    return Annotated[int, Field(strict=True, ge=lo, le=hi)]


@dataclass(frozen=True)
class _Spec:
    adapter: TypeAdapter
    default: Callable[[AppPaths], Any]
    project_override: bool


def _spec(tp, default, project_override: bool) -> _Spec:
    return _Spec(TypeAdapter(tp), default if callable(default) else (lambda _p: default), project_override)


_STR = Annotated[str, Field(strict=True)]
_BOOL = Annotated[bool, Field(strict=True)]

_SPECS: dict[str, _Spec] = {
    "general.default_project_dir": _spec(_Abs, lambda _p: str(Path.home() / "Documents" / "LaTeX"), False),
    # The Build folder. No default when the build root was refused (config.build_root): Settings asks for one.
    "general.output_root": _spec(_AbsAscii, lambda p: None if p.output_root is None else str(p.output_root), False),
    "ui.font": _spec(_STR, "IBM Plex Sans", False),
    "ui.scale": _spec(_int(90, 150), 100, False),
    "editor.font": _spec(_STR, "IBM Plex Mono", False),
    "editor.font_size": _spec(_int(8, 40), 13, True),
    "editor.theme": _spec(Literal["system", "light", "dark"], "system", False),
    "editor.tab_width": _spec(_int(1, 8), 2, True),
    "editor.wrap": _spec(_BOOL, True, True),
    "editor.autosave": _spec(_BOOL, False, True),
    "compile.default_engine": _spec(Literal["pdflatex", "xelatex", "lualatex"], "pdflatex", True),
    "compile.timeout_s": _spec(_int(10, 3600), 120, True),
    "compile.memory_mb": _spec(_int(1024, 65536), 4096, True),
    "compile.auto_compile": _spec(_BOOL, False, True),
    "preview.default_zoom": _spec(Literal["fit-width", "fit-page"] | _int(25, 400), "fit-width", True),
    "tex.bin_dir": _spec(_Abs | None, None, False),
    # Save PDF (spec 5.3): ask where each time, or always save to one folder (None = the project folder).
    "pdf.save_mode": _spec(Literal["ask", "folder"], "ask", True),
    "pdf.save_folder": _spec(_Abs | None, None, True),
    # Build files are kept this long after a project was last opened, and within this size (spec 5.2).
    "build.keep_days": _spec(_int(1, 365), 30, False),
    "build.max_mb": _spec(_int(100, 100000), 2048, False),
}


def project_overridable(key: str) -> bool:
    """Whether a project may set its own value for this key."""
    return _SPECS[key].project_override


@dataclass
class SettingValue:
    value: Any
    source: Literal["default", "global", "project"]
    warning: str | None = None


def _project_scope(project_id: str) -> str:
    # The scope column holds "global" or the project ID. IDs are UUIDs, so they cannot equal "global".
    return project_id


def _stored(conn: sqlite3.Connection, scope: str) -> dict[str, str]:
    rows = conn.execute("SELECT key, value_json FROM settings WHERE scope = ?", (scope,)).fetchall()
    return {r["key"]: r["value_json"] for r in rows}


def _read_valid(spec: _Spec, raw: str | None):
    """Return (found, value, invalid) for one stored value."""
    if raw is None:
        return False, None, False
    try:
        return True, spec.adapter.validate_python(json.loads(raw)), False
    except (ValueError, ValidationError):
        return False, None, True


def resolve_settings(conn: sqlite3.Connection, paths: AppPaths,
                     project_id: str | None = None) -> dict[str, SettingValue]:
    layers: list[tuple[str, dict[str, str]]] = [("global", _stored(conn, "global"))]
    if project_id is not None:
        layers.append(("project", _stored(conn, _project_scope(project_id))))
    out: dict[str, SettingValue] = {}
    for key, spec in _SPECS.items():
        result = SettingValue(spec.default(paths), "default")
        for source, stored in layers:
            if source == "project" and not spec.project_override:
                continue
            found, value, invalid = _read_valid(spec, stored.get(key))
            if found:
                result = SettingValue(value, source)  # type: ignore[arg-type]
            elif invalid:
                result.warning = "stored_value_invalid"
        out[key] = result
    return out


def _check_output_root(conn: sqlite3.Connection, paths: AppPaths, output_root: str) -> None:
    """Builds never write into a source tree: refuse a drive root or any overlap with a project. Cleaning
    deletes inside the Build folder, so one overlapping the PDFs of an earlier version is refused too."""
    if is_drive_root(output_root):
        raise InvalidSetting("The output folder cannot be a drive root", {"key": "general.output_root"})
    for old in legacy_output_folders(paths):
        if overlaps(output_root, old):
            raise InvalidSetting("That folder holds PDFs from an earlier version; choose another.",
                                 {"key": "general.output_root", "path": str(old)})
    for row in conn.execute("SELECT path FROM projects"):
        if overlaps(output_root, row["path"]):
            raise InvalidSetting("The output folder overlaps a project folder",
                                 {"key": "general.output_root", "project_path": row["path"]})
    # Cleanup deletes inside the Build folder, so a new one must be empty or not exist yet. The one in use
    # (the stored value, or the default build root) holds build files and may be chosen again.
    current = resolve_settings(conn, paths)["general.output_root"].value
    in_use = {os.path.normcase(os.path.abspath(p)) for p in (current, paths.output_root) if p is not None}
    folder = Path(output_root)
    if os.path.normcase(os.path.abspath(folder)) not in in_use and folder.is_dir() and any(folder.iterdir()):
        raise InvalidSetting("Choose an empty folder or a new one; MyLaTeX deletes old build files in it.",
                             {"key": "general.output_root", "path": output_root})


def migrate_build_root(conn: sqlite3.Connection, paths: AppPaths) -> None:
    """Once, on the first start of the version with the hidden build folder (spec 5.2): an output folder an
    earlier version stored was where the user's PDFs went. It stops being the Build folder (the new default
    applies) and is remembered, so the notice can point to it and nothing in it is ever deleted. Later starts
    do nothing, so a Build folder chosen afterwards stays."""
    marker = paths.data / BUILD_ROOT_MIGRATED
    if marker.exists():
        return
    row = conn.execute("SELECT value_json FROM settings WHERE scope = 'global' AND key = 'general.output_root'"
                       ).fetchone()
    old = ""
    if row is not None:
        try:
            value = json.loads(row["value_json"])
        except ValueError:
            value = None
        old = value if isinstance(value, str) else ""
    atomic_write_bytes(marker, old.encode("utf-8"))  # first: if this fails, the setting stays and so do the PDFs
    if row is not None:
        conn.execute("DELETE FROM settings WHERE scope = 'global' AND key = 'general.output_root'")


def update_settings(conn: sqlite3.Connection, paths: AppPaths, changes: dict,
                    project_id: str | None = None) -> None:
    """Validate the whole batch, then write it atomically. A None value clears the override."""
    scope = "global" if project_id is None else _project_scope(project_id)
    validated: dict[str, Any] = {}
    for key, value in changes.items():
        spec = _SPECS.get(key)
        if spec is None:
            raise InvalidSetting(f"Unknown setting: {key}", {"key": key})
        if project_id is not None and not spec.project_override:
            raise InvalidSetting(f"Setting {key} cannot be overridden per project", {"key": key})
        if value is None:
            validated[key] = None
            continue
        try:
            validated[key] = spec.adapter.validate_python(value)
        except ValidationError as e:
            raise InvalidSetting(f"Invalid value for {key}", {"key": key, "errors": e.errors(
                include_url=False, include_context=False, include_input=False)}) from e
    output_root = validated.get("general.output_root")
    if output_root is not None:
        _check_output_root(conn, paths, output_root)
    conn.execute("BEGIN IMMEDIATE")
    try:
        for key, value in validated.items():
            if value is None:
                conn.execute("DELETE FROM settings WHERE scope = ? AND key = ?", (scope, key))
            else:
                conn.execute(
                    "INSERT INTO settings (scope, key, value_json) VALUES (?, ?, ?) "
                    "ON CONFLICT(scope, key) DO UPDATE SET value_json = excluded.value_json",
                    (scope, key, json.dumps(value)))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise