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
    matches(selector) { return selector === '.resend-one' && this.id === 'manual'; }
}

function setup() {
    const ids = ['subscriber-panel', 'resend-status', 'resend-job', 'resend-results', 'report-page',
        'report-prev', 'report-next', 'retry-failed', 'resume-remaining', 'resend-all-btn',
        'email-toggle', 'confirmed-count', 'pending-count', 'total-count'];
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
    const state = {report, manual:{outcome:'skipped',code:'already_confirmed',message:'Already confirmed; subscriber list refreshed.'}};
    const context = {
        document:{hidden:false, getElementById:id => elements[id], createElement:() => new Element(), addEventListener() {}},
        window:{addEventListener() {}}, location:{search:'?status=pending&page=2'},
        setInterval:fn => timers.push(fn), URLSearchParams, Date,
        fetch:async (url, options) => {
            requests.push({url, options});
            const data = url.startsWith('/api/admin/resend-status') ? state.report
                : url === '/api/admin/resend-confirmation' ? state.manual
                : url === '/api/admin/resend-all-pending' ? {job_id:'job-two'}
                : {html:'fresh subscriber table', confirmed:30,pending:212,total:242};
            return {ok:true,json:async () => data};
        }
    };
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/admin_subscribers.js'), 'utf8'), context);
    return {elements, inline, state, requests, timers};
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
