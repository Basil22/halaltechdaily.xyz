// Exercise the shipped UI script with a small DOM double and mocked HTTP.
// Run: node tests/test_admin_subscribers.cjs
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

class Element {
    constructor(id = '') { this.id = id; this.children = []; this.listeners = {}; this.dataset = {}; this.textContent = ''; this.disabled = false; }
    addEventListener(name, fn) { this.listeners[name] = fn; }
    append(child) { this.children.push(child); }
    replaceChildren() { this.children = []; }
    get options() { return this.children; }
    closest() { return this; }
    contains(node) { return Boolean(node?.inPanel); }
    focus() { this.wasFocused = true; }
    scrollIntoView() { this.wasScrolled = true; }
    matches(selector) { return selector === '.resend-one' && this.id === 'manual'; }
}

function setup({failInitial = false} = {}) {
    const ids = ['subscriber-panel', 'resend-status', 'resend-job', 'resend-results', 'report-page',
        'report-prev', 'report-next', 'retry-failed', 'resume-remaining', 'resend-all-btn',
        'email-toggle', 'confirmed-count', 'pending-count', 'total-count',
        'resend-empty', 'resend-details', 'report-pagination', 'resend-report',
        'resend-progress', 'resend-done', 'resend-progress-bar', 'resend-sent',
        'resend-failed', 'resend-skipped', 'resend-remaining'];
    const elements = Object.fromEntries(ids.map(id => [id, new Element(id)]));
    const inline = new Element(); inline.dataset.feedback = '7';
    const panel = elements['subscriber-panel'];
    panel.querySelectorAll = selector => selector === '[data-feedback]' ? [inline] : [];
    panel.querySelector = () => inline;
    const timers = [];
    const requests = [];
    const report = {id:'job-one', status:'paused', message:'Quota exhausted.', total:3, accepted:0,
        skipped:0, failed:1, unattempted:2, page:1, pages:1,
        jobs:[{id:'job-one', status:'paused', started_at:100}],
        items:[{subscriber_id:7,email:'user@example.test',state:'failed',message:'Daily quota exceeded.'}]};
    const state = {report, fail:failInitial, manual:{outcome:'skipped',code:'already_confirmed',message:'Already confirmed; subscriber list refreshed.'}};
    const context = {
        document:{hidden:false, getElementById:id => elements[id], createElement:() => new Element(), addEventListener() {}},
        window:{addEventListener() {}}, location:{search:'?status=pending&page=2'},
        setInterval:fn => timers.push(fn), URLSearchParams, Date,
        fetch:async (url, options) => {
            requests.push({url, options});
            if (state.fail) throw new Error('Network unavailable');
            if (url.startsWith('/api/admin/resend-status') && state.reportRequest) return state.reportRequest;
            if (url === '/api/admin/resend-all-pending' && state.startRequest) return state.startRequest;
            const data = url.startsWith('/api/admin/resend-status') ? state.report
                : url === '/api/admin/resend-confirmation' ? state.manual
                : url === '/api/admin/resend-all-pending' ? {job_id:'job-two'}
                : {html:'fresh subscriber table', confirmed:30,pending:212,total:242};
            return {ok:true,json:async () => data};
        }
    };
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/admin_subscribers.js'), 'utf8'), context);
    return {elements, inline, state, requests, timers, document:context.document};
}
const settle = async () => { await new Promise(resolve => setImmediate(resolve)); };

test('persistent quota report shows failure reason and recovery actions', async () => {
    const {elements} = setup(); await settle();
    assert.match(elements['resend-status'].textContent, /failed: 1; not attempted: 2/);
    assert.equal(elements['resend-results'].children[0].children[2].textContent, 'Daily quota exceeded.');
    assert.equal(elements['retry-failed'].hidden, false);
    assert.equal(elements['resume-remaining'].hidden, false);
    assert.equal(elements['resend-job'].disabled, false);
});

test('already-confirmed response immediately refreshes table and counts', async () => {
    const {elements, inline, requests} = setup(); await settle();
    const button = new Element('manual'); button.dataset.id = '7';
    await elements['subscriber-panel'].listeners.click({target:button}); await settle();
    assert.match(inline.textContent, /Already confirmed/);
    assert.equal(elements['subscriber-panel'].innerHTML, 'fresh subscriber table');
    assert.equal(elements['confirmed-count'].textContent, 30);
    assert.equal(elements['pending-count'].textContent, 212);
    assert.ok(requests.some(r => r.url === '/admin/subscriber-table?status=pending&page=2'));
});

test('bulk retry starts a new job without losing access to history', async () => {
    const {elements, state, requests, timers} = setup(); await settle();
    state.report = {...state.report,id:'job-two',status:'running',jobs:[{id:'job-two',status:'running',started_at:200}]};
    await elements['retry-failed'].listeners.click(); await settle();
    const start = requests.find(r => r.url === '/api/admin/resend-all-pending');
    assert.deepEqual(JSON.parse(start.options.body), {mode:'failed',job_id:'job-one'});
    assert.equal(elements['resend-all-btn'].disabled, true);
    assert.equal(elements['resend-job'].disabled, false);
    state.report = {...state.report,status:'done',failed:0,accepted:1,unattempted:0};
    timers[1](); await settle();
    assert.equal(elements['resend-all-btn'].disabled, false);
    assert.equal(elements['retry-failed'].hidden, true);
});


test('empty resend history has a disabled placeholder and no empty result table', async () => {
    const {elements, state} = setup(); await settle();
    state.report = {status:'idle', message:'No resend job yet.', jobs:[], items:[], page:1, pages:1};
    await elements['subscriber-panel'].listeners.click({target:elements['email-toggle']}); await settle();
    assert.equal(elements['resend-job'].disabled, true);
    assert.equal(elements['resend-job'].options[0].textContent, 'No resend history yet');
    assert.equal(elements['resend-details'].hidden, true);
    assert.equal(elements['report-pagination'].hidden, true);
    assert.equal(elements['resend-empty'].hidden, false);
    assert.match(elements['resend-empty'].textContent, /No confirmation resends yet/);
    assert.equal(elements['retry-failed'].hidden, true);
});

test('a job with no recipients explains why there is no results table', async () => {
    const {elements, state} = setup(); await settle();
    state.report = {...state.report, status:'done', total:0, accepted:0, failed:0, unattempted:0, items:[]};
    await elements['subscriber-panel'].listeners.click({target:elements['email-toggle']}); await settle();
    assert.equal(elements['resend-job'].disabled, false);
    assert.equal(elements['resend-details'].hidden, true);
    assert.equal(elements['report-pagination'].hidden, true);
    assert.match(elements['resend-empty'].textContent, /no recipients/);
});

test('refresh keeps existing history options and does not disturb an open picker', async () => {
    const {elements, state, document} = setup(); await settle();
    const history = elements['resend-job'];
    const originalOption = history.options[0];
    await elements['subscriber-panel'].listeners.click({target:elements['email-toggle']}); await settle();
    assert.equal(history.options[0], originalOption);
    document.activeElement = history;
    state.report = {...state.report, jobs:[{id:'job-one', status:'done', started_at:100}]};
    await elements['subscriber-panel'].listeners.click({target:elements['email-toggle']}); await settle();
    assert.equal(history.options[0], originalOption);
    assert.equal(history.value, 'job-one');
});

test('automatic refresh preserves an unapplied page-size choice and keyboard focus', async () => {
    const {elements, requests, timers, document} = setup(); await settle();
    const size = new Element('subscriber-page-size');
    size.dataset.appliedSize = '25'; size.value = '50';
    elements[size.id] = size;
    timers[0](); await settle();
    assert.equal(requests.filter(r => r.url.startsWith('/admin/subscriber-table')).length, 0);
    assert.equal(size.value, '50');
    size.value = '25'; document.activeElement = size;
    timers[0](); await settle();
    assert.equal(requests.filter(r => r.url.startsWith('/admin/subscriber-table')).length, 0);
    const next = new Element('subscriber-page-next'); next.inPanel = true;
    elements[next.id] = next; document.activeElement = next;
    timers[0](); await settle();
    assert.equal(elements['subscriber-panel'].innerHTML, 'fresh subscriber table');
    assert.equal(next.wasFocused, true);
});

test('a history loading failure shows a readable placeholder and can recover', async () => {
    const {elements, state} = setup({failInitial:true}); await settle();
    assert.equal(elements['resend-job'].options[0].textContent, 'Resend history unavailable');
    assert.equal(elements['resend-job'].disabled, true);
    assert.match(elements['resend-status'].textContent, /Could not refresh resend results/);
    state.fail = false;
    await elements['resend-job'].listeners.blur(); await settle();
    assert.equal(elements['resend-job'].disabled, false);
    assert.match(elements['resend-status'].textContent, /Quota exhausted/);
});

test('live progress counts all processed outcomes and retains final totals', async () => {
    const {elements, state, timers} = setup(); await settle();
    state.report = {...state.report, status:'running', total:10, accepted:3, failed:1, skipped:2, unattempted:4};
    await elements['resend-job'].listeners.blur(); await settle();
    assert.equal(elements['resend-progress'].hidden, false);
    assert.equal(elements['resend-done'].textContent, 'Done 6 of 10');
    assert.equal(elements['resend-progress-bar'].value, 6);
    assert.equal(elements['resend-progress-bar'].max, 10);
    for (const [name, count] of Object.entries({sent:3, failed:1, skipped:2, remaining:4})) {
        assert.equal(elements['resend-' + name].textContent, count);
    }
    state.report = {...state.report, status:'done', accepted:7, unattempted:0};
    timers[1](); await settle();
    assert.equal(elements['resend-done'].textContent, 'Done 10 of 10');
    assert.equal(elements['resend-progress-bar'].value, 10);
    assert.equal(elements['resend-all-btn'].disabled, false);
});

test('initial status failure retries automatically without refocusing the page', async () => {
    const {elements, state, timers} = setup({failInitial:true}); await settle();
    state.fail = false;
    timers[1](); await settle();
    assert.equal(elements['resend-done'].textContent, 'Done 1 of 3');
    assert.match(elements['resend-status'].textContent, /Quota exhausted/);
});

test('poll failure retains counts and automatically recovers a paused report', async () => {
    const {elements, state, timers} = setup(); await settle();
    state.fail = true;
    await elements['resend-job'].listeners.blur(); await settle();
    assert.equal(elements['resend-done'].textContent, 'Done 1 of 3');
    assert.match(elements['resend-status'].textContent, /Retrying automatically/);
    state.fail = false;
    state.report = {...state.report, status:'interrupted', accepted:1, unattempted:1};
    timers[1](); await settle();
    assert.equal(elements['resend-done'].textContent, 'Done 2 of 3');
    assert.equal(elements['resume-remaining'].hidden, false);
});

test('empty history hides progress and an empty job shows zero counts', async () => {
    const {elements, state} = setup(); await settle();
    state.report = {status:'idle', message:'No resend job yet.', jobs:[], items:[], page:1, pages:1};
    await elements['resend-job'].listeners.blur(); await settle();
    assert.equal(elements['resend-progress'].hidden, true);
    state.report = {...state.report, id:'empty', status:'done', total:0, accepted:0, failed:0, skipped:0, unattempted:0};
    await elements['resend-job'].listeners.blur(); await settle();
    assert.equal(elements['resend-done'].textContent, 'Done 0 of 0');
    assert.equal(elements['resend-progress-bar'].value, 0);
    assert.equal(elements['resend-progress-bar'].max, 1);
});

test('bulk start immediately shows feedback and brings the report into view', async () => {
    const {elements, state} = setup(); await settle();
    let resolveStart;
    state.startRequest = new Promise(resolve => { resolveStart = resolve; });
    elements['subscriber-panel'].listeners.click({target:elements['resend-all-btn']});
    assert.equal(elements['resend-status'].textContent, 'Starting resend job…');
    assert.equal(elements['resend-progress'].hidden, true);
    assert.equal(elements['resend-report'].wasScrolled, true);
    assert.equal(elements['resend-all-btn'].disabled, true);
    state.report = {...state.report, id:'job-two', status:'running'};
    resolveStart({ok:true, json:async () => ({job_id:'job-two'})}); await settle();
    assert.equal(elements['resend-progress'].hidden, false);
    assert.equal(elements['resend-all-btn'].disabled, true);
});

test('a delayed report cannot overwrite counts after switching history jobs', async () => {
    const {elements, state} = setup(); await settle();
    let resolveReport;
    state.reportRequest = new Promise(resolve => { resolveReport = resolve; });
    elements['resend-job'].listeners.blur();
    elements['resend-job'].listeners.change({target:{value:'job-two'}});
    delete state.reportRequest;
    state.report = {...state.report, id:'job-two', total:8, accepted:5, failed:0, skipped:1, unattempted:2};
    resolveReport({ok:true, json:async () => ({...state.report, id:'job-one', accepted:0})});
    await settle();
    assert.equal(elements['resend-job'].value, 'job-two');
    assert.equal(elements['resend-done'].textContent, 'Done 6 of 8');
});
