class StudioError(Exception):
    code: str = "error"
    status: int = 500

    def __init__(self, message: str, detail: dict | None = None):
        super().__init__(message)
        self.message = message
        self.detail = detail


class PathOutsideProject(StudioError):
    code, status = "path_outside_project", 400


class NotFound(StudioError):
    code, status = "not_found", 404


class Conflict(StudioError):
    code, status = "conflict", 409


class TargetExists(StudioError):
    code, status = "target_exists", 409


class HasDrafts(StudioError):
    code, status = "has_drafts", 409


class BlockChanged(StudioError):
    code, status = "block_changed", 409


class MoveChanged(StudioError):
    code, status = "move_changed", 409


class MoveBlocked(StudioError):
    code, status = "move_blocked", 409


class FileTooLarge(StudioError):
    code, status = "file_too_large", 413


class NotText(StudioError):
    code, status = "not_text", 415


class Unencodable(StudioError):
    code, status = "unencodable", 422


class FileLocked(StudioError):
    code, status = "file_locked", 423


class CloudFileUnavailable(StudioError):
    code, status = "cloud_file_unavailable", 503


class TrashUnavailable(StudioError):
    code, status = "trash_unavailable", 409


class TrashFailed(StudioError):
    code, status = "trash_failed", 500


class FileOperationFailed(StudioError):
    code, status = "file_operation_failed", 500


class MoveIncomplete(StudioError):
    """A failed move could not be undone completely. `detail`: `files` and `drafts` (unsaved work), each a list of
    {"path": old path, "now": where it is}, and `tabs`, true if the stored window sessions may name the new paths. A
    file whose `now` is its old path is in its place, but its old text could not be put back; that is in History."""
    code, status = "move_incomplete", 500


class DiskFull(StudioError):
    code, status = "disk_full", 507


class ProjectPathNotAllowed(StudioError):
    code, status = "project_path_not_allowed", 400


class NoTexFiles(StudioError):
    code, status = "no_tex_files", 409


class ZipRefused(StudioError):
    """`detail`: `reason` (a code), `entries` (up to 10 names) and `limit` (the one that was passed, or null)."""
    code, status = "zip_refused", 422


class ImportCancelled(StudioError):
    code, status = "import_cancelled", 409


class ImportBusy(StudioError):
    code, status = "import_busy", 409


class InvalidSetting(StudioError):
    code, status = "invalid_setting", 400


class InvalidRequest(StudioError):
    code, status = "invalid_request", 400


class ProjectMissing(StudioError):
    code, status = "project_missing", 404


class NoRootFile(StudioError):
    code, status = "no_root_file", 400


class RootNameUnsupported(StudioError):
    code, status = "root_name_unsupported", 400


class ProjectShadowsTool(StudioError):
    code, status = "project_shadows_tool", 400


class PathTooLong(StudioError):
    code, status = "path_too_long", 400


class InvalidEngine(StudioError):
    code, status = "invalid_engine", 400


class TexNotFound(StudioError):
    code, status = "tex_not_found", 503


class OutputNotOwned(StudioError):
    code, status = "output_not_owned", 409


class BuildFolderUnset(StudioError):
    code, status = "build_folder_unset", 409


class BuildNotFound(StudioError):
    code, status = "build_not_found", 404


class NoPdf(StudioError):
    code, status = "no_pdf", 404


class NoSynctex(StudioError):
    code, status = "no_synctex", 404


class NotInPdf(StudioError):
    code, status = "not_in_pdf", 404


class PackageInstallFailed(StudioError):
    code, status = "package_install_failed", 502


class PackageFileNotAllowed(StudioError):
    code, status = "package_file_not_allowed", 400


class AppDataNotWritable(StudioError):
    code, status = "app_data_not_writable", 500


class DialogBusy(StudioError):
    code, status = "dialog_busy", 409


class DialogUnavailable(StudioError):
    """This Python has no tkinter, so no native dialog can be shown."""
    code, status = "no_tkinter", 500
