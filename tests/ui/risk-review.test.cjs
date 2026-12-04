const assert = require('node:assert/strict');
const { test } = require('node:test');
const { readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const vm = require('node:vm');

const root = resolve(__dirname, '../..');
const context = { window: {} };
vm.runInNewContext(readFileSync(resolve(root, 'static/risk-review.js'), 'utf8'), context);
const view = context.window.RiskReview;
const example = {
  txn_id: 'ab4b379d2c0c9c667d46508d4e126d72', risk_level: 'HIGH', status: 'OPEN',
  calibrated_prob: 1, raw_model_score: 0.99997, model_version: 'xgb-test', threshold_config_version: 1,
  transaction: { amt: 780.52, merchant: 'fraud_Rodriguez, Yost and Jenkins', category: 'misc_net' },
  features: { amt: 780.52, transaction_hour: 23, avg_amt_7d: 125.4 },
  explanations: [
    { feature: 'amt', value: 780.52, contribution: 6.31 },
    { feature: 'transaction_hour', value: 23, contribution: 2.41 },
    { feature: 'avg_amt_7d', value: 125.4, contribution: 1.78 },
  ],
};

test('missing or invalid probability is not presented as zero; rounding stays explicit', () => {
  for (const value of [null, undefined, '', ' ', false, [], {}, NaN, Infinity, -1, 2]) {
    assert.equal(view.probability(value), 'Not available');
  }
  assert.equal(view.probability(0), '0%');
  assert.equal(view.probability(1), '100%');
  assert.equal(view.probability(0.999999), '>99.99%');
  assert.equal(view.probability(0.000001), '<0.01%');
});

test('dashboard probability display escapes bounds and omits the bar for missing values', () => {
  const app = readFileSync(resolve(root, 'static/app.js'), 'utf8');
  const formatterCode = app.slice(app.indexOf('const formatProbability'), app.indexOf('const statusLabel'));
  const escapeHtml = (value) => String(value).replaceAll('<', '&lt;').replaceAll('>', '&gt;');
  const { label, bar } = vm.runInNewContext(
    `${formatterCode}; ({label: formatProbability, bar: renderProbabilityBar})`,
    { window: { RiskReview: view }, escapeHtml },
  );
  assert.equal(label(null), 'Not available');
  assert.equal(bar('confidence-bar', null), '');
  assert.equal(bar('confidence-bar', 2), '');
  assert.equal(label(0), '0%');
  assert.match(bar('confidence-bar', 0), /width:0%/);
  assert.equal(label(0.000001), '&lt;0.01%');
});

test('overview uses dashboard number formatting, retains copy target and invents no currency', () => {
  const html = view.renderOverview(example);
  assert.match(html, /780.52/);
  assert.match(html, /High priority/);
  assert.match(html, /Open/);
  assert.match(html, /ab4b379d…126d72/);
  assert.doesNotMatch(html, /Currency not provided/);
  assert.doesNotMatch(html, /USD|VND|₫|\$/);
});

test('positive, negative and zero effects stay separate without modifying stored evidence', () => {
  const item = { ...example, explanations: [
    { feature: 'amt', value: 780.52, contribution: -6.31 },
    { feature: 'transaction_hour', value: 23, contribution: 2.41 },
    { feature: 'avg_amt_7d', value: 125.4, contribution: 0 },
  ] };
  const before = JSON.stringify(item);
  const html = view.renderSignals(item);
  assert.match(html, /Factors increasing risk score/);
  assert.match(html, /Factors decreasing risk score/);
  assert.match(html, /Factors with no score impact/);
  assert.match(html, /Transaction amount/);
  assert.doesNotMatch(html, /6.31|2.41/);
  assert.match(view.renderTechnicalDetails(item), /-6.31/);
  assert.doesNotMatch(view.renderTechnicalDetails(item), /Đóng góp vào điểm mô hình|Dấu dương làm tăng|Contributions to the model score/);
  assert.match(view.renderTechnicalDetails(item), /\+2.41/);
  assert.equal(JSON.stringify(item), before);
});

test('original feature values take precedence and categorical encoding is never shown as fact', () => {
  assert.equal(view.featureValue(example, { feature: 'transaction_hour', value: 1 }), '23:00');
  assert.equal(view.featureValue({ transaction: {}, features: { avg_amt_7d: null } },
    { feature: 'avg_amt_7d', value: 999 }), 'Original value unavailable');
  assert.equal(view.featureValue({ transaction: {}, features: {} },
    { feature: 'merchant', value: 1 }), 'Original value unavailable');
  assert.equal(view.featureValue({ transaction: {}, features: { trans_count_7d: 0 } },
    { feature: 'trans_count_7d', value: 99 }), '0');
});

test('untrusted text is escaped across overview, features and model details', () => {
  const attack = '<img src=x onerror="alert(1)">';
  const item = { ...example, txn_id: attack, model_version: attack,
    transaction: { amt: null, merchant: attack, category: attack },
    explanations: [{ feature: attack, value: attack, contribution: 1 }], features: { [attack]: attack } };
  const html = view.renderOverview(item) + view.renderSignals(item) + view.renderTechnicalDetails(item);
  assert.doesNotMatch(html, /<img|onerror="/);
  assert.match(html, /&lt;img/);
  assert.match(html, /No data/);
});

test('fallback score is not presented as an attributed risk factor', () => {
  const html = view.renderSignals({ ...example, explanations: [
    { feature: 'model_probability', value: .9, contribution: .9 },
    { feature: 'amt', value: 10, contribution: null },
  ] });
  assert.match(html, /No explanation signals available/);
  assert.doesNotMatch(html, /làm tăng/);
});

test('impact annotations use English labels consistent with the main dashboard', () => {
  const html = view.renderSignals(example);
  assert.match(html, /Highest impact/);
  assert.match(html, /Lower impact/);
  assert.doesNotMatch(html, /Tác động lớn nhất|Tác động tiếp theo/);
});

test('readable factors show reason, share of evidence and probability without the factor', () => {
  const item = { ...example, calibrated_prob: 0.93, explanations: [
    { feature: 'amt', value: 780.52, contribution: 2.1, label: 'Transaction amount', display_value: '780.52',
      reason: "780.52 is 6.2× this card's average of 125.40", share_pct: 41.3, probability_without: 0.412 },
    { feature: 'merchant', value: 1, contribution: -0.4, label: 'Merchant', display_value: 'fraud_Kub-Smith',
      reason: '<b>learned</b> from past transactions', share_pct: 7.9, probability_without: 0.95 },
  ] };
  const html = view.renderSignals(item);
  assert.match(html, /6\.2× this card&#039;s average/);
  assert.match(html, /41\.3% of model evidence/);
  assert.match(html, /Without it: 41\.2%/);
  assert.match(html, /fraud_Kub-Smith/);
  assert.doesNotMatch(html, /Original value unavailable|<b>learned/);
  assert.match(html, /&lt;b&gt;learned/);
  assert.match(html, /Share of model evidence/);
  assert.doesNotMatch(html, /Highest impact/);
  assert.match(view.renderTechnicalDetails(item), /41\.3%/);
});

test('checklist retains rule codes without repeating references or the original summary', () => {
  const app = readFileSync(resolve(root, 'static/app.js'), 'utf8');
  const functionText = app.slice(app.indexOf('function renderBrief('), app.indexOf('function renderEvidence('));
  const escapeHtml = (value) => String(value ?? '').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
  const render = vm.runInNewContext(`${functionText}; renderBrief`, { escapeHtml });
  const html = render({ summary: 'Original summary', key_signals: ['amt đóng góp 6.31'],
    checklist: [{ action: 'Review evidence', rule_code: 'PB-01' }],
    citations: [{ rule_code: 'PB-01', quote: 'Approved reference' }] }, 'HIGH');
  assert.doesNotMatch(html, /Bản tóm tắt gốc|Original summary|amt đóng góp 6.31/);
  assert.doesNotMatch(render('Legacy summary', 'HIGH'), /Legacy summary/);
  assert.match(html, /Review evidence/);
  assert.match(html, /PB-01/);
  assert.doesNotMatch(html, /References|Approved reference/);
  assert.match(render(null, 'LOW'), /Briefs are available for medium- and high-risk cases/);
});

test('brief shows generated explanations with supporting facts and escapes generated text', () => {
  const app = readFileSync(resolve(root, 'static/app.js'), 'utf8');
  const functionText = app.slice(app.indexOf('function renderBrief('), app.indexOf('function renderEvidence('));
  const escapeHtml = (value) => String(value ?? '').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
  const render = vm.runInNewContext(`${functionText}; renderBrief`, { escapeHtml });
  const html = render({
    key_signals: ['Transaction amount: 1500.', 'Comparison adjustment: -1.005.'],
    insight: { title: 'Amount comparison', deduction: 'The amount exceeds the average of 58.0170833.',
      next_check: 'Compare the merchant and timestamp. <img src=x>',
      evidence: { 'EV-AMOUNT': 'Transaction amount: 155.02.' } },
    checklist: [{action: 'Transaction count in the previous 7 days: 24. Transaction amount standard deviation in the previous 7 days: 56.996825196036454.', rule_code: 'PB-16',
      rationale: 'The current amount exceeds the recent average. <img src=x onerror=alert()>',
      evidence_ids: ['EV-AMOUNT']}],
    citations: [{quote: 'Internal playbook instructions'}],
  }, 'HIGH');
  assert.match(html, /The current amount exceeds the recent average/);
  assert.match(html, /Supporting case facts/);
  assert.match(html, /Analyst insight.*Amount comparison.*58\.02/s);
  assert.match(html, /What to verify.*Compare the merchant and timestamp\. &lt;img/s);
  assert.match(html, /Insight evidence.*Transaction amount: 155\.02/s);
  assert.doesNotMatch(render({ checklist: [] }, 'HIGH'), /Analyst insight/);
  assert.match(html, /Transaction amount: 1500/);
  assert.match(html, /Comparison adjustment: -1\.01\./);
  assert.match(html, /previous 7 days: 24\.<br>Transaction amount standard deviation in the previous 7 days: 57\.00\. <small>\(PB-16\)<\/small>/);
  assert.doesNotMatch(html, /56\.996825196036454/);
  assert.match(html, /&lt;img/);
  assert.doesNotMatch(html, /<img|EV-AMOUNT|Internal playbook instructions/);
  const multi = render({
    insight: { title: 'Legacy field' },
    insights: [
      { title: 'Amount comparison', deduction: 'Above the weekly mean.',
        decision_relevance: 'A similar purchase weakens the concern. <img src=x>',
        next_check: 'Check the largest prior purchase.', evidence: { amount: 'Transaction amount: 155.02.' } },
      { title: 'Activity concentration', deduction: 'Three of five transactions occurred in one hour.',
        next_check: 'Check for retries.', evidence: { count: 'Transaction count: 3.' } },
    ],
  }, 'HIGH');
  assert.match(multi, /Analyst insights.*Amount comparison.*Why it matters.*weakens the concern\. &lt;img.*Activity concentration.*Check for retries/s);
  assert.doesNotMatch(multi, /Legacy field|<img/);
});

test('brief feedback shows the saved rating and safely renders its note', () => {
  const app = readFileSync(resolve(root, 'static/app.js'), 'utf8');
  const code = app.slice(app.indexOf('function briefFeedbackStatus('), app.indexOf('function renderDecisionBreakdown('));
  const escapeHtml = (value) => String(value).replaceAll('<', '&lt;').replaceAll('>', '&gt;');
  const render = vm.runInNewContext(`${code}; renderBriefFeedback`, { escapeHtml });
  assert.equal(render({ brief_feedback_version: null }), '');
  const item = { brief_feedback_version: 'gen1', brief_feedback: { useful: false, note: '<b>Too vague</b>' } };
  const saved = render(item);
  assert.match(saved, /Saved as Not useful\./);
  assert.match(saved, /&lt;b&gt;Too vague&lt;\/b&gt;/);
  assert.match(saved, /Edit feedback/);
  assert.doesNotMatch(saved, /textarea|Save feedback/);
  const form = render(item, true);
  assert.match(form, /value="false" checked/);
  assert.match(form, /&lt;b&gt;Too vague&lt;\/b&gt;/);
  assert.match(form, /Cancel/);
});

test('feedback replaces the editor only after the API saves it', async () => {
  const app = readFileSync(resolve(root, 'static/app.js'), 'utf8');
  const code = app.slice(app.indexOf('function briefFeedbackStatus('), app.indexOf('function renderDecisionBreakdown('));
  const item = { case_id: 12, brief_feedback_version: 'gen1' };
  const fields = {};
  const button = {};
  const status = {};
  const form = { querySelector: (selector) => ({
    fieldset: fields, 'button[type=submit]': button, '[role="status"]': status,
  }[selector] || null) };
  const container = { innerHTML: 'editing', querySelector: () => null };
  const event = { preventDefault() {}, currentTarget: form };
  let reject = true;
  const save = vm.runInNewContext(code + '; saveBriefFeedback', {
    state: { selected: item },
    escapeHtml: String,
    FormData: class { get(name) { return { useful: 'true', note: ' A useful check. ' }[name]; } },
    api: async (path, request) => {
      assert.equal(path, '/cases/12/brief/feedback');
      assert.equal(request.method, 'PUT');
      assert.deepEqual(JSON.parse(request.body), { brief_version: 'gen1', useful: true, note: ' A useful check. ' });
      if (reject) throw new Error('Try again.');
      return { useful: true, note: 'A useful check.' };
    },
  });
  await save(event, item, container);
  assert.equal(status.textContent, 'Try again.');
  assert.equal(container.innerHTML, 'editing');
  assert.equal(button.disabled, false);
  reject = false;
  await save(event, item, container);
  assert.match(container.innerHTML, /Saved as Useful.*A useful check.*Edit feedback/s);
  assert.doesNotMatch(container.innerHTML, /<form/);
});

test('demo reset asks for confirmation and restarts replay through the reset endpoint', async () => {
  const app = readFileSync(resolve(root, 'static/app.js'), 'utf8');
  const functionText = app.slice(app.indexOf('async function resetDemoData('), app.indexOf('\nasync function syncSimulatorState('));
  const button = { disabled: false };
  const calls = [];
  const messages = [];
  const state = { page: 4, lastSimulatorViewRefresh: 0 };
  const run = vm.runInNewContext(`${functionText}; resetDemoData`, {
    window: { confirm: () => true },
    state,
    $: (selector) => {
      assert.equal(selector, '#reset-demo-data');
      return button;
    },
    api: async (path, options) => {
      calls.push({ path, options });
      return { deleted_transactions: 3, deleted_cases: 2, offset: 0, running: true };
    },
    applySimulatorState: (result) => calls.push({ applied: result }),
    loadCurrentView: () => calls.push({ refreshed: true }),
    showToast: (message) => messages.push(message),
    Date,
  });

  await run();

  assert.equal(button.disabled, false);
  assert.deepEqual(calls.map((call) => call.path || (call.refreshed ? 'refresh' : 'apply')), [
    '/demo/reset', 'apply', 'refresh',
  ]);
  assert.equal(calls[0].options.method, 'POST');
  assert.equal(state.page, 0);
  assert.equal(messages[0], 'Deleted 3 demo transactions and 2 cases; replay restarted');
});

test('system scoring errors are shown in plain language without Python exception details', () => {
  const app = readFileSync(resolve(root, 'static/app.js'), 'utf8');
  const formatterCode = app.slice(
    app.indexOf('function renderValidationErrors('),
    app.indexOf('\nfunction renderProbabilityBar('),
  );
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" })[char]);
  const titleCase = (value) => String(value || "").replaceAll("_", " ").toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
  const render = vm.runInNewContext(`${formatterCode}; renderValidationErrors`, { escapeHtml, titleCase });
  const html = render([{
    field: "_system",
    msg: "scoring failed after retries: InjectedFault('injected ML service failure (rate=1)')",
  }]);

  assert.match(html, /Scoring service/);
  assert.match(html, /sent to Manual Review/);
  assert.match(html, /Fault Injection is simulating an ML service outage/);
  assert.doesNotMatch(html, /InjectedFault|rate=1|_system/);
});

const jsonResponse = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });

function openDashboard({ session = new Map(), local = new Map(), hash = '', respond } = {}) {
  const elements = new Map();
  function element(selector) {
    if (!elements.has(selector)) {
      const classes = new Set();
      elements.set(selector, { innerHTML: '', textContent: '', value: '', handlers: {},
        addEventListener(name, callback) { this.handlers[name] = callback; },
        setAttribute() {},
        appendChild(child) { (this.children ||= []).push(child); },
        closest(parentSelector) { return element(parentSelector); },
        querySelector(childSelector) { return element(childSelector); },
        querySelectorAll() { return []; },
        classList: { add: (name) => classes.add(name), remove: (name) => classes.delete(name),
          toggle: (name, force) => {
            if (force === true) { classes.add(name); return true; }
            if (force === false) { classes.delete(name); return false; }
            if (classes.has(name)) { classes.delete(name); return false; }
            classes.add(name);
            return true;
          },
          contains: (name) => classes.has(name) } });
    }
    return elements.get(selector);
  }
  let copied;
  let onSimulatorMessage;
  const requests = [];
  const timers = new Set();
  const location = { hash, pathname: '/', search: '' };
  const history = {
    state: null,
    pushState(state, _, nextHash) { this.state = state; location.hash = nextHash; },
    replaceState(state) { this.state = state; location.hash = ''; },
  };
  const storage = (data) => ({
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => data.set(key, value),
    removeItem: (key) => data.delete(key),
  });
  const sandbox = {
    window: { addEventListener() {}, matchMedia: () => ({ matches: true }), history, location },
    document: { querySelector: element, querySelectorAll: () => [] },
    localStorage: storage(local), sessionStorage: storage(session), URLSearchParams,
    setTimeout: () => 0, clearTimeout() {},
    setInterval: (callback) => { timers.add(callback); return callback; },
    clearInterval: (callback) => timers.delete(callback),
    BroadcastChannel: class {
      addEventListener(_, callback) { onSimulatorMessage = callback; }
      postMessage() {}
    },
    FormData: class { constructor(fields) { return Object.entries(fields); } },
    navigator: { clipboard: { async writeText(value) { copied = value; } } },
    fetch: async (path, options) => {
      requests.push({ path, options });
      if (respond) return respond(path, options);
      return jsonResponse({ ...example, case_id: 101, actions: [], brief: null });
    },
  };
  for (const selector of ['#login-view', '#app-view', '#retry-session']) element(selector).classList.add('hidden');
  element('.dashboard-background-video').pause = () => {};
  vm.createContext(sandbox);
  vm.runInContext(readFileSync(resolve(root, 'static/risk-review.js'), 'utf8'), sandbox);
  vm.runInContext(readFileSync(resolve(root, 'static/app.js'), 'utf8'), sandbox);
  return {
    sandbox, element, requests, timers, location, readClipboard: () => copied,
    receiveSimulatorState: (state) => onSimulatorMessage({ data: { type: 'simulator-state', state } }),
  };
}

test('case drawer integrates the new sections and copies the full ID without changing server data', async () => {
  const { sandbox, element, requests, readClipboard } = openDashboard();
  sandbox.saveSessionToken('test-token');
  await sandbox.openDetail(101);
  const html = element('#detail-content').innerHTML;
  assert.match(html, /Transaction overview/);
  assert.doesNotMatch(html, /Nội dung cần đối chiếu|Đối chiếu giờ ghi nhận|Kiểm tra độ đầy đủ của lịch sử/);
  assert.match(html, /Model details/);
  assert.match(html, /Transaction details/);
  assert.doesNotMatch(html, /Dữ liệu giao dịch đã che/);
  assert.match(html, /data-action="CONFIRMED_FRAUD"/);
  assert.ok(element('#detail-panel').classList.contains('open'));
  await element('#detail-content .copy-transaction-id').handlers.click();
  assert.equal(readClipboard(), example.txn_id);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].path, '/api/v1/cases/101');
  assert.equal(requests[0].options.method, undefined);
});

test('case review offers escalation only to analysts', async () => {
  for (const role of ['analyst', 'risk_lead']) {
    const analyst = role === 'analyst';
    const actions = analyst ? [] : [{ action: 'ESCALATE', actor: 'analyst1', created_at: '2026-12-01T09:00:00Z' }];
    const { sandbox, element } = openDashboard({ respond: (path) => {
      if (path.endsWith('/auth/login')) return jsonResponse({ access_token: 'test-token', role });
      if (path.endsWith('/cases/101')) {
        return jsonResponse({ ...example, case_id: 101, status: analyst ? 'OPEN' : 'ESCALATED', actions });
      }
      return jsonResponse({ items: [], total: 0 });
    } });
    await element('#login-form').handlers.submit({
      preventDefault() {}, currentTarget: { username: role, password: 'synthetic' },
    });
    await sandbox.openDetail(101);

    const html = element('#detail-content').innerHTML;
    assert.match(html, /data-action="CONFIRMED_FRAUD"/);
    if (analyst) {
      assert.match(html, /data-action="ESCALATE">Escalate to Risk Lead/);
      assert.match(html, /data-action="NEEDS_MORE_INFO">Need more info/);
      assert.match(html, /send this case to a Risk Lead/);
    } else {
      assert.match(html, /data-action="RETURN">Need more info/);
      assert.doesNotMatch(html, /data-action="ESCALATE"|data-action="NEEDS_MORE_INFO"|send this case to a Risk Lead/);
      assert.match(html, /Decision history[\s\S]*Escalated to Risk Lead/);
    }
  }
});

test('Risk Lead uses the case note and return endpoints for review actions', async () => {
  let caseStatus = 'OPEN';
  const { sandbox, element, requests } = openDashboard({ respond: (path) => {
    if (path.endsWith('/auth/login')) return jsonResponse({ access_token: 'test-token', role: 'risk_lead' });
    if (path.endsWith('/cases/101')) return jsonResponse({ ...example, case_id: 101, status: caseStatus, actions: [] });
    return jsonResponse({});
  } });
  sandbox.window.history.back = () => sandbox.clearCaseRoute();
  await element('#login-form').handlers.submit({
    preventDefault() {}, currentTarget: { username: 'lead1', password: 'synthetic' },
  });
  await sandbox.openDetail(101);
  assert.doesNotMatch(element('#detail-content').innerHTML, /Need more info/);
  element('#decision-note').value = 'Check the transaction history.';
  await sandbox.actOnCase('NOTE');

  caseStatus = 'ESCALATED';
  await sandbox.openDetail(101);
  assert.match(element('#detail-content').innerHTML, /data-action="RETURN">Need more info/);
  await sandbox.actOnCase('RETURN');

  const writes = requests.filter(({ path, options }) => path.includes('/cases/101/') && options.method === 'POST');
  assert.deepEqual(writes.map(({ path, options }) => [path, JSON.parse(options.body)]), [
    ['/api/v1/cases/101/notes', { action: 'NOTE', note: 'Check the transaction history.' }],
    ['/api/v1/cases/101/resolve', { decision: 'RETURN', note: 'Check the transaction history.' }],
  ]);
});

test('Risk Overview shows the decision breakdown only to Risk Leads', async () => {
  const html = readFileSync(resolve(root, 'static/index.html'), 'utf8');
  const [markup] = html.match(/<article[^>]*\bdashboard-ml-decision-panel\b[^>]*>/);
  const [, roles] = markup.match(/data-roles="([^"]+)"/);
  assert.match(markup, /\bhidden\b/);
  for (const role of ['analyst', 'risk_lead']) {
    const { sandbox, element } = openDashboard({ respond: (path) => {
      if (path.endsWith('/auth/login')) return jsonResponse({ access_token: 'test-token', role });
      if (path.endsWith('/cases/analytics/dashboard')) {
        return jsonResponse({ decision_breakdown: [{ risk_level: 'HIGH', action: 'ESCALATE', decision_count: 4 }] });
      }
      return jsonResponse({});
    } });
    const panel = element('.dashboard-ml-decision-panel');
    panel.dataset = { roles };
    panel.classList.add('hidden');
    sandbox.document.querySelectorAll = (selector) => selector === '[data-roles]' ? [panel] : [];
    await element('#login-form').handlers.submit({
      preventDefault() {}, currentTarget: { username: role, password: 'synthetic' },
    });
    await new Promise(setImmediate);
    assert.equal(panel.classList.contains('hidden'), role !== 'risk_lead');
    const chart = element('#dashboard-decision-breakdown').innerHTML;
    if (role === 'risk_lead') assert.match(chart, /High Risk: 4 decisions/);
    else assert.equal(chart, '');
  }
});

test('Brief Reviews switches rating groups, paginates and opens the associated case', async () => {
  const { element, requests, sandbox } = openDashboard({ respond: (path) => {
    if (path.endsWith('/auth/login')) return jsonResponse({ access_token: 'test-token', role: 'risk_lead' });
    if (path.endsWith('/cases/101')) return jsonResponse({ ...example, case_id: 101, actions: [] });
    if (path.includes('/cases/brief-reviews?')) {
      const params = new URL(path, 'http://localhost').searchParams;
      const useful = params.get('useful') === 'true';
      const row = { ...example, case_id: 101, run_number: 12, reviewed_at: '2026-12-01T09:00:00Z',
        reviewer: useful ? 'lead1' : 'analyst1', current_version: useful,
        note: useful ? 'Clear checklist' : '<b>Too vague</b>' };
      return jsonResponse({ useful_count: 51, not_useful_count: 1, items: [row] });
    }
    return jsonResponse({ items: [], total: 0 });
  } });
  await element('#login-form').handlers.submit({
    preventDefault() {}, currentTarget: { username: 'lead1', password: 'synthetic' },
  });
  element('#brief-reviews-nav').handlers.click();
  await new Promise(setImmediate);
  assert.equal(element('#page-title').textContent, 'Brief Reviews');
  assert.equal(element('#brief-reviews-content').classList.contains('hidden'), false);
  assert.equal(element('#brief-reviews-useful-count').textContent, '(51)');
  assert.equal(element('#brief-reviews-not-useful-count').textContent, '(1)');
  assert.match(element('#brief-reviews-body').innerHTML, /lead1[\s\S]*Clear checklist/);
  await element('#brief-reviews-next').handlers.click();
  assert.match(requests.at(-1).path, /useful=true&limit=50&offset=50$/);
  assert.equal(element('#brief-reviews-page').textContent, '2 / 2');

  await element('#brief-reviews-not-useful').handlers.click();
  assert.match(requests.at(-1).path, /useful=false&limit=50&offset=0$/);
  assert.equal(element('#brief-reviews-not-useful').classList.contains('active'), true);
  assert.equal(element('#brief-reviews-next').disabled, true);
  const html = element('#brief-reviews-body').innerHTML;
  assert.match(html, /Previous brief version[\s\S]*analyst1[\s\S]*&lt;b&gt;Too vague&lt;\/b&gt;/);
  assert.doesNotMatch(html, /Clear checklist|<b>Too vague/);
  await element('#brief-reviews-body').handlers.click({
    target: { closest: () => ({ dataset: { reviewedCase: '101' } }) },
  });
  assert.equal(requests.at(-1).path, '/api/v1/cases/101');
  assert.equal(element('#detail-panel').classList.contains('open'), true);
  sandbox.closeDetail(false);
});

test('login survives a page reload and the case drawer and polling reconnect', async () => {
  const session = new Map();
  const respond = (path) => {
    if (path.endsWith('/auth/login')) return jsonResponse({ access_token: 'test-token', role: 'analyst' });
    if (path.endsWith('/auth/session')) return jsonResponse({ username: 'analyst1', role: 'analyst' });
    if (path.endsWith('/cases/101')) return jsonResponse({ ...example, case_id: 101, actions: [] });
    return jsonResponse({ items: [], total: 0 });
  };
  const initial = openDashboard({ session, respond });
  await initial.element('#login-form').handlers.submit({
    preventDefault() {}, currentTarget: { username: 'analyst1', password: 'synthetic' },
  });
  initial.sandbox.setView('review');
  await initial.sandbox.openDetail(101);

  const reloaded = openDashboard({ session, respond, hash: initial.location.hash });
  await new Promise(setImmediate);
  assert.equal(reloaded.requests[0].path, '/api/v1/auth/session');
  assert.equal(reloaded.requests[0].options.cache, 'no-store');
  assert.equal(reloaded.requests[0].options.headers.Authorization, 'Bearer test-token');
  assert.equal(reloaded.element('#page-title').textContent, 'Review Queue');
  assert.equal(reloaded.element('#user-name').textContent, 'analyst1');
  assert.ok(!reloaded.element('#app-view').classList.contains('hidden'));
  assert.ok(reloaded.element('#detail-panel').classList.contains('open'));
  assert.equal(reloaded.timers.size, 1);
  reloaded.sandbox.closeDetail();
  assert.equal(reloaded.location.hash, '');

  reloaded.element('#logout-button').handlers.click();
  assert.equal(session.size, 0);
  assert.equal(reloaded.timers.size, 0);
  assert.equal(openDashboard({ session, respond }).requests.length, 0);
});

test('a temporary session lookup failure retains the token and allows reconnect', async () => {
  const session = new Map([['fraud_view', 'accounts']]);
  const local = new Map([['fraud_token', 'legacy-token']]);
  let first = true;
  const { element, requests } = openDashboard({ session, local, respond: (path) => {
    if (!path.endsWith('/auth/session')) return jsonResponse({});
    if (first) {
      first = false;
      throw new Error('Network is unavailable');
    }
    return jsonResponse({ username: 'analyst1', role: 'analyst' });
  } });
  await new Promise(setImmediate);
  assert.equal(session.get('fraud_token'), 'legacy-token');
  assert.equal(local.has('fraud_token'), false);
  assert.ok(!element('#retry-session').classList.contains('hidden'));

  await element('#retry-session').handlers.click();
  assert.equal(element('#page-title').textContent, 'Risk Overview');
  assert.equal(requests.some(({ path }) => path.includes('/admin/users')), false);
  assert.ok(element('#retry-session').classList.contains('hidden'));
});

test('a rejected stored session is cleared and returns to sign-in', async () => {
  const session = new Map([['fraud_token', 'expired-token'], ['fraud_view', 'review']]);
  const { element, timers, requests } = openDashboard({ session, respond: () => jsonResponse({}, 401) });
  await new Promise(setImmediate);
  assert.equal(session.size, 0);
  assert.equal(timers.size, 0);
  assert.equal(requests.length, 1);
  assert.ok(!element('#login-view').classList.contains('hidden'));
  assert.ok(element('#app-view').classList.contains('hidden'));
});

test('simulator updates only refresh an authenticated tab', async () => {
  const { element, sandbox, requests, receiveSimulatorState } = openDashboard({ respond: (path) => {
    if (path.endsWith('/auth/login')) return jsonResponse({ access_token: 'test-token', role: 'analyst' });
    return jsonResponse({ items: [], total: 0 });
  } });
  const simulator = { offset: 10, tps: 1, version: 1, running: true, open_cases_per_second: 1 };

  receiveSimulatorState(simulator);
  await assert.rejects(sandbox.api('/cases/analytics/dashboard'), /Please sign in/);
  assert.equal(requests.length, 0);
  assert.equal(element('#simulator-actual-tps').textContent, '');

  await element('#login-form').handlers.submit({
    preventDefault() {}, currentTarget: { username: 'analyst1', password: 'synthetic' },
  });
  sandbox.setView('review');
  const beforeUpdate = requests.length;
  receiveSimulatorState({ ...simulator, offset: 11 });
  assert.equal(requests.length, beforeUpdate + 1);
  assert.match(requests.at(-1).path, /^\/api\/v1\/cases\?/);
  assert.equal(requests.at(-1).options.headers.Authorization, 'Bearer test-token');
  assert.match(element('#simulator-actual-tps').textContent, /1 \/ sec/);

  element('#logout-button').handlers.click();
  receiveSimulatorState({ ...simulator, offset: 12 });
  await new Promise(setImmediate);
  assert.equal(requests.length, beforeUpdate + 1);
});

test('admin monitoring honors its polling interval during simulator replay', async () => {
  const simulator = { offset: 0, tps: 10, version: 1, running: true, open_cases_per_second: 1 };
  const { element, sandbox, requests, receiveSimulatorState } = openDashboard({ respond: (path) => {
    if (path.endsWith('/auth/login')) return jsonResponse({ access_token: 'test-token', role: 'admin' });
    if (path.includes('/demo/simulator?')) return jsonResponse(simulator);
    if (path.endsWith('/admin/queues')) return jsonResponse({ ml_jobs: 0, llm_jobs: 0, case_events: 0 });
    return jsonResponse({});
  } });
  let now = 120000;
  sandbox.Date = class extends Date { static now() { return now; } };
  await element('#login-form').handlers.submit({
    preventDefault() {}, currentTarget: { username: 'admin', password: 'synthetic' },
  });
  await new Promise(setImmediate);
  const afterLogin = requests.length;

  now += 6000;
  receiveSimulatorState({ ...simulator, offset: 10 });
  await new Promise(setImmediate);
  assert.equal(requests.length, afterLogin);

  now += 25000;
  receiveSimulatorState({ ...simulator, offset: 20 });
  await new Promise(setImmediate);
  // The latency/throughput charts (5 s) and headline KPIs (10 s) poll by design;
  // the heavier panels (pipeline, drift, performance) keep their 60 s interval.
  assert.deepEqual(requests.slice(afterLogin).map(({ path }) => path), [
    '/api/v1/monitoring/services', '/api/v1/admin/queues',
    '/api/v1/cases/analytics/ml-operations?window_minutes=60&chart_minutes=15',
    '/api/v1/cases/analytics/operations-summary',
  ]);

  const beforeManualRefresh = requests.length;
  await element('#refresh-button').handlers.click({ type: 'click' });
  assert.equal(requests.length - beforeManualRefresh, 7);   // includes the KPI summary
});

test('model details show input data, prompt and playbook versions for traceability', () => {
  const html = view.renderTechnicalDetails({ ...example, data_version: 'fraudTest.csv@sha256:abc123',
    trace_id: 'trace-<1>', brief_status: 'READY', brief_model: 'gemini', prompt_version: 'v11',
    playbook_version: 'common-playbook@2.1#sha256:def' });
  assert.match(html, /Input data version<\/dt><dd>fraudTest\.csv@sha256:abc123/);
  assert.match(html, /Playbook version<\/dt><dd>common-playbook@2\.1#sha256:def/);
  assert.match(html, /gemini · v11/);
  assert.match(html, /trace-&lt;1&gt;/);
  const legacy = view.renderTechnicalDetails(example);
  assert.match(legacy, /Input data version<\/dt><dd>Not recorded/);
  assert.doesNotMatch(legacy, /Playbook version/);
});

test('drift panel ranks features, shows status and escapes server text', () => {
  const app = readFileSync(resolve(root, 'static/app.js'), 'utf8');
  const functionText = app.slice(app.indexOf('const MONITORING_REFRESH_MS'), app.indexOf('async function loadMonitoringPanel('));
  const elements = {};
  const $ = (selector) => (elements[selector] ||= { innerHTML: '', textContent: '', className: '' });
  const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' })[c]);
  const render = vm.runInNewContext(`${functionText}; renderDrift`, { $, escapeHtml, Intl, Number, Math });
  render({
    overall_status: 'significant', model_version: 'xgb-<b>', thresholds: { min_rows: 200 },
    window: { scored_rows: 5000 }, baseline: { reference: 'validation', rows: 194502 },
    score: { psi: 0.04, status: 'stable' }, review_rate: { expected_rate: 0.01, actual_rate: 0.025 },
    data_quality: { unscored_rate: 0.002, unscored: 10, rows: 5010 },
    features: [
      { feature: 'trans_count_7d', label: 'Transactions in the previous 7 days', psi: 3.1, status: 'significant',
        missing_rate: 0, top_shift: { bin: '<= 9', expected: 0.11, actual: 1 } },
      { feature: 'amt', label: '<img src=x>', psi: 0.02, status: 'stable', missing_rate: 0.05, top_shift: null },
    ],
  });
  const html = elements['#dashboard-drift'].innerHTML;
  assert.equal(elements['#dashboard-drift-status'].textContent, 'Significant drift');
  assert.match(elements['#dashboard-drift-status'].className, /drift-significant/);
  assert.match(html, /Transactions in the previous 7 days/);
  assert.match(html, /&lt;= 9 · 11% → 100%/);
  assert.match(html, /1% → 2\.5%/);
  assert.match(html, /missing 5%/);
  assert.match(html, /xgb-&lt;b&gt;/);
  assert.doesNotMatch(html, /<img|xgb-<b>/);
  assert.ok(html.indexOf('Transactions in the previous 7 days') < html.indexOf('&lt;img'));

  render({ overall_status: 'insufficient_data', window: { scored_rows: 0 }, thresholds: { min_rows: 200 } });
  assert.match(elements['#dashboard-drift'].innerHTML, /No scored transactions yet/);
  assert.equal(elements['#dashboard-drift-status'].textContent, 'Not enough data');
});

test('online detection panel shows delayed-label recall and pending labels', () => {
  const app = readFileSync(resolve(root, 'static/app.js'), 'utf8');
  const functionText = app.slice(app.indexOf('const MONITORING_REFRESH_MS'), app.indexOf('function loadPerformance('));
  const elements = {};
  const $ = (selector) => (elements[selector] ||= { innerHTML: '', textContent: '', className: '' });
  const escapeHtml = (value) => String(value ?? '');
  const render = vm.runInNewContext(`${functionText}; renderPerformance`, { $, escapeHtml, Intl, Number, Math });
  render({
    status: 'below_target', target_recall: 0.9, min_labelled_frauds: 20,
    labels: { evaluated: 4200, labelled: 4200, pending: 800, coverage: 0.84, lag_seconds: { p50: 31, p95: 5400 } },
    routing: { frauds: 40, true_positives: 34, false_negatives: 6, false_positives: 12, recall: 0.85,
      precision: 0.739, high_recall: 0.7, review_rate: 0.011 },
    unscored: { labelled: 3, frauds: 2 },
  });
  const html = elements['#dashboard-performance'].innerHTML;
  assert.equal(elements['#dashboard-performance-status'].textContent, 'Recall below target');
  assert.match(elements['#dashboard-performance-status'].className, /drift-significant/);
  assert.match(html, /85%/);
  assert.match(html, /34 of 40 labelled frauds/);
  assert.match(html, /target 90%/);
  assert.match(html, /2 unscored frauds sent to manual review/);
  assert.match(html, /800 pending · lag p50 31 s, p95 90 min/);

  render({ status: 'insufficient_labels', labels: { evaluated: 0, labelled: 0, pending: 300 }, routing: {} });
  assert.match(elements['#dashboard-performance'].innerHTML, /No ground-truth labels yet · 300 scored transactions are waiting/);
  assert.equal(elements['#dashboard-performance-status'].textContent, 'Not enough labels');
});
