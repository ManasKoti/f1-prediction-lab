from pathlib import Path

from f1lab import __version__
from f1lab.cli import main

CONFIG = Path(__file__).resolve().parents[1] / "config"


def test_info(monkeypatch, capsys):
    monkeypatch.setenv("F1LAB_CONFIG_DIR", str(CONFIG))
    assert main(["info"]) == 0
    out = capsys.readouterr().out
    assert __version__ in out
    assert "2018-2027" in out


def test_info_with_missing_config(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("F1LAB_CONFIG_DIR", str(tmp_path))
    assert main(["info"]) == 1
    assert "missing config file" in capsys.readouterr().err


def test_no_command_prints_help(capsys):
    assert main([]) == 0
    assert "usage: f1lab" in capsys.readouterr().out
