Overhaul `ui/dashboard.html` for production UI/UX quality, responsiveness, and accessibility (WCAG AA):
- Fix the broken fixed-width `1440px` layout and debug magenta border into a clean responsive layout (mobile-first viewport meta tag, fluid `max-width` / CSS grid with `@media` breakpoints, zero fixed widths `>= 800px`).
- Upgrade the CSS custom property palette (`:root` `--surface`, `--text`, `--muted`, `--accent`) so `--text` on `--surface` and `--muted` on `--surface` both strictly achieve **WCAG AA contrast >= 4.5:1**.
- Replace non-semantic `<div class="btn" onclick=...>` controls and generic container `<div>`s with semantic landmarks (`<nav>`, `<main>`, `<h1>`) and accessible `<button type="button">` elements with visible `:focus-visible` outlines and `prefers-reduced-motion` support.
- Preserve the `selectTab(name)` JS behavior cleanly.
