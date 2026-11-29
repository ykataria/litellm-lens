from __future__ import annotations

import json

import pytest
from contract import assert_contract

from litellm_lens import __version__
from litellm_lens.cli import main


def run(argv) -> int:
    with pytest.raises(SystemExit) as info:
        main(argv)
    return info.value.code


@pytest.fixture(autouse=True)
def in_tmp(tmp_path, monkeypatch):
    # Never write to the repo's out/ folder, which holds real exports.
    monkeypatch.chdir(tmp_path)


def test_export_sample_file(tmp_path, capsys):
    out = tmp_path / "dash.html"
    assert run(["export", "--sample", "--out", str(out)]) == 0
    page = out.read_text(encoding="utf-8")
    assert page.startswith("<!doctype html>")
    assert '"sample":true' in page
    assert f"wrote {out}" in capsys.readouterr().out


def test_export_sample_site_and_json(tmp_path):
    site, extra = tmp_path / "site", tmp_path / "data" / "copy.json"
    assert run(["export", "--sample", "--site", str(site), "--json", str(extra), "--fragment"]) == 0
    assert sorted(p.name for p in site.iterdir()) == ["data.json", "index.html"]
    assert (site / "index.html").read_text(encoding="utf-8").startswith("<title>")
    data = json.loads((site / "data.json").read_text(encoding="utf-8"))
    assert_contract(data)
    assert json.loads(extra.read_text(encoding="utf-8")) == data


def test_bad_setting_is_reported(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LITELLM_LENS_SCHEMA", "bad schema")
    assert run(["export", "--sample", "--out", str(tmp_path / "x.html")]) == 1
    assert "error: LITELLM_LENS_SCHEMA" in capsys.readouterr().err
    assert not (tmp_path / "x.html").exists()


def test_out_and_site_together_write_both_from_one_build(tmp_path):
    out, site = tmp_path / "a.html", tmp_path / "b"
    assert run(["export", "--sample", "--out", str(out), "--site", str(site)]) == 0
    assert out.is_file()
    assert (site / "index.html").is_file() and (site / "data.json").is_file()
    # one build: the data inside the single file matches data.json
    assert (site / "data.json").read_text().strip() in out.read_text()


def test_site_alone_does_not_write_the_default_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert run(["export", "--sample", "--site", "b"]) == 0
    assert not (tmp_path / "out" / "dashboard.html").exists()


def test_version(capsys):
    assert run(["--version"]) == 0
    assert capsys.readouterr().out.strip() == f"litellm-lens {__version__}"


def test_command_is_required(capsys):
    assert run([]) == 2
