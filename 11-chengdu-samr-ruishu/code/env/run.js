const env = require('./env_core');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const vm = require('vm');

const root = path.resolve(__dirname, '..');
const nodeProcess = process;
const har = JSON.parse(fs.readFileSync(path.join(root, 'scjg.chengdu.gov.har'), 'utf8'));
const challengeEntry = har.log.entries.find(entry => entry.response.status === 412 && entry.request.url.includes('/cdscjgj/c133654/nav_list.shtml'));
if (!challengeEntry) throw new Error('HAR missing 412 nav_list page');
const decodeContent = content => content.encoding === 'base64' ? Buffer.from(content.text, 'base64').toString('utf8') : content.text;
const challengeHtml = decodeContent(challengeEntry.response.content);
const challengeScriptPath = challengeHtml.match(/<script\b[^>]*\bsrc=["']([^"']+)["']/i)?.[1];
if (!challengeScriptPath) throw new Error('412 HTML missing challenge script reference');
const challengeJsUrl = new URL(challengeScriptPath, challengeEntry.request.url).href;
const challengeJsEntry = har.log.entries.find(entry => entry.response.status === 200 && entry.request.url === challengeJsUrl);
if (!challengeJsEntry) throw new Error(`HAR missing challenge script: ${challengeJsUrl}`);
const challengeJs = decodeContent(challengeJsEntry.response.content);
const bundledChallengeJs = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
const challengeJsMatchesBundle = crypto.createHash('sha256').update(challengeJs).digest('hex') === crypto.createHash('sha256').update(bundledChallengeJs).digest('hex');
const firstEntry = challengeEntry;
const successEntry = har.log.entries.find(entry => entry.response.status === 200 && entry.request.url.includes('/cdscjgj/c133654/nav_list.shtml'));
const pageUrl = firstEntry.request.url;
const parsedUrl = new URL(pageUrl);
const userAgent = firstEntry.request.headers.find(item => item.name.toLowerCase() === 'user-agent')?.value || 'Mozilla/5.0';
const nsd = Number(challengeHtml.match(/\$_ts\.nsd\s*=\s*(\d+)/)?.[1]);
const cd = JSON.parse(challengeHtml.match(/\$_ts\.cd\s*=\s*("(?:[^"\\]|\\.)*")/)?.[1]);
if (!nsd || !cd) throw new Error('412 HTML missing $_ts.nsd or $_ts.cd');

const trace = [];
const digest = value => crypto.createHash('sha256').update(String(value)).digest('hex');
const record = (kind, data) => trace.push({ kind, data });
const cookies = new Map((firstEntry.request.cookies || []).map(cookie => [cookie.name, cookie.value]));
for (const header of firstEntry.response.headers.filter(item => item.name.toLowerCase() === 'set-cookie')) {
    const pair = header.value.split(';', 1)[0];
    const separator = pair.indexOf('=');
    if (separator > 0) cookies.set(pair.slice(0, separator), pair.slice(separator + 1));
}
const expectedCookies = new Map((successEntry?.request.cookies || []).map(cookie => [cookie.name, cookie.value]));
if (Object.prototype.hasOwnProperty.call(process.env, 'RUISHU_COOKIE_P')) {
    if (process.env.RUISHU_COOKIE_P) cookies.set('azSsQE5NvspcP', process.env.RUISHU_COOKIE_P);
    else cookies.delete('azSsQE5NvspcP');
}
if (process.env.RUISHU_COOKIE_O) cookies.set('azSsQE5NvspcO', process.env.RUISHU_COOKIE_O);

class NodeStub {
    constructor(tagName = '') {
        this.tagName = String(tagName).toUpperCase();
        this.nodeName = this.tagName;
        this.nodeType = this.tagName === '#TEXT' ? 3 : 1;
        this.parentNode = null;
        this.parentElement = null;
        this.ownerDocument = null;
        this.childNodes = [];
        this.children = this.childNodes;
        this.attributes = new Map();
        this.style = {};
        this.className = '';
        this.id = '';
        this.name = '';
        this.type = '';
        this.value = '';
        this._innerHTML = '';
        this.innerText = '';
        this.textContent = '';
        this.offsetWidth = 100;
        this.offsetHeight = 20;
        this.clientWidth = 100;
        this.clientHeight = 20;
        this.scrollWidth = 100;
        this.scrollHeight = 20;
        this.listeners = new Map();
        Object.defineProperty(this, 'innerHTML', {
            configurable: true,
            get: () => this._innerHTML,
            set: value => {
                this._innerHTML = String(value);
                record('innerHTML_set', { tag: this.tagName, valueLength: this._innerHTML.length, valueSha256: digest(this._innerHTML) });
                this.childNodes.length = 0;
                const markup = this._innerHTML;
                const tagPattern = /<([a-z][\w-]*)([^>]*)>/gi;
                let match;
                while ((match = tagPattern.exec(markup))) {
                    const element = new NodeStub(match[1]);
                    const attributes = match[2] || '';
                    for (const attribute of attributes.matchAll(/([\w:-]+)=["']([^"']*)["']/g)) element.setAttribute(attribute[1], attribute[2]);
                    this.appendChild(element);
                }
            },
        });
    }

    appendChild(child) {
        if (!child) return child;
        if (child.parentNode && child.parentNode !== this) child.parentNode.removeChild(child);
        child.parentNode = this;
        child.parentElement = this;
        child.ownerDocument = this.ownerDocument;
        this.childNodes.push(child);
        return child;
    }

    removeChild(child) {
        record('removeChild', { tag: child?.tagName || null });
        const index = this.childNodes.indexOf(child);
        if (index >= 0) this.childNodes.splice(index, 1);
        if (child) child.parentNode = child.parentElement = null;
        return child;
    }

    insertBefore(child, before) {
        if (!before || !this.childNodes.includes(before)) return this.appendChild(child);
        child.parentNode = this;
        child.parentElement = this;
        child.ownerDocument = this.ownerDocument;
        this.childNodes.splice(this.childNodes.indexOf(before), 0, child);
        return child;
    }

    cloneNode(deep = false) {
        const copy = Object.assign(new NodeStub(this.tagName), this);
        copy.childNodes = [];
        if (deep) this.childNodes.forEach(child => copy.appendChild(child.cloneNode(true)));
        return copy;
    }

    setAttribute(name, value) {
        const key = String(name);
        const text = String(value);
        record('setAttribute', { tag: this.tagName, name: key, valueLength: text.length, valueSha256: digest(text) });
        this.attributes.set(key, text);
        this[key] = text;
        if (key === 'class') this.className = text;
        if (key === 'id') this.id = text;
    }

    getAttribute(name) {
        record('getAttribute', { tag: this.tagName, name: String(name) });
        const key = String(name);
        return this.attributes.has(key) ? this.attributes.get(key) : null;
    }

    removeAttribute(name) { this.attributes.delete(String(name)); }

    addEventListener(type, handler) {
        const key = String(type);
        if (!this.listeners.has(key)) this.listeners.set(key, []);
        this.listeners.get(key).push(handler);
    }

    removeEventListener(type, handler) {
        const list = this.listeners.get(String(type)) || [];
        this.listeners.set(String(type), list.filter(item => item !== handler));
    }

    dispatchEvent(event) {
        for (const handler of this.listeners.get(String(event?.type)) || []) handler.call(this, event);
        return true;
    }

    getElementsByTagName(tag) {
        record('getElementsByTagName', { tag: String(tag).toLowerCase() });
        const wanted = String(tag).toUpperCase();
        const result = [];
        const visit = node => {
            for (const child of node.childNodes) {
                if (wanted === '*' || child.tagName === wanted) result.push(child);
                visit(child);
            }
        };
        visit(this);
        return result;
    }

    getElementsByClassName(name) {
        return this.getElementsByTagName('*').filter(node => String(node.className).split(/\s+/).includes(String(name)));
    }

    querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }

    querySelectorAll(selector) {
        const text = String(selector).trim();
        if (!text) return [];
        if (text.startsWith('#')) return this.getElementsByTagName('*').filter(node => node.id === text.slice(1));
        if (text.startsWith('.')) return this.getElementsByClassName(text.slice(1));
        return this.getElementsByTagName(text);
    }

    getBoundingClientRect() { return { x: 0, y: 0, width: 100, height: 20, top: 0, left: 0, right: 100, bottom: 20 }; }
    remove() { this.parentNode?.removeChild(this); }
}

function makeCanvas(element) {
    const context = {
        canvas: element,
        fillStyle: '#000000', strokeStyle: '#000000', font: '10px sans-serif', textBaseline: 'alphabetic',
        measureText(text) { return { width: String(text).length * 6 }; },
        getImageData() { return { data: new Uint8ClampedArray(4), width: 1, height: 1 }; },
        createImageData() { return { data: new Uint8ClampedArray(4), width: 1, height: 1 }; },
        createLinearGradient() { return { addColorStop() {} }; },
        createRadialGradient() { return { addColorStop() {} }; },
        createPattern() { return null; },
        isPointInPath() { return false; }, isPointInStroke() { return false; },
    };
    for (const method of ['save', 'restore', 'scale', 'rotate', 'translate', 'transform', 'setTransform', 'resetTransform', 'clearRect', 'fillRect', 'strokeRect', 'beginPath', 'closePath', 'moveTo', 'lineTo', 'bezierCurveTo', 'quadraticCurveTo', 'arc', 'arcTo', 'rect', 'fill', 'stroke', 'clip', 'fillText', 'strokeText', 'putImageData', 'drawImage', 'setLineDash']) context[method] = () => {};
    return context;
}

const canvasDataUrls = [
    'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAsAAAADCAYAAABF//VLAAAAIklEQVR4AZTKMQ0AAAwCwQYrnfE/owwswCe/HcR3O25owgEAAP//1UhZPQAAAAZJREFUAwD3uha3LIetTgAAAABJRU5ErkJggg==',
    'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAMgAAAAyCAYAAAAZUZThAAAQAElEQVR4AexZCXgUxbb+q3t6JpNtZkIIIiBL2LfLFhBBMIiAcK8+0IiKioDIVeQiXkFQVESvCvJkFwVR3hUEAUUB2RQQCCIkQNiXEBIgQACTTJLZp7vqVXUSDEue3BjeF0',
    'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAASwAAACWCAYAAABkW7XSAAAMm0lEQVR4AeydTYgsVxXH//cNLoKCi4AiIkFRIaAoqOupjYgKfqCCLgQ/EBEjKCIuVHoaAhGULFxIwICCEtGFCApKFj6eEhFURvIkj5jICz4hQhYRRMTMTFfunZl+9Kuu7q',
];
let canvasDataUrlIndex = 0;

function makeElement(tagName) {
    const element = new NodeStub(tagName);
    if (element.tagName === 'CANVAS') {
        element.width = 300;
        element.height = 150;
        element.getContext = () => (element._context ||= makeCanvas(element));
        element.toDataURL = () => canvasDataUrls[Math.min(canvasDataUrlIndex++, canvasDataUrls.length - 1)];
    }
    if (element.tagName === 'A' || element.tagName === 'AREA') {
        let anchorUrl = new URL('about:blank');
        Object.defineProperties(element, {
            href: { configurable: true, get: () => anchorUrl.href, set: value => { anchorUrl = new URL(String(value), pageUrl); } },
            protocol: { configurable: true, get: () => anchorUrl.protocol },
            hostname: { configurable: true, get: () => anchorUrl.hostname },
            host: { configurable: true, get: () => anchorUrl.host },
            port: { configurable: true, get: () => anchorUrl.port },
            pathname: { configurable: true, get: () => anchorUrl.pathname },
            search: { configurable: true, get: () => anchorUrl.search },
            hash: { configurable: true, get: () => anchorUrl.hash },
        });
    }
    if (element.tagName === 'IFRAME') {
        element.contentWindow = { location: { href: 'about:blank' } };
        element.contentDocument = null;
    }
    if (element.tagName === 'SCRIPT') element.src = '';
    return element;
}

const html = new NodeStub('html');
const head = new NodeStub('head');
const body = new NodeStub('body');
const bodyText = new NodeStub('#text');
bodyText.textContent = '\n';
body.appendChild(bodyText);
const meta = makeElement('meta');
meta.id = 'PIFb0UYYzxme';
meta.content = challengeHtml.match(/<meta[^>]+id=["']PIFb0UYYzxme["'][^>]+content=["']([^"']+)["']/i)?.[1] || '';
meta.setAttribute('id', meta.id);
meta.setAttribute('content', meta.content);
meta.setAttribute('r', 'm');
const bootstrapScript = makeElement('script');
bootstrapScript.textContent = '$_ts=window["$_ts"];if(!$_ts)$_ts={};';
bootstrapScript.setAttribute('r', 'm');
const script = makeElement('script');
script.src = new URL(challengeHtml.match(/<script[^>]+src=["']([^"']+)["']/i)?.[1] || '', pageUrl).href;
script.setAttribute('src', script.src);
script.setAttribute('r', 'm');
const tailScript = makeElement('script');
tailScript.textContent = '_$gD();';
tailScript.setAttribute('r', 'm');
head.appendChild(meta);
head.appendChild(bootstrapScript);
head.appendChild(script);
for (let index = 0; index < 12; index += 1) head.appendChild(new NodeStub('script'));
html.appendChild(head);
html.appendChild(body);
body.appendChild(tailScript);

const document = new NodeStub('#document');
document.nodeType = 9;
document.documentElement = html;
document.head = head;
document.body = body;
document.currentScript = script;
document.URL = pageUrl;
document.documentURI = pageUrl;
document.domain = parsedUrl.hostname;
document.referrer = '';
document.readyState = 'loading';
document.visibilityState = 'visible';
document.hidden = false;
document.documentMode = null;
document.all = undefined;
document.createElement = tag => { const element = makeElement(tag); element.ownerDocument = document; record('createElement', { tag: String(tag).toLowerCase() }); return element; };
document.createTextNode = text => { const node = new NodeStub('#text'); node.textContent = String(text); return node; };
document.createEvent = type => ({ type, initEvent() {}, preventDefault() {}, stopPropagation() {} });
document.createExpression = () => ({ evaluate() { return { singleNodeValue: null, snapshotLength: 0, snapshotItem() { return null; } }; } });
document.getElementById = id => document.getElementsByTagName('*').find(element => element.id === id) || null;
document.getElementsByTagName = tag => {
    if (String(tag).toLowerCase() === 'html') return [html];
    return html.getElementsByTagName(tag);
};
document.getElementsByClassName = name => html.getElementsByClassName(name);
document.querySelector = selector => html.querySelector(selector);
document.querySelectorAll = selector => html.querySelectorAll(selector);
document.addEventListener = () => {};
document.removeEventListener = () => {};
Object.defineProperty(document, 'cookie', {
    configurable: true,
    get() { const value = [...cookies].map(([name, value]) => `${name}=${value}`).join('; '); record('cookie_get', { names: [...cookies.keys()] }); return value; },
    set(value) { const text = String(value); const pair = text.split(';', 1)[0]; const separator = pair.indexOf('='); if (separator > 0) { const name = pair.slice(0, separator); const cookieValue = pair.slice(separator + 1); record('cookie_set', { name, length: cookieValue.length, sha256: digest(cookieValue) }); cookies.set(name, cookieValue); } else record('cookie_set_invalid', { length: text.length }); },
});

const navigator = {
    userAgent,
    platform: 'Win32',
    language: 'zh-CN',
    languages: ['zh-CN', 'zh', 'en'],
    cookieEnabled: true,
    onLine: true,
    webdriver: false,
    hardwareConcurrency: 6,
    deviceMemory: 16,
    maxTouchPoints: 0,
    productSub: '20030107',
    vendor: 'Google Inc.',
    appName: 'Netscape',
    appCodeName: 'Mozilla',
    appVersion: '5.0 (Windows NT 10.0; Win64; x64)',
    plugins: Array.from({ length: 5 }, (_, index) => ({ name: ['PDF Viewer', 'Chrome PDF Viewer', 'Chromium PDF Viewer', 'Microsoft Edge PDF Viewer', 'WebKit built-in PDF'][index] })),
    mimeTypes: [{ type: 'application/pdf' }, { type: 'text/pdf' }],
    sendBeacon() { return true; },
    webkitPersistentStorage: {},
    getBattery() { return Promise.resolve({ charging: true, chargingTime: 0, dischargingTime: Infinity, level: 1 }); },
    connection: { effectiveType: '4g', rtt: 0, downlink: 10, saveData: false },
    javaEnabled() { return false; },
};
const location = {
    href: pageUrl, origin: parsedUrl.origin, protocol: parsedUrl.protocol, host: parsedUrl.host, hostname: parsedUrl.hostname,
    port: parsedUrl.port, pathname: parsedUrl.pathname, search: parsedUrl.search, hash: parsedUrl.hash,
    reload() {}, replace() {}, assign() {}, toString() { return this.href; },
};
const performance = { now: () => Date.now(), timing: { navigationStart: Date.now() }, getEntries: () => [], getEntriesByType: () => [], getEntriesByName: () => [] };
const window = {
    document, navigator, location, screen: { width: 1280, height: 720, availWidth: 1280, availHeight: 720, colorDepth: 24, pixelDepth: 24 },
    innerWidth: 1280, innerHeight: 720, outerWidth: 1280, outerHeight: 720, devicePixelRatio: 1,
    performance, setTimeout, clearTimeout,
    setInterval(callback, delay, ...args) { record('setInterval', { ms: Number(delay) || 0 }); return setTimeout(() => typeof callback === 'function' && callback(...args), Math.min(Number(delay) || 0, 10)); },
    clearInterval, requestAnimationFrame(callback) { return setTimeout(callback, 16); }, cancelAnimationFrame: clearTimeout,
    addEventListener() {}, removeEventListener() {}, dispatchEvent() { return true; },
    Math, Date, JSON, Array, Object, String, Number, Boolean, RegExp, Error, TypeError, RangeError,
    Uint8Array, Uint8ClampedArray, Int8Array, Int16Array, Float32Array, Float64Array, ArrayBuffer, DataView,
    Map, Set, WeakMap, WeakSet, Promise, Proxy, Reflect, Symbol, console,
    btoa(value) { return Buffer.from(String(value), 'binary').toString('base64'); },
    atob(value) { return Buffer.from(String(value), 'base64').toString('binary'); },
    getComputedStyle() { return { getPropertyValue() { return ''; } }; },
    matchMedia() { return { matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} }; },
    XMLHttpRequest: function XMLHttpRequest() {}, Image: function Image() {}, Audio: function Audio() {}, DOMParser: function DOMParser() {},
    open() { return null; }, close() {}, alert() {}, confirm() { return false; }, prompt() { return null; },
    chrome: { runtime: {}, app: {}, loadTimes() { return {}; }, csi() { return {}; } },
};
window.eval = eval;
window.Function = Function;
window.parseInt = parseInt;
window.unescape = unescape;
window.encodeURIComponent = encodeURIComponent;
window.window = window.self = window.top = window.parent = window.globalThis = window;
window.$_ts = { nsd, cd };

const documentProxy = env.createProxy(document, 'document', 0);
const navigatorProxy = env.createProxy(navigator, 'navigator', 0);
const locationProxy = env.createProxy(location, 'location', 0);
window.document = documentProxy;
window.navigator = navigatorProxy;
window.location = locationProxy;
env.init({ window, document: documentProxy, navigator: navigatorProxy, location: locationProxy });
const sandbox = vm.createContext(window, { name: 'ruishu-env-patch', codeGeneration: { strings: true, wasm: false } });
sandbox.URL = URL;
sandbox.URLSearchParams = URLSearchParams;
sandbox.TextEncoder = TextEncoder;
sandbox.TextDecoder = TextDecoder;
sandbox.crypto = crypto.webcrypto;
sandbox.performance = performance;
sandbox.screen = window.screen;
let evalCount = 0;
const runErrors = [];
const originalEval = sandbox.eval;
sandbox.eval = source => {
    evalCount += 1;
    const generatedSource = String(source);
    if (nodeProcess.env.RUISHU_SAVE_EVAL === '1') fs.writeFileSync(path.join(__dirname, 'generated_eval.js'), generatedSource, 'utf8');
    return vm.runInContext(generatedSource, sandbox, { timeout: 15000, filename: 'generated_eval.js' });
};

try {
    vm.runInContext(challengeJs, sandbox, { timeout: 15000, filename: 'main.js' });
    vm.runInContext("if (typeof window._$gD === 'function') window._$gD();", sandbox, { timeout: 15000 });
} catch (error) {
    runErrors.push({ name: error.name, message: error.message, stack: error.stack?.split('\n').filter(line => /^\s+at /.test(line)).slice(0, 8) || [] });
    console.error(`${error.name}: ${error.message}`);
    console.error(error.stack?.split('\n').filter(line => /^\s+at /.test(line)).slice(0, 8).join('\n'));
}

const generated = [...cookies].map(([name, value]) => ({ name, length: value.length, sha256: crypto.createHash('sha256').update(value).digest('hex') }));
const comparison = [...cookies].filter(([name]) => expectedCookies.has(name)).map(([name, value]) => ({ name, generatedLength: value.length, harSuccessLength: expectedCookies.get(name).length, exactMatch: value === expectedCookies.get(name) }));
const descriptorSnapshot = object => Object.fromEntries(['cookie', 'userAgent', 'platform', 'webdriver'].map(key => {
    const descriptor = Object.getOwnPropertyDescriptor(object, key);
    return [key, descriptor ? { configurable: descriptor.configurable, enumerable: descriptor.enumerable, hasGetter: typeof descriptor.get === 'function', hasSetter: typeof descriptor.set === 'function', writable: 'writable' in descriptor ? descriptor.writable : undefined } : null];
}));
const rawDiagnostics = env.report();
const diagnostics = { errors: rawDiagnostics.errors.length, undefined: rawDiagnostics.undefined, calls: Object.fromEntries(Object.entries(rawDiagnostics.calls).map(([name, call]) => [name, call.count])) };
const result = { phase: 'baseline', input: { challengeUrl: firstEntry.request.url, challengeScriptUrl: challengeJsUrl, challengeScriptSha256: digest(challengeJs), bundleSha256MatchesHar: challengeJsMatchesBundle }, nsd, evalCount, generated, comparison, cookieNames: [...cookies.keys()], descriptorSnapshot: { document: descriptorSnapshot(document), navigator: descriptorSnapshot(navigator) }, diagnostics, errors: runErrors, traceCount: trace.length, traceKinds: [...new Set(trace.map(item => item.kind))], trace: trace.slice(0, 200) };
fs.writeFileSync(path.join(__dirname, 'auth_output.json'), JSON.stringify(result, null, 2), 'utf8');
console.log(JSON.stringify(result, null, 2));
