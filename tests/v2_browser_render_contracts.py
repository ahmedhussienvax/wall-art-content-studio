"""Selected-template real-browser contracts with independent raster/geometry oracles."""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import sys

from PIL import Image, ImageChops, ImageOps
from playwright.sync_api import TimeoutError as BrowserTimeout

from framzia.storage import digest_json
from framzia.v2.store import read_document
from v2_browser_contracts import action_click


def evidence_dir(case, scenario):
    module = sys.modules[case.__class__.__module__]
    folder = Path(module.OUTPUT_DIR) / scenario
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def open_template(case, template_id):
    case.go_to_view("reviews")
    case.page.select_option("#review-filter", "template")
    case.page.locator(".review-choice").filter(has_text=template_id).first.click()
    case.page.wait_for_selector("#btn-preview-provisional:not([disabled])", timeout=20000)
    return json.loads(case.page.locator("#tmpl-draft-input").input_value())


def preview(case):
    with case.page.expect_response(lambda response: response.url.endswith("/api/action")
            and response.request.post_data_json.get("action") == "preview-provisional-template", timeout=20000) as observed:
        case.page.click("#btn-preview-provisional")
    response = observed.value
    case.assertEqual(response.status, 200, response.text())
    return response.json()["result"]["preview"]


def visible_preview(case, timeout=10000):
    case.page.wait_for_function("""() => {
      const img = document.getElementById('provisional-preview-img');
      return img && !img.closest('[hidden]') && img.complete && img.naturalWidth > 0 && img.naturalHeight > 0;
    }""", timeout=timeout)


def browser_image(case, url, destination):
    page = case.context.new_page()
    try:
        response = page.goto(case.origin + url, wait_until="load")
        case.assertEqual(response.status, 200)
        page.wait_for_function("() => document.images.length === 1 && document.images[0].complete && document.images[0].naturalWidth > 0")
        content = response.body()
        destination.write_bytes(content)
        with Image.open(io.BytesIO(content)) as opened:
            result = opened.convert("RGB").copy()
        page.screenshot(path=str(destination.with_suffix(".browser.png")), full_page=True)
        return result, hashlib.sha256(content).hexdigest()
    finally:
        page.close()


def color_bounds(image, color):
    difference = ImageChops.difference(image.convert("RGB"), Image.new("RGB", image.size, color))
    red, green, blue = difference.split()
    maximum = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    return maximum.point(lambda distance: 255 if distance < 48 else 0).getbbox()


def source_probe(source_path):
    with Image.open(source_path) as source:
        oriented = ImageOps.exif_transpose(source).convert('RGBA')
        opaque = Image.alpha_composite(Image.new('RGBA', oriented.size, 'white'), oriented).convert('RGB')
        x, y = round((opaque.width - 1) * .75), round((opaque.height - 1) * .5)
        return {'width': opaque.width, 'height': opaque.height, 'x': x, 'y': y,
                'rgb': opaque.getpixel((x, y)), 'source_sha256': hashlib.sha256(source_path.read_bytes()).hexdigest()}


def source_specific_detail(case, image, source_path):
    left, right = color_bounds(image, 'magenta'), color_bounds(image, 'lime')
    case.assertIsNotNone(left)
    case.assertIsNotNone(right)
    probe = source_probe(source_path)
    x = round(left[0] + .75 * (right[2] - left[0] - 1))
    top, bottom = min(left[1], right[1]), max(left[3], right[3])
    y = round(top + .5 * (bottom - top - 1))
    actual = image.getpixel((x, y))
    case.assertLessEqual(max(abs(a-b) for a, b in zip(actual, probe['rgb'])), 2,
                         f'Wrong source-specific interior pixel at {(x, y)}: {actual}, expected {probe["rgb"]}')
    return {'pixel': [x, y], 'actual_rgb': actual, 'expected_rgb': probe['rgb'], 'source_sha256': probe['source_sha256']}


def source_specific_full(case, image, slot, source_path, project):
    probe = source_probe(source_path)
    fit = min(slot['print']['width_cm'] / probe['width'], slot['print']['height_cm'] / probe['height'])
    left = slot['x_cm'] + slot['frame_cm']['left'] + slot['mat_cm']['left'] + (slot['print']['width_cm'] - probe['width'] * fit) / 2
    top = slot['y_cm'] + slot['frame_cm']['top'] + slot['mat_cm']['top'] + (slot['print']['height_cm'] - probe['height'] * fit) / 2
    x, y = project(left + probe['x'] * fit, top + probe['y'] * fit)
    actual = image.getpixel((round(x), round(y)))
    case.assertLessEqual(max(abs(a-b) for a, b in zip(actual, probe['rgb'])), 2,
                         f'Wrong source-specific projected pixel at {(x, y)}: {actual}, expected {probe["rgb"]}')
    return {'pixel': [x, y], 'actual_rgb': actual, 'expected_rgb': probe['rgb'], 'source_sha256': probe['source_sha256']}


def inspect_detail(case, image, source_path, index, tolerance=.05):
    bounds = {name: color_bounds(image, color) for name, color in
              (("left", "magenta"), ("right", "lime"), ("top", "cyan"), ("bottom", "yellow"))}
    case.assertTrue(all(bounds.values()), (index, bounds))
    case.assertLess(bounds["left"][2], bounds["right"][0], "Selected source was mirrored")
    case.assertLess(bounds["top"][3], bounds["bottom"][1], "Selected source was inverted")
    with Image.open(source_path) as source:
        oriented = ImageOps.exif_transpose(source)
        ratio = oriented.width / oriented.height
    width = bounds["right"][2] - bounds["left"][0]
    height = max(bounds["left"][3], bounds["right"][3]) - min(bounds["left"][1], bounds["right"][1])
    case.assertAlmostEqual(width / height, ratio, delta=tolerance, msg="Selected source aspect ratio was stretched")
    if index == 3:
        case.assertEqual(image.getpixel((image.width // 2, image.height // 2)), (255, 255, 255), "Transparent source center must composite on white")
    return {"marker_bounds": bounds, "oriented_source_ratio": ratio, "rendered_marker_ratio": width / height,
            'source_specific': source_specific_detail(case, image, source_path)}


def b05(case, tracker):
    tracker.start("B05")
    folder = evidence_dir(case, "B05")
    template_id = case.fixture.template["template_id"]
    saved = open_template(case, template_id)
    candidate_id = case.fixture.candidates[0]["candidate_id"]
    decisions = case.root / "work/v2" / case.batch / "wall-decisions" / "template" / template_id
    before_decisions = {str(path.relative_to(decisions)): hashlib.sha256(path.read_bytes()).hexdigest()
                        for path in decisions.rglob("*") if path.is_file() and 'reviews' not in path.relative_to(decisions).parts}
    case.page.select_option("#tmpl-candidate", candidate_id)
    original_draft = deepcopy(saved)
    initial_save = action_click(case, '#save-template-btn', 'save-template-draft')
    canonical = case.root / 'work/v2' / initial_save['draft_path']
    original_bytes = canonical.read_bytes()
    template_folder = case.root / 'work/v2' / case.batch / 'templates' / template_id
    before_versions = {str(path.relative_to(template_folder)): hashlib.sha256(path.read_bytes()).hexdigest()
                       for path in template_folder.rglob('*') if path.is_file()}
    provisional_folder = case.root / 'work/v2/.tmp/provisional'
    before_provisional = {str(path.relative_to(provisional_folder)): hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in provisional_folder.rglob('*') if path.is_file()}
    invalid_reports = []
    for invalid_kind in ('schema', 'overlap', 'bounds'):
        invalid = deepcopy(saved)
        if invalid_kind == 'schema':
            invalid['schema_version'] = 99
        elif invalid_kind == 'overlap':
            invalid['layout']['slots'][1]['x_cm'] = invalid['layout']['slots'][0]['x_cm']
            invalid['layout']['slots'][1]['y_cm'] = invalid['layout']['slots'][0]['y_cm']
        else:
            invalid['layout']['slots'][0]['x_cm'] = invalid['layout']['wall']['width_cm'] - 1
        case.page.fill('#tmpl-draft-input', json.dumps(invalid))
        refused_save = action_click(case, '#save-template-btn', 'save-template-draft', expected=400)
        refused_preview = action_click(case, '#btn-preview-provisional', 'preview-provisional-template', expected=400)
        error_text = {'schema': 'schema', 'overlap': 'overlap', 'bounds': 'out of wall bounds'}[invalid_kind]
        case.assertIn(error_text, json.dumps(refused_save).lower())
        case.assertIn(error_text, json.dumps(refused_preview).lower())
        case.assertEqual(canonical.read_bytes(), original_bytes, 'Refused template save must preserve canonical bytes')
        case.assertEqual(before_versions, {str(path.relative_to(template_folder)): hashlib.sha256(path.read_bytes()).hexdigest()
                                          for path in template_folder.rglob('*') if path.is_file()})
        case.assertEqual(before_provisional, {str(path.relative_to(provisional_folder)): hashlib.sha256(path.read_bytes()).hexdigest()
                                              for path in provisional_folder.rglob('*') if path.is_file()})
        invalid_reports.append({'kind': invalid_kind, 'save': refused_save, 'preview': refused_preview,
                                'canonical_sha256': hashlib.sha256(canonical.read_bytes()).hexdigest()})
    tracker.record('invalid_geometry_rejected', True, evidence=json.dumps(invalid_reports))
    tracker.record('schema_overlap_bounds_preserve_canonical', True, evidence=json.dumps(invalid_reports))
    corrected = deepcopy(saved)
    corrected['name'] += ' — SYNTHETIC ONLY corrected geometry'
    corrected['layout']['slots'][0]['x_cm'] += 3
    corrected['layout']['slots'][0]['y_cm'] += 2
    corrected['finish']['frame_color'] = '#1f2923'
    case.page.fill('#tmpl-draft-input', json.dumps(corrected))
    correction = action_click(case, '#save-template-btn', 'save-template-draft')
    case.assertEqual(read_document(canonical), corrected)
    case.assertEqual(correction['revision'], digest_json(corrected))
    case.assertNotEqual(canonical.read_bytes(), original_bytes)
    loaded = open_template(case, template_id)
    case.assertEqual(loaded, corrected, 'Reload must show the exact saved geometry and retained background/physical variants')
    submission = action_click(case, '#submit-template-btn', 'submit-template-draft')
    case.assertTrue(submission['submitted'])
    case.assertEqual(submission['submission']['new_approvals'], 0)
    case.assertEqual(read_document(canonical), corrected)
    case.page.select_option('#tmpl-candidate', candidate_id)
    tracker.record('corrected_geometry_saved_reloaded', True, evidence=json.dumps({'saved': correction, 'submission': submission, 'draft': corrected}))
    rendered = preview(case)
    visible_preview(case)
    case.assertEqual(rendered["selection_binding"]["candidate_id"], candidate_id)
    case.assertEqual(len(rendered["detail_urls"]), len(saved["layout"]["slots"]))
    full, full_sha = browser_image(case, rendered["full_url"], folder / "selected-full.png")
    case.assertGreater(full.width, 0)
    detail_hashes = {}
    source_pixels = {}
    from framzia.v2.artistic_candidates import candidate_state
    from framzia.v2.review_context import review_context
    selected = candidate_state(review_context(case.root, case.batch), candidate_id)
    selected_sources = {assignment['slot_id']: assignment['source_sha256'] for assignment in selected['candidate']['proposal']['assignments']}
    for slot in corrected['layout']['slots']:
        slot_id = slot['slot_id']
        detail, detail_sha = browser_image(case, rendered['detail_urls'][slot_id], folder / f'selected-detail-{slot_id}.png')
        case.assertIsNotNone(color_bounds(detail, 'magenta'))
        case.assertIsNotNone(color_bounds(detail, 'lime'))
        case.assertLess(color_bounds(detail, 'magenta')[2], color_bounds(detail, 'lime')[0], 'Selected master must retain its orientation')
        source_path = case.root / selected['images'][selected_sources[slot_id]]['snapshot']
        detail_pixel = source_specific_detail(case, detail, source_path)
        full_pixel = source_specific_full(case, full, slot, source_path, lambda x, y: (60 + 2*x, 40 + 2*y))
        case.assertEqual(detail_pixel['source_sha256'], selected_sources[slot_id])
        case.assertEqual(full_pixel['source_sha256'], selected_sources[slot_id])
        source_pixels[slot_id] = {'detail': detail_pixel, 'full': full_pixel}
        x, y = slot['x_cm'], slot['y_cm']
        width, height = slot['outer_frame']['width_cm'], slot['outer_frame']['height_cm']
        expected_quad = [[60 + 2*x, 40 + 2*y], [60 + 2*(x+width), 40 + 2*y],
                         [60 + 2*(x+width), 40 + 2*(y+height)], [60 + 2*x, 40 + 2*(y+height)]]
        for actual, expected in zip(rendered['projected_slots'][slot_id], expected_quad):
            case.assertAlmostEqual(actual[0], expected[0], delta=1.2)
            case.assertAlmostEqual(actual[1], expected[1], delta=1.2)
        detail_hashes[slot_id] = detail_sha
    expected_sources = {assignment['slot_id']: assignment['source_sha256']
                        for assignment in case.fixture.candidates[0]['proposal']['assignments']}
    case.assertEqual(rendered['artwork_hashes'], expected_sources)
    tracker.record('registered_details_match_selected_sources', True, evidence=json.dumps({'sources': expected_sources, 'details': detail_hashes, 'source_pixels': source_pixels}))
    caption = case.page.locator("#provisional-preview-caption").text_content()
    case.assertIn(saved["layout"]["wall"]["scale"], caption)
    tracker.record("valid_geometry_renders", True, evidence=json.dumps({"binding": rendered["selection_binding"], "full_sha256": full_sha,
                   "detail_sha256": detail_hashes, 'saved_revision': correction['revision'], 'submission': submission}))
    tracker.record("scale_label_truthful", True, evidence=caption)
    after_decisions = {str(path.relative_to(decisions)): hashlib.sha256(path.read_bytes()).hexdigest()
                       for path in decisions.rglob("*") if path.is_file() and 'reviews' not in path.relative_to(decisions).parts}
    case.assertEqual(after_decisions, before_decisions)
    tracker.record("provisional_not_approved", True, evidence=json.dumps({"before": before_decisions, "after": after_decisions}))
    report = {"invalid_responses": invalid_reports, "binding": rendered["selection_binding"], "full_sha256": full_sha,
              "detail_sha256": detail_hashes, 'source_pixels': source_pixels, "original_draft": original_draft, 'corrected_draft': read_document(canonical),
              'saved_revision': correction['revision'], 'submission': submission}
    form_grid = []
    for width, height in ((375, 667), (768, 1024), (1440, 900)):
        case.page.set_viewport_size({'width': width, 'height': height})
        current = open_template(case, template_id)
        changed = deepcopy(current)
        changed['layout']['slots'][0]['x_cm'] += 1
        case.page.fill('#tmpl-draft-input', json.dumps(changed))
        grid_save = action_click(case, '#save-template-btn', 'save-template-draft')
        case.assertEqual(read_document(canonical), changed)
        case.assertEqual(open_template(case, template_id), changed)
        case.page.locator('#tmpl-draft-input').focus()
        case.assertTrue(case.page.locator('#tmpl-draft-input').evaluate('el => el === document.activeElement'))
        case.assertTrue(case.page.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
        case.page.select_option('#tmpl-candidate', candidate_id)
        grid_render = preview(case)
        visible_preview(case)
        case.assertEqual(grid_render['artwork_hashes'], expected_sources)
        case.page.screenshot(path=str(folder / f'template-form-{width}.png'), full_page=True)
        form_grid.append({'viewport': f'{width}x{height}', 'saved': grid_save, 'draft': changed, 'preview': grid_render})
    report['form_grid'] = form_grid
    tracker.record('complete_form_grid_saved_reloaded', True, evidence=json.dumps(form_grid))
    case.assertEqual(before_decisions, {str(path.relative_to(decisions)): hashlib.sha256(path.read_bytes()).hexdigest()
                                       for path in decisions.rglob('*') if path.is_file() and 'reviews' not in path.relative_to(decisions).parts})
    (folder / "evidence.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    case.page.screenshot(path=str(folder / "authoring.png"), full_page=True)
    tracker.finish("B05", viewports=['375x667', '768x1024', '1440x900'], languages=["ltr"])


def b20(case, tracker):
    tracker.start("B20")
    folder = evidence_dir(case, "B20")
    reports = []
    swapped_source = None
    for count in range(6, 13):
        fixture = case.fixture
        fixture.prepare_template(count)
        perspective = count % 2 == 1
        if perspective:
            fixture.template["projection"] = {"kind": "perspective", "quad": [[120, 50], [600, 50], [680, 470], [40, 470]]}
        fixture.submit_template()
        candidate = fixture.prepare_candidate()
        saved = open_template(case, fixture.template["template_id"])
        case.assertEqual(saved, fixture.template, "UI must load actual saved geometry, background and physical variants")
        case.page.select_option("#tmpl-candidate", candidate["candidate_id"])
        rendered = preview(case)
        visible_preview(case)
        case.assertEqual(rendered["detail_count"], count)
        expected_sources = {a["slot_id"]: a["source_sha256"] for a in candidate["proposal"]["assignments"]}
        case.assertEqual(rendered["artwork_hashes"], expected_sources)
        case.assertEqual(len({(s["print"]["width_cm"], s["print"]["height_cm"]) for s in saved["layout"]["slots"]}), 3)
        case.assertGreater(len({s["y_cm"] for s in saved["layout"]["slots"]}), 1)
        full, full_sha = browser_image(case, rendered["full_url"], folder / f"count-{count}-full.png")
        details = {}
        for index, slot in enumerate(saved["layout"]["slots"]):
            slot_id = slot["slot_id"]
            image, image_sha = browser_image(case, rendered["detail_urls"][slot_id], folder / f"count-{count}-{slot_id}.png")
            details[slot_id] = {"sha256": image_sha, **inspect_detail(case, image, fixture.batch / fixture.photo_names[index], index)}
            def project(x, y):
                if not perspective:
                    return 60 + 2 * x, 40 + 2 * y
                u, v = x / 300, y / 220
                return (480 * u - 90 * v + 120) / (1 - .25 * v), (302.5 * v + 50) / (1 - .25 * v)
            x, y = slot["x_cm"], slot["y_cm"]
            w, h = slot["outer_frame"]["width_cm"], slot["outer_frame"]["height_cm"]
            expected_quad = [project(*point) for point in ((x, y), (x+w, y), (x+w, y+h), (x, y+h))]
            for actual, expected in zip(rendered["projected_slots"][slot_id], expected_quad):
                case.assertAlmostEqual(actual[0], expected[0], delta=1.2)
                case.assertAlmostEqual(actual[1], expected[1], delta=1.2)
            details[slot_id]['full_source_specific'] = source_specific_full(case, full, slot, fixture.batch / fixture.photo_names[index], project)
            case.assertEqual(details[slot_id]['source_specific']['source_sha256'], expected_sources[slot_id])
            case.assertEqual(details[slot_id]['full_source_specific']['source_sha256'], expected_sources[slot_id])
            if not perspective:
                crop = full.crop((round(60+2*x), round(40+2*y), round(60+2*(x+w)), round(40+2*(y+h))))
                inspect_detail(case, crop, fixture.batch / fixture.photo_names[index], -1, tolerance=.10)
            with Image.open(fixture.batch / fixture.photo_names[index]) as source:
                oriented = ImageOps.exif_transpose(source)
                fit = min(slot["print"]["width_cm"] / oriented.width, slot["print"]["height_cm"] / oriented.height)
                art_w, art_h = oriented.width * fit, oriented.height * fit
                left = x + 4 + (slot["print"]["width_cm"] - art_w) / 2
                top = y + 4 + (slot["print"]["height_cm"] - art_h) / 2
                for marker_x, color in ((10 * fit, "magenta"), (art_w - 10 * fit, "lime")):
                    px, py = project(left + marker_x, top + art_h * .45)
                    region = full.crop((round(px)-2, round(py)-2, round(px)+3, round(py)+3))
                    case.assertIsNotNone(color_bounds(region, color), (count, slot_id, color, (px, py)))
        case.assertIn("illustrative", case.page.locator("#provisional-preview-caption").text_content())
        reports.append({"count": count, "projection": saved["projection"]["kind"], "binding": rendered["selection_binding"],
                        "full_sha256": full_sha, "details": details})
        if count == 6:
            swapped = deepcopy(candidate)
            swapped['candidate_id'] = swapped['proposal']['proposal_id'] = 'B20-swapped-SYNTHETIC'
            swapped['proposal']['name'] = 'SYNTHETIC ONLY deliberately swapped same-aspect sources'
            assignments = swapped['proposal']['assignments']
            for field in ('source_sha256', 'product_id'):
                assignments[0][field], assignments[4][field] = assignments[4][field], assignments[0][field]
            fixture.submit_candidates([swapped])
            open_template(case, fixture.template['template_id'])
            case.page.select_option('#tmpl-candidate', swapped['candidate_id'])
            wrong = preview(case)
            visible_preview(case)
            wrong_detail, wrong_detail_sha = browser_image(case, wrong['detail_urls']['slot-01'], folder / 'same-aspect-swap-detail.png')
            wrong_full, wrong_full_sha = browser_image(case, wrong['full_url'], folder / 'same-aspect-swap-full.png')
            with case.assertRaisesRegex(AssertionError, 'source-specific') as detail_refusal:
                inspect_detail(case, wrong_detail, fixture.batch / fixture.photo_names[0], 0)
            with case.assertRaisesRegex(AssertionError, 'source-specific') as full_refusal:
                source_specific_full(case, wrong_full, saved['layout']['slots'][0], fixture.batch / fixture.photo_names[0],
                                     lambda x, y: (60 + 2*x, 40 + 2*y))
            original_path = fixture.root / 'work/v2/.tmp/provisional' / Path(rendered['full_url']).name
            case.assertEqual(hashlib.sha256(original_path.read_bytes()).hexdigest(), full_sha)
            swapped_source = {'candidate': swapped['candidate_id'], 'binding': wrong['selection_binding'],
                              'swapped_assignments': [assignments[0], assignments[4]], 'detail_sha256': wrong_detail_sha,
                              'full_sha256': wrong_full_sha, 'detail_refusal': str(detail_refusal.exception),
                              'full_refusal': str(full_refusal.exception), 'original_full_unchanged': full_sha}
    # A real browser media failure must be observable; restore routing and prove recovery.
    current_src = case.page.locator("#provisional-preview-img").get_attribute("src")
    case.expected_failed_requests.add((case.origin + current_src, 'net::ERR_FAILED'))
    registration = case.register_response_handler('deliberate-provisional-image-fault',
        lambda request: request.url == case.origin + current_src, lambda route: route.abort())
    try:
        case.page.locator("#provisional-preview-img").evaluate("(el, src) => { el.src = ''; el.src = src; }", case.origin + current_src)
        case.page.wait_for_function("() => { const img = document.getElementById('provisional-preview-img'); return img.complete && img.naturalWidth === 0; }")
        failed_natural_width = case.page.locator("#provisional-preview-img").evaluate("el => el.naturalWidth")
        case.assertEqual(failed_natural_width, 0)
        with case.assertRaises(BrowserTimeout):
            visible_preview(case, timeout=500)
        case.page.screenshot(path=str(folder / "deliberate-media-fault.png"), full_page=True)
    finally:
        case.remove_response_handler(registration)
    case.page.locator("#provisional-preview-img").evaluate("(el, src) => { el.src = ''; el.src = src; }", case.origin + current_src)
    visible_preview(case)
    report = {"matrix": reports, "browser_fault_natural_width": failed_natural_width, 'same_aspect_source_swap': swapped_source}
    (folder / "evidence.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    tracker.record("counts_6_to_12_matrix_rendered", True, evidence=json.dumps({"counts": [r["count"] for r in reports], "path": str(folder / "evidence.json")}))
    tracker.record("mixed_sizes_and_projections_verified", True, evidence=json.dumps({"projections": [r["projection"] for r in reports], "verified_detail_count": sum(len(r["details"]) for r in reports)}))
    tracker.record("deliberate_fault_causes_expected_failure", True, evidence=json.dumps({"aborted_url": current_src, "natural_width": failed_natural_width, "recovered": True}))
    tracker.finish("B20", viewports=["1440x900"], languages=["ltr"])
