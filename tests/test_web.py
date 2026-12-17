import io
import socket
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from framzia.web import MAX_BODY_BYTES, audit_site, check_links, fetch_page, parse_pagespeed


def response(status=200, body="", headers=None):
    encoded = body.encode("utf-8")
    fields = {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(encoded)), "Connection": "close"}
    fields.update(headers or {})
    heading = f"HTTP/1.1 {status} Fixture\r\n" + "".join(f"{key}: {content}\r\n" for key, content in fields.items())
    return heading.encode("ascii") + b"\r\n" + encoded


class FixtureSocket:
    def __init__(self, wire_response):
        self.wire_response = wire_response

    def sendall(self, request):
        pass

    def makefile(self, mode):
        return io.BytesIO(self.wire_response)

    def close(self):
        pass


@contextmanager
def public_network(replies, private_hosts=()):
    connections = []
    pending = iter(replies)

    def resolve(host, port, type):
        address = "127.0.0.1" if host in private_hosts else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    def connect(address, timeout):
        connections.append(address)
        reply = next(pending)
        if isinstance(reply, OSError):
            raise reply
        return FixtureSocket(reply)

    with patch("socket.getaddrinfo", side_effect=resolve), patch("socket.create_connection", side_effect=connect), \
            patch("ssl.SSLContext.wrap_socket", side_effect=lambda sock, **kwargs: sock):
        yield connections


class WebTests(unittest.TestCase):
    def test_status_classification_distinguishes_broken_links_from_rate_limits_and_denials(self):
        replies = [response(), response(301, headers={"Location": "/final"}), response(),
                   response(404), response(410), response(429), response(403), OSError("network unavailable")]
        urls = [f"https://public.example/{slug}" for slug in ("healthy", "moved", "missing", "gone", "limited", "denied", "offline")]
        with public_network(replies):
            report = check_links(urls)
        self.assertEqual([link["classification"] for link in report["links"]],
                         ["healthy", "redirect", "broken", "broken", "unknown", "unknown", "unknown"])
        self.assertEqual(report["links"][1]["final_url"], "https://public.example/final")

    def test_credentials_schemes_and_private_hosts_never_reach_the_network(self):
        for url in ("file:///etc/hosts", "https://user:password@public.example/", "https://private.example/", "http://public.example:8080/"):
            with self.subTest(url=url), public_network([], private_hosts={"private.example"}) as connections:
                fetched = fetch_page(url)
                self.assertTrue(fetched["error"])
                self.assertEqual(fetched["html"], "")
                self.assertEqual(connections, [])

    def test_private_redirect_is_rejected_and_connection_uses_checked_public_address(self):
        with public_network([response(302, headers={"Location": "http://private.example/metadata"})],
                            private_hosts={"private.example"}) as connections:
            fetched = fetch_page("https://public.example/")
        self.assertIn("non-public", fetched["error"])
        self.assertEqual(fetched["html"], "")
        self.assertEqual(connections, [("93.184.216.34", 443)])

    def test_non_html_and_oversized_bodies_are_not_successful_page_audits(self):
        for reply, message in ((response(body="binary", headers={"Content-Type": "image/png"}), "content type"),
                               (response(body="x" * (MAX_BODY_BYTES + 1)), "size limit"),
                               (response(body="<html>partial", headers={"Content-Length": "999"}), "Content-Length")):
            with self.subTest(message=message), public_network([reply]):
                fetched = fetch_page("https://public.example/")
                self.assertIn(message, fetched["error"])
                self.assertEqual(fetched["html"], "")

    def test_site_audit_reports_http_noindex_and_robots_disallow_with_https_evidence(self):
        html = '<html lang="en"><head><title>Art</title></head><body><h1>Wall art</h1></body></html>'
        replies = [response(body=html, headers={"X-Robots-Tag": "googlebot: noindex, nofollow"}),
                   response(301, headers={"Location": "https://public.example/"}), response(),
                   response(body="User-agent: *\nDisallow: /\nSitemap: https://public.example/map.xml\n", headers={"Content-Type": "text/plain"}),
                   response(body='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://public.example/</loc></url></urlset>',
                            headers={"Content-Type": "application/xml"})]
        with public_network(replies):
            report = audit_site("https://public.example/")
        self.assertFalse(report["passed"])
        self.assertTrue(report["transport"]["https_redirect_verified"])
        self.assertFalse(report["robots"]["allowed"])
        self.assertTrue(report["sitemap"]["valid_xml_sitemap"])
        failures = {check["id"] for check in report["checks"] if not check["passed"]}
        self.assertIn("http_robots", failures)
        self.assertIn("robots_crawl", failures)

    def test_pagespeed_field_p75_is_separate_from_lab_and_missing_inp_stays_unavailable(self):
        report = parse_pagespeed({"loadingExperience": {"metrics": {
            "LARGEST_CONTENTFUL_PAINT_MS": {"percentile": 2400, "category": "FAST"},
            "CUMULATIVE_LAYOUT_SHIFT_SCORE": {"percentile": 9, "category": "FAST"}}},
            "originLoadingExperience": {"metrics": {"INTERACTION_TO_NEXT_PAINT": {"percentile": 180}}},
            "lighthouseResult": {"audits": {"largest-contentful-paint": {"numericValue": 3700},
                                            "total-blocking-time": {"numericValue": 240}}}})
        self.assertEqual(report["field"]["page"]["metrics"]["LCP"]["p75"], 2400)
        self.assertEqual(report["field"]["page"]["metrics"]["CLS"]["p75"], 0.09)
        self.assertFalse(report["field"]["page"]["metrics"]["INP"]["available"])
        self.assertEqual(report["field"]["origin"]["metrics"]["INP"]["p75"], 180)
        self.assertEqual(report["lab"]["metrics"]["LCP"]["value"], 3700)
        self.assertFalse(report["lab"]["metrics"]["INP"]["available"])

    def test_editorial_warnings_and_deferred_measurements_do_not_become_site_errors(self):
        html = '''<html lang="en"><head><title>Art</title>
            <meta name="description" content="Wall art">
            <meta name="viewport" content="width=device-width,initial-scale=1">
            <link rel="canonical" href="https://public.example/">
            <meta property="og:image" content="https://public.example/art.jpg">
            <script type="application/ld+json">{"@context":"https://schema.org","@type":"Article"}</script>
            </head><body><h1>Art</h1><a href="/gallery/">Gallery</a></body></html>'''
        replies = [response(body=html), response(301, headers={"Location": "https://public.example/"}), response(),
                   response(body="User-agent: *\nAllow: /", headers={"Content-Type": "text/plain"}),
                   response(body='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>',
                            headers={"Content-Type": "application/xml"})]
        with public_network(replies):
            report = audit_site("https://public.example/")
        self.assertTrue(report["passed"], report["errors"])
        self.assertTrue(report["warnings"])
        self.assertTrue(report["deferred"])


if __name__ == "__main__":
    unittest.main()
