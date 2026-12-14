"""Owner-only folders for the shared build-folder fallback (spec 5.2): the win32 security API through ctypes.

Tests replace these functions; test_config.py runs the real ones once on a temporary folder.
"""
import ctypes
from ctypes import wintypes
from pathlib import Path

_adv = ctypes.WinDLL("advapi32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1  # TOKEN_INFORMATION_CLASS TokenUser
_TOKEN_OWNER = 4  # TOKEN_INFORMATION_CLASS TokenOwner
_SE_FILE_OBJECT = 1
_OWNER = 0x00000001  # OWNER_SECURITY_INFORMATION
_DACL = 0x00000004  # DACL_SECURITY_INFORMATION
_PROTECTED_DACL = 0x80000000  # PROTECTED_DACL_SECURITY_INFORMATION: inheritance removed
_SDDL_REVISION_1 = 1
ADMINISTRATORS = "S-1-5-32-544"  # BUILTIN\Administrators: the owner of what an elevated process creates

_k32.GetCurrentProcess.restype = wintypes.HANDLE
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.LocalFree.argtypes = [ctypes.c_void_p]
_k32.LocalFree.restype = ctypes.c_void_p
_adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
_adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                     ctypes.POINTER(wintypes.DWORD)]
_adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
_adv.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
_adv.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
                                       ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                       ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                       ctypes.POINTER(ctypes.c_void_p)]
_adv.GetNamedSecurityInfoW.restype = wintypes.DWORD
_adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG)]
_adv.GetSecurityDescriptorDacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL),
                                           ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
_adv.SetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
                                       ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
_adv.SetNamedSecurityInfoW.restype = wintypes.DWORD


def _check(ok) -> None:
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())


def _sid_text(psid) -> str:
    text = wintypes.LPWSTR()
    _check(_adv.ConvertSidToStringSidW(psid, ctypes.byref(text)))
    try:
        return text.value
    finally:
        _k32.LocalFree(text)


def _token_sid(info_class: int) -> str:
    token = wintypes.HANDLE()
    _check(_adv.OpenProcessToken(_k32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)))
    try:
        size = wintypes.DWORD()
        _adv.GetTokenInformation(token, info_class, None, 0, ctypes.byref(size))  # asks for the size
        buf = ctypes.create_string_buffer(size.value)
        _check(_adv.GetTokenInformation(token, info_class, buf, size, ctypes.byref(size)))
        return _sid_text(ctypes.c_void_p.from_buffer(buf).value)  # TOKEN_USER and TOKEN_OWNER start with it
    finally:
        _k32.CloseHandle(token)


def current_user_sid() -> str:
    """The SID of the user this process runs as, e.g. "S-1-5-21-...-1001"."""
    return _token_sid(_TOKEN_USER)


def default_owner_sid() -> str:
    """The SID that owns what this process creates: the user, or BUILTIN\\Administrators (S-1-5-32-544) when
    it runs elevated."""
    return _token_sid(_TOKEN_OWNER)


def owner_sid(path: Path) -> str:
    """The SID of the owner of a file or folder."""
    owner, sd = ctypes.c_void_p(), ctypes.c_void_p()
    err = _adv.GetNamedSecurityInfoW(str(path), _SE_FILE_OBJECT, _OWNER, ctypes.byref(owner), None, None, None,
                                     ctypes.byref(sd))
    if err:
        raise ctypes.WinError(err)
    try:
        return _sid_text(owner)
    finally:
        _k32.LocalFree(sd)


def take_ownership(path: Path) -> None:
    """The current user becomes the owner of path; its access list is left as it is. Needs WRITE_OWNER on path
    (full control gives it): OSError when Windows refuses."""
    owner = ctypes.c_void_p()
    _check(_adv.ConvertStringSidToSidW(current_user_sid(), ctypes.byref(owner)))
    try:
        err = _adv.SetNamedSecurityInfoW(str(path), _SE_FILE_OBJECT, _OWNER, owner, None, None, None)
        if err:
            raise ctypes.WinError(err)
    finally:
        _k32.LocalFree(owner)


def make_owner_only(path: Path) -> None:
    """The current user owns path and alone has access (full control, inherited by what is inside it);
    nothing is inherited from the folder above."""
    sid = current_user_sid()
    owner, sd = ctypes.c_void_p(), ctypes.c_void_p()
    _check(_adv.ConvertStringSidToSidW(sid, ctypes.byref(owner)))
    try:
        _check(_adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            f"D:P(A;OICI;FA;;;{sid})", _SDDL_REVISION_1, ctypes.byref(sd), None))
        try:
            present, defaulted, dacl = wintypes.BOOL(), wintypes.BOOL(), ctypes.c_void_p()
            _check(_adv.GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(dacl),
                                                  ctypes.byref(defaulted)))
            err = _adv.SetNamedSecurityInfoW(str(path), _SE_FILE_OBJECT, _OWNER | _DACL | _PROTECTED_DACL,
                                             owner, None, dacl, None)
            if err:
                raise ctypes.WinError(err)
        finally:
            _k32.LocalFree(sd)
    finally:
        _k32.LocalFree(owner)
