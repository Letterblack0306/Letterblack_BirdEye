import test from 'node:test';
import assert from 'node:assert/strict';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {fileURLToPath} from 'node:url';
import puppeteer from 'puppeteer-core';
import {existsSync} from 'node:fs';
import {join} from 'node:path';

test('BirdEye isolated browser workflow', async () => {
  const paths = [process.env.CHROME_PATH, ...['ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA'].filter(k => process.env[k]).map(k => join(process.env[k],'Google','Chrome','Application','chrome.exe')), '/usr/bin/google-chrome','/usr/bin/chromium','/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'].filter(Boolean);
  const browser = await puppeteer.launch({executablePath: paths.find(existsSync), headless:true});
  try {
    const page = (await browser.pages())[0];
    await page.setContent(`<input><button onclick="document.querySelector('output').textContent=document.querySelector('input').value">Copy</button><output></output>`);
    const endpoint = 'http://' + new URL(browser.wsEndpoint()).host;
    const desktop = process.env.BIRDEYE_TEST_DESKTOP_EXE;
    const run = async (...args) => JSON.parse((await promisify(execFile)(
      desktop || process.execPath,
      desktop ? ['web',...args,'--endpoint',endpoint] :
        [fileURLToPath(new URL('./browser.mjs',import.meta.url)),...args,'--endpoint',endpoint]
    )).stdout);
    const {tabs} = await run('tabs');
    const target = ['--index',String(tabs[0].index),'--expected-url',tabs[0].url];
    await assert.rejects(run('click','--index','0','--expected-url','stale','--selector','button'), /stale or ambiguous/);
    await run('fill',...target,'--selector','input','--value','verified');
    await run('press',...target,'--selector','input','--key','End');
    await page.evaluate(() => {
      window.pointerSteps = [];
      document.addEventListener('mousemove', e => window.pointerSteps.push([e.clientX, e.clientY]));
    });
    await run('click',...target,'--selector','button');
    const observed = await page.evaluate(() => {
      const marker = document.querySelector('#letterblack-playwright-cursor');
      return [getComputedStyle(marker).backgroundColor, getComputedStyle(marker).pointerEvents,
        marker.firstElementChild.getAnimations()[0]?.effect.getTiming().duration, window.pointerSteps.length];
    });
    assert.deepEqual(observed.slice(0, 3), ['rgba(220, 38, 38, 0.9)', 'none', 420]);
    assert.ok(observed[3] >= 8);
    await page.waitForSelector('#letterblack-playwright-cursor', {hidden:true, timeout:4000});
    assert.match((await run('snapshot')).text,/verified/);
  } finally { await browser.close(); }
});
