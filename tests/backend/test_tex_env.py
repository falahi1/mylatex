import pathlib

import pytest

from studio.errors import PackageFileNotAllowed, PackageInstallFailed, TexNotFound
from studio.tex import env
from studio.tex.env import install_for_file, require_tex, tex_status
from studio.tex.invoke import ToolResult, clean_env, kpsewhich_argv, run_tool


@pytest.mark.tex
def test_status_on_this_machine():
    s = tex_status()
    assert s.ready and s.tools["latexmk"].version and s.tools["biber"].path


def test_status_when_nothing_is_installed(monkeypatch):
    monkeypatch.setattr("studio.tex.env.shutil.which", lambda name, path=None: None)
    s = tex_status()
    assert s.ready is False and s.package_db_ok is None and s.tools["latexmk"].path is None
    with pytest.raises(TexNotFound):
        require_tex()


def test_missing_package_database_is_reported(monkeypatch):
    monkeypatch.setattr("studio.tex.env.run_tool", lambda *a, **k: ToolResult(1, "Sorry, but: The package database files have not been installed.", False))
    assert tex_status().package_db_ok is False


@pytest.mark.parametrize("bad", ["../x.sty", "a b.sty", "x.tex", "x.exe", "references.bib", "", "a/b.sty", "x.sty;calc"])
def test_install_refuses_names_outside_the_allowlist(bad):
    with pytest.raises(PackageFileNotAllowed):
        install_for_file(bad)


def test_install_reports_failure_when_file_is_still_missing(monkeypatch):
    monkeypatch.setattr("studio.tex.env.run_tool", lambda *a, **k: ToolResult(1, "", False))
    with pytest.raises(PackageInstallFailed):
        install_for_file("nope.sty")


@pytest.mark.miktex_install
def test_install_flow_installs_the_owning_package():
    path = install_for_file("natbib.sty")
    assert pathlib.Path(path).name == "natbib.sty"
    assert run_tool(kpsewhich_argv("natbib.sty"), 30, clean_env()).returncode == 0


def test_require_tex_starts_no_process_and_reports_what_is_missing(monkeypatch):
    def no_process(*a, **k):
        raise AssertionError("require_tex must not start a process")

    monkeypatch.setattr("studio.tex.env.run_tool", no_process)
    monkeypatch.setattr("subprocess.Popen", no_process)
    monkeypatch.setattr("studio.tex.env.shutil.which", lambda name, path=None: "C:/tex/" + name + ".exe")
    require_tex()
    monkeypatch.setattr("studio.tex.env.shutil.which",
                        lambda name, path=None: None if name == "latexmk" else "C:/tex/" + name + ".exe")
    with pytest.raises(TexNotFound) as e:
        require_tex()
    assert e.value.detail == {"missing": ["latexmk"]}


def _which_without(*gone):
    return lambda name, path=None: None if name in gone else "C:/tex/" + name + ".exe"


@pytest.mark.parametrize("gone", [["pdflatex"], ["kpsewhich"], ["latexmk", "pdflatex", "kpsewhich"]])
def test_require_tex_checks_every_required_tool(monkeypatch, gone):
    monkeypatch.setattr("studio.tex.env.shutil.which", _which_without(*gone))
    with pytest.raises(TexNotFound) as e:
        require_tex()
    assert e.value.detail == {"missing": gone}


def test_require_tex_names_a_missing_engine_tool(monkeypatch):
    monkeypatch.setattr("studio.tex.env.shutil.which", _which_without("xelatex"))
    require_tex(None, "pdflatex")
    require_tex()
    with pytest.raises(TexNotFound) as e:
        require_tex(None, "xelatex")
    assert e.value.detail == {"missing": ["xelatex"]}
    monkeypatch.setattr("studio.tex.env.shutil.which", _which_without("latexmk", "lualatex"))
    with pytest.raises(TexNotFound) as e:
        require_tex(None, "lualatex")
    assert e.value.detail == {"missing": ["latexmk", "lualatex"]}


@pytest.mark.tex
def test_require_tex_is_fast_on_this_machine():
    import time
    t = time.monotonic()
    require_tex()
    assert time.monotonic() - t < 1.0


def test_install_name_is_capped_at_255_characters():
    assert len(("a" * 251) + ".sty") == 255
    with pytest.raises(PackageFileNotAllowed):
        install_for_file(("a" * 252) + ".sty")  # 256 characters, refused before any process starts


def test_install_keeps_timed_out_in_the_failure_detail(monkeypatch):
    monkeypatch.setattr("studio.tex.env.run_tool", lambda *a, **k: ToolResult(None, "", True))
    with pytest.raises(PackageInstallFailed) as e:
        install_for_file("nope.sty")
    assert e.value.detail["timed_out"] is True and e.value.detail["file"] == "nope.sty"


def test_install_with_a_tool_that_cannot_start_is_an_install_failure(monkeypatch):
    def cannot_start(*a, **k):
        raise OSError("not a valid Win32 application")
    monkeypatch.setattr("studio.tex.env.run_tool", cannot_start)
    with pytest.raises(PackageInstallFailed):
        install_for_file("nope.sty")


def test_refresh_with_a_tool_that_cannot_start_is_an_install_failure(monkeypatch):
    from studio.tex.env import refresh_package_database

    def cannot_start(*a, **k):
        raise OSError("not a valid Win32 application")
    monkeypatch.setattr("studio.tex.env.shutil.which", lambda name, path=None: "C:/tex/" + name + ".exe")
    monkeypatch.setattr("studio.tex.env.run_tool", cannot_start)
    with pytest.raises(PackageInstallFailed) as e:
        refresh_package_database()
    assert e.value.detail["error"] == "not a valid Win32 application"


def test_only_one_install_runs_at_a_time(monkeypatch, tmp_path):
    import threading
    import time
    found = tmp_path / "natbib.sty"
    found.write_text("x")
    running, peak, guard = [0], [0], threading.Lock()

    def slow_tool(*a, **k):
        with guard:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.2)
        with guard:
            running[0] -= 1
        return ToolResult(0, str(found) + "\n", False)

    monkeypatch.setattr("studio.tex.env.run_tool", slow_tool)
    ts = [threading.Thread(target=install_for_file, args=("natbib.sty",)) for _ in range(3)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert peak[0] == 1


# ---- MiKTeX's auto-install setting, read only ---------------------------------------------------------

@pytest.fixture
def fresh_setting_cache():
    from studio.tex import env
    env.clear_auto_install_cache()
    yield
    env.clear_auto_install_cache()


def _fake_initexmf(monkeypatch, result, calls=None):
    monkeypatch.setattr("studio.tex.env.shutil.which", lambda name, path=None: "C:/tex/" + name + ".exe")

    def fake(argv, timeout_s, env, allow_installer=False):
        if calls is not None:
            calls.append((list(argv), timeout_s, allow_installer))
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr("studio.tex.env.run_tool", fake)


@pytest.mark.parametrize("out,rc,timed_out,expected", [
    ("0\r\n", 0, False, "never"), ("1\n", 0, False, "always"), ("2\n", 0, False, "ask"),
    ("3\n", 0, False, "unknown"), ("", 0, False, "unknown"), ("never\n", 0, False, "unknown"),
    ("0\n", 1, False, "unknown"), ("0\n", None, True, "unknown"),
    ("initexmf: security risk: running with elevated privileges\r\n0\r\n", 0, False, "never"),
    ("initexmf: security risk: running with elevated privileges\n2\n", 0, False, "ask"),
    ("initexmf: security risk: running with elevated privileges\n", 0, False, "unknown"),
    ("0\r\ninitexmf: security risk: running with elevated privileges\r\n", 0, False, "never"),
    ("initexmf: security risk: running with elevated privileges\n1\ninitexmf: major issue: not checked\n", 0, False, "always"),
])
def test_auto_install_setting_values(monkeypatch, fresh_setting_cache, out, rc, timed_out, expected):
    from studio.tex.env import auto_install_setting
    _fake_initexmf(monkeypatch, ToolResult(rc, out, timed_out))
    assert auto_install_setting() == expected


def test_auto_install_setting_is_unknown_when_initexmf_cannot_start_or_is_missing(monkeypatch, fresh_setting_cache):
    from studio.tex.env import auto_install_setting, clear_auto_install_cache
    _fake_initexmf(monkeypatch, OSError("not a valid Win32 application"))
    assert auto_install_setting() == "unknown"
    clear_auto_install_cache()
    monkeypatch.setattr("studio.tex.env.shutil.which", lambda name, path=None: None)
    assert auto_install_setting() == "unknown"


def test_auto_install_setting_only_reads_with_a_short_timeout(monkeypatch, fresh_setting_cache):
    from studio.tex.env import auto_install_setting
    calls = []
    _fake_initexmf(monkeypatch, ToolResult(0, "0\n", False), calls)
    auto_install_setting()
    (argv, timeout_s, allow_installer), = calls
    assert argv == ["C:/tex/initexmf.exe", "--disable-installer", "--show-config-value=[MPM]AutoInstall"]
    assert not any("set-config" in a or "write" in a for a in argv)
    assert timeout_s <= 10 and allow_installer is False


def test_auto_install_setting_is_cached_for_60_seconds(monkeypatch, fresh_setting_cache):
    from studio.tex.env import auto_install_setting
    calls, clock = [], [1000.0]
    _fake_initexmf(monkeypatch, ToolResult(0, "2\n", False), calls)
    monkeypatch.setattr("studio.tex.env._monotonic", lambda: clock[0])
    assert auto_install_setting() == "ask"
    clock[0] += 59
    assert auto_install_setting() == "ask" and len(calls) == 1
    clock[0] += 2
    assert auto_install_setting() == "ask" and len(calls) == 2


def test_tex_status_reports_the_auto_install_setting(monkeypatch, fresh_setting_cache):
    monkeypatch.setattr("studio.tex.env.shutil.which", lambda name, path=None: None)
    assert tex_status().auto_install == "unknown"
    monkeypatch.setattr("studio.tex.env.auto_install_setting", lambda bin_dir=None: "always")
    assert tex_status().auto_install == "always"


@pytest.mark.tex
def test_auto_install_setting_reads_never_on_this_machine(fresh_setting_cache):
    """Read only. MiKTeX's setting on this machine was set to Never on 2026-11-02."""
    import time
    from studio.tex.env import auto_install_setting
    t = time.monotonic()
    assert auto_install_setting() == "never"
    print(f"setting read took {time.monotonic() - t:.2f} s")


def test_find_tool_never_takes_a_program_from_the_working_folder(tmp_path, monkeypatch):
    """Windows searches the working folder before PATH; the app's working folder is not a TeX folder."""
    from studio.tex.env import find_tool
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    work, bin_ = tmp_path / "work", tmp_path / "bin"
    work.mkdir()
    bin_.mkdir()
    for name in ("latexmk.exe", "kpsewhich.exe"):
        (work / name).write_bytes(b"")
    (bin_ / "latexmk.exe").write_bytes(b"")
    monkeypatch.chdir(work)
    env = {"PATH": str(bin_)}
    assert str(find_tool("latexmk", env)).lower() == str(bin_ / "latexmk.exe").lower()
    assert find_tool("kpsewhich", env) is None
    env = {"PATH": str(tmp_path / "empty")}
    assert find_tool("latexmk", env) is None
    # a folder the user put on PATH, the working folder included, is theirs to choose
    env = {"PATH": f"{bin_};{work}"}
    assert str(find_tool("kpsewhich", env)).lower() == str(work / "kpsewhich.exe").lower()


def test_perl_is_required(monkeypatch):
    monkeypatch.setattr(env, "find_tool", lambda n, e: None if n == "perl" else f"C:/x/{n}.exe")
    with pytest.raises(TexNotFound) as e:
        require_tex()
    assert e.value.detail == {"missing": ["perl"]}


def test_version_is_first_nonempty_line(monkeypatch):
    monkeypatch.setattr(env, "find_tool", lambda n, e: f"C:/x/{n}.exe")
    monkeypatch.setattr(env, "auto_install_setting", lambda b=None: "never")
    monkeypatch.setattr(env, "run_tool",
                        lambda argv, t, e, **k: ToolResult(0, "\nThis is perl 5, version 40\nmore\n", False))
    s = tex_status()
    assert s.tools["perl"].version == "This is perl 5, version 40"
    assert s.ready is True
