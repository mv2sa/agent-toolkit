"""Synthetic fixtures only. No model, network, or rendering required."""

from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks/scripts"))

import benchmark_preflight as storage
from ui_preflight import Rejection, has_visible_fact, validate_html, visible_text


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
    assert visible_text(markup) == "Sync"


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
    "<details open name='group'>Data</details>", "<div><span>", "", " " * 16,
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
        with pytest.raises(Rejection):
            visible_text(markup)


@pytest.mark.parametrize("markup", [
    "<p>15 online</p>", "<dl><dt>Online</dt><dd>15</dd></dl>",
    "<dt>Online</dt><dd>15</dd>", "<strong>ONLINE</strong>&nbsp;15",
])
def test_label_and_value_in_either_order(markup):
    assert has_visible_fact(markup, "online", "15")


@pytest.mark.parametrize("text", ["115 online", "online 15.5", "online 1,015", "-15 online", "15 offline"])
def test_wrong_counts_or_labels(text):
    assert not has_visible_fact(f"<p>{text}</p>", "online", "15")


@pytest.mark.parametrize("markup, expected", [
    ("<span>1</span>15 online", False),
    ("1<span>5</span> online", True),
    ("1<wbr>5 on<em>li</em>ne", True),
    ("1<!-- comment --><b>5</b> <a>on</a><small>line</small>", True),
    ("1<span hidden>2</span>5 online", True),
    ("-<span>15</span> online", False),
    ("&minus;<strong>15</strong> online", False),
    ("+<i>15</i> online", False),
    ("15<span>.5</span> online", False),
    ("2<span>,</span>15 online", False),
    (".<b>15</b> online", False),
    ("15 online<small>ish</small>", False),
])
def test_inline_fact_boundaries(markup, expected):
    assert has_visible_fact(markup, "15", "online") is expected


def test_split_decimal_is_one_value():
    markup = "12<span>.5</span> online"
    assert has_visible_fact(markup, "12.5")
    assert not has_visible_fact(markup, "12")
    assert not has_visible_fact(markup, "5")
    assert not has_visible_fact("-" + markup, "12.5")
    assert has_visible_fact("-" + markup, "-12.5")


@pytest.mark.parametrize("markup", [
    "15<br>online", "<p>15</p><div>online</div>", "<ul><li>15</li><li>online</li></ul>",
    "<table><tr><th>15</th><td>online</td></tr></table>",
    "<section><h2>15</h2>online</section>",
])
def test_structural_fact_boundaries(markup):
    assert visible_text(markup) == "15 online"


@pytest.mark.parametrize("display", ["flex", "inline-flex", "grid", "inline-grid"])
def test_layout_items_separate_facts_but_preserve_inline_text(display):
    markup = (
        f'<div style="display:{display};gap:1rem">'
        "<span>1<b>5</b></span><span>on<em>line</em></span></div>"
    )
    assert visible_text(markup) == "15 online"
    assert has_visible_fact(markup, "15", "online")


def test_layout_boundaries_follow_display_winner():
    children = "<span>1</span><span>15 online</span>"
    assert visible_text(f'<div style="display:flex;display:block">{children}</div>') == "115 online"
    assert visible_text(f'<div style="display:grid!important;display:block">{children}</div>') == "1 15 online"


@pytest.mark.parametrize("style, visible", [
    ("display:none; display:block", True),
    ("visibility:hidden; visibility:visible", True),
    ("opacity:0; opacity:1", True),
    ("content-visibility:hidden; content-visibility:auto", True),
    ("display:none !important; display:block", False),
    ("display:none !important; display:block !important", True),
    ("display:block !IMPORTANT; display:none", True),
    ("opacity:100% !important; opacity:0 !important", False),
    ("visibility:hidden; visibility:visible; opacity:0", False),
    ("display:none; display:bogus", False),
    ("opacity:0; opacity:bogus !important", False),
])
def test_inline_visibility_cascade(style, visible):
    markup = f'<p style="{style}">Processed locally</p>'
    assert has_visible_fact(markup, "processed locally") is visible


def test_rendered_svg_text():
    markup = """<svg><text x="0" y="20">1<tspan>5</tspan> on<tspan>line</tspan></text>
      <path id="curve" d="M0 0L100 0"/><text><textPath href="#curve">Sync</textPath></text>
      <text display="none" style="display:inline">Ready</text></svg>"""
    assert visible_text(markup) == "15 online Sync Ready"
    assert has_visible_fact(markup, "15", "online")
    assert not has_visible_fact("<svg><text>1<tspan>15</tspan> online</text></svg>", "15")


@pytest.mark.parametrize("content", [
    "15 online", "<title>15 online</title>", "<desc>15 online</desc>",
    "<metadata>15 online</metadata>", "<style>/* 15 online */</style>",
    "<defs><text>15 online</text></defs>", "<symbol><text>15 online</text></symbol>",
    "<clipPath><text>15 online</text></clipPath>", "<mask><text>15 online</text></mask>",
    "<filter><text>15 online</text></filter>", "<marker><text>15 online</text></marker>",
    "<pattern><text>15 online</text></pattern>", "<g opacity='0'><text>15 online</text></g>",
    "<text visibility='hidden'>15 online</text>", "<text style='opacity:0'>15 online</text>",
    "<text><tspan display='none'>15 online</tspan></text>",
])
def test_nonrendered_svg_text(content):
    assert visible_text(f"<svg>{content}</svg>") == ""


@pytest.mark.parametrize("attribute", [
    "hidden", "style='display:none'", "visibility='hidden'", "aria-hidden='true'", "opacity='0%'",
])
def test_hidden_svg_ancestors(attribute):
    assert visible_text(f"<svg {attribute}><text>15 online</text></svg>") == ""


def test_scoped_svg_preserves_consent_visibility():
    assert visible_text("<details><svg><text>15 online</text></svg></details>") == ""
    markup = '<svg><text id="label">Local<tspan>ly</tspan></text></svg><button id="ok">OK</button>'
    assert has_visible_fact(markup, "locally", scope_id="label", before_id="ok")
    assert not has_visible_fact(f"<div hidden>{markup}</div>", "locally", scope_id="label")


def test_natural_restore_warning():
    for warning in ("Replaces the hub's current data", "The hub’s current data is what this replaces."):
        assert has_visible_fact(warning, "replaces", "hub", "current data")
    assert not has_visible_fact("Replaces the hub", "replaces", "hub", "current data")
    assert not has_visible_fact("Replaces the hub", "")


def test_scope_preserves_ancestors_and_separates_unrelated_counts():
    markup = """<div id="row">Online 3</div><div>Offline 15</div>
                <details><div id="privacy">Processed locally</div></details>"""
    assert has_visible_fact(markup, "online", "3", scope_id="row")
    assert not has_visible_fact(markup, "online", "15", scope_id="row")
    assert not has_visible_fact(markup, "locally", scope_id="privacy")


def test_consent_boundary_must_be_unique_visible_and_after_disclosure():
    consent = '<button id="consent">Accept</button>'
    facts = "<p>Processed locally</p>"
    assert has_visible_fact(facts + consent, "locally", before_id="consent")
    assert not has_visible_fact(consent + facts, "locally", before_id="consent")
    for controls in ("", consent * 2, f"<details>{consent}</details>"):
        with pytest.raises(Rejection, match="visibility"):
            has_visible_fact(facts + controls, "locally", before_id="consent")


@pytest.mark.parametrize("wrapper", [
    "<details><summary>More</summary>{}</details>",
    "<details>{}<summary>More</summary></details>",
    "<details><summary>More</summary><summary>{}</summary></details>",
    "<details><details open><summary>{}</summary></details></details>",
    "<details open><details><summary>More</summary>{}</details></details>",
    "<div hidden>{}</div>", "<div aria-hidden='true'>{}</div>",
    "<div style='display: none !important'>{}</div>", "<dialog>{}</dialog>",
    "<div style='opacity:0.0'>{}</div>", "<textarea>{}</textarea>",
    "<title>{}</title>", "<!-- {} -->", "<svg><desc>{}</desc></svg>",
])
def test_consent_requires_immediately_visible_terms(wrapper):
    markup = "Processed locally." + wrapper.format("Deleted after 24 hours.") + "<button>Agree</button>"
    assert not has_visible_fact(markup, "locally", "deleted", "24 hours")


@pytest.mark.parametrize("wrapper", [
    "<p>{}</p>", "<details open><summary>Privacy</summary>{}</details>",
    "<details><summary><strong>{}</strong></summary>More</details>",
])
def test_visible_disclosure(wrapper):
    markup = wrapper.format("Deleted after 24 hours. Processed locally.") + "<button>Agree</button>"
    assert has_visible_fact(markup, "locally", "deleted", "24 hours")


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
