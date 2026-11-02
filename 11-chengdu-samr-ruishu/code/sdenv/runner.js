const { createRequire } = require('node:module');
const sdenvRequire = createRequire(require.resolve('sdenv'));
const canvasPath = sdenvRequire.resolve('canvas');
require.cache[canvasPath] = {
  id: canvasPath,
  filename: canvasPath,
  loaded: true,
  exports: require('@napi-rs/canvas'),
};

const fs = require('node:fs');
const { jsdom, jsdomFromText, logger } = require('sdenv');
logger.level = 'off';
let dom;
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const writes = [];
const errors = [];
const requests = [];
let reloadCalled = false;
class LocalResources extends jsdom.ResourceLoader {
  fetch(url) {
    const script = input.scripts.find(item => item.src === url);
    return script ? Promise.resolve(Buffer.from(script.code)) : null;
  }
}
dom = jsdomFromText(input.html, {
  url: input.pageUrl,
  referrer: input.pageUrl,
  runScripts: 'dangerously',
  resources: new LocalResources({ userAgent: input.userAgent }),
  consoleConfig: {
    log() {},
    warn() {},
    info() {},
    error(error) { errors.push(String(error)); },
  },
  beforeParse(window, environment) {
    window.addEventListener('sdenv:exit', () => { reloadCalled = true; });
    if (input.captureXhr) {
      const xhr = window.XMLHttpRequest.prototype;
      const originalOpen = xhr.open;
      xhr.open = function(method, url, ...args) {
        requests.push({ method: String(method), url: String(url) });
        return originalOpen.call(this, method, url, ...args);
      };
      xhr.send = function() {};
    }
    for (const item of input.cookies || []) {
      if (item.httpOnly) continue;
      window.document.cookie = `${item.name}=${item.value}; path=${item.path || '/'}`;
    }
    for (const [key, value] of Object.entries({
      userAgent: input.userAgent,
      appVersion: input.userAgent.replace(/^Mozilla\//, ''),
      platform: 'Win32',
      language: 'zh-CN',
      languages: ['zh-CN', 'zh'],
    })) {
      Object.defineProperty(window.navigator, key, {
        configurable: true,
        enumerable: true,
        get: environment.tools.setFuncNative(function() { return value; }, `get ${key}`),
      });
    }
    const cookie = Object.getOwnPropertyDescriptor(window.Document.prototype, 'cookie');
    Object.defineProperty(window.Document.prototype, 'cookie', {
      ...cookie,
      set(value) {
        writes.push(String(value));
        return cookie.set.call(this, value);
      },
    });
  },
});

setTimeout(() => {
  const result = {
    ok: input.captureXhr ? requests.length > 0 : !errors.length && writes.length > 0,
    error: errors.join('; '),
    writes,
    requests,
    cookieHeader: dom.window.document.cookie,
    reloadCalled,
    errors,
  };
  dom.window.close();
  process.stdout.write(JSON.stringify(result));
  if (!result.ok) process.exitCode = 2;
}, 1800);
