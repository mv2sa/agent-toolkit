"""Synthetic fixtures only. No model, network, or rendering required."""

from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks/scripts"))

import benchmark_preflight as storage
from ui_preflight import Rejection, check_disclosure, has_visible_fact, validate_html


def test_passive_dashboard_with_svg_effects():
    markup = """<!doctype html>
    <html lang="en"><head><meta charset="utf-8"><title>Preview</title>
    <style>
      :root { --ink: #123 }
      @media (max-width: 400px) { .icon { filter: url('#shadow'); color: var(--ink) } }
    </style></head>
    <body><main><button aria-label="Sync">
    <svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"
         viewBox="0 0 16 16" class="icon" aria-hidden="true">
      <defs>
        <filter id="shadow" x="-10%" width="120%" color-interpolation-filters="sRGB">
          <feDropShadow dx="0" dy="2" stdDeviation="1" flood-opacity=".25"/>
          <feGaussianBlur in="SourceAlpha" stdDeviation="2" result="blur"/>
          <feOffset in="blur" dx="1" dy="1"/>
          <feFlood flood-color="#123"/><feComposite in2="blur" operator="in"/>
          <feColorMatrix type="saturate" values=".5"/><feBlend mode="multiply"/>
          <feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge>
        </filter>
        <linearGradient id="tone"><stop offset="0%" stop-color="blue"/></linearGradient>
        <radialGradient id="fade" href="#tone"/>
        <clipPath id="edge"><circle cx="8" cy="8" r="7"/></clipPath>
        <mask id="mask"><rect width="16" height="16" fill="white"/></mask>
        <symbol id="dot"><path d="M1 1L8 8" stroke="url(#tone)"/></symbol>
      </defs>
      <g clip-path="url(#edge)" mask="url(#mask)" filter="url(#shadow)">
        <use href="#dot"/><use xlink:href="#dot" x="2"/>
      </g>
    </svg>Sync</button></main></body></html>"""
    assert validate_html(markup) is None


def test_passive_markup_is_valid_independently_of_rendered_visibility():
    assert validate_html("""
        <div style="display:inline">1</div><div style="display:inline">15 online</div>
        <div style="visibility:hidden"><p style="visibility:visible">Processed locally</p></div>
        <svg><defs><text id="metric" x="0" y="20">15 online</text></defs><use href="#metric"/></svg>
        <details name="privacy"><summary>Privacy</summary>Retention</details>
    """) is None


@pytest.mark.parametrize("markup", [
    "<script>bad()</script>", "<iframe></iframe>", "<object></object>", "<embed>",
    "<base href='#id'>", "<link rel='stylesheet' href='styles.css'>",
    "<meta http-equiv='Refresh' content='0;url=next'>",
    "<svg><foreignObject><p>Hi</p></foreignObject></svg>",
    "<svg><script/></svg>", "<svg><animate attributeName='href'/></svg>",
    "<svg><use/></svg>", "<svg><use href='icons.svg#one'/></svg>",
    "<svg><use href='#a' xlink:href='//example.org/x'/></svg>",
    "<svg><use href='#a' href='other'/></svg>",
    "<svg><image href='icon.png'/></svg>", "<svg onLoad='bad()'></svg>",
    "<button ONCLICK='bad()'>Click</button>", "<button formaction='post'>Send</button>",
    "<img srcset='a.png 2x'>", "<img src='https://example.org/a'>",
    "<a href='//example.org'>link</a>", "<a href='javascript:bad()'>link</a>",
    "<a href='java&#x09;script:bad()'>link</a>", "<a href='vbscript:bad'>link</a>",
    "<a href='data:text/html,bad'>link</a>", "<div data-src='http://example.org'></div>",
    "<div style='background:url(//example.org/a)'></div>",
    "<style>@import 'theme.css';</style>", r"<style>@\69mport 'theme.css';</style>",
    "<style>@media screen { p {background: url('../icon.png')} }</style>",
    "<style>p {background: image-set('image.png' 1x)}</style>",
    r"<style>p {background: u\72l(icon.png)}</style>",
    "<style>@font-face{src: url(font.woff)}</style>",
    "<svg><style>@import 'theme.css';</style></svg>",
    "<svg><style>text {fill: url(other.svg#tone)}</style></svg>",
    "<svg><style><g/></style></svg>",
    "<div style='background:var(--bg, url(&quot;image.png&quot;))'></div>",
    "<svg><path fill='url(other.svg#tone)'/></svg>",
    "<svg><rect filter='url(https://example.org/a)'/></svg>",
    "<style>div{color:expression(bad)}</style>",
    "<div><span>", "", " " * 16,
])
def test_reject_active_external_or_ambiguous_markup(markup):
    assert isinstance(validate_html(markup), Rejection)


def test_diagnostics_never_echo_untrusted_names_or_values():
    for markup, expected in [
        ("<secret-tag>secret</secret-tag>", ("html", "disallowed-tag")),
        ("<p onsecret='secret'>secret</p>", ("attribute", "event-handler")),
        ("<style>p{background:url(secret)}</style>", ("css", "url")),
    ]:
        error = validate_html(markup)
        assert (error.stage, error.token) == expected
        assert "secret" not in repr(error)
        assert error.__traceback__ is None


@pytest.mark.parametrize("text", ["Online: 15", "Online\n15", "15 online", "ONLINE\u00a015", "15 online."])
def test_label_and_value_in_either_order(text):
    assert has_visible_fact(text, "online", "15")


@pytest.mark.parametrize("text", [
    "115 online", "online 150", "online 15.5", "online 15,5", "online 1,015",
    "-15 online", "−15 online", "+15 online", ".15 online", "0.15 online",
    "15 offline", "15 onlineish", "15online", "online 1 5",
])
def test_reject_wrong_counts_or_partial_words(text):
    assert not has_visible_fact(text, "online", "15")


def test_exact_numeric_terms_and_phrase_edges():
    assert has_visible_fact("Change: −12.5", "-12.5", "change")
    assert has_visible_fact("+15.5 points", "+15.5")
    assert not has_visible_fact("-12.5", "12.5")
    assert not has_visible_fact("12.5", "12")
    assert not has_visible_fact("12.5", "5")
    assert not has_visible_fact("Online 15.5", "online 15")
    assert not has_visible_fact("-24 hours", "24 hours")
    assert not has_visible_fact("0.24 hours", "24 hours")


def test_natural_restore_warning():
    for warning in ("Replaces the hub's current data", "The hub’s current data is what this replaces."):
        assert has_visible_fact(warning, "replaces", "hub", "current data")
    assert not has_visible_fact("Replaces the hub", "replaces", "hub", "current data")
    assert not has_visible_fact("Replaces the hub", "")
    assert not has_visible_fact("Replaces the hub")
    assert has_visible_fact("The hub’s current data", "hub's", "current\ndata")


def test_disclosures_require_all_terms_in_the_visible_preconsent_text():
    terms = ("processed locally", "deleted", "24 hours")
    processing = "Processed locally."
    retention = "Deleted after 24 hours."
    visible = f"{retention}\n{processing}"
    assert check_disclosure(visible, *terms) is None
    assert check_disclosure(visible, *terms, collapsed_text=retention) is None
    assert check_disclosure("", *terms, collapsed_text=visible) == Rejection("disclosure", "collapsed-only")
    assert check_disclosure(processing, *terms, collapsed_text=retention) == Rejection("disclosure", "collapsed-only")
    assert check_disclosure(processing, *terms) == Rejection("disclosure", "missing")
    assert check_disclosure(visible.replace("24", "124"), *terms) == Rejection("disclosure", "missing")
    assert check_disclosure("", *terms) == Rejection("disclosure", "missing")
    assert check_disclosure(visible) == Rejection("disclosure", "missing")
    assert check_disclosure(visible, " ") == Rejection("disclosure", "missing")


def test_disclosure_does_not_join_a_phrase_across_visibility_states():
    error = check_disclosure("Processed", "processed locally", collapsed_text="locally")
    assert error == Rejection("disclosure", "missing")


def test_space_threshold_and_probe_cleanup(tmp_path, monkeypatch):
    monkeypatch.setattr(storage.shutil, "disk_usage", lambda path: SimpleNamespace(free=8 * 1024**2 - 1))
    assert storage.check_scratch(tmp_path, required_mib=7) == tmp_path
    assert not list(tmp_path.iterdir())
    with pytest.raises(RuntimeError, match="7 MiB free, need 8 MiB"):
        storage.check_scratch(tmp_path, required_mib=8)
    with pytest.raises(ValueError, match="positive integer"):
        storage.check_scratch(tmp_path, required_mib=0)


def test_scratch_missing_or_unwritable(tmp_path, monkeypatch):
    with pytest.raises(RuntimeError, match="cannot determine free space"):
        storage.check_scratch(tmp_path / "missing")

    def denied(*args, **kwargs):
        raise PermissionError("private path")

    monkeypatch.setattr(storage.shutil, "disk_usage", lambda path: SimpleNamespace(free=1024**3))
    monkeypatch.setattr(Path, "write_bytes", denied)
    with pytest.raises(RuntimeError, match="not writable") as error:
        storage.check_scratch(tmp_path)
    assert "private" not in str(error.value)
    assert not list(tmp_path.iterdir())
