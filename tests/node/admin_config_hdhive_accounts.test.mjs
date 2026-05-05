import assert from 'node:assert/strict';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

const ROOT = process.cwd();
const HDHIVE_PATH = 'static/admin_config/src/pages/hdhive.js';
const STATE_PATH = 'static/admin_config/src/store/state.js';
const DIFF_PATH = 'static/admin_config/src/utils/diff.js';
const FIELD_REGISTRY_PATH = 'static/admin_config/src/utils/fieldRegistry.js';

class FakeElement {
    constructor(id, { value = '' } = {}) {
        this.id = id;
        this.value = value;
        this.hidden = false;
        this.attributes = new Map();
        this.classList = {
            _set: new Set(),
            add: (...names) => names.forEach((name) => this.classList._set.add(name)),
            toggle: (name, force) => {
                if (force) this.classList._set.add(name);
                else this.classList._set.delete(name);
            },
            contains: (name) => this.classList._set.has(name),
            remove: (name) => this.classList._set.delete(name),
        };
        this.innerHTML = '';
        this.textContent = '';
        this.style = {};
        this._listeners = new Map();
    }

    addEventListener(type, callback) {
        if (!this._listeners.has(type)) {
            this._listeners.set(type, new Set());
        }
        this._listeners.get(type).add(callback);
    }

    setAttribute(name, value) {
        this.attributes.set(name, value);
        if (name === 'hidden') this.hidden = true;
    }

    removeAttribute(name) {
        this.attributes.delete(name);
        if (name === 'hidden') this.hidden = false;
    }

    getAttribute(name) {
        return this.attributes.has(name) ? this.attributes.get(name) : null;
    }

    dispatchEvent(event) {
        for (const callback of Array.from(this._listeners.get(event.type) || [])) {
            callback.call(this, event);
        }
    }
}

class FakeDocument {
    constructor() {
        this._elements = new Map();
        this.body = new FakeElement('body');
    }

    register(element) {
        this._elements.set(element.id, element);
        return element;
    }

    getElementById(id) {
        return this._elements.get(id) || null;
    }
}

class FakeEvent {
    constructor(type) {
        this.type = type;
    }
}

async function importFresh(relPath) {
    const url = pathToFileURL(path.join(ROOT, relPath));
    url.searchParams.set('t', `${Date.now()}-${Math.random()}`);
    return import(url.href);
}

async function importStable(relPath) {
    return import(pathToFileURL(path.join(ROOT, relPath)).href);
}

async function withHarness({ currentAccounts, originalAccounts }, run) {
    const savedGlobals = {
        document: globalThis.document,
        window: globalThis.window,
        Event: globalThis.Event,
    };

    const document = new FakeDocument();
    const grid = document.register(new FakeElement('hdhiveAccountsGrid'));
    document.register(new FakeElement('hdhiveAccountsTbody'));
    const mode = document.register(new FakeElement('hdhive_checkin_schedule_mode'));
    const randomGroup = document.register(new FakeElement('hdhiveRandomWindowGroup'));
    const cronGroup = document.register(new FakeElement('hdhiveCronGroup'));
    const randomStart = document.register(new FakeElement('hdhive_checkin_random_window_start'));
    const randomEnd = document.register(new FakeElement('hdhive_checkin_random_window_end'));
    document.register(new FakeElement('hdhiveRandomNextRun'));
    document.register(new FakeElement('hdhiveAdvancedBox'));
    document.register(new FakeElement('hdhiveAccountUsername'));
    document.register(new FakeElement('hdhiveAccountPassword'));
    document.register(new FakeElement('hdhiveAccountRemark'));
    document.register(new FakeElement('hdhiveAccountModalHint'));

    const updateCalls = [];
    let refreshDirtyCalls = 0;
    let syncCompatCalls = 0;
    Object.assign(globalThis, {
        document,
        window: {
            ConfigPage: {
                originalData: {
                    hdhive: { hdhive_accounts: originalAccounts },
                },
                currentData: {
                    hdhive: { hdhive_accounts: currentAccounts },
                },
            },
            updateCurrentData: (id) => updateCalls.push(id),
            refreshDirtyUI: () => { refreshDirtyCalls += 1; },
            syncWindowConfigPage: () => { syncCompatCalls += 1; },
        },
        Event: FakeEvent,
    });

    try {
        const stateModule = await importStable(STATE_PATH);
        const diffModule = await importStable(DIFF_PATH);
        stateModule.state.originalData = {
            hdhive: { hdhive_accounts: originalAccounts },
        };
        stateModule.state.currentData = globalThis.window.ConfigPage.currentData;

        const hdhive = await importFresh(HDHIVE_PATH);
        hdhive.mount();
        globalThis.window.HDHiveUI.renderAccounts();
        await run({
            grid, mode, randomGroup, cronGroup, randomStart, randomEnd, updateCalls,
            refreshDirtyCalls: () => refreshDirtyCalls,
            syncCompatCalls: () => syncCompatCalls,
            countDirtyFields: diffModule.countDirtyFields,
        });
    } finally {
        Object.assign(globalThis, savedGlobals);
    }
}

test('unsaved HDHive accounts do not render a server check-in action', async () => {
    await withHarness({
        currentAccounts: [{ username: 'draft-user', remark: 'Draft', password: 'pw', has_password: true }],
        originalAccounts: [],
    }, async ({ grid }) => {
        assert.match(grid.innerHTML, /保存后可签到/);
        assert.doesNotMatch(grid.innerHTML, /data-action="hdhive-run-checkin-one"/);
    });
});

test('saved HDHive accounts keep the immediate check-in action', async () => {
    await withHarness({
        currentAccounts: [{ username: 'saved-user', remark: 'Saved', has_password: true }],
        originalAccounts: [{ username: 'saved-user', remark: 'Saved', has_password: true }],
    }, async ({ grid }) => {
        assert.match(grid.innerHTML, /data-action="hdhive-run-checkin-one"/);
    });
});

test('HDHive schedule mode toggles the matching input group', async () => {
    await withHarness({
        currentAccounts: [],
        originalAccounts: [],
    }, async ({ mode, randomGroup, cronGroup, updateCalls }) => {
        globalThis.window.ConfigPage.currentData.hdhive.checkin_schedule_mode = 'cron';
        globalThis.window.HDHiveUI.init();

        assert.equal(mode.value, 'cron');
        assert.equal(cronGroup.hidden, false);
        assert.equal(randomGroup.hidden, true);

        mode.value = 'random';
        mode.dispatchEvent(new FakeEvent('change'));

        assert.equal(cronGroup.hidden, true);
        assert.equal(randomGroup.hidden, false);
        assert.equal(updateCalls.includes('hdhive_checkin_schedule_mode'), true);
    });
});

test('hidden form groups stay visually hidden when HDHive switches schedule mode', async () => {
    await withHarness({
        currentAccounts: [],
        originalAccounts: [],
    }, async ({ randomGroup, cronGroup }) => {
        const computeDisplay = (el) => {
            if (el.hidden || el.getAttribute('hidden') !== null) return 'none';
            if (el.className === 'form-group') return 'flex';
            return 'block';
        };

        globalThis.window.HDHiveUI.init();
        globalThis.window.ConfigPage.currentData.hdhive.checkin_schedule_mode = 'cron';
        globalThis.window.HDHiveUI.initRandomScheduleFromConfig();

        assert.equal(randomGroup.hidden, true);
        assert.equal(computeDisplay(randomGroup), 'none');
        assert.equal(cronGroup.hidden, false);
        assert.notEqual(computeDisplay(cronGroup), 'none');
    });
});

test('saving HDHive account drafts refreshes compat dirty UI hooks', async () => {
    await withHarness({
        currentAccounts: [],
        originalAccounts: [],
    }, async ({ refreshDirtyCalls, syncCompatCalls }) => {
        globalThis.window.HDHiveUI.closeAccountModal = () => {};
        globalThis.document.getElementById('hdhiveAccountUsername').value = 'draft-user';
        globalThis.document.getElementById('hdhiveAccountPassword').value = 'draft-pass';
        globalThis.document.getElementById('hdhiveAccountRemark').value = 'Draft';

        globalThis.window.HDHiveUI.saveAccountModal();

        assert.equal(syncCompatCalls() > 0, true);
        assert.equal(refreshDirtyCalls() > 0, true);
    });
});

test('reloading original HDHive data re-renders account cards from current config state', async () => {
    await withHarness({
        currentAccounts: [{ username: 'draft-user', remark: 'Draft', password: 'pw', has_password: true }],
        originalAccounts: [],
    }, async ({ grid }) => {
        assert.match(grid.innerHTML, /draft-user/);

        globalThis.window.ConfigPage.currentData.hdhive.hdhive_accounts = [];
        globalThis.window.HDHiveUI.init();

        assert.match(grid.innerHTML, /暂无账号/);
        assert.doesNotMatch(grid.innerHTML, /draft-user/);
    });
});

test('runtime HDHive check-in results do not dirty persisted config', async () => {
    await withHarness({
        currentAccounts: [{ username: 'saved-user', remark: 'Saved', has_password: true }],
        originalAccounts: [{ username: 'saved-user', remark: 'Saved', has_password: true }],
    }, async ({ countDirtyFields }) => {
        globalThis.window.HDHiveUI._applyCheckinResults([
            { username: 'saved-user', ok: true, kind: 'success', message: '签到成功', ts: '2026-05-04T21:00:00' },
        ]);

        const dirtyCount = countDirtyFields(
            { settings: {}, notifier: {}, telegram: {}, cloud115: {}, forward: {}, hdhive: globalThis.window.ConfigPage.originalData.hdhive },
            { settings: {}, notifier: {}, telegram: {}, cloud115: {}, forward: {}, hdhive: globalThis.window.ConfigPage.currentData.hdhive }
        );
        assert.equal(dirtyCount, 0);
    });
});

test('HDHive cron expressions containing * still count as editable dirty values', async () => {
    const diffModule = await importStable(DIFF_PATH);
    const fieldRegistryModule = await importStable(FIELD_REGISTRY_PATH);

    const originalData = {
        settings: {},
        notifier: {},
        telegram: {},
        cloud115: {},
        forward: {},
        hdhive: {
            checkin_schedule_mode: 'cron',
            checkin_cron: '5 9 * * *',
            hdhive_accounts: [],
        },
    };
    const currentData = {
        settings: {},
        notifier: {},
        telegram: {},
        cloud115: {},
        forward: {},
        hdhive: {
            checkin_schedule_mode: 'cron',
            checkin_cron: '15 6 * * *',
            hdhive_accounts: [],
        },
    };

    const dirtyCount = diffModule.countDirtyFields(originalData, currentData);
    const payload = diffModule.buildSavePayload(originalData, currentData);
    const dirty = diffModule.dirtyServices(originalData, currentData);
    const diffRows = diffModule.renderableDiff(originalData, currentData);

    assert.equal(fieldRegistryModule.FIELD_REGISTRY.hdhive_checkin_cron.sensitive, undefined);
    assert.equal(dirtyCount, 1);
    assert.deepEqual(payload, {
        hdhive: {
            checkin_cron: '15 6 * * *',
        },
    });
    assert.equal(dirty.has('hdhive'), true);
    assert.deepEqual(diffRows, [
        {
            group: 'hdhive',
            rows: [
                {
                    key: 'checkin_cron',
                    oldValue: '5 9 * * *',
                    newValue: '15 6 * * *',
                    sensitive: false,
                },
            ],
        },
    ]);
});
