"""Validate passive previews and match plain text supplied by Chromium.

This is a benchmark acceptance filter, not a sanitizer or a browser sandbox.
Render only with scripts, navigation and network access independently denied.
"""

from dataclasses import dataclass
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


def validate_html(markup: str) -> Rejection | None:
    """Return None for accepted previews, otherwise a safe stage and reason."""
    if len(markup) > 512_000 or not markup.strip():
        return Rejection("html", "size")
    try:
        parser = html5lib.HTMLParser()
        tree = parser.parse(markup)
        for element in tree.iter():
            if isinstance(element.tag, str):  # Skip comments.
                _check_element(element)
        if any(not code.startswith("expected-doctype-but-got-") for _, code, _ in parser.errors):
            return Rejection("html", "syntax")
    except Rejection as error:
        return Rejection(error.stage, error.token)
    except (ValueError, AssertionError, RecursionError, OverflowError):
        return Rejection("html", "parse-error")
    return None


def has_visible_fact(visible_text: str, *terms: str) -> bool:
    """Match whole terms in any order in one rendered fact group, supplied as plain text."""
    def normalize(text):
        return " ".join(text.casefold().replace("’", "'").replace("−", "-").split())

    text = normalize(visible_text)
    for term in terms:
        term = normalize(term)
        if not term:
            return False
        pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
        # Protect numeric edges even in phrases such as "24 hours" or "online 15".
        if term[0].isdecimal() or term[0] in "+-.,":
            pattern = r"(?<![+.,-])" + pattern
        if term[-1].isdecimal():
            pattern += r"(?![.,]\d)"
        if not re.search(pattern, text):
            return False
    return bool(terms)


def check_disclosure(visible_text: str, *terms: str, collapsed_text: str = "") -> Rejection | None:
    """Require every term before consent. Collapsed text only diagnoses a failure."""
    missing = [term for term in terms if not has_visible_fact(visible_text, term)]
    if terms and not missing:
        return None
    if has_visible_fact(collapsed_text, *missing):
        return Rejection("disclosure", "collapsed-only")
    return Rejection("disclosure", "missing")
