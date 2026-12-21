from pathlib import Path

import pytest

from studio.build.profile import Snapshot, allowed_for, check_extra_args, resolve
from studio.errors import InvalidSetting
from studio.projects.profiles import Profile
from studio.projects.settings import SettingValue

TRUSTS = ("restricted", "trusted", "trusted_shell")


@pytest.mark.parametrize("arg", ["-shell-escape", "--shell-escape", "-enable-write18", "-no-shell-escape",
                                 "-shell-restricted", "-restrict-write18", "-disable-write18"])
def test_shell_flags_refused_at_every_trust(arg):
    for trust in TRUSTS:
        with pytest.raises(InvalidSetting, match="trust level") as e:
            check_extra_args([arg], trust)
        assert e.value.detail == {"field": "extra_args", "arg": arg}


@pytest.mark.parametrize("arg", ["-output-directory=x", "-aux-directory=x", "-jobname=x", "-interaction=batchmode",
    "-synctex=0", "-enable-installer", "-include-directory=x", "-ini", "-fmt=x", "-cnf-line=x", "-recorder",
    "-e", "-r", "-pdflatex=x", "a b", "-x\"y", "-x/y", "-x$y", "-x%y", "-x&y", "-x|y", "plain",
    "-disable-installer", "-max-print-line=1", "-no-mktex=tfm"])
def test_refused_or_malformed(arg):
    with pytest.raises(InvalidSetting) as e:
        check_extra_args([arg], "trusted_shell")
    assert e.value.detail["arg"] == arg


def test_restricted_allows_only_its_list():
    for ok in ("-halt-on-error", "-8bit", "-src-specials", "--halt-on-error"):
        check_extra_args([ok], "restricted")
    for bad in ("-draftmode", "-translate-file=cp"):
        with pytest.raises(InvalidSetting, match="Restricted"):
            check_extra_args([bad], "restricted")


def test_trusted_accepts_pattern_matching_unlisted_option():
    for trust in ("trusted", "trusted_shell"):
        check_extra_args(["-draftmode", "-translate-file=cp"], trust)


def test_at_most_16_args():
    check_extra_args(["-halt-on-error"] * 16, "restricted")
    with pytest.raises(InvalidSetting):
        check_extra_args(["-halt-on-error"] * 17, "restricted")


def test_allowed_for_drops_non_restricted():
    assert allowed_for(("-halt-on-error", "-draftmode"), "restricted") == (("-halt-on-error",), ("-draftmode",))
    assert allowed_for(("-halt-on-error", "-draftmode"), "trusted") == (("-halt-on-error", "-draftmode"), ())
    assert allowed_for(("-shell-escape",), "trusted_shell") == ((), ("-shell-escape",))


def _settings(engine="pdflatex"):
    return {"compile.default_engine": SettingValue(engine, "default"),
            "compile.timeout_s": SettingValue(120, "default"),
            "compile.memory_mb": SettingValue(4096, "default")}


def _profile(**kw):
    d = dict(id="pid", root_id="r", name="Final", engine="auto", bib_mode="auto", extra_args=(),
             job_name=None, timeout_s=None, memory_mb=None)
    d.update(kw)
    return Profile(**d)


def _root(tmp_path, first_line=""):
    p = tmp_path / "thesis.tex"
    p.write_text(first_line + "\n\\documentclass{article}\n", encoding="utf-8")
    return p


def test_resolve_engine_order(tmp_path):
    magic = _root(tmp_path, "% !TEX program = xelatex")
    assert resolve(_profile(), "thesis.tex", magic, _settings()).engine == "xelatex"
    plain = _root(tmp_path, "")
    assert resolve(_profile(), "thesis.tex", plain, _settings("lualatex")).engine == "lualatex"
    assert resolve(_profile(engine="pdflatex"), "thesis.tex", magic, _settings("lualatex")).engine == "pdflatex"
    assert resolve(_profile(engine="pdflatex"), "thesis.tex", magic, _settings(), "lualatex").engine == "lualatex"
    assert resolve(None, "thesis.tex", magic, _settings(), "lualatex").engine == "lualatex"
    assert resolve(_profile(), "thesis.tex", tmp_path / "missing.tex", _settings("xelatex")).engine == "xelatex"


def test_resolve_job_name_and_limits(tmp_path):
    root = _root(tmp_path)
    s = resolve(_profile(job_name="handout", timeout_s=30, memory_mb=2048), "sub/thesis.tex", root, _settings())
    assert (s.job_name, s.timeout_s, s.memory_mb, s.profile_id, s.profile_name) == ("handout", 30, 2048, "pid", "Final")
    s = resolve(_profile(), "sub/thesis.tex", root, _settings())
    assert (s.job_name, s.timeout_s, s.memory_mb) == ("thesis", 120, 4096)
    d = resolve(None, "thesis.tex", root, _settings())
    assert (d.profile_id, d.profile_name, d.bib_mode, d.extra_args, d.job_name) == (None, "Default", "auto", (), "thesis")


def test_snapshot_round_trip(tmp_path):
    s = resolve(_profile(extra_args=("-halt-on-error",), bib_mode="biber"), "thesis.tex", _root(tmp_path), _settings())
    assert Snapshot.from_json(s.to_json()) == s
    n = resolve(None, "thesis.tex", _root(tmp_path), _settings())
    assert Snapshot.from_json(n.to_json()) == n


def test_snapshot_ignores_keys_it_does_not_know(tmp_path):
    """A snapshot written by a later version, with a field this one lacks, still reads (final review M5)."""
    import json
    s = resolve(_profile(job_name="handout"), "thesis.tex", _root(tmp_path), _settings())
    later = json.dumps({**json.loads(s.to_json()), "pdf_viewer": "external"})
    assert Snapshot.from_json(later) == s


@pytest.mark.parametrize("arg", ["-halt-on-error\n", "-halt-on-error\n-shell-escape", "\n-8bit"])
def test_trailing_newline_refused_at_every_trust(arg):
    for trust in TRUSTS:
        with pytest.raises(InvalidSetting):
            check_extra_args([arg], trust)


@pytest.mark.parametrize("arg", ["-shell-esc", "-enable-write", "--shell-e", "-restrict-w"])
def test_abbreviated_shell_flags_refused(arg):
    for trust in TRUSTS:
        with pytest.raises(InvalidSetting, match="trust level"):
            check_extra_args([arg], trust)


@pytest.mark.parametrize("arg", ["-output-dir=x", "-jobn=x", "-aux-dir=x", "-interact=batchmode", "-synct=0"])
def test_abbreviated_refused_options_refused(arg):
    for trust in TRUSTS:
        with pytest.raises(InvalidSetting):
            check_extra_args([arg], trust)


def test_allowed_options_still_accepted():
    for trust in TRUSTS:
        check_extra_args(["-halt-on-error", "-8bit", "-src-specials"], trust)
