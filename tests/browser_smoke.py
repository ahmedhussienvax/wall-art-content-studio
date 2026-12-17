"""Optional visual verification on synthetic inputs; never touches real batches."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framzia import pipeline
from test_editorial import prepare_editorial_fixture, record_fixture_approval


def verify_page(page, address, language, mode):
    page.goto(address, wait_until="load")
    page.locator("article img").wait_for(state="visible")
    checks = page.evaluate("""() => ({
        h1: document.querySelectorAll('h1').length,
        overflow: document.documentElement.scrollWidth > window.innerWidth,
        imagesLoaded: [...document.images].every(image => image.complete && image.naturalWidth > 0),
        direction: document.documentElement.dir,
        robots: document.querySelector('meta[name="robots"]').content,
        canonical: document.querySelector('link[rel="canonical"]').href,
        title: document.title
    })""")
    assert checks["h1"] == 1, checks
    assert not checks["overflow"], checks
    assert checks["imagesLoaded"], checks
    assert checks["direction"] == ("rtl" if language == "ar" else "ltr"), checks
    assert ("noindex" in checks["robots"]) == (mode == "preview"), checks
    return checks


def run_visual_check(output):
    output.mkdir(parents=True, exist_ok=True)
    evidence = {"fixture": "Synthetic colors and test-only approval evidence", "pages": []}
    with tempfile.TemporaryDirectory(prefix="framzia-browser-fixture-") as temporary:
        root = Path(temporary)
        prepare_editorial_fixture(root)
        previews = {language: pipeline.preview(root, "synthetic", "set-001", language) for language in ("ar", "en")}
        for language in ("ar", "en"):
            record_fixture_approval(root, "article", language)
        exported = pipeline.export(root, "synthetic", "set-001")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                for width, height in ((375, 667), (768, 1024), (1440, 900)):
                    page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
                    page.route("https://**", lambda route: route.abort())
                    for language in ("ar", "en"):
                        checks = verify_page(page, previews[language].as_uri(), language, "preview")
                        screenshot = f"{language}-{width}.png"
                        page.screenshot(path=str(output / screenshot), full_page=True)
                        public = verify_page(page, (exported / language / "article.html").as_uri(), language, "public")
                        evidence["pages"].append({"language": language, "width": width,
                                                  "preview": checks, "public": public, "screenshot": screenshot})
                    page.close()
            finally:
                browser.close()
    (output / "browser-report.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"passed": True, "checked_pages": len(evidence["pages"]) * 2, "evidence": str(output)}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".tmp/browser-evidence"))
    run_visual_check(parser.parse_args().output.resolve())
