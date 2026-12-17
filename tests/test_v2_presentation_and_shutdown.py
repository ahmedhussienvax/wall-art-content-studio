"""Exact reviewed article bytes and owned HTTP-handler cleanup regressions."""
import hashlib
from html.parser import HTMLParser
import http.client
import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

from PIL import Image

import stage5_support
from framzia.v2.article_versions import edition_history
from framzia.v2.automation_server import LocalReviewServer
from framzia.v2.store import output_path, verified_snapshot


class PageMetadata(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.metadata = {}
        self.feed(document)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "meta" and "name" in attributes:
            self.metadata[attributes["name"]] = attributes.get("content", "")


class PresentationBytesTests(unittest.TestCase):
    def test_mixed_line_endings_keep_exact_unicode_bytes_through_review_and_bilingual_export(self):
        # B18: Windows text-mode writes doubled existing CRLF in reviewed output.
        fixture = stage5_support.EditorialFixture()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.prepare_editorial(6)
        editions = {}
        for language in ("ar", "en"):
            with self.subTest(language=language):
                draft = fixture.draft(language)
                original_lines = draft.read_bytes().decode("utf-8").splitlines()
                endings = ("\n", "\r\n", "\r")
                article = "".join(line + endings[index % 3] for index, line in enumerate(original_lines))
                article += "\n\nSYNTHETIC ONLY Unicode: تجربة لوحة، café, Ω, 30×40 cm.\r\n\rFinal synthetic wording.\n"
                expected = article.encode("utf-8")
                original_metadata = fixture.read_json(fixture.draft(language, "metadata.json"))
                draft.write_bytes(expected)
                submitted = fixture.article_command("submit", language=language)
                selection = {"batch": fixture.batch.name, "candidate_id": fixture.candidates[0]["candidate_id"],
                             "template_id": fixture.template["template_id"], "language": language}
                edition = edition_history(fixture.root, selection)[-1]
                self.assertEqual(submitted["subject_version"], edition["version"])
                self.assertEqual(verified_snapshot(fixture.root, edition["payload"]["article"]), expected)
                metadata_bytes = verified_snapshot(fixture.root, edition["payload"]["metadata"])
                self.assertEqual(json.loads(metadata_bytes), original_metadata)
                view = fixture.article_command("review", language=language)
                self.assertTrue(view["can_approve"], view["issues"])
                presentation = fixture.root / view["presentation"]["folder"]
                self.assertEqual((presentation / "article.md").read_bytes(), expected)
                self.assertEqual(view["presentation"]["files"]["article.md"], hashlib.sha256(expected).hexdigest())
                self.assertEqual((presentation / "metadata.json").read_bytes(), metadata_bytes)
                protected = (presentation / "article.html").read_bytes().decode("utf-8")
                self.assertIn("noindex", PageMetadata(protected).metadata["robots"])
                self.assertIn(f'lang="{language}-EG"', protected)
                media_bytes = (presentation / "media.json").read_bytes()
                self.assertEqual(hashlib.sha256((presentation / "full.png").read_bytes()).hexdigest(),
                                 json.loads(media_bytes)["source_sha256"])
                decision = fixture.article_decide(language, review=view)
                self.assertEqual(decision["review_hash"], view["review_hash"])
                self.assertEqual(decision["decision"], "approve")
                editions[language] = {"article": expected, "metadata": metadata_bytes, "media": media_bytes,
                                      "subject_version": edition["version"], "review_hash": view["review_hash"]}
        result = fixture.article_command("export")
        exported = fixture.root / result["export_path"]
        manifest = fixture.read_json(exported / "manifest.json")
        for language, expected in editions.items():
            with self.subTest(export_language=language):
                folder = exported / language
                self.assertEqual((folder / "article.md").read_bytes(), expected["article"])
                self.assertEqual((folder / "metadata.json").read_bytes(), expected["metadata"])
                self.assertEqual((folder / "media.json").read_bytes(), expected["media"])
                self.assertEqual(manifest["files"][language + "/article.md"], hashlib.sha256(expected["article"]).hexdigest())
                self.assertEqual(manifest["request"]["editions"][language]["subject_version"], expected["subject_version"])
                self.assertEqual(manifest["request"]["editions"][language]["review_hash"], expected["review_hash"])
                public = (folder / "article.html").read_bytes().decode("utf-8")
                self.assertNotIn("noindex", PageMetadata(public).metadata.get("robots", ""))
                self.assertIn(f'lang="{language}-EG"', public)


class OwnedHandlerShutdownTests(unittest.TestCase):
    def test_server_close_waits_for_active_provisional_file_handler_before_releasing_workspace(self):
        with tempfile.TemporaryDirectory(prefix="framzia-owned-handler-") as temporary:
            root = Path(temporary)
            picture = output_path(root, ".tmp/provisional/owned-read.png")
            picture.parent.mkdir(parents=True)
            Image.new("RGB", (23, 17), "green").save(picture)
            original_bytes = picture.read_bytes()
            server = LocalReviewServer(root, 0)
            listener = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            listener.start()
            ready = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            file_entered, release_file = threading.Event(), threading.Event()
            stop_started, close_entered, close_returned = threading.Event(), threading.Event(), threading.Event()
            reader_finished = threading.Event()
            errors = []
            native_open = Path.open

            def blocked_file_open(path, *arguments, **options):
                if path == picture:
                    file_entered.set()
                    if not release_file.wait(10):
                        raise TimeoutError("SYNTHETIC ONLY file-handler barrier was not released.")
                return native_open(path, *arguments, **options)

            def read_picture():
                client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    client.request("GET", "/provisional/owned-read.png")
                    client.getresponse().read()
                except (OSError, http.client.HTTPException) as error:
                    if not stop_started.is_set():
                        errors.append(error)
                finally:
                    client.close()
                    reader_finished.set()

            def stop_server():
                stop_started.set()
                try:
                    server.shutdown()
                    close_entered.set()
                    server.server_close()
                    close_returned.set()
                except Exception as error:
                    errors.append(error)

            reader = threading.Thread(target=read_picture, daemon=True)
            closer = threading.Thread(target=stop_server, daemon=True)
            try:
                ready.request("GET", "/provisional/owned-read.png")
                response = ready.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), original_bytes)
                ready.close()
                with patch.object(Path, "open", blocked_file_open):
                    reader.start()
                    self.assertTrue(file_entered.wait(5), "The actual HTTP handler must enter the owned PNG read.")
                    closer.start()
                    self.assertTrue(close_entered.wait(5), "Shutdown must reach the public server_close boundary.")
                    self.assertFalse(close_returned.wait(0.3), "server_close returned while the actual handler still owned the read.")
                    release_file.set()
                    self.assertTrue(close_returned.wait(5))
                    self.assertTrue(reader_finished.wait(5))
                self.assertFalse(errors)
                self.assertEqual(picture.read_bytes(), original_bytes)
            finally:
                ready.close()
                release_file.set()
                if reader.ident is not None:
                    reader.join(8)
                if closer.ident is not None:
                    closer.join(8)
                server.shutdown()
                server.server_close()
                listener.join(5)
            self.assertFalse(reader.is_alive())
            self.assertFalse(closer.is_alive())
            self.assertFalse(listener.is_alive())

    def test_direct_server_close_interrupts_an_idle_accepted_client(self):
        with tempfile.TemporaryDirectory(prefix="framzia-idle-connection-") as temporary:
            server = LocalReviewServer(Path(temporary), 0)
            server.timeout = 3
            listener = threading.Thread(target=server.handle_request, daemon=True)
            listener.start()
            client = socket.create_connection(("127.0.0.1", server.server_port), timeout=5)
            closed = threading.Event()
            errors = []

            def close_listener():
                try:
                    server.server_close()
                    closed.set()
                except Exception as error:
                    errors.append(error)

            closer = threading.Thread(target=close_listener, daemon=True)
            try:
                listener.join(5)
                self.assertFalse(listener.is_alive(), "The one-request listener must accept the idle TCP client before direct close.")
                closer.start()
                self.assertTrue(closed.wait(3), "Direct close must interrupt the idle accepted client before joining its handler.")
                client.settimeout(2)
                self.assertEqual(client.recv(1), b"")
                self.assertFalse(errors)
            finally:
                client.close()
                if closer.ident is not None:
                    closer.join(8)
                server.server_close()
                listener.join(5)
            self.assertFalse(closer.is_alive())
            self.assertFalse(listener.is_alive())


if __name__ == "__main__":
    unittest.main()
