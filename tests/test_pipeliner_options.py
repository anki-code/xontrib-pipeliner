"""Tests for pl/ppl options (issue #7).

Run with: python -m pytest tests/test_pipeliner_options.py -q
"""
import builtins
import io
import os
import sys
import types

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

# xontrib.pipeliner expects a xonsh session (__xonsh__) and the
# `aliases` dict that xonsh injects when the xontrib is loaded.
builtins.__xonsh__ = types.SimpleNamespace(env={}, ctx={})
builtins.aliases = {}

for _mod in list(sys.modules):
    if _mod == "xontrib.pipeliner" or _mod == "xontrib.pipeliner.parallel":
        del sys.modules[_mod]

from xontrib.pipeliner import _parse_options  # noqa: E402
import xontrib.pipeliner as pipeliner  # noqa: E402

PL = builtins.aliases["pl"]
PPL = builtins.aliases["ppl"]


@pytest.fixture(autouse=True)
def _fresh_env():
    pipeliner.__xonsh__ = builtins.__xonsh__
    builtins.__xonsh__.env = {}
    builtins.__xonsh__.ctx = {}
    builtins.aliases = {"pl": PL, "ppl": PPL}
    yield
    builtins.__xonsh__.env = {}


def run_pl(args, text):
    out = io.StringIO()
    PL(args, io.StringIO(text), out)
    return out.getvalue()


def run_pl_capsys(args, text, capsys):
    out = io.StringIO()
    PL(args, io.StringIO(text), out)
    captured = capsys.readouterr()
    return out.getvalue(), captured.out, captured.err


# --- backward compatibility -------------------------------------------------

def test_existing_preset_args_still_work(capsys):
    assert run_pl(["split", ","], "a,b,c\n") == "['a', 'b', 'c']\n"
    out, _stdout, _err = run_pl_capsys(["fromlist", "1"], "['a', 'b', 'c']\n", capsys)
    assert out == "b\n"


def test_default_aborts_on_first_exception(capsys):
    out, _stdout, err = run_pl_capsys(["int(line)"], "1\nx\n2\n", capsys)
    assert out == "1\n"
    assert "Error line 2" in err
    assert "ValueError" in err
    assert "Traceback" not in err


# --- skip exceptions / show errors ------------------------------------------

def test_skip_exceptions_continues_and_shows_error(capsys):
    out, _stdout, err = run_pl_capsys(
        ["--skip-exceptions", "int(line)"], "1\nx\n2\n", capsys
    )
    assert out == "1\n2\n"
    assert "Error line 2: 'x'" in err
    assert "Traceback" not in err


def test_skip_exceptions_with_no_show_errors_is_silent(capsys):
    out, _stdout, err = run_pl_capsys(
        ["--skip-exceptions", "--no-show-errors", "int(line)"],
        "1\nx\n2\n",
        capsys,
    )
    assert out == "1\n2\n"
    assert err == ""


def test_show_errors_without_exceptions_flag():
    options, rest = _parse_options(["--show-errors-without-exceptions", "line"])
    assert options["show_errors"] is True
    assert rest == ["line"]


# --- skip empty lines --------------------------------------------------------

def test_skip_empty_input_lines():
    text = "a\n\n   \nb\n"
    assert run_pl(["--skip-empty-input-lines", "upper"], text) == "A\nB\n"
    # Without the option, empty lines still reach the preset.
    assert run_pl(["upper"], text) == "A\n\n   \nB\n"


def test_skip_empty_input_alias():
    assert run_pl(["--skip-empty-input", "upper"], "a\n\nb\n") == "A\nB\n"


def test_skip_empty_output_lines():
    expr = "'' if line == 'x' else line"
    assert run_pl([expr], "a\nx\nb\n") == "a\n\nb\n"
    assert run_pl(["--skip-empty-output-lines", expr], "a\nx\nb\n") == "a\nb\n"
    assert run_pl(["--skip-empty-output", expr], "a\nx\nb\n") == "a\nb\n"


# --- statistics --------------------------------------------------------------

def test_statistics_output(capsys):
    out, _stdout, err = run_pl_capsys(
        ["--statistics", "line.upper() if line != 'b' else None"],
        "a\nb\nc\n",
        capsys,
    )
    assert out == "A\nC\n"
    assert "input lines: 3" in err
    assert "output lines: 2" in err
    assert "changed lines: 2" in err
    assert "skipped lines: 1" in err


def test_statistics_count_skips_from_all_sources(capsys):
    out, _stdout, err = run_pl_capsys(
        [
            "--skip-exceptions",
            "--skip-empty-input-lines",
            "--skip-empty-output-lines",
            "--stats",
            "'' if line == 'x' else str(int(line) * 10)",
        ],
        "1\n\nx\n2\n",
        capsys,
    )
    assert out == "10\n20\n"
    assert "input lines: 4" in err
    assert "output lines: 2" in err
    assert "changed lines: 2" in err
    assert "skipped lines: 2" in err  # empty input line + failing int('x')


def test_statistics_on_abort_counts_unreached_lines_as_skipped(capsys):
    out, _stdout, err = run_pl_capsys(
        ["--statistics", "int(line)"], "1\nx\n2\n3\n", capsys
    )
    assert out == "1\n"
    assert "input lines: 4" in err
    assert "output lines: 1" in err
    assert "skipped lines: 3" in err


def test_unchanged_lines_are_not_changed(capsys):
    _out, _stdout, err = run_pl_capsys(["--statistics", "line"], "a\nb\n", capsys)
    assert "changed lines: 0" in err
    assert "skipped lines: 0" in err


# --- env vars and parser -----------------------------------------------------

def test_env_var_defaults_and_cli_override():
    env = {"XONTRIB_PIPELINER_SKIP_EXCEPTIONS": "true"}
    options, rest = _parse_options(["int(line)"], env)
    assert options["skip_exceptions"] is True
    assert rest == ["int(line)"]

    options, _rest = _parse_options(["--no-skip-exceptions", "int(line)"], env)
    assert options["skip_exceptions"] is False

    options, _rest = _parse_options(
        ["--skip-exceptions=false", "int(line)"], {}
    )
    assert options["skip_exceptions"] is False


def test_env_var_skip_exceptions_used_by_pl(capsys):
    builtins.__xonsh__.env = {"XONTRIB_PIPELINER_SKIP_EXCEPTIONS": "1"}
    out, _stdout, err = run_pl_capsys(["int(line)"], "1\nx\n2\n", capsys)
    assert out == "1\n2\n"
    assert "Error line 2" in err


def test_unknown_option_is_an_error_not_an_expression(capsys):
    out, _stdout, err = run_pl_capsys(["--bogus", "line"], "a\n", capsys)
    assert out == ""
    assert "Unknown option: --bogus" in err
    assert "--skip-exceptions" in err  # usage lists the options


def test_help_prints_usage_without_processing(capsys):
    out, _stdout, err = run_pl_capsys(["--help"], "a\n", capsys)
    assert out == ""
    assert "--skip-empty-input-lines" in err
    assert "Presets:" in err


def test_no_args_still_prints_usage(capsys):
    out, _stdout, err = run_pl_capsys([], "a\n", capsys)
    assert out == ""
    assert "Python code not found" in err


def test_double_dash_ends_options():
    options, rest = _parse_options(["--", "--skip-exceptions"])
    assert options["skip_exceptions"] is False
    assert rest == ["--skip-exceptions"]


# --- no-stdin branch ---------------------------------------------------------

def test_no_stdin_skip_empty_output(capsys):
    out = io.StringIO()
    PL(["--skip-empty-output-lines", "None"], None, out)
    captured = capsys.readouterr()
    assert out.getvalue() == ""
    assert captured.out == ""


# --- ppl (parallel) ----------------------------------------------------------
# Workers only need `line`/`num`; result order is unpredictable.

def test_ppl_skip_empty_and_statistics():
    out = io.StringIO()
    PPL(
        [
            "--skip-empty-input-lines",
            "--skip-empty-output-lines",
            "--skip-exceptions",
            "--statistics",
            "'' if line == 'x' else line.upper()",
        ],
        io.StringIO("a\n\nx\nb\n"),
        out,
    )
    assert sorted(out.getvalue().splitlines()) == ["A", "B"]


def test_ppl_helper_directly():
    from xontrib.pipeliner.parallel import PipelinerParallel

    xppl = PipelinerParallel("line.upper()", skip_empty_output_lines=True)
    assert xppl.f(["a", 0]) == "A"
    err_xppl = PipelinerParallel("int(line)")
    assert err_xppl.f(["x", 0]) is None
