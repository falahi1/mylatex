import os

import pytest

from studio.build.command import TOOLS, build_command
from studio.errors import InvalidEngine, PathOutsideProject, TexNotFound


def make_tools(folder, names=TOOLS):
    """Empty stand-ins for the TeX tools: enough for the PATH lookup, never run."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / f"{name}.exe").write_bytes(b"")
    return folder


@pytest.fixture
def bindir(tmp_path, monkeypatch):
    """A PATH holding only the stand-ins."""
    d = make_tools(tmp_path / "bin")
    monkeypatch.setenv("PATH", str(d))
    return d


def cmd(tmp_path, root="main.tex", engine="pdflatex", trust="restricted"):
    return build_command(tmp_path / "proj", root, engine, trust, tmp_path / "out")


def exe(folder, name):
    return os.path.join(str(folder), f"{name}.exe").lower()


def latexmk_vars(c):
    """{variable: Perl code} from latexmk's -e arguments."""
    out = {}
    for i, a in enumerate(c.argv):
        if a == "-e":
            var, code = c.argv[i + 1].split("=", 1)
            out[var] = code
    return out


def engine_code(c, engine="pdflatex"):
    """The Perl code latexmk is given for the engine command, after checking no -engine= option is used."""
    assert not any(a.startswith(f"-{engine}=") for a in c.argv)
    return latexmk_vars(c)[f"${engine}"]


def quoted(folder, name):
    """How a tool path that cmd.exe must see quoted is written in Perl: quotes from chr(34), never a literal "."""
    return "chr(34).'" + exe(folder, name).replace("\\", "\\\\") + "'.chr(34).' "


def test_restricted_pdflatex_matches_the_spec(tmp_path, bindir):
    c = cmd(tmp_path)
    assert c.argv[0].lower() == exe(bindir, "latexmk") and c.argv[1:3] == ["-pdf", "-norc"] and "-f" in c.argv
    assert engine_code(c).lower() == ("'" + exe(bindir, "pdflatex").replace("\\", "\\\\")
                                      + " --disable-installer --max-print-line=10000 --disable-write18 %o %s'")
    assert f"-outdir={tmp_path / 'out'}" in c.argv and c.argv[-1] == "main.tex"
    assert c.cwd == tmp_path / "proj" and "TEXINPUTS" not in c.env


def test_every_tool_latexmk_can_start_is_given_by_absolute_path_with_the_installer_off(tmp_path, bindir):
    # A program in the project folder would otherwise replace the real one: Windows searches the working
    # folder first [T: a sentinel ran as pdflatex.exe, xelatex.exe, lualatex.exe, xdvipdfmx.exe, biber.exe
    # and kpsewhich.exe]. Every MiKTeX program latexmk starts must have the installer off [T].
    v = latexmk_vars(cmd(tmp_path))
    q = lambda name: exe(bindir, name).replace("\\", "\\\\")  # noqa: E731 - backslashes doubled in Perl quotes
    assert {k: c.lower() for k, c in v.items() if k != "$pdflatex"} == {
        "$kpsewhich": f"'{q('kpsewhich')} --miktex-disable-installer %s'",
        "$bibtex": f"'{q('bibtex')} --disable-installer %o %s'",
        "$biber": f"'{q('biber')} %o %s'",
        "$makeindex": f"'{q('makeindex')} --miktex-disable-installer %o -o %d %s'",
        "$xdvipdfmx": f"'{q('xdvipdfmx')} --miktex-disable-installer -e -o %d %o %s'",
    }
    for engine in ("xelatex", "lualatex"):
        code = engine_code(cmd(tmp_path, engine=engine), engine)
        assert code.lower().startswith(f"'{q(engine)} --disable-installer ")


def test_a_tool_path_with_a_space_is_quoted(tmp_path, monkeypatch):
    d = make_tools(tmp_path / "Program Files" / "bin")
    monkeypatch.setenv("PATH", str(d))
    c = cmd(tmp_path)
    assert engine_code(c).lower().startswith(quoted(d, "pdflatex") + "--disable-installer")
    assert latexmk_vars(c)["$kpsewhich"].lower().startswith(quoted(d, "kpsewhich") + "--miktex")


def test_no_argument_holds_a_double_quote(tmp_path, monkeypatch):
    # MiKTeX's latexmk.exe launcher wraps an argument with a space in quotes without escaping the quotes
    # inside it, so Perl got -e code cut off at the first one [T: a build through a junction named
    # "Mi KTeX" stopped with: Can't find string terminator "'"].
    d = make_tools(tmp_path / "Program Files" / "bin")
    monkeypatch.setenv("PATH", str(d))
    for engine in ("pdflatex", "xelatex", "lualatex"):
        for trust in ("restricted", "trusted", "trusted_shell"):
            assert not any('"' in a for a in cmd(tmp_path, engine=engine, trust=trust).argv)


def test_a_quote_in_a_tool_path_is_escaped_for_perl(tmp_path, monkeypatch):
    d = make_tools(tmp_path / "it's")
    monkeypatch.setenv("PATH", str(d))
    assert "it\\'s" in latexmk_vars(cmd(tmp_path))["$biber"]


@pytest.mark.parametrize("gone", ["latexmk", "pdflatex", "kpsewhich", "bibtex", "biber", "makeindex", "xdvipdfmx"])
def test_a_missing_tool_is_tex_not_found(tmp_path, monkeypatch, gone):
    d = make_tools(tmp_path / "bin", [t for t in TOOLS if t != gone])
    monkeypatch.setenv("PATH", str(d))
    with pytest.raises(TexNotFound) as e:
        cmd(tmp_path)
    assert e.value.detail == {"missing": [gone]}


def test_only_the_chosen_engine_is_needed(tmp_path, monkeypatch):
    d = make_tools(tmp_path / "bin", [t for t in TOOLS if t not in ("xelatex", "lualatex")])
    monkeypatch.setenv("PATH", str(d))
    cmd(tmp_path)
    with pytest.raises(TexNotFound):
        cmd(tmp_path, engine="xelatex")


def test_lualatex_has_no_width_flag(tmp_path, bindir):
    arg = engine_code(cmd(tmp_path, engine="lualatex"), "lualatex")
    assert "--max-print-line" not in arg and "--disable-installer" in arg


@pytest.mark.parametrize("trust,norc,shell", [("restricted", True, "--disable-write18"), ("trusted", False, "--restrict-write18"), ("trusted_shell", False, "--enable-write18")])
def test_trust_levels(tmp_path, bindir, trust, norc, shell):
    c = cmd(tmp_path, trust=trust)
    assert ("-norc" in c.argv) is norc and any(shell in a for a in c.argv)
    assert len(latexmk_vars(c)) == 6  # the engine and tool paths are fixed at every trust level


def test_root_in_subfolder_runs_there_with_texinputs(tmp_path, bindir):
    c = cmd(tmp_path, root="src/main.tex")
    assert c.cwd == tmp_path / "proj" / "src" and c.argv[-1] == "main.tex"
    assert c.env["TEXINPUTS"] == f".;{tmp_path / 'proj'};"


def test_texinputs_is_ascii_relative_when_the_project_path_is_outside_the_ansi_code_page(tmp_path, bindir,
                                                                                         non_cjk_ansi):
    # Perl (latexmk) turns characters outside the ANSI code page into "?" in the environment it passes on.
    folder = tmp_path / "日本"
    c = build_command(folder, "src/deep/main.tex", "pdflatex", "restricted", tmp_path / "out")
    assert c.env["TEXINPUTS"] == ".;..\\..;" and c.cwd == folder / "src" / "deep"
    assert c.env["TEXINPUTS"].isascii()


@pytest.mark.parametrize("name", ["a;b", "x{b,c}", "p}q"])
def test_texinputs_is_relative_when_the_project_path_holds_a_search_path_character(tmp_path, bindir, name):
    # ";" separates TEXINPUTS entries and kpathsea expands {a,b}: such a path cannot be given as it is [T].
    folder = tmp_path / name
    c = build_command(folder, "src/main.tex", "pdflatex", "restricted", tmp_path / "out")
    assert c.env["TEXINPUTS"] == ".;..;"


def test_bibinputs_is_never_set(tmp_path, bindir, monkeypatch):
    monkeypatch.setenv("BIBINPUTS", "x")
    assert "BIBINPUTS" not in cmd(tmp_path).env


def test_unknown_engine_and_escaping_root_refused(tmp_path, bindir):
    with pytest.raises(InvalidEngine):
        cmd(tmp_path, engine="tectonic")
    with pytest.raises(PathOutsideProject):
        cmd(tmp_path, root="../x.tex")


def test_engine_flags_and_job_name(tmp_path, bindir):
    assert cmd(tmp_path, engine="xelatex").argv[1] == "-xelatex"
    assert cmd(tmp_path, engine="lualatex").argv[1] == "-lualatex"
    assert cmd(tmp_path, root="src/Main.tex").job_name == "Main"


def test_bin_dir_goes_first_on_path(tmp_path, bindir):
    c = build_command(tmp_path / "proj", "main.tex", "pdflatex", "restricted", tmp_path / "out", r"C:\tex\bin")
    assert c.env["PATH"].startswith(r"C:\tex\bin;")


def test_bin_dir_tools_win_over_path(tmp_path, bindir):
    mine = make_tools(tmp_path / "mine")
    c = build_command(tmp_path / "proj", "main.tex", "pdflatex", "restricted", tmp_path / "out", str(mine))
    assert c.argv[0].lower() == exe(mine, "latexmk")
    assert exe(mine, "kpsewhich").replace("\\", "\\\\") in latexmk_vars(c)["$kpsewhich"].lower()


def test_every_compile_forces_a_real_build(tmp_path, bindir):
    # -g: a requested build always runs, so a retry after a locked PDF works and no stale log or .blg
    # can stand in for a result [T]
    for engine in ("pdflatex", "xelatex", "lualatex"):
        for trust in ("restricted", "trusted", "trusted_shell"):
            assert "-g" in cmd(tmp_path, engine=engine, trust=trust).argv


def test_lualatex_does_not_generate_fonts(tmp_path, bindir):
    # lualatex has --no-mktex=FMT [T: its --help]; pdflatex and xelatex have no such option, so only
    # MiKTeX's global setting protects them. Other engines must not get the option.
    arg = engine_code(cmd(tmp_path, engine="lualatex"), "lualatex")
    assert " --no-mktex=tfm " in arg
    for engine in ("pdflatex", "xelatex"):
        assert "--no-mktex" not in " ".join(cmd(tmp_path, engine=engine).argv)


@pytest.mark.parametrize("special", list("&^%!() "))
def test_a_tool_path_with_a_cmd_special_character_is_quoted(tmp_path, monkeypatch, special):
    d = make_tools(tmp_path / f"a{special}b" / "bin")
    monkeypatch.setenv("PATH", str(d))
    c = cmd(tmp_path)
    for var, code in latexmk_vars(c).items():
        assert code.lower().startswith(quoted(d, var[1:])), var


def test_a_plain_tool_path_is_not_quoted(tmp_path, bindir):
    assert not latexmk_vars(cmd(tmp_path))["$biber"].startswith("chr(34)")


# ---- profiles: job name, extra arguments, bibliography mode (spec 3.2, 5.3, 5.4) ----------------

def test_job_name_passed(tmp_path, bindir):
    plain = cmd(tmp_path)
    assert plain.job_name == "main" and not any(a.startswith("-jobname") for a in plain.argv)
    c = build_command(tmp_path / "proj", "main.tex", "pdflatex", "restricted", tmp_path / "out", job_name="handout")
    assert "-jobname=handout" in c.argv and c.job_name == "handout"
    assert c.argv[-1] == "main.tex"  # the main file is still the one built


@pytest.mark.parametrize("bad", ["Thesis handout", "a(b)", "con", "nul.x", "x.", ".x", "-x"])
def test_job_name_checked_again(tmp_path, bindir, bad):
    """Defence in depth for Ruling 14: the job name goes into latexmk's command line."""
    with pytest.raises(ValueError):
        build_command(tmp_path / "proj", "main.tex", "pdflatex", "restricted", tmp_path / "out", job_name=bad)


@pytest.mark.parametrize("good", ["handout", "thesis-draft", "v1.2", "a_b+c"])
def test_job_name_accepted(tmp_path, bindir, good):
    c = build_command(tmp_path / "proj", "main.tex", "pdflatex", "restricted", tmp_path / "out", job_name=good)
    assert f"-jobname={good}" in c.argv


@pytest.mark.parametrize("root", ["main.tex", "my report.tex", "a(b).tex", "x=y.tex", "a&b.tex"])  # con.tex: pathguard refuses it
def test_default_job_name_is_not_checked_or_passed(tmp_path, bindir, root):
    """Rulings 16 and 17: Ruling 14 is for a job name the profile sets; the main file's own name (what the manager
    passes when the profile sets none) is neither checked nor given as -jobname, as before 2c."""
    for job_name in (None, root[:-4]):
        c = build_command(tmp_path / "proj", root, "pdflatex", "restricted", tmp_path / "out", job_name=job_name)
        assert c.job_name == root[:-4] and c.argv[-1] == root
        assert not any(a.startswith("-jobname") for a in c.argv)
    c = build_command(tmp_path / "proj", root, "pdflatex", "restricted", tmp_path / "out", job_name="handout")
    assert "-jobname=handout" in c.argv and c.job_name == "handout"


def test_extra_args_only_inside_engine_command(tmp_path, bindir):
    plain = cmd(tmp_path)
    c = build_command(tmp_path / "proj", "main.tex", "pdflatex", "restricted", tmp_path / "out",
                      extra_args=("-halt-on-error", "-8bit"))
    assert engine_code(c).endswith(" --disable-write18 -halt-on-error -8bit %O %S'")
    assert len(c.argv) == len(plain.argv)
    changed = [i for i, (a, b) in enumerate(zip(c.argv, plain.argv)) if a != b]
    assert len(changed) == 1 and c.argv[changed[0]].startswith("$pdflatex=")  # nothing reaches latexmk itself


@pytest.mark.parametrize("arg", ["-x' ; system('calc') ; '", "-a b", "halt-on-error", "-x=a'b", "-x\n"])
def test_an_extra_arg_that_is_not_an_engine_option_is_refused(tmp_path, bindir, arg):
    with pytest.raises(ValueError):
        build_command(tmp_path / "proj", "main.tex", "pdflatex", "restricted", tmp_path / "out", extra_args=(arg,))


def test_bib_mode_switches(tmp_path, bindir):
    def argv(mode):
        return build_command(tmp_path / "proj", "main.tex", "pdflatex", "restricted", tmp_path / "out",
                             bib_mode=mode).argv

    assert not any(a.startswith("-bibtex") for a in argv("auto"))
    assert "-bibtex" in argv("always") and "-bibtex-" not in argv("always")  # the document picks the tool
    assert "-bibtex-" in argv("none") and "-bibtex" not in argv("none")
    for gone in ("other", "bibtex", "biber"):  # 0005 merged the old BibTeX and Biber modes into Always
        with pytest.raises(ValueError):
            argv(gone)
