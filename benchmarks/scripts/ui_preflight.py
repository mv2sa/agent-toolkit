"""Offline checks for small, self-contained HTML previews.

This is a benchmark acceptance filter, not a sanitizer or a browser sandbox.
Render only with scripts, navigation and network access independently denied.
"""

from dataclasses import dataclass
from html.parser import HTMLParser
import re

import html5lib
import tinycss2


_HTML = set("""
    html head title meta style body main header footer nav section article aside
    h1 h2 h3 h4 h5 h6 hgroup div span p br hr wbr pre code kbd samp var blockquote
    b strong i em u s small sub sup mark time abbr q cite del ins bdi bdo data
    ul ol li dl dt dd table caption colgroup col thead tbody tfoot tr th td
    figure figcaption img a button input label select option optgroup textarea
    fieldset legend output progress meter details summary dialog address
""".split())
_SVG = set("""
    svg g title desc metadata style defs symbol use path rect circle ellipse line polygon polyline
    text tspan textPath clipPath mask pattern marker linearGradient radialGradient stop
    filter feDropShadow feGaussianBlur feOffset feMerge feMergeNode feColorMatrix
    feFlood feComposite feBlend feComponentTransfer feFuncA feFuncR feFuncG feFuncB
    feConvolveMatrix feDiffuseLighting feDisplacementMap feDistantLight feMorphology
    fePointLight feSpecularLighting feSpotLight feTile feTurbulence
""".lower().split())
_ATTRS = set("""
    id class lang dir role tabindex hidden inert title style open disabled readonly
    checked selected multiple required autofocus autocomplete placeholder type name
    value for min max step low high optimum size maxlength minlength rows cols wrap
    datetime alt width height colspan rowspan scope span start reversed charset content
    viewBox preserveAspectRatio x y x1 y1 x2 y2 cx cy r rx ry fx fy d points dx dy
    pathLength transform rotate textLength lengthAdjust gradientUnits gradientTransform
    spreadMethod offset clipPathUnits maskUnits maskContentUnits patternUnits
    patternTransform patternContentUnits markerUnits refX refY markerWidth markerHeight
    orient filterUnits primitiveUnits in in2 result stdDeviation mode operator values
    k1 k2 k3 k4 slope intercept amplitude exponent tableValues scale radius seed
    baseFrequency numOctaves stitchTiles xChannelSelector yChannelSelector
""".lower().split())
_PRESENTATION = set("""
    fill fill-opacity fill-rule stroke stroke-width stroke-opacity stroke-linecap
    stroke-linejoin stroke-dasharray stroke-dashoffset stroke-miterlimit opacity
    color color-interpolation-filters stop-color stop-opacity flood-color flood-opacity
    mask clip-path clip-rule filter marker-start marker-mid marker-end vector-effect
    text-anchor dominant-baseline font-family font-size font-weight letter-spacing
    display visibility pointer-events shape-rendering paint-order overflow
""".split())
_FRAGMENT = re.compile(r"#[\w.:-]+", re.ASCII)
_URL = re.compile(r"//|(?:https?|javascript|vbscript|data|file|blob):", re.I)
_SVG_NS = "http://www.w3.org/2000/svg"
_XLINK_NS = "http://www.w3.org/1999/xlink"
_XMLNS = "{http://www.w3.org/2000/xmlns/}"
_CSS_FUNCTIONS = set("""
    var calc min max clamp minmax repeat fit-content rgb rgba hsl hsla hwb oklch
    oklab lch lab color color-mix light-dark linear-gradient radial-gradient
    conic-gradient repeating-linear-gradient repeating-radial-gradient
    repeating-conic-gradient blur brightness contrast drop-shadow grayscale
    hue-rotate invert opacity saturate sepia matrix matrix3d translate translatex
    translatey translatez translate3d scale scalex scaley scalez scale3d rotate
    rotatex rotatey rotatez rotate3d skew skewx skewy perspective cubic-bezier steps
    circle ellipse inset polygon path counter counters attr env is where has not
    nth-child nth-last-child nth-of-type nth-last-of-type
""".split())


@dataclass
class Rejection(ValueError):
    """Only fixed vocabulary is safe to include in aggregate reports."""

    stage: str
    token: str


def _check_css(text: str) -> None:
    if _URL.search("".join(text.split())):
        raise Rejection("css", "external-reference")
    pending = tinycss2.parse_component_value_list(text, skip_comments=True)
    while pending:
        token = pending.pop()
        if token.type == "error":
            raise Rejection("css", "syntax")
        if token.type == "at-keyword" and token.lower_value not in {
            "media", "supports", "layer", "container", "keyframes",
        }:
            raise Rejection("css", "at-rule")
        if token.type == "url" and not _FRAGMENT.fullmatch(token.value):
            raise Rejection("css", "url")
        if token.type == "function":
            if token.lower_name == "url":
                args = [a for a in token.arguments if a.type != "whitespace"]
                if len(args) != 1 or args[0].type != "string" or not _FRAGMENT.fullmatch(args[0].value):
                    raise Rejection("css", "url")
            elif token.lower_name not in _CSS_FUNCTIONS:
                raise Rejection("css", "function")
            pending.extend(token.arguments)
        elif token.type in {"() block", "[] block", "{} block"}:
            pending.extend(token.content)


def _check_element(element) -> None:
    namespace, tag = element.tag[1:].split("}", 1)
    tag = tag.lower()
    svg = namespace == _SVG_NS
    if namespace not in {_SVG_NS, "http://www.w3.org/1999/xhtml"} or tag not in (_SVG if svg else _HTML):
        raise Rejection("html", "disallowed-tag")
    if tag == "style":
        if len(element):
            raise Rejection("css", "nested-markup")
        _check_css(element.text or "")
    if tag == "use" and not {"href", f"{{{_XLINK_NS}}}href"}.intersection(element.attrib):
        raise Rejection("attribute", "missing-fragment")
    # Browsers can implicitly close members of an exclusive disclosure group.
    if tag == "details" and "name" in element.attrib:
        raise Rejection("attribute", "grouped-details")
    for key, value in element.attrib.items():
        key = key.lower()
        if svg and (key, value) in {
            (_XMLNS + "xmlns", _SVG_NS), (_XMLNS + "xlink", _XLINK_NS),
        }:
            continue
        if key == "style" or key in _PRESENTATION:
            _check_css(value)
        elif key in {"href", f"{{{_XLINK_NS}}}href"}:
            if not _FRAGMENT.fullmatch(value):
                raise Rejection("attribute", "nonlocal-reference")
        elif key.startswith("on"):
            raise Rejection("attribute", "event-handler")
        elif key not in _ATTRS and not re.fullmatch(r"(?:aria|data)-[\w-]+", key):
            raise Rejection("attribute", "disallowed-name")
        elif _URL.search("".join(value.split())) or (key == "charset" and value.lower() != "utf-8"):
            raise Rejection("attribute", "disallowed-value")


def _validated_tree(markup: str):
    if not markup.strip() or len(markup) > 512_000:
        raise Rejection("html", "size")
    try:
        parser = html5lib.HTMLParser()
        tree = parser.parse(markup)
        for element in tree.iter():
            if isinstance(element.tag, str):  # Skip comments.
                _check_element(element)
        if any(not code.startswith("expected-doctype-but-got-") for _, code, _ in parser.errors):
            raise Rejection("html", "syntax")
        return tree
    except Rejection:
        raise
    except (ValueError, AssertionError, RecursionError, OverflowError):
        raise Rejection("html", "parse-error") from None


def validate_html(markup: str) -> Rejection | None:
    """Return None for accepted previews, otherwise a safe stage and reason."""
    try:
        _validated_tree(markup)
    except Rejection as error:
        return Rejection(error.stage, error.token)
    return None


@dataclass
class _Frame:
    tag: str
    hidden: bool
    closed: bool = False
    summary_seen: bool = False
    in_scope: bool = False
    item_layout: bool = False
    boundary: bool = False


_BOUNDARIES = set("""
    main header footer nav section article aside h1 h2 h3 h4 h5 h6 hgroup div p br hr
    pre blockquote ul ol li dl dt dd table caption thead tbody tfoot tr th td figure
    figcaption fieldset legend details summary dialog address text
""".split())
_VOID = {"br", "hr", "wbr", "img", "input", "meta", "col"}
_SVG_TEXT = {"text", "tspan", "textpath"}
_VISIBLE_VALUES = {
    "display": set("""
        block inline inline-block flex inline-flex grid inline-grid contents flow-root
        list-item table inline-table table-row table-cell table-caption table-column
        table-row-group table-header-group table-footer-group table-column-group ruby
    """.split()),
    "visibility": {"visible"},
    "content-visibility": {"visible", "auto"},
    "opacity": set(),
}
_HIDDEN_VALUES = {"display": {"none"}, "visibility": {"hidden", "collapse"}, "content-visibility": {"hidden"}}


def _style_value(name, tokens) -> str | float | None:
    """Return None for unsupported values so they cannot cancel a known declaration."""
    values = [token for token in tokens if token.type != "whitespace"]
    if len(values) != 1:
        return None
    value = values[0]
    if name == "opacity" and value.type in {"number", "percentage"}:
        return value.value
    if value.type == "ident":
        if value.lower_value in _HIDDEN_VALUES.get(name, ()) or value.lower_value in _VISIBLE_VALUES[name]:
            return value.lower_value
        if value.lower_value in {
            "initial", "inherit", "unset", "revert", "revert-layer",
        }:
            return value.lower_value
    return None


def _inline_layout(attributes, svg: bool) -> tuple[bool, str | None]:
    # Presentation attributes have lower precedence than inline declarations.
    winners = {}
    if svg:
        for name in ("display", "visibility", "opacity"):
            if name in attributes:
                tokens = tinycss2.parse_component_value_list(attributes[name], skip_comments=True)
                winners[name] = _style_value(name, tokens)
    important = set()
    style = attributes.get("style", "")
    for item in tinycss2.parse_declaration_list(style, skip_comments=True, skip_whitespace=True):
        if item.type != "declaration" or item.lower_name not in _VISIBLE_VALUES:
            continue
        name = item.lower_name
        if name in important and not item.important:
            continue
        value = _style_value(name, item.value)
        if value is not None:
            winners[name] = value
            if item.important:
                important.add(name)
    opacity = winners.get("opacity")
    hidden = (isinstance(opacity, (float, int)) and opacity <= 0) or any(
        winners.get(name) in values for name, values in _HIDDEN_VALUES.items()
    )
    return hidden, winners.get("display")


class _VisibleText(HTMLParser):
    """Walk normalized HTML with explicit end tags, including optional ones."""

    def __init__(self, scope_id, before_id):
        super().__init__()
        self.stack = [_Frame("document", False, in_scope=scope_id is None)]
        self.scope_id = scope_id
        self.before_id = before_id
        self.boundary_seen = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        parent = self.stack[-1]
        attributes = dict(attrs)
        element_id = attributes.get("id")
        summary = tag == "summary" and not parent.summary_seen
        parent.summary_seen |= summary
        svg = tag in _SVG
        style_hidden, display = _inline_layout(attributes, svg)
        hidden = (
            parent.hidden or style_hidden or (parent.closed and not summary)
            or tag in {"head", "select", "textarea"}
            or (svg and tag not in {"svg", "g"} and tag not in _SVG_TEXT)
            or (tag in {"tspan", "textpath"} and parent.tag not in _SVG_TEXT)
            or (tag == "input" and attributes.get("type", "").lower() == "hidden")
            or "hidden" in attributes or attributes.get("aria-hidden", "").lower() == "true"
            or (tag == "dialog" and "open" not in attributes)
        )
        if self.before_id and element_id == self.before_id:
            if hidden:
                raise Rejection("visibility", "hidden-boundary")
            self.boundary_seen = True
        # Each direct flex/grid item is a separate box. Its inline descendants
        # still form continuous words and numbers.
        item_layout = display in {"flex", "inline-flex", "grid", "inline-grid"}
        boundary = not hidden and (parent.item_layout or tag in _BOUNDARIES or display in {"block", "grid", "flex"})
        if boundary:
            self.parts.append(" ")
        if tag in _VOID:
            return
        closed = tag == "details" and "open" not in attributes
        in_scope = parent.in_scope or element_id == self.scope_id
        self.stack.append(_Frame(tag, hidden, closed, in_scope=in_scope, item_layout=item_layout, boundary=boundary))

    def handle_endtag(self, tag):
        # html5lib serializes some void elements, including wbr, with an end tag.
        if tag in _VOID:
            return
        if self.stack[-1].tag != tag:
            raise Rejection("visibility", "unbalanced")
        frame = self.stack.pop()
        if frame.boundary:
            self.parts.append(" ")

    def handle_data(self, data):
        parent = self.stack[-1]
        if parent.tag in {"svg", "g"}:
            return
        if parent.in_scope and not (self.boundary_seen or parent.hidden or parent.closed):
            self.parts.append(data)


def visible_text(markup: str, *, scope_id: str | None = None, before_id: str | None = None) -> str:
    """Scope within the original document so hidden ancestors still count.

    Optionally stop at a visible control. Confirm CSS and layout in the renderer.
    """
    tree = _validated_tree(markup)
    for target in (scope_id, before_id):
        if target is not None and (not target or sum(el.get("id") == target for el in tree.iter()) != 1):
            raise Rejection("visibility", "missing-or-ambiguous-id")
    parser = _VisibleText(scope_id, before_id)
    parser.feed(html5lib.serialize(tree, omit_optional_tags=False, quote_attr_values="always"))
    parser.close()
    if len(parser.stack) != 1 or (before_id and not parser.boundary_seen):
        raise Rejection("visibility", "unbalanced")
    return " ".join("".join(parser.parts).split())


def has_visible_fact(
    markup: str, *terms: str, scope_id: str | None = None, before_id: str | None = None,
) -> bool:
    """Match whole terms in any order within ONE caller-selected fact or warning."""
    def normalize(text):
        return " ".join(text.casefold().replace("’", "'").split())

    text = normalize(visible_text(markup, scope_id=scope_id, before_id=before_id))
    for term in terms:
        term = normalize(term)
        if not term:
            return False
        pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
        if re.fullmatch(r"[+−-]?(?:\d+|[.,]\d+)(?:[.,]\d+)*", term):
            pattern = r"(?<![+−.,-])" + pattern + r"(?![.,]\d)"
        if not re.search(pattern, text):
            return False
    return bool(terms)
