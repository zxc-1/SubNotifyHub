import assert from 'node:assert/strict';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

const ROOT = process.cwd();
const CLOUD115_PATH = 'static/admin_config/src/pages/cloud115.js';
const MODAL_PATH = 'static/admin_config/src/components/modal.js';

function makeJsonResponse(payload) {
    const text = JSON.stringify(payload);
    return {
        ok: true,
        status: 200,
        async json() { return JSON.parse(text); },
        async text() { return text; },
    };
}

class TinyTarget {
    constructor() {
        this._listeners = new Map();
    }

    addEventListener(type, callback) {
        if (!callback) return;
        if (!this._listeners.has(type)) {
            this._listeners.set(type, new Set());
        }
        this._listeners.get(type).add(callback);
    }

    removeEventListener(type, callback) {
        this._listeners.get(type)?.delete(callback);
    }

    dispatchEvent(event) {
        event.target = this;
        for (const callback of Array.from(this._listeners.get(event.type) || [])) {
            callback.call(this, event);
        }
        return true;
    }
}

class FakeEvent {
    constructor(type, init = {}) {
        this.type = type;
        this.bubbles = !!init.bubbles;
        this.detail = init.detail;
        this.target = null;
    }
}

class FakeCustomEvent extends FakeEvent {}

class FakeClassList {
    constructor(initial = []) {
        this._set = new Set(initial);
    }

    add(...names) {
        names.forEach((name) => this._set.add(name));
    }

    remove(...names) {
        names.forEach((name) => this._set.delete(name));
    }

    contains(name) {
        return this._set.has(name);
    }

    toggle(name, force) {
        if (force === undefined) {
            if (this._set.has(name)) {
                this._set.delete(name);
                return false;
            }
            this._set.add(name);
            return true;
        }
        if (force) this._set.add(name);
        else this._set.delete(name);
        return !!force;
    }
}

class FakeElement extends TinyTarget {
    constructor(id, { classes = [], value = '', textContent = '' } = {}) {
        super();
        this.id = id;
        this.classList = new FakeClassList(classes);
        this.value = value;
        this.textContent = textContent;
        this.dataset = {};
        this.hidden = false;
        this.innerHTML = '';
        this.tagName = 'DIV';
        this.attributes = new Map();
        this.style = {
            transform: '',
            removeProperty(name) {
                if (name === 'transform') this.transform = '';
            },
        };
    }

    setAttribute(name, value) {
        this.attributes.set(name, String(value));
    }

    getAttribute(name) {
        return this.attributes.get(name) ?? null;
    }

    removeAttribute(name) {
        this.attributes.delete(name);
    }

    querySelector() {
        return null;
    }

    querySelectorAll() {
        return [];
    }

    closest() {
        return null;
    }

    focus() {}

    blur() {}
}

class FakeDocument extends TinyTarget {
    constructor() {
        super();
        this.body = new FakeElement('body');
        this.activeElement = { tagName: 'BODY' };
        this._elements = new Map();
        this._modalOverlays = [];
    }

    register(element) {
        this._elements.set(element.id, element);
        return element;
    }

    registerOverlay(element) {
        this._modalOverlays.push(element);
        return this.register(element);
    }

    getElementById(id) {
        return this._elements.get(id) || null;
    }

    querySelector(selector) {
        if (selector.startsWith('#')) {
            return this.getElementById(selector.slice(1));
        }
        if (selector === '.modal-overlay.open') {
            return this._modalOverlays.find((overlay) => overlay.classList.contains('open')) || null;
        }
        return null;
    }

    querySelectorAll(selector) {
        if (selector === '.modal-overlay.open') {
            return this._modalOverlays.filter((overlay) => overlay.classList.contains('open'));
        }
        return [];
    }

    createElement(tagName) {
        const element = new FakeElement(tagName);
        element.tagName = String(tagName).toUpperCase();
        return element;
    }
}

async function importFresh(relPath) {
    const url = pathToFileURL(path.join(ROOT, relPath));
    url.searchParams.set('t', `${Date.now()}-${Math.random()}`);
    return import(url.href);
}

async function withHarness(run) {
    const savedGlobals = {
        document: globalThis.document,
        window: globalThis.window,
        location: globalThis.location,
        performance: globalThis.performance,
        Event: globalThis.Event,
        CustomEvent: globalThis.CustomEvent,
        fetch: globalThis.fetch,
        setTimeout: globalThis.setTimeout,
        clearTimeout: globalThis.clearTimeout,
    };

    const document = new FakeDocument();
    const modalEl = document.registerOverlay(new FakeElement('cloud115QrModal', { classes: ['modal-overlay'] }));
    document.register(new FakeElement('cloud115QrStatus'));
    document.register(new FakeElement('cloud115QrImg'));
    document.register(new FakeElement('cloud115_qr_app', { value: 'alipaymini' }));
    document.register(new FakeElement('cloud115_cookie'));

    const realSetTimeout = savedGlobals.setTimeout;
    const realClearTimeout = savedGlobals.clearTimeout;
    const wait = (ms) => new Promise((resolve) => realSetTimeout(resolve, ms));

    const startPayloads = [];
    const pollUrls = [];
    let startCount = 0;

    Object.assign(globalThis, {
        document,
        window: {
            __CLOUD115_QR_APP_OPTIONS__: [{ value: 'alipaymini', label: 'Alipay' }],
        },
        location: { origin: 'http://localhost:3000' },
        performance: { now: () => Date.now() },
        Event: FakeEvent,
        CustomEvent: FakeCustomEvent,
        setTimeout(fn, ms = 0, ...args) {
            return realSetTimeout(fn, ms >= 1000 ? 10 : ms, ...args);
        },
        clearTimeout(id) {
            return realClearTimeout(id);
        },
        async fetch(url) {
            const href = String(url);
            if (href.includes('/cloud115/qrcode/start')) {
                startCount += 1;
                const payload = {
                    qid: `qid-${startCount}`,
                    qtoken: `qtoken-${startCount}`,
                    png_base64: 'abc',
                };
                startPayloads.push(payload);
                return makeJsonResponse({ success: true, data: payload });
            }
            if (href.includes('/cloud115/qrcode/poll')) {
                pollUrls.push(href);
                return makeJsonResponse({
                    success: true,
                    data: { status: 0, detail: `poll-${pollUrls.length}` },
                });
            }
            throw new Error(`Unexpected fetch: ${href}`);
        },
    });

    try {
        const [cloud115, modal] = await Promise.all([
            importFresh(CLOUD115_PATH),
            importFresh(MODAL_PATH),
        ]);
        await run({
            cloud115,
            modal,
            modalEl,
            pollUrls,
            startPayloads,
            wait,
        });
    } finally {
        Object.assign(globalThis, savedGlobals);
    }
}

test('showQrLogin stops polling once the qr modal closes during the wait gap', async () => {
    await withHarness(async ({ cloud115, modal, pollUrls, wait }) => {
        const runPromise = cloud115.showQrLogin();

        await wait(12);
        modal.closeModal('cloud115QrModal');
        await wait(40);
        await runPromise;

        assert.equal(
            pollUrls.length,
            1,
            `expected only the in-flight poll before close, got ${pollUrls.length}: ${pollUrls.join(', ')}`
        );
    });
});

test('showQrLogin invalidates the previous polling session when reopened', async () => {
    await withHarness(async ({ cloud115, pollUrls, wait }) => {
        const firstRun = cloud115.showQrLogin();

        await wait(5);
        const secondRun = cloud115.showQrLogin();

        await wait(35);
        cloud115.abortQrLogin();
        await Promise.all([firstRun, secondRun]);

        const qids = new Set(pollUrls.map((href) => new URL(href).searchParams.get('qid')));
        assert.equal(qids.has('qid-1'), false, `stale qid should not continue polling: ${pollUrls.join(', ')}`);
        assert.equal(qids.has('qid-2'), true, `latest qid should still poll: ${pollUrls.join(', ')}`);
    });
});
