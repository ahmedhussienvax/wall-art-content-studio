"""Actual shared-input, exact-media readiness and refusal browser contracts."""
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from framzia.storage import digest_json
from framzia.v2.article_inputs import current_shared
from framzia.v2.article_reviews import decision_history, language_status
from framzia.v2.article_versions import edition_history
from framzia.v2.store import read_document
from framzia.v2.review_context import review_context
from v2_browser_contracts import action_click, article_selection, open_selection, ui_decision


def api_selection(selection):
    return {key: value for key, value in selection.items() if key != 'stage'}


def history(case):
    base = case.root / 'work/v2' / case.batch
    return {str(path.relative_to(base)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in base.rglob('*.json') if ('decisions' in path.parts or 'wall-decisions' in path.parts)
            and 'reviews' not in path.parts}


def refused_decision(case, view, decision='reject'):
    response = case.context.request.post(case.origin + '/api/decision', data={
        'selection': view['selection'], 'review_token': view['review_token'], 'expected_hash': view['review_hash'],
        'decision': decision, 'reviewer': 'SYNTHETIC ONLY media QA', 'evidence': 'SYNTHETIC ONLY refused media negative test'},
        headers={'Origin': case.origin, 'X-Framzia-Token': case.server.csrf_token})
    case.assertIn(response.status, (400, 409), response.text())
    body = response.json()
    case.assertFalse(body['ok'])
    return {'status': response.status, 'body': body, 'review_hash': view['review_hash'], 'selection': view['selection']}


def b08(case, tracker):
    tracker.start('B08')
    case.go_to_view('reviews')
    selected = api_selection(article_selection(case, 'ar'))
    shared_before = current_shared(case.root, selected)
    initial_decisions = [ui_decision(case, article_selection(case, language)) for language in ('ar', 'en')]
    authority_after_initial_reviews = history(case)
    before_status = {language: language_status(case.root, {**selected, 'language': language}) for language in ('ar', 'en')}
    case.assertTrue(all(status['decision_status'] == 'approved' for status in before_status.values()))
    # Canonical destination is shared alternate-language authority, unlike an ordinary wording edit.
    open_selection(case, article_selection(case, 'ar'))
    case.page.wait_for_selector('#article-editor-section[data-ready="true"]')
    case.page.fill('#article-slug-input', 'synthetic-b08-gallery')
    case.page.fill('#article-canonical-input', 'https://framzia.com/ar/synthetic-b08-gallery/')
    action_click(case, '#save-article-draft-btn', 'save-article-draft')
    canonical_status = {language: language_status(case.root, {**selected, 'language': language}) for language in ('ar', 'en')}
    case.assertTrue(all(status['decision_status'] != 'approved' for status in canonical_status.values()), canonical_status)
    # Edit real source mapping and canonical fact evidence in their rendered editors.
    identity = case.fixture.identities[0]
    mapped_before = {(pair['photo_sha256'], pair['master_sha256'])
                     for pair in review_context(case.root, case.batch).source_review['proposals']}
    source_selection = {'batch': case.batch, 'stage': 'source', 'identity': identity}
    case.go_to_view('reviews')
    open_selection(case, source_selection)
    case.page.wait_for_selector('#source-id-input:not([disabled])')
    case.page.fill('#source-id-input', f'inbox/{case.batch}/{case.fixture.photo_names[0]}')
    case.page.fill('#source-master-input', f'masters/{case.fixture.photo_names[0]}')
    case.page.fill('#source-notes-input', 'SYNTHETIC ONLY B08 changed mapping provenance; same exact supplied master')
    action_click(case, '#save-source-btn', 'save-source-draft')
    source_validation = action_click(case, '#validate-source-btn', 'validate-source-mapping')
    case.assertTrue(source_validation['valid'], source_validation)
    source_submission = action_click(case, '#submit-source-btn', 'submit-source-mapping')
    pairs_after = read_document(case.root / 'work/v2' / case.batch / 'source-pairs.submitted.json')['pairs']
    case.assertEqual({(pair['photo_sha256'], pair['master_sha256']) for pair in pairs_after}, mapped_before,
                     'Changing one mapping must preserve every other existing source/master pair')
    case.go_to_view('reviews')
    open_selection(case, {'batch': case.batch, 'stage': 'product', 'identity': identity})
    case.page.wait_for_selector('#facts-editor-section[data-ready="true"]')
    facts_before = read_document(case.root / 'work/v2' / case.batch / 'product-facts.draft.json')
    evidence = json.loads(case.page.locator('#facts-evidence-input').input_value())
    evidence['identity']['text'] += ' SYNTHETIC ONLY B08 new canonical evidence revision'
    case.page.fill('#facts-evidence-input', json.dumps(evidence))
    action_click(case, '#save-facts-btn', 'save-product-facts')
    facts_validation = action_click(case, '#validate-facts-btn', 'validate-product-facts')
    case.assertTrue(facts_validation['valid'], facts_validation)
    facts_submission = action_click(case, '#submit-facts-btn', 'submit-product-facts')
    facts_after = read_document(case.root / 'work/v2' / case.batch / 'product-facts.draft.json')
    case.assertNotEqual(digest_json(facts_before), digest_json(facts_after))
    case.assertEqual([row for row in facts_before['products'] if row['source_sha256'] != identity],
                     [row for row in facts_after['products'] if row['source_sha256'] != identity])
    # A real new saved finish and actual render change the selected shared media identity.
    case.go_to_view('reviews')
    open_selection(case, {'batch': case.batch, 'stage': 'template', 'template_id': selected['template_id']})
    case.page.wait_for_selector('#submit-template-btn:not([disabled])')
    case.page.fill('#tmpl-frame-color', '#403020')
    template_submission = action_click(case, '#submit-template-btn', 'submit-template-draft')
    rendered = case.fixture.render()
    old_render = shared_before['payload']['mockup']['render_version']
    case.assertNotEqual(rendered['render_version'], old_render)
    preserved_drafts = {}
    for language in ('ar', 'en'):
        folder = case.root / 'work/v2' / case.batch / 'articles' / selected['candidate_id'] / selected['template_id'] / 'drafts' / language
        preserved_drafts[language] = {name: (folder/name).read_bytes() for name in ('article.md', 'metadata.json')}
    blocked = []
    case.go_to_view('reviews')
    for language in ('ar', 'en'):
        view = open_selection(case, article_selection(case, language))
        case.assertFalse(view['can_approve'])
        notes = case.page.locator('.review-issues').inner_text()
        case.assertIn('refresh', notes.lower())
        edition_before = edition_history(case.root, {**selected, 'language': language})
        decisions_before = decision_history(case.root, {**selected, 'language': language})
        refused = action_click(case, '#submit-article-btn', 'submit-article-edition', expected=409)
        case.assertEqual(refused['code'], 'conflict')
        case.assertEqual(refused['diagnostic_code'], 'STALE_SHARED_INPUTS')
        case.assertEqual(refused['category'], 'stale_state')
        case.assertEqual(refused['stage'], 'article')
        case.assertEqual(refused['error'], 'Shared editorial inputs changed; inspect and run brief --refresh before submitting.')
        case.assertEqual(edition_history(case.root, {**selected, 'language': language}), edition_before)
        case.assertEqual(decision_history(case.root, {**selected, 'language': language}), decisions_before)
        blocked.append({'language': language, 'review_hash': view['review_hash'], 'notes': notes, 'response': refused,
                        'edition_history_unchanged': digest_json(edition_before),
                        'decision_history_unchanged': digest_json(decisions_before)})
    case.assertEqual(current_shared(case.root, selected)['version'], shared_before['version'])
    refreshed = action_click(case, '#refresh-shared-inputs-btn', 'refresh-shared-inputs')
    shared_after = current_shared(case.root, selected)
    case.assertNotEqual(shared_before['version'], shared_after['version'])
    case.assertEqual(shared_after['payload']['mockup']['render_version'], rendered['render_version'])
    submissions = []
    for language in ('ar', 'en'):
        before = edition_history(case.root, {**selected, 'language': language})
        view = open_selection(case, article_selection(case, language))
        case.assertFalse(view['can_approve'], 'Fresh shared inputs still require affected language resubmission and upstream reviews')
        audited = action_click(case, '#audit-article-btn', 'audit-article-edition')
        case.assertTrue(audited['report']['passed'], audited)
        submitted = action_click(case, '#submit-article-btn', 'submit-article-edition')
        after = edition_history(case.root, {**selected, 'language': language})
        case.assertEqual(after[:len(before)], before)
        case.assertEqual(after[-1]['payload']['shared_version'], shared_after['version'])
        case.assertEqual(after[-1]['version'], submitted['submission']['subject_version'])
        folder = case.root / 'work/v2' / case.batch / 'articles' / selected['candidate_id'] / selected['template_id'] / 'drafts' / language
        case.assertEqual({name: (folder/name).read_bytes() for name in preserved_drafts[language]}, preserved_drafts[language])
        case.assertNotEqual(language_status(case.root, {**selected, 'language': language})['decision_status'], 'approved')
        submissions.append({'language': language, 'subject_version': after[-1]['version'], 'shared_version': after[-1]['payload']['shared_version']})
    decision_history_after_refresh = history(case)
    export_refusal = action_click(case, '#export-articles-btn', 'export-articles', expected=409)
    case.assertEqual(export_refusal['diagnostic_code'], 'BILINGUAL_APPROVAL_REQUIRED')
    case.assertEqual(export_refusal['stage'], 'article')
    case.assertEqual(export_refusal['actor'], 'owner')
    case.assertEqual(export_refusal['category'], 'review')
    case.assertIn('Bilingual export requires current ar approval', export_refusal['error'])
    case.assertEqual(history(case), decision_history_after_refresh)
    case.assertEqual(history(case), authority_after_initial_reviews,
                     'Changing, refreshing and resubmitting inputs must not create or overwrite owner decisions')
    report = {'initial_decisions': initial_decisions, 'canonical_status': canonical_status,
        'source_validation': source_validation, 'source_submission': source_submission, 'retained_source_pairs': pairs_after,
        'facts_validation': facts_validation, 'facts_submission': facts_submission,
        'template_submission': template_submission, 'render': rendered, 'blocked_before_refresh': blocked,
        'shared_before': shared_before['version'], 'shared_after': shared_after['version'], 'refreshed': refreshed,
        'submissions': submissions, 'drafts_preserved': True, 'export_refusal': export_refusal,
        'authority_after_initial_reviews': authority_after_initial_reviews, 'authority_after_resubmission': history(case),
        'upstream_and_bilingual_approval_still_required': True}
    (case.case_output/'shared-input-changes.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    for check in tracker.registry['B08']['required_checks']:
        tracker.record(check, True, evidence=json.dumps(report))
    tracker.finish('B08', viewports=['1440x900'], languages=['rtl', 'ltr'])


DECODE_GATE = """(() => {
  const nativeDecode = HTMLImageElement.prototype.decode;
  HTMLImageElement.prototype.decode = function() {
    const image = this;
    return nativeDecode.call(image).then(() => {
      const top = window.top;
      if (!top.__holdImageDecode) return;
      return new Promise(resolve => { top.__decodeWaiters.push({url: image.dataset.artifactUrl || image.src, resolve}); });
    });
  };
  if (window === window.top) { window.__holdImageDecode = false; window.__decodeWaiters = []; }
})();"""


def b09(case, tracker):
    tracker.start('B09')
    case.page.add_init_script(DECODE_GATE)
    case.go_to_view('reviews')
    held = []
    holding = [False]
    def hold_image(route):
        token = urlsplit(route.request.url).path.rsplit('/', 1)[-1]
        registered = case.server.review_session.artifacts.get(token)
        if holding[0] and registered and registered.get('review_token') and registered['media_type'].startswith('image/'):
            held.append(route)
        else:
            route.continue_()
    registration = case.register_response_handler('delayed-registered-image',
        lambda request: urlsplit(request.url).path.startswith('/artifacts/'), hold_image)
    before = history(case)
    try:
        view = open_selection(case, article_selection(case, 'en'))
        case.page.wait_for_selector('#artifact-panel[aria-busy="false"]')
        refusal = refused_decision(case, view)
        case.assertEqual(refusal['status'], 400)
        case.assertRegex(json.dumps(refusal['body']).lower(), r'required.*artifact')
        case.assertEqual(history(case), before)
        case.ensure_review_artifacts_viewed()
        case.page.fill('#reviewer', 'SYNTHETIC ONLY delayed-image QA')
        case.page.fill('#decision-evidence', 'SYNTHETIC ONLY response and decode gates independently observed')
        case.page.check('#review-ack')
        case.assertTrue(case.page.locator('#decision-approve').is_enabled())
        article_id = next(artifact['id'] for artifact in view['artifacts'] if artifact['role'] == 'article')
        holding[0] = True
        case.page.evaluate('() => { window.__holdImageDecode = true; }')
        with case.page.expect_request(lambda request: '/artifacts/' in request.url and request.resource_type == 'image'
                and case.server.review_session.artifacts.get(urlsplit(request.url).path.rsplit('/', 1)[-1], {}).get('review_token')):
            case.page.locator('#preview-tabs button').filter(has_text='Read language edition').click()
        case.page.wait_for_function("() => Boolean(document.querySelector('#artifact-panel iframe')?.contentDocument?.body?.innerText.trim())")
        case.page.evaluate("""() => {
          const frame = document.querySelector('#artifact-panel iframe');
          const proto = frame.contentWindow.HTMLImageElement.prototype;
          const nativeDecode = proto.decode;
          proto.decode = function() {
            const image = this;
            return nativeDecode.call(image).then(() => {
              if (!window.__holdImageDecode) return;
              return new Promise(resolve => window.__decodeWaiters.push({url: image.dataset.artifactUrl || image.src, resolve}));
            });
          };
        }""")
        case.assertGreater(len(held), 0)
        held_urls = [route.request.url for route in held]
        actual_required = {case.origin + artifact['url'] for artifact in view['image_bindings']}
        case.assertTrue(actual_required.intersection(held_urls), {'required': list(actual_required), 'held': held_urls})
        case.assertTrue(case.page.locator('#review-ack').is_disabled())
        case.assertTrue(case.page.locator('#decision-reject').is_disabled())
        remaining_response = case.page.evaluate('''() => window.__framzia.state.review.artifacts
            .filter(artifact => artifact.required && !window.__framzia.state.review.loaded.has(artifact.id)).map(artifact => artifact.id)''')
        case.assertEqual(remaining_response, [article_id], 'All other exact prerequisites were already inspected; only the delayed article image readiness may block')
        case.assertEqual(history(case), before)
        case.page.screenshot(path=str(case.case_output/'html-loaded-image-response-held.png'), full_page=True)
        holding[0] = False
        released = list(held)
        held.clear()
        for route in released:
            route.continue_()
        case.page.wait_for_function('() => window.__decodeWaiters.length > 0')
        waiting = case.page.evaluate('() => window.__decodeWaiters.map(waiter => waiter.url)')
        case.assertTrue(case.page.locator('#review-ack').is_disabled())
        remaining_decode = case.page.evaluate('''() => window.__framzia.state.review.artifacts
            .filter(artifact => artifact.required && !window.__framzia.state.review.loaded.has(artifact.id)).map(artifact => artifact.id)''')
        case.assertEqual(remaining_decode, [article_id], 'Native decode must be awaited even after every response has arrived')
        case.assertEqual(history(case), before)
        case.page.screenshot(path=str(case.case_output/'verified-image-decode-held.png'), full_page=True)
        case.page.evaluate('() => { window.__holdImageDecode = false; const waiters = window.__decodeWaiters.splice(0); waiters.forEach(waiter => waiter.resolve()); }')
        case.page.wait_for_selector('#review-ack:not([disabled])')
        case.page.fill('#reviewer', 'SYNTHETIC ONLY delayed-image QA')
        case.page.fill('#decision-evidence', 'SYNTHETIC ONLY response and decode gates independently observed')
        case.page.check('#review-ack')
        case.assertTrue(case.page.locator('#decision-approve').is_enabled())
        case.assertEqual(history(case), before)
        report = {'review_hash': view['review_hash'], 'required_urls': sorted(actual_required), 'held_urls': held_urls,
            'native_decode_waiters': waiting, 'backend_refusal_before_serving': refusal,
            'only_remaining_artifact_during_response': remaining_response,
            'only_remaining_artifact_during_decode': remaining_decode,
            'decision_history_before': before, 'decision_history_after': history(case), 'eligible_after_verified_decode': True}
        (case.case_output/'response-decode-gates.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        for check in tracker.registry['B09']['required_checks']:
            tracker.record(check, True, evidence=json.dumps(report))
    finally:
        holding[0] = False
        try:
            for route in list(held):
                route.abort()
        finally:
            case.remove_response_handler(registration)
    tracker.finish('B09', viewports=['1440x900'], languages=['ltr'])


def b10(case, tracker):
    tracker.start('B10')
    case.go_to_view('reviews')
    selection = {'batch': case.batch, 'stage': 'mockup', 'candidate_id': case.fixture.candidates[0]['candidate_id'],
                 'template_id': case.fixture.template['template_id']}
    before = history(case)
    observations = []
    def break_registered_images(route):
        token = urlsplit(route.request.url).path.rsplit('/', 1)[-1]
        reference = case.server.review_session.artifacts.get(token)
        if reference and reference['media_type'].startswith('image/'):
            case.expected_failed_requests.add((route.request.url, 'net::ERR_FAILED'))
            route.abort()
        else:
            route.continue_()
    registration = case.register_response_handler('broken-registered-image',
        lambda request: urlsplit(request.url).path.startswith('/artifacts/'), break_registered_images)
    try:
        unserved = open_selection(case, selection)
        case.page.wait_for_selector('#decision-form[data-stale="true"]')
        case.assertTrue(case.page.locator('#decision-reject').is_disabled())
        case.assertTrue(case.page.locator('#notice').is_visible())
        refusal = refused_decision(case, unserved)
        case.assertEqual(refusal['status'], 400)
        case.assertRegex(json.dumps(refusal['body']).lower(), r'required.*artifact')
        observations.append({'mode': 'unserved_exact_registered_images', 'refusal': refusal,
                             'notice': case.page.locator('#notice').inner_text()})
        case.assertEqual(history(case), before)
    finally:
        case.remove_response_handler(registration)
    intact = open_selection(case, selection)
    case.ensure_review_artifacts_viewed()
    full = next(artifact for artifact in intact['artifacts'] if artifact['role'] == 'full')
    path = case.server.review_session.artifacts[full['id']]['path']
    original = path.read_bytes()
    encoded = io.BytesIO()
    Image.new('RGB', (80, 60), '#ac3478').save(encoded, format='PNG')
    try:
        path.write_bytes(encoded.getvalue())
        case.expected_http_statuses.add((case.origin + full['url'], 409))
        case.page.locator('#preview-tabs button').filter(has_text='Whole composition').click()
        case.page.wait_for_selector('#decision-form[data-stale="true"]')
        case.assertTrue(case.page.locator('#decision-reject').is_disabled())
        refusal = refused_decision(case, intact)
        case.assertEqual(refusal['status'], 409)
        case.assertIn('changed', json.dumps(refusal['body']).lower())
        observations.append({'mode': 'tampered_actual_registered_file', 'artifact': full,
            'refusal': refusal, 'tampered_sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
        case.assertEqual(history(case), before)
    finally:
        path.write_bytes(original)
    # Produce a real second selected render and substitute the actual old full image for its new version.
    old_version = case.fixture.render_result['render_version']
    case.fixture.template['finish']['frame_color'] = '#6a4530'
    case.fixture.submit_template()
    new_render = case.fixture.render()
    case.assertNotEqual(new_render['render_version'], old_version)
    original_sha = hashlib.sha256(original).hexdigest()
    substituted_urls = []
    def old_version_response(route):
        token = urlsplit(route.request.url).path.rsplit('/', 1)[-1]
        reference = case.server.review_session.artifacts.get(token)
        if reference and reference['role'] == 'full' and reference['media_type'].startswith('image/'):
            substituted_urls.append(route.request.url)
            route.fulfill(status=200, content_type=reference['media_type'], body=original)
        else:
            route.continue_()
    registration = case.register_response_handler('substituted-old-render',
        lambda request: urlsplit(request.url).path.startswith('/artifacts/'), old_version_response)
    try:
        changed = open_selection(case, selection)
        target = next(artifact for artifact in changed['artifacts'] if artifact['role'] == 'full')
        case.assertNotEqual(target['sha256'], original_sha)
        case.page.wait_for_selector('#decision-form[data-stale="true"]')
        case.assertTrue(case.page.locator('#decision-reject').is_disabled())
        notice = case.page.locator('#notice').inner_text()
        case.assertIn('exact registered version', notice)
        case.assertGreater(len(substituted_urls), 0)
        refusal = refused_decision(case, changed)
        case.assertEqual(refusal['status'], 400)
        case.assertRegex(json.dumps(refusal['body']).lower(), r'required.*artifact')
        observations.append({'mode': 'real_old_render_substituted_for_new_version', 'old_render_version': old_version,
            'new_render_version': new_render['render_version'], 'expected_sha256': target['sha256'], 'substituted_sha256': original_sha,
            'urls': substituted_urls, 'notice': notice, 'refusal': refusal})
        case.assertEqual(history(case), before)
        case.page.screenshot(path=str(case.case_output/'wrong-version-image-refused.png'), full_page=True)
    finally:
        case.remove_response_handler(registration)
    # The actual provisional route must not reveal an outside hardlinked image, even valid image bytes.
    outside = case.root.parent/'SYNTHETIC-ONLY-outside-image.png'
    outside.write_bytes(encoded.getvalue())
    provisional = case.root/'work/v2/.tmp/provisional'
    provisional.mkdir(parents=True, exist_ok=True)
    os.link(outside, provisional/'outside-hardlink.png')
    rejected = case.context.request.get(case.origin+'/provisional/outside-hardlink.png')
    case.assertEqual(rejected.status, 403)
    case.assertNotEqual(rejected.body(), outside.read_bytes())
    case.assertEqual(hashlib.sha256(outside.read_bytes()).hexdigest(), hashlib.sha256(encoded.getvalue()).hexdigest())
    observations.append({'mode': 'outside_valid_image_hardlink', 'status': rejected.status, 'outside_unchanged': True})
    case.assertEqual(history(case), before)
    (case.case_output/'media-refusals.json').write_text(json.dumps({'observations': observations,
        'decision_history_before': before, 'decision_history_after': history(case)}, indent=2), encoding='utf-8')
    for check in tracker.registry['B10']['required_checks']:
        tracker.record(check, True, evidence=json.dumps(observations))
    tracker.finish('B10', viewports=['1440x900'], languages=['ltr'])
