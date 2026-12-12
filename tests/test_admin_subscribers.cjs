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
    closest(selector) { return selector === 'a[data-subscriber-navigation]' ? (this.navigation ? this : null) : (this.navigation ? null : this); }
    setAttribute(key, value) { this[key] = value; }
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
        'subscriber-navigation-status', 'resend-progress', 'resend-done', 'resend-progress-bar', 'resend-sent',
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
    const windowListeners = {};
    const historyEntries = [];
    const context = {
        document:{hidden:false, getElementById:id => elements[id], createElement:() => new Element(), addEventListener() {}},
        window:{addEventListener(name, fn) { windowListeners[name] = fn; }},
        location:{href:'http://localhost/admin?status=pending&page=2', search:'?status=pending&page=2'},
        history:{pushState(state, unused, url) {
            historyEntries.push(url);
            context.location.href = new URL(url, 'http://localhost').href;
            context.location.search = new URL(context.location.href).search;
        }},
        URL, FormData: class { constructor(form) { return form.fields; } },
        setInterval:fn => timers.push(fn), URLSearchParams, Date,
        fetch:async (url, options) => {
            requests.push({url, options});
            if (state.fail) throw new Error('Network unavailable');
            if (url.startsWith('/admin/subscriber-table') && state.subscriberFetch) return state.subscriberFetch(url);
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
    return {elements, inline, state, requests, timers, document:context.document, location:context.location, windowListeners, historyEntries};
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

function navigationLink(url, id = 'subscriber-page-next') {
    const link = new Element(id);
    link.navigation = true;
    link.href = url;
    link.inPanel = true;
    return link;
}
function clickLink(ui, url, modifiers = {}) {
    const event = {target: navigationLink(url), button: 0, prevented: false,
        preventDefault() { this.prevented = true; }, ...modifiers};
    const done = ui.elements['subscriber-panel'].listeners.click(event);
    return {event, done};
}

test('subscriber pagination updates only the table and retains filters in history and polling', async () => {
    const ui = setup(); await settle();
    const report = ui.elements['resend-results'].children[0];
    const search = '?status=pending&page=3&per_page=50&region=South+Asia&q=reader';
    const {event, done} = clickLink(ui, '/admin' + search);
    assert.equal(event.prevented, true);
    assert.equal(ui.elements['subscriber-panel']['aria-busy'], 'true');
    await done;
    assert.equal(ui.elements['subscriber-panel'].innerHTML, 'fresh subscriber table');
    assert.equal(ui.elements['subscriber-panel']['aria-busy'], 'false');
    assert.deepEqual(ui.historyEntries, ['/admin' + search]);
    assert.equal(ui.location.search, search);
    assert.equal(ui.elements['resend-results'].children[0], report);
    ui.timers[0](); await settle();
    assert.equal(ui.requests.at(-1).url, '/admin/subscriber-table' + search);
});

test('status tabs and page-size submissions use partial navigation and synchronize filters', async () => {
    const ui = setup(); await settle();
    const inputs = {status: {}, per_page: {}};
    ui.elements['subscriber-filter-form'] = {querySelector(selector) { return inputs[selector.includes('per_page') ? 'per_page' : 'status']; }};
    await clickLink(ui, '/admin?status=confirmed&per_page=50&page=1').done;
    assert.equal(inputs.status.value, 'confirmed');
    assert.equal(inputs.per_page.value, '50');
    const event = {target: {matches: () => true, fields: [['status', 'confirmed'], ['per_page', '100'], ['q', 'reader'], ['page', '3']]},
        preventDefault() { this.prevented = true; }};
    ui.elements['subscriber-panel'].listeners.submit(event); await settle();
    assert.equal(event.prevented, true);
    assert.equal(ui.location.search, '?status=confirmed&per_page=100&q=reader');
    assert.equal(inputs.per_page.value, '100');
});

test('browser Back and Forward refresh subscribers without adding a history entry', async () => {
    const ui = setup(); await settle();
    ui.location.search = '?status=pending&page=1';
    await ui.windowListeners.popstate();
    assert.equal(ui.requests.at(-1).url, '/admin/subscriber-table?status=pending&page=1');
    assert.equal(ui.historyEntries.length, 0);
    assert.equal(ui.elements['subscriber-panel'].innerHTML, 'fresh subscriber table');
});

test('modified clicks retain native new-tab behavior', async () => {
    const ui = setup(); await settle();
    for (const modifiers of [{ctrlKey: true}, {metaKey: true}, {shiftKey: true}, {altKey: true}, {button: 1}]) {
        const {event, done} = clickLink(ui, '/admin?status=pending&page=3', modifiers);
        await done;
        assert.equal(event.prevented, false);
    }
    assert.equal(ui.requests.filter(r => r.url.startsWith('/admin/subscriber-table')).length, 0);
});

test('failed subscriber navigation preserves the previous table and URL and supports retry', async () => {
    const ui = setup(); await settle();
    ui.elements['subscriber-panel'].innerHTML = 'old table';
    ui.state.subscriberFetch = async () => ({ok:false});
    await clickLink(ui, '/admin?status=pending&page=3').done;
    assert.equal(ui.elements['subscriber-panel'].innerHTML, 'old table');
    assert.equal(ui.location.search, '?status=pending&page=2');
    assert.equal(ui.elements['subscriber-panel']['aria-busy'], 'false');
    assert.match(ui.elements['subscriber-navigation-status'].textContent, /Please try again/);
    delete ui.state.subscriberFetch;
    await clickLink(ui, '/admin?status=pending&page=3').done;
    assert.equal(ui.location.search, '?status=pending&page=3');
    assert.equal(ui.elements['subscriber-navigation-status'].textContent, '');
});

test('a delayed automatic refresh cannot overwrite a newly selected subscriber page', async () => {
    const ui = setup(); await settle();
    let resolveOld;
    ui.state.subscriberFetch = () => new Promise(resolve => { resolveOld = resolve; });
    ui.timers[0]();
    delete ui.state.subscriberFetch;
    await clickLink(ui, '/admin?status=pending&page=3').done;
    resolveOld({ok:true, json:async () => ({html:'stale table', confirmed:0, pending:0, total:0})});
    await settle();
    assert.equal(ui.elements['subscriber-panel'].innerHTML, 'fresh subscriber table');
    assert.equal(ui.elements['pending-count'].textContent, 212);
});

test('rapid subscriber navigation keeps only the newest response and history entry', async () => {
    const ui = setup(); await settle();
    let resolveOld;
    ui.state.subscriberFetch = () => new Promise(resolve => { resolveOld = resolve; });
    const old = clickLink(ui, '/admin?status=pending&page=3');
    delete ui.state.subscriberFetch;
    await clickLink(ui, '/admin?status=pending&page=4').done;
    resolveOld({ok:true, json:async () => ({html:'stale table', confirmed:0, pending:0, total:0})});
    await old.done;
    assert.equal(ui.elements['subscriber-panel'].innerHTML, 'fresh subscriber table');
    assert.deepEqual(ui.historyEntries, ['/admin?status=pending&page=4']);
});
