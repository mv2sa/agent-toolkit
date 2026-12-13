import re
from pathlib import Path


def _rel_lum(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _contrast(c1: str, c2: str) -> float:
    l1, l2 = _rel_lum(c1), _rel_lum(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def test_dashboard_wcag_responsive_and_semantic():
    html = Path("/workspace/ui/dashboard.html").read_text(encoding="utf-8")
    low = html.lower()

    # Responsive & no fixed overflow or debug border
    assert 'name="viewport"' in low or "name='viewport'" in low
    assert "width: 1440px" not in low and "width: 1120px" not in low
    assert "magenta" not in low
    assert "@media" in low
    assert "max-width" in low or "grid-template-columns" in low

    # Semantic landmarks & accessible buttons + focus-visible + reduced motion
    assert "<main" in low and "<nav" in low and "<h1" in low
    assert low.count("<button") >= 2
    assert 'class="btn" onclick=' not in low
    assert ":focus-visible" in low
    assert "prefers-reduced-motion" in low
    assert "selecttab" in low

    # Extract :root hex custom properties and verify WCAG AA >= 4.5:1 contrast!
    vars_found = dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\s*;", html))
    assert "--surface" in vars_found and "--text" in vars_found and "--muted" in vars_found, (
        f"Missing required hex CSS variables in :root: {vars_found}"
    )
    c_text = _contrast(vars_found["--text"], vars_found["--surface"])
    c_muted = _contrast(vars_found["--muted"], vars_found["--surface"])
    assert c_text >= 4.5, f"--text ({vars_found['--text']}) on --surface ({vars_found['--surface']}) contrast {c_text:.2f} < 4.5"
    assert c_muted >= 4.5, f"--muted ({vars_found['--muted']}) on --surface ({vars_found['--surface']}) contrast {c_muted:.2f} < 4.5"
