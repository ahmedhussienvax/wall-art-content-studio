import hashlib
import os
import tempfile
import struct
import unittest
import zlib
from pathlib import Path

from PIL import Image, ImageDraw

from framzia.media import optimize_image, prepare_web_images


class MediaTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="framzia-media-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "approved.png"

    def test_responsive_exports_preserve_source_proportions_and_full_artwork(self):
        master = Image.new("RGB", (2400, 1400), "#88aa66")
        drawing = ImageDraw.Draw(master)
        drawing.rectangle((0, 0, 2399, 100), fill="#cc3311")
        drawing.rectangle((0, 1300, 2399, 1399), fill="#2244dd")
        master.save(self.source, icc_profile=b"test-profile-preserved")
        original = self.source.read_bytes()
        manifest = prepare_web_images(self.source, self.root / "web")
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(manifest["hero"]["width"], 1600)
        self.assertIn("hero-480.webp 480w", manifest["hero"]["srcset"])
        self.assertEqual(manifest["og"], {"src": "og-image.jpg", "width": 1200, "height": 630})
        for record in manifest["files"]:
            exported = Path(record["path"])
            self.assertEqual(record["sha256"], hashlib.sha256(exported.read_bytes()).hexdigest())
            with Image.open(exported) as derivative:
                self.assertEqual(derivative.size, (record["width"], record["height"]))
                self.assertEqual(derivative.info["icc_profile"], b"test-profile-preserved")
                if record["format"] == "webp":
                    self.assertLess(abs(derivative.width / derivative.height - 2400 / 1400), 0.004)
                    self.assertGreater(derivative.getpixel((derivative.width // 2, 5))[0], 150)
                    self.assertGreater(derivative.getpixel((derivative.width // 2, derivative.height - 5))[2], 150)

    def test_small_rotated_master_is_not_upscaled_or_double_rotated(self):
        self.source = self.root / "rotated.jpg"
        original = Image.new("RGB", (100, 200), "red")
        exif = Image.Exif()
        exif[274] = 6
        original.save(self.source, exif=exif)
        before = self.source.read_bytes()
        manifest = prepare_web_images(self.source, self.root / "web")
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual((manifest["hero"]["width"], manifest["hero"]["height"]), (200, 100))
        self.assertEqual(len(manifest["files"]), 2)
        with Image.open(self.root / "web" / manifest["hero"]["src"]) as derivative:
            self.assertIsNone(derivative.getexif().get(274))
        with Image.open(self.root / "web" / "og-image.jpg") as social:
            self.assertGreater(social.getpixel((600, 315))[0], 200)
            self.assertGreater(social.getpixel((450, 315))[1], 150)

    def test_destination_cannot_overwrite_master_by_path_or_hardlink(self):
        Image.new("RGB", (30, 50), "navy").save(self.source)
        linked = self.root / "alias.webp"
        os.link(self.source, linked)
        for destination in (self.source, linked, self.root / "web" / ".." / "output.webp"):
            with self.subTest(destination=destination):
                with self.assertRaises(ValueError):
                    optimize_image(self.source, destination)

    def test_single_derivative_respects_requested_width_without_altering_master(self):
        Image.new("RGB", (900, 600), "navy").save(self.source)
        before = self.source.read_bytes()
        record = optimize_image(self.source, self.root / "small.webp", max_width=300)
        self.assertEqual((record["width"], record["height"]), (300, 200))
        self.assertEqual(self.source.read_bytes(), before)
        self.assertLess(record["bytes"], len(before))

    def test_oversized_encoded_or_decoded_image_is_rejected_before_allocation(self):
        with self.source.open("wb") as stream:
            stream.truncate(40 * 1024 * 1024 + 1)
        with self.assertRaisesRegex(ValueError, "40 MiB"):
            optimize_image(self.source, self.root / "output.webp")
        Image.new("RGB", (2, 2), "navy").save(self.source)
        encoded = bytearray(self.source.read_bytes())
        encoded[16:24] = struct.pack(">II", 6000, 6000)
        encoded[29:33] = struct.pack(">I", zlib.crc32(encoded[12:29]))
        self.source.write_bytes(encoded)
        with self.assertRaisesRegex(ValueError, "30 megapixel"):
            optimize_image(self.source, self.root / "output.webp")
        self.assertFalse((self.root / "output.webp").exists())


if __name__ == "__main__":
    unittest.main()
