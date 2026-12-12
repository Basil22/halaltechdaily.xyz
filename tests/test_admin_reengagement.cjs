const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function setup({fail = false, running = false} = {}) {
    const buttons = [false, true].map(disabled => ({
        disabled, attributes: {},
        hasAttribute(key) { return key in this.attributes; },
        setAttribute(key, value) { this.attributes[key] = value; },
        getAttribute(key) { return this.attributes[key]; }
    }));
    const status = {textContent: ''};
    const toast = {textContent: '', style: {}, classList: {add() {}, remove() {}}};
    const requests = [], timers = [];
    const state = {status: running ? 'running' : 'idle'};
    const context = {
        document: {querySelectorAll: () => buttons, getElementById: id => id === 'toast' ? toast : status},
        window: {location: {search: ''}}, URLSearchParams, confirm: () => true,
        setTimeout() {}, setInterval(fn) { timers.push(fn); return timers.length; }, clearInterval() {},
        fetch: async (url, options) => {
            requests.push({url, options});
            if (options) return {ok: !fail, json: async () => fail ? {error: 'Ineligible'} : {status: 'running'}};
            return {ok: true, json: async () => ({status: state.status, message: state.status})};
        }
    };
    const template = fs.readFileSync(path.join(__dirname, '../templates/admin_unsubscribed.html'), 'utf8');
    const script = template.match(/<script>([\s\S]*?)<\/script>/g).at(-1).replace(/^<script>|<\/script>$/g, '');
    vm.runInNewContext(script, context);
    return {context, buttons, status, toast, requests, timers, state};
}
const settle = () => new Promise(resolve => setImmediate(resolve));

test('individual action posts only its record ID and preserves ineligible disabled buttons', async () => {
    const ui = setup(); await settle();
    await ui.context.sendWeMissYou(7);
    const request = ui.requests.find(r => r.options);
    assert.deepEqual(JSON.parse(request.options.body), {record_id: 7});
    assert.ok(ui.buttons.every(b => b.disabled));
    ui.state.status = 'done';
    await ui.timers[0]();
    assert.equal(ui.buttons[0].disabled, false);
    assert.equal(ui.buttons[1].disabled, true);
});

test('bulk action posts an empty object and API rejection restores eligible controls', async () => {
    const ui = setup({fail: true}); await settle();
    await ui.context.sendWeMissYou();
    assert.deepEqual(JSON.parse(ui.requests.find(r => r.options).options.body), {});
    assert.equal(ui.buttons[0].disabled, false);
    assert.equal(ui.buttons[1].disabled, true);
    assert.equal(ui.toast.textContent, 'Ineligible');
});

test('opening the page during a running job disables sending and resumes polling', async () => {
    const ui = setup({running: true}); await settle();
    assert.ok(ui.buttons.every(b => b.disabled));
    assert.equal(ui.timers.length, 1);
});
