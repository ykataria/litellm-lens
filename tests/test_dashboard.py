"""Checks on the dashboard template, from Python (plus node and Chrome when present)."""

from __future__ import annotations

import json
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


def render_dom(chrome: str, tmp_path: Path, clean_env: dict[str, str], data: dict, script: str = "") -> str:
    """The page's DOM after load; ``script`` runs after the page's own script, to drive it."""
    page = export.write_file(tmp_path / "dashboard.html", data)
    if script:
        text = page.read_text(encoding="utf-8")
        cut = text.rindex("</body>")
        page.write_text(f"{text[:cut]}<script>{script}</script>\n{text[cut:]}", encoding="utf-8")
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
    return result.stdout


def test_headless_render(tmp_path, clean_env):
    chrome = find_chrome()
    if not chrome:
        pytest.skip("no chrome-headless-shell found (or set LITELLM_LENS_CHROME)")
    data = build_sample(now=datetime(2026, 11, 20, 12, tzinfo=timezone.utc))
    dom = render_dom(chrome, tmp_path, clean_env, data)
    headline = element_text(dom, r'id="sum-headline"[^>]*>(.*?)</p>')
    assert "$" in headline and "spent so far in November" in headline, headline
    assert re.search(r'data-p="this_month"[^>]*aria-pressed="true"', dom), "This month should be default"
    status = element_text(dom, r'id="status"[^>]*>\s*<summary>(.*?)</summary>')
    assert "Checking" not in status
    assert "checks" in status, status
    # User-level model breakdown & new insights
    assert 'class="bd-filter"' in dom
    assert 'class="exp-btn"' in dom
    assert 'class="mix-bar"' in dom
    insights = element_text(dom, r'id="insights"[^>]*>(.*?)</ul>')
    for chip in ("Users", "Movers", "Rhythm", "Models"):
        assert chip in insights, insights


def test_headless_render_without_user_model_daily(tmp_path, clean_env):
    """Older data.json files without user_model_daily still render without error."""
    chrome = find_chrome()
    if not chrome:
        pytest.skip("no chrome-headless-shell found (or set LITELLM_LENS_CHROME)")
    data = build_sample(now=datetime(2026, 11, 20, 12, tzinfo=timezone.utc))
    data.pop("user_model_daily", None)
    dom = render_dom(chrome, tmp_path, clean_env, data)
    headline = element_text(dom, r'id="sum-headline"[^>]*>(.*?)</p>')
    assert "$" in headline and "spent so far in November" in headline, headline
    status = element_text(dom, r'id="status"[^>]*>\s*<summary>(.*?)</summary>')
    assert "could not be drawn" not in status
    assert "checks" in status, status
    assert 'class="exp-btn"' not in dom


# Drives the breakdown table and writes what it saw, as JSON, into <pre id="test-out">.
INTERACT = """
setTimeout(function () {
  var out = {};
  function q(sel) { return document.querySelectorAll(sel); }
  function ctrl(re) {
    return [].filter.call(q('#bd-controls button'), function (b) { return re.test(b.textContent); })[0];
  }
  q('#breakdown .exp-btn')[0].click();
  out.expanded = q('#breakdown .exp-btn[aria-expanded="true"]').length;
  out.subRows = q('#breakdown tr.sub-row').length;
  ctrl(/Collapse all/).click();
  out.subRowsAfterCollapse = q('#breakdown tr.sub-row').length;
  ctrl(/Expand all/).click();
  out.expandedAll = q('#breakdown .exp-btn[aria-expanded="true"]').length;
  out.expandable = q('#breakdown .exp-btn').length;
  var sel = document.querySelector('#bd-controls select.bd-filter');
  sel.value = 'claude-opus-5-5';
  sel.dispatchEvent(new Event('change'));
  out.filterSub = document.getElementById('bd-sub').textContent;
  out.filterFoot = document.querySelector('#breakdown .table-foot').textContent;
  out.filterMixBars = q('#breakdown .mix-bar').length;
  out.filterRows = q('#breakdown tbody tr').length;
  document.querySelector('#bd-tabs [data-dim="model"]').click();
  q('#breakdown .exp-btn')[0].click();
  out.modelSubRows = q('#breakdown tr.sub-row').length;
  var pre = document.createElement('pre'); pre.id = 'test-out'; pre.textContent = JSON.stringify(out);
  document.body.appendChild(pre);
}, 0);
"""


def test_headless_breakdown_expand_and_filter(tmp_path, clean_env):
    chrome = find_chrome()
    if not chrome:
        pytest.skip("no chrome-headless-shell found (or set LITELLM_LENS_CHROME)")
    data = build_sample(now=datetime(2026, 11, 20, 12, tzinfo=timezone.utc))
    dom = render_dom(chrome, tmp_path, clean_env, data, INTERACT)
    out = json.loads(element_text(dom, r'<pre id="test-out">(.*?)</pre>'))
    assert out["expanded"] == 1 and out["subRows"] > 0, out
    assert out["subRowsAfterCollapse"] == 0, out
    assert out["expandedAll"] == out["expandable"] > 1, out
    assert out["filterSub"].startswith("Filtered to claude-opus-5-5"), out
    assert "using claude-opus-5-5" in out["filterFoot"], out
    assert out["filterMixBars"] == 0 and out["filterRows"] > 0, out
    assert out["modelSubRows"] > 0, out


def suggestions(dom: str) -> str:
    return element_text(dom, r'id="suggestions"[^>]*>(.*?)</ul>')


NEW_SUGGESTIONS = (
    "Investigate cold cache writes on claude-sonnet-5-5",
    "Investigate failed requests",
    "Assign teams or users to unattributed spend",
    "Review Opus defaults for",
)


def test_headless_new_suggestions_fire_on_their_rules(tmp_path, clean_env):
    chrome = find_chrome()
    if not chrome:
        pytest.skip("no chrome-headless-shell found (or set LITELLM_LENS_CHROME)")
    data = build_sample(now=datetime(2026, 11, 20, 12, tzinfo=timezone.utc))
    november = [r for r in data["daily"]["model"] if r["day"].startswith("2026-11")]
    usd = sum(r["usd"] for r in november)
    requests = sum(r["requests"] for r in november)
    for r in november:
        if r["key"] == "claude-sonnet-5-5":  # cache writes above reads
            r["cache_write_tokens"], r["cache_read_tokens"] = r["input_tokens"] // 2, r["input_tokens"] // 10
        if r["key"] == "claude-opus-5-5":  # Opus small overall, still most of some users' premium spend
            r["usd"] *= 0.05
    for r in data["user_model_daily"]:  # ...and most of priya's
        if (
            r["day"].startswith("2026-11")
            and r["user"] == "priya.sharma@example.com"
            and r["model"] == "claude-opus-5-5"
        ):
            r["usd"] *= 20
    data["daily"]["model"].append(
        {
            "day": "2026-11-10",
            "key": export.NO_TOKENS_ROW,
            **dict.fromkeys(export.METRICS, 0),
            "requests": requests // 10,
        }
    )
    data["daily"]["team"].append(
        {"day": "2026-11-10", "key": export.NO_TEAM_ROW, **dict.fromkeys(export.METRICS, 0), "usd": round(usd * 0.3, 6)}
    )
    text = suggestions(render_dom(chrome, tmp_path, clean_env, data))
    for title in NEW_SUGGESTIONS:
        assert title in text, text
    assert "Use Opus less" not in text, text


def test_headless_new_suggestions_stay_quiet_on_the_sample(tmp_path, clean_env):
    chrome = find_chrome()
    if not chrome:
        pytest.skip("no chrome-headless-shell found (or set LITELLM_LENS_CHROME)")
    data = build_sample(now=datetime(2026, 11, 20, 12, tzinfo=timezone.utc))
    text = suggestions(render_dom(chrome, tmp_path, clean_env, data))
    for title in NEW_SUGGESTIONS:
        assert title not in text, text


def test_headless_dynamic_model_slots_recognize_new_models(tmp_path, clean_env):
    """Newly enabled models get named chart slots in the selected range instead of hiding in Other."""
    chrome = find_chrome()
    if not chrome:
        pytest.skip("no chrome-headless-shell found (or set LITELLM_LENS_CHROME)")
    data = build_sample(now=datetime(2026, 11, 20, 12, tzinfo=timezone.utc))
    # Add 10 high-spend retired models in August so they would saturate any static full-history slot cap.
    for i in range(1, 11):
        data["daily"]["model"].append(
            {
                "day": "2026-08-15",
                "key": f"retired-model-{i}",
                **dict.fromkeys(export.METRICS, 0),
                "usd": 500.0 + i,
                "input_tokens": 5_000_000,
                "output_tokens": 100_000,
                "requests": 100,
            }
        )
    # Add two newly enabled models in November, including one with tiny initial spend.
    data["daily"]["model"].extend(
        [
            {
                "day": "2026-11-19",
                "key": "claude-sonnet-5-6",
                **dict.fromkeys(export.METRICS, 0),
                "usd": 45.0,
                "input_tokens": 1_000_000,
                "output_tokens": 50_000,
                "requests": 50,
            },
            {
                "day": "2026-11-19",
                "key": "claude-opus-5-6",
                **dict.fromkeys(export.METRICS, 0),
                "usd": 0.25,
                "input_tokens": 10_000,
                "output_tokens": 500,
                "requests": 2,
            },
        ]
    )
    script = """
    setTimeout(function () {
      function legend() {
        return [].map.call(document.querySelectorAll('#chart-legend .item'), function (e) { return e.textContent; });
      }
      var out = { thisMonth: legend() };
      document.querySelector('#range-presets [data-p="all"]').click();
      out.all = legend();
      var pre = document.createElement('pre'); pre.id = 'slot-out'; pre.textContent = JSON.stringify(out);
      document.body.appendChild(pre);
    }, 0);
    """
    dom = render_dom(chrome, tmp_path, clean_env, data, script)
    out = json.loads(element_text(dom, r'<pre id="slot-out">(.*?)</pre>'))
    assert "claude-sonnet-5-6" in out["thisMonth"], out
    assert "claude-opus-5-6" in out["thisMonth"], out
    assert not any(item.startswith("Other") for item in out["thisMonth"]), out
    assert any(item.startswith("Other") for item in out["all"]), out
