"""`mylatex [folder]`: start the backend detached, or attach to the running one, and open the folder.
No real backend is started and no real window is opened: spawning, the instance probe and the window are recorded."""
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from studio import cli
from studio.instance import InstanceInfo, window_url
from test_flow import server_env


@pytest.fixture
def recorder(monkeypatch):
    rec = {"spawned": [], "opened": []}

    class FakePopen:
        def __init__(self, args, **kwargs):
            rec["spawned"].append((args, kwargs))

    monkeypatch.setattr(subprocess, "Popen", FakePopen)  # instance.start_backend spawns through it
    monkeypatch.setattr(cli, "open_window", lambda url: rec["opened"].append(url))
    return rec


def _live(monkeypatch, port=4321, token="tok"):
    info = InstanceInfo(port, token, 99)
    monkeypatch.setattr(cli, "read_instance", lambda path: info)
    monkeypatch.setattr(cli, "probe", lambda i: i is info)
    return info


def test_cli_starts_backend_detached(monkeypatch, tmp_path, recorder):
    monkeypatch.setattr(cli, "read_instance", lambda path: None)
    monkeypatch.setattr(cli, "probe", lambda info: pytest.fail("nothing to probe"))
    folder = tmp_path / "thesis"
    folder.mkdir()
    assert cli.main([str(folder)]) == 0
    assert recorder["opened"] == []
    [(args, kwargs)] = recorder["spawned"]
    pythonw = str(Path(sys.executable).with_name("pythonw.exe"))
    assert args == [pythonw, "-m", "studio", "--open", "--folder", str(folder.resolve())]
    assert kwargs["creationflags"] == subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP


def test_cli_reads_the_instance_from_the_app_data_folder(monkeypatch, tmp_path, recorder):
    seen = []
    monkeypatch.setattr(cli, "read_instance", lambda path: seen.append(path))
    assert cli.main([str(tmp_path)]) == 0
    assert seen == [tmp_path / "localappdata" / "LocalLaTeXStudio" / "instance.json"]  # conftest's LOCALAPPDATA


@pytest.mark.parametrize("live", [False, True])
def test_cli_never_works_out_the_build_root(monkeypatch, tmp_path, recorder, live):
    """Working out the build root can make ProgramData folders and set ACLs: the command only reads instance.json."""
    monkeypatch.setattr("studio.config.build_root", lambda data: pytest.fail("build_root called"))
    assert cli.main(["--version"]) == 0
    if live:
        _live(monkeypatch)
    else:
        monkeypatch.setattr(cli, "read_instance", lambda path: None)
    assert cli.main([str(tmp_path)]) == 0
    assert len(recorder["opened"] if live else recorder["spawned"]) == 1


def test_cli_attaches_to_running_backend(monkeypatch, tmp_path, recorder):
    info = _live(monkeypatch)
    assert cli.main([str(tmp_path)]) == 0
    assert recorder["spawned"] == []
    assert recorder["opened"] == [window_url(info.port, info.token, str(tmp_path.resolve()))]


def test_cli_default_folder_is_the_current_folder(monkeypatch, tmp_path, recorder):
    info = _live(monkeypatch)
    monkeypatch.chdir(tmp_path)
    assert cli.main([]) == 0
    assert recorder["opened"] == [window_url(info.port, info.token, str(tmp_path.resolve()))]


def test_cli_open_folder_with_space_and_umlaut(monkeypatch, tmp_path, recorder):
    folder = "D:\\My Thesis\\Kapitel \u00fc"
    url = window_url(4321, "tok", folder)
    assert url == "http://127.0.0.1:4321/?token=tok&open=D%3A%5CMy%20Thesis%5CKapitel%20%C3%BC"
    assert parse_qs(urlsplit(url).query) == {"token": ["tok"], "open": [folder]}

    # Through the command, with a real folder of that shape: its path reaches the window unchanged.
    real = tmp_path / "My Thesis" / "Kapitel \u00fc"
    real.mkdir(parents=True)
    _live(monkeypatch)
    assert cli.main([str(real)]) == 0
    [opened] = recorder["opened"]
    assert parse_qs(urlsplit(opened).query)["open"] == [str(real.resolve())]


def test_window_url_without_folder():
    assert window_url(4321, "tok", None) == "http://127.0.0.1:4321/?token=tok"


def test_cli_missing_folder(capsys, recorder):
    assert cli.main(["D:\\nope"]) == 2
    out = capsys.readouterr()
    assert "This folder doesn't exist: D:\\nope" in out.out + out.err
    assert recorder["spawned"] == [] and recorder["opened"] == []


def test_cli_does_not_import_fastapi():
    code = "import sys, studio.cli; print('fastapi' in sys.modules or 'uvicorn' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], env=server_env(), capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_backend_attaching_opens_the_window_on_the_folder(tmp_path, monkeypatch):
    """A backend started by `mylatex` that finds another one running opens the window there, on the folder."""
    from studio import __main__ as entry
    from studio.config import default_paths

    paths = default_paths(tmp_path / "app", tmp_path / "data")
    info = InstanceInfo(4321, "tok", 99)
    opened = []
    monkeypatch.setattr(entry, "read_instance", lambda f: info)
    monkeypatch.setattr(entry, "probe", lambda i: True)
    monkeypatch.setattr(entry, "open_window", opened.append)
    assert entry._attach_to_running(paths, True, "C:\\x y") is None
    assert opened == [window_url(4321, "tok", "C:\\x y")]


def test_cli_reports_a_missing_pythonw(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "read_instance", lambda path: None)

    def no_pythonw(args, **kwargs):
        raise FileNotFoundError(2, "The system cannot find the file specified", args[0])
    monkeypatch.setattr(subprocess, "Popen", no_pythonw)
    assert cli.main([str(tmp_path)]) == 2
    err = capsys.readouterr().err
    python_dir = Path(sys.executable).parent
    assert err.strip() == (f"Can't start MyLaTeX: pythonw.exe wasn't found next to {python_dir}. "
                           "Reinstall with pipx install mylatex.")


def test_cli_folder_argument_is_a_file(tmp_path, capsys, recorder):
    f = tmp_path / "main.tex"
    f.write_text("x")
    assert cli.main([str(f)]) == 2
    assert capsys.readouterr().err.strip() == f"This is a file, not a folder: {f}"
    assert recorder["spawned"] == [] and recorder["opened"] == []


class _TtyOut:
    def __init__(self):
        self.text = ""

    def isatty(self):
        return True

    def write(self, text):
        self.text += text

    def flush(self):
        pass


def test_open_prints_banner_to_a_terminal(monkeypatch, tmp_path, recorder):
    out = _TtyOut()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr("shutil.get_terminal_size", lambda *a, **k: __import__("os").terminal_size((200, 50)))
    _live(monkeypatch)
    assert cli.main([str(tmp_path)]) == 0
    assert "█" in out.text


def test_mcp_prints_no_banner(monkeypatch, capsys):
    from studio import mcp_bridge
    monkeypatch.setattr(mcp_bridge, "main", lambda: 0)
    assert cli.main(["mcp"]) == 0
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("argv", [["--version"], ["D:\\nope"]])
def test_no_banner_on_version_or_errors(monkeypatch, capsys, argv):
    monkeypatch.setattr(cli, "print_banner", lambda *a: pytest.fail("banner printed"))
    cli.main(argv)


def test_cli_help_and_mcp_server_name_the_app_mylatex():
    from studio import mcp_bridge
    help_text = cli._parser().format_help()
    assert "MyLaTeX" in help_text and "LaTeX Studio" not in help_text
    assert mcp_bridge.make_server(None).name == "mylatex"
