import crypto from 'node:crypto';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import puppeteer from 'puppeteer-core';

// Browser_Agent 2026-11-28, playwright-browser-runtime.js. ElementHandle also supplies boundingBox().
class LetterblackCursor {
  visualCursor = true;
  async _showCursor(page, locator) {
    if (!this.visualCursor) return;
    const box = await locator.boundingBox().catch(() => null);
    if (!box) return;
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    await page.evaluate(({ x: left, y: top }) => {
      let cursor = document.getElementById('letterblack-playwright-cursor');
      if (!cursor) {
        cursor = document.createElement('div');
        cursor.id = 'letterblack-playwright-cursor';
        Object.assign(cursor.style, { position: 'fixed', width: '16px', height: '16px', margin: '-8px 0 0 -8px', borderRadius: '50%', background: 'rgba(220,38,38,.9)', border: '2px solid #fff', boxShadow: '0 1px 8px rgba(0,0,0,.55)', pointerEvents: 'none', zIndex: '2147483647', opacity: '0', transition: 'left 140ms ease-out, top 140ms ease-out, opacity 180ms ease-out' });
        const ring = document.createElement('span');
        Object.assign(ring.style, { position: 'absolute', inset: '-6px', border: '2px solid rgba(255,255,255,.95)', borderRadius: '50%', pointerEvents: 'none', opacity: '0' });
        cursor.appendChild(ring);
        document.documentElement.appendChild(cursor);
      }
      cursor.style.left = left + 'px'; cursor.style.top = top + 'px'; cursor.style.opacity = '1';
      if (cursor.__letterblackHideTimer) window.clearTimeout(cursor.__letterblackHideTimer);
      cursor.__letterblackHideTimer = window.setTimeout(() => {
        if (cursor.isConnected) cursor.style.opacity = '0';
        window.setTimeout(() => {
          if (cursor.style.opacity === '0') cursor.remove();
        }, 200);
      }, 1600);
    }, { x, y });
    await page.mouse.move(x, y, { steps: 8 }).catch(() => { });
  }

  async _pulseCursor(page) {
    if (!this.visualCursor) return;
    await page.evaluate(() => {
      const cursor = document.getElementById('letterblack-playwright-cursor');
      const ring = cursor && cursor.firstElementChild;
      if (!ring || typeof ring.animate !== 'function') return;
      ring.animate([{ transform: 'scale(.45)', opacity: 1 }, { transform: 'scale(2.4)', opacity: 0 }], { duration: 420, easing: 'ease-out' });
    }).catch(() => { });
  }
}
const pointer = new LetterblackCursor();

function getArg(name, fallback = undefined) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : fallback;
}

function hasFlag(name) {
  return process.argv.includes(name);
}

function axCacheDir() {
  const base = process.env.LOCALAPPDATA
    ? path.join(process.env.LOCALAPPDATA, 'BirdEye', 'ax-cache')
    : path.join(os.tmpdir(), 'birdeye-ax-cache');
  return base;
}

async function collectAxState(page, { maxChars = 4000, diff = false, full = false, tabIndex = 0 } = {}) {
  const raw = await page.evaluate((limit) => {
    const selector = [
      'a[href]', 'button', 'input', 'textarea', 'select', 'summary',
      '[role="button"]', '[role="link"]', '[role="textbox"]', '[role="searchbox"]',
      '[role="checkbox"]', '[role="radio"]', '[role="combobox"]', '[role="menuitem"]',
      '[role="tab"]', '[role="switch"]', '[contenteditable="true"]', '[tabindex]:not([tabindex="-1"])',
    ].join(',');
    const seen = new Set();
    const nodes = Array.from(document.querySelectorAll(selector));
    const elements = [];
    let idx = 0;
    for (const el of nodes) {
      if (seen.has(el)) continue;
      seen.add(el);
      const style = window.getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) continue;
      const rect = el.getBoundingClientRect();
      if (rect.width < 2 || rect.height < 2) continue;
      idx += 1;
      el.setAttribute('data-birdeye-idx', String(idx));
      const tag = el.tagName.toLowerCase();
      const role = el.getAttribute('role')
        || (tag === 'a' ? 'link'
          : tag === 'button' ? 'button'
          : tag === 'textarea' ? 'textbox'
          : tag === 'select' ? 'combobox'
          : tag === 'input' ? (el.getAttribute('type') || 'textbox')
          : tag);
      const label = (
        el.getAttribute('aria-label')
        || el.getAttribute('placeholder')
        || el.getAttribute('title')
        || (el.innerText || el.textContent || '')
      ).replace(/\s+/g, ' ').trim().slice(0, 90);
      let line = `[${idx}] ${role}`;
      if (label) line += ` "${label}"`;
      if (tag === 'input' || tag === 'textarea' || tag === 'select') {
        const type = (el.getAttribute('type') || '').toLowerCase();
        if (type === 'checkbox' || type === 'radio') {
          line += ` checked=${Boolean(el.checked)}`;
        } else if (type !== 'password') {
          const val = String(el.value ?? '').replace(/\s+/g, ' ').trim().slice(0, 60);
          if (val) line += ` value="${val}"`;
        }
      }
      if (el.disabled || el.getAttribute('aria-disabled') === 'true') line += ' [disabled]';
      elements.push(line);
      if (idx >= 250) break;
    }
    return {
      title: document.title || '',
      url: location.href,
      element_count: elements.length,
      elements,
      text: (document.body?.innerText ?? '').slice(0, limit),
    };
  }, maxChars);

  const key = crypto.createHash('sha256').update(`${tabIndex}:${raw.url}`).digest('hex').slice(0, 16);
  const cacheFile = path.join(axCacheDir(), `${key}.json`);
  let diffResult = null;
  if (diff && !full) {
    try {
      const prev = JSON.parse(await fs.readFile(cacheFile, 'utf8'));
      if (prev && prev.url === raw.url && Array.isArray(prev.elements)) {
        const prevSet = new Set(prev.elements);
        const curSet = new Set(raw.elements);
        const added = raw.elements.filter((line) => !prevSet.has(line));
        const removed = prev.elements.filter((line) => !curSet.has(line));
        diffResult = {
          title: raw.title,
          url: raw.url,
          diff_mode: 'delta',
          unchanged: added.length === 0 && removed.length === 0,
          element_count: raw.element_count,
          added,
          removed,
        };
      }
    } catch {
      // No prior cache for this URL; fall back to full tree.
    }
  }
  try {
    await fs.mkdir(axCacheDir(), { recursive: true });
    await fs.writeFile(cacheFile, JSON.stringify({ url: raw.url, elements: raw.elements }), 'utf8');
  } catch {
    // Non-fatal if cache dir is not writable.
  }
  return diffResult ?? { ...raw, diff_mode: 'full' };
}

async function captureVisualScreenshot(page, outputPath, { showBadges = false, fullPage = false } = {}) {
  await fs.mkdir(path.dirname(outputPath), { recursive: true });
  if (showBadges) {
    await page.evaluate(() => {
      const old = document.getElementById('birdeye-ax-badges');
      if (old) old.remove();
      const overlay = document.createElement('div');
      overlay.id = 'birdeye-ax-badges';
      Object.assign(overlay.style, { position: 'fixed', inset: '0', pointerEvents: 'none', zIndex: '2147483646' });
      for (const el of document.querySelectorAll('[data-birdeye-idx]')) {
        const idx = el.getAttribute('data-birdeye-idx');
        const r = el.getBoundingClientRect();
        if (r.width < 2 || r.height < 2 || r.bottom < 0 || r.top > window.innerHeight) continue;
        const tag = document.createElement('span');
        tag.textContent = `[${idx}]`;
        Object.assign(tag.style, {
          position: 'fixed',
          left: `${Math.max(0, Math.round(r.left))}px`,
          top: `${Math.max(0, Math.round(r.top))}px`,
          background: 'rgba(15, 23, 42, 0.92)',
          color: '#FDE68A',
          border: '1px solid #F59E0B',
          borderRadius: '4px',
          padding: '0 4px',
          font: 'bold 11px/16px Consolas, monospace',
          boxShadow: '0 1px 4px rgba(0,0,0,.6)',
        });
        overlay.appendChild(tag);
      }
      document.documentElement.appendChild(overlay);
    }).catch(() => { });
  }
  try {
    await page.screenshot({ path: outputPath, fullPage });
  } finally {
    if (showBadges) {
      await page.evaluate(() => {
        const old = document.getElementById('birdeye-ax-badges');
        if (old) old.remove();
      }).catch(() => { });
    }
  }
}

async function resolveTargetElement(page, pages, { selector, elementIndex, expectedUrl, requireStrictUrl = false }) {
  if (expectedUrl && page.url() !== expectedUrl) {
    throw new Error('Stale target: page URL does not match expected_url');
  }
  if (requireStrictUrl && expectedUrl && pages.filter((p) => p.url() === expectedUrl).length !== 1) {
    throw new Error('Ambiguous target: multiple tabs match expected_url');
  }
  const effectiveSelector = elementIndex !== undefined && elementIndex !== null
    ? `[data-birdeye-idx="${Number(elementIndex)}"]`
    : selector;
  if (!effectiveSelector) {
    throw new Error('Provide either element_index (from ax_snapshot) or selector');
  }
  const matches = await page.$$(effectiveSelector);
  if (matches.length !== 1) {
    throw new Error(
      elementIndex !== undefined && elementIndex !== null
        ? `No unique element for element_index=${elementIndex} (run ax_snapshot first to refresh indices)`
        : `Expected 1 element for selector ${effectiveSelector}, found ${matches.length}`
    );
  }
  return matches[0];
}

async function performSingleStep(page, pages, step) {
  const act = String(step.action || '').trim().toLowerCase();
  if (act === 'goto') {
    const url = step.url;
    if (!url) throw new Error('goto requires url');
    const parsed = new URL(url);
    if (!['http:', 'https:'].includes(parsed.protocol)) throw new Error('Only http and https URLs are allowed.');
    await page.goto(parsed.href, { waitUntil: 'domcontentloaded', timeout: 45000 });
    return { action: 'goto', url: page.url(), ok: true };
  }
  if (act === 'wait') {
    const ms = Math.max(50, Math.min(Number(step.ms ?? step.amount ?? 500), 10000));
    await new Promise((r) => setTimeout(r, ms));
    return { action: 'wait', ms, ok: true };
  }
  if (act === 'scroll') {
    const direction = String(step.direction || 'down').toLowerCase();
    const amount = Math.max(50, Math.min(Number(step.amount ?? 600), 5000));
    const dx = direction === 'right' ? amount : direction === 'left' ? -amount : 0;
    const dy = direction === 'down' ? amount : direction === 'up' ? -amount : 0;
    if (step.element_index !== undefined || step.selector) {
      const el = await resolveTargetElement(page, pages, {
        selector: step.selector,
        elementIndex: step.element_index,
        expectedUrl: step.expected_url,
      });
      await el.evaluate((node, x, y) => { node.scrollBy(x, y); }, dx, dy);
    } else {
      await page.evaluate((x, y) => { window.scrollBy(x, y); }, dx, dy);
    }
    return { action: 'scroll', direction, amount, ok: true };
  }
  if (act === 'click' || act === 'fill' || act === 'press') {
    const element = await resolveTargetElement(page, pages, {
      selector: step.selector,
      elementIndex: step.element_index,
      expectedUrl: step.expected_url,
      requireStrictUrl: Boolean(step.requireStrictUrl),
    });
    if (act === 'fill' && step.value === undefined) throw new Error('fill requires value');
    if (act === 'press' && !step.key) throw new Error('press requires key');
    await element.scrollIntoView();
    await pointer._showCursor(page, element);
    if (step.expected_url && page.url() !== step.expected_url) throw new Error('Target URL changed during movement');
    if (!(await element.evaluate((el) => el.isConnected))) throw new Error('Target detached during movement');
    if (act === 'click') {
      await element.click();
      await pointer._pulseCursor(page);
      return { action: 'click', ok: true };
    }
    if (act === 'fill') {
      await element.asLocator().setTimeout(5000).fill(String(step.value));
      return { action: 'fill', ok: true };
    }
    await element.press(String(step.key));
    return { action: 'press', key: String(step.key), ok: true };
  }
  throw new Error(`Unsupported step action: ${act}`);
}

const inputs = ['click', 'fill', 'press', 'scroll'];
const allActions = ['tabs', 'snapshot', 'ax_snapshot', 'goto', 'screenshot', 'batch', ...inputs];
if (process.argv[2] === 'describe') {
  console.log(JSON.stringify({
    platform: process.platform,
    actions: allActions,
    input: '--index N [--element-index I | --selector CSS] [--expected-url URL] [--value TEXT | --key KEY] [--diff | --full] [--steps-b64 B64]',
    endpoint: '--endpoint or BROWSER_CDP_URL',
  }));
  process.exit(0);
}

const action = process.argv[2] ?? 'tabs';
const endpoint = getArg('--endpoint', process.env.BROWSER_CDP_URL ?? 'http://127.0.0.1:9222');
const maxChars = Math.max(500, Math.min(Number(getArg('--max-chars', '12000')), 50000));

let browser;
try {
  const target = new URL(endpoint);
  if (target.protocol !== 'http:' || !['127.0.0.1', '[::1]', 'localhost'].includes(target.hostname) || target.username || target.password) {
    throw new Error('Use a local HTTP CDP endpoint');
  }
  browser = await puppeteer.connect({ browserURL: endpoint, defaultViewport: null });
  const pages = await browser.pages();

  if (action === 'tabs') {
    const rows = await Promise.all(pages.map(async (page, index) => ({
      index,
      title: await page.title().catch(() => ''),
      url: page.url(),
      targetType: page.target().type(),
    })));
    console.log(JSON.stringify({ connected: true, endpoint, tabs: rows }, null, 2));
  } else if (allActions.includes(action)) {
    const rawIndex = getArg('--index');
    let index = rawIndex !== undefined ? Number(rawIndex) : -1;
    if (index < 0) {
      for (let i = pages.length - 1; i >= 0; i--) {
        const u = pages[i].url() || '';
        if (u.startsWith('http://') || u.startsWith('https://')) {
          index = i;
          break;
        }
      }
      if (index < 0) index = 0;
    }
    const page = pages[index];
    if (!page) throw new Error(`No tab at index ${index}. Run the tabs command first.`);

    const useDiff = hasFlag('--diff');
    const useFull = hasFlag('--full');
    const shotOut = getArg('--screenshot-output');
    const showBadges = hasFlag('--visual-badges');

    async function maybeAttachShot(payload) {
      if (!shotOut) return payload;
      await captureVisualScreenshot(page, shotOut, { showBadges, fullPage: false });
      return { ...payload, screenshot: shotOut, visual_badges: showBadges };
    }

    if (action === 'batch') {
      const b64 = getArg('--steps-b64');
      if (!b64) throw new Error('batch requires --steps-b64');
      const steps = JSON.parse(Buffer.from(b64, 'base64').toString('utf8'));
      if (!Array.isArray(steps) || steps.length === 0 || steps.length > 25) {
        throw new Error('batch steps must be a non-empty array of 1..25 actions');
      }
      const stepResults = [];
      for (let i = 0; i < steps.length; i++) {
        const res = await performSingleStep(page, pages, steps[i]);
        stepResults.push({ step: i, ...res });
      }
      const ax = await collectAxState(page, { maxChars: Math.min(maxChars, 4000), diff: useDiff, full: useFull, tabIndex: index });
      const outPayload = await maybeAttachShot({ ok: true, steps_completed: stepResults.length, steps: stepResults, ...ax });
      console.log(JSON.stringify(outPayload, null, 2));
    } else if (inputs.includes(action)) {
      const elementIndexRaw = getArg('--element-index');
      const elementIndex = elementIndexRaw !== undefined ? Number(elementIndexRaw) : undefined;
      const selector = getArg('--selector');
      const expected = getArg('--expected-url');
      // Preserve legacy strictness when CSS selector is used without element_index.
      if (action !== 'scroll' && elementIndex === undefined && (!getArg('--index') || !selector || !expected)) {
        throw new Error('Missing, stale or ambiguous target (pass element_index from ax_snapshot, or index + selector + expected_url)');
      }
      await performSingleStep(page, pages, {
        action,
        selector,
        element_index: elementIndex,
        expected_url: expected,
        value: getArg('--value'),
        key: getArg('--key'),
        direction: getArg('--direction'),
        amount: getArg('--amount'),
        requireStrictUrl: elementIndex === undefined && Boolean(expected),
      });
      const ax = await collectAxState(page, { maxChars: Math.min(maxChars, 4000), diff: useDiff, full: useFull, tabIndex: index });
      const outPayload = await maybeAttachShot({ ok: true, ...ax });
      console.log(JSON.stringify(outPayload, null, 2));
    } else if (action === 'goto') {
      await performSingleStep(page, pages, { action: 'goto', url: getArg('--url') });
      const ax = await collectAxState(page, { maxChars: Math.min(maxChars, 4000), diff: false, full: true, tabIndex: index });
      const outPayload = await maybeAttachShot({ ok: true, ...ax });
      console.log(JSON.stringify(outPayload, null, 2));
    } else if (action === 'ax_snapshot') {
      const ax = await collectAxState(page, { maxChars: Math.min(maxChars, 4000), diff: useDiff, full: useFull, tabIndex: index });
      const outPayload = await maybeAttachShot({ ok: true, ...ax });
      console.log(JSON.stringify(outPayload, null, 2));
    } else if (action === 'screenshot') {
      const output = getArg('--output', `artifacts/browser-tab-${index}.png`);
      if (showBadges) {
        await collectAxState(page, { maxChars: 500, diff: false, full: true, tabIndex: index });
      }
      await captureVisualScreenshot(page, output, { showBadges, fullPage: true });
      console.log(JSON.stringify({ ok: true, title: await page.title(), url: page.url(), screenshot: output, visual_badges: showBadges }, null, 2));
    } else {
      // snapshot: preserve text + include indexed elements for easy follow-up.
      const ax = await collectAxState(page, { maxChars, diff: useDiff, full: useFull, tabIndex: index });
      const outPayload = await maybeAttachShot(ax);
      console.log(JSON.stringify(outPayload, null, 2));
    }
  } else {
    throw new Error('Run describe for supported actions');
  }
} catch (error) {
  console.error(JSON.stringify({ ok: false, error: error?.message ?? String(error) }, null, 2));
  process.exitCode = 1;
} finally {
  // Disconnect only. Never close the user's Chrome instance from this client.
  if (browser?.connected) browser.disconnect();
}
