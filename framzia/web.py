import http.client
import ipaddress
import math
import queue
import re
import socket
import ssl
import threading
import time
from urllib.parse import quote, urldefrag, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from . import seo

FETCH_TIMEOUT = 12
MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 5
MAX_LINKS = 30
USER_AGENT = "FramziaSEO/1.0"
REDIRECT_STATUSES = {301, 302, 303, 307, 308}


def _remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("The fetch deadline was exceeded.")
    return seconds


def _public_target(url):
    if any(character.isspace() or ord(character) < 32 for character in url) or "\\" in url:
        raise ValueError("URL contains whitespace or an unsafe separator.")
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only absolute HTTP and HTTPS URLs are accepted.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing credentials are rejected.")
    host = parsed.hostname.encode("idna").decode("ascii")
    if "%" in host or parsed.port not in {None, 80, 443}:
        raise ValueError("Only public web hosts on ports 80 or 443 are accepted.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not addresses:
        raise ValueError("The hostname did not resolve to a public address.")
    for address in addresses:
        numeric = ipaddress.ip_address(address[4][0])
        if not numeric.is_global or numeric.is_multicast or numeric.is_reserved:
            raise ValueError("Private, reserved and non-public network addresses are rejected.")
    selected = next((address for address in addresses if address[0] == socket.AF_INET), addresses[0])
    return {"url": urldefrag(url)[0], "host": host, "port": port,
            "scheme": parsed.scheme, "address": selected[4][0],
            "path": urlunsplit(("", "", quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~"),
                                quote(parsed.query, safe="%=&?/:+,-._~"), ""))}


class _PinnedConnection(http.client.HTTPConnection):
    def __init__(self, target, timeout):
        super().__init__(target["host"], target["port"], timeout=timeout)
        self.target = target

    def connect(self):
        # Pin the checked address, preserving the original hostname for TLS and Host.
        self.sock = socket.create_connection((self.target["address"], self.port), self.timeout)
        if self.target["scheme"] == "https":
            self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=self.host)


def _read_body(response, deadline):
    chunks = []
    received = 0
    while received <= MAX_BODY_BYTES:
        _remaining(deadline)
        chunk = response.read1(min(65536, MAX_BODY_BYTES + 1 - received))
        if not chunk:
            if response.length not in {None, 0}:
                raise ValueError("Response body ended before its declared Content-Length.")
            return b"".join(chunks)
        chunks.append(chunk)
        received += len(chunk)
    raise ValueError("Response body exceeds the audit size limit.")


def _decode_response(response, deadline, body_kind):
    if body_kind == "none" or response.status in REDIRECT_STATUSES:
        return ""
    if not 200 <= response.status < 300:
        return ""
    media_type = response.headers.get_content_type().lower()
    allowed = {"text/html", "application/xhtml+xml"} if body_kind == "html" else {
        "text/plain", "text/xml", "application/xml", "application/rss+xml", "application/xhtml+xml", "text/html"}
    if media_type not in allowed:
        raise ValueError(f"Unexpected content type for {body_kind}: {media_type}.")
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise ValueError("Compressed HTTP response could not be audited; identity encoding was requested.")
    encoded = _read_body(response, deadline)
    return encoded.decode(response.headers.get_content_charset() or "utf-8", errors="replace")


def _request(target, deadline, body_kind):
    connection = _PinnedConnection(target, min(5, _remaining(deadline)))
    try:
        connection.request("HEAD" if body_kind == "none" else "GET", target["path"],
                           headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity", "Connection": "close"})
        response = connection.getresponse()
        headers = {}
        for name, content in response.getheaders():
            key = name.lower()
            headers[key] = f"{headers[key]}, {content}" if key in headers else content
        record = {"status": response.status, "headers": headers, "body": "", "error": None}
        try:
            record["body"] = _decode_response(response, deadline, body_kind)
        except (ValueError, LookupError) as error:
            record["error"] = str(error)
        return record
    finally:
        connection.close()


def _empty_fetch(url):
    return {"url": url, "final_url": url, "status": None, "headers": {},
            "html": "", "body": "", "error": None, "redirects": []}


def _fetch(url, body_kind, deadline):
    fetched = _empty_fetch(url)
    visited = set()
    try:
        for hop in range(MAX_REDIRECTS + 1):
            _remaining(deadline)
            target = _public_target(fetched["final_url"])
            if target["url"] in visited:
                raise ValueError("Redirect loop detected.")
            visited.add(target["url"])
            fetched.update(_request(target, deadline, body_kind))
            if fetched["status"] not in REDIRECT_STATUSES:
                if fetched["status"] >= 400:
                    fetched["error"] = f"HTTP {fetched['status']}."
                fetched["html"] = fetched["body"] if body_kind == "html" else ""
                return fetched
            location = fetched["headers"].get("location")
            if not location or hop == MAX_REDIRECTS:
                raise ValueError("Redirect destination is missing or exceeds the redirect limit.")
            destination = urljoin(target["url"], location)
            fetched["redirects"].append({"url": target["url"], "status": fetched["status"], "location": destination})
            fetched["final_url"] = destination
    except (ValueError, OSError, http.client.HTTPException, UnicodeError) as error:
        fetched["error"] = str(error)
    return fetched


def _bounded_fetch(url, body_kind):
    completed = queue.Queue(maxsize=1)
    deadline = time.monotonic() + FETCH_TIMEOUT
    worker = threading.Thread(target=lambda: completed.put(_fetch(url, body_kind, deadline)), daemon=True)
    worker.start()
    try:
        return completed.get(timeout=FETCH_TIMEOUT)
    except queue.Empty:
        fetched = _empty_fetch(url)
        fetched["error"] = "The fetch deadline was exceeded; reachability is unknown."
        return fetched


def fetch_page(url):
    """Fetch one public HTML page with bounded body, duration and validated redirects."""
    return _bounded_fetch(url, "html")


def _link_classification(fetched):
    if fetched["status"] in {404, 410}:
        return "broken"
    if fetched["error"] or fetched["status"] is None:
        return "unknown"
    if 200 <= fetched["status"] < 300:
        return "redirect" if fetched["redirects"] else "healthy"
    return "unknown"


def check_links(urls):
    """HEAD-check explicit URLs; rate limits, denials and network failures remain unknown."""
    unique = list(dict.fromkeys(urls))
    if len(unique) > MAX_LINKS:
        raise ValueError(f"Check at most {MAX_LINKS} unique links per command.")
    links = []
    for url in unique:
        fetched = _bounded_fetch(url, "none")
        record = {key: fetched[key] for key in ("url", "final_url", "status", "error", "redirects")}
        record["classification"] = _link_classification(fetched)
        links.append(record)
    counts = {kind: sum(link["classification"] == kind for link in links)
              for kind in ("healthy", "redirect", "broken", "unknown")}
    return {"links": links, "checked": len(links), "limit": MAX_LINKS, "counts": counts}


def _summary(fetched):
    return {key: fetched[key] for key in ("url", "final_url", "status", "headers", "error", "redirects")}


def _http_transport(url):
    parsed = urlsplit(url)
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    insecure = urlunsplit(("http", host, parsed.path, parsed.query, ""))
    fetched = _bounded_fetch(insecure, "none")
    upgraded = (not fetched["error"] and bool(fetched["redirects"])
                and urlsplit(fetched["final_url"]).scheme == "https"
                and fetched["status"] is not None and 200 <= fetched["status"] < 300)
    return {"https_redirect_verified": upgraded, "http_probe": _summary(fetched)}


def _robots_report(origin, target_url):
    fetched = _bounded_fetch(urljoin(origin, "/robots.txt"), "text")
    report = {"fetch": _summary(fetched), "allowed": None, "sitemaps": []}
    if fetched["error"] or fetched["status"] != 200:
        return report
    if "<html" in fetched["body"][:200].lower():
        report["fetch"]["error"] = "robots.txt returned HTML instead of robots directives."
        return report
    parser = RobotFileParser()
    parser.parse(fetched["body"].splitlines())
    report["allowed"] = parser.can_fetch("Googlebot", target_url)
    report["sitemaps"] = [urljoin(origin, candidate) for candidate in (parser.site_maps() or [])][:3]
    return report


def _sitemap_report(origin, candidates):
    sitemap_url = candidates[0] if candidates else urljoin(origin, "/sitemap.xml")
    fetched = _bounded_fetch(sitemap_url, "text")
    report = {"fetch": _summary(fetched), "valid_xml_sitemap": False, "listed_urls": 0}
    if fetched["error"] or fetched["status"] != 200:
        return report
    try:
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", fetched["body"], re.IGNORECASE):
            raise ValueError("Sitemap document type and entity declarations are rejected.")
        root = ElementTree.fromstring(fetched["body"])
        report["valid_xml_sitemap"] = root.tag.rsplit("}", 1)[-1] in {"urlset", "sitemapindex"}
        report["listed_urls"] = sum(element.tag.rsplit("}", 1)[-1] == "loc" for element in root.iter())
    except (ElementTree.ParseError, ValueError) as error:
        report["fetch"]["error"] = str(error)
    return report


def _check(identifier, passed, message):
    return {"id": identifier, "status": "pass" if passed else "fail", "passed": bool(passed), "message": message}


def audit_site(url):
    """Observe a public page and its transport/discovery files without changing the site."""
    fetched = fetch_page(url)
    report = {"url": url, "final_url": fetched["final_url"], "fetch": _summary(fetched),
              "passed": False, "checks": [], "errors": [], "warnings": [],
              "deferred": ["Core Web Vitals need field measurement; HTML is insufficient.",
                           "Search Console verification needs owner action and provider confirmation."]}
    if fetched["error"] or not fetched["html"]:
        report["errors"].append(fetched["error"] or "No complete HTML document was returned.")
        return report
    report["seo"] = seo.audit_html(fetched["html"], fetched["final_url"], expected={"indexable": True})
    report["checks"] = [check for check in report["seo"]["checks"] if check.get("status") != "deferred"]
    robots_header = fetched["headers"].get("x-robots-tag", "")
    report["checks"].append(_check("http_robots", not re.search(r"\b(noindex|none)\b", robots_header, re.I),
                                   "The public page must not be blocked by X-Robots-Tag noindex/none."))
    report["transport"] = _http_transport(fetched["final_url"])
    report["checks"].append(_check("transport_https", urlsplit(fetched["final_url"]).scheme == "https",
                                   "The public page must use HTTPS."))
    report["checks"].append(_check("http_redirect", report["transport"]["https_redirect_verified"],
                                   "HTTP must redirect to an HTTPS destination that responds successfully."))
    parsed = urlsplit(fetched["final_url"])
    origin = urlunsplit((parsed.scheme, parsed.netloc, "/", "", ""))
    report["robots"] = _robots_report(origin, fetched["final_url"])
    report["sitemap"] = _sitemap_report(origin, report["robots"]["sitemaps"])
    report["warnings"] = list(report["seo"]["warnings"])
    if report["robots"]["allowed"] is False:
        report["checks"].append(_check("robots_crawl", False, "robots.txt blocks Googlebot from the audited public page."))
    if report["robots"]["allowed"] is None:
        report["warnings"].append("robots.txt crawl permission could not be established.")
    if not report["sitemap"]["valid_xml_sitemap"]:
        report["warnings"].append("A valid XML sitemap was not established; check the reported discovery URL.")
    report["errors"] = [check["message"] for check in report["checks"] if check["passed"] is False]
    report["passed"] = not report["errors"]
    return report


def _metric_number(number):
    return isinstance(number, (int, float)) and not isinstance(number, bool) and math.isfinite(number) and number >= 0


def _object_field(container, key):
    field = container.get(key) or {}
    if not isinstance(field, dict):
        raise ValueError(f"PageSpeed field {key} must be a JSON object.")
    return field


def _field_metrics(experience):
    metrics = _object_field(experience, "metrics")
    fields = {}
    for label, identifier, divisor, unit in (
            ("LCP", "LARGEST_CONTENTFUL_PAINT_MS", 1, "ms"),
            ("INP", "INTERACTION_TO_NEXT_PAINT", 1, "ms"),
            ("CLS", "CUMULATIVE_LAYOUT_SHIFT_SCORE", 100, "score")):
        metric = _object_field(metrics, identifier)
        percentile = metric.get("percentile")
        available = _metric_number(percentile)
        fields[label] = {"available": available, "p75": percentile / divisor if available else None,
                         "unit": unit, "category": metric.get("category") if available else None}
    return {"id": experience.get("id"), "overall_category": experience.get("overall_category"), "metrics": fields}


def parse_pagespeed(payload):
    """Read supplied PageSpeed Insights JSON; field p75 and single-run lab metrics stay separate."""
    if not isinstance(payload, dict):
        raise ValueError("PageSpeed Insights JSON must be an object.")
    lighthouse = _object_field(payload, "lighthouseResult")
    audits = _object_field(lighthouse, "audits")
    lab = {}
    for label, identifier, unit in (("LCP", "largest-contentful-paint", "ms"),
                                    ("CLS", "cumulative-layout-shift", "score"),
                                    ("TBT", "total-blocking-time", "ms")):
        numeric = _object_field(audits, identifier).get("numericValue")
        lab[label] = {"available": _metric_number(numeric), "value": numeric if _metric_number(numeric) else None, "unit": unit}
    lab["INP"] = {"available": False, "value": None, "unit": "ms"}
    return {"url": payload.get("id") or lighthouse.get("finalUrl"), "analysis_time": payload.get("analysisUTCTimestamp"),
            "field": {"page": _field_metrics(_object_field(payload, "loadingExperience")),
                      "origin": _field_metrics(_object_field(payload, "originLoadingExperience"))},
            "lab": {"strategy": _object_field(lighthouse, "configSettings").get("formFactor"), "metrics": lab,
                    "performance_score": _object_field(_object_field(lighthouse, "categories"), "performance").get("score")},
            "error": payload.get("error"),
            "notes": ["Unavailable field data is not a passing result.",
                      "Field metrics are real-user p75; lab metrics are one synthetic run.",
                      "Lab total blocking time does not substitute for field INP."]}
