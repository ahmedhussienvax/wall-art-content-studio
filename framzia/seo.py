"""Local article checks and HTML output; fetching and publication stay separate."""

import ipaddress
import json
import re
import unicodedata
from html import escape
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit


REQUIRED_FIELDS = (
    "language", "title", "seo_title", "meta_description", "slug", "canonical_url",
    "og_image_url", "image_alt", "intent",
)
DEFERRED_CHECKS = [
    "Fetch published URLs to verify status, redirects, links and image availability.",
    "Check deployed robots.txt, HTTP X-Robots-Tag, sitemap and HTTPS redirects.",
    "Measure Core Web Vitals with real browser/field data; inspect mobile layouts.",
    "Verify Search Console ownership and indexing in the owner's account.",
    "Review structured data in Google's Rich Results Test; eligibility is not guaranteed.",
]
MARKDOWN_LINK = re.compile(r"(!?)\[([^\[\]\n]*)\]\(([^\s()]+)\)")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
LIST_LINE = re.compile(r"^(?:[-*+]\s+|\d+[.)]\s+)(.+)$")


def _text(metadata, field):
    content = metadata.get(field)
    return content.strip() if isinstance(content, str) else ""


def _check(identifier, passed, message):
    return {"id": identifier, "status": "pass" if passed else "fail", "passed": bool(passed), "message": message}


def _report(checks, warnings=()):
    errors = [check["message"] for check in checks if check["status"] == "fail"]
    notices = [{"id": f"{status}_{index}", "status": status, "passed": None, "message": message}
               for status, messages in (("warning", warnings), ("deferred", DEFERRED_CHECKS))
               for index, message in enumerate(messages)]
    return {"passed": not errors, "checks": checks + notices, "errors": errors,
            "warnings": list(warnings), "deferred": list(DEFERRED_CHECKS)}


def _url_parts(address):
    if not isinstance(address, str) or not address or re.search(r"[\s\\<>\"\x00-\x1f\x7f]", address):
        return None
    try:
        parsed = urlsplit(address)
        if parsed.port not in (None, 443):
            return None
        return parsed
    except ValueError:
        return None


def _public_https(address):
    parsed = _url_parts(address)
    if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return False
    hostname = parsed.hostname.lower()
    try:
        return ipaddress.ip_address(hostname).is_global
    except ValueError:
        return ("." in hostname and not hostname.endswith((".local", ".localhost", ".test", ".invalid"))
                and bool(re.fullmatch(r"[a-z0-9.-]+", hostname)) and ".." not in hostname)


def _safe_reference(address):
    parsed = _url_parts(address)
    if not parsed or address.startswith("//") or "&#" in address:
        return False
    return _public_https(address) if parsed.scheme or parsed.netloc else True


def _safe_link(address):
    parsed = _url_parts(address)
    if parsed and parsed.scheme in ("mailto", "tel"):
        return bool(parsed.path) and not parsed.netloc and "&#" not in address
    return _safe_reference(address)


def _same_site(address, site_url):
    parsed, site = _url_parts(address), _url_parts(site_url)
    if not parsed or not site or not parsed.hostname or not site.hostname:
        return False
    return parsed.hostname.removeprefix("www.") == site.hostname.removeprefix("www.")


def _other_internal_page(address, canonical):
    if not _same_site(address, canonical):
        return False
    return unquote(urlsplit(address).path).rstrip("/") != unquote(urlsplit(canonical).path).rstrip("/")


def suggest_slug(title):
    """Suggest a Unicode slug without changing any existing publication URL."""
    normalized = unicodedata.normalize("NFKC", title).casefold().strip()
    letters = "".join(character if unicodedata.category(character)[0] in "LNM" else "-"
                      for character in normalized)
    return re.sub(r"-+", "-", letters).strip("-")


def _clean_slug(slug):
    return bool(slug and len(slug) <= 120 and slug == suggest_slug(slug))


def _meaningful_alt(description):
    generic = {"image", "photo", "picture", "artwork", "mockup", "placeholder", "صورة", "لوحة"}
    return (isinstance(description, str) and description.strip().casefold() not in generic
            and len(re.sub(r"\W", "", description, flags=re.UNICODE)) >= 8
            and not re.search(r"\.(?:png|jpe?g|webp|gif|svg)$", description.strip(), re.I))


def _inline(text):
    fragments, cursor, links, images = [], 0, [], []
    for match in MARKDOWN_LINK.finditer(text):
        fragments.append(escape(text[cursor:match.start()]))
        image_mark, label, address = match.groups()
        if not (_safe_reference(address) if image_mark else _safe_link(address)):
            raise ValueError(f"Unsafe or non-HTTPS Markdown URL: {address}")
        if not label.strip():
            raise ValueError("Markdown links and images need descriptive text.")
        if image_mark:
            images.append({"src": address, "alt": label})
            fragments.append(f'<img src="{escape(address, quote=True)}" alt="{escape(label, quote=True)}" loading="lazy" decoding="async">')
        else:
            links.append({"url": address, "anchor": label})
            fragments.append(f'<a href="{escape(address, quote=True)}">{escape(label)}</a>')
        cursor = match.end()
    fragments.append(escape(text[cursor:]))
    unmatched = MARKDOWN_LINK.sub("", text)
    if re.search(r"!?\[[^\n]*\]\(", unmatched):
        raise ValueError("Malformed Markdown link/image; use [descriptive text](https://address) without spaces in URLs.")
    return {"html": "".join(fragments), "links": links, "images": images}


def _markdown_blocks(article):
    blocks, paragraph, listing = [], [], []
    for line in article.splitlines() + [""]:
        stripped = line.strip()
        heading, listed = HEADING.fullmatch(stripped), LIST_LINE.fullmatch(stripped)
        if not stripped or heading or listed:
            if paragraph:
                blocks.append(("p", " ".join(paragraph)))
                paragraph = []
            if listing and not listed:
                blocks.append(("ul", listing))
                listing = []
        if heading:
            blocks.append((f"h{len(heading[1])}", heading[2]))
        elif listed:
            listing.append(listed[1])
        elif stripped:
            paragraph.append(stripped)
    return blocks


def _parse_markdown(article):
    if re.search(r"<\s*[!/?A-Za-z]", article):
        raise ValueError("Raw HTML is not supported in article Markdown.")
    if re.search(r"^\s*(?:```|~~~|>|\[[^\]]+\]:)", article, re.M):
        raise ValueError("Use the supported Markdown subset: headings, paragraphs, lists and inline links/images.")
    parsed = {"html": [], "headings": [], "links": [], "images": []}
    for tag, content in _markdown_blocks(article):
        parts = content if tag == "ul" else [content]
        rendered = [_inline(part) for part in parts]
        if tag.startswith("h"):
            parsed["headings"].append({"level": int(tag[1]), "text": content})
        for part in rendered:
            parsed["links"].extend(part["links"])
            parsed["images"].extend(part["images"])
        body = "".join(f"<li>{part['html']}</li>" for part in rendered) if tag == "ul" else rendered[0]["html"]
        parsed["html"].append(f"<{tag}>{body}</{tag}>")
    parsed["html"] = "\n".join(parsed["html"])
    return parsed


def _heading_checks(headings, title=""):
    main_headings = [heading for heading in headings if heading["level"] == 1]
    levels = [heading["level"] for heading in headings]
    checks = [
        _check("one_h1", len(main_headings) == 1, "Use exactly one H1 in the article/page."),
        _check("heading_hierarchy", bool(levels) and levels[0] == 1 and
               all(current <= previous + 1 for previous, current in zip(levels, levels[1:])),
               "Start headings at H1 and do not skip heading levels."),
    ]
    if title:
        checks.append(_check("h1_title", len(main_headings) == 1 and main_headings[0]["text"] == title,
                             "The article H1 must match metadata.title."))
    return checks


def _metadata_checks(metadata, site_url):
    canonical, slug = _text(metadata, "canonical_url"), _text(metadata, "slug")
    parsed = _url_parts(canonical)
    checks = [_check(f"metadata_{field}", bool(_text(metadata, field)), f"Required metadata is missing: {field}.")
              for field in REQUIRED_FIELDS]
    checks.extend([
        _check("language", metadata.get("language") in ("ar", "en"), "Article language must be ar or en."),
        _check("canonical_https", _public_https(canonical) and _same_site(canonical, site_url),
               "Canonical URL must be an absolute HTTPS URL on the configured Framzia site."),
        _check("canonical_clean", parsed and not parsed.query and not parsed.fragment,
               "Canonical URLs cannot contain a query string or fragment."),
        _check("slug", _clean_slug(slug), "Use a clean lowercase Unicode slug with hyphens, up to 120 characters."),
        _check("canonical_slug", parsed and unquote(parsed.path.rstrip("/").split("/")[-1]) == slug,
               "The canonical URL's final path segment must match the slug; do not invent or rewrite live URLs."),
        _check("og_image_https", _public_https(_text(metadata, "og_image_url")),
               "og_image_url must be the actual absolute HTTPS address of a public image."),
        _check("hero_alt", _meaningful_alt(metadata.get("image_alt")), "image_alt must describe the visible artwork/arrangement."),
        _check("public_indexing", not metadata.get("noindex") and
               not re.search(r"\b(?:noindex|none)\b", str(metadata.get("robots", "")), re.I),
               "Public article metadata must not request noindex; previews are protected separately."),
    ])
    return checks


def _article_link_checks(parsed, metadata, products, site_url):
    canonical = _text(metadata, "canonical_url") or site_url
    linked_urls = {urljoin(canonical, link["url"]) for link in parsed["links"]}
    checks = [_check("internal_links", any(_same_site(address, site_url) and _other_internal_page(address, canonical)
                                          for address in linked_urls), "Include a useful internal link to another Framzia page.")]
    for product in products:
        address = product.get("url", "")
        checks.append(_check(f"product_{product.get('product_id', address)}", bool(address) and address in linked_urls,
                             f"Link the verified product in the article: {address or product.get('product_id', 'missing URL')}"))
    declared = metadata.get("internal_links", [])
    if not isinstance(declared, list):
        return checks + [_check("declared_internal_links", False, "internal_links must be a list of URL/anchor records.")]
    for index, link in enumerate(declared):
        address = link.get("url", "") if isinstance(link, dict) else ""
        valid = (isinstance(link, dict) and _safe_reference(address) and bool(_text(link, "anchor"))
                 and _same_site(urljoin(canonical, address), site_url) and any(
                     urljoin(canonical, address) == urljoin(canonical, present["url"]) and link["anchor"] == present["anchor"]
                     for present in parsed["links"]))
        checks.append(_check(f"internal_link_{index}", valid, f"Declared internal link {index + 1} needs a safe internal URL, anchor and body link."))
    return checks


def _length_warnings(title, description):
    warnings = []
    if title and not 30 <= len(title) <= 65:
        warnings.append("Review SEO title length (30–65 characters is an editorial guide, not a ranking rule).")
    if description and not 70 <= len(description) <= 170:
        warnings.append("Review meta description length (70–170 characters is a guide; search snippets may differ).")
    return warnings


def audit_article(article, metadata, products, site_url="https://framzia.com"):
    checks = _metadata_checks(metadata, site_url)
    warnings = _length_warnings(_text(metadata, "seo_title"), _text(metadata, "meta_description"))
    try:
        parsed = _parse_markdown(article)
    except ValueError as error:
        return _report(checks + [_check("markdown", False, str(error))], warnings)
    checks.extend(_heading_checks(parsed["headings"], _text(metadata, "title")))
    checks.extend(_article_link_checks(parsed, metadata, products, site_url))
    checks.extend(_check(f"image_alt_{index}", _meaningful_alt(picture["alt"]), "Every article image needs descriptive alt text.")
                  for index, picture in enumerate(parsed["images"]))
    checks.append(_check("managed_images", not parsed["images"],
                         "Use the optimized approved mockup hero; unregistered inline images are not supported."))
    return _report(checks, warnings)


def build_schema(metadata, page_url, image_urls):
    schema = {"@context": "https://schema.org", "@type": "BlogPosting", "@id": page_url + "#article",
              "url": page_url, "mainEntityOfPage": {"@type": "WebPage", "@id": page_url}}
    for field, target in (("title", "headline"), ("meta_description", "description")):
        if _text(metadata, field):
            schema[target] = _text(metadata, field)
    if metadata.get("language") in ("ar", "en"):
        schema["inLanguage"] = metadata["language"] + "-EG"
    valid_images = list(dict.fromkeys(address for address in image_urls if _public_https(address)))
    if valid_images:
        schema["image"] = valid_images
    if _text(metadata, "author"):
        schema["author"] = {"@type": "Person", "name": _text(metadata, "author")}
    return schema


def _schema_json(schema):
    return (json.dumps(schema, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("&", "\\u0026").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def _hero_html(hero, image_alt):
    if not _safe_reference(hero.get("src", "")):
        raise ValueError("Hero image needs a safe local or HTTPS src.")
    for dimension in ("width", "height"):
        if type(hero.get(dimension)) is not int or hero[dimension] <= 0:
            raise ValueError("Hero image needs positive integer width and height.")
    attributes = {"src": hero["src"], "alt": image_alt, "width": str(hero["width"]), "height": str(hero["height"]),
                  "fetchpriority": "high", "decoding": "async"}
    if hero.get("srcset"):
        for candidate in hero["srcset"].split(","):
            parts = candidate.strip().split()
            if len(parts) != 2 or not _safe_reference(parts[0]) or not re.fullmatch(r"[1-9]\d*w", parts[1]):
                raise ValueError("Hero srcset needs safe image URLs and positive width descriptors.")
        attributes.update(srcset=hero["srcset"], sizes="(max-width: 800px) 100vw, 800px")
    encoded = " ".join(f'{name}="{escape(content, quote=True)}"' for name, content in attributes.items())
    return f"<figure><img {encoded}></figure>"


def _alternate_links(alternates, metadata):
    tags = []
    for language, address in alternates.items():
        if language not in ("ar", "en") or not _public_https(address) or not _same_site(address, metadata["canonical_url"]):
            raise ValueError("Language alternatives must be verified HTTPS Framzia ar/en URLs.")
        tags.append(f'<link rel="alternate" hreflang="{language}-EG" href="{escape(address, quote=True)}">')
    return tags


PAGE_CSS = """*{box-sizing:border-box}html{color-scheme:light}body{margin:0;color:#242424;background:#fff;font-family:Arial,Tahoma,sans-serif;line-height:1.75}main{max-width:800px;margin:auto;padding:clamp(16px,4vw,32px)}h1,h2,h3,h4,h5,h6{line-height:1.3;overflow-wrap:anywhere}h1{font-size:clamp(1.8rem,5vw,2.8rem)}h2{margin-top:2rem}p,li,a{overflow-wrap:anywhere}figure{margin:1.5rem 0}img{display:block;max-width:100%;height:auto}a{color:#215878;text-underline-offset:.18em}ul,ol{padding-inline-start:1.5rem}:focus-visible{outline:3px solid #215878;outline-offset:3px}"""


def _head_tags(metadata, context):
    fields = {"description": metadata["meta_description"], "robots": "index, follow" if context.get("preview") is False else "noindex, nofollow",
              "viewport": "width=device-width, initial-scale=1", "twitter:card": "summary_large_image",
              "twitter:title": metadata["seo_title"], "twitter:description": metadata["meta_description"],
              "twitter:image": metadata["og_image_url"]}
    tags = [f'<meta name="{name}" content="{escape(content, quote=True)}">' for name, content in fields.items()]
    graph = {"type": "article", "title": metadata["seo_title"], "description": metadata["meta_description"],
             "url": metadata["canonical_url"], "image": metadata["og_image_url"], "image:alt": metadata["image_alt"],
             "locale": metadata["language"] + "_EG"}
    tags.extend(f'<meta property="og:{name}" content="{escape(content, quote=True)}">' for name, content in graph.items())
    tags.extend(_alternate_links(context.get("alternate_urls", {}), metadata))
    return "\n".join(tags)


def render_article(article, metadata, context):
    report = audit_article(article, metadata, context.get("products", []), context.get("site_url", "https://framzia.com"))
    if not report["passed"]:
        raise ValueError("Article SEO validation failed: " + " ".join(report["errors"]))
    parsed = _parse_markdown(article)
    hero = _hero_html(context["hero"], metadata["image_alt"])
    schema = build_schema(metadata, metadata["canonical_url"], [metadata["og_image_url"]])
    direction = "rtl" if metadata["language"] == "ar" else "ltr"
    return (f'<!doctype html>\n<html lang="{metadata["language"]}-EG" dir="{direction}">\n<head>\n<meta charset="utf-8">\n'
            f'<title>{escape(metadata["seo_title"])}</title>\n{_head_tags(metadata, context)}\n'
            f'<link rel="canonical" href="{escape(metadata["canonical_url"], quote=True)}">\n'
            f'<script type="application/ld+json">{_schema_json(schema)}</script>\n<style>{PAGE_CSS}</style>\n'
            f'</head>\n<body><main><article>{hero}\n{parsed["html"]}</article></main></body>\n</html>\n')


class _PageParser(HTMLParser):
    def __init__(self, url):
        super().__init__(convert_charrefs=True)
        self.url = url
        self.page = {"url": url, "titles": [], "meta": {}, "canonical_urls": [], "canonical_references": [], "headings": [], "images": [],
                     "links": [], "schema": [], "schema_errors": [], "alternate_urls": {}, "language": "", "direction": ""}
        self.in_head = False
        self.capture = None
        self.anchor = None
        self.script_parts = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "head":
            self.in_head = True
        if tag == "html":
            self.page.update(language=attributes.get("lang", ""), direction=attributes.get("dir", ""))
        if tag == "title" and self.in_head or re.fullmatch(r"h[1-6]", tag):
            self.capture = {"tag": tag, "parts": []}
        if self.in_head:
            self._head_element(tag, attributes)
        if tag == "img":
            picture = {field: attributes.get(field) for field in ("alt", "width", "height", "loading", "fetchpriority", "srcset")}
            picture["src_reference"] = attributes.get("src", "")
            picture["src"] = urljoin(self.url, attributes.get("src", ""))
            self.page["images"].append(picture)
        if tag == "a" and attributes.get("href") is not None:
            self.anchor = {"url": urljoin(self.url, attributes["href"]), "anchor": "", "rel": attributes.get("rel", "")}
            self.page["links"].append(self.anchor)
        if tag == "script" and attributes.get("type", "").lower() == "application/ld+json":
            self.script_parts = []

    def _head_element(self, tag, attributes):
        if tag == "meta":
            name = (attributes.get("name") or attributes.get("property") or "").lower()
            self.page["meta"].setdefault(name, []).append(attributes.get("content", ""))
        if tag == "link":
            relations = attributes.get("rel", "").lower().split()
            if "canonical" in relations:
                self.page["canonical_references"].append(attributes.get("href", ""))
                self.page["canonical_urls"].append(urljoin(self.url, attributes.get("href", "")))
            if "alternate" in relations and attributes.get("hreflang"):
                self.page["alternate_urls"][attributes["hreflang"]] = urljoin(self.url, attributes.get("href", ""))
        if tag == "base" and "base_url" not in self.page:
            self.page["base_url"] = attributes.get("href", "")
            self.url = urljoin(self.url, self.page["base_url"])

    def handle_data(self, content):
        if self.capture:
            self.capture["parts"].append(content)
        if self.anchor is not None:
            self.anchor["anchor"] += content
        if self.script_parts is not None:
            self.script_parts.append(content)

    def handle_endtag(self, tag):
        if self.capture and tag == self.capture["tag"]:
            content = " ".join("".join(self.capture["parts"]).split())
            if tag == "title":
                self.page["titles"].append(content)
            else:
                self.page["headings"].append({"level": int(tag[1]), "text": content})
            self.capture = None
        if tag == "head":
            self.in_head = False
        if tag == "a":
            self.anchor = None
        if tag == "script" and self.script_parts is not None:
            try:
                self.page["schema"].append(json.loads("".join(self.script_parts)))
            except json.JSONDecodeError as error:
                self.page["schema_errors"].append(str(error))
            self.script_parts = None


def extract_html(html, url):
    parser = _PageParser(url)
    parser.feed(html)
    parser.close()
    page = parser.page
    page["title"] = page["titles"][0] if page["titles"] else ""
    page["canonical_url"] = page["canonical_urls"][0] if page["canonical_urls"] else ""
    for field, name in (("meta_description", "description"), ("og_image_url", "og:image"), ("viewport", "viewport")):
        page[field] = next(iter(page["meta"].get(name, [])), "")
    page["robots"] = [directives for name, contents in page["meta"].items()
                      if name == "robots" or "bot" in name for directives in contents]
    return page


def _has_schema_type(document):
    if isinstance(document, list):
        return any(_has_schema_type(node) for node in document)
    if isinstance(document, dict):
        return bool(document.get("@type")) or _has_schema_type(document.get("@graph", []))
    return False


def _schema_nodes(document):
    if isinstance(document, list):
        return [node for entry in document for node in _schema_nodes(entry)]
    if isinstance(document, dict):
        return [document] + _schema_nodes(document.get("@graph", []))
    return []


def _expected_article_schema(page, expected):
    for node in _schema_nodes(page["schema"]):
        if node.get("@type") not in ("Article", "BlogPosting"):
            continue
        if all(node.get(field) == expected[source] for field, source in (
            ("headline", "title"), ("description", "meta_description"), ("url", "canonical_url")
        ) if expected.get(source)):
            return True
    return False


def _html_metadata_checks(page, expected):
    canonical = page["canonical_url"]
    canonical_parts = _url_parts(canonical)
    noindex = any(re.search(r"\b(?:noindex|none)\b", directives, re.I) for directives in page["robots"])
    checks = [
        _check("https", _public_https(page["url"]), "The audited page must use a public HTTPS URL."),
        _check("title", len(page["titles"]) == 1 and bool(page["title"]), "Use exactly one nonempty title in the document head."),
        _check("description", len(page["meta"].get("description", [])) == 1 and bool(page["meta_description"]),
               "Use exactly one nonempty meta description in the document head."),
        _check("canonical", len(page["canonical_urls"]) == 1 and _public_https(page["canonical_references"][0]) and _same_site(canonical, page["url"]),
               "Use exactly one absolute HTTPS canonical URL on this site."),
        _check("canonical_clean", canonical_parts and not canonical_parts.query and not canonical_parts.fragment,
               "Canonical URLs should not contain query strings or fragments."),
        _check("viewport", "width=device-width" in page["viewport"].replace(" ", ""), "Set a responsive device-width viewport."),
        _check("og_image", _public_https(page["og_image_url"]), "Provide an absolute HTTPS og:image URL."),
        _check("schema", _has_schema_type(page["schema"]) and not page["schema_errors"], "Provide typed JSON-LD structured data with valid JSON syntax."),
        _check("indexing", noindex if expected.get("preview") is True or expected.get("indexable") is False else not noindex,
               "Preview HTML requires noindex; public HTML must not contain a noindex/none directive."),
    ]
    for field, page_field in (("seo_title", "title"), ("meta_description", "meta_description"), ("canonical_url", "canonical_url"), ("og_image_url", "og_image_url")):
        if expected.get(field):
            checks.append(_check(f"expected_{field}", expected[field] == page[page_field], f"Published {field} must match the approved metadata."))
    if expected.get("title"):
        checks.append(_check("expected_article_schema", _expected_article_schema(page, expected),
                             "Article JSON-LD must match the approved headline, description and canonical URL."))
    return checks


def audit_html(html, url, expected=None):
    expected = expected or {}
    page = extract_html(html, url)
    checks = _html_metadata_checks(page, expected) + _heading_checks(page["headings"], expected.get("title", ""))
    warnings = _length_warnings(page["title"], page["meta_description"])
    if expected.get("image_alt"):
        checks.append(_check("expected_hero", any(picture["alt"] == expected["image_alt"] for picture in page["images"]),
                             "The approved hero image must be present with its approved alt text."))
    checks.append(_check("image_alt", all(picture["alt"] is not None and
                                          (picture["alt"] == "" or _meaningful_alt(picture["alt"])) for picture in page["images"]),
                         "Images need descriptive alt text; only decorative images may use empty alt."))
    checks.append(_check("https_assets", all(picture["src_reference"] and _public_https(picture["src"]) for picture in page["images"]),
                         "Public images must use HTTPS without unsafe or mixed-content URLs."))
    checks.append(_check("safe_links", all(_safe_link(link["url"]) for link in page["links"]), "Use HTTPS web links and safe contact links in public content."))
    checks.append(_check("internal_links", any(_other_internal_page(link["url"], url)
                                               for link in page["links"]), "Include useful internal links to other site pages."))
    if any(not str(picture.get("width", "")).isdigit() or not str(picture.get("height", "")).isdigit() for picture in page["images"]):
        warnings.append("Some images lack explicit width/height; reserve their aspect ratio to reduce layout shifts.")
    if page.get("base_url"):
        warnings.append("A base element changes relative URL resolution; verify links against the deployed base URL.")
    if not page["language"]:
        warnings.append("Declare the page language on the html element.")
    if page["canonical_url"] and page["canonical_url"].rstrip("/") != url.rstrip("/"):
        warnings.append("Canonical differs from the audited URL; confirm this is an intentional duplicate-page relationship.")
    return _report(checks, warnings)
