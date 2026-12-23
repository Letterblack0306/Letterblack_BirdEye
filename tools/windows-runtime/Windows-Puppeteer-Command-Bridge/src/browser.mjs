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
      cursor.__letterblackHideTimer = window.setTimeout(() => { if (cursor.isConnected) cursor.style.opacity = '0';
        window.setTimeout(() => {
          if (cursor.style.opacity === '0') cursor.remove();
        }, 200);
      }, 1600);
    }, { x, y });
    await page.mouse.move(x, y, { steps: 8 }).catch(() => {});
  }

  async _pulseCursor(page) {
    if (!this.visualCursor) return;
    await page.evaluate(() => {
      const cursor = document.getElementById('letterblack-playwright-cursor');
      const ring = cursor && cursor.firstElementChild;
      if (!ring || typeof ring.animate !== 'function') return;
      ring.animate([{ transform: 'scale(.45)', opacity: 1 }, { transform: 'scale(2.4)', opacity: 0 }], { duration: 420, easing: 'ease-out' });
    }).catch(() => {});
  }
}
const pointer = new LetterblackCursor();

function getArg(name, fallback = undefined) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : fallback;
}

const inputs = ['click','fill','press'];
if (process.argv[2] === 'describe') {
  console.log(JSON.stringify({platform:process.platform, actions:['tabs','snapshot','goto','screenshot',...inputs], input:'--index N --expected-url URL --selector CSS [--value TEXT | --key KEY]', endpoint:'--endpoint or BROWSER_CDP_URL'}));
  process.exit(0);
}
const action = process.argv[2] ?? 'tabs';
const endpoint = getArg('--endpoint', process.env.BROWSER_CDP_URL ?? 'http://127.0.0.1:9222');
const maxChars = Math.max(500, Math.min(Number(getArg('--max-chars', '12000')), 50000));

let browser;
try {
  const target = new URL(endpoint);
  if (target.protocol !== 'http:' || !['127.0.0.1','[::1]','localhost'].includes(target.hostname) || target.username || target.password) throw new Error('Use a local HTTP CDP endpoint');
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
  } else if (inputs.includes(action) || action === 'snapshot' || action === 'screenshot' || action === 'goto') {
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

    if (inputs.includes(action)) {
      const selector = getArg('--selector');
      const expected = getArg('--expected-url');
      if (!getArg('--index') || !selector || !expected || page.url() !== expected ||
          pages.filter(p => p.url() === expected).length !== 1) throw new Error('Missing, stale or ambiguous target');
      const matches = await page.$$(selector);
      if (matches.length !== 1 || page.url() !== expected) throw new Error('Expected one matching element on selected page');
      const element = matches[0];
      if (action === 'fill' && getArg('--value') === undefined) throw new Error('Missing --value');
      if (action === 'press' && !getArg('--key')) throw new Error('Missing --key');
      await element.scrollIntoView();
      await pointer._showCursor(page, element);
      if (page.url() !== expected || !(await element.evaluate(el => el.isConnected))) throw new Error('Target changed during movement');
      if (action === 'click') {
        await element.click();
        await pointer._pulseCursor(page);
      }
      if (action === 'fill') {
        const value = getArg('--value');
        await element.asLocator().setTimeout(5000).fill(value);
      }
      if (action === 'press') await element.press(getArg('--key'));
    }
    if (action === 'goto') {
      const url = getArg('--url');
      if (!url) throw new Error('goto requires --url https://example.com');
      const parsed = new URL(url);
      if (!['http:', 'https:'].includes(parsed.protocol)) throw new Error('Only http and https URLs are allowed.');
      await page.goto(parsed.href, { waitUntil: 'domcontentloaded', timeout: 45000 });
    }

    if (action === 'screenshot') {
      const output = getArg('--output', `artifacts/browser-tab-${index}.png`);
      const { mkdir } = await import('node:fs/promises');
      const { dirname } = await import('node:path');
      await mkdir(dirname(output), { recursive: true });
      await page.screenshot({ path: output, fullPage: true });
      console.log(JSON.stringify({ ok: true, title: await page.title(), url: page.url(), screenshot: output }, null, 2));
    } else {
      const result = await page.evaluate((limit) => ({
        title: document.title,
        url: location.href,
        text: (document.body?.innerText ?? '').slice(0, limit),
      }), maxChars);
      console.log(JSON.stringify(result, null, 2));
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

