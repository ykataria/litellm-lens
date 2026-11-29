"""Checks on the dashboard template, from Python (plus node and Chrome when present)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from html import unescape
from pathlib import Path

import pytest

from litellm_lens import export
from litellm_lens.sample import build_sample

PAGE = export.template()
DATA_BLOCK = '<script type="application/json" id="spend-data">'
REQUIRED_IDS = (
    "status",
    "sum-headline",
    "insights",
    "suggestions",
    "kpis",
    "chart",
    "breakdown",
    "cache",
    "ask-form",
    "notices",
)
# Read at import: the autouse fixture removes LITELLM_LENS_* variables.
CHROME_ENV = os.environ.get("LITELLM_LENS_CHROME")


def main_script() -> str:
    scripts = re.findall(r"<script>(.*?)</script>", PAGE, re.S)
    assert len(scripts) == 1
    return scripts[0]


def test_exactly_one_data_block():
    assert PAGE.count(DATA_BLOCK) == 1
    assert len(re.findall(r'id="spend-data"', PAGE)) == 1


@pytest.mark.parametrize("element_id", REQUIRED_IDS)
def test_required_element_exists(element_id):
    assert len(re.findall(rf'\bid="{re.escape(element_id)}"', PAGE)) == 1


def test_no_real_looking_emails():
    emails = re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}", PAGE)
    assert [e for e in emails if not e.lower().endswith("@example.com")] == []


def test_self_contained():
    attrs = re.findall(r"""\b(?:src|href|action)\s*=\s*["']?\s*((?:[a-z][a-z0-9+.-]*:)?//[^"'\s>]*)""", PAGE, re.I)
    assert attrs == []
    assert not re.search(r"url\(\s*['\"]?\s*(?:https?:)?//", PAGE, re.I)
    assert "@import" not in PAGE
    assert not re.search(r"""fetch\(\s*['"](?:https?:)?//""", PAGE)


def test_main_script_syntax(tmp_path, clean_env):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH")
    js = tmp_path / "dashboard.js"
    js.write_text(main_script(), encoding="utf-8")
    result = subprocess.run([node, "--check", str(js)], capture_output=True, text=True, timeout=60, env=clean_env)
    assert result.returncode == 0, result.stderr


def find_chrome() -> str | None:
    """LITELLM_LENS_CHROME, else a chrome-headless-shell (Playwright's cache or PATH).

    Full Chrome is only used when named explicitly: with --dump-dom it can stay running
    after the page loads (seen with Chrome for Testing on macOS).
    """
    if CHROME_ENV:
        return CHROME_ENV
    home = Path.home()
    for cache in (home / "Library/Caches/ms-playwright", home / ".cache/ms-playwright"):
        shells = sorted(cache.glob("chromium_headless_shell-*/**/chrome-headless-shell"))
        if shells:
            return str(shells[-1])
    return shutil.which("chrome-headless-shell")


def element_text(dom: str, pattern: str) -> str:
    match = re.search(pattern, dom, re.S)
    assert match, pattern
    return unescape(re.sub(r"<[^>]+>", " ", match.group(1))).strip()


def test_headless_render(tmp_path, clean_env):
    chrome = find_chrome()
    if not chrome:
        pytest.skip("no chrome-headless-shell found (or set LITELLM_LENS_CHROME)")
    data = build_sample(now=datetime(2026, 11, 20, 12, tzinfo=timezone.utc))
    page = export.write_file(tmp_path / "dashboard.html", data)
    result = subprocess.run(
        [
            chrome,
            "--headless",
            "--no-sandbox",
            "--disable-gpu",
            "--no-first-run",
            f"--user-data-dir={tmp_path / 'profile'}",
            "--virtual-time-budget=5000",
            "--dump-dom",
            page.as_uri(),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        env=clean_env,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    dom = result.stdout
    headline = element_text(dom, r'id="sum-headline"[^>]*>(.*?)</p>')
    assert "$" in headline and "spent" in headline, headline
    status = element_text(dom, r'id="status"[^>]*>\s*<summary>(.*?)</summary>')
    assert "Checking" not in status
    assert "checks" in status, status
