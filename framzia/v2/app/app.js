/* Framzia's local review UI. The server owns every state transition and decision. */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const stageNames = {source: 'Artwork source', product: 'Product facts', creative: 'Artistic selection', template: 'Room template', mockup: 'Wall mockup', article: 'Article'};
  const jobNames = {observations: 'Inspect artwork', candidates: 'Develop artistic alternatives', article: 'Draft an article', 'visual-check': 'Check the composition'};
  const stateNames = {'needs-input': 'Needs input', 'needs-review': 'Needs review', 'retryable-failure': 'Retry available', failed: 'Failed', cancelled: 'Cancelled', completed: 'Completed', paused: 'Paused', running: 'Running', queued: 'Queued', pending: 'Awaiting review', approved: 'Approved', rejected: 'Rejected', 'request-changes': 'Changes requested', 'changes-requested': 'Changes requested', unreviewed: 'Awaiting review'};
  function getTabSessionId() {
    try {
      let sid = window.sessionStorage.getItem('framzia_editor_session_id');
      if (!sid) {
        sid = 'editor-session-' + Math.random().toString(36).slice(2) + Date.now().toString(36);
        window.sessionStorage.setItem('framzia_editor_session_id', sid);
      }
      return sid;
    } catch (e) {
      return 'editor-session-' + Math.random().toString(36).slice(2) + Date.now().toString(36);
    }
  }

  const state = {session_id: getTabSessionId(), csrf: '', batch: '', batches: [], status: null, overview: null, reviews: [], review: null, reviewer: '', pending: 0, refreshing: false, refreshId: 0, pollId: 0, reviewId: 0, previewId: 0, previewAbort: null, setupDraft: null, setupDraftFingerprint: '', setupDraftDirty: false};

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = String(text);
    if (className) node.className = className;
    return node;
  }

  function human(status) { return stateNames[status] || String(status || 'Not yet reviewed').replaceAll('_', ' ').replaceAll('-', ' '); }
  function message(description) {
    if (typeof description === 'string') return description;
    if (description && typeof description.message === 'string') return description.message;
    if (description && typeof description.error === 'string') return description.error;
    return description ? JSON.stringify(description) : '';
  }
  function list(collection) { return Array.isArray(collection) ? collection : []; }
  function selectionKey(selection) { return JSON.stringify(Object.keys(selection || {}).sort().map((key) => [key, selection[key]])); }
  function localeLabel(selection) { return selection?.language === 'ar' ? 'العربية · Arabic' : selection?.language === 'en' ? 'English' : ''; }
  function badge(status, text) {
    const mood = ['approved', 'completed', 'ready'].includes(status) ? 'positive' : ['failed', 'rejected', 'cancelled'].includes(status) ? 'negative' : ['needs-input', 'needs-review', 'retryable-failure', 'paused', 'blocked', 'request-changes', 'changes-requested'].includes(status) ? 'waiting' : '';
    return el('span', text || human(status), `badge ${mood}`);
  }

  function notice(text, kind = '') {
    $('notice').textContent = text;
    $('notice').className = `notice ${kind}`;
    $('notice').hidden = !text;
    $('notice').setAttribute('role', kind === 'error' ? 'alert' : 'status');
  }

  function showToast(text, type = 'info', duration = 3500) {
    const toast = $('toast');
    if (!toast) return;
    toast.textContent = text;
    toast.className = `toast ${type}`;
    toast.hidden = false;
    if (state.toastTimeout) window.clearTimeout(state.toastTimeout);
    state.toastTimeout = window.setTimeout(() => { toast.hidden = true; }, duration);
  }

  async function api(path, body) {
    const options = {credentials: 'same-origin', cache: 'no-store', redirect: 'error', headers: {'Accept': 'application/json'}};
    if (body !== undefined) {
      options.method = 'POST';
      options.headers['Content-Type'] = 'application/json';
      options.headers['X-Framzia-Token'] = state.csrf;
      options.body = JSON.stringify(body);
    }
    let response;
    try { response = await fetch(path, options); }
    catch { throw new Error('The local server could not be reached. Check that it is still running, then refresh the workspace.'); }
    let payload;
    try { payload = await response.json(); }
    catch { throw new Error('The local server returned an unreadable response. Refresh the workspace before continuing.'); }
    if (!response.ok || payload.ok === false) {
      const error = new Error(message(payload.error) || message(payload) || 'The request could not be completed.');
      error.status = response.status;
      error.code = payload.code;
      throw error;
    }
    return payload;
  }

  function showError(error, review = false) {
    if (error.status === 409) {
      if (review && state.review) invalidateReview('The reviewed version has changed. Refresh this review, inspect it again and make a new decision.');
      notice(`${error.message} ${review ? 'Refresh this review and inspect the current version before deciding again.' : 'Your existing work was preserved. Refresh the workspace and resolve the changed inputs before retrying.'}`, 'error');
    } else if (error.status === 403) {
      if (state.review) invalidateReview('This session is no longer valid. Reload the app, then reopen the review.');
      notice('This local session could not authorize the request. Reload the app and reopen the review; the action was not repeated.', 'error');
    } else notice(error.message, 'error');
  }

  function actionButton(label, action, payload = {}, style = '') {
    const button = el('button', label, `button ${style}`);
    button.type = 'button';
    button.dataset.action = action;
    button.dataset.available = 'true';
    button.disabled = state.pending > 0;
    button.addEventListener('click', () => performAction(action, payload));
    return button;
  }

  function syncBusy() {
    document.querySelectorAll('[data-action]').forEach((button) => { button.disabled = state.pending > 0 || button.dataset.available === 'false'; });
    $('batch-select').disabled = state.pending > 0 || !state.batches.length;
    $('refresh-status').disabled = state.pending > 0;
    updateDecisionControls();
  }

  async function performAction(action, payload = {}) {
    if (state.pending) return;
    state.pending += 1;
    syncBusy();
    const actions = {complete: 'Recording the completed batch inventory…', plan: 'Preparing the next steps…', 'run-once': 'Running one bounded pass. The current job may take a little time.', pause: 'Pausing…', resume: 'Resuming…', retry: 'Scheduling a retry…', cancel: 'Cancelling…', recover: 'Checking whether the interrupted job can be recovered…'};
    notice(actions[action] || 'Updating…');
    try {
      const data = await api('/api/action', {action, ...payload});
      const result = data.result;
      const outcomes = {complete: 'Batch completion recorded for the current files. Prepare the next steps when ready.', plan: 'Next steps prepared. Review the queue and any remaining inputs.', 'run-once': 'The bounded pass finished. Check its outcome in the work queue.', pause: 'Pause recorded.', resume: 'Resume recorded.', retry: 'Retry requested. Check the job for its current state.', cancel: 'Cancellation recorded.', recover: 'Recovery check finished. Check the job for its current state.'};
      notice(message(result?.message) || outcomes[action] || 'Updated.');
      await refreshWorkspace(false);
    } catch (error) { showError(error); }
    finally { state.pending -= 1; syncBusy(); }
  }

  function currentBatch() {
    if (state.overview?.batches) {
      const fromOverview = state.overview.batches.find((b) => b.batch === state.batch);
      if (fromOverview) return fromOverview;
    }
    return state.batches.find((batch) => batch.batch === state.batch);
  }
  function currentJobs() { return list(state.status?.jobs).filter((job) => !state.batch || job.batch === state.batch); }
  function batchComplete(batch) { return batch?.marked_complete === true && batch?.input_current === true; }

  function renderBatchSelect() {
    const options = state.batches.map((batch) => {
      const option = el('option', batch.batch);
      option.value = batch.batch;
      return option;
    });
    if (!options.length) { const option = el('option', 'No batches found'); option.value = ''; options.push(option); }
    $('batch-select').replaceChildren(...options);
    $('batch-select').value = state.batch;
    $('batch-select').disabled = !state.batches.length || state.pending > 0;
  }

  function renderOverview() {
    const batch = currentBatch();
    const jobs = currentJobs();
    const runtime = state.status?.runtime || {};
    const controls = $('next-controls');
    controls.replaceChildren();
    const actions = list(batch?.next_actions);
    if (!batch) {
      $('next-title').textContent = 'A place for the next collection.';
      $('next-description').textContent = 'Add a batch folder to the local inbox, finish copying its artwork, then refresh this workspace.';
    } else if (!batchComplete(batch)) {
      $('next-title').textContent = batch.marked_complete ? 'The batch has changed.' : 'Ready when the copying is finished.';
      $('next-description').textContent = batch.marked_complete ? 'New or changed files need a fresh completion marker. Finish copying, then confirm the current inventory before preparing work.' : 'Confirm that every intended file has arrived. This records the exact inventory so work can start from a complete batch.';
      controls.append(actionButton('Confirm copying is finished', 'complete', {batch: state.batch}, 'primary'));
    } else if (state.reviews.some((review) => review.decision_status !== 'approved')) {
      $('next-title').textContent = 'There is work ready for your eye.';
      $('next-description').textContent = 'Open the review table to look at each exact version, read its context and record your feedback.';
      const link = el('a', 'Open review inbox', 'button primary'); link.href = '#reviews'; controls.append(link);
      controls.append(actionButton('Prepare next steps', 'plan', {batch: state.batch}));
    } else {
      $('next-title').textContent = actions.length ? 'A little context moves things forward.' : 'Prepare the next considered step.';
      $('next-description').textContent = actions.length ? message(actions[0]) : 'The batch inventory is current. Check for unmet work and prepare the next useful steps.';
      controls.append(actionButton('Prepare next steps', 'plan', {batch: state.batch}, 'primary'));
    }
    const metrics = [
      [String(state.reviews.length), 'available reviews'],
      [String(jobs.filter((job) => !['completed', 'cancelled', 'failed'].includes(job.state)).length), 'active & waiting jobs'],
      [batch ? batchComplete(batch) ? 'Current' : 'Pending' : '—', 'batch completion']
    ];
    $('batch-metrics').replaceChildren(...metrics.map(([value, label]) => { const item = el('div', null, 'metric'); item.append(el('strong', value), el('span', label)); return item; }));
    $('runtime-badge').replaceWith(Object.assign(badge(runtime.ready ? 'ready' : 'blocked', runtime.ready ? 'Ready' : 'Needs setup'), {id: 'runtime-badge'}));
    $('runtime-description').textContent = runtime.ready ? 'The configured runtime is ready for a bounded pass through queued work.' : 'Execution is unavailable until the runtime configuration and image-capability check are ready.';
    $('runtime-issues').replaceChildren(...list(runtime.issues).map((issue) => el('li', message(issue))));
    $('runtime-details').textContent = JSON.stringify(runtime, null, 2);
    $('run-once').dataset.available = String(runtime.ready === true && !state.status?.paused);
    $('queue-toggle').textContent = state.status?.paused ? 'Resume queue' : 'Pause queue';
    $('queue-toggle').dataset.action = state.status?.paused ? 'resume' : 'pause';
    $('queue-toggle').dataset.available = 'true';
    renderNextActions(actions);
  }

  function renderNextActions(actions) {
    const target = $('next-actions');
    if (!actions.length) {
      target.replaceChildren(el('p', state.batch ? 'No next actions are recorded yet. Prepare the next steps to inspect the current batch requirements.' : 'The next batch will appear here after you add it to the inbox.', 'empty-copy'));
      return;
    }
    target.replaceChildren(...actions.map((action, index) => {
      const row = el('article', null, 'action-item');
      const copy = el('div', null, 'action-copy');
      const kind = action.kind || 'needs-input';
      copy.append(el('h3', action.title || human(kind)), el('p', message(action)));
      row.append(el('span', String(index + 1).padStart(2, '0'), 'action-index'), copy, badge(kind));
      if (action.selection) {
        const button = el('button', 'Open review', 'button small'); button.type = 'button';
        button.addEventListener('click', () => { location.hash = 'reviews'; openReview(action.selection); });
        row.append(button);
      }
      return row;
    }));
  }

  function renderReviews() {
    $('review-count').textContent = String(state.reviews.length);
    $('inbox-total').textContent = `${state.reviews.length} available`;
    const filter = $('review-filter').value;
    const statusFilter = $('review-status-filter')?.value || 'all';
    const searchQuery = ($('review-search')?.value || '').trim().toLowerCase();
    const reviews = state.reviews.filter((review) => {
      const stage = review.stage || review.selection.stage;
      if (filter !== 'all' && stage !== filter) return false;
      if (statusFilter !== 'all') {
        const st = (review.decision_status || 'unreviewed').toLowerCase();
        if (statusFilter === 'ready' && !review.can_approve) return false;
        if (statusFilter === 'pending' && !['unreviewed', 'pending', 'needs-input', 'blocked', 'uninspected', 'changes_requested', 'changes-requested', 'stale'].includes(st)) return false;
        if (statusFilter === 'approved' && st !== 'approved') return false;
        if (statusFilter === 'rejected' && st !== 'rejected') return false;
        if (statusFilter === 'changes-requested' && !['changes_requested', 'changes-requested'].includes(st)) return false;
        if (statusFilter === 'stale' && st !== 'stale') return false;
      }
      if (searchQuery) {
        const sel = review.selection || {};
        const title = (review.title || '').toLowerCase();
        const ident = (sel.identity || '').toLowerCase();
        const cand = (sel.candidate_id || '').toLowerCase();
        const tmpl = (sel.template_id || '').toLowerCase();
        const prod = (review.product_id || '').toLowerCase();
        const stg = (review.stage || sel.stage || '').toLowerCase();
        const aliases = list(review.filename_aliases).join(' ').toLowerCase();
        if (!title.includes(searchQuery) && !ident.includes(searchQuery) && !cand.includes(searchQuery) && !tmpl.includes(searchQuery) && !prod.includes(searchQuery) && !stg.includes(searchQuery) && !aliases.includes(searchQuery)) {
          return false;
        }
      }
      return true;
    });
    if (!reviews.length) {
      $('review-list').replaceChildren(el('p', filter === 'all' && statusFilter === 'all' ? 'No submitted reviews in this batch yet. Prepare the next steps to see what is needed.' : 'No reviews match the selected stage and status.', 'empty-copy'));
      return;
    }
    $('review-list').replaceChildren(...reviews.map((review) => {
      const button = el('button', null, 'review-choice'); button.type = 'button';
      const stage = review.stage || review.selection.stage;
      button.dataset.reviewStage = stage;
      button.dataset.reviewSelection = JSON.stringify(review.selection);
      button.setAttribute('aria-pressed', String(selectionKey(review.selection) === selectionKey(state.review?.selection)));
      button.append(el('p', [stageNames[stage] || human(stage), localeLabel(review.selection)].filter(Boolean).join(' / '), 'eyebrow'));
      const title = el('strong', review.title || review.selection.candidate_id || review.selection.template_id || review.selection.identity || 'Untitled review'); title.dir = 'auto'; title.lang = review.selection.language || 'en'; button.append(title);
      button.append(badge(review.decision_status));
      button.addEventListener('click', () => openReview(review.selection));
      return button;
    }));
  }

  function renderQueue() {
    const jobs = currentJobs();
    $('queue-count').textContent = String(jobs.filter((job) => !['completed', 'cancelled'].includes(job.state)).length);
    $('queue-state').replaceChildren(badge(state.status?.paused ? 'paused' : 'ready', state.status?.paused ? 'Queue paused' : 'Queue available'), el('span', state.status?.paused ? 'New jobs wait until you resume.' : 'Use Run once for a bounded pass. No background worker is started by this app.'));
    const run = actionButton('Run once', 'run-once', {}, 'small primary');
    run.dataset.available = String(state.status?.runtime?.ready === true && !state.status?.paused);
    run.disabled = state.pending > 0 || run.dataset.available === 'false';
    $('queue-state').append(run, actionButton(state.status?.paused ? 'Resume queue' : 'Pause queue', state.status?.paused ? 'resume' : 'pause', {}, 'small'));
    const filter = $('job-filter').value;
    const shown = jobs.filter((job) => filter === 'all' || (filter === 'active' ? !['completed', 'cancelled'].includes(job.state) : filter === 'failed' ? ['failed', 'retryable-failure', 'needs-input'].includes(job.state) : job.state === filter));
    const renderKey = JSON.stringify([state.batch, filter, shown]);
    if (state.queueRenderKey === renderKey && $('job-list').querySelectorAll('.job').length === shown.length) return;
    state.queueRenderKey = renderKey;
    if (!shown.length) { $('job-list').replaceChildren(el('p', jobs.length ? 'No jobs in this view.' : 'No work is queued. Prepare the next steps from the overview when the batch is complete.', 'empty-copy')); return; }
    const allowed = {queued: ['pause', 'cancel'], paused: ['resume', 'cancel'], 'retryable-failure': ['retry', 'cancel'], running: ['pause', 'cancel', 'recover'], 'needs-input': ['resume', 'cancel'], 'needs-review': ['cancel']};
    const labels = {pause: 'Pause', resume: 'Resume', retry: 'Retry', cancel: 'Cancel', recover: 'Recover stopped job'};
    $('job-list').replaceChildren(...shown.map((job) => {
      const row = el('article', null, 'job'); row.dataset.jobId = job.job_id;
      const copy = el('div'); const title = el('div', null, 'job-title'); title.append(el('h3', jobNames[job.kind] || human(job.kind)), badge(job.state));
      copy.append(title, el('p', job.message || 'No additional status message.'));
      copy.append(el('div', [job.batch, `${list(job.attempts).length} attempt${list(job.attempts).length === 1 ? '' : 's'}`, job.next_attempt_at ? `Next attempt: ${job.next_attempt_at}` : ''].filter(Boolean).join(' · '), 'job-meta'));
      if (job.state === 'needs-input') {
        copy.append(el('p', 'Compare the retained result with your current draft before resuming. Preserve both versions; comparison never overwrites either draft.', 'small-copy'));
        const compare = el('button', 'Compare retained result', 'button small');
        compare.type = 'button';
        compare.dataset.conflictJob = job.job_id;
        const comparison = el('section', null, 'job-conflict-panel');
        comparison.dataset.jobId = job.job_id;
        comparison.hidden = true;
        comparison.setAttribute('aria-live', 'polite');
        compare.addEventListener('click', async () => {
          compare.disabled = true;
          try {
            const response = await api('/api/action', {action: 'get-job-conflict', batch: job.batch, job_id: job.job_id});
            if (!row.isConnected || state.batch !== job.batch) return;
            const data = response.result || response;
            comparison.hidden = false;
            comparison.replaceChildren(el('h4', 'Retained result and current draft'), el('p', data.notice));
            comparison.dataset.ready = 'true';
            if (!data.available) return;
            comparison.append(el('p', `Job ${data.job_id} · input ${data.input_fingerprint} · runtime ${data.runtime_fingerprint}`, 'small-copy'));
            comparison.append(el('p', data.reason));
            const incoming = el('pre', data.incoming_payload.text, 'retained-incoming-payload');
            comparison.append(el('h5', 'Incoming worker payload'), incoming);
            data.targets.forEach(target => {
              const current = target.current;
              comparison.append(el('h5', target.path));
              comparison.append(el('p', `Queued hash: ${target.queued_sha256 || 'file absent'}; current hash: ${current?.sha256 || 'file absent'}; incoming hash: ${target.incoming.sha256}`, 'small-copy'));
              comparison.append(el('p', 'Current draft'), el('pre', current?.text || '(No current file)', 'retained-current-target'));
              comparison.append(el('p', 'Incoming replacement'), el('pre', target.incoming.text, 'retained-incoming-target'));
              if (current?.truncated || target.incoming.truncated) comparison.append(el('p', 'Display is limited to the first 64 KiB. Complete files remain retained; the displayed hashes bind their full bytes.', 'small-copy'));
            });
          } catch (error) { showError(error); }
          finally { compare.disabled = false; }
        });
        copy.append(compare, comparison);
      }
      const controls = el('div', null, 'job-controls');
      (allowed[job.state] || []).forEach((action) => controls.append(actionButton(labels[action], action, {job_id: job.job_id}, action === 'cancel' ? 'small danger' : 'small')));
      row.append(copy, controls);
      const details = el('details', null, 'technical'); details.append(el('summary', 'Attempts, provenance & usage'), el('pre', JSON.stringify(job, null, 2))); row.append(details);
      return row;
    }));
  }

  async function refreshWorkspace(announce = true) {
    const refreshId = ++state.refreshId;
    state.refreshing = true;
    try {
      const status = await api('/api/status');
      if (refreshId !== state.refreshId) return;
      state.batches = list(status.batches);
      state.status = status;
      if (state.batch && !state.batches.some((batch) => batch.batch === state.batch)) {
        invalidateReview('This batch is no longer available. Select a current batch and reopen its review.');
        state.batch = '';
      }
      if (!state.batch && state.batches.length) state.batch = state.batches[0].batch;
      const overviewPromise = state.batch ? api(`/api/overview?batch=${encodeURIComponent(state.batch)}`).catch(() => null) : Promise.resolve(null);
      const inboxPromise = state.batch ? api(`/api/reviews?batch=${encodeURIComponent(state.batch)}`) : Promise.resolve({reviews: []});
      const [overview, inbox] = await Promise.all([overviewPromise, inboxPromise]);
      if (refreshId !== state.refreshId) return;
      state.overview = overview;
      state.reviews = list(inbox.reviews);
      renderBatchSelect(); renderOverview(); renderReviews(); renderQueue(); renderCandidateShortlist(); syncBusy();
      if (location.hash === '#setup') { loadDiagnostics(); loadSetupDraft(); }
      $('sync-label').textContent = `Updated ${new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})}`;
      if (list(inbox.issues).length) notice(list(inbox.issues).map(message).join(' '), 'warning');
      else if (announce) notice('Workspace refreshed. An open review keeps the exact version already shown.');
    } catch (error) { $('sync-label').textContent = 'Connection needs attention'; showError(error); }
    finally { if (refreshId === state.refreshId) state.refreshing = false; }
  }

  function safeArtifact(artifact) {
    return artifact && typeof artifact.id === 'string' && typeof artifact.url === 'string' && /^\/artifacts\/[A-Za-z0-9_-]+$/.test(artifact.url) && typeof artifact.media_type === 'string';
  }

  function stopPreview() {
    state.previewId += 1;
    state.previewAbort?.abort();
    state.previewAbort = null;
  }

  async function openReview(selection, preparedReview) {
    if (state.review?.pending) return;
    const reviewId = ++state.reviewId;
    stopPreview();
    state.review = null;
    renderReviews();
    $('review-workspace').replaceChildren(el('div', 'Opening the exact review and its protected artifacts…', 'review-empty'));
    notice('');
    try {
      const review = preparedReview || await api('/api/review', {selection});
      if (reviewId !== state.reviewId) return;
      if (!/^[a-f0-9]{64}$/i.test(review.review_hash || '') || !review.review_token || selectionKey(review.selection) !== selectionKey(selection)) throw new Error('The server returned an incomplete or mismatched review. Reopen the review before making any decision.');
      const artifacts = list(review.artifacts);
      if (!artifacts.length || artifacts.some((artifact) => !safeArtifact(artifact))) throw new Error('This review has no safe registered preview. Resolve its artifacts before recording a decision.');
      state.review = {...review, selection: Object.freeze({...review.selection}), artifacts, loaded: new Set(), loadingArtifact: null, stale: false, pending: false};
      renderReview(); renderReviews();
      $('review-title').focus({preventScroll: true});
      if (window.matchMedia('(max-width: 760px)').matches) $('review-title').scrollIntoView({block: 'start'});
      const first = artifacts.find((artifact) => artifact.role === 'review') || artifacts.find((artifact) => artifact.required) || artifacts[0];
      await openArtifact(first, reviewId);
    } catch (error) {
      if (reviewId !== state.reviewId) return;
      state.review = null;
      const empty = el('div', null, 'review-empty'); empty.append(el('h2', 'This review needs attention'), el('p', error.message)); $('review-workspace').replaceChildren(empty);
      showError(error, true);
    }
  }

  async function refreshCurrentReview() {
    const displayed = state.review;
    if (!displayed || displayed.pending) return;
    const reviewId = state.reviewId;
    const selection = displayed.selection;
    const current = await api('/api/review', {selection});
    if (state.review !== displayed || state.reviewId !== reviewId || displayed.pending || state.batch !== selection.batch) return;
    if (current.review_hash === displayed.review_hash && selectionKey(current.selection) === selectionKey(selection)) {
      await $('article-editor-section')?.refreshCanonical?.();
      return;
    }
    await openReview(selection, current);
  }

  function renderReview() {
    const review = state.review;
    const stage = review.stage || review.selection.stage;
    const header = el('header', null, 'review-header');
    const heading = el('div'); heading.append(el('p', [stageNames[stage] || stage, localeLabel(review.selection)].filter(Boolean).join(' / '), 'eyebrow'));
    const title = el('h2', review.title || 'Review this version'); title.id = 'review-title'; title.tabIndex = -1; title.dir = 'auto'; title.lang = review.selection.language || 'en'; heading.append(title, badge(review.decision_status));
    const refresh = el('button', 'Refresh this review', 'button small'); refresh.id = 'refresh-review'; refresh.type = 'button'; refresh.addEventListener('click', () => openReview(review.selection));
    header.append(heading, refresh);
    const description = el('p', stage === 'article' ? 'Read the review and this language edition. Switching languages opens a separate review and decision.' : 'Look at the whole work first, then inspect the readable details. Your decision applies only to this displayed version.', 'review-description');
    const nodes = [header, description];
    if (stage === 'mockup' || stage === 'template') {
      const scaleNotice = el('div', null, 'template-scale-notice');
      const scale = review.details?.scale || 'illustrative';
      const scaleBadge = el('span', scale === 'measured' ? 'Measured installation' : 'Illustrative room geometry', 'badge waiting');
      scaleNotice.append(el('span', 'Wall geometry: '), scaleBadge);
      nodes.push(scaleNotice);
    }
    const tabs = el('div', null, 'preview-tabs'); tabs.id = 'preview-tabs'; tabs.setAttribute('role', 'group'); tabs.setAttribute('aria-label', 'Review artifacts');
    review.artifacts.forEach((artifact) => {
      const button = el('button', artifactLabel(artifact)); button.type = 'button'; button.dataset.artifactId = artifact.id; button.setAttribute('aria-pressed', 'false');
      button.addEventListener('click', () => openArtifact(artifact, state.reviewId)); tabs.append(button);
    });
    const panel = el('div', null, 'artifact-panel'); panel.id = 'artifact-panel';
    const caption = el('div', null, 'artifact-caption'); caption.id = 'artifact-caption';
    const progress = el('p', '', 'preview-state'); progress.id = 'preview-state'; progress.setAttribute('role', 'status');
    const form = buildDecisionPanel(review, stage);
    if (list(review.issues).length) {
      const issues = el('aside', null, 'review-issues'); issues.append(el('h3', review.can_approve ? 'Review notes' : 'Approval needs attention'));
      const items = el('ul'); items.append(...list(review.issues).map((issue) => el('li', message(issue)))); issues.append(items); nodes.push(issues);
    }
    nodes.push(tabs, panel, caption, progress);
    if (stage === 'article') {
      nodes.push(buildArticleEditor(review));
    } else if (stage === 'product') {
      nodes.push(buildProductFactsEditor(review));
    } else if (stage === 'source') {
      nodes.push(buildSourceMappingEditor(review));
    } else if (stage === 'template' || stage === 'mockup') {
      nodes.push(buildTemplateAuthoring(review));
    }
    nodes.push(form);
    $('review-workspace').replaceChildren(...nodes);
    updateDecisionControls();
  }

  function buildArticleEditor(review) {
    const sel = review.selection;
    const bufferKey = 'framzia_article_buffer_' + selectionKey(sel);
    let recoverableBuffer = null;
    try { recoverableBuffer = JSON.parse(sessionStorage.getItem(bufferKey) || 'null'); } catch (error) { /* Unavailable session storage leaves the live editor usable. */ }
    if (recoverableBuffer && selectionKey(recoverableBuffer.selection) !== selectionKey(sel)) recoverableBuffer = null;
    const dirtyMetadata = new Set(recoverableBuffer?.dirty_metadata || Object.keys(recoverableBuffer?.metadata || {}));
    let bodyDirty = recoverableBuffer ? recoverableBuffer.body_dirty !== false : false;
    let editorDirty = false;
    const isAr = sel.language === 'ar';
    const panel = el('section', null, 'editor-panel article-editor-panel');
    panel.id = 'article-editor-section';
    panel.dataset.ready = 'false';
    panel.dir = isAr ? 'rtl' : 'ltr';

    const h = el('h3', isAr ? 'محرر المقال وبيانات النشر (العربية)' : 'Article & SEO Metadata Editor (English)');
    panel.append(h);

    const grid = el('div', null, 'editor-grid');

    const titleGroup = el('div');
    const titleLabel = el('label', isAr ? 'عنوان المقال (Title)' : 'Article Title', 'field-label');
    titleLabel.htmlFor = 'article-title-input';
    const titleInput = el('input');
    titleInput.id = 'article-title-input';
    titleInput.placeholder = isAr ? 'أدخل عنوان المقال...' : 'Enter article title...';
    titleGroup.append(titleLabel, titleInput);

    const slugGroup = el('div');
    const slugLabel = el('label', isAr ? 'الرابط الدائم (Slug)' : 'URL Slug', 'field-label');
    slugLabel.htmlFor = 'article-slug-input';
    const slugInput = el('input');
    slugInput.id = 'article-slug-input';
    slugInput.placeholder = 'e.g. elegant-wall-gallery';
    slugGroup.append(slugLabel, slugInput);

    const metaGroup = el('div', null, 'editor-full-width');
    const metaLabel = el('label', isAr ? 'وصف الميتا (Meta Description)' : 'Meta Description', 'field-label');
    metaLabel.htmlFor = 'article-meta-desc-input';
    const metaInput = el('input');
    metaInput.id = 'article-meta-desc-input';
    metaInput.placeholder = isAr ? 'وصف جذاب لمحركات البحث (120-160 حرف)...' : 'Compelling search description (120-160 chars)...';
    metaGroup.append(metaLabel, metaInput);

    const canonGroup = el('div', null, 'editor-full-width');
    const canonLabel = el('label', 'Canonical URL', 'field-label');
    canonLabel.htmlFor = 'article-canonical-input';
    const canonInput = el('input');
    canonInput.id = 'article-canonical-input';
    canonInput.placeholder = 'https://framzia.com/articles/...';
    canonGroup.append(canonLabel, canonInput);

    const bodyGroup = el('div', null, 'editor-full-width');
    const bodyLabel = el('label', isAr ? 'محتوى المقال (Markdown Body)' : 'Article Content (Markdown Body)', 'field-label');
    bodyLabel.htmlFor = 'article-body-input';
    const bodyInput = el('textarea');
    bodyInput.id = 'article-body-input';
    bodyInput.rows = 12;
    bodyInput.dir = 'auto';
    bodyInput.placeholder = isAr ? '# العنوان الرئيسي\n\nاكتب محتوى المقال مع روابط المنتجات...' : '# Main Title\n\nWrite article content with clickable product links...';
    bodyGroup.append(bodyLabel, bodyInput);

    const seoGroup = el('div');
    const seoLabel = el('label', 'SEO Title (Page <title>)', 'field-label');
    seoLabel.htmlFor = 'article-seo-title-input';
    const seoInput = el('input');
    seoInput.id = 'article-seo-title-input';
    seoInput.placeholder = 'Search engine title...';
    seoGroup.append(seoLabel, seoInput);

    const ogGroup = el('div');
    const ogLabel = el('label', 'OG Image URL', 'field-label');
    ogLabel.htmlFor = 'article-og-image-input';
    const ogInput = el('input');
    ogInput.id = 'article-og-image-input';
    ogInput.placeholder = 'https://framzia.com/media/...';
    ogGroup.append(ogLabel, ogInput);

    const altGroup = el('div');
    const altLabel = el('label', 'Image Alt Text', 'field-label');
    altLabel.htmlFor = 'article-image-alt-input';
    const altInput = el('input');
    altInput.id = 'article-image-alt-input';
    altInput.placeholder = 'Descriptive artwork alt text...';
    altGroup.append(altLabel, altInput);

    const intentGroup = el('div');
    const intentLabel = el('label', 'Search Intent', 'field-label');
    intentLabel.htmlFor = 'article-intent-input';
    const intentInput = el('input');
    intentInput.id = 'article-intent-input';
    intentInput.placeholder = 'e.g. living room wall gallery styling';
    intentGroup.append(intentLabel, intentInput);

    const authGroup = el('div');
    const authLabel = el('label', 'Author', 'field-label');
    authLabel.htmlFor = 'article-author-input';
    const authInput = el('input');
    authInput.id = 'article-author-input';
    authInput.placeholder = 'Editorial author...';
    authGroup.append(authLabel, authInput);

    const robotsGroup = el('div');
    const robotsLabel = el('label', 'Robots Directive', 'field-label');
    robotsLabel.htmlFor = 'article-robots-input';
    const robotsInput = el('input');
    robotsInput.id = 'article-robots-input';
    robotsInput.placeholder = 'e.g. index, follow';
    robotsGroup.append(robotsLabel, robotsInput);

    const linksGroup = el('div', null, 'editor-full-width');
    const linksLabel = el('label', isAr ? 'الروابط الداخلية: رابط | النص الظاهر في المقال، لكل سطر' : 'Internal references: URL | text shown in the article, one per line', 'field-label');
    linksLabel.htmlFor = 'article-internal-links-input';
    const linksInput = el('textarea'); linksInput.id = 'article-internal-links-input'; linksInput.rows = 3; linksInput.dir = 'ltr';
    linksGroup.append(linksLabel, linksInput);
    [slugInput, canonInput, ogInput, robotsInput].forEach(input => { input.dir = 'ltr'; });
    grid.append(titleGroup, seoGroup, slugGroup, metaGroup, canonGroup, ogGroup, altGroup, intentGroup, authGroup, robotsGroup, linksGroup, bodyGroup);
    panel.append(grid);

    function linkText(links = []) {
      return links.map(link => `${link.url} | ${link.anchor}`).join('\n');
    }
    function readLinkReferences() {
      return linksInput.value.split('\n').filter(line => line.trim()).map(line => {
        const separator = line.indexOf('|');
        const url = separator < 0 ? '' : line.slice(0, separator).trim();
        const anchor = separator < 0 ? '' : line.slice(separator + 1).trim();
        if (!url || !anchor) throw new Error('Each internal reference needs its URL and the matching article text, separated by |.');
        return {url, anchor};
      });
    }

    const submittedContent = review.details?.state?.content || {};
    const subMeta = submittedContent.metadata || {};
    let loadedMetadata = {...subMeta};
    titleInput.value = subMeta.title || '';
    seoInput.value = subMeta.seo_title || '';
    slugInput.value = subMeta.slug || '';
    metaInput.value = subMeta.meta_description || '';
    canonInput.value = subMeta.canonical_url || '';
    ogInput.value = subMeta.og_image_url || '';
    altInput.value = subMeta.image_alt || '';
    intentInput.value = subMeta.intent || '';
    authInput.value = subMeta.author || '';
    robotsInput.value = subMeta.robots || '';
    linksInput.value = linkText(subMeta.internal_links);
    bodyInput.value = submittedContent.article || '';

    let currentRevision = null;
    let canonicalDraftPath = `${sel.batch}/articles/${sel.candidate_id}/${sel.template_id}/drafts/${sel.language}`;
    const leaseToken = state.session_id || ('editor-' + Math.random().toString(36).slice(2));
    const editableFields = {title: titleInput, seo_title: seoInput, slug: slugInput, meta_description: metaInput,
      canonical_url: canonInput, og_image_url: ogInput, image_alt: altInput, intent: intentInput, author: authInput, robots: robotsInput,
      internal_links: linksInput};
    const diffPanel = el('pre', '', 'small-copy');
    diffPanel.id = 'article-draft-diff';
    panel.append(diffPanel);
    function retainEditor() {
      editorDirty = true;
      const metadata = Object.fromEntries(Object.entries(editableFields).map(([key, input]) => [key, input.value]));
      recoverableBuffer = {article: bodyInput.value, metadata, revision: currentRevision, selection: sel,
        dirty_metadata: [...dirtyMetadata], body_dirty: bodyDirty};
      try { sessionStorage.setItem(bufferKey, JSON.stringify(recoverableBuffer)); } catch (error) { /* Retain the live controls if browser storage is full. */ }
      const changed = Object.keys(metadata).filter(key => metadata[key] !== (key === 'internal_links' ? linkText(subMeta.internal_links) : String(subMeta[key] || '')));
      diffPanel.textContent = JSON.stringify({language: sel.language, changed_metadata: changed,
        body_changed: bodyInput.value !== (submittedContent.article || ''), state: 'Unsaved recoverable draft'}, null, 2);
    }
    Object.entries(editableFields).forEach(([key, input]) => input.addEventListener('input', () => { dirtyMetadata.add(key); retainEditor(); }));
    bodyInput.addEventListener('input', () => { bodyDirty = true; retainEditor(); });
    if (recoverableBuffer && selectionKey(recoverableBuffer.selection) === selectionKey(sel)) {
      bodyInput.value = recoverableBuffer.article;
      Object.entries(editableFields).forEach(([key, input]) => {
        if (Object.hasOwn(recoverableBuffer.metadata, key)) input.value = recoverableBuffer.metadata[key] || '';
      });
      currentRevision = recoverableBuffer.revision;
      retainEditor();
    }

    let draftLoadId = 0;
    panel.refreshCanonical = () => {
    const loadId = ++draftLoadId;
    const reviewContext = state.review;
    const reviewGeneration = state.reviewId;
    const staleAtStart = reviewContext?.stale;
    const currentLoad = () => loadId === draftLoadId && panel.isConnected && state.review === reviewContext &&
      state.reviewId === reviewGeneration && !reviewContext?.pending && reviewContext?.stale === staleAtStart &&
      selectionKey(state.review?.selection) === selectionKey(sel);
    return api('/api/action', {
      action: 'get-article-draft',
      batch: sel.batch,
      candidate_id: sel.candidate_id,
      template_id: sel.template_id,
      language: sel.language
    }).then(res => {
      if (!currentLoad()) return;
      const resDraft = res?.result?.draft || res?.draft;
      canonicalDraftPath = res?.result?.canonical_path || res?.canonical_path || canonicalDraftPath;
      const loadedRevision = res?.result?.revision || res?.revision;
      if (resDraft) loadedMetadata = {...resDraft.metadata};
      if (!currentRevision) saveBtn.disabled = !loadedRevision;
      if (!editorDirty || !currentRevision) currentRevision = loadedRevision;
      if (resDraft) {
        if (!bodyDirty) bodyInput.value = resDraft.article || '';
        Object.entries(editableFields).forEach(([key, input]) => {
          if (!dirtyMetadata.has(key)) input.value = key === 'internal_links' ? linkText(loadedMetadata.internal_links) : String(loadedMetadata[key] ?? '');
        });
      }
      if (editorDirty) retainEditor();
      if (editorDirty && currentRevision !== loadedRevision) {
        diffPanel.textContent = 'A newer draft exists. Your recoverable edits are retained; saving requires reconciliation with that version.';
      }
      return api('/api/action', {
        action: 'acquire-draft-lease',
        path: canonicalDraftPath,
        session_id: leaseToken,
        owner_name: 'Browser Editor',
        timeout_seconds: 300,
        expected_fingerprint: currentRevision
      }).then(() => { if (currentLoad()) panel.dataset.ready = 'true'; }).catch((leaseErr) => {
        if (!currentLoad()) return;
        panel.dataset.ready = 'true';
        showToast(isAr ? `تنبيه: تعذر قفل المسودة: ${leaseErr?.message || 'المسودة مقفولة لجلسة أخرى'}` : `Draft lock warning: ${leaseErr?.message || 'Actively leased by another session'}`, 'warning');
      });
    }).catch((err) => {
      if (currentLoad()) showError(err);
    });
    };
    panel.refreshCanonical();

    const btnRow = el('div', null, 'button-row');

    function editorMetadata() {
      const metadata = {language: sel.language};
      Object.entries(editableFields).forEach(([key, input]) => {
        const value = input.value.trim();
        const optional = ['author', 'robots', 'internal_links'].includes(key);
        if (!optional || value || Object.hasOwn(loadedMetadata, key)) {
          metadata[key] = key === 'internal_links' ? readLinkReferences() : value;
        }
      });
      return metadata;
    }

    const saveBtn = el('button', isAr ? 'حفظ المسودة' : 'Save Draft', 'button primary');
    saveBtn.type = 'button';
    saveBtn.id = 'save-article-draft-btn';
    saveBtn.disabled = !currentRevision;
    saveBtn.addEventListener('click', async () => {
      if (!currentRevision) return;
      draftLoadId += 1;
      const sentValues = JSON.stringify([bodyInput.value, ...Object.values(editableFields).map(input => input.value)]);
      saveBtn.disabled = true;
      try {
        const sentMetadata = editorMetadata();
        const saveRes = await api('/api/action', {
          action: 'save-article-draft',
          batch: sel.batch,
          candidate_id: sel.candidate_id,
          template_id: sel.template_id,
          language: sel.language,
          article: bodyInput.value,
          expected_revision: currentRevision,
          lease_token: leaseToken,
          metadata: sentMetadata
        });
        if (saveRes?.result?.revision || saveRes?.revision) {
          draftLoadId += 1;
          currentRevision = saveRes?.result?.revision || saveRes?.revision;
        }
        loadedMetadata = {...loadedMetadata, ...sentMetadata};
        if (sentValues === JSON.stringify([bodyInput.value, ...Object.values(editableFields).map(input => input.value)])) {
          editorDirty = false;
          dirtyMetadata.clear();
          bodyDirty = false;
          recoverableBuffer = null;
          try { sessionStorage.removeItem(bufferKey); } catch (error) { /* Server persistence is authoritative. */ }
          diffPanel.textContent = JSON.stringify({language: sel.language, saved_revision: currentRevision,
            body_changed: bodyInput.value !== (submittedContent.article || '')}, null, 2);
        } else retainEditor();
        showToast(isAr ? 'تم حفظ مسودة المقال بنجاح.' : 'Article draft saved successfully.', 'success');
      } catch (err) {
        showError(err);
      } finally {
        saveBtn.disabled = !currentRevision;
      }
    });

    const auditBtn = el('button', isAr ? 'تدقيق المقال (Audit)' : 'Audit Edition', 'button quiet');
    auditBtn.type = 'button';
    auditBtn.id = 'audit-article-btn';
    auditBtn.addEventListener('click', async () => {
      auditBtn.disabled = true;
      try {
        const res = await api('/api/action', {
          action: 'audit-article-edition',
          batch: sel.batch,
          candidate_id: sel.candidate_id,
          template_id: sel.template_id,
          language: sel.language
        });
        renderAuditResults(res.report || res.result?.report);
      } catch (err) {
        showError(err);
      } finally {
        auditBtn.disabled = false;
      }
    });

    const submitBtn = el('button', isAr ? 'إرسال النسخة للمراجعة' : 'Submit for review', 'button');
    submitBtn.type = 'button';
    submitBtn.id = 'submit-article-btn';
    submitBtn.addEventListener('click', async () => {
      submitBtn.disabled = true;
      try {
        await api('/api/action', {
          action: 'submit-article-edition',
          batch: sel.batch,
          candidate_id: sel.candidate_id,
          template_id: sel.template_id,
          language: sel.language
        });
        showToast(isAr ? 'تم إرسال النسخة للمراجعة.' : 'Edition submitted for review.', 'success');
        await openReview(sel);
      } catch (err) {
        showError(err);
      } finally {
        submitBtn.disabled = false;
      }
    });

    const refreshBtn = el('button', isAr ? 'تحديث المدخلات المشتركة' : 'Refresh Shared Inputs', 'button quiet');
    refreshBtn.type = 'button';
    refreshBtn.id = 'refresh-shared-inputs-btn';
    refreshBtn.addEventListener('click', async () => {
      refreshBtn.disabled = true;
      try {
        await api('/api/action', {
          action: 'refresh-shared-inputs',
          batch: sel.batch,
          candidate_id: sel.candidate_id,
          template_id: sel.template_id
        });
        showToast(isAr ? 'تم تحديث المدخلات المشتركة.' : 'Shared inputs refreshed.', 'info');
        await openReview(sel);
      } catch (err) {
        showError(err);
      } finally {
        refreshBtn.disabled = false;
      }
    });

    const exportBtn = el('button', isAr ? 'تصدير النسختين المعتمدتين' : 'Export approved bilingual package', 'button quiet');
    exportBtn.id = 'export-articles-btn';
    exportBtn.type = 'button';
    const exportResult = el('p', '', 'small-copy');
    exportResult.id = 'article-export-result';
    exportBtn.addEventListener('click', async () => {
      exportBtn.disabled = true;
      try {
        const response = await api('/api/action', {action: 'export-articles', batch: sel.batch,
          candidate_id: sel.candidate_id, template_id: sel.template_id});
        exportResult.textContent = (response.result || response).export_path;
      } catch (error) { showError(error); }
      finally { exportBtn.disabled = false; }
    });
    btnRow.append(saveBtn, auditBtn, submitBtn, refreshBtn, exportBtn);
    panel.append(btnRow);
    panel.append(exportResult);

    const auditContainer = el('div', null, 'audit-panel');
    auditContainer.id = 'article-audit-results';
    auditContainer.hidden = true;
    panel.append(auditContainer);

    function renderAuditResults(report) {
      if (!report) return;
      auditContainer.hidden = false;
      const issues = report.errors || report.issues || [];
      const warnings = report.warnings || [];
      const pass = issues.length === 0;

      const head = el('div', null, 'section-heading');
      head.append(
        el('strong', isAr ? 'تقرير التدقيق والامتثال لـ SEO' : 'Audit & SEO Compliance Report'),
        badge(pass ? 'positive' : 'negative', pass ? 'Audit Passed' : `${issues.length} Issue${issues.length === 1 ? '' : 's'}`)
      );
      const listElem = el('ul', null, 'plain-list');
      issues.forEach(iss => listElem.append(el('li', iss)));
      warnings.forEach(warn => listElem.append(el('li', `[Warning] ${warn}`)));
      if (report.products) {
        listElem.append(el('li', `Products covered: ${report.products.length}`));
      }
      auditContainer.replaceChildren(head, listElem);
    }

    return panel;
  }

  function buildProductFactsEditor(review) {
    const sel = review.selection;
    const panel = el('section', null, 'editor-panel facts-editor-panel');
    panel.id = 'facts-editor-section';
    panel.dataset.ready = 'false';
    panel.append(el('h3', 'Product Facts Editor'));
    const grid = el('div', null, 'editor-grid');
    const fields = {};
    const definitions = [
      ['productId', 'facts-product-id', 'Product ID', false],
      ['title', 'facts-title-input', 'Title / Artwork Name', false],
      ['materials', 'facts-materials-input', 'Material & Medium (observed facts only)', false],
      ['sizes', 'facts-dimensions-input', 'Supported print sizes in cm (30x40, 40x30)', false],
      ['url', 'facts-url-input', 'Target Framzia Product URL', false],
      ['variants', 'facts-physical-variants-input', 'Measured physical variants (JSON)', true],
      ['optional', 'facts-optional-input', 'Other observed facts (JSON)', true],
      ['evidence', 'facts-evidence-input', 'Evidence by field: text and observed_at (JSON)', true]
    ];
    definitions.forEach(([key, id, label, multiline]) => {
      const group = el('div', null, multiline ? 'editor-full-width' : '');
      const caption = el('label', label, 'field-label');
      caption.htmlFor = id;
      const input = el(multiline ? 'textarea' : 'input');
      input.id = id;
      input.disabled = true;
      if (multiline) input.rows = key === 'evidence' ? 8 : 5;
      fields[key] = input;
      group.append(caption, input);
      grid.append(group);
    });
    panel.append(grid);
    const results = el('div', null, 'audit-panel');
    results.id = 'facts-validation-results';
    results.setAttribute('aria-live', 'polite');
    const controls = el('div', null, 'button-row');
    const buttons = {};
    let revision = null;
    let canonicalPath = null;
    let loadedFacts = null;
    let savedValues = null;
    const bufferKey = `framzia-facts:${sel.batch}:${sel.identity}`;
    const values = () => Object.fromEntries(Object.entries(fields).map(([key, input]) => [key, input.value]));
    const dirty = () => JSON.stringify(values()) !== JSON.stringify(savedValues);
    const persist = () => {
      try { sessionStorage.setItem(bufferKey, JSON.stringify({revision, values: values()})); }
      catch (error) { showToast('Browser draft recovery storage is unavailable; keep this editor open.', 'warning'); }
    };
    Object.values(fields).forEach(input => input.addEventListener('input', persist));
    function busy(active) {
      Object.values(fields).forEach(input => { input.disabled = active; });
      Object.values(buttons).forEach(button => { button.disabled = active; });
    }
    function factsFromInputs() {
      const sizes = fields.sizes.value.trim() ? fields.sizes.value.split(',').map(text => {
        const match = text.trim().match(/^(\d+(?:\.\d+)?)\s*[xX×*]\s*(\d+(?:\.\d+)?)$/);
        if (!match || Number(match[1]) <= 0 || Number(match[2]) <= 0) throw new Error(`Invalid print dimensions: ${text}`);
        return {width_cm: Number(match[1]), height_cm: Number(match[2])};
      }) : [];
      const optional = JSON.parse(fields.optional.value);
      if (fields.materials.value.trim()) optional.materials = fields.materials.value.trim();
      else delete optional.materials;
      return {...loadedFacts, product_id: fields.productId.value.trim() || null,
        name: fields.title.value.trim() || null, url: fields.url.value.trim() || null,
        supported_print_sizes_cm: sizes, physical_variants: JSON.parse(fields.variants.value),
        optional_facts: optional, evidence: JSON.parse(fields.evidence.value)};
    }
    async function save() {
      const response = await api('/api/action', {action: 'save-product-facts', batch: sel.batch,
        identity: sel.identity, expected_revision: revision, lease_token: state.session_id, facts: factsFromInputs()});
      const data = response.result || response;
      revision = data.revision;
      loadedFacts = data.facts;
      savedValues = values();
      sessionStorage.removeItem(bufferKey);
      results.replaceChildren(el('p', 'Canonical draft saved. Validate before submission.'));
    }
    async function validate() {
      if (dirty()) throw new Error('Save the current changes before validating the canonical draft.');
      const response = await api('/api/action', {action: 'validate-product-facts', batch: sel.batch, identity: sel.identity});
      const data = response.result || response;
      results.replaceChildren(el('strong', data.valid ? 'Product facts valid' : 'Product facts need correction'));
      const issues = el('ul', null, 'plain-list');
      data.issues.forEach(issue => issues.append(el('li', issue)));
      results.append(issues);
      results.dataset.valid = String(data.valid);
    }
    const operations = [
      ['save', 'save-facts-btn', 'Save Product Facts Draft', save],
      ['validate', 'validate-facts-btn', 'Validate Product Facts', validate],
      ['submit', 'submit-facts-btn', 'Submit Product Facts', async () => {
        if (dirty()) throw new Error('Save the current changes before submitting.');
        await api('/api/action', {action: 'submit-product-facts', batch: sel.batch,
          expected_revision: revision, lease_token: state.session_id});
        showToast('Product facts submitted to canonical stage.', 'success');
        await refreshWorkspace(false);
      }]
    ];
    operations.forEach(([key, id, label, operation]) => {
      const button = el('button', label, key === 'save' ? 'button primary' : 'button quiet');
      button.id = id;
      button.type = 'button';
      button.disabled = true;
      button.addEventListener('click', async () => {
        busy(true);
        try { await operation(); }
        catch (error) { persist(); showError(error); }
        finally { busy(false); }
      });
      buttons[key] = button;
      controls.append(button);
    });
    panel.append(controls, results);
    api('/api/action', {action: 'get-product-facts', batch: sel.batch, identity: sel.identity}).then(async response => {
      if (!panel.isConnected) return;
      const data = response.result || response;
      revision = data.revision;
      canonicalPath = data.canonical_path;
      loadedFacts = data.facts || {source_sha256: sel.identity, product_id: null, name: null, url: null,
        supported_print_sizes_cm: [], physical_variants: [], optional_facts: {}, evidence: {}};
      fields.productId.value = loadedFacts.product_id || '';
      fields.title.value = loadedFacts.name || '';
      fields.url.value = loadedFacts.url || '';
      fields.sizes.value = loadedFacts.supported_print_sizes_cm.map(size => `${size.width_cm}x${size.height_cm}`).join(', ');
      fields.materials.value = loadedFacts.optional_facts.materials || '';
      fields.variants.value = JSON.stringify(loadedFacts.physical_variants, null, 2);
      fields.optional.value = JSON.stringify(loadedFacts.optional_facts, null, 2);
      fields.evidence.value = JSON.stringify(loadedFacts.evidence, null, 2);
      savedValues = values();
      try {
        const buffer = JSON.parse(sessionStorage.getItem(bufferKey) || 'null');
        if (buffer) {
          Object.entries(buffer.values).forEach(([key, value]) => { if (fields[key]) fields[key].value = value; });
          revision = buffer.revision;
          results.append(el('p', 'Recovered unsaved edits. A newer canonical revision will be refused on save; preserve both versions before reconciliation.'));
        }
      } catch (error) { showToast('Stored draft recovery data is unreadable; the canonical draft remains intact.', 'warning'); }
      await api('/api/action', {action: 'acquire-draft-lease', path: canonicalPath,
        session_id: state.session_id, owner_name: 'Product Facts Editor', expected_fingerprint: data.revision});
      if (!panel.isConnected) return;
      busy(false);
      panel.dataset.ready = 'true';
    }).catch(error => { showError(error); });
    return panel;
  }

  function buildSourceMappingEditor(review) {
    const sel = review.selection;
    const panel = el('section', null, 'editor-panel source-editor-panel');
    panel.id = 'source-editor-section';
    panel.dataset.ready = 'false';
    panel.append(el('h3', 'Source Artwork Mapping & Detail Comparison'));
    const aliases = review.input_state?.photo_aliases || [];
    const grid = el('div', null, 'editor-grid');
    const inputs = {};
    [['photo', 'source-id-input', 'Source image workspace path'],
      ['master', 'source-master-input', 'Clean master workspace path'],
      ['evidence', 'source-notes-input', 'Visual inspection notes & mapping evidence']].forEach(([key, id, text]) => {
      const group = el('div', null, key === 'evidence' ? 'editor-full-width' : '');
      const label = el('label', text, 'field-label');
      label.htmlFor = id;
      const input = el(key === 'evidence' ? 'textarea' : 'input');
      input.id = id;
      input.disabled = true;
      if (key === 'evidence') input.rows = 3;
      inputs[key] = input;
      group.append(label, input);
      grid.append(group);
    });
    panel.append(grid);
    const results = el('div', null, 'audit-panel');
    results.id = 'source-validation-results';
    results.setAttribute('aria-live', 'polite');
    const controls = el('div', null, 'button-row');
    const buttons = [];
    const bufferKey = `framzia-source:${sel.batch}:${sel.identity}`;
    let revision = null;
    let draft = null;
    let baseline = null;
    let canonicalPath = `${sel.batch}/source-mapping.draft.json`;
    const values = () => Object.fromEntries(Object.entries(inputs).map(([key, input]) => [key, input.value]));
    const dirty = () => JSON.stringify(values()) !== JSON.stringify(baseline);
    const matching = row => row.photo_sha256 === sel.identity || row.photo === sel.identity ||
      row.source === sel.identity || aliases.includes(row.photo) || aliases.includes(row.source);
    function persist() {
      try { sessionStorage.setItem(bufferKey, JSON.stringify({revision, values: values()})); }
      catch (error) { showToast('Browser recovery storage is unavailable. Keep this editor open.', 'warning'); }
    }
    Object.values(inputs).forEach(input => input.addEventListener('input', persist));
    function busy(active) {
      Object.values(inputs).forEach(input => { input.disabled = active; });
      buttons.forEach(button => { button.disabled = active; });
    }
    async function save() {
      const mappings = [...draft.mappings.filter(row => !matching(row)),
        {source: inputs.photo.value.trim(), photo: inputs.photo.value.trim(), photo_sha256: sel.identity,
          master: inputs.master.value.trim(), evidence: inputs.evidence.value.trim()}];
      const response = await api('/api/action', {action: 'save-source-draft', batch: sel.batch,
        expected_revision: revision, lease_token: state.session_id, mappings});
      const data = response.result || response;
      revision = data.revision;
      draft.mappings = mappings;
      baseline = values();
      sessionStorage.removeItem(bufferKey);
      results.replaceChildren(el('p', 'Canonical source mapping saved. Validate before submission.'));
    }
    async function validate() {
      if (dirty()) throw new Error('Save changes before validating the canonical mapping.');
      const response = await api('/api/action', {action: 'validate-source-mapping', batch: sel.batch});
      const data = response.result || response;
      results.dataset.valid = String(data.valid);
      results.replaceChildren(el('strong', data.valid ? 'Source mappings valid' : 'Source mappings need correction'));
      const list = el('ul', null, 'plain-list');
      data.issues.forEach(issue => list.append(el('li', issue)));
      results.append(list);
    }
    [['save-source-btn', 'Save Source Mapping Draft', save],
      ['validate-source-btn', 'Validate Source Mapping', validate],
      ['submit-source-btn', 'Submit Source Mapping', async () => {
        if (dirty()) throw new Error('Save changes before submitting the mapping.');
        await api('/api/action', {action: 'submit-source-mapping', batch: sel.batch,
          expected_revision: revision, lease_token: state.session_id});
        showToast('Source mapping submitted. Review its exact current version.', 'success');
        await openReview(sel);
      }]].forEach(([id, text, operation]) => {
      const button = el('button', text, 'button');
      button.type = 'button';
      button.id = id;
      button.disabled = true;
      button.addEventListener('click', async () => {
        busy(true);
        try { await operation(); }
        catch (error) { persist(); showError(error); }
        finally { busy(false); }
      });
      buttons.push(button);
      controls.append(button);
    });
    panel.append(controls, results);
    api('/api/action', {action: 'get-source-draft', batch: sel.batch}).then(async response => {
      if (!panel.isConnected) return;
      const data = response.result || response;
      draft = data.draft;
      revision = data.revision;
      canonicalPath = data.canonical_path;
      const row = draft.mappings.find(matching);
      inputs.photo.value = row?.photo || row?.source || aliases[0] || '';
      inputs.master.value = row?.master || '';
      inputs.evidence.value = row?.evidence || row?.notes || '';
      baseline = values();
      try {
        const buffer = JSON.parse(sessionStorage.getItem(bufferKey) || 'null');
        if (buffer) {
          Object.entries(buffer.values).forEach(([key, value]) => { if (inputs[key]) inputs[key].value = value; });
          revision = buffer.revision;
          results.append(el('p', 'Recovered unsaved mapping. Concurrent changes require explicit reconciliation; stale saves are refused.'));
        }
      } catch (error) { showToast('Stored recovery data is unreadable. The canonical draft is intact.', 'warning'); }
      await api('/api/action', {action: 'acquire-draft-lease', path: canonicalPath,
        session_id: state.session_id, owner_name: 'Source Mapping Editor', expected_fingerprint: data.revision});
      if (!panel.isConnected) return;
      busy(false);
      panel.dataset.ready = 'true';
    }).catch(error => { showError(error); });
    return panel;
  }

  function buildTemplateAuthoring(review) {
    const sel = review.selection;
    async function templateAction(payload) {
      const response = await api('/api/action', payload);
      return response.result || response;
    }
    const panel = el('section', null, 'editor-panel template-editor-panel');
    panel.id = 'template-editor-section';
    panel.append(el('h3', 'Wall Template & Geometry Authoring'));
    panel.append(el('p', 'Edit the saved layout, background, print and frame measurements below. Provisional renders do not record approval.', 'small-copy'));
    const grid = el('div', null, 'editor-grid');
    function field(labelText, control) {
      const group = el('div');
      const label = el('label', labelText, 'field-label');
      label.htmlFor = control.id;
      group.append(label, control);
      grid.append(group);
      return control;
    }
    const countInput = el('input');
    countInput.id = 'tmpl-piece-count';
    countInput.type = 'number'; countInput.min = '6'; countInput.max = '12';
    field('Piece Count (6–12; edit slots to match)', countInput);
    const projSelect = el('select');
    projSelect.id = 'tmpl-projection';
    ['front-facing', 'perspective'].forEach(kind => {
      const opt = el('option', kind); opt.value = kind; projSelect.append(opt);
    });
    field('Projection Type (quad coordinates stay in the saved draft)', projSelect);
    const candSelect = el('select'); candSelect.id = 'tmpl-candidate';
    field('Selected Artwork Candidate', candSelect);
    const frameInput = el('input'); frameInput.id = 'tmpl-frame-color';
    field('Frame Finish Color', frameInput);
    const matInput = el('input'); matInput.id = 'tmpl-mat-color';
    field('Mat Finish Color', matInput);
    panel.append(grid);
    const draftLabel = el('label', 'Saved template draft: layout, spacing, background, physical variants and projection', 'field-label');
    draftLabel.htmlFor = 'tmpl-draft-input';
    const draftInput = el('textarea'); draftInput.id = 'tmpl-draft-input'; draftInput.rows = 18;
    draftInput.spellcheck = false;
    const status = el('p', 'Loading the saved template and batch candidates…', 'small-copy');
    status.id = 'tmpl-authoring-status';
    panel.append(draftLabel, draftInput, status);
    const btnRow = el('div', null, 'button-row');
    const saveBtn = el('button', 'Save Template Draft', 'button'); saveBtn.id = 'save-template-btn';
    const submitBtn = el('button', 'Submit Template Draft', 'button'); submitBtn.id = 'submit-template-btn';
    const previewBtn = el('button', 'Generate Provisional Render', 'button primary'); previewBtn.id = 'btn-preview-provisional';
    [saveBtn, submitBtn, previewBtn].forEach(btn => { btn.type = 'button'; btn.disabled = true; });
    btnRow.append(saveBtn, submitBtn, previewBtn);
    const previewContainer = el('div', null, 'provisional-preview-panel'); previewContainer.hidden = true;
    const previewImg = el('img', null, 'provisional-preview-img'); previewImg.id = 'provisional-preview-img';
    previewImg.alt = 'Provisional selected artwork composition';
    const previewCaption = el('p', '', 'small-copy'); previewCaption.id = 'provisional-preview-caption';
    const details = el('div', null, 'button-row'); details.id = 'provisional-detail-links';
    previewContainer.append(previewImg, previewCaption, details);
    panel.append(btnRow, previewContainer);
    let context = null;
    let edited = false;
    let selectedTemplateVersion = null;
    const bufferKey = `template-buffer:${selectionKey(sel)}`;
    const controls = [draftInput, countInput, projSelect, candSelect, frameInput, matInput];
    controls.forEach(control => { control.disabled = true; });
    function retainBuffer() {
      edited = true;
      try {
        sessionStorage.setItem(bufferKey, JSON.stringify({draft: draftInput.value, candidate: candSelect.value,
          count: countInput.value, projection: projSelect.value, frame: frameInput.value, mat: matInput.value,
          revision: context?.revision, templateVersion: selectedTemplateVersion,
          candidateVersion: context?.candidates.find(candidate => candidate.candidate_id === candSelect.value)?.candidate_version}));
      } catch {
        status.textContent = 'Unsaved edits are visible here, but this tab cannot retain them across reloads. Save or copy the draft before leaving.';
        return;
      }
      status.textContent = 'Unsaved template edits retained in this tab.';
    }
    [draftInput, countInput, projSelect, candSelect, frameInput, matInput].forEach(control => control.addEventListener('input', retainBuffer));
    draftInput.addEventListener('input', () => {
      try {
        const draft = JSON.parse(draftInput.value);
        countInput.value = String(draft.layout.slots.length); projSelect.value = draft.projection.kind;
        frameInput.value = draft.finish.frame_color; matInput.value = draft.finish.mat_color;
        retainBuffer();
      } catch { /* Keep incomplete JSON visible while it is being edited. Save validates it. */ }
    });
    function readDraft() {
      const count = Number(countInput.value);
      if (!Number.isInteger(count) || count < 6 || count > 12) throw new Error('Piece count must be between 6 and 12.');
      const draft = JSON.parse(draftInput.value);
      if (!draft.layout || !Array.isArray(draft.layout.slots) || draft.layout.slots.length !== count) {
        throw new Error('Piece count must match the saved draft slots. Edit the layout explicitly; existing geometry is never replaced.');
      }
      draft.projection.kind = projSelect.value;
      draft.finish.frame_color = frameInput.value.trim();
      draft.finish.mat_color = matInput.value.trim();
      if (draft.template_id !== sel.template_id) throw new Error('Draft must retain this selected template ID.');
      return draft;
    }
    async function saveDraft() {
      const draft = readDraft();
      const result = await templateAction({action: 'save-template-draft', batch: sel.batch,
        template_id: sel.template_id, draft, expected_revision: context.revision, lease_token: state.session_id});
      context.revision = result.revision;
      draftInput.value = JSON.stringify(draft, null, 2);
      edited = false;
      try { sessionStorage.removeItem(bufferKey); } catch { /* Saved canonical bytes remain authoritative if browser storage is unavailable. */ }
      status.textContent = 'Template draft saved. Submit it to create a new review version.';
    }
    saveBtn.addEventListener('click', async () => {
      saveBtn.disabled = true;
      try { await saveDraft(); } catch (err) { showError(err); }
      finally { saveBtn.disabled = false; }
    });
    submitBtn.addEventListener('click', async () => {
      submitBtn.disabled = true;
      try {
        await saveDraft();
        const result = await templateAction({action: 'submit-template-draft', batch: sel.batch,
          template_id: sel.template_id, expected_revision: context.revision, lease_token: state.session_id});
        selectedTemplateVersion = result.submission.template_version;
        status.textContent = 'Template submitted for its own exact-version review. No approval recorded.';
      } catch (err) { showError(err); }
      finally { submitBtn.disabled = false; }
    });
    previewBtn.addEventListener('click', async () => {
      previewBtn.disabled = true;
      try {
        const draft = readDraft();
        const chosen = context.candidates.find(candidate => candidate.candidate_id === candSelect.value);
        const payload = {action: 'preview-provisional-template', batch: sel.batch, draft,
          expected_template_version: selectedTemplateVersion, example_mode: candSelect.value === '__example__'};
        if (chosen) {
          payload.candidate_id = chosen.candidate_id;
          payload.expected_candidate_version = chosen.candidate_version;
        } else if (!payload.example_mode) throw new Error('Select an available saved candidate or explicit example mode.');
        const result = await templateAction(payload);
        const prov = result.preview;
        previewContainer.hidden = false;
        previewImg.src = prov.full_url;
        const scale = draft.layout.wall.scale;
        previewCaption.textContent = `Provisional render: ${prov.template_id} (${draft.layout.slots.length} pieces, ${draft.projection.kind}). Scale: ${scale}. ${chosen ? `Candidate ${chosen.candidate_id}, version ${chosen.candidate_version}.` : 'Explicit example placeholders.'}`;
        details.replaceChildren();
        const full = el('a', 'Open whole composition', 'button'); full.href = prov.full_url; full.target = '_blank'; full.rel = 'noopener';
        details.append(full);
        Object.entries(prov.detail_urls).forEach(([slot, url]) => {
          const link = el('a', `Open detail ${slot}`, 'button'); link.href = url; link.target = '_blank'; link.rel = 'noopener';
          link.dataset.slotId = slot; details.append(link);
        });
        previewContainer.dataset.binding = JSON.stringify(prov.selection_binding);
      } catch (err) { showError(err); }
      finally { previewBtn.disabled = false; }
    });
    templateAction({action: 'get-template-authoring', batch: sel.batch, template_id: sel.template_id}).then(async result => {
      if (!panel.isConnected || state.batch !== sel.batch || selectionKey(state.review?.selection) !== selectionKey(sel)) return;
      context = result; selectedTemplateVersion = context.template_version;
      const saved = context.draft;
      draftInput.value = JSON.stringify(saved, null, 2);
      countInput.value = String(saved.layout.slots.length); projSelect.value = saved.projection.kind;
      frameInput.value = saved.finish.frame_color; matInput.value = saved.finish.mat_color;
      context.candidates.forEach(candidate => {
        const option = el('option', `${candidate.name} (${candidate.candidate_id}, ${candidate.slot_ids.length} pieces)`);
        option.value = candidate.candidate_id; candSelect.append(option);
      });
      const example = el('option', 'Explicit Illustrative Example (Neutral Placeholders)'); example.value = '__example__'; candSelect.append(example);
      const compatible = context.candidates.find(candidate => candidate.slot_ids.length === saved.layout.slots.length
        && saved.layout.slots.every(slot => candidate.slot_ids.includes(slot.slot_id)));
      candSelect.value = compatible ? compatible.candidate_id : '__example__';
      let buffer = null;
      try { buffer = sessionStorage.getItem(bufferKey); } catch { /* Canonical drafts remain editable without browser storage. */ }
      if (buffer) {
        const retained = JSON.parse(buffer); draftInput.value = retained.draft; candSelect.value = retained.candidate;
        countInput.value = retained.count; projSelect.value = retained.projection; frameInput.value = retained.frame; matInput.value = retained.mat;
        if (retained.revision) context.revision = retained.revision;
        if (retained.templateVersion) selectedTemplateVersion = retained.templateVersion;
        const previousCandidate = context.candidates.find(candidate => candidate.candidate_id === retained.candidate);
        if (previousCandidate && retained.candidateVersion) previousCandidate.candidate_version = retained.candidateVersion;
        edited = true;
      }
      await api('/api/action', {action: 'acquire-draft-lease', path: context.draft_path,
        session_id: state.session_id, owner_name: 'Template editor', expected_fingerprint: context.revision});
      if (!panel.isConnected || state.batch !== sel.batch || selectionKey(state.review?.selection) !== selectionKey(sel)) return;
      status.textContent = edited ? 'Unsaved template edits recovered; reconcile against the current version before saving.' : 'Exact saved template loaded; candidate selection uses current saved source versions.';
      controls.forEach(control => { control.disabled = false; });
      [saveBtn, submitBtn, previewBtn].forEach(btn => { btn.disabled = false; });
    }).catch(err => { status.textContent = 'Template authoring could not load. Refresh this review to retry.'; showError(err); });
    return panel;
  }

  function artifactLabel(artifact) {
    const names = {review: 'Review & context', article: 'Read language edition', full: 'Whole composition'};
    return names[artifact.role] || artifact.name || 'Detail';
  }

  async function decodePreviewImage(image) {
    image.loading = 'eager';
    await image.decode();
    if (!image.complete || !image.naturalWidth || !image.naturalHeight) throw new Error('A required preview image could not be displayed. Refresh this review and try again.');
  }

  async function imageDataUrl(bytes, artifact) {
    const digest = await crypto.subtle.digest('SHA-256', bytes);
    const fingerprint = [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
    if (!artifact.sha256 || fingerprint !== artifact.sha256) throw new Error('The displayed image bytes do not match this exact registered version. Refresh the review before deciding.');
    const content = new Uint8Array(bytes);
    let binary = '';
    for (let offset = 0; offset < content.length; offset += 16384) binary += String.fromCharCode(...content.subarray(offset, offset + 16384));
    return `data:${artifact.media_type};base64,${btoa(binary)}`;
  }

  function selectVerifiedPreviewImage(image, dataUrl) {
    image.removeAttribute('srcset');
    image.removeAttribute('sizes');
    image.closest('picture')?.querySelectorAll('source').forEach(source => {
      source.removeAttribute('srcset'); source.removeAttribute('sizes');
    });
    // A reused responsive image retains its old candidate density without an explicit 1x selection.
    image.srcset = `${dataUrl} 1x`;
    image.src = dataUrl;
  }

  async function verifiedInlineImage(image, context) {
    const address = image.currentSrc || image.src;
    if (address.startsWith('data:image/')) {
      const embedded = address.match(/^data:(image\/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=]+)$/);
      if (!embedded) throw new Error('Unsupported embedded review image encoding.');
      const binary = atob(embedded[2]);
      const bytes = Uint8Array.from(binary, character => character.charCodeAt(0)).buffer;
      const digest = await crypto.subtle.digest('SHA-256', bytes);
      const fingerprint = [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
      const binding = (context.review.inline_image_bindings || []).find(reference => reference.sha256 === fingerprint && reference.media_type === embedded[1]);
      if (!binding) throw new Error('An embedded preview image does not match this exact registered review.');
      selectVerifiedPreviewImage(image, await imageDataUrl(bytes, binding));
      await decodePreviewImage(image);
      return;
    }
    const binding = (context.review.image_bindings || context.review.artifacts).find(reference => new URL(reference.url, location.origin).href === address);
    if (!binding) throw new Error('A preview image is not registered for this exact review.');
    const response = await fetch(binding.url, {credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: context.signal});
    if (!response.ok || (response.headers.get('Content-Type') || '').split(';')[0].trim() !== binding.media_type) throw new Error('A required exact preview image could not be verified.');
    const dataUrl = await imageDataUrl(await response.arrayBuffer(), binding);
    image.dataset.artifactUrl = address;
    selectVerifiedPreviewImage(image, dataUrl);
    await decodePreviewImage(image);
  }

  async function verifyPreview(preview, artifact, context) {
    if (preview.tagName === 'IMG') {
      await decodePreviewImage(preview);
      return [preview];
    }
    const shown = preview.contentDocument;
    if (!shown || shown.contentType !== 'text/html' || shown.URL !== new URL(artifact.url, location.origin).href) throw new Error('The displayed page does not match the exact registered review. Refresh this review before deciding.');
    const images = [...shown.images];
    await Promise.all(images.map(image => verifiedInlineImage(image, context)));
    if (preview.contentDocument !== shown) throw new Error('The displayed page changed while its images were loading. Refresh this review before deciding.');
    return images;
  }

  function waitForPreview(preview, context) {
    return new Promise((resolve, reject) => {
      let settled = false;
      const finish = (error, images) => {
        if (settled) return;
        settled = true;
        preview.removeEventListener('load', loaded);
        preview.removeEventListener('error', failed);
        context.signal.removeEventListener('abort', aborted);
        if (error) reject(error); else resolve(images);
      };
      const loaded = () => verifyPreview(preview, context.artifact, context).then((images) => finish(null, images), (error) => finish(error));
      const failed = () => finish(new Error('The preview could not be displayed. Refresh this review and try again.'));
      const aborted = () => finish(new Error('The preview did not finish loading. Refresh this review and try again.'));
      preview.addEventListener('load', loaded);
      preview.addEventListener('error', failed);
      context.signal.addEventListener('abort', aborted, {once: true});
      if (context.signal.aborted) aborted();
    });
  }

  function visualPreview(artifact, review) {
    if (artifact.media_type === 'text/html') {
      const frame = el('iframe');
      frame.title = `${artifactLabel(artifact)}: ${review.title || stageNames[review.selection.stage]}`;
      // Retain the local origin for image loading and inspection; scripts remain sandboxed.
      frame.setAttribute('sandbox', 'allow-same-origin');
      frame.setAttribute('referrerpolicy', 'no-referrer');
      return frame;
    }
    const image = el('img'); image.alt = artifact.name || artifactLabel(artifact); image.dir = 'ltr';
    return image;
  }

  function presentArtifact(preview, artifact) {
    $('artifact-panel').replaceChildren(preview);
    const link = el('a', 'Open this preview in a new tab ↗'); link.href = artifact.url; link.target = '_blank'; link.rel = 'noopener noreferrer';
    $('artifact-caption').replaceChildren(el('span', `${artifact.name || artifactLabel(artifact)} · Protected preview`), link);
  }

  function guardPreviewLinks(frame, context) {
    frame.contentDocument.addEventListener('click', (event) => {
      const link = event.target.closest('a[href]');
      if (!link || !context.current() || event.defaultPrevented) return;
      if (link.getAttribute('href').startsWith('#')) return;
      event.preventDefault();
      const linked = context.review.artifacts.find((artifact) => new URL(artifact.url, location.origin).href === link.href);
      if (linked) openArtifact(linked, context.reviewId);
      else notice('This link is unavailable in the protected review. Use the registered previews shown above.', 'warning');
    });
    frame.addEventListener('load', () => {
      if (context.current()) invalidateReview('The preview navigated away from the checked version. Refresh this review and inspect it again.');
    });
  }

  async function loadArtifactPreview(artifact, context) {
    const response = await fetch(artifact.url, {credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: context.signal});
    if (!response.ok) { const error = new Error('This artifact could not be verified. Refresh the review to check its current files.'); error.status = response.status; throw error; }
    if ((response.headers.get('Content-Type') || '').split(';')[0].trim() !== artifact.media_type) throw new Error('The preview type no longer matches this review. Refresh the review before deciding.');
    if (!['text/html', 'image/png', 'image/jpeg', 'image/webp', 'image/gif'].includes(artifact.media_type)) {
      const text = await response.text();
      if (context.current()) { const preview = el('pre', text); preview.dir = 'auto'; presentArtifact(preview, artifact); }
      return [];
    }
    const bytes = await response.arrayBuffer();
    if (!context.current()) return [];
    const previewSource = artifact.media_type.startsWith('image/') ? await imageDataUrl(bytes, artifact) : artifact.url;
    if (!context.current()) return [];
    const preview = visualPreview(artifact, context.review);
    const ready = waitForPreview(preview, {...context, artifact});
    preview.dataset.artifactUrl = new URL(artifact.url, location.origin).href;
    preview.src = previewSource;
    presentArtifact(preview, artifact);
    const images = await ready;
    if (context.current() && preview.tagName === 'IFRAME') guardPreviewLinks(preview, context);
    return images;
  }

  function markArtifactViewed(review, artifact, images) {
    const imageUrls = new Set(images.map((image) => image.dataset.artifactUrl || image.currentSrc || image.src));
    review.loaded.add(artifact.id);
    review.artifacts.forEach((reference) => {
      if (imageUrls.has(new URL(reference.url, location.origin).href)) review.loaded.add(reference.id);
    });
    review.loadingArtifact = null;
    $('artifact-panel').setAttribute('aria-busy', 'false');
    document.querySelectorAll('[data-artifact-id]').forEach((button) => button.classList.toggle('viewed', review.loaded.has(button.dataset.artifactId)));
    updateDecisionControls();
  }

  async function openArtifact(artifact, reviewId) {
    const review = state.review;
    if (!review || reviewId !== state.reviewId || review.pending) return;
    stopPreview();
    const previewId = state.previewId;
    const controller = new AbortController();
    state.previewAbort = controller;
    const current = () => state.review === review && state.reviewId === reviewId && state.previewId === previewId;
    const timeout = window.setTimeout(() => controller.abort(), 30000);
    review.loadingArtifact = artifact.id;
    review.loaded.delete(artifact.id);
    $('review-ack').checked = false;
    $('artifact-panel').replaceChildren(el('div', 'Loading the registered preview…', 'preview-loading'));
    $('artifact-panel').setAttribute('aria-busy', 'true');
    $('artifact-caption').replaceChildren();
    document.querySelectorAll('[data-artifact-id]').forEach((button) => { button.setAttribute('aria-pressed', String(button.dataset.artifactId === artifact.id)); button.classList.toggle('viewed', review.loaded.has(button.dataset.artifactId)); });
    updateDecisionControls();
    try {
      const images = await loadArtifactPreview(artifact, {review, reviewId, current, signal: controller.signal});
      if (!current()) return;
      markArtifactViewed(review, artifact, images);
    } catch (error) {
      if (!current()) return;
      review.loadingArtifact = null;
      invalidateReview('The exact preview is unavailable. Refresh this review, then inspect it again.');
      const failure = error.name === 'AbortError' ? new Error('The preview did not finish loading. Refresh this review and try again.') : error;
      $('artifact-panel').replaceChildren(el('div', failure.message || 'The preview could not be loaded.', 'preview-loading'));
      $('artifact-panel').setAttribute('aria-busy', 'false');
      showError(failure, true);
    } finally { window.clearTimeout(timeout); }
  }

  function buildDecisionPanel(review, stage) {
    const form = el('form', null, 'decision-panel'); form.id = 'decision-form';
    form.addEventListener('submit', (event) => event.preventDefault());
    form.append(el('h3', 'Your decision'), el('p', stage === 'article' ? `This decision is for the ${review.selection.language === 'ar' ? 'Arabic' : 'English'} edition only. Leave feedback for this exact version.` : 'Record your feedback on this stage and this exact version. Other stages keep their separate decisions.', 'decision-description'));
    const fields = el('div', null, 'review-fields');
    const nameField = el('div'); const nameLabel = el('label', 'Reviewer', 'field-label'); nameLabel.htmlFor = 'reviewer';
    const name = el('input'); name.id = 'reviewer'; name.name = 'reviewer'; name.required = true; name.maxLength = 160; name.autocomplete = 'name'; name.placeholder = 'Your name'; name.value = state.reviewer;
    name.addEventListener('input', () => { state.reviewer = name.value; updateDecisionControls(); }); nameField.append(nameLabel, name);
    const evidenceField = el('div'); const evidenceLabel = el('label', 'Feedback / decision evidence', 'field-label'); evidenceLabel.htmlFor = 'decision-evidence';
    const evidence = el('textarea'); evidence.id = 'decision-evidence'; evidence.name = 'evidence'; evidence.required = true; evidence.maxLength = 4000; evidence.rows = 3; evidence.dir = 'auto'; evidence.placeholder = 'What works, what should change, or why you approve or reject this version.'; evidence.addEventListener('input', updateDecisionControls); evidenceField.append(evidenceLabel, evidence);
    fields.append(nameField, evidenceField); form.append(fields);
    const ackLabel = el('label', null, 'acknowledgement'); const ack = el('input'); ack.type = 'checkbox'; ack.id = 'review-ack'; ack.required = true; ack.disabled = true; ack.addEventListener('change', updateDecisionControls);
    ackLabel.append(ack, el('span', 'I have reviewed the required previews for this exact version.')); form.append(ackLabel);
    const hint = el('p', '', 'decision-hint'); hint.id = 'decision-hint'; hint.setAttribute('role', 'status'); form.append(hint);
    const buttons = el('div', null, 'button-row');
    [['approve', 'Approve this version', 'primary'], ['request-changes', 'Request changes', ''], ['reject', 'Reject this version', 'danger']].forEach(([decision, label, style]) => {
      const button = el('button', label, `button ${style}`); button.type = 'button'; button.id = `decision-${decision}`; button.dataset.decision = decision; button.disabled = true; button.addEventListener('click', () => submitDecision(decision)); buttons.append(button);
    });
    form.append(buttons);
    const details = el('details', null, 'technical'); details.append(el('summary', 'Exact version, provenance & review details'), el('pre', JSON.stringify({review_hash: review.review_hash, selection: review.selection, details: review.details}, null, 2))); form.append(details);
    return form;
  }

  function requiredArtifacts(review) {
    const required = review.artifacts.filter((artifact) => artifact.required === true);
    return required.length ? required : [review.artifacts.find((artifact) => artifact.role === 'review') || review.artifacts[0]];
  }

  function updateDecisionControls() {
    const review = state.review;
    if (!review || !$('review-ack')) return;
    const required = requiredArtifacts(review);
    const remaining = required.filter((artifact) => !review.loaded.has(artifact.id));
    const busy = review.pending || state.pending > 0;
    const ready = !remaining.length && !review.stale && !busy && !review.loadingArtifact;
    $('review-ack').disabled = !ready;
    $('refresh-review').disabled = busy;
    $('reviewer').disabled = busy;
    $('decision-evidence').disabled = busy;
    const filled = Boolean($('reviewer').value.trim() && $('decision-evidence').value.trim() && $('review-ack').checked);
    document.querySelectorAll('[data-decision]').forEach((button) => { button.disabled = !ready || !filled || (button.dataset.decision === 'approve' && review.can_approve !== true); });
    $('preview-state').textContent = review.loadingArtifact ? 'Checking the displayed preview and its images…' : remaining.length ? `Before deciding, open: ${remaining.map(artifactLabel).join(' and ')}.` : 'Required previews and images loaded. Look closely, then confirm your review below.';
    $('decision-hint').textContent = review.stale ? review.staleMessage : busy ? 'Recording the action…' : review.loadingArtifact ? 'Wait for this exact preview and its images to load.' : remaining.length ? 'Load the required previews before recording a decision.' : !review.can_approve ? 'Approval is blocked by the review notes. You can still reject or request changes after reviewing.' : !filled ? 'Add your name and feedback, then confirm you reviewed this version.' : 'Your next click records the selected decision for this exact version.';
  }

  function invalidateReview(text) {
    if (!state.review) return;
    state.review.stale = true;
    state.review.staleMessage = text;
    if ($('review-ack')) $('review-ack').checked = false;
    if ($('decision-form')) $('decision-form').dataset.stale = 'true';
    updateDecisionControls();
  }

  async function refreshSelectedBatch(batch) {
    if (state.batch !== batch) return;
    const ticket = state.selectedRefreshId = (state.selectedRefreshId || 0) + 1;
    const epoch = state.refreshId;
    state.selectedRefreshing = batch;
    state.pollId += 1;
    try {
      const [detail, overview, inbox] = await Promise.all([
        api(`/api/status?batch=${encodeURIComponent(batch)}`),
        api(`/api/overview?batch=${encodeURIComponent(batch)}`),
        api(`/api/reviews?batch=${encodeURIComponent(batch)}`)
      ]);
      if (state.batch !== batch || state.selectedRefreshId !== ticket || state.refreshId !== epoch) return;
      state.status = {...state.status, ...detail};
      state.overview = overview;
      state.reviews = list(inbox.reviews);
      state.batches = state.batches.map(item => item.batch === batch
        ? {...item, ...list(detail.batches).find(updated => updated.batch === batch)} : item);
      renderOverview(); renderQueue(); renderReviews(); renderCandidateShortlist(); syncBusy();
    } catch (error) {
      if (state.batch === batch && state.selectedRefreshId === ticket) showError(error);
    } finally {
      if (state.selectedRefreshId === ticket) state.selectedRefreshing = '';
    }
  }

  async function submitDecision(decision) {
    const review = state.review;
    const button = $(`decision-${decision}`);
    if (!review || button?.disabled || review.pending || review.stale || !$('decision-form').reportValidity()) return;
    const body = {selection: review.selection, expected_hash: review.review_hash, review_token: review.review_token, decision, reviewer: $('reviewer').value.trim(), evidence: $('decision-evidence').value.trim()};
    let recorded = false;
    review.pending = true; state.pending += 1; syncBusy();
    try {
      await api('/api/decision', body);
      recorded = true;
      invalidateReview('Decision recorded. Refresh this review before making another decision.');
      notice(`${decision === 'approve' ? 'Approval' : decision === 'reject' ? 'Rejection' : 'Request for changes'} recorded for this exact ${review.selection.language ? `${review.selection.language === 'ar' ? 'Arabic' : 'English'} ` : ''}version.`);
    } catch (error) { showError(error, true); }
    finally { review.pending = false; state.pending -= 1; syncBusy(); }
    if (recorded) void refreshSelectedBatch(review.selection.batch);
  }

  function renderCandidateShortlist() {
    const panel = $('candidate-shortlist-panel');
    if (!panel) return;
    const candidates = state.overview?.candidates || state.reviews.filter(r => (r.stage || r.selection?.stage) === 'creative');
    if (!candidates || !candidates.length) {
      panel.replaceChildren(el('p', 'No candidate alternatives submitted yet. Prepare creative candidates to view shortlist.', 'empty-copy'));
      if ($('shortlist-count')) $('shortlist-count').textContent = '0 candidates';
      return;
    }
    if ($('shortlist-count')) $('shortlist-count').textContent = `${candidates.length} candidate${candidates.length === 1 ? '' : 's'}`;
    const renderKey = JSON.stringify([state.batch, candidates.map(({preview_url, image_url, ...content}) => content)]);
    if (state.candidateRenderKey === renderKey && panel.querySelectorAll('.shortlist-card').length === candidates.length) return;
    state.candidateRenderKey = renderKey;
    panel.replaceChildren(...candidates.map((cand, idx) => {
      const card = el('article', null, 'shortlist-card');
      const header = el('div', null, 'shortlist-card-header');
      header.append(
        el('strong', cand.title || cand.selection?.candidate_id || `Candidate ${idx + 1}`),
        badge(cand.decision_status || 'unreviewed')
      );
      card.append(header);
      if (cand.candidate_version) card.append(el('p', `Version: ${cand.candidate_version}`, 'small-copy shortlist-version'));
      if (cand.inspection_coverage) card.append(el('p', `Inspected ${cand.inspection_coverage.inspected} / ${cand.inspection_coverage.selected} selected artworks`, 'small-copy shortlist-coverage'));

      const imgContainer = el('div', null, 'shortlist-card-media');
      const img = el('img', null, 'shortlist-card-image');
      const cid = cand.selection?.candidate_id || cand.candidate_id || `cand_${idx + 1}`;
      const candidateSrc = cand.preview_url || cand.image_url || '';
      if (candidateSrc) {
        img.src = candidateSrc;
      } else {
        img.alt = `No registered preview image for candidate ${cid}`;
        img.classList.add('media-missing');
      }
      img.alt = cand.title || `Candidate ${cid} composition`;
      img.onerror = () => {
        img.classList.add('media-load-error');
        img.alt = `Error: could not decode media for candidate ${cid}`;
      };
      imgContainer.append(img);
      card.append(imgContainer);

      if (cand.rationale || cand.description) {
        card.append(el('p', cand.rationale || cand.description, 'small-copy shortlist-rationale'));
      }
      if (cand.room_relationship) {
        card.append(el('p', `Room: ${cand.room_relationship}`, 'small-copy'));
      }
      if (cand.hierarchy) {
        card.append(el('p', `Hierarchy: ${cand.hierarchy}`, 'small-copy'));
      }

      if (cand.exclusions && cand.exclusions.length) {
        const excl = el('div', null, 'shortlist-exclusions');
        excl.append(badge('rejected', `${cand.exclusions.length} Excluded`));
        cand.exclusions.forEach(e => excl.append(el('span', ` [${e.source}: ${e.reason}]`, 'small-copy')));
        card.append(excl);
      } else card.append(el('p', 'No selected artwork is marked excluded in the saved inspections.', 'small-copy shortlist-exclusions'));
      if (cand.uncertainties && cand.uncertainties.length) {
        const uncert = el('div', null, 'shortlist-uncertainties');
        uncert.append(badge('waiting', `${cand.uncertainties.length} Uncertainties`));
        cand.uncertainties.forEach(uncertainty => uncert.append(el('p', uncertainty, 'small-copy')));
        card.append(uncert);
      } else card.append(el('p', 'No uncertainties recorded in the selected saved inspections.', 'small-copy shortlist-uncertainties'));

      if (cand.roles && Object.keys(cand.roles).length) {
        const rolesList = el('div', null, 'shortlist-roles');
        rolesList.append(el('h5', 'Artwork Roles & Challenges'));
        for (const [sha, roleInfo] of Object.entries(cand.roles)) {
          const roleItem = el('div', null, 'role-item small-copy');
          roleItem.append(
            el('strong', `${sha.slice(0, 8)}: `),
            el('span', `${roleInfo.role || 'Unspecified'} — Challenge: ${roleInfo.replacement_challenge || 'None'}`)
          );
          rolesList.append(roleItem);
        }
        card.append(rolesList);
      }

      if (cand.selection) {
        const btn = el('button', 'Open Review', 'button small');
        btn.type = 'button';
        btn.addEventListener('click', () => { location.hash = 'reviews'; openReview(cand.selection); });
        card.append(btn);
      }
      return card;
    }));
  }

  async function loadDiagnostics() {
    try {
      if ($('setup-status-badge')) $('setup-status-badge').textContent = 'Loading…';
      const diag = await api(`/api/diagnostics?batch=${encodeURIComponent(state.batch || 'Batch_001')}`);
      renderDiagnostics(diag);
    } catch (err) {
      showError(err);
      if ($('setup-status-badge')) $('setup-status-badge').textContent = 'Error';
    }
  }

  async function pollOverview() {
    if (!state.batch || state.refreshing || state.polling || state.selectedRefreshing === state.batch) return;
    state.polling = true;
    const pollingBatch = state.batch;
    const tickId = ++state.pollId;
    try {
      const overview = await api(`/api/overview?batch=${encodeURIComponent(pollingBatch)}`);
      if (tickId !== state.pollId || state.batch !== pollingBatch) return;
      const previousOverview = state.overview;
      state.overview = overview;
      if (state.status && overview.runtime) state.status.runtime = {...state.status.runtime, ...overview.runtime};
      if (overview.batches) {
        overview.batches.forEach((ob) => {
          const idx = state.batches.findIndex((b) => b.batch === ob.batch);
          if (idx !== -1) {
            state.batches[idx] = {...state.batches[idx], ...ob};
          }
        });
      }
      if (overview.paused !== undefined && state.status) {
        state.status.paused = overview.paused;
      }
      renderOverview();
      renderCandidateShortlist();
      renderQueue();
      syncBusy();
      const detailChanged = previousOverview && previousOverview.detail_revision !== overview.detail_revision;
      const queueChanged = previousOverview && previousOverview.queue_revision !== overview.queue_revision;
      if (detailChanged || queueChanged) {
        const [detail, inbox] = await Promise.all([
          api(`/api/status?batch=${encodeURIComponent(pollingBatch)}`),
          detailChanged ? api(`/api/reviews?batch=${encodeURIComponent(pollingBatch)}`) : Promise.resolve(null)
        ]);
        if (tickId !== state.pollId || state.batch !== pollingBatch) return;
        state.status = {...state.status, ...detail};
        if (inbox) state.reviews = list(inbox.reviews);
        renderOverview(); renderQueue(); renderReviews(); syncBusy();
        if (detailChanged && state.review && state.review.selection.batch === pollingBatch && !state.review.pending) {
          await refreshCurrentReview();
        }
      }
      $('sync-label').textContent = `Polled ${new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})}`;
    } catch {
      // Background poll failure: preserve state
    } finally {
      state.polling = false;
    }
  }

  function renderDiagnostics(diag) {
    if (!$('setup-checklist')) return;
    const isReady = diag.ready === true;
    $('setup-status-badge')?.replaceWith(Object.assign(badge(isReady ? 'ready' : 'blocked', isReady ? 'Ready' : 'Setup needed'), {id: 'setup-status-badge'}));

    const maxCalls = diag.configuration?.config?.limits?.max_total_calls || 20;
    const callsUsed = diag.allowances?.usage?.calls || 0;
    const wsPaths = diag.workspace?.paths || {};
    const probePassed = Boolean(diag.probe_and_restore?.ready);
    const execPath = diag.native_runtime?.active_executable || 'No native executable found';

    const checks = [
      {title: 'Python & Dependencies', ok: Boolean(diag.interpreter?.ready), desc: `Python ${diag.interpreter?.python_version || ''}, Pillow ${diag.interpreter?.pillow_version || ''}`},
      {title: 'Workspace Paths', ok: Boolean(diag.workspace?.ready), desc: Object.entries(wsPaths).map(([k, v]) => `${k}: ${v.exists ? 'exists' : 'missing'}`).join(', ')},
      {title: 'Runtime Configuration', ok: Boolean(diag.configuration?.valid && diag.configuration?.config?.enabled && !diag.configuration?.issues?.length), desc: diag.configuration?.exists ? (diag.configuration?.config?.enabled ? 'Enabled' : 'Disabled (safe default)') : 'Missing'},
      {title: diag.native_runtime?.backend === 'antigravity' ? 'Antigravity Executable' : 'OpenCode Executable', ok: Boolean(diag.native_runtime?.ready), desc: execPath},
      {title: 'Image Capability Probe', ok: probePassed, desc: probePassed ? 'Current probe and restore boundary verified' : (diag.probe_and_restore?.issues || ['Probe not yet passed']).join(' ')},
      {title: 'Quotas & Storage Allowances', ok: Boolean(diag.allowances?.ready), desc: `Calls: ${callsUsed}/${maxCalls}`}
    ];

    $('setup-checklist').replaceChildren(...checks.map(c => {
      const row = el('div', null, 'check-row');
      const info = el('div', null, 'check-info');
      info.append(el('strong', c.title), el('span', c.desc));
      row.append(info, badge(c.ok ? 'ready' : 'blocked', c.ok ? 'Pass' : 'Attention'));
      return row;
    }));

    const issues = list(diag.blockers?.length ? diag.blockers : diag.all_issues);
    if (!issues.length) {
      $('setup-actionable-issues').replaceChildren(el('p', 'No blocking issues detected.', 'empty-copy'));
    } else {
      $('setup-actionable-issues').replaceChildren(...issues.map((issue, idx) => {
        const item = el('article', null, 'action-item');
        const copy = el('div', null, 'action-copy');
        copy.append(el('p', message(issue)));
        if (typeof issue === 'object') {
          copy.append(el('p', `${issue.diagnostic_code || issue.code} · ${issue.stage} · ${issue.actor}`, 'small-copy'));
          copy.append(el('p', issue.remedy || issue.next_action, 'small-copy'));
        }
        item.append(el('span', String(idx + 1).padStart(2, '0'), 'action-index'), copy, badge('waiting', 'Action needed'));
        return item;
      }));
    }
  }

  // N01: Batch-scoped draft buffers and request generations
  state.setupDrafts = {}; // batch -> { draft, savedFingerprint, previewFingerprint, dirty, formValues }
  state.setupGenerations = {}; // batch -> generation counter

  function getBatchSetupData(batch) {
    const b = batch || state.batch || 'Batch_001';
    if (!state.setupDrafts[b]) {
      state.setupDrafts[b] = {
        draft: null,
        savedFingerprint: '',
        previewFingerprint: '',
        dirty: false,
        formValues: null,
      };
    }
    return state.setupDrafts[b];
  }

  function snapshotSetupForm(batch) {
    const b = batch || state.batch || 'Batch_001';
    const data = getBatchSetupData(b);
    data.formValues = {
      backend: $('cfg-backend')?.value ?? 'opencode',
      model: $('cfg-model')?.value ?? '',
      policy: $('cfg-policy')?.value ?? 'calls-only',
      maxCost: $('cfg-max-cost')?.value ?? '',
      executable: $('cfg-executable')?.value ?? '',
      timeout: $('cfg-timeout')?.value ?? '180',
      maxCalls: $('cfg-max-calls')?.value ?? '20',
      photosPath: $('cfg-photos-path')?.value ?? '',
      mastersPath: $('cfg-masters-path')?.value ?? '',
      baseUrl: $('cfg-base-url')?.value ?? 'https://framzia.com/articles/',
      notes: $('cfg-notes')?.value ?? ''
    };
  }

  function restoreSetupForm(batch) {
    const b = batch || state.batch || 'Batch_001';
    const data = getBatchSetupData(b);
    const f = data.formValues;
    if (f) {
      if ($('cfg-backend')) $('cfg-backend').value = f.backend || 'opencode';
      updateRuntimeModelHelp();
      if ($('cfg-model')) $('cfg-model').value = f.model;
      if ($('cfg-policy')) $('cfg-policy').value = f.policy;
      if ($('cfg-max-cost')) $('cfg-max-cost').value = f.maxCost;
      if ($('cfg-executable')) $('cfg-executable').value = f.executable;
      if ($('cfg-timeout')) $('cfg-timeout').value = f.timeout;
      if ($('cfg-max-calls')) $('cfg-max-calls').value = f.maxCalls;
      if ($('cfg-photos-path')) $('cfg-photos-path').value = f.photosPath;
      if ($('cfg-masters-path')) $('cfg-masters-path').value = f.mastersPath;
      if ($('cfg-base-url')) $('cfg-base-url').value = f.baseUrl;
      if ($('cfg-notes')) $('cfg-notes').value = f.notes;
    }
  }

  async function loadSetupDraft(force = false) {
    const batch = state.batch || 'Batch_001';
    const batchData = getBatchSetupData(batch);
    if (batchData.dirty && !force) return;

    state.setupGenerations[batch] = (state.setupGenerations[batch] || 0) + 1;
    const currentGen = state.setupGenerations[batch];

    try {
      const res = await api(`/api/setup-draft?batch=${encodeURIComponent(batch)}`);
      // Discard if user switched batch or another request started
      if (state.batch !== batch || state.setupGenerations[batch] !== currentGen) return;
      if (batchData.dirty && !force) return;

      const draft = res.draft || {};
      batchData.draft = draft;
      batchData.savedFingerprint = res.draft_fingerprint || res.preview?.draft_revision || res.preview?.draft_fingerprint || '';
      batchData.previewFingerprint = ''; // Reset preview fingerprint on fresh load
      batchData.dirty = false;

      const runtime = draft.runtime || {};
      if ($('cfg-backend')) $('cfg-backend').value = runtime.backend || 'opencode';
      updateRuntimeModelHelp();
      if ($('cfg-model')) $('cfg-model').value = runtime.model || '';
      if ($('cfg-policy')) $('cfg-policy').value = runtime.usage_policy || 'calls-only';
      if ($('cfg-max-cost')) $('cfg-max-cost').value = runtime.max_reported_cost_usd || '';
      if ($('cfg-executable')) $('cfg-executable').value = runtime.executable || '';
      if ($('cfg-timeout')) $('cfg-timeout').value = runtime.limits?.timeout_seconds || 180;
      if ($('cfg-max-calls')) $('cfg-max-calls').value = runtime.limits?.max_total_calls || 20;
      const paths = draft.paths || {};
      if ($('cfg-photos-path')) $('cfg-photos-path').value = paths.product_photos || '';
      if ($('cfg-masters-path')) $('cfg-masters-path').value = paths.clean_masters || '';
      const styling = draft.styling || {};
      if ($('cfg-base-url')) $('cfg-base-url').value = styling.canonical_base_url || 'https://framzia.com/articles/';
      if ($('cfg-notes')) $('cfg-notes').value = draft.notes || '';
      snapshotSetupForm(batch);
    } catch {
      // Draft not yet initialized or unconfigured
    }
  }

  async function saveSetupDraft() {
    const batch = state.batch || 'Batch_001';
    const batchData = getBatchSetupData(batch);
    const model = $('cfg-model')?.value.trim();
    if (!model) { showToast('Please enter the exact model identifier for the selected runtime.', 'warning'); return; }

    const base = batchData.draft ? JSON.parse(JSON.stringify(batchData.draft)) : {
      schema_version: 2,
      kind: 'owner-setup-draft',
      batch: batch,
      runtime: { limits: {} },
      paths: { product_photos: null, clean_masters: null, catalog: null },
      styling: { selected_layouts: ['stage4-6', 'illustrative-6'], preferred_piece_counts: [6, 7, 8, 9, 10, 11, 12], canonical_base_url: 'https://framzia.com/articles/' },
      intake_completed: false,
      notes: ''
    };
    base.batch = batch; // N01: Strictly enforce batch identity in envelope
    if (!base.runtime) base.runtime = {};
    if (!base.runtime.limits) base.runtime.limits = {};

    const backend = $('cfg-backend')?.value || 'opencode';
    if (backend !== 'opencode' || Object.hasOwn(base.runtime, 'backend')) base.runtime.backend = backend;
    base.runtime.model = model;
    base.runtime.usage_policy = $('cfg-policy')?.value || 'calls-only';
    base.runtime.max_reported_cost_usd = $('cfg-max-cost')?.value ? parseFloat($('cfg-max-cost').value) : null;
    base.runtime.executable = $('cfg-executable')?.value.trim() || null;
    base.runtime.limits.timeout_seconds = parseInt($('cfg-timeout')?.value, 10) || 180;
    if ($('cfg-max-calls')?.value) {
      base.runtime.limits.max_total_calls = parseInt($('cfg-max-calls').value, 10) || 20;
    }
    if (!base.paths) base.paths = {};
    if ($('cfg-photos-path')) base.paths.product_photos = $('cfg-photos-path').value.trim() || null;
    if ($('cfg-masters-path')) base.paths.clean_masters = $('cfg-masters-path').value.trim() || null;
    if (!base.styling) base.styling = {};
    if ($('cfg-base-url') && $('cfg-base-url').value.trim()) {
      base.styling.canonical_base_url = $('cfg-base-url').value.trim();
    }
    if ($('cfg-notes')) base.notes = $('cfg-notes').value.trim();

    snapshotSetupForm(batch);
    const submittedForm = JSON.stringify(batchData.formValues);
    try {
      const res = await api('/api/action', {
        action: 'save-setup-draft',
        batch: batch,
        draft: base,
        lease_token: state.session_id || undefined,
        expected_fingerprint: batchData.savedFingerprint || undefined
      });
      batchData.savedFingerprint = res.result?.fingerprint || res.fingerprint;
      batchData.previewFingerprint = '';
      batchData.draft = res.result?.draft || res.draft || base;
      if (state.batch === batch) snapshotSetupForm(batch);
      batchData.dirty = JSON.stringify(batchData.formValues) !== submittedForm;
      if (state.batch === batch) {
        showToast('Setup draft saved successfully.', 'success');
        loadDiagnostics();
      }
    } catch (err) {
      showError(err);
    }
  }

  async function previewSetup() {
    const batch = state.batch || 'Batch_001';
    const batchData = getBatchSetupData(batch);
    try {
      const res = await api('/api/action', {
        action: 'preview-setup',
        batch: batch
      });
      const preview = res.result || res;
      // Discard if user switched batch before response settled
      if (state.batch !== batch) return;

      batchData.previewAuthority = preview.preview_authority || preview.draft_fingerprint || '';
      batchData.previewFingerprint = preview.draft_fingerprint || '';

      const panel = $('setup-diff-preview');
      if (!panel) return;
      panel.hidden = false;

      const changes = preview.runtime_changes || {};
      const limitChanges = preview.limits_changes || {};
      const diffTable = el('table', null, 'diff-table');
      const thead = el('thead');
      const headerRow = el('tr');
      headerRow.append(el('th', 'Field'), el('th', 'Current Config'), el('th', 'Proposed (Draft)'));
      thead.append(headerRow);
      diffTable.append(thead);

      const tbody = el('tbody');
      const changeKeys = Object.keys(changes);
      const limitKeys = Object.keys(limitChanges);
      if (changeKeys.length === 0 && limitKeys.length === 0) {
        const tr = el('tr');
        const td = el('td', 'No runtime or limit differences between current config and draft.');
        td.colSpan = 3;
        tr.append(td);
        tbody.append(tr);
      } else {
        for (const k of changeKeys) {
          const tr = el('tr');
          tr.append(
            el('td', k),
            el('td', JSON.stringify(changes[k].current ?? '(none)')),
            el('td', JSON.stringify(changes[k].proposed ?? '(none)'))
          );
          tbody.append(tr);
        }
        for (const k of limitKeys) {
          const tr = el('tr');
          tr.append(
            el('td', `limits.${k}`),
            el('td', JSON.stringify(limitChanges[k].current ?? '(default)')),
            el('td', JSON.stringify(limitChanges[k].proposed ?? '(default)'))
          );
          tbody.append(tr);
        }
      }
      diffTable.append(tbody);

      const noticeDiv = el('div', null, 'preview-summary');
      noticeDiv.append(el('h4', `Preview for ${preview.batch || batch}`));
      if (preview.notice) noticeDiv.append(el('p', preview.notice, 'small-copy'));
      if (preview.warnings && preview.warnings.length) {
        const warnList = el('ul', null, 'preview-warnings');
        preview.warnings.forEach(w => warnList.append(el('li', w)));
        noticeDiv.append(warnList);
      }

      panel.replaceChildren(noticeDiv, diffTable);
      showToast('Setup preview generated.', 'info');
    } catch (err) {
      showError(err);
    }
  }

  async function applySetup() {
    const batch = state.batch || 'Batch_001';
    const batchData = getBatchSetupData(batch);
    if (!batchData.previewFingerprint) {
      showToast('Please generate a Preview Setup before applying configuration.', 'warning');
      return;
    }
    try {
      await api('/api/action', {
        action: 'apply-setup',
        batch: batch,
        preview_authority: batchData.previewAuthority || batchData.previewFingerprint,
        expected_fingerprint: batchData.previewFingerprint
      });
      showToast('Configuration applied safely. Admission remains disabled by default.', 'success');
      loadDiagnostics();
      refreshWorkspace(false);
      const panel = $('setup-diff-preview');
      if (panel) panel.hidden = true;
    } catch (err) {
      showError(err);
    }
  }

  function navigate() {
    const selected = ['overview', 'reviews', 'queue', 'setup'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'overview';
    document.querySelectorAll('[data-view]').forEach((link) => { if (link.dataset.view === selected) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current'); });
    document.querySelectorAll('.view').forEach((view) => { view.hidden = view.id !== `view-${selected}`; });
    if (selected === 'setup') {
      loadDiagnostics();
      loadSetupDraft();
    }
  }

  $('run-once').dataset.action = 'run-once';
  $('run-once').dataset.available = 'false';
  $('run-once').addEventListener('click', () => performAction('run-once'));
  $('queue-toggle').dataset.action = 'pause';
  $('queue-toggle').dataset.available = 'false';
  $('queue-toggle').addEventListener('click', () => performAction(state.status?.paused ? 'resume' : 'pause'));
  $('refresh-status').addEventListener('click', () => refreshWorkspace());
  $('review-filter').addEventListener('change', renderReviews);
  $('review-status-filter')?.addEventListener('change', renderReviews);
  $('review-search')?.addEventListener('input', renderReviews);
  $('job-filter').addEventListener('change', renderQueue);
  $('refresh-diagnostics')?.addEventListener('click', () => { loadDiagnostics(); loadSetupDraft(true); });
  $('save-setup-draft-btn')?.addEventListener('click', saveSetupDraft);
  $('preview-setup-btn')?.addEventListener('click', previewSetup);
  $('apply-setup-btn')?.addEventListener('click', applySetup);
  function updateRuntimeModelHelp() {
    const native = $('cfg-backend')?.value === 'antigravity';
    if ($('cfg-model')) $('cfg-model').placeholder = native ? 'gemini-4-hydrogen-high' : 'e.g. opencode/glm-4v';
    if ($('cfg-model-format')) $('cfg-model-format').textContent = native ? 'Use the exact native model ID from agy models.' : 'Format: provider/model identifier';
  }
  $('cfg-backend')?.addEventListener('change', updateRuntimeModelHelp);

  ['cfg-backend', 'cfg-model', 'cfg-policy', 'cfg-max-cost', 'cfg-executable', 'cfg-timeout', 'cfg-max-calls', 'cfg-photos-path', 'cfg-masters-path', 'cfg-base-url', 'cfg-notes'].forEach((id) => {
    $(id)?.addEventListener('input', () => {
      const b = state.batch || 'Batch_001';
      const data = getBatchSetupData(b);
      data.dirty = true;
      snapshotSetupForm(b);
    });
  });
  $('batch-select').addEventListener('change', () => {
    const oldBatch = state.batch;
    if (oldBatch) {
      snapshotSetupForm(oldBatch);
    }
    const newBatch = $('batch-select').value;
    state.batch = newBatch;
    state.review = null; state.reviews = []; state.reviewId += 1; stopPreview();
    const empty = el('div', null, 'review-empty'); empty.append(el('h2', 'Select a review'), el('p', 'Choose a submitted review from this batch.')); $('review-workspace').replaceChildren(empty);

    const diffPanel = $('setup-diff-preview');
    if (diffPanel) diffPanel.hidden = true;

    const newBatchData = getBatchSetupData(newBatch);
    if (newBatchData.dirty && newBatchData.formValues) {
      restoreSetupForm(newBatch);
    } else {
      loadSetupDraft(true);
    }

    refreshWorkspace(false);
  });
  window.addEventListener('hashchange', navigate);
  window.addEventListener('pagehide', () => { state.reviewId += 1; stopPreview(); });

  window.addEventListener('keydown', (event) => {
    const active = document.activeElement;
    if ($('view-reviews')?.hidden || event.repeat) return;
    if (active && (active.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(active.tagName))) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const key = event.key.toLowerCase();
    if (key === 'a') {
      const btn = $('decision-approve');
      if (btn && !btn.disabled) { event.preventDefault(); btn.click(); }
    } else if (key === 'r') {
      const btn = $('decision-reject');
      if (btn && !btn.disabled) { event.preventDefault(); btn.click(); }
    } else if (key === 'c') {
      const btn = $('decision-request-changes');
      if (btn && !btn.disabled) { event.preventDefault(); btn.click(); }
    } else if (key === 'j' || key === 'k') {
      const choices = [...document.querySelectorAll('.review-choice')];
      if (!choices.length) return;
      event.preventDefault();
      const currentIdx = choices.findIndex((c) => c.getAttribute('aria-pressed') === 'true');
      let nextIdx = 0;
      if (key === 'j') {
        nextIdx = currentIdx < choices.length - 1 ? currentIdx + 1 : 0;
      } else {
        nextIdx = currentIdx > 0 ? currentIdx - 1 : choices.length - 1;
      }
      choices[nextIdx].click();
      choices[nextIdx].scrollIntoView({block: 'nearest'});
    }
  });

  navigate();
  (async () => {
    try {
      const session = await api('/api/session');
      if (typeof session.csrf_token !== 'string' || !session.csrf_token) throw new Error('The local review session could not be initialized. Reload the app.');
      state.csrf = session.csrf_token;
      await refreshWorkspace(false);
      window.__framzia = {
        state,
        pollOverview,
        refreshWorkspace,
        renderReviews,
        openReview,
        loadSetupDraft,
        saveSetupDraft,
        previewSetup,
        applySetup,
        getBatchSetupData,
        buildArticleEditor,
        buildProductFactsEditor,
        buildSourceMappingEditor,
        buildTemplateAuthoring,
      };

      function schedulePoll() {
        const hasActive = currentJobs().some((j) => ['running', 'queued'].includes(j.state));
        const interval = hasActive ? 2500 : 15000;
        window.setTimeout(async () => {
          if (!document.hidden && !state.refreshing) {
            await pollOverview();
          }
          schedulePoll();
        }, interval);
      }
      schedulePoll();
    } catch (error) { showError(error); $('sync-label').textContent = 'Connection needs attention'; }
  })();
})();
