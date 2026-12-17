"""Observable UI workflows shared by the real-app acceptance matrix.

Fixture setup may establish synthetic upstream prerequisites; every action whose
UI behavior is asserted below goes through the actual rendered controls.
"""
import hashlib
import io
import json
from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.parse import urlsplit

from PIL import Image, ImageChops

from framzia.storage import digest_json
from framzia.v2.article_versions import edition_content, edition_history
from framzia.v2.store import read_document


VIEWPORTS = ((375, 667), (768, 1024), (1440, 900))


class ExportMarkup(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.elements, self.schemas = [], []
        self.schema_parts = None
        self.feed(document)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        self.elements.append((tag, attributes))
        if tag == 'script' and attributes.get('type') == 'application/ld+json':
            self.schema_parts = []

    def handle_data(self, data):
        if self.schema_parts is not None:
            self.schema_parts.append(data)

    def handle_endtag(self, tag):
        if tag == 'script' and self.schema_parts is not None:
            self.schemas.append(json.loads(''.join(self.schema_parts)))
            self.schema_parts = None


def navigation_grid(case, tracker):
    tracker.start('B01')
    observations = []
    for width, height in VIEWPORTS:
        case.page.set_viewport_size({'width': width, 'height': height})
        with case.read_transition('navigation'):
            case.page.goto(case.origin, wait_until='domcontentloaded')
        case.page.wait_for_function('() => window.__framzia && !window.__framzia.state.refreshing')
        case.page.select_option('#batch-select', case.batch)
        case.page.wait_for_function('(batch) => window.__framzia.state.batch === batch && !window.__framzia.state.refreshing', arg=case.batch)
        case.assertEqual(case.page.title(), 'Review studio · Framzia')
        csrf = case.page.evaluate('() => window.__framzia.state.csrf')
        case.assertGreater(len(csrf), 16)
        for view in ('overview', 'reviews', 'queue', 'setup'):
            case.page.locator(f'a[data-view="{view}"]').click()
            case.page.wait_for_selector(f'#view-{view}:not([hidden])')
            if view == 'setup':
                case.page.wait_for_selector('#cfg-model:not([disabled])')
                case.page.fill('#cfg-notes', f'SYNTHETIC ONLY {width} dirty batch-A')
            case.assertFalse(case.errors)
        for batch in ('Batch_002', case.batch):
            case.page.select_option('#batch-select', batch)
            case.page.wait_for_function('(batch) => window.__framzia.state.batch === batch && !window.__framzia.state.refreshing', arg=batch)
            case.assertEqual(case.page.locator('#batch-select').input_value(), batch)
            actual = case.page.evaluate('() => window.__framzia.state.reviews.map(item => item.selection.batch)')
            case.assertTrue(all(value == batch for value in actual))
            expected_response = case.page.request.get(case.origin + '/api/reviews?batch=' + batch)
            case.assertEqual(expected_response.status, 200)
            expected_count = len(expected_response.json()['reviews'])
            case.assertEqual(len(actual), expected_count)
            case.assertEqual(case.page.locator('#review-count').text_content(), str(expected_count))
        case.assertEqual(case.page.locator('#cfg-notes').input_value(), f'SYNTHETIC ONLY {width} dirty batch-A')
        case.page.locator('a[data-view="reviews"]').click()
        for language in ('ar', 'en'):
            view = open_selection(case, article_selection(case, language))
            case.page.wait_for_selector('#article-editor-section[data-ready="true"]')
            case.assertEqual(view['selection']['language'], language)
            case.assertEqual(case.page.locator('#article-editor-section').get_attribute('dir'), 'rtl' if language == 'ar' else 'ltr')
        case.page.screenshot(path=str(case.case_output / f'navigation-{width}.png'), full_page=True)
        observations.append({'viewport': f'{width}x{height}', 'languages': ['ar', 'en'], 'batch': case.batch, 'csrf_length': len(csrf), 'reviews': len(actual)})
    for check in tracker.registry['B01']['required_checks']:
        tracker.record(check, True, evidence=json.dumps({'observations': observations, 'page_errors': case.errors}))
    tracker.finish('B01', viewports=[f'{w}x{h}' for w, h in VIEWPORTS], languages=['ltr', 'rtl'])


def setup_workflow(case, tracker):
    import subprocess
    import sys
    from framzia.v2.owner_setup import load_setup_draft, save_setup_draft, preview_setup
    tracker.start('B02')
    seeded = load_setup_draft(case.root, case.batch)
    seeded['runtime']['limits']['observation_group_size'] = 3
    seeded['runtime']['limits']['max_log_bytes'] = 17000
    seeded['notes'] = 'SYNTHETIC ONLY nondefault hidden limit fixture'
    authority = preview_setup(case.root, case.batch)['draft_revision']
    save_setup_draft(case.root, case.batch, seeded, expected_fingerprint=authority)
    batch_b = load_setup_draft(case.root, 'Batch_002')
    batch_b['runtime']['model'] = 'synthetic/B02-other-batch'
    batch_b['runtime']['usage_policy'] = 'calls-only'
    save_setup_draft(case.root, 'Batch_002', batch_b,
                     expected_fingerprint=preview_setup(case.root, 'Batch_002')['draft_revision'])
    case.go_to_view('setup')
    case.page.fill('#cfg-model', 'synthetic/B02-model')
    case.page.fill('#cfg-notes', 'SYNTHETIC ONLY dirty batch A')
    original_a = digest_json(load_setup_draft(case.root, case.batch))
    case.page.select_option('#batch-select', 'Batch_002')
    case.page.wait_for_selector('#cfg-model:not([disabled])')
    preview_b = action_click(case, '#preview-setup-btn', 'preview-setup')
    case.assertEqual(preview_b['batch'], 'Batch_002')
    case.assertEqual(digest_json(load_setup_draft(case.root, case.batch)), original_a)
    case.page.select_option('#batch-select', case.batch)
    case.page.wait_for_function('() => document.querySelector("#cfg-model")?.value === "synthetic/B02-model"')
    case.page.select_option('#cfg-policy', 'calls-only')
    case.page.fill('#cfg-max-calls', '12')
    case.page.fill('#cfg-timeout', '150')
    saved = action_click(case, '#save-setup-draft-btn', 'save-setup-draft')
    current = load_setup_draft(case.root, case.batch)
    case.assertEqual(current['runtime']['limits']['observation_group_size'], 3)
    case.assertEqual(current['runtime']['limits']['max_log_bytes'], 17000)
    case.assertEqual(current['runtime']['model'], 'synthetic/B02-model')
    case.assertEqual(current['notes'], 'SYNTHETIC ONLY dirty batch A')
    case.go_to_view('setup')
    case.assertEqual(case.page.locator('#cfg-model').input_value(), current['runtime']['model'])
    preview = action_click(case, '#preview-setup-btn', 'preview-setup')
    case.assertIn('synthetic/B02-model', case.page.locator('#setup-diff-preview').text_content())
    refused_authorities = []
    for label, payload, expected, code in (
        ('missing', {'action': 'apply-setup', 'batch': case.batch}, 400, 'MISSING_PREVIEW_AUTHORITY'),
        ('wrong-batch', {'action': 'apply-setup', 'batch': 'Batch_002', 'preview_authority': preview['preview_authority'],
                         'expected_fingerprint': preview['draft_fingerprint']}, 409, 'STALE_PREVIEW'),
    ):
        response = case.page.request.post(case.origin + '/api/action', data=payload,
            headers={'Origin': case.origin, 'X-Framzia-Token': case.server.csrf_token})
        case.assertEqual(response.status, expected, response.text())
        error = response.json()
        case.assertFalse(error['ok'])
        case.assertEqual(error['diagnostic_code'], code)
        refused_authorities.append({'case': label, 'status': response.status, 'body': error})
    action_click(case, '#apply-setup-btn', 'apply-setup')
    configured = read_document(case.root / 'work/v2/automation/config.json')
    case.assertFalse(configured['enabled'])
    case.assertEqual(configured['limits'], current['runtime']['limits'])
    # A real changed config invalidates the old displayed preview authority.
    from framzia.v2.store import update_document
    changed_config = {**configured, 'limits': {**configured['limits'], 'max_total_calls': 13}}
    update_document(case.root, Path('automation/config.json'), changed_config)
    action_click(case, '#apply-setup-btn', 'apply-setup', expected=409)
    case.assertEqual(read_document(case.root / 'work/v2/automation/config.json'), changed_config)
    case.page.fill('#cfg-model', 'not a valid model')
    action_click(case, '#save-setup-draft-btn', 'save-setup-draft', expected=400)
    case.assertEqual(load_setup_draft(case.root, case.batch), current)
    # Installed CLI counterpart uses the same explicit preview authority.
    repo = Path(__file__).resolve().parents[1]
    argv = [sys.executable, str(repo / 'workflow.py'), '--root', str(case.root), 'v2', 'setup']
    preview_process = subprocess.run([*argv, 'preview', case.batch], capture_output=True, text=True, encoding='utf-8', timeout=60)
    case.assertEqual(preview_process.returncode, 0, preview_process.stderr)
    cli_preview = json.loads(preview_process.stdout)
    applied = subprocess.run([*argv, 'apply', case.batch, '--preview-authority', cli_preview['preview_authority']],
                             capture_output=True, text=True, encoding='utf-8', timeout=60)
    case.assertEqual(applied.returncode, 0, applied.stderr)
    case.assertFalse(read_document(case.root / 'work/v2/automation/config.json')['enabled'])
    form_grid = []
    for width, height in VIEWPORTS:
        case.page.set_viewport_size({'width': width, 'height': height})
        case.go_to_view('setup')
        before_grid = load_setup_draft(case.root, case.batch)
        notes = f'SYNTHETIC ONLY B02 complete setup form at {width}x{height}'
        case.page.fill('#cfg-notes', notes)
        grid_save = action_click(case, '#save-setup-draft-btn', 'save-setup-draft')
        after_grid = load_setup_draft(case.root, case.batch)
        case.assertEqual(after_grid, {**before_grid, 'notes': notes})
        case.go_to_view('setup')
        case.assertEqual(case.page.locator('#cfg-notes').input_value(), notes)
        case.page.locator('#cfg-notes').focus()
        case.assertTrue(case.page.locator('#cfg-notes').evaluate('el => el === document.activeElement'))
        case.assertTrue(case.page.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
        grid_preview = action_click(case, '#preview-setup-btn', 'preview-setup')
        case.assertEqual(grid_preview['batch'], case.batch)
        case.assertFalse(read_document(case.root / 'work/v2/automation/config.json')['enabled'])
        case.page.screenshot(path=str(case.case_output / f'setup-form-{width}.png'), full_page=True)
        form_grid.append({'viewport': f'{width}x{height}', 'saved': grid_save, 'draft': after_grid, 'preview': grid_preview})
    evidence = {'saved': saved, 'draft': current, 'preview': preview, 'applied': configured,
                'batch_b_preview': preview_b, 'cli_preview': cli_preview, 'cli_apply': json.loads(applied.stdout),
                'authority_refusals': refused_authorities, 'form_grid': form_grid}
    (case.case_output / 'setup-verification.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    for check in ('independent_reread', 'hidden_limits_preserved', 'invalid_blocked', 'execution_disabled_by_default',
                  'stale_preview_apply_refused', 'complete_form_grid_saved_reloaded', 'cli_counterpart_verified'):
        tracker.record(check, True, evidence=json.dumps(evidence))
    tracker.finish('B02', viewports=[f'{w}x{h}' for w, h in VIEWPORTS], languages=['ltr'])


def action_click(case, selector, action, expected=200):
    if expected != 200:
        case.expected_http_statuses.add((case.origin + '/api/action', expected))
    def matches(response):
        request = response.request
        return request.method == 'POST' and request.url.endswith('/api/action') and request.post_data_json.get('action') == action
    with case.page.expect_response(matches, timeout=30000) as pending:
        case.page.locator(selector).click()
    response = pending.value
    case.assertEqual(response.status, expected, response.text())
    document = response.json()
    case.assertEqual(document.get('ok'), expected == 200, document)
    case.page.wait_for_function('() => window.__framzia.state.pending === 0')
    return document.get('result', document)


def open_selection(case, selection):
    with case.read_transition('review-choice-controls'):
        case.page.select_option('#review-filter', selection['stage'])
        case.page.select_option('#review-status-filter', 'all')
        case.page.fill('#review-search', '')
        case.page.wait_for_function('() => window.__framzia && !window.__framzia.state.refreshing')
        choices = case.page.locator('.review-choice')
        found = [index for index, candidate in enumerate(choices.evaluate_all(
            '(els) => els.map(el => JSON.parse(el.dataset.reviewSelection))')) if candidate == selection]
    case.assertEqual(len(found), 1, f'Actual UI choice missing or ambiguous: {selection}')
    with case.page.expect_response(lambda response: response.url.endswith('/api/review') and response.request.post_data_json.get('selection') == selection) as pending:
        choices.nth(found[0]).click()
    case.assertEqual(pending.value.status, 200, pending.value.text())
    case.assertEqual(pending.value.json()['selection'], selection)
    try:
        case.page.wait_for_function('(sel) => { const actual = window.__framzia.state.review?.selection; return actual && Object.keys(sel).every(key => actual[key] === sel[key]) && Object.keys(actual).length === Object.keys(sel).length; }', arg=selection)
    except Exception:
        (case.case_output / 'selection-failure.json').write_text(json.dumps({'expected': selection,
            'actual': case.page.evaluate('() => window.__framzia?.state.review?.selection'),
            'review_id': case.page.evaluate('() => window.__framzia?.state.reviewId'),
            'notice': case.page.locator('#notice').text_content()}, indent=2), encoding='utf-8')
        raise
    return pending.value.json()


def article_selection(case, language):
    return {'batch': case.batch, 'stage': 'article', 'candidate_id': case.fixture.candidates[0]['candidate_id'],
            'template_id': case.fixture.template['template_id'], 'language': language}


def submit_while_article_revision_loads(case, selection):
    import time
    folder = case.root / 'work/v2' / case.batch / 'articles' / selection['candidate_id'] / selection['template_id'] / 'drafts' / selection['language']
    canonical_before = ((folder / 'article.md').read_bytes(), (folder / 'metadata.json').read_bytes())
    baseline = case.context.request.get(case.origin + '/api/overview?batch=' + case.batch).json()
    case.page.wait_for_function('(revision) => window.__framzia.state.overview?.detail_revision === revision && !window.__framzia.state.polling',
                                arg=baseline['detail_revision'], timeout=30000)
    held = []
    closed = [False]
    def canonical_read_matches(request):
        return (urlsplit(request.url).path == '/api/action' and request.method == 'POST' and
                request.post_data_json.get('action') == 'get-article-draft' and
                request.post_data_json.get('language') == selection['language'])
    def hold_canonical_read(route):
        response = route.fetch()
        if closed[0]:
            route.fulfill(response=response)
        else:
            held.append((route, response))
    registration = case.register_response_handler('canonical-article-read-' + selection['language'],
                                                   canonical_read_matches, hold_canonical_read)
    evidence = {}
    try:
        submitted = action_click(case, '#submit-article-btn', 'submit-article-edition')
        deadline = time.monotonic() + 30
        while not held:
            if time.monotonic() >= deadline:
                case.fail('Submitted edition did not start its current canonical read')
            case.page.wait_for_timeout(20)
        case.assertEqual(case.page.locator('#article-editor-section').get_attribute('data-ready'), 'false')
        original_body = case.page.locator('#article-body-input').input_value()
        dirty_body = original_body + '\n\nSYNTHETIC ONLY typed while the canonical revision is loading.\n'
        case.page.fill('#article-body-input', dirty_body)
        case.page.fill('#article-seo-title-input', '')
        save = case.page.locator('#save-article-draft-btn')
        disabled_while_loading = save.is_disabled()
        buffer_before = case.page.evaluate('''() => JSON.parse(Object.keys(sessionStorage).map(key => [key, sessionStorage.getItem(key)])
          .find(([key]) => key.startsWith('framzia_article_buffer_'))[1])''')
        case.assertIsNone(buffer_before['revision'])
        held_payload = held[-1][1].json()
        held_revision = held_payload.get('result', held_payload)['revision']
        case.assertEqual(held[-1][1].status, 200)
        case.assertNotEqual(held_revision, '0' * 64)
        evidence = {'disabled_while_loading': disabled_while_loading, 'buffer_before': buffer_before,
                    'held_revision': held_revision, 'submission': submitted}
        if not disabled_while_loading:
            refused = action_click(case, '#save-article-draft-btn', 'save-article-draft', expected=409)
            evidence['unsafe_save_response'] = refused
            evidence['unsafe_save_request'] = next(response['request_body'] for response in reversed(case.responses)
                if response.get('request_body', {}).get('action') == 'save-article-draft')
        else:
            saves_before = sum(response.get('request_body', {}).get('action') == 'save-article-draft' for response in case.responses)
            save.scroll_into_view_if_needed()
            bounds = save.bounding_box()
            case.page.mouse.click(bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2)
            case.page.evaluate('() => new Promise(requestAnimationFrame)')
            case.assertEqual(sum(response.get('request_body', {}).get('action') == 'save-article-draft' for response in case.responses), saves_before)
        case.assertEqual(((folder / 'article.md').read_bytes(), (folder / 'metadata.json').read_bytes()), canonical_before)
        (case.case_output / 'revision-readiness.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
        case.assertTrue(disabled_while_loading, 'A rebuilt editor must not allow Save before its real canonical revision is known')
        for route, response in held:
            route.fulfill(response=response)
        held.clear()
        case.page.wait_for_selector('#article-editor-section[data-ready="true"]')
        case.assertFalse(save.is_disabled())
        case.assertEqual(case.page.locator('#article-body-input').input_value(), dirty_body)
        case.assertEqual(case.page.locator('#article-seo-title-input').input_value(), '')
        buffer_after = case.page.evaluate('''() => JSON.parse(Object.keys(sessionStorage).map(key => [key, sessionStorage.getItem(key)])
          .find(([key]) => key.startsWith('framzia_article_buffer_'))[1])''')
        case.assertEqual(buffer_after['revision'], evidence['held_revision'])
        case.assertEqual(((folder / 'article.md').read_bytes(), (folder / 'metadata.json').read_bytes()), canonical_before)
        saved = action_click(case, '#save-article-draft-btn', 'save-article-draft')
        sent = next(response['request_body'] for response in reversed(case.responses)
            if response.get('request_body', {}).get('action') == 'save-article-draft')
        case.assertEqual(sent['expected_revision'], evidence['held_revision'])
        case.assertEqual((folder / 'article.md').read_bytes(), dirty_body.encode('utf-8'))
        case.assertEqual(read_document(folder / 'metadata.json'), {**json.loads(canonical_before[1]), 'seo_title': ''})
        evidence['buffer_after'] = buffer_after
        evidence['saved'] = saved
        evidence['save_request'] = sent
        evidence['body_sha256'] = hashlib.sha256((folder / 'article.md').read_bytes()).hexdigest()
        evidence['metadata_sha256'] = hashlib.sha256((folder / 'metadata.json').read_bytes()).hexdigest()
        (case.case_output / 'revision-readiness.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
        return submitted
    finally:
        closed[0] = True
        try:
            for route, response in held:
                route.fulfill(response=response)
        finally:
            case.remove_response_handler(registration)


def article_grid(case, tracker, language):
    from framzia.v2.article_reviews import current_state, decision_history
    sid = 'B06' if language == 'ar' else 'B07'
    tracker.start(sid)
    case.go_to_view('reviews')
    selection = article_selection(case, language)
    api_selection = {key: value for key, value in selection.items() if key != 'stage'}
    other = {**api_selection, 'language': 'en' if language == 'ar' else 'ar'}
    other_before = digest_json(edition_history(case.root, other))
    other_authority = digest_json({'state': current_state(case.root, other), 'decisions': decision_history(case.root, other)})
    own_before = edition_history(case.root, api_selection)
    folder = case.root / 'work/v2' / case.batch / 'articles' / selection['candidate_id'] / selection['template_id'] / 'drafts' / language
    observed = []
    for width, height in VIEWPORTS:
        case.page.set_viewport_size({'width': width, 'height': height})
        open_selection(case, selection)
        case.page.wait_for_function('() => Boolean(document.getElementById("article-body-input")?.value)')
        case.assertEqual(case.page.locator('#article-editor-section').get_attribute('dir'), 'rtl' if language == 'ar' else 'ltr')
        title = (f'لوحات تجريبية للمنازل في مصر {width}' if language == 'ar' else f'SYNTHETIC ONLY Egypt gallery {width}')
        original_body = case.page.locator('#article-body-input').input_value()
        previous_metadata = read_document(folder / 'metadata.json')
        anchor = f'SYNTHETIC ONLY {language} styling reference {width}'
        link = {'url': 'https://framzia.com/journal/synthetic-room-styling', 'anchor': anchor}
        links = [*previous_metadata.get('internal_links', []), link]
        body = re.sub(r'^#\s+[^\n]+', '# ' + title, original_body) + f'\n\nSYNTHETIC ONLY {language} viewport {width}×{height}; 30×40 cm, https://framzia.com.\n\n[{anchor}]({link["url"]})\n'
        values = {'article-title-input': title, 'article-seo-title-input': title,
                  'article-meta-desc-input': ('مجموعة لوحات تجريبية لتنسيق جدران المنازل في مصر مع روابط المنتجات ومقاسات واضحة.' if language == 'ar' else 'SYNTHETIC ONLY: Explore an Egypt gallery wall with individual product links, measured print sizes and an illustrative room arrangement.'),
                  'article-image-alt-input': ('لوحات تجريبية بعلامات لونية في ترتيب جداري توضيحي' if language == 'ar' else 'SYNTHETIC ONLY asymmetric artwork markers on an illustrative wall'),
                  'article-intent-input': 'SYNTHETIC ONLY Egypt room styling', 'article-author-input': 'SYNTHETIC ONLY QA',
                  'article-internal-links-input': '\n'.join(f'{entry["url"]} | {entry["anchor"]}' for entry in links),
                  'article-body-input': body}
        # Ordinary wording changes retain actual canonical/social destinations.
        for field, value in values.items():
            case.page.locator('#' + field).fill(value)
        case.assertIn('Unsaved', case.page.locator('#article-draft-diff').text_content())
        saved = action_click(case, '#save-article-draft-btn', 'save-article-draft')
        case.assertRegex(saved['revision'], r'^[a-f0-9]{64}$')
        case.assertEqual((folder / 'article.md').read_text(encoding='utf-8'), body)
        metadata = read_document(folder / 'metadata.json')
        expected_metadata = {**previous_metadata, 'internal_links': links}
        for field, key in (('article-title-input', 'title'), ('article-seo-title-input', 'seo_title'), ('article-meta-desc-input', 'meta_description'),
                           ('article-image-alt-input', 'image_alt'), ('article-intent-input', 'intent'), ('article-author-input', 'author')):
            expected_metadata[key] = values[field]
        case.assertEqual(metadata, expected_metadata, 'Save must preserve every unedited metadata field and the complete optional references')
        case.go_to_view('reviews')
        open_selection(case, selection)
        case.page.wait_for_function('(body) => document.getElementById("article-body-input")?.value === body', arg=body)
        case.assertEqual(case.page.locator('#article-title-input').input_value(), title)
        case.assertEqual(case.page.locator('#article-internal-links-input').input_value(), values['article-internal-links-input'])
        audit = action_click(case, '#audit-article-btn', 'audit-article-edition')
        report = audit['report']
        case.assertTrue(report['passed'], report)
        case.assertEqual(report.get('errors', report.get('issues', [])), [])
        submitted = action_click(case, '#submit-article-btn', 'submit-article-edition')
        records = edition_history(case.root, api_selection)
        case.assertEqual(records[-1]['version'], submitted['submission']['subject_version'])
        content = edition_content(case.root, records[-1])
        case.assertEqual(content['article'], body)
        case.assertEqual(content['metadata'], metadata)
        case.assertEqual(digest_json(edition_history(case.root, other)), other_before)
        case.assertEqual(digest_json({'state': current_state(case.root, other), 'decisions': decision_history(case.root, other)}), other_authority)
        case.assertEqual(records[:len(own_before)], own_before)
        case.ensure_review_artifacts_viewed()
        case.page.locator('#preview-tabs button').filter(has_text='Read language edition').click()
        case.page.wait_for_selector('#artifact-panel iframe')
        case.page.wait_for_function('(title) => document.querySelector("#artifact-panel iframe")?.contentDocument?.body?.innerText.includes(title)', arg=title)
        iframe = case.page.locator('#artifact-panel iframe')
        case.assertGreater(iframe.count(), 0)
        case.assertTrue(iframe.evaluate('(el) => Boolean(el.contentDocument?.body?.innerText.trim())'))
        case.page.screenshot(path=str(case.case_output / f'{language}-{width}.png'), full_page=True)
        observed.append({'viewport': f'{width}x{height}', 'language': language, 'revision': saved['revision'],
                         'edition': records[-1]['version'], 'article_sha256': hashlib.sha256(body.encode()).hexdigest(),
                         'expected_metadata': expected_metadata, 'metadata_sha256': digest_json(metadata), 'audit': report})
    clearing = None
    if language == 'ar':
        before_clearing = read_document(folder / 'metadata.json')
        body_before_clearing = (folder / 'article.md').read_bytes()
        for field in ('#article-author-input', '#article-robots-input', '#article-internal-links-input'):
            case.page.fill(field, '')
        cleared_save = action_click(case, '#save-article-draft-btn', 'save-article-draft')
        cleared_metadata = {**before_clearing, 'author': '', 'robots': '', 'internal_links': []}
        case.assertEqual(read_document(folder / 'metadata.json'), cleared_metadata)
        case.assertEqual((folder / 'article.md').read_bytes(), body_before_clearing)
        case.go_to_view('reviews')
        open_selection(case, selection)
        case.page.wait_for_selector('#article-editor-section[data-ready="true"]')
        for field in ('#article-author-input', '#article-robots-input', '#article-internal-links-input'):
            case.assertEqual(case.page.locator(field).input_value(), '')
        case.assertTrue(action_click(case, '#audit-article-btn', 'audit-article-edition')['report']['passed'])
        cleared_submission = submit_while_article_revision_loads(case, selection)
        case.assertEqual(edition_content(case.root, edition_history(case.root, api_selection)[-1])['metadata'], cleared_metadata)
        case.page.fill('#article-seo-title-input', '')
        missing_required_save = action_click(case, '#save-article-draft-btn', 'save-article-draft')
        case.assertEqual(read_document(folder / 'metadata.json'), {**cleared_metadata, 'seo_title': ''})
        missing_required_audit = action_click(case, '#audit-article-btn', 'audit-article-edition')['report']
        case.assertFalse(missing_required_audit['passed'])
        case.assertIn('seo_title', json.dumps(missing_required_audit['errors']))
        case.page.fill('#article-seo-title-input', cleared_metadata['seo_title'])
        restored_save = action_click(case, '#save-article-draft-btn', 'save-article-draft')
        case.assertEqual(read_document(folder / 'metadata.json'), cleared_metadata)
        action_click(case, '#submit-article-btn', 'submit-article-edition')
        case.assertEqual(digest_json({'state': current_state(case.root, other), 'decisions': decision_history(case.root, other)}), other_authority)
        clearing = {'cleared_save': cleared_save, 'cleared_metadata': cleared_metadata, 'cleared_submission': cleared_submission,
                    'missing_required_save': missing_required_save, 'missing_required_audit': missing_required_audit,
                    'restored_save': restored_save}
        (case.case_output / 'metadata-clearing.json').write_text(json.dumps(clearing, indent=2), encoding='utf-8')
        tracker.record('intentional_metadata_clearing_verified', True, evidence=json.dumps(clearing))
    # Refused browser mutation must leave exact live body/metadata untouched.
    before = ((folder / 'article.md').read_bytes(), (folder / 'metadata.json').read_bytes())
    def refuse(route):
        route.fulfill(status=409, json={'ok': False, 'error': 'SYNTHETIC ONLY refused save'})
    registration = case.register_response_handler('refused-article-save-' + language,
        lambda request: urlsplit(request.url).path == '/api/action' and request.method == 'POST' and
                        request.post_data_json.get('action') == 'save-article-draft', refuse)
    try:
        case.page.fill('#article-title-input', 'SYNTHETIC ONLY rejected edit')
        action_click(case, '#save-article-draft-btn', 'save-article-draft', expected=409)
        case.assertEqual(before, ((folder / 'article.md').read_bytes(), (folder / 'metadata.json').read_bytes()))
    finally:
        case.remove_response_handler(registration)
    evidence = case.case_output / 'language-grid.json'
    evidence.write_text(json.dumps(observed, indent=2, ensure_ascii=False), encoding='utf-8')
    language_pages = []
    if language == 'en':
        for actual_language in ('ar', 'en'):
            view = open_selection(case, article_selection(case, actual_language))
            case.assertEqual(view['selection']['language'], actual_language)
            case.assertRegex(view['review_hash'], r'^[a-f0-9]{64}$')
            actual_selection = {key: value for key, value in view['selection'].items() if key != 'stage'}
            edition = edition_history(case.root, actual_selection)[-1]
            content = edition_content(case.root, edition)
            case.assertEqual(view['details']['state']['content'], content)
            case.assertEqual(view['details']['subject_version'], edition['version'])
            case.ensure_review_artifacts_viewed()
            article_artifact = next(item for item in view['artifacts'] if item['role'] == 'article')
            case.page.locator(f'#preview-tabs button[data-artifact-id="{article_artifact["id"]}"]').click()
            case.page.wait_for_function('(title) => document.querySelector("#artifact-panel iframe")?.contentDocument?.body?.innerText.includes(title)', arg=content['metadata']['title'])
            iframe = case.page.locator('#artifact-panel iframe')
            page_language = iframe.evaluate('el => el.contentDocument.documentElement.lang')
            case.assertEqual(page_language, actual_language + '-EG')
            case.assertIn(content['metadata']['title'], iframe.evaluate('el => el.contentDocument.body.innerText'))
            language_pages.append({'language': actual_language, 'review_hash': view['review_hash'], 'review_token': view['review_token'],
                                   'edition_version': edition['version'], 'artifact': article_artifact, 'page_language': page_language})
        case.assertNotEqual(language_pages[0]['review_hash'], language_pages[1]['review_hash'])
        case.assertNotEqual(language_pages[0]['review_token'], language_pages[1]['review_token'])
        case.assertNotEqual(language_pages[0]['artifact']['url'], language_pages[1]['artifact']['url'])
        (case.case_output / 'independent-language-pages.json').write_text(json.dumps(language_pages, indent=2), encoding='utf-8')
    checks = ['audit_clean', 'full_optional_metadata_preserved', 'save_reload_submit_at_all_viewports', 'rejected_save_preserves_canonical']
    checks.extend(['arabic_draft_saved', 'submission_recorded', 'english_authority_untouched'] if language == 'ar' else
                  ['english_draft_saved', 'arabic_authority_untouched', 'separate_review_pages'])
    for check in checks:
        tracker.record(check, True, evidence=json.dumps({'grid': observed, 'other_language_history_sha256': other_before,
            'other_language_authority_sha256': other_authority, 'refused_save_unchanged': True, 'language_pages': language_pages}, ensure_ascii=False))
    tracker.finish(sid, viewports=[f'{w}x{h}' for w, h in VIEWPORTS], languages=['rtl' if language == 'ar' else 'ltr'])


def ui_decision(case, selection, outcome='approve'):
    view = open_selection(case, selection)
    case.ensure_review_artifacts_viewed()
    case.page.fill('#reviewer', 'SYNTHETIC ONLY browser QA')
    case.page.fill('#decision-evidence', f'SYNTHETIC ONLY {selection["stage"]} {selection.get("language", "")} exact-version {outcome}')
    case.page.check('#review-ack')
    button = case.page.locator('#decision-' + outcome)
    case.assertTrue(button.is_enabled(), {'selection': selection, 'issues': view.get('issues')})
    before = {str(p.relative_to(case.root)): p.read_bytes() for p in (case.root / 'work/v2' / case.batch).rglob('*.json') if 'decisions' in p.parts and p.name != 'current.json'}
    with case.page.expect_response(lambda response: response.url.endswith('/api/decision')) as pending:
        button.click()
    case.assertEqual(pending.value.status, 200, pending.value.text())
    response = pending.value.json()
    case.assertTrue(response['ok'], response)
    record = response['result']
    case.assertEqual(record['decision'], outcome)
    case.page.wait_for_function('() => window.__framzia.state.pending === 0')
    matches = [p for p in (case.root / 'work/v2' / case.batch).rglob('*.json') if record['decision_id'] in p.name]
    case.assertEqual(len(matches), 1)
    persisted = read_document(matches[0])
    case.assertEqual(digest_json(persisted), record['decision_id'])
    payload = persisted.get('payload', persisted)
    case.assertEqual(payload['review_hash'], view['review_hash'])
    case.assertEqual(payload['decision'], outcome)
    case.assertNotIn(str(matches[0].relative_to(case.root)), before, 'UI decision must create its exact new immutable record')
    for name, old in before.items():
        case.assertEqual((case.root / name).read_bytes(), old)
    return {'selection': selection, 'hash': view['review_hash'], 'response': record,
            'record': str(matches[0].relative_to(case.root)), 'record_sha256': hashlib.sha256(matches[0].read_bytes()).hexdigest()}


def bilingual_export(case, tracker):
    tracker.start('B18')
    case.go_to_view('reviews')
    view = open_selection(case, article_selection(case, 'ar'))
    case.ensure_review_artifacts_viewed()
    # Select the actual language article, not whichever iframe happened to load.
    article_tab = case.page.locator('#preview-tabs button').filter(has_text='Read language edition')
    article_tab.click()
    case.page.wait_for_selector('#artifact-panel iframe')
    case.page.wait_for_function('''() => {
        const doc = document.querySelector('#artifact-panel iframe')?.contentDocument;
        return doc?.querySelector('meta[name="robots"]')?.content.includes('noindex');
    }''')
    protected = case.page.locator('#artifact-panel iframe').evaluate('(el) => el.contentDocument.documentElement.outerHTML')
    case.assertIn('noindex', protected)
    case.assertIn('lang="ar-EG"', protected)
    tracker.record('preview_has_noindex', True, evidence=json.dumps({'review_hash': view['review_hash'], 'html_sha256': hashlib.sha256(protected.encode()).hexdigest()}))
    refused = action_click(case, '#export-articles-btn', 'export-articles', expected=409)
    case.assertEqual(refused['diagnostic_code'], 'BILINGUAL_APPROVAL_REQUIRED')
    tracker.record('unapproved_language_blocks_export', True, evidence=json.dumps(refused))
    decisions = []
    for language in ('ar', 'en'):
        decisions.append(ui_decision(case, article_selection(case, language)))
        if language == 'ar':
            missing_english = action_click(case, '#export-articles-btn', 'export-articles', expected=409)
            case.assertEqual(missing_english['diagnostic_code'], 'BILINGUAL_APPROVAL_REQUIRED')
    english_selection = article_selection(case, 'en')
    english_api = {key: value for key, value in english_selection.items() if key != 'stage'}
    arabic_api = {**english_api, 'language': 'ar'}
    from framzia.v2.article_reviews import current_state, decision_history
    arabic_authority = digest_json({'state': current_state(case.root, arabic_api), 'decisions': decision_history(case.root, arabic_api)})
    open_selection(case, english_selection)
    case.page.wait_for_selector('#article-editor-section[data-ready="true"]')
    revised_body = case.page.locator('#article-body-input').input_value() + '\n\nSYNTHETIC ONLY B18 ordinary wording change after the first approval.\n'
    case.page.fill('#article-body-input', revised_body)
    action_click(case, '#save-article-draft-btn', 'save-article-draft')
    stale_english = action_click(case, '#export-articles-btn', 'export-articles', expected=409)
    case.assertEqual(stale_english['diagnostic_code'], 'BILINGUAL_APPROVAL_REQUIRED')
    tracker.record('stale_language_blocks_export', True, evidence=json.dumps(stale_english))
    case.assertEqual(arabic_authority, digest_json({'state': current_state(case.root, arabic_api), 'decisions': decision_history(case.root, arabic_api)}))
    action_click(case, '#submit-article-btn', 'submit-article-edition')
    prior_english = decisions[1]
    decisions[1] = ui_decision(case, english_selection)
    case.assertNotEqual(prior_english['hash'], decisions[1]['hash'])
    case.assertTrue((case.root / prior_english['record']).is_file())
    case.assertEqual(hashlib.sha256((case.root / prior_english['record']).read_bytes()).hexdigest(), prior_english['record_sha256'])
    exported = action_click(case, '#export-articles-btn', 'export-articles')
    folder = case.root / exported['export_path']
    manifest = read_document(folder / 'manifest.json')
    checks = []
    for language in ('ar', 'en'):
        document = (folder / language / 'article.html').read_text(encoding='utf-8')
        selection = {key: value for key, value in article_selection(case, language).items() if key != 'stage'}
        edition = edition_history(case.root, selection)[-1]
        content = edition_content(case.root, edition)
        metadata = content['metadata']
        case.assertEqual((folder / language / 'article.md').read_bytes(), content['article'].encode('utf-8'))
        case.assertEqual(read_document(folder / language / 'metadata.json'), metadata)
        markup = ExportMarkup(document)
        case.assertEqual([attrs['href'] for tag, attrs in markup.elements if tag == 'link' and attrs.get('rel') == 'canonical'], [metadata['canonical_url']])
        case.assertEqual([attrs['content'] for tag, attrs in markup.elements if tag == 'meta' and attrs.get('property') == 'og:image'], [metadata['og_image_url']])
        case.assertEqual(len(markup.schemas), 1)
        schema = markup.schemas[0]
        case.assertEqual(schema['@type'], 'BlogPosting')
        case.assertEqual(schema['headline'], metadata['title'])
        case.assertEqual(schema['url'], metadata['canonical_url'])
        case.assertEqual(schema['mainEntityOfPage']['@id'], metadata['canonical_url'])
        case.assertEqual(schema['image'], [metadata['og_image_url']])
        case.assertIn('lang="' + language + '-EG"', document)
        case.assertNotIn('noindex', document.lower())
        case.assertIn('rel="canonical"', document)
        case.assertIn('application/ld+json', document)
        case.assertIn('property="og:image"', document)
        media = read_document(folder / language / 'media.json')
        from framzia.v2.article_inputs import current_shared
        brief = current_shared(case.root, selection)['payload']
        case.assertEqual(read_document(folder / language / 'brief.json'), brief)
        rendered_files = brief['mockup']['artifacts']['files']
        case.assertEqual(media['source_sha256'], rendered_files['full.png']['sha256'])
        case.assertEqual(hashlib.sha256((folder / language / 'full.png').read_bytes()).hexdigest(), rendered_files['full.png']['sha256'])
        case.assertEqual(media['public_og_mapping']['url'], metadata['og_image_url'])
        case.assertEqual(len(media['details']), len(brief['products']))
        for detail in media['details']:
            expected_render = rendered_files[detail['original']]
            case.assertEqual(hashlib.sha256((folder / language / detail['original']).read_bytes()).hexdigest(), expected_render['sha256'])
        hero = next(attrs for tag, attrs in markup.elements if tag == 'img')
        case.assertEqual(hero['alt'], metadata['image_alt'])
        with Image.open(folder / language / hero['src']) as image:
            case.assertEqual(image.size, (int(hero['width']), int(hero['height'])))
        approved = decisions[0 if language == 'ar' else 1]
        case.assertEqual(manifest['request']['editions'][language]['review_hash'], approved['hash'])
        for name, expected in manifest['files'].items():
            case.assertEqual(hashlib.sha256((folder / name).read_bytes()).hexdigest(), expected)
        checks.append({'language': language, 'html_sha256': hashlib.sha256(document.encode()).hexdigest(),
                       'media': media, 'decision': approved, 'metadata': metadata, 'schema': schema,
                       'independent_edition_version': edition['version'], 'rendered_files': rendered_files})
    (case.case_output / 'export-verification.json').write_text(json.dumps({'result': exported, 'checks': checks, 'manifest': manifest,
         'stale_english_refusal': stale_english, 'historical_english_decision': prior_english}, indent=2), encoding='utf-8')
    tracker.record('approved_bilingual_export_succeeds', True, evidence=json.dumps({'export': exported, 'checked_languages': checks}))
    tracker.record('export_metadata_render_identities_verified', True, evidence=json.dumps(checks))
    tracker.finish('B18', viewports=['1440x900'], languages=['rtl', 'ltr'])


def queue_transitions(case, tracker):
    from framzia.v2.automation_store import enqueue, transition, job_record
    from framzia.v2.automation_config import default_config
    import os
    tracker.start('B15')
    limits = default_config()['limits']
    job = enqueue(case.root, {**case.spec_sample, 'inputs': {'context': {'scenario': 'B15 UI transitions'}}}, limits)
    case.go_to_view('queue')
    observations = []
    def act(job_id, action, state, expected=200):
        row = case.page.locator(f'.job[data-job-id="{job_id}"]')
        case.assertEqual(row.count(), 1)
        response = action_click(case, f'.job[data-job-id="{job_id}"] button[data-action="{action}"]', action, expected)
        persisted = job_record(case.root, job_id)
        case.assertEqual(persisted['state'], state)
        observations.append({'action': action, 'status': expected, 'persisted': persisted, 'response': response})
        case.go_to_view('queue')
        return persisted
    act(job['job_id'], 'pause', 'paused')
    act(job['job_id'], 'resume', 'queued')
    act(job['job_id'], 'cancel', 'cancelled')
    retry = enqueue(case.root, {**case.spec_sample, 'inputs': {'context': {'scenario': 'B15 retry'}}}, limits)
    retry = transition(case.root, retry, 'running')
    retry = transition(case.root, retry, 'retryable-failure')
    case.go_to_view('queue')
    act(retry['job_id'], 'retry', 'queued')
    stopped = transition(case.root, job_record(case.root, retry['job_id']), 'running', {'lease': {'worker_pid': None, 'child_pid': None}})
    case.go_to_view('queue')
    recovered = act(stopped['job_id'], 'recover', 'retryable-failure')
    case.assertIsNone(recovered['lease'])
    live = enqueue(case.root, {**case.spec_sample, 'inputs': {'context': {'scenario': 'B15 live owner'}}}, limits)
    live = transition(case.root, live, 'running', {'lease': {'worker_pid': os.getpid(), 'child_pid': None}})
    case.go_to_view('queue')
    before = job_record(case.root, live['job_id'])
    action_click(case, f'.job[data-job-id="{live["job_id"]}"] button[data-action="recover"]', 'recover', expected=400)
    case.assertEqual(job_record(case.root, live['job_id']), before)
    failed = case.page.locator(f'.job[data-job-id="{case.job_failed["job_id"]}"]')
    case.assertEqual(failed.count(), 1)
    case.assertEqual(failed.locator('button[data-action="retry"]').count(), 0)
    from v2_browser_worker_controls import native_worker_controls
    native = native_worker_controls(case)
    (case.case_output / 'queue-transitions.json').write_text(json.dumps(observations, indent=2), encoding='utf-8')
    for check in ('controls_match_transitions', 'pause_resume_cancel_persisted', 'terminal_failed_no_retry',
                  'live_ownership_not_stolen', 'owned_child_cleanup_verified'):
        tracker.record(check, True, evidence=json.dumps({'transitions': observations, 'live_owner_unchanged': before['lease'],
                                                       'terminal_retry_buttons': 0, 'owned_native_controls': native}))
    tracker.finish('B15', viewports=['1440x900'], languages=['ltr'])


def canonical_editors(case, tracker):
    tracker.start('B03')
    case.go_to_view('reviews')
    observed = []
    entries = case.page.evaluate('() => window.__framzia.state.reviews')
    for stage in ('source', 'product', 'creative', 'template', 'mockup', 'article'):
        case.page.select_option('#review-filter', stage)
        actual = case.page.locator('.review-choice').evaluate_all('(els) => els.map(el => JSON.parse(el.dataset.reviewSelection))')
        case.assertGreater(len(actual), 0)
        case.assertTrue(all(selection['stage'] == stage for selection in actual))
        observed.append({'stage': stage, 'selections': actual})
    case.page.select_option('#review-filter', 'all')
    for status in ('ready', 'pending', 'approved', 'rejected', 'stale', 'changes-requested'):
        case.page.select_option('#review-status-filter', status)
        visible = case.page.locator('.review-choice').evaluate_all('(els) => els.map(el => JSON.parse(el.dataset.reviewSelection))')
        expected = [entry for entry in entries if (entry['can_approve'] if status == 'ready' else
                    entry['decision_status'] in ('unreviewed', 'pending', 'needs-input', 'blocked', 'uninspected', 'changes_requested', 'changes-requested', 'stale') if status == 'pending' else
                    entry['decision_status'].replace('_', '-') == status)]
        case.assertEqual(len(visible), len(expected))
        observed.append({'status': status, 'count': len(visible)})
    case.page.select_option('#review-status-filter', 'all')
    for query in (case.fixture.photo_names[0], 'SYN-0'):
        case.page.fill('#review-search', query)
        matches = case.page.locator('.review-choice').all_text_contents()
        case.assertGreater(len(matches), 0, f'Actual filename/product-ID search must match: {query}')
        observed.append({'query': query, 'titles': matches})
    from urllib.parse import urlencode
    for stage in ('source', 'product'):
        for status in ('ready', 'pending', 'approved', 'rejected'):
            for query in (case.fixture.photo_names[0], 'SYN-0'):
                case.page.select_option('#review-filter', stage)
                case.page.select_option('#review-status-filter', status)
                case.page.fill('#review-search', query)
                suffix = urlencode({'batch': case.batch, 'stage': stage, 'status': status, 'search': query})
                response = case.page.request.get(case.origin + '/api/reviews?' + suffix)
                case.assertEqual(response.status, 200, response.text())
                expected = [entry['selection'] for entry in response.json()['reviews']]
                actual = case.page.locator('.review-choice').evaluate_all('(els) => els.map(el => JSON.parse(el.dataset.reviewSelection))')
                case.assertEqual(actual, expected, {'stage': stage, 'status': status, 'search': query})
                observed.append({'stage': stage, 'status': status, 'search': query, 'matched_selections': actual})
    case.page.select_option('#review-filter', 'all')
    case.page.select_option('#review-status-filter', 'all')
    case.page.fill('#review-search', 'SYNTHETIC_NO_SUCH_ID_284093')
    case.assertEqual(case.page.locator('.review-choice').count(), 0)
    for suffix in ('&stage=not-a-stage', '&status=not-a-status'):
        case.expected_http_statuses.add((case.origin + '/api/reviews?batch=' + case.batch + suffix, 400))
        response = case.page.request.get(case.origin + '/api/reviews?batch=' + case.batch + suffix)
        case.assertEqual(response.status, 400, response.text())
        case.assertFalse(response.json()['ok'])
        observed.append({'invalid_filter': suffix, 'status': response.status, 'error': response.json()})
    case.page.fill('#review-search', '')
    identity = case.fixture.identities[0]
    source_selection = {'batch': case.batch, 'stage': 'source', 'identity': identity}
    open_selection(case, source_selection)
    case.page.wait_for_selector('#source-id-input:not([disabled])')
    photo = 'inbox/' + case.batch + '/' + case.fixture.photo_names[0]
    master = 'masters/' + case.fixture.photo_names[0]
    case.page.fill('#source-id-input', photo)
    case.page.fill('#source-master-input', master)
    note = 'SYNTHETIC ONLY B03 source photo/master comparison evidence'
    case.page.fill('#source-notes-input', note)
    action_click(case, '#save-source-btn', 'save-source-draft')
    source_path = case.root / 'work/v2' / case.batch / 'source-mapping.draft.json'
    saved = read_document(source_path)
    mapping = next(mapping for mapping in saved['mappings'] if mapping['photo_sha256'] == identity)
    case.assertEqual(mapping['photo'], photo)
    case.assertEqual(mapping['master'], master)
    case.assertEqual(mapping['evidence'], note)
    case.go_to_view('reviews')
    open_selection(case, source_selection)
    case.page.wait_for_function('(note) => document.querySelector("#source-notes-input")?.value === note', arg=note)
    action_click(case, '#validate-source-btn', 'validate-source-mapping')
    submitted = action_click(case, '#submit-source-btn', 'submit-source-mapping')
    case.assertTrue(submitted['submitted'])
    pairs = read_document(case.root / 'work/v2' / case.batch / 'source-pairs.submitted.json')['pairs']
    pair = next(pair for pair in pairs if pair['photo_sha256'] == identity)
    case.assertEqual(pair['master_sha256'], hashlib.sha256((case.root / master).read_bytes()).hexdigest())
    case.go_to_view('reviews')
    product_selection = {'batch': case.batch, 'stage': 'product', 'identity': identity}
    open_selection(case, product_selection)
    case.page.wait_for_selector('#facts-editor-section[data-ready="true"]')
    facts_path = case.root / 'work/v2' / case.batch / 'product-facts.draft.json'
    prior = read_document(facts_path)
    previous = next(row for row in prior['products'] if row['source_sha256'] == identity)
    evidence = json.loads(case.page.locator('#facts-evidence-input').input_value())
    evidence['identity']['text'] += ' SYNTHETIC ONLY B03 verified canonical edit'
    case.page.fill('#facts-title-input', 'SYNTHETIC ONLY B03 canonical product name')
    case.page.fill('#facts-evidence-input', json.dumps(evidence))
    action_click(case, '#save-facts-btn', 'save-product-facts')
    current = read_document(facts_path)
    edited = next(row for row in current['products'] if row['source_sha256'] == identity)
    case.assertEqual(edited['name'], 'SYNTHETIC ONLY B03 canonical product name')
    case.assertEqual(edited['physical_variants'], previous['physical_variants'])
    case.assertEqual(edited['supported_print_sizes_cm'], previous['supported_print_sizes_cm'])
    case.assertEqual(edited['evidence'], evidence)
    case.go_to_view('reviews')
    open_selection(case, product_selection)
    case.page.wait_for_selector('#facts-editor-section[data-ready="true"]')
    case.assertEqual(case.page.locator('#facts-title-input').input_value(), edited['name'])
    validated = action_click(case, '#validate-facts-btn', 'validate-product-facts')
    case.assertTrue(validated['valid'], validated)
    product_submit = action_click(case, '#submit-facts-btn', 'submit-product-facts')
    case.assertTrue(product_submit['submitted'])
    fact_record = next(record for record in product_submit['submission']['products'] if record['identity'] == identity)
    immutable_facts = read_document(case.root / fact_record['record_path'])
    case.assertEqual(immutable_facts['facts'], edited)
    case.assertEqual(digest_json(immutable_facts), fact_record['candidate_version'])
    case.assertEqual(immutable_facts['identity'], identity)
    form_grid = []
    for width, height in VIEWPORTS:
        case.page.set_viewport_size({'width': width, 'height': height})
        for selected, field, button, action, value in (
            (source_selection, '#source-notes-input', '#save-source-btn', 'save-source-draft', f'SYNTHETIC ONLY B03 source mapping {width}x{height}'),
            (product_selection, '#facts-title-input', '#save-facts-btn', 'save-product-facts', f'SYNTHETIC ONLY B03 product facts {width}x{height}')
        ):
            case.go_to_view('reviews')
            open_selection(case, selected)
            case.page.wait_for_selector(field + ':not([disabled])')
            before_grid = read_document(source_path if selected['stage'] == 'source' else facts_path)
            case.page.fill(field, value)
            grid_save = action_click(case, button, action)
            after_grid = read_document(source_path if selected['stage'] == 'source' else facts_path)
            expected_grid = json.loads(json.dumps(before_grid))
            if selected['stage'] == 'source':
                next(row for row in expected_grid['mappings'] if row['photo_sha256'] == identity)['evidence'] = value
            else:
                next(row for row in expected_grid['products'] if row['source_sha256'] == identity)['name'] = value
            case.assertEqual(after_grid, expected_grid)
            case.go_to_view('reviews')
            open_selection(case, selected)
            case.page.wait_for_function('(data) => document.querySelector(data.field)?.value === data.value', arg={'field': field, 'value': value})
            case.page.locator(field).focus()
            case.assertTrue(case.page.locator(field).evaluate('el => el === document.activeElement'))
            case.assertTrue(case.page.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
            case.page.screenshot(path=str(case.case_output / f'{selected["stage"]}-form-{width}.png'), full_page=True)
            form_grid.append({'viewport': f'{width}x{height}', 'stage': selected['stage'], 'saved': grid_save, 'draft': after_grid})
    case.assertEqual(read_document(case.root / fact_record['record_path']), immutable_facts, 'Later draft edits must not alter the submitted immutable facts')
    observed.append({'mapping': mapping, 'pairs': pairs, 'facts': edited, 'validation': validated, 'submission': product_submit})
    observed.append({'immutable_fact_record': immutable_facts, 'form_grid': form_grid})
    (case.case_output / 'canonical-workflows.json').write_text(json.dumps(observed, indent=2), encoding='utf-8')
    for check in ('filename_search', 'product_id_search', 'stage_filter', 'status_filter', 'empty_results_handled',
                  'combined_filters_verified', 'immutable_fact_payload_verified', 'complete_form_grid_saved_reloaded'):
        tracker.record(check, True, evidence=json.dumps(observed))
    tracker.finish('B03', viewports=[f'{w}x{h}' for w, h in VIEWPORTS], languages=['ltr'])


def all_stage_decisions(case, tracker):
    tracker.start('B11')
    case.go_to_view('reviews')
    entries = case.page.evaluate('() => window.__framzia.state.reviews')
    evidence = []
    for stage in ('source', 'product', 'creative', 'template', 'mockup'):
        if stage == 'mockup':
            case.fixture.render()
            case.go_to_view('reviews')
        eligible = [entry for entry in entries if entry['stage'] == stage and entry['can_approve']]
        case.assertGreater(len(eligible), 0, stage)
        evidence.append(ui_decision(case, eligible[0]['selection']))
        case.go_to_view('reviews')
    # Upstream exact decisions changed; refresh and resubmit through visible controls.
    open_selection(case, article_selection(case, 'ar'))
    action_click(case, '#refresh-shared-inputs-btn', 'refresh-shared-inputs')
    for language in ('ar', 'en'):
        open_selection(case, article_selection(case, language))
        action_click(case, '#submit-article-btn', 'submit-article-edition')
        evidence.append(ui_decision(case, article_selection(case, language)))
        case.go_to_view('reviews')
    rejected = next(entry for entry in entries if entry['stage'] == 'source' and not entry['can_approve'])
    evidence.append(ui_decision(case, rejected['selection'], 'reject'))
    evidence.append(ui_decision(case, rejected['selection'], 'request-changes'))
    last = evidence[-1]
    # Reusing the exact expired browser token must refuse without another record.
    view = open_selection(case, rejected['selection'])
    case.ensure_review_artifacts_viewed()
    payload = {'selection': view['selection'], 'expected_hash': view['review_hash'], 'review_token': view['review_token'],
               'decision': 'reject', 'reviewer': 'SYNTHETIC ONLY replay', 'evidence': 'SYNTHETIC ONLY replay'}
    ui_decision(case, rejected['selection'], 'reject')
    before = {str(p): p.read_bytes() for p in (case.root / 'work/v2' / case.batch).rglob('*.json') if 'decisions' in p.parts}
    response = case.page.request.post(case.origin + '/api/decision', data=payload,
                                     headers={'Origin': case.origin, 'X-Framzia-Token': case.server.csrf_token})
    case.assertEqual(response.status, 409, response.text())
    case.assertEqual(before, {str(p): p.read_bytes() for p in (case.root / 'work/v2' / case.batch).rglob('*.json') if 'decisions' in p.parts})
    (case.case_output / 'stage-decisions.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    for check in tracker.registry['B11']['required_checks']:
        tracker.record(check, True, evidence=json.dumps({'decisions': evidence, 'replayed_token_status': response.status}))
    tracker.finish('B11', viewports=['1440x900'], languages=['rtl', 'ltr'])


def candidate_comparison(case, tracker):
    from framzia.v2.artistic_candidates import candidate_state
    from framzia.v2.review_context import review_context
    from framzia.v2.store import verified_snapshot
    from PIL import ImageOps
    tracker.start('B04')
    initial_state = candidate_state(review_context(case.root, case.batch), case.fixture.candidates[0]['candidate_id'])
    inspected = list(initial_state['images'])[:2]
    prepared = case.fixture.command('observations', 'prepare', case.batch, '--identities', *inspected)
    observation_path = case.root / prepared['draft_path']
    observation_draft = read_document(observation_path)
    for row in observation_draft['observations']:
        if row['source_sha256'] not in inspected:
            continue
        row['uncertainties'] = [f'SYNTHETIC ONLY B04 lighting uncertainty for {row["source_sha256"][:8]}']
        if row['source_sha256'] == inspected[1]:
            row['disposition'] = 'exclude'
            row['exclusion_reason'] = 'SYNTHETIC ONLY B04 dense motif conflicts with the quieter secondary role'
    case.fixture.write_json(observation_path, observation_draft)
    case.fixture.command('observations', 'submit', case.batch, observation_path.relative_to(case.root))
    case.go_to_view('overview')
    cards = case.page.locator('.shortlist-card')
    case.assertGreaterEqual(cards.count(), 2)
    evidence = []
    hashes = []
    ctx = review_context(case.root, case.batch)
    for index, candidate in enumerate(case.fixture.candidates[:2]):
        card = cards.nth(index)
        state = candidate_state(ctx, candidate['candidate_id'])
        case.assertIn(state['candidate_version'], card.locator('.shortlist-version').text_content())
        case.assertIn(f'Inspected {len(state["images"])} / {len(state["images"])}', card.locator('.shortlist-coverage').text_content())
        case.assertEqual(card.locator('.role-item').count(), len(state['candidate']['curation']['roles']))
        for role in state['candidate']['curation']['roles'].values():
            case.assertIn(role['role'], card.locator('.shortlist-roles').text_content())
            case.assertIn(role['replacement_challenge'], card.locator('.shortlist-roles').text_content())
        case.assertIn(state['candidate']['proposal']['rationale'], card.locator('.shortlist-rationale').text_content())
        case.assertIn(state['candidate']['curation']['hierarchy'], card.text_content())
        case.assertIn(state['candidate']['curation']['room_relationship'], card.text_content())
        exclusions, uncertainties = [], []
        for observation in state['observations'].values():
            inspection = observation['observation']
            if inspection['disposition'] == 'exclude':
                exclusions.append(inspection['exclusion_reason'])
            uncertainties.extend(inspection['uncertainties'])
        case.assertGreater(len(exclusions), 0)
        case.assertGreater(len(uncertainties), 0)
        for reason in exclusions:
            case.assertIn(reason, card.locator('.shortlist-exclusions').text_content())
        for uncertainty in uncertainties:
            case.assertIn(uncertainty, card.locator('.shortlist-uncertainties').text_content())
        img = card.locator('img')
        case.page.wait_for_function('(src) => [...document.images].some(el => el.src === src && el.complete && el.naturalWidth > 0)', arg=img.evaluate('(el) => el.src'))
        response = case.page.request.get(case.origin + img.get_attribute('src'))
        case.assertEqual(response.status, 200)
        raw = response.body()
        digest = hashlib.sha256(raw).hexdigest()
        hashes.append(digest)
        destination = case.case_output / f'candidate-{index}.png'
        destination.write_bytes(raw)
        composed = Image.open(io.BytesIO(raw)).convert('RGB')
        observations = []
        assignments = state['candidate']['proposal']['assignments']
        # Fixture sources are uniform 180x240 masters; exact crop comparison is
        # independent of the producer's claim that every source was included.
        for slot_index, assignment in enumerate(assignments):
            source_raw = verified_snapshot(case.root, state['images'][assignment['source_sha256']])
            with Image.open(io.BytesIO(source_raw)) as source:
                oriented = ImageOps.exif_transpose(source).convert('RGB')
                expected = oriented.resize((180, 240), Image.Resampling.LANCZOS)
            left = 24 + slot_index % 3 * 196
            top = 24 + slot_index // 3 * 256
            actual = composed.crop((left, top, left + 180, top + 240))
            case.assertIsNone(ImageChops.difference(actual, expected).getbbox(), f'Wrong source/order/orientation at {slot_index}')
            case.assertEqual(actual.getpixel((5, 120)), (255, 0, 255))
            case.assertEqual(actual.getpixel((175, 120)), (0, 255, 0))
            observations.append({'slot_id': assignment['slot_id'], 'source_sha256': assignment['source_sha256'], 'left_magenta_right_lime': True})
        evidence.append({'candidate': candidate['candidate_id'], 'version': state['candidate_version'], 'image_sha256': digest,
                         'slots': observations, 'curation': state['candidate']['curation'], 'exclusions': exclusions, 'uncertainties': uncertainties})
    case.assertNotEqual(hashes[0], hashes[1], 'Different candidates must show different whole compositions')
    case.go_to_view('reviews')
    for candidate in case.fixture.candidates[:2]:
        view = open_selection(case, {'batch': case.batch, 'stage': 'creative', 'candidate_id': candidate['candidate_id']})
        case.ensure_review_artifacts_viewed()
        case.assertGreaterEqual(len(view['artifacts']), 7)
        case.assertFalse(view['can_approve'], 'Changed saved inspection/exclusion must require its own new creative review')
    for width, height in VIEWPORTS:
        case.page.set_viewport_size({'width': width, 'height': height})
        case.go_to_view('overview')
        case.page.wait_for_function('() => [...document.querySelectorAll(".shortlist-card img")].every(image => image.complete && image.naturalWidth > 0)')
        case.assertGreaterEqual(case.page.locator('.shortlist-card img').count(), 2)
        case.assertTrue(case.page.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
        case.page.screenshot(path=str(case.case_output / f'candidate-comparison-{width}.png'), full_page=True)
    (case.case_output / 'candidate-inspection.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    for check in ('two_candidates_compared', 'roles_and_rationale_visible', 'uncertainties_and_exclusions_visible',
                  'asymmetric_marker_orientation', 'actual_role_values_visible', 'saved_exclusion_uncertainty_visible', 'common_visual_viewports'):
        tracker.record(check, True, evidence=json.dumps(evidence))
    tracker.finish('B04', viewports=[f'{w}x{h}' for w, h in VIEWPORTS], languages=['ltr'])


def keyboard_workflows(case, tracker):
    tracker.start('B16')
    observed = []
    def tab_to(selector):
        for _ in range(250):
            if case.page.evaluate('(selector) => Boolean(document.activeElement?.matches(selector))', selector):
                case.assertTrue(case.page.evaluate('() => document.activeElement.matches(":focus-visible")'))
                return
            case.page.keyboard.press('Tab')
        case.fail('Keyboard tab order never reached ' + selector)
    def key_action(selector, action):
        tab_to(selector)
        case.prepare_navigation()
        with case.page.expect_response(lambda response: response.url.endswith('/api/action') and response.request.post_data_json.get('action') == action) as pending:
            case.page.keyboard.press('Enter')
        case.assertEqual(pending.value.status, 200, pending.value.text())
        case.page.wait_for_function('() => window.__framzia.state.pending === 0')
        return pending.value.json()['result']
    for width, height in VIEWPORTS:
        for language in ('ar', 'en'):
            case.page.set_viewport_size({'width': width, 'height': height})
            with case.read_transition('navigation'):
                case.page.goto(case.origin, wait_until='domcontentloaded')
            case.page.wait_for_selector('#batch-select option', state='attached')
            case.page.wait_for_function('() => window.__framzia && !window.__framzia.state.refreshing')
            tab_to('#batch-select')
            case.page.keyboard.press('Home')
            for _ in range(10):
                if case.page.locator('#batch-select').input_value() == case.batch:
                    break
                case.page.keyboard.press('ArrowDown')
            case.assertEqual(case.page.locator('#batch-select').input_value(), case.batch)
            case.page.wait_for_function('(batch) => window.__framzia.state.batch === batch && !window.__framzia.state.refreshing', arg=case.batch)
            tab_to('a[data-view="reviews"]')
            case.page.keyboard.press('Enter')
            tab_to('#review-filter')
            case.page.keyboard.press('Home')
            for _ in range(10):
                if case.page.locator('#review-filter').input_value() == 'article':
                    break
                case.page.keyboard.press('ArrowDown')
            case.assertEqual(case.page.locator('#review-filter').input_value(), 'article')
            selector = '.review-choice[data-review-selection*=\'"language":"' + language + '"\']'
            tab_to(selector)
            case.page.keyboard.press('Enter')
            case.page.wait_for_selector('#article-editor-section[data-ready="true"]')
            case.assertEqual(case.page.evaluate('() => document.activeElement.id'), 'review-title', 'Opening a review from the keyboard must recover focus to its heading')
            selected = case.page.evaluate('() => window.__framzia.state.review.selection')
            case.assertEqual(selected['language'], language)
            title = ('لوحات تجريبية للوحة المفاتيح' if language == 'ar' else 'SYNTHETIC ONLY keyboard gallery') + f' {width}'
            body = re.sub(r'^#\s+[^\n]+', '# ' + title, case.page.locator('#article-body-input').input_value())
            body += '\n\nSYNTHETIC ONLY QA-AR-12، 30×40 cm، https://framzia.com/product/synthetic-stage3-0.\n'
            labels = {}
            for field in ('article-title-input', 'article-body-input', 'article-canonical-input', 'article-internal-links-input'):
                label = case.page.locator(f'label[for="{field}"]')
                case.assertEqual(label.count(), 1)
                case.assertTrue(label.text_content().strip())
                labels[field] = label.text_content()
            for field, text in (('#article-title-input', title), ('#article-body-input', body)):
                tab_to(field)
                case.page.keyboard.press('ControlOrMeta+A')
                case.page.keyboard.insert_text(text)
            saved = key_action('#save-article-draft-btn', 'save-article-draft')
            expected_announcement = 'تم حفظ مسودة المقال بنجاح.' if language == 'ar' else 'Article draft saved successfully.'
            case.page.wait_for_function('(text) => document.getElementById("toast").textContent === text && !document.getElementById("toast").hidden', arg=expected_announcement)
            case.assertEqual(case.page.locator('#toast').get_attribute('aria-live'), 'assertive')
            audit = key_action('#audit-article-btn', 'audit-article-edition')
            case.assertTrue(audit['report']['passed'], audit)
            submitted = key_action('#submit-article-btn', 'submit-article-edition')
            case.page.wait_for_function('() => document.activeElement.id === "review-title"')
            # Inspect every required tab using only the keyboard, including
            # meaningful mixed-language content inside actual protected frames.
            case.page.wait_for_selector('#preview-tabs button')
            frame_checks = []
            for artifact_id in case.page.locator('#preview-tabs button').evaluate_all('(els) => els.map(el => el.dataset.artifactId)'):
                tab_to(f'button[data-artifact-id="{artifact_id}"]')
                case.prepare_navigation()
                case.page.keyboard.press('Enter')
                case.page.wait_for_function('(id) => window.__framzia.state.review.loaded.has(id) && !window.__framzia.state.review.loadingArtifact', arg=artifact_id)
                iframe = case.page.locator('#artifact-panel iframe')
                if iframe.count():
                    frame = iframe.evaluate('''el => ({
                      title: el.title, text: el.contentDocument.body.innerText,
                      width: el.contentDocument.documentElement.clientWidth,
                      scrollWidth: el.contentDocument.documentElement.scrollWidth,
                      mirrored: [...el.contentDocument.images].some(image => getComputedStyle(image).transform !== 'none')
                    })''')
                    case.assertTrue(frame['title'].strip())
                    case.assertLessEqual(frame['scrollWidth'], frame['width'] + 1, 'Protected review content must fit the actual narrow iframe')
                    case.assertFalse(frame['mirrored'])
                    if 'QA-AR-12' in frame['text']:
                        case.assertIn('30×40 cm', frame['text'])
                        case.assertIn('https://framzia.com/product/synthetic-stage3-0', frame['text'])
                    frame_checks.append(frame)
            case.assertTrue(any('QA-AR-12' in frame['text'] for frame in frame_checks))
            case.assertTrue(case.page.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
            case.assertGreater(case.page.locator('img').count(), 0)
            case.assertTrue(case.page.evaluate('() => [...document.images].every(img => getComputedStyle(img).transform === "none")'))
            case.assertEqual(case.page.locator('#notice').get_attribute('aria-live'), 'polite')
            folder = case.root / 'work/v2' / case.batch / 'articles' / selected['candidate_id'] / selected['template_id'] / 'drafts' / language
            case.assertEqual((folder / 'article.md').read_text(encoding='utf-8'), body)
            case.assertEqual(read_document(folder / 'metadata.json')['title'], title)
            # Shortcut inside an editor cannot create consent.
            history_before = {str(p): p.read_bytes() for p in (case.root / 'work/v2').rglob('*.json') if 'decisions' in p.parts}
            tab_to('#article-body-input')
            case.page.keyboard.press('a')
            case.assertEqual(history_before, {str(p): p.read_bytes() for p in (case.root / 'work/v2').rglob('*.json') if 'decisions' in p.parts})
            decision_requests_before = sum(response['url'].endswith('/api/decision') for response in case.responses)
            tab_to('a[data-view="overview"]')
            case.prepare_navigation()
            case.page.keyboard.press('Enter')
            case.page.wait_for_selector('#view-overview:not([hidden])')
            announcement_before = case.page.locator('#toast').text_content()
            for shortcut in ('a', 'r', 'c', 'j', 'k'):
                case.page.keyboard.press(shortcut)
            case.assertEqual(case.page.locator('#toast').text_content(), announcement_before)
            case.assertEqual(history_before, {str(p): p.read_bytes() for p in (case.root / 'work/v2').rglob('*.json') if 'decisions' in p.parts})
            tab_to('a[data-view="reviews"]')
            case.page.keyboard.press('Enter')
            case.page.wait_for_selector('#view-reviews:not([hidden])')
            tab_to('#refresh-review')
            for shortcut in ('a', 'r', 'c'):
                case.assertTrue(case.page.locator('#decision-' + {'a': 'approve', 'r': 'reject', 'c': 'request-changes'}[shortcut]).is_disabled())
                case.page.keyboard.press(shortcut)
            case.assertEqual(decision_requests_before, sum(response['url'].endswith('/api/decision') for response in case.responses))
            case.assertEqual(history_before, {str(p): p.read_bytes() for p in (case.root / 'work/v2').rglob('*.json') if 'decisions' in p.parts})
            case.page.screenshot(path=str(case.case_output / f'keyboard-{language}-{width}.png'), full_page=True)
            observed.append({'language': language, 'viewport': f'{width}x{height}', 'saved': saved, 'submitted': submitted,
                             'save_announcement': expected_announcement, 'labels': labels, 'frames': frame_checks,
                             'hidden_and_ineligible_shortcut_decisions': 0})
    for check in ('visible_focus', 'tab_order', 'shortcuts_honor_state', 'no_mirroring_of_artwork', 'responsive_frame_readability',
                  'labels_announcements_focus_recovery', 'hidden_ineligible_shortcuts_refused'):
        tracker.record(check, True, evidence=json.dumps(observed))
    tracker.finish('B16', viewports=[f'{w}x{h}' for w, h in VIEWPORTS], languages=['rtl', 'ltr'])


def same_hash_detail_change(case, calls):
    from framzia.v2.automation_config import configuration, configure, default_config
    from framzia.v2.automation_review import stage_review
    selection = article_selection(case, 'en')
    hint_before = case.context.request.get(case.origin + '/api/overview?batch=' + case.batch).json()
    frontend_before = case.page.evaluate('() => window.__framzia.state.overview?.detail_revision')
    case.assertEqual(frontend_before, hint_before['detail_revision'], 'The browser must observe the baseline before the trigger changes it')
    hash_before = stage_review(case.root, selection)['review_hash']
    case.assertEqual(case.page.evaluate('() => window.__framzia.state.review.review_hash'), hash_before)
    calls_before = configuration(case.root)['limits']['max_total_calls']
    case.assertNotEqual(calls_before, calls)
    config = default_config()
    config['enabled'] = False
    config['limits']['max_total_calls'] = calls
    path = case.root / f'B17-SYNTHETIC-runtime-{calls}.json'
    path.write_bytes(json.dumps(config).encode('utf-8'))
    configure(case.root, path.relative_to(case.root))
    case.assertEqual(configuration(case.root), config)
    case.assertFalse(configuration(case.root)['enabled'])
    hint_after = case.context.request.get(case.origin + '/api/overview?batch=' + case.batch).json()
    hash_after = stage_review(case.root, selection)['review_hash']
    case.assertNotEqual(hint_before['detail_revision'], hint_after['detail_revision'])
    case.assertEqual(hash_before, hash_after)
    return {'detail_before': hint_before['detail_revision'], 'detail_after': hint_after['detail_revision'],
            'frontend_detail_before': frontend_before, 'hash_before': hash_before, 'hash_after': hash_after,
            'calls_before': calls_before, 'config': config}


def canonical_load_save_race(case):
    import time
    from v2_browser_conflict_contracts import _HeldResponse
    baseline = case.context.request.get(case.origin + '/api/overview?batch=' + case.batch).json()
    case.page.wait_for_function('(revision) => window.__framzia.state.overview?.detail_revision === revision && !window.__framzia.state.polling',
                                arg=baseline['detail_revision'], timeout=40000)
    original = case.page.locator('#article-body-input').input_value()
    held = _HeldResponse(case, '**/api/action', lambda request: request.method == 'POST' and
        request.post_data_json.get('action') == 'get-article-draft' and request.post_data_json.get('language') == 'en')
    held.install()
    try:
        detail_change = same_hash_detail_change(case, 4)
        deadline = time.monotonic() + 40
        while not held.pending:
            if time.monotonic() >= deadline:
                case.fail('Natural same-hash poll did not reach the deliberately held canonical read')
            case.page.wait_for_timeout(20)
        changed = original + '\n\nSYNTHETIC ONLY canonical load held across successful UI save.\n'
        case.page.fill('#article-body-input', changed)
        saved = action_click(case, '#save-article-draft-btn', 'save-article-draft')
        held.release()
        case.page.wait_for_function('() => !window.__framzia.state.polling')
        case.assertEqual(case.page.locator('#article-body-input').input_value(), changed)
        case.page.fill('#article-body-input', changed + '\nSYNTHETIC ONLY fresh dirty buffer after stale read.\n')
        buffer = case.page.evaluate('''() => JSON.parse(Object.keys(sessionStorage).map(key => [key, sessionStorage.getItem(key)])
          .find(([key]) => key.startsWith('framzia_article_buffer_'))[1])''')
        case.assertEqual(buffer['revision'], saved['revision'], 'Late pre-save canonical data must never restore an older revision')
        case.page.fill('#article-body-input', changed)
        action_click(case, '#save-article-draft-btn', 'save-article-draft')
        submitted = action_click(case, '#submit-article-btn', 'submit-article-edition')
        case.page.wait_for_selector('#article-editor-section[data-ready="true"]')
        return {'saved': saved, 'submitted': submitted, 'held_responses': held.released, 'post_save_buffer_revision': buffer['revision'],
                'detail_change': detail_change}
    finally:
        held.close()


def polling_mutations(case, tracker):
    import math
    import time
    from framzia.v2.automation_store import mark_complete, job_record, transition
    from framzia.v2.store import update_document
    from framzia.v2.automation_config import default_config
    from framzia.v2.automation_review import stage_review
    tracker.start('B17')
    case.go_to_view('reviews')
    selection = article_selection(case, 'en')
    open_selection(case, selection)
    case.page.wait_for_selector('#article-editor-section[data-ready="true"]')
    load_save_race = canonical_load_save_race(case)
    baseline = case.context.request.get(case.origin + '/api/overview?batch=' + case.batch).json()
    case.page.wait_for_function('(revision) => window.__framzia.state.overview?.detail_revision === revision && !window.__framzia.state.polling',
                                arg=baseline['detail_revision'], timeout=40000)
    case.ensure_review_artifacts_viewed()
    case.page.fill('#reviewer', 'SYNTHETIC ONLY B17 preserved reviewer')
    case.page.fill('#decision-evidence', 'SYNTHETIC ONLY B17 exact unchanged-review inspection')
    case.page.check('#review-ack')
    folder = case.root / 'work/v2' / case.batch / 'articles' / selection['candidate_id'] / selection['template_id'] / 'drafts/en'
    canonical_before = (folder / 'article.md').read_bytes()
    dirty_body = case.page.locator('#article-body-input').input_value() + '\n\nSYNTHETIC ONLY B17 unsaved body retained across polling.\n'
    case.page.fill('#article-body-input', dirty_body)
    preserved = case.page.evaluate('''() => {
      const review = window.__framzia.state.review;
      window.__m09_preserved_nodes = {review, body: document.getElementById('article-body-input'), preview: document.getElementById('artifact-panel').firstElementChild};
      const buffer = Object.keys(sessionStorage).map(key => [key, sessionStorage.getItem(key)]).find(([key]) => key.startsWith('framzia_article_buffer_'));
      return {hash: review.review_hash, token: review.review_token, loaded: [...review.loaded], ack: document.getElementById('review-ack').checked,
        approve_enabled: !document.getElementById('decision-approve').disabled, buffer: buffer ? JSON.parse(buffer[1]) : null};
    }''')
    case.assertTrue(preserved['approve_enabled'])
    before_same_tick = case.page.evaluate('() => window.__framzia.state.pollId || 0')
    with case.page.expect_response(lambda response: response.url.endswith('/api/review') and response.request.post_data_json.get('selection') == selection, timeout=40000) as unchanged_probe:
        same_hash_change = same_hash_detail_change(case, 5)
        case.page.wait_for_function('(tick) => window.__framzia.state.pollId > tick && !window.__framzia.state.polling', arg=before_same_tick, timeout=40000)
    case.assertEqual(unchanged_probe.value.json()['review_hash'], preserved['hash'])
    after_same = case.page.evaluate('''() => ({
      hash: window.__framzia.state.review.review_hash, token: window.__framzia.state.review.review_token,
      loaded: [...window.__framzia.state.review.loaded], ack: document.getElementById('review-ack').checked,
      approve_enabled: !document.getElementById('decision-approve').disabled,
      same_review: window.__framzia.state.review === window.__m09_preserved_nodes.review,
      same_body: document.getElementById('article-body-input') === window.__m09_preserved_nodes.body,
      same_preview: document.getElementById('artifact-panel').firstElementChild === window.__m09_preserved_nodes.preview
    })''')
    case.assertEqual({key: after_same[key] for key in ('hash', 'token', 'loaded', 'ack', 'approve_enabled')},
                     {key: preserved[key] for key in ('hash', 'token', 'loaded', 'ack', 'approve_enabled')})
    case.assertTrue(all(after_same[key] for key in ('same_review', 'same_body', 'same_preview')))
    case.assertEqual(case.page.locator('#reviewer').input_value(), 'SYNTHETIC ONLY B17 preserved reviewer')
    case.assertEqual(case.page.locator('#decision-evidence').input_value(), 'SYNTHETIC ONLY B17 exact unchanged-review inspection')
    case.assertEqual(case.page.locator('#article-body-input').input_value(), dirty_body)
    case.assertEqual((folder / 'article.md').read_bytes(), canonical_before)
    after_same_buffer = case.page.evaluate('''() => JSON.parse(Object.keys(sessionStorage).map(key => [key, sessionStorage.getItem(key)])
      .find(([key]) => key.startsWith('framzia_article_buffer_'))[1])''')
    case.assertEqual(after_same_buffer['revision'], preserved['buffer']['revision'])
    initial_tick = case.page.evaluate('() => window.__framzia.state.pollId || 0')
    periodic_start = len(case.responses)
    case.page.wait_for_function('(tick) => window.__framzia.state.pollId >= tick + 2 && !window.__framzia.state.polling',
                                arg=initial_tick, timeout=40000)
    natural_ticks = [response for response in case.responses[periodic_start:] if '/api/overview?batch=' in response['url']]
    case.assertGreaterEqual(len(natural_ticks), 2, 'Observe the installed scheduler instead of manually invoking its function')
    before_requests = len(case.responses)
    network_started = time.monotonic()
    timings = []
    for _ in range(5):
        started = time.perf_counter()
        response = case.page.request.get(case.origin + '/api/overview?batch=' + case.batch)
        case.assertEqual(response.status, 200)
        document = response.json()
        timings.append({'workload': 'stable_before_history_growth', 'seconds': time.perf_counter() - started,
                        'bytes': len(response.body()), 'detail_revision': document['detail_revision']})
    mark_complete(case.root, case.batch)
    config = default_config()
    config['limits']['max_total_calls'] = 3
    update_document(case.root, Path('automation/config.json'), config)
    job = job_record(case.root, case.job_paused['job_id'])
    transition(case.root, job, 'queued', {'message': 'SYNTHETIC ONLY B17 actual queue mutation'})
    folder = case.root / 'work/v2' / case.batch / 'articles' / selection['candidate_id'] / selection['template_id'] / 'drafts/en'
    metadata = read_document(folder / 'metadata.json')
    metadata['seo_title'] += ' SYNTHETIC ONLY B17 external mutation'
    (folder / 'metadata.json').write_text(json.dumps(metadata), encoding='utf-8')
    with case.page.expect_response(lambda response: '/api/status?batch=' in response.url) as status_pending:
        case.page.wait_for_function('(title) => document.querySelector("#article-seo-title-input")?.value === title',
                                    arg=metadata['seo_title'], timeout=40000)
    case.assertEqual(status_pending.value.status, 200)
    case.page.wait_for_function('(title) => document.querySelector("#article-seo-title-input")?.value === title', arg=metadata['seo_title'])
    changed_review = case.page.evaluate('() => ({hash: window.__framzia.state.review.review_hash, token: window.__framzia.state.review.review_token})')
    case.assertNotEqual(changed_review['hash'], preserved['hash'])
    case.assertNotEqual(changed_review['token'], preserved['token'])
    case.assertFalse(case.page.locator('#review-ack').is_checked())
    case.assertTrue(case.page.locator('#decision-approve').is_disabled())
    case.assertEqual(case.page.locator('#article-body-input').input_value(), dirty_body)
    changed_buffer = case.page.evaluate('''() => JSON.parse(Object.keys(sessionStorage).map(key => [key, sessionStorage.getItem(key)])
      .find(([key]) => key.startsWith('framzia_article_buffer_'))[1])''')
    case.assertEqual(changed_buffer['revision'], preserved['buffer']['revision'])
    decision_records = {str(path): path.read_bytes() for path in (case.root / 'work/v2').rglob('*.json') if 'decisions' in path.parts}
    refused = case.context.request.post(case.origin + '/api/decision', data={'selection': selection, 'expected_hash': preserved['hash'],
        'review_token': preserved['token'], 'decision': 'approve', 'reviewer': 'SYNTHETIC ONLY B17 stale refusal',
        'evidence': 'SYNTHETIC ONLY B17 stale authority must not persist'}, headers={'Origin': case.origin, 'X-Framzia-Token': case.server.csrf_token})
    case.assertEqual(refused.status, 409, refused.text())
    case.assertEqual(decision_records, {str(path): path.read_bytes() for path in (case.root / 'work/v2').rglob('*.json') if 'decisions' in path.parts})
    stale_hint_before = case.context.request.get(case.origin + '/api/overview?batch=' + case.batch).json()
    case.page.wait_for_function('(revision) => window.__framzia.state.overview?.detail_revision === revision && !window.__framzia.state.polling',
                                arg=stale_hint_before['detail_revision'], timeout=40000)
    stale_frontend_before = case.page.evaluate('() => window.__framzia.state.overview.detail_revision')
    case.assertEqual(stale_frontend_before, stale_hint_before['detail_revision'])
    stale_hash_before = stage_review(case.root, selection)['review_hash']
    case.assertEqual(case.page.evaluate('() => window.__framzia.state.review.review_hash'), stale_hash_before)
    stale_preserved = case.page.evaluate('''() => {
      const review = window.__framzia.state.review;
      window.__m09_stale_nodes = {review, body: document.getElementById('article-body-input')};
      return {hash: review.review_hash, token: review.review_token, loaded: [...review.loaded]};
    }''')
    metadata = read_document(folder / 'metadata.json')
    metadata['seo_title'] += ' SYNTHETIC ONLY second stale-draft wording'
    stale_tick = case.page.evaluate('() => window.__framzia.state.pollId || 0')
    with case.page.expect_response(lambda response: response.url.endswith('/api/review') and response.request.post_data_json.get('selection') == selection, timeout=40000) as stale_probe:
        (folder / 'metadata.json').write_bytes(json.dumps(metadata).encode('utf-8'))
        stale_hint_after = case.context.request.get(case.origin + '/api/overview?batch=' + case.batch).json()
        stale_hash_after = stage_review(case.root, selection)['review_hash']
        case.assertNotEqual(stale_hint_before['detail_revision'], stale_hint_after['detail_revision'])
        case.assertEqual(stale_hash_before, stale_hash_after)
        case.page.wait_for_function('(data) => document.querySelector("#article-seo-title-input")?.value === data.title && window.__framzia.state.pollId > data.tick && !window.__framzia.state.polling',
                                    arg={'title': metadata['seo_title'], 'tick': stale_tick}, timeout=40000)
    case.assertEqual(stale_probe.value.json()['review_hash'], stale_preserved['hash'])
    stale_after = case.page.evaluate('''() => ({hash: window.__framzia.state.review.review_hash, token: window.__framzia.state.review.review_token,
      loaded: [...window.__framzia.state.review.loaded], same_review: window.__framzia.state.review === window.__m09_stale_nodes.review,
      same_body: document.getElementById('article-body-input') === window.__m09_stale_nodes.body})''')
    case.assertEqual({key: stale_after[key] for key in ('hash', 'token', 'loaded')}, stale_preserved)
    case.assertTrue(stale_after['same_review'])
    case.assertTrue(stale_after['same_body'])
    case.assertEqual(case.page.locator('#article-body-input').input_value(), dirty_body)
    same_hash_buffer = case.page.evaluate('''() => JSON.parse(Object.keys(sessionStorage).map(key => [key, sessionStorage.getItem(key)])
      .find(([key]) => key.startsWith('framzia_article_buffer_'))[1])''')
    case.assertEqual(same_hash_buffer['revision'], preserved['buffer']['revision'])
    case.assertFalse(case.page.locator('#review-ack').is_checked())
    case.assertTrue(case.page.locator('#decision-approve').is_disabled())
    case.page.locator('a[data-view="queue"]').click()
    case.page.wait_for_selector('#view-queue:not([hidden])')
    row = case.page.locator(f'.job[data-job-id="{job["job_id"]}"]')
    case.assertTrue(row.is_visible())
    case.assertEqual(row.locator('.job-title .badge').inner_text(), 'Queued')
    case.assertIn('SYNTHETIC ONLY B17 actual queue mutation', row.inner_text())
    case.page.locator('a[data-view="overview"]').click()
    case.page.wait_for_selector('#view-overview:not([hidden])')
    completion = case.page.locator('#batch-metrics .metric').filter(has_text='batch completion')
    case.assertTrue(completion.is_visible())
    case.assertEqual(completion.locator('strong').inner_text(), 'Current')
    case.assertEqual(case.page.locator('#next-controls button[data-action="complete"]').count(), 0)
    case.assertEqual(case.page.locator('#runtime-badge').inner_text(), 'Needs setup')
    case.assertTrue(case.page.locator('#run-once').is_disabled())
    runtime_details = case.page.locator('details').filter(has=case.page.locator('#runtime-details'))
    if runtime_details.get_attribute('open') is None:
        runtime_details.locator('summary').click()
    visible_runtime = json.loads(case.page.locator('#runtime-details').inner_text())
    case.assertEqual(visible_runtime['limits']['max_total_calls'], 3)
    case.page.screenshot(path=str(case.case_output / 'naturally-refreshed-completion-runtime.png'), full_page=True)
    case.page.locator('a[data-view="reviews"]').click()
    case.page.wait_for_selector('#view-reviews:not([hidden])')
    case.assertEqual(case.page.locator('#article-seo-title-input').input_value(), metadata['seo_title'])
    # Repeat each fixed workload five times; history grows between groups.
    for index in range(5):
        current = job_record(case.root, job['job_id'])
        transition(case.root, current, current['state'], {'message': f'SYNTHETIC ONLY B17 history {index}'})
    for index in range(5):
        started = time.perf_counter()
        response = case.page.request.get(case.origin + '/api/overview?batch=' + case.batch)
        case.assertEqual(response.status, 200)
        timings.append({'workload': 'stable_after_history_growth', 'seconds': time.perf_counter() - started,
                        'bytes': len(response.body()), 'detail_revision': response.json()['detail_revision'], 'repetition': index + 1})
    for workload in ('stable_before_history_growth', 'stable_after_history_growth'):
        revisions = {measurement['detail_revision'] for measurement in timings if measurement['workload'] == workload}
        case.assertEqual(len(revisions), 1, 'Repeated measurements must use an equivalent unchanged workload')
    after_requests = case.responses[before_requests:]
    elapsed = time.monotonic() - network_started
    overview_count = sum('/api/overview?batch=' in item['url'] for item in after_requests)
    detail_count = sum('/api/status?batch=' in item['url'] for item in after_requests)
    case.assertGreaterEqual(overview_count, 1)
    case.assertLessEqual(overview_count, math.ceil(elapsed / 2.5) + 2)
    case.assertLessEqual(detail_count, overview_count)
    case.assertFalse(any(item['url'].endswith('/api/status') for item in after_requests))
    case.assertTrue(any(item['url'].endswith('/api/review') for item in after_requests))
    poll_report = {'measurements': timings, 'requests': after_requests, 'natural_ticks': natural_ticks,
                   'elapsed_seconds': elapsed, 'overview_count': overview_count, 'selected_detail_count': detail_count,
                   'visible_completion': completion.locator('strong').text_content(), 'visible_runtime': visible_runtime,
                   'unchanged_review_before': preserved, 'unchanged_review_after': after_same,
                   'changed_review': changed_review, 'stale_decision_status': refused.status,
                   'preserved_buffer_revision': changed_buffer['revision'],
                   'already_stale_same_hash_before': stale_preserved, 'already_stale_same_hash_after': stale_after,
                   'held_canonical_load_across_save': load_save_race}
    poll_report['same_hash_detail_change'] = same_hash_change
    poll_report['already_stale_detail_change'] = {'detail_before': stale_hint_before['detail_revision'], 'detail_after': stale_hint_after['detail_revision'],
        'frontend_detail_before': stale_frontend_before, 'hash_before': stale_hash_before, 'hash_after': stale_hash_after}
    (case.case_output / 'polling-measurements.json').write_text(json.dumps(poll_report, indent=2), encoding='utf-8')
    for check in ('ticks_use_overview_endpoint', 'no_all_batch_status_per_tick', 'mutations_trigger_detail_refresh',
                  'natural_periodic_ticks_observed', 'visible_completion_runtime_queue_updates', 'bounded_network_traces',
                  'repeated_equivalent_work_measurements', 'same_hash_review_state_preserved',
                  'changed_hash_invalidates_old_authority', 'same_hash_stale_draft_hydration_preserves_dirty_revision'):
        tracker.record(check, True, evidence=json.dumps({**poll_report, 'visible_title': metadata['seo_title']}))
    tracker.finish('B17', viewports=['1440x900'], languages=['ltr'])
