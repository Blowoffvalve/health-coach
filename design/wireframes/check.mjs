// Checks the wireframes against issue #67's rules, in headless Chrome: node design/wireframes/check.mjs [screenshot folder]
// Every link leads to a screen, every screen is reachable, nothing overflows a 360 px phone at 100% or 200% text,
// no word is split across lines, every control has words and is at least 44 px, and the tryout's three tasks can be finished.
import { spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const page = new URL('index.html', import.meta.url).href;
const shots = process.argv[2];
// PARTS=charts,homes runs only those, so parts can run side by side. What only a whole run can tell (an action no button uses) is left out then.
const parts = process.env.PARTS?.split(',');
const dir = mkdtempSync(join(tmpdir(), 'wf-'));
const chrome = spawn(process.env.CHROME ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${dir}`, '--no-first-run', 'about:blank']);
const browser = await new Promise((ok, no) => {
  let err = '';
  chrome.stderr.on('data', d => { err += d; const m = err.match(/ws:\/\/\S+/); if (m) ok(m[0]); });
  chrome.on('exit', () => no(new Error(err)));
});
const host = `http://${new URL(browser).host}`;
const bad = [];

/** One tab: each has its own page state, so several can check screens at once. */
async function tab() {
  // Chrome turns some away when all parts ask for their tabs at once
  const fresh = async (left = 20) => { try { return await (await fetch(`${host}/json/new?about:blank`, { method: 'PUT' })).json(); } catch (e) { if (!left) throw e; await new Promise(r => setTimeout(r, 100)); return fresh(left - 1); } };
  const { webSocketDebuggerUrl } = await fresh();
  const ws = new WebSocket(webSocketDebuggerUrl);
  await new Promise(ok => { ws.onopen = ok; });
  let n = 0; const waiting = new Map();
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id) { waiting.get(m.id)(m); waiting.delete(m.id); }
    if (m.method === 'Runtime.exceptionThrown') bad.push('script error: ' + m.params.exceptionDetails.exception?.description);
  };
  const send = (method, params = {}) => new Promise((ok, no) => {
    waiting.set(++n, m => m.error ? no(new Error(`${method}: ${m.error.message}`)) : ok(m.result));
    ws.send(JSON.stringify({ id: n, method, params }));
  });
  const run = async code => {
    const r = await send('Runtime.evaluate', { expression: code, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description);
    return r.result.value;
  };
  const size = (width, height) => send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: true });
  const shoot = async (name, full = true) => {
    if (!shots) return;
    const { data } = await send('Page.captureScreenshot', { captureBeyondViewport: full });
    writeFileSync(join(shots, name + '.png'), Buffer.from(data, 'base64'));
  };
  const open = async hash => {
    await send('Page.navigate', { url: 'about:blank' });
    await send('Page.navigate', { url: page + hash });
    for (let i = 0; i < 400; i++) {
      if (await run('!!window.__wf && document.readyState === "complete"')) return;
      await new Promise(r => setTimeout(r, 10));
    }
    throw new Error(`${hash} didn't load`);
  };
  await send('Runtime.enable'); await send('Page.enable'); await size(360, 740);
  return { run, size, shoot, open, close: () => ws.close() };
}

try {
  const main = await tab();
  await main.open('');
  const { ids, acts } = await main.run('__wf');
  const linked = new Set(), used = new Set();
  const jobs = [1, 2].flatMap(z => ids.map(id => [z, id]));
  const screens = async () => {
    const { run, shoot, open, close } = await tab();
    for (let job; (job = jobs.shift());) {
      const [z, id] = job;
      await open('#' + id);
      const r = await run(`(() => { document.documentElement.style.setProperty('--z', ${z}); document.documentElement.dataset.theme = ${z} === 1 ? 'dark' : 'light';
        const scr = document.querySelector('#scr'), q = [...scr.querySelectorAll('button,input,select')];
        const split = [], walk = document.createTreeWalker(scr, NodeFilter.SHOW_TEXT);
        for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) {
          const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
          if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
        const pen = document.createElement('canvas').getContext('2d');
        const cut = [...scr.querySelectorAll('select')].filter(e => { const c = getComputedStyle(e); pen.font = c.font; return [...e.options].some(o => pen.measureText(o.text).width > e.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight) - 20); }).map(e => e.id);
        return { cut, split, over: document.documentElement.scrollWidth, text: scr.innerText,
          wide: [...scr.querySelectorAll('*')].filter(e => { const b = e.getBoundingClientRect(); return b.width && b.right > 361; }).slice(0, 3).map(e => e.tagName + ': ' + e.textContent.slice(0, 30)),
          small: q.filter(e => e.getBoundingClientRect().height < 44).map(e => e.textContent),
          mute: q.filter(e => !(e.innerText || e.labels?.[0]?.innerText || e.getAttribute('aria-label') || '').trim()).length,
          go: [...scr.querySelectorAll('[data-go]')].map(e => e.dataset.go), act: [...scr.querySelectorAll('[data-act]')].map(e => e.dataset.act.split(':')[0]) }; })()`);
      if (r.over > 360 || r.wide.length) bad.push(`${id} at ${z * 100}%: wider than the phone ${r.wide}`);
      if (r.split.length) bad.push(`${id} at ${z * 100}%: split word: ${r.split}`);
      if (r.cut.length) bad.push(`${id} at ${z * 100}%: choice cut off in ${r.cut}`);
      if (r.small.length) bad.push(`${id}: control under 44 px: ${r.small}`);
      const notice = id.startsWith('privacy'), admins = id === 'ad' || id.startsWith('ad-');
      if (!notice && !admins && /\b(admin|Sam)\b/i.test(r.text)) bad.push(`${id}: mentions the admin outside the privacy notice`);
      if (!notice && /OpenRouter|OpenAI|Germany|another country/.test(r.text)) bad.push(`${id}: names a company or place outside the privacy notice`);
      if (/\b(white|pink|yellow|blue|oval|round)\b/i.test(r.text)) bad.push(`${id}: describes how a medicine looks`);
      if (!notice && /open the files/.test(r.text)) bad.push(`${id}: “could open the files” belongs in the privacy notice only`);
      if (/\b(widget|nearby)\b|lives near/i.test(r.text)) bad.push(`${id}: says “widget”, or how near someone lives`);
      if (id.endsWith('-0') && /\b(watch|band)\b/i.test(r.text)) bad.push(`${id}: mentions a watch to someone without one`);
      if (/needs you\b|heard from|there isn’t enough data|as far as we can tell|already know\?|first up/i.test(r.text) && !notice && id !== 'yes-1') bad.push(`${id}: wording people didn’t understand`);
      if (r.mute) bad.push(`${id}: control without words`);
      if (/undefined|null|NaN|\[object/.test(r.text)) bad.push(`${id}: broken text`);
      r.go.forEach(g => { linked.add(g); if (!ids.includes(g)) bad.push(`${id}: leads to missing screen ${g}`); });
      r.act.forEach(a => { used.add(a); if (!acts.includes(a)) bad.push(`${id}: unknown action ${a}`); });
      await shoot(`${id}@${z}`);
    }
    close();
  };
  const tryout = async () => {
    const { run, size, shoot, open, close } = main;
    await open('#tryout');
    const tap = async t => { const act = await run(`(() => { const e = [...document.querySelectorAll('#scr button')].find(e => e.innerText.trim().startsWith(${JSON.stringify(t)})); const act = e?.dataset.act ?? ''; e?.click(); return e ? act : null; })()`); if (act === null) throw new Error(`tryout: no button “${t}”`); used.add(act.split(':')[0]); await new Promise(r => setTimeout(r, 60)); };
    const sees = async t => { if (!await run(`document.querySelector('#scr').innerText.includes(${JSON.stringify(t)})`)) bad.push(`tryout: “${t}” isn’t shown`); };
    if (await run('getComputedStyle(document.querySelector("#bar")).display') !== 'none') bad.push('tryout: notes bar is showing');
    await tap('Taken'); await sees('Amlodipine taken'); await tap('Undo'); await tap('Taken');
    await tap('Who can see my data'); await sees('Amara'); await sees('Daniel');
    await tap('Add someone');
    await run(`(() => { const i = document.querySelector('#newName'); i.value = 'Zoe <b>'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    await tap('Next'); await tap('Next'); await tap('WhatsApp'); await tap('Back to home');
    await tap('Who can see my data'); await sees('waiting for your answer'); await tap('Home');
    await tap('Answer'); await tap('Allow'); await tap('Who can see my data'); await sees('Zoe <b>');

    await open('#home'); if (await run('getComputedStyle(document.querySelector("#bar")).display') !== 'none') bad.push('tryout: a reload brings the notes back');

    await size(1280, 900); await open(''); await shoot('start-wide', false); await open('#home'); await shoot('home-wide', false);
    await size(390, 844); await open(''); await shoot('start-phone', false);

    // Waiting for the owner's Allow gives no way in; a correction clears the ticks; an answered alert goes.
    await open('#join-2'); await tap('Check again'); await sees('Waiting for Rose');
    await open('#med-check');
    for (const l of ['Name', 'Strength', 'How many', 'When']) await tap(l);
    await sees('Start reminders'); await tap('Correct something');
    await run(`(() => { const i = document.querySelector('#fi1'); i.value = '20 mg'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    await tap('Save'); await sees('20 mg'); await sees('4 lines left');
    for (const l of ['Name', 'Strength', 'How many', 'When']) await tap(l);
    await tap('Start reminders'); await sees('Starts tomorrow');
    await open('#med-list'); await tap('Change a medicine'); await sees('Change my medicines'); await tap('Amlodipine'); await tap('Count'); await sees('you have');
    // A medicine's times: nothing changes before the last button, today has one dose, and new days ask for the first one.
    const type = (id, v) => run(`(() => { const i = document.querySelector('#${id}'); i.value = '${v}'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    await open('#med-one'); await tap('Change the times'); await tap('Next'); await sees('These are the times it has now'); await tap('Go back');
    await type('at1', '21:00'); await tap('Next'); await sees('start today, at 9 pm'); await tap('Keep the old times'); await sees('Every day at 8 pm');
    await tap('Change the times'); await type('at1', '08:00'); await tap('Next'); await sees('stays at 8 pm'); await sees('tomorrow, at 8 am'); await tap('Change the times');
    await sees('Every day at 8 am'); await tap('Change the times'); await type('at1', '23:00'); await tap('Next'); await sees('has been, so the new times start tomorrow'); await sees('quiet hours'); await tap('Keep the old times');
    await open('#med-times'); for (const d of ['Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']) await tap(d);
    await tap('Next'); await sees('Choose the first day'); await tap('Monday 18 January'); await tap('Change the times'); await sees('Monday at 9 pm');
    await open('#home'); await tap('Taken'); await run(`location.hash = 'med-times-ok'`); await new Promise(r => setTimeout(r, 60)); await sees('was taken, so the new times start tomorrow');
    await open('#more'); await tap('Privacy'); await tap('Stop sharing'); await sees('Turn off coach');
    await open('#privacy-web'); await tap('Back'); await sees('Hello, Amara');
    await open('#missed'); await tap('I’ll check on Grandad'); await tap('I can’t check after all'); await sees('Nobody is checking'); await tap('I’ll check on Grandad'); await tap('They took it'); await sees('Someone has checked');
    await open('#two'); await tap('I’ll check if Mum is up'); await tap('Mum is up now'); await sees('still open'); await sees('Nobody is checking');
    await open('#two'); await tap('Mum is up now'); await sees('still open'); await tap('They didn’t take it'); await sees('No alerts'); await open('#two'); await tap('Mum is up now');
    await tap('I’ll check on the tablet'); await tap('They took it'); await sees('No alerts');
    await open('#circles'); await tap('I’ll check on the tablets'); await tap('They took it'); await sees('Someone has checked');
    await open('#ch-ans'); await sees('after 20 minutes'); await tap('Change these times');
    await run(`(() => { const i = document.querySelector('#snd'); i.value = '5'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    await tap('Save'); await sees('after 5 minutes');
    // Blood pressure: nothing is saved before the last button, wrong numbers go back, and a very high one says what to do.
    await open('#ch-bp'); await tap('Readings'); await sees('Mum’s blood pressure'); await tap('Type in a reading');
    await type('bs', '84'); await type('bd', '138'); await tap('Next'); await sees('Please check this'); await tap('Correct it');
    await type('bs', '151'); await type('bd', '91'); await tap('Next'); await sees('151/91'); await tap('Yes, save it'); await sees('Typed in by you'); await sees('151/91');
    await tap('151/91'); await tap('Yes, remove it'); if (await run(`document.querySelector('#scr').innerText.includes('151/91')`)) bad.push('a removed reading is still listed');
    await tap('Type in a reading'); await type('bs', '186'); await type('bd', '112'); await tap('Next'); await tap('Yes, save it'); await sees('186/112 is a very high reading'); await sees('If yes, call an ambulance now'); await sees('who chose this alert');
    await open('#bp-alert'); await tap('I’ll check on Mum'); await sees('You’re checking on Mum'); await tap('Mum is all right'); await sees('have been told');
    await open('#c-prefs'); await tap('Alerts about Mum'); await sees('Don’t wait with very high'); await tap('A very high'); if (await run(`document.querySelector('#scr').innerText.includes('Don’t wait with very high')`)) bad.push('quiet hours are offered for an alert that is off');
    await open('#more'); await tap('My blood pressure'); await sees('Every reading'); await tap('Say a reading'); await tap('I’ve said it'); await sees('135/82'); await tap('Yes, save it'); await sees('You said it');
    await open('#bp-rem'); await tap('Remind me later'); await sees('We’ll remind you this evening'); await tap('Undo'); await sees('Measure your blood pressure');
    await open('#bp-rem-3'); await tap('Remind me tomorrow'); await sees('We’ll remind you tomorrow'); await tap('Undo'); await sees('Measure your blood pressure');
    await open('#bp-cal-rem'); await tap('Show me how'); await sees('17 January'); await tap('It’s done'); await sees('11 February');
    // A watch that stops sending: the reminder stays until readings arrive, and the button opens the app of that device.
    await open('#dev-rem'); await tap('Remind me later'); await sees('We’ll remind you this evening'); await tap('Undo'); await tap('Open Samsung Health'); await sees('Samsung Health opens here');
    await tap('Go back: nothing came'); await sees('Your watch isn’t sending readings'); await tap('Open Samsung Health'); await tap('Go back: the readings came in');
    if (await run(`document.querySelector('#scr').innerText.includes('Your watch isn’t sending readings')`)) bad.push('the reminder is still there after readings arrived');
    await open('#dev-rem-g'); await tap('Open Google Health'); await sees('Google Health opens here'); await tap('Go back: nothing came'); await sees('Your band isn’t sending readings');
    await open('#dev-rem-3'); await tap('Remind me tomorrow'); await sees('We’ll remind you tomorrow'); await tap('Undo'); await sees('Your watch isn’t sending readings');
    await open('#dev-dig'); await tap('OK'); if (await run(`document.querySelector('#scr').innerText.includes('2 of 2 taken')`)) bad.push('the summary is still there after OK');
    // Charts: another range, going back and forward, and the marker reading out a value or a gap.
    await open('#mc-list'); await sees('mg/dL at 11:40 am'); await tap('Glucose'); await tap('24 h'); await tap('Earlier'); await sees('Wednesday'); await tap('Later'); await sees('Today');
    await type('cur', '1000'); await sees('No reading at 2:40 pm'); await tap('6 h');
    await open('#mc-steps'); await sees('2,450'); await sees('Today'); await sees('Line across');
    await open('#mc-list'); await tap('Heart rate'); await tap('Week'); await sees('Resting heart rate');
    // Time zones: nothing changes before an answer, the same time adds nothing, and a hidden time is on no page of Rose's.
    const gone = async t => { if (await run(`document.querySelector('#scr').innerText.includes(${JSON.stringify(t)})`)) bad.push(`“${t}” is still shown`); };
    await open('#join-1'); await tap('Join'); await sees('Is it 8:40 am where you are?'); await tap('Yes, that’s right'); await sees('Waiting for Rose');
    await open('#tz-join'); await tap('No, choose another'); await tap('Delhi'); await tap('Use this time'); await sees('Waiting for Rose');
    await open('#tz-move'); await tap('No, keep New York'); await sees('It’s 2:40 pm where Mum is'); await tap('My preferences'); await sees('New York time');
    await open('#tz-move'); await tap('Yes, use London'); await sees('Your times now go by London time'); await tap('My preferences'); await tap('London time');
    await tap('Delhi'); await tap('Save'); await tap('Save'); await sees('It’s 2:40 pm where Mum is'); await tap('Open Mum'); await sees('It’s 2:40 pm where Mum is'); await tap('Your people'); await tap('My preferences'); await tap('Delhi time');
    await tap('Lagos'); await tap('Save'); await tap('Save'); await gone('where Mum is'); await tap('Open Mum'); await gone('where Mum is');
    await open('#tz-night'); await sees('It’s 2:10 am on Thursday where Mum is'); await sees('usually asleep'); await tap('I’ll check on Mum'); await tap('They took it'); await sees('Marked as taken');
    await open('#tz-high'); await gone('usually asleep'); await sees('2:10 am on Thursday');
    await open('#tz-who'); await sees('8:40 am for Amara'); await tap('Amara'); await sees('8:40 am for Amara'); await gone('New York'); await gone('behind you');
    await open('#tz-prefs'); await tap('Show my time'); await run(`location.hash = 'tz-who'`); await new Promise(r => setTimeout(r, 60)); await gone('for Amara');
    // Without internet: a meal without calories is only brought up after a while, and either way of adding them ends it.
    await open('#of-home'); await sees('1,680 kcal left'); await tap('Log a meal'); await tap('Take a photo'); await tap('Done'); await gone('no calories yet');
    await open('#of-late'); await sees('no calories yet'); await tap('Add its calories'); await tap('Jollof rice'); await sees('1,040 kcal left'); await gone('no calories yet');
    await open('#of-cal'); await type('ofty', '500'); await tap('Save'); await sees('1,180 kcal left');
    await open('#of-care'); await tap('Choose your alerts'); await tap('Mum’s phone is offline'); await tap('Mum’s phone is back online'); await tap('Save'); await sees('Your people');
    await open('#of-glu'); await tap('Don’t tell me'); await tap('Save'); await sees('Glucose');
    await open('#of-list'); await tap('Egusi soup'); await type('ofnt', 'It is <b>okra</b>'); await tap('Estimate again'); await sees('Thank you for the note'); await sees('780 kcal'); await tap('Egusi soup'); await sees('You said: “It is <b>okra</b>”');
    await open('#of-care'); await tap('I’ll reach out to Mum'); await sees('You’re reaching out to Mum'); await tap('I can’t after all'); await sees('Nobody is reaching out'); await tap('I’ll reach out to Mum'); await tap('Mum is all right'); await sees('The others have been told');
    close();
  };
  const homes = async v => {
    const { run, size, shoot, open, close } = await tab();
    await size(360, 796); // The black bar takes 56, so the app has a phone screen of 740.
    const wait = () => new Promise(r => setTimeout(r, 20));
    const press = async (q, t) => { const act = await run(`(() => { const e = [...document.querySelectorAll('${q} button')].find(e => e.innerText.trim().startsWith(${JSON.stringify(t)})); const act = e?.dataset.act ?? ''; e?.click(); return e ? act : null; })()`); if (act === null) throw new Error(`homes ${v}: no button “${t}”`); used.add(act.split(':')[0]); await wait(); };
    const tap = t => press('.fh', t), day = async t => { if (!await run(`(() => { const e = document.querySelector('#fday'), o = [...e.options].find(o => o.text === ${JSON.stringify(t)}); if (!o) return false; e.value = o.value; e.dispatchEvent(new Event('change', { bubbles: true })); return true; })()`)) throw new Error(`no day ${t}`); used.add('fday'); await wait(); };
    const sees = async (t, on = true) => { if (await run(`document.querySelector('.fh').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`homes ${v}: “${t}” ${on ? 'isn’t' : 'is still'} shown`); };
    const zoom = z => run(`(() => { const e = document.querySelector('#size'); e.value = '${z}'; e.dispatchEvent(new Event('change')); })()`);
    // Full Home (#249): every kind of day at 100% and 200%, with how long the page is and how far down the first number.
    for (const z of [1, 1.3, 2]) { await open(`#fh-${v}-home`); await zoom(z);
      const days = await run(`[...document.querySelector('#fday').options].map(e => e.text)`);
      for (const [i, d] of days.entries()) { await day(d);
        const r = await run(`(() => { const split = [], walk = document.createTreeWalker(document.querySelector('.fh'), NodeFilter.SHOW_TEXT);
          for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) { const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length); if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
          const [up, low] = document.querySelectorAll('.fhp'), end = low.getBoundingClientRect().bottom, nums = [...low.querySelectorAll('.s, .line')].filter(e => /^(Glucose|Blood p|Steps|Heart|Sleep|Weight)/.test(e.innerText) && !e.querySelector('.line'));
          const one = document.querySelector('.fh').classList.contains('one'), first = up.querySelector('.s .b'), edge = one ? document.querySelector('.fh .nvtabs').getBoundingClientRect().top : up.getBoundingClientRect().bottom;
          return { one, hidden: !!first && first.getBoundingClientRect().bottom > edge, split, wide: document.documentElement.scrollWidth, up: [up.clientHeight, up.scrollHeight], low: [low.clientHeight, low.scrollHeight], seen: nums.filter(e => (e.querySelector('.n') ?? e).getBoundingClientRect().bottom <= end).length + ' of ' + nums.length, filled: document.querySelectorAll('.fh .b:not(.o):not(.x)').length }; })()`);
        if (r.one !== z > 1) bad.push(`homes ${v}, ${d}, ${z}: ${r.one ? 'one page' : 'two panels'}`); if (r.hidden) console.log(`HIDDEN: ${v}, ${d} at ${z * 100}%: the first button needs scrolling`); if (r.wide > 360) bad.push(`homes ${v}, ${d}, ${z}: wider than the phone`); if (r.split.length) bad.push(`homes ${v}, ${d}, ${z}: split ${r.split}`); if (r.filled > 1) bad.push(`homes ${v}, ${d}: ${r.filled} filled buttons`);
        console.log(`Home ${v} at ${z * 100}%, ${d}: due ${r.up.join(' of ')} px, numbers ${r.low.join(' of ')} px, ${r.seen} numbers in view`); await shoot(`fh-${v}-${i}@${z}`); } }
    await zoom(1); await day('Medicine due'); await tap('Taken'); await sees('Metformin taken'); await tap('Next: Amlodipine'); await tap('I’ve taken it already'); await tap('Undo'); await sees('due at 2 pm');
    await day('Several due'); await tap('I’ll check on Ruth'); await sees('You’re checking on Ruth'); await tap('I can’t check after all'); await tap('I’ll check on Ruth'); await tap('They took it'); await sees('The others have been told');
    await tap('Did you eat'); await tap('I didn’t eat'); await sees('Did you eat', false);
    await day('First day'); await tap('When would you like'); await tap('No reminder'); await sees('No walking reminder'); await sees('Nobody is told');
    await day('Setting off and medicine'); await tap('Remind me tomorrow'); await sees('Reminders can’t show', false);
    await day('Nothing due'); for (const n of ['Glucose', 'Blood pressure', 'Steps', 'Heart rate', 'Sleep', 'Weight', 'Calories']) { await tap(n); await tap('Home'); }
    await tap('Settings'); await tap('Home'); await sees('Hello, Rose'); await press('.lkbar', 'Show dark'); await shoot(`fh-${v}-dark`); await press('.lkbar', 'Show light');
    // Each panel scrolls on its own, and a tap leaves both where they were.
    await day('Several due'); const spots = () => run(`[...document.querySelectorAll('.fh,.fhp')].map(e => e.scrollTop).join()`); await run(`document.querySelectorAll('.fhp').forEach(e => { e.scrollTop = 40; })`); const spot = await spots(); await tap('I’ll check on Ruth'); if (spot === '0,0,0' || await spots() !== spot) bad.push(`homes ${v}: a tap moves a panel`);
    close();
  };
  // Simple Home (#250): every kind of day at three text sizes: how long the page is, and whether the first button is in view.
  const simple = async v => {
    const { run, size, shoot, open, close } = await tab();
    await size(360, 796);
    const press = t => run(`(() => { const e = [...document.querySelectorAll('.fh button')].find(e => e.innerText.trim().startsWith(${JSON.stringify(t)})); e?.click(); return !!e; })()`);
    const tap = async t => { if (!await press(t)) bad.push(`simple ${v}: no button “${t}”`); await new Promise(r => setTimeout(r, 30)); };
    const day = i => run(`(() => { const e = document.querySelector('#fday'); e.value = '${i}'; e.dispatchEvent(new Event('change', { bubbles: true })); return e.selectedOptions[0].text; })()`);
    const sees = async (t, on = true) => { if (await run(`document.querySelector('.fh').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`simple ${v}: “${t}” ${on ? 'isn’t' : 'is still'} shown`); };
    for (const z of [1, 1.3, 2]) {
      await open(`#fh-${v}-home`); await run(`(() => { const e = document.querySelector('#size'); if (![...e.options].some(o => +o.value === ${z})) throw new Error('no size ${z}'); e.value = '${z}'; e.dispatchEvent(new Event('change')); })()`);
      for (let i = 0; i < 9; i++) {
        const d = await day(i);
        const r = await run(`(() => { const split = [], walk = document.createTreeWalker(document.querySelector('.fh'), NodeFilter.SHOW_TEXT);
          for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) { const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length); if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
          const tabs = document.querySelector('.fh .nvtabs').getBoundingClientRect().top, first = document.querySelector('.fh .due .b'), top = document.querySelector('.fhp.top'), one = document.querySelector('.fh.one');
          const edge = top && !one ? top.getBoundingClientRect().bottom : tabs, low = document.querySelector('.fhp:last-of-type');
          const steps = [...document.querySelectorAll('.fh .r')].find(e => /steps/.test(e.innerText));
          return { split, wide: document.documentElement.scrollWidth, pans: [...document.querySelectorAll(one ? '.fh' : '.fhp')].map(e => e.scrollHeight + ' in ' + e.clientHeight).join(' + '), first: !first || first.getBoundingClientRect().bottom <= edge + 1, steps: !!steps && steps.getBoundingClientRect().bottom <= tabs }; })()`);
        if (r.split.length) bad.push(`simple ${v}, ${d}, ${z}: split word ${r.split}`);
        if (r.wide > 360) bad.push(`simple ${v}, ${d}, ${z}: wider than the phone`);
        console.log(`Simple ${v} at ${z * 100}%, ${d}: ${r.pans} px, first button ${r.first ? 'in view' : 'HIDDEN'}, steps ${r.steps ? 'in view' : 'below'}`);
        await shoot(`fh-${v}-${i}@${z}`, false);
      }
    }
    await open(`#fh-${v}-home`); await day(1); await tap('Taken'); await sees('Metformin taken'); await tap('Undo'); await sees('due at 2 pm');
    await day(3); await sees('Did you eat', false); await tap('I’ll check on Ruth'); await sees('You’re checking on Ruth'); await tap('They took it'); await sees('The others have been told'); await sees('Metformin 500 mg');
    await day(8); await tap('Stop sharing with Ngozi'); await sees('Ngozi can now', false); await sees('Who can see', false); await day(4); await sees('Log a meal', false); await day(0);
    for (const n of ['2,450 steps', '6 h 48 min', 'Log a meal']) { await tap(n); await tap('Home'); } await sees('Hello, Rose');
    await run(`document.querySelector('.lkbar .fhset button').click()`); await shoot(`fh-${v}-dark`, false);
    close();
  };
  // Settings, My reminders and the pages behind them (#260), on every kind of phone.
  const settings = async z => {
    const { run, size, shoot, open, close } = await tab();
    await size(360, 796); await open('#st-set');
    const pages = ids.filter(i => i.startsWith('st-') && !['st-leave', 'st-os'].includes(i)), pause = () => new Promise(r => setTimeout(r, 15));
    await run(`document.documentElement.style.setProperty('--z', ${z})`);
    const to = async id => { await run(`location.hash = '${id}'`); await pause(); };
    const set = (k, v) => run(`(() => { const e = document.querySelector('#stday'); e.value = '${v}'; e.dispatchEvent(new Event('change', { bubbles: true })); })()`);
    for (let m = 0; m < 5; m++) { await to('st-set'); await set('phone', m);
      for (const p of pages) { await to(p);
        const r = await run(`(() => { const split = [], walk = document.createTreeWalker(document.querySelector('.fh'), NodeFilter.SHOW_TEXT);
          for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) { const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length); if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
          const f = document.querySelector('.fhp'); return { split, wide: Math.max(document.documentElement.scrollWidth, ...[...document.querySelectorAll('.fh *')].map(e => e.getBoundingClientRect().right)), long: f.scrollHeight, high: f.clientHeight, act: [...f.querySelectorAll('[data-act]')].map(e => e.dataset.act.split(':')[0]), filled: [...f.querySelectorAll('.b:not(.o):not(.x)')].length }; })()`); r.act.forEach(a => used.add(a));
        if (r.split.length) bad.push(`${p}, phone ${m}, ${z}: split word ${r.split}`); if (r.wide > 361) bad.push(`${p}, phone ${m}, ${z}: wider than the phone`); if (r.filled > 1) bad.push(`${p}: ${r.filled} filled buttons`);
        if (['st-set', 'st-rem', 'st-phone'].includes(p)) console.log(`${p} at ${z * 100}%, phone ${m}: ${r.long} px in ${r.high}`);
        if (m === 0 || p === 'st-phone' || p === 'st-set') await shoot(`${p}-${m}@${z}`, false); } }
    if (z === 1) {
      const tap = async t => { if (!await run(`(() => { const e = [...document.querySelectorAll('.fh button')].find(e => e.innerText.trim().startsWith(${JSON.stringify(t)})); e?.click(); return !!e; })()`)) bad.push(`settings: no button “${t}”`); await pause(); };
      const sees = async (t, on = true) => { if (await run(`document.querySelector('#scr').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`settings: “${t}” ${on ? 'isn’t' : 'is still'} shown`); };
      const type = (q, v) => run(`(() => { const i = document.querySelector('${q}'); i.value = '${v}'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
      await open('#st-set'); await tap('My reminders'); await tap('Sleep'); await tap('My reminders'); await sees('Bedtime 10 pm');
      await tap('Sleep'); await type('#sbed', '11:30'); await tap('My reminders'); await sees('Save your changes?'); await tap('Don’t save'); await sees('Bedtime 10 pm');
      await tap('Sleep'); await type('#sbed', '23:30'); await tap('Home'); await sees('Save your changes?'); await tap('Save'); await sees('Hello, Rose'); await tap('Settings'); await tap('My reminders'); await sees('Bedtime 11:30 pm');
      await tap('Sleep'); await type('#swake', '7 am'); await tap('Save'); await sees('up at 7 am'); await tap('Sleep'); await tap('pm'); await type('#swake', 'soon'); await tap('Save'); await sees('Type a time, like 6:30'); await type('#swake', '645'); await tap('Save'); await sees('up at 6:45 am');
      await tap('Meals'); await tap('Lunch'); await tap('Save'); await sees('Breakfast and dinner');
      await tap('Walking'); await tap('Remove'); await tap('Save'); await sees('6 pm'); await sees('12:30 pm', false); await tap('Settings');
      await tap('Charts on Home'); await tap('Sleep'); await tap('Settings'); await sees('5 of 6 are shown'); await tap('Simple or Full Home'); await tap('Simple'); await tap('Settings'); await sees('Charts on Home', false); await tap('Home'); await sees('Today so far');
      await tap('Settings'); await set('phone', 3); await sees('2 things are off'); await tap('Phone setup'); await tap('Notifications'); await tap('Open the setting'); await tap('Send a test'); await sees('Sent.'); await tap('Phone setup'); await sees('1 thing is off'); await tap('Newest readings'); await sees('From Fitbit, 4 minutes ago');
      await tap('My health'); await tap('Meals'); await tap('Log a meal');
      await open('#st-os'); await run(`[...document.querySelectorAll('#scr button')].find(e => e.innerText.trim() === 'Open').click()`); await pause(); await sees('My blood pressure'); await tap('Home'); await sees('Hello, Rose');
    }
    close();
  };
  // My charts and the large charts (#264): each state at three text sizes, every chart from every place that opens it.
  const charts = async () => {
    const { run, size, shoot, open, close } = await tab();
    await size(360, 796); const pause = () => new Promise(r => setTimeout(r, 15));
    const zoom = z => run(`(() => { const e = document.querySelector('#size'); if (![...e.options].some(o => +o.value === ${z})) throw new Error('no size ${z}'); e.value = '${z}'; e.dispatchEvent(new Event('change')); })()`);
    const pick = (id, v) => run(`(() => { const e = document.querySelector('#${id}'); e.value = '${v}'; e.dispatchEvent(new Event('change', { bubbles: true })); })()`);
    const tap = async t => { const act = await run(`(() => { const e = [...document.querySelectorAll('.fh button')].find(e => e.innerText.trim().startsWith(${JSON.stringify(t)})); const act = e?.dataset.act ?? ''; e?.click(); return e ? act : null; })()`); if (act === null) bad.push(`charts: no button “${t}”`); else used.add(act.split(':')[0]); await pause(); };
    const sees = async (t, on = true) => { if (await run(`document.querySelector('.fh').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`charts: “${t}” ${on ? 'isn’t' : 'is still'} shown`); };
    const look = async name => { const r = await run(`(() => { const split = [], walk = document.createTreeWalker(document.querySelector('.fh'), NodeFilter.SHOW_TEXT);
        for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) { const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length); if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
        const hit = []; for (const svg of document.querySelectorAll('.fh svg.ch')) { const b = [...svg.querySelectorAll('text')].filter(e => e.textContent.trim()).map(e => [e.textContent, e.getBoundingClientRect()]), f = svg.getBoundingClientRect();
          b.forEach(([t, p], i) => { if (p.left < f.left - 1 || p.right > f.right + 1 || p.top < f.top - 2 || p.bottom > f.bottom + 2) hit.push(t + ' is cut off'); b.slice(i + 1).forEach(([u, q]) => { if (p.left < q.right - 1 && q.left < p.right - 1 && p.top < q.bottom - 3 && q.top < p.bottom - 3) hit.push(t + ' over ' + u); }); }); }
        const f = document.querySelector('.fhp'); return { split, hit, wide: Math.max(document.documentElement.scrollWidth, ...[...document.querySelectorAll('.fh *')].map(e => e.getBoundingClientRect().right)), long: f.scrollHeight, high: f.clientHeight, text: f.innerText }; })()`);
      if (r.split.length) bad.push(`${name}: split word ${r.split}`); if (r.wide > 361) bad.push(`${name}: wider than the phone (${r.wide})`); if (r.hit.length) bad.push(`${name}: in a chart, ${r.hit.join('; ')}`); if (/undefined|NaN|null|Invalid/.test(r.text)) bad.push(`${name}: broken text`);
      console.log(`${name}: ${r.long} px in ${r.high}`); await shoot(name.replace(/[^\w@.]+/g, '-'), false); };
    const all = ['Glucose', 'Blood pressure', 'Steps', 'Heart rate', 'Sleep', 'Weight', 'Calories', 'Blood oxygen'];
    for (const z of [1, 1.3, 1.6, 2]) { await open('#mc-list'); await zoom(z);
      for (const d of [2, 1, 0]) { await pick('mcd', d); await look(`charts state ${d} @${z}`); }
      for (const n of all) { await tap(n); await look(`large ${n} @${z}`); if (n !== 'Blood pressure') { await tap('Earlier'); await look(`large ${n} earlier @${z}`); } if (n === 'Heart rate') { await tap('Week'); await look(`large resting @${z}`); await tap('Earlier'); await tap('Day'); } if (n === 'Glucose') { await tap('24 h'); await look(`large glucose 24 h @${z}`); await tap('12 h'); } await tap('My charts'); } }
    await open('#fh-d-home'); await tap('Calories'); await sees('that day’s target'); await tap('Earlier'); await sees('1 to 7 January'); await tap('Later'); await sees('Last 7 days'); await tap('Home'); await sees('Hello, Rose');
    await open('#mc-list'); await run(`document.querySelector('.lkbar button').click()`); await look('charts dark'); await tap('Calories'); await look('large Calories dark');
    await open('#fh-s-home'); await tap('6 h 48 min'); await sees('fell asleep'); await tap('Home'); await sees('Hello, Rose');
    await tap('My health'); await tap('My charts'); await tap('Blood oxygen'); await tap('My charts'); await tap('My health'); await sees('My lab reports');
    close();
  };
  // The caregiver apps' first screen (#320): every person and situation at four text sizes, and the way to answer an alert.
  const caregivers = async z => { // z: one text size, or 0 for the way to answer an alert
    const { run, size, shoot, open, close } = await tab();
    await size(360, 796); const pause = () => new Promise(r => setTimeout(r, 15));
    const pick = async (id, v) => { used.add('cgset'); await run(`(() => { const e = document.querySelector('#${id}'); e.value = '${v}'; e.dispatchEvent(new Event('change', { bubbles: true })); })()`); await pause(); };
    const tap = async t => { const act = await run(`(() => { const e = [...document.querySelectorAll('#scr button')].find(e => (e.innerText.trim().startsWith(${JSON.stringify(t)}))); const act = e?.dataset.act ?? ''; e?.click(); return e ? act : null; })()`); if (act === null) bad.push(`caregivers: no button “${t}”`); else used.add(act.split(':')[0]); await pause(); };
    const sees = async (t, on = true) => { if (await run(`document.querySelector('#scr').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`caregivers: “${t}” ${on ? 'isn’t' : 'is still'} shown`); };
    const look = async name => { const r = await run(`(() => { const split = [], walk = document.createTreeWalker(document.querySelector('.fh'), NodeFilter.SHOW_TEXT);
        for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) { const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length); if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
        const f = document.querySelector('.fhp'), tabs = document.querySelector('.fh .nvtabs')?.getBoundingClientRect().top ?? 9999, main = document.querySelector('.fh .b:not(.o)');
        return { split, wide: Math.max(document.documentElement.scrollWidth, ...[...document.querySelectorAll('.fh *')].map(e => e.getBoundingClientRect().right)), long: f?.scrollHeight, high: f?.clientHeight, filled: document.querySelectorAll('.fh .b:not(.o)').length, main: !main || main.getBoundingClientRect().bottom <= tabs,
          tight: [...document.querySelectorAll('.nvtabs span')].filter(e => e.getBoundingClientRect().width > e.parentElement.getBoundingClientRect().width).map(e => e.innerText) }; })()`);
      if (r.split.length) bad.push(`${name}: split word ${r.split}`); if (r.wide > 361) bad.push(`${name}: wider than the phone (${r.wide})`); if (r.filled > 1) bad.push(`${name}: ${r.filled} filled buttons`); if (r.tight.length) bad.push(`${name}: tab too narrow for ${r.tight}`);
      console.log(`${name}: ${r.long} px in ${r.high}${r.main ? '' : ', main button BELOW'}`); await shoot(name.replace(/[^\w@.]+/g, '-')); };
    if (z) { await open('#cg-people'); await run(`(() => { const e = document.querySelector('#size'); e.value = '${z}'; e.dispatchEvent(new Event('change')); })()`);
      for (const w of [0, 1, 2]) { await pick('cgw', w); if (!w) await pick('cpd', 1); for (let i = 0; i < 5; i++) { await pick('cgs', i); await look(`cg ${['one', 'three', 'home'][w]} ${i} @${z}`); } } }
    if (z) { await open('#cg-alert'); await run(`(() => { const e = document.querySelector('#size'); e.value = '${z}'; e.dispatchEvent(new Event('change')); })()`); await look(`cg alert @${z}`); await tap('I’ll check on the medicine'); await look(`cg alert mine @${z}`); }
    if (z) return close();
    await open('#cg-people'); await tap('I’ll check on the medicine'); await sees('You’re checking on this'); await tap('I can’t check'); await sees('Nobody is checking yet'); await tap('They took it'); await sees('Marked as taken'); await sees('No alerts');
    await pick('cgs', 4); await tap('OK'); await sees('Summary for Mum', false); await tap('OK'); await sees('added Joyce', false); await tap('Mum'); await sees('last sent data'); await tap('Steps:'); await tap('Mum'); await tap('My people'); await tap('Settings'); await sees('Your phones'); await tap('My people');
    await pick('cgw', 2); await sees('Hello, Amara'); await pick('cgs', 1); await tap('Lock screen'); await look('cg lock'); await tap('I’ll check on the medicine'); await sees('You’re checking on this');
    await tap('Show dark'); await look('cg alert dark'); await open('#cg-lock'); await tap('Coach'); await tap('They took it'); await sees('Marked as taken'); await open('#cg-people'); await tap('Show dark'); await look('cg dark'); await pick('cgp', 1); await look('cg android dark');
    close();
  };
  // One person's page (#343): the page with everything that can be known, each chart, and what someone who can change things does there.
  const person = async z => {
    const { run, size, shoot, open, close } = await tab();
    await size(360, 796); const pause = () => new Promise(r => setTimeout(r, 15));
    const pick = async (id, v) => { used.add('cpset').add('cgset'); await run(`(() => { const e = document.querySelector('#${id}'); e.value = '${v}'; e.dispatchEvent(new Event('change', { bubbles: true })); })()`); await pause(); };
    const tap = async t => { const act = await run(`(() => { const e = [...document.querySelectorAll('#scr button')].find(e => e.innerText.trim().startsWith(${JSON.stringify(t)})); const act = e?.dataset.act ?? ''; e?.click(); return e ? act : null; })()`); if (act === null) bad.push(`person: no button “${t}”`); else used.add(act.split(':')[0]); await pause(); };
    const sees = async (t, on = true) => { if (await run(`document.querySelector('#scr').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`person: “${t}” ${on ? 'isn’t' : 'is still'} shown`); };
    const type = (id, v) => run(`(() => { const i = document.querySelector('#${id}'); i.value = '${v}'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    const look = async name => { const r = await run(`(() => { const split = [], walk = document.createTreeWalker(document.querySelector('.fh'), NodeFilter.SHOW_TEXT);
        for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) { const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length); if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
        const f = document.querySelector('.fhp'), text = f.innerText;
        return { split, broken: /undefined|null|NaN/.test(f.innerHTML), long: f.scrollHeight, high: f.clientHeight, filled: document.querySelectorAll('.fh .b:not(.o):not(.x)').length, wide: Math.max(document.documentElement.scrollWidth, ...[...document.querySelectorAll('.fh *')].map(e => e.getBoundingClientRect().right)) }; })()`);
      if (r.split.length) bad.push(`${name}: split word ${r.split}`); if (r.wide > 361) bad.push(`${name}: wider than the phone (${r.wide})`); if (r.filled > 1) bad.push(`${name}: ${r.filled} filled buttons`); if (r.broken) bad.push(`${name}: broken text`);
      console.log(`${name}: ${r.long} px in ${r.high}`);
      if (shots) { await run(`document.querySelector('.fh').style.cssText += ';height:auto;overflow:visible'; document.querySelector('.fhp').style.flex = 'none'`); await size(360, Math.max(796, r.long + 420)); await shoot(name.replace(/[^\w@.]+/g, '-'), false); await size(360, 796); await run(`document.querySelector('.fh').style.height = document.querySelector('.fh').style.overflow = document.querySelector('.fhp').style.flex = ''`); } };
    const text = async () => run(`(() => { const e = document.querySelector('#size'); e.value = '${z}'; e.dispatchEvent(new Event('change')); })()`);
    if (z) { await open('#cg-one'); await text(); await pick('cgs', 0);
      for (let d = 0; d < 9; d++) { await pick('cpd', d); await look(`person ${d} @${z}`); } await pick('cpd', 5); await pick('cgs', 1); await look(`person alert @${z}`);
      for (const k of ['up', 'steps', 'sleep', 'glu', 'bp', 'heart', 'kg', 'ox']) { await open('#cg-c-' + k); await text(); await look(`chart ${k} @${z}`); for (const d of { steps: [1, 2, 6, 7], bp: [1, 8], sleep: [2], heart: [2], ox: [2] }[k] ?? []) { await pick('cpd', d); await look(`chart ${k} ${d} @${z}`); } await pick('cpd', 0); if (k !== 'bp') { await tap('Earlier'); await look(`chart ${k} earlier @${z}`); } }
      for (const p of ['cg-all', 'cg-bp-add', 'cg-bp-check', 'cg-bp-high', 'cg-bp-rm', 'cg-bp-target', 'cg-upset']) { await open('#' + p); await text(); await look(`${p} @${z}`); }
      return close(); }
    await open('#cg-one'); await pick('cgs', 0); await pick('cpd', 1); await sees('Worth mentioning to the doctor'); await sees('No alerts');
    await tap('Steps were lower'); await sees('Fewer steps than usual'); await tap('Leave these days out'); await sees('You left out'); await tap('Mum'); await sees('Steps were lower', false); await tap('Steps:'); await tap('Count these days again'); await sees('Fewer steps than usual');
    await pick('cpr', 1); await sees('Leave these days out', false); await tap('Mum'); await tap('Blood pressure was above'); await sees('Type in a reading', false); await sees('Above the target on 6 of 7'); await pick('cpr', 0);
    await tap('Below 130/80'); await type('cta', 145); await type('ctb', 90); await tap('Use this target'); await sees('Not above the target'); await tap('Type in a reading'); await type('bs', 186); await type('bd', 112); await tap('Next'); await sees('186/112'); await tap('Yes, save it'); await sees('very high reading'); await tap('Close'); await sees('Today, 10:30 am'); await look('chart bp high');
    await tap('186/112'); await sees('Remove this reading?'); await tap('Yes, remove it'); await sees('186/112', false); await tap('Show all'); await tap('Mum');
    await tap('Got up:'); await tap('The “not up yet” alert'); await run(`(() => { const e = document.querySelector('#upH'); e.value = '3'; e.dispatchEvent(new Event('input', { bubbles: true })); })()`); await tap('Save'); await sees('3 hours after'); await tap('Mum');
    await tap('All charts'); await tap('Weight'); await tap('All charts'); await tap('Mum'); await pick('cpd', 3); await sees('Reminders can’t show'); await tap('OK'); await sees('Reminders can’t show', false); await sees('Notifications are off on Mum’s phone');
    await tap('Show dark'); await look('person dark'); await pick('cpd', 8); await sees('No numbers yet'); await tap('Blood pressure'); await sees('No readings yet');
    close();
  };
  // A caregiver's medicines and lab reports (#344): each thing that can be known, and every change from start to end.
  const medicines = async z => {
    const { run, size, shoot, open, close } = await tab();
    await size(360, 796); const pause = () => new Promise(r => setTimeout(r, 15));
    const pick = async (id, v) => { used.add('cmset').add('cpset').add('cgset'); await run(`(() => { const e = document.querySelector('#${id}'); e.value = '${v}'; for (const k of ['input', 'change']) e.dispatchEvent(new Event(k, { bubbles: true })); })()`); await pause(); };
    const tap = async t => { const act = await run(`(() => { const e = [...document.querySelectorAll('#scr button')].find(e => e.innerText.trim().startsWith(${JSON.stringify(t)})); const act = e?.dataset.act ?? ''; e?.click(); return e ? act : null; })()`); if (act === null) bad.push(`medicines: no button “${t}”`); else used.add(act.split(':')[0]); await pause(); };
    const sees = async (t, on = true) => { if (await run(`document.querySelector('#scr').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`medicines: “${t}” ${on ? 'isn’t' : 'is still'} shown`); };
    const type = async (id, v) => { await run(`(() => { const i = document.querySelector('#${id}'); i.value = '${v}'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`); };
    const look = async name => { const r = await run(`(() => { const split = [], walk = document.createTreeWalker(document.querySelector('.fh'), NodeFilter.SHOW_TEXT);
        for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) { const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length); if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
        const f = document.querySelector('.fhp');
        return { split, broken: /undefined|null|NaN/.test(f.innerText), long: f.scrollHeight, high: f.clientHeight, filled: document.querySelectorAll('.fh .b:not(.o):not(.x)').length, wide: Math.max(document.documentElement.scrollWidth, ...[...document.querySelectorAll('.fh *')].map(e => e.getBoundingClientRect().right)) }; })()`);
      if (r.split.length) bad.push(`${name}: split word ${r.split}`); if (r.wide > 361) bad.push(`${name}: wider than the phone (${r.wide})`); if (r.filled > 1) bad.push(`${name}: ${r.filled} filled buttons`); if (r.broken) bad.push(`${name}: broken text`);
      console.log(`${name}: ${r.long} px in ${r.high}`);
      if (shots) { await run(`document.querySelector('.fh').style.cssText += ';height:auto;overflow:visible'; document.querySelector('.fhp').style.flex = 'none'`); await size(360, Math.max(796, r.long + 420)); await shoot(name.replace(/[^\w@.]+/g, '-'), false); await size(360, 796); await run(`document.querySelector('.fh').style.height = document.querySelector('.fh').style.overflow = document.querySelector('.fhp').style.flex = ''`); } };
    const text = () => run(`(() => { const e = document.querySelector('#size'); e.value = '${z}'; e.dispatchEvent(new Event('change')); })()`);
    if (z) { await open('#cg-med'); await text();
      for (let d = 0; d < 7; d++) { await pick('cmd', d); await look(`med ${d} @${z}`); } await pick('cmd', 5); await tap('Count Mum’s'); await look(`cg-med-recount @${z}`); await tap('Later'); await pick('cmd', 0); await pick('cpr', 1); await look(`med only see @${z}`); await pick('cpr', 0);
      await open('#cg-med-one'); await text(); for (const d of [0, 2, 3, 5]) { await pick('cmd', d); await look(`med one ${d} @${z}`); } await pick('cmd', 0); await pick('cpr', 1); await look(`med one only see @${z}`);
      for (const p of ['cg-med-photo', 'cg-med-type', 'cg-med-check', 'cg-med-count', 'cg-med-refill', 'cg-med-rm', 'cg-med-rem', 'cg-lab', 'cg-lab-one', 'cg-lab-big']) { await open('#' + p); await text(); await look(`${p} @${z}`); }
      await open('#cg-med'); await text(); await tap('Amlodipine'); await tap('Every day at 8 pm'); await tap('Only on some days'); await tap('Add another time'); await look(`cg-med-times @${z}`); await type('ct1', '10:30 pm'); await tap('Sunday'); await tap('Next'); await look(`cg-med-times-ok @${z}`);
      return close(); }
    await open('#cg-one'); await pick('cgs', 0); await sees('Next: Amlodipine 5 mg at 8 pm'); await tap('Medicines:'); await sees('12 of 14 taken'); await sees('Not answered: Amlodipine 5 mg, yesterday at 8 pm'); await sees('Not taken: Amlodipine 5 mg, Saturday at 8 pm');
    // change the times: the same, then a later one that starts today, then only on some days
    await tap('Amlodipine'); await sees('About 24 days left'); await sees('Runs out around Sunday 7 February'); await tap('Every day at 8 pm'); await tap('Next'); await sees('These are the times it has now'); await tap('Leave it as it is');
    await tap('Every day at 8 pm'); await type('ct0', '10:30 pm'); await tap('Next'); await sees('The new times start today, at 10:30 pm'); await sees('10:30 pm is in Mum’s quiet hours'); await tap('Make a sound'); await tap('Change the times of Mum’s'); await sees('Every day at 10:30 pm'); await tap('Sound at 10:30 pm');
    await tap('Every day at 10:30 pm'); await type('ct0', '8 am'); await tap('Next'); await sees('Today’s dose stays at 10:30 pm'); await tap('Change the times');
    await tap('Only on some days'); for (const d of ['Tuesday', 'Saturday']) await tap(d); await tap('Add another time'); await type('ct1', '9 pm'); await tap('Next'); await sees('Choose the first day'); await sees('Today'); await tap('Friday 15 January'); await sees('Choose the first day', false); await sees('Change the times of Mum’s'); await tap('Change the times'); await sees('Time 2'); await tap('Take the second'); await tap('Every day'); await tap('Next'); await tap('Keep the old times');
    // supply, the switch, the warning
    await tap('I bought more'); await tap('Save'); await sees('Type a number'); await tap('I bought more'); await type('cmn', 30); await tap('Save'); await sees('About 54 days left'); await tap('Count what’s left'); await type('cmn', 20); await tap('Save'); await sees('About 20 days left');
    await tap('Don’t skip'); await sees('after 1 reminder'); await tap('First warning'); await type('cmr', 25); await tap('Save'); await sees('25 days');
    // pause, start again, take off
    await tap('Pause Mum’s'); await sees('You paused it today'); await sees('Pause Mum’s', false); await tap('Medicines'); await sees('Paused'); await tap('Amlodipine'); await tap('Start Mum’s Amlodipine again'); await sees('You paused it', false);
    await tap('Take Mum’s'); await tap('Keep it'); await tap('Take Mum’s'); await tap('Take Mum’s'); await sees('Amlodipine 5 mg', false);
    // add one from a photo, and by typing
    await tap('Add a medicine for Mum'); await tap('Take a photo'); await sees('4 lines left'); await tap('Name'); await tap('Strength'); await tap('How many'); await tap('When'); await tap('Start Mum’s reminders'); await sees('Count everything there is'); await tap('Skip for now'); await sees('No reminders yet'); await tap('Medicines');
    await tap('Add a medicine for Mum'); await tap('Type it in'); await type('cfn', 'Ramipril'); await tap('Next'); await sees('not filled in'); await tap('Fill in'); await type('cfa', 2); await type('ct0', '7:15 am'); await tap('Next'); await sees('2 tablets'); await sees('7:15 am'); await tap('Correct something'); await tap('Next'); await tap('Don’t add it'); await sees('Ramipril', false);
    await pick('cmd', 4); await sees('Not checked yet'); await pick('cpr', 1); await sees('Not checked yet', false); await sees('Add a medicine', false); await sees('How reminders', false); await tap('Amlodipine'); await sees('Pause', false); await sees('I bought more', false); await pick('cpr', 0); await tap('Medicines'); await tap('Lisinopril'); await tap('Correct something'); await tap('Next'); await sees('4 lines left'); await tap('Medicines');
    await tap('How reminders reach Mum'); await sees('does it speak'); await sees('Now that is 70 minutes'); await tap('Show it quietly'); await sees('does it speak', false); await tap('Also make a sound'); await pick('cmsn', 0); await tap('Hide the name'); await tap('Change Mum’s reminders'); await sees('then a sound');
    await tap('Show dark'); await look('med dark');
    // after coach was off: one counted, then a wrong one, then all
    await pick('cmd', 5); await pick('cpr', 1); await sees('Count Mum’s medicines', false); await pick('cpr', 0); await tap('Count Mum’s medicines'); await type('cmn_met', 30); await tap('Save'); await sees('About 30 days left'); await sees('Count Mum’s medicines');
    await tap('Count Mum’s medicines'); await sees('Metformin', false); await type('cmn_aml', 'ten'); await tap('Save'); await sees('Not saved'); await tap('Count Mum’s medicines'); await type('cmn_aml', 12); await tap('Save'); await sees('About 12 days left'); await sees('Coach was off for a while', false);
    await pick('cmd', 6); await sees('No medicines yet'); await tap('Mum');
    await tap('Lab reports'); await tap('3 December 2026'); await tap('Picture of page 1'); await sees('page 1 of 2'); await tap('The next page'); await sees('page 2 of 2'); await tap('The page before'); await tap('Lab report'); await tap('Save page 1'); await sees('Your iPhone asks'); await pick('cgp', 1); await tap('Save page 2'); await sees('Saved in Downloads'); await tap('Lab reports'); await pick('cmb', 1); await sees('No lab reports yet');
    close();
  };
  // A caregiver's Settings, Notifications and Sharing (#345): each state, and every change from start to end.
  const notifications = async z => {
    const { run, size, shoot, open, close } = await tab();
    await size(360, 796); const pause = (ms = 15) => new Promise(r => setTimeout(r, ms));
    const pick = async (id, v) => { used.add('cnset2').add('cgset').add('cpset'); await run(`(() => { const e = document.querySelector('#${id}'); e.value = '${v}'; e.dispatchEvent(new Event('change', { bubbles: true })); })()`); await pause(); };
    const tap = async t => { const act = await run(`(() => { const e = [...document.querySelectorAll('#scr button')].find(e => e.innerText.trim().startsWith(${JSON.stringify(t)})); const act = e?.dataset.act ?? ''; e?.click(); return e ? act : null; })()`); if (act === null) bad.push(`notifications: no button “${t}”`); else used.add(act.split(':')[0]); await pause(); };
    const sees = async (t, on = true) => { if (await run(`document.querySelector('#scr').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`notifications: “${t}” ${on ? 'isn’t' : 'is still'} shown`); };
    const type = (id, v) => run(`(() => { const i = document.querySelector('#${id}'); i.value = '${v}'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    const text = () => run(`(() => { const e = document.querySelector('#size'); e.value = '${z}'; e.dispatchEvent(new Event('change')); })()`);
    const look = async name => { const r = await run(`(() => { const split = [], walk = document.createTreeWalker(document.querySelector('.fh'), NodeFilter.SHOW_TEXT);
        for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) { const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length); if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
        const f = document.querySelector('.fhp');
        return { split, broken: /undefined|null|NaN/.test(f.innerText), long: f.scrollHeight, high: f.clientHeight, filled: document.querySelectorAll('.fh .b:not(.o):not(.x)').length, wide: Math.max(document.documentElement.scrollWidth, ...[...document.querySelectorAll('.fh *')].map(e => e.getBoundingClientRect().right)) }; })()`);
      if (r.split.length) bad.push(`${name}: split word ${r.split}`); if (r.wide > 361) bad.push(`${name}: wider than the phone (${r.wide})`); if (r.filled > 1) bad.push(`${name}: ${r.filled} filled buttons`); if (r.broken) bad.push(`${name}: broken text`);
      console.log(`${name}: ${r.long} px in ${r.high}`);
      if (shots) { await run(`document.querySelector('.fh').style.cssText += ';height:auto;overflow:visible'; document.querySelector('.fhp').style.flex = 'none'`); await size(360, Math.max(796, r.long + 420)); await shoot(name.replace(/[^\w@.]+/g, '-'), false); await size(360, 796); await run(`document.querySelector('.fh').style.height = document.querySelector('.fh').style.overflow = document.querySelector('.fhp').style.flex = ''`); } };
    if (z) { await open('#cg-nt'); await text();
      for (const w of [0, 1, 2]) { await pick('cgw', w); await look(`nt ${w} @${z}`); } await pick('cgw', 1);
      for (const d of [1, 2, 3]) { await pick('cnd', d); await look(`nt state ${d} @${z}`); }
      for (const p of ['cg-nt-who', 'cg-nt-quiet', 'cg-nt-sum', 'cg-nt-test', 'cg-nt-reach', 'cg-set', 'cg-set-priv', 'cg-set-del', 'cg-set-phones', 'cg-set-phone', 'cg-set-out', 'cg-set-setup', 'cg-set-self', 'cg-sh', 'cg-sh-who', 'cg-sh-name', 'cg-sh-log', 'cg-sh-leave', 'cg-sh-left']) { await open('#' + p); await text(); await look(`${p} @${z}`); await pick('cgp', 1).catch(() => {}); if (/^cg-(set|nt)/.test(p)) { await look(`${p} android @${z}`); await pick('cgw', 2); await look(`${p} owner @${z}`); } }
      await open('#cg-people'); await text(); await pick('cnd', 1); await look(`people no alerts @${z}`); await pick('cgs', 0); await pick('cnd', 3); await look(`people unknown @${z}`);
      return close(); }
    // wake me takes the switches for Focus away, and they come back as they were
    await open('#cg-nt'); await sees('Waits until 7 am, except very high blood pressure'); await tap('Mum'); await sees('Also in my quiet hours and during Focus'); await sees('it won’t make a sound'); await tap('Wake me'); await sees('Also during Focus', false); await sees('Also in my quiet hours', false); await tap('Wake me'); await sees('Also in my quiet hours'); await tap('Low or very high'); await sees('less than an hour old'); await tap('Mum’s phone is back'); await tap('Notifications'); await sees('1 of 6 turned off');
    await tap('Grandad'); await sees('blood pressure', false); await tap('Notifications'); await pick('cgp', 1); await tap('Mum'); await sees('Do Not Disturb'); await sees('silent mode', false); await tap('Notifications'); await pick('cgp', 0);
    // quiet hours and the summary
    await tap('Quiet hours'); await type('cqe', '6:30'); await tap('Save'); await sees('10 pm to 6:30 am'); await tap('Quiet hours'); await tap('Quiet hours'); await sees('Alerts come at any time'); await tap('Notifications'); await tap('Mum'); await sees('Also during Focus'); await sees('quiet hours', false); await tap('Notifications'); await tap('Summary'); await tap('Every day'); await tap('Notifications'); await sees('Every day');
    // the test alert, arriving and not; what stops alerts
    await tap('Send a test'); await sees('on its way'); await pause(2700); await sees('Alerts reach this phone'); await pick('cnd', 3); await tap('Send another'); await sees('on its way', true); await pause(2700); await sees('didn’t arrive'); await tap('See what to do'); await sees('by tomorrow'); await tap('Test alert'); await tap('Notifications'); await pick('cnd', 2); await sees('can’t come during Focus'); await tap('Open the setting'); await sees('can’t come during Focus', false); await pick('cnd', 1); await tap('Settings'); await sees('Alerts don’t reach this phone'); await tap('Phone setup'); await tap('Open the setting'); await sees('Alerts don’t reach', false);
    await open('#cg-people'); await pick('cnd', 3); await tap('See what to do'); await tap('My people'); await pick('cnd', 1); await tap('Open the setting'); await sees('Alerts don’t reach', false);
    // settings
    await tap('Settings'); await sees('Use Coach for myself', false); await pick('cgp', 1); await tap('Use Coach for myself'); await tap('Not now'); await tap('Your phones'); await tap('iPhone 16'); await tap('Sign it out'); await sees('iPhone 16', false); await tap('Settings'); await tap('Privacy'); await tap('Show my local time'); await tap('Settings'); await sees('can’t see your local time'); await tap('Sign out'); await tap('Stay signed in'); await tap('Privacy'); await tap('Delete my account'); await tap('Keep it'); await tap('Settings'); await pick('cgw', 2); await sees('Calorie budget'); await sees('Use Coach for myself', false); await tap('Sign out');
    // sharing
    await open('#cg-one'); await tap('Sharing'); await sees('Joyce'); await pick('csd', 1); await sees('Alerts don’t reach Daniel’s phone'); await pick('cpr', 1); await sees('Alerts don’t reach Daniel’s phone', false); await pick('cpr', 0); await tap('Daniel'); await tap('Daniel has a new phone'); await sees('gets a new link');
    await tap('What you call'); await type('shn', 'Grandad'); await tap('Save'); await sees('already call someone Grandad'); await type('shn', 'Mama'); await tap('Save'); await sees('already call', false); await tap('Sharing'); await tap('Recent changes'); await tap('Sharing'); await tap('Your alerts about Mum'); await tap('Sharing'); await pick('csd', 2); await sees('Joyce', false); await tap('Leave'); await sees('You’re the only one besides Mum'); await tap('Stop seeing'); await sees('no longer see Mum’s data'); await tap('My people');
    await open('#cg-nt'); await tap('Show dark'); await look('nt dark'); close();
  };
  // The owner's pages in the app (#367): every page in both versions, in the owner's own words, and every change from start to end.
  const owner = async z => {
    const { run, size, shoot, open, close } = await tab();
    await size(360, 796); const pause = (ms = 15) => new Promise(r => setTimeout(r, ms));
    const pick = async (id, v) => { used.add('owset').add('cmset').add('cgset'); await run(`(() => { const e = document.querySelector('#${id}'); e.value = '${v}'; e.dispatchEvent(new Event('change', { bubbles: true })); })()`); await pause(); };
    const tap = async t => { const act = await run(`(() => { const e = [...document.querySelectorAll('#scr button')].find(e => e.innerText.trim().startsWith(${JSON.stringify(t)})); const act = e?.dataset.act ?? ''; e?.click(); return e ? act : null; })()`); if (act === null) bad.push(`owner: no button “${t}”`); else used.add(act.split(':')[0]); await pause(); };
    const sees = async (t, on = true) => { if (await run(`document.querySelector('#scr').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`owner: “${t}” ${on ? 'isn’t' : 'is still'} shown`); };
    const type = (id, v) => run(`(() => { const i = document.querySelector('#${id}'); i.value = '${v}'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    const text = () => run(`(() => { const e = document.querySelector('#size'); e.value = '${z}'; e.dispatchEvent(new Event('change')); })()`);
    const look = async name => { const r = await run(`(() => { const split = [], walk = document.createTreeWalker(document.querySelector('.fh'), NodeFilter.SHOW_TEXT);
        for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) { const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length); if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
        const f = document.querySelector('.fhp');
        return { split, mum: document.querySelector('#own')?.value !== '1' && /^#(cg|ow)-/.test(location.hash) && !/^#ow-(mum|home|copy|meas)/.test(location.hash) && /\\bMum\\b/.test(f.innerText), broken: /undefined|null|NaN/.test(f.innerText), long: f.scrollHeight, high: f.clientHeight, filled: document.querySelectorAll('.fh .b:not(.o):not(.x)').length, wide: Math.max(document.documentElement.scrollWidth, ...[...document.querySelectorAll('.fh *')].map(e => e.getBoundingClientRect().right)) }; })()`);
      if (r.split.length) bad.push(`${name}: split word ${r.split}`); if (r.wide > 361) bad.push(`${name}: wider than the phone (${r.wide})`); if (r.filled > 1) bad.push(`${name}: ${r.filled} filled buttons`); if (r.broken) bad.push(`${name}: broken text`); if (r.mum && !/^ow-(one|send|allow|add)/.test(name)) bad.push(`${name}: speaks of someone else to the owner`);
      console.log(`${name}: ${r.long} px in ${r.high}`);
      if (shots) { await run(`document.querySelector('.fh').style.cssText += ';height:auto;overflow:visible'; document.querySelector('.fhp').style.flex = 'none'`); await size(360, Math.max(796, r.long + 420)); await shoot(name.replace(/[^\w@.]+/g, '-'), false); await size(360, 796); await run(`document.querySelector('.fh').style.height = document.querySelector('.fh').style.overflow = document.querySelector('.fhp').style.flex = ''`); } };
    const both = ['ow-feat', 'ow-off', 'ow-cond', 'ow-measure', 'ow-cuff', 'ow-lab-add', 'ow-lab-rm'], caregivers = ['cg-med', 'cg-med-one', 'cg-med-photo', 'cg-med-type', 'cg-med-check', 'cg-med-count', 'cg-med-recount', 'cg-med-times', 'cg-med-times-ok', 'cg-med-refill', 'cg-med-rm', 'cg-med-rem', 'cg-lab', 'cg-lab-one', 'cg-lab-big', 'cg-c-bp', 'cg-bp-add', 'cg-bp-check', 'cg-bp-high', 'cg-bp-rm', 'cg-bp-target'];
    const enter = async (p, v) => { await open('#ow-feat'); await text(); if (v) await pick('own', v); else await run(`(() => { const e = document.querySelector('#own'); e.dispatchEvent(new Event('change', { bubbles: true })); })()`); await run(`location.hash = '#${p}'`); await pause(40); };
    if (z) {
      for (const v of [0, 1]) for (const p of [...both, ...caregivers]) { await enter(p, v); await look(`${p} ${v ? 'mum' : 'own'} @${z}`); }
      for (const p of ['ow-who', 'ow-one', 'ow-add', 'ow-send', 'ow-allow', 'ow-stop', 'ow-stopped', 'ow-log', 'ow-nt', 'ow-nt-quiet', 'ow-nt-voice', 'ow-mum', 'ow-home', 'ow-copy', 'ow-meas', 'cg-set-units', 'st-units']) { await open('#' + p); await text(); await look(`${p} @${z}`); }
      for (const o of [1, 2, 3]) { await open('#ow-who'); await text(); await pick('owp', o); await look(`ow-who ${o} @${z}`); }
      for (const o of [1, 2]) { await open('#ow-allow'); await text(); await pick('owj', o); await look(`ow-allow ${o} @${z}`); }
      for (const v of [0, 1]) { await enter('ow-cond', v); await tap('High blood pressure'); await tap('Diabetes'); await run(`location.hash = '#ow-feat'`); await pause(40); await pick('owd', 1); await look(`features suggested ${v ? 'mum' : 'own'} @${z}`); }
      await enter('cg-med', 0); for (const d of [2, 3, 4, 5, 6]) { await pick('cmd', d); await look(`my medicines ${d} @${z}`); } await enter('cg-med-one', 0); await pick('cmd', 3); await look(`my medicine paused @${z}`);
      await enter('ow-measure', 0); await tap('Only on some days'); await tap('Add another time'); await look(`measure some days @${z}`); await enter('ow-cuff', 0); await pick('oww', 1); await look(`cuff never said @${z}`); await tap('It’s done'); await look(`cuff done @${z}`);
      return close(); }
    // from My health: medicines, in the owner's words, from start to end
    await open(''); await run(`document.querySelector('#start [data-go="st-health"][data-act="own:1"]').click()`); used.add('own'); await pause(40); await sees('My health');
    await tap('My medicines'); await sees('My medicines'); await tap('Amlodipine'); await tap('Pause Amlodipine'); await sees('You paused it today'); await tap('Start Amlodipine again'); await tap('Take Amlodipine'); await tap('Keep it'); await tap('Don’t skip'); await sees('The people you share with are told after 1'); await tap('My medicines'); await tap('Add a medicine'); await tap('My medicines'); await tap('Medicine reminders'); await tap('Save'); await sees('My medicines'); await tap('My health');
    // lab reports: what is missing is said, then one is added and removed
    await tap('My lab reports'); await tap('Add a lab report'); await tap('Save'); await sees('Choose a picture first'); await tap('Take a photo'); await tap('Save'); await sees('Pick the day'); await type('labDay', '2027-02-01'); await tap('Save'); await sees('hasn’t come yet'); await type('labDay', '2027-01-12'); await tap('Save'); await sees('Test on 12 January 2027'); await tap('Add another page'); await sees('Picture of page 2'); await tap('Remove this lab report'); await sees('Its 2 pictures'); await tap('Remove this lab report'); await sees('12 January', false); await tap('My health');
    // blood pressure
    await tap('My blood pressure'); await sees('Say a reading'); await tap('Reminders to measure'); await tap('Add another time'); await type('bp2', '6 pm'); await tap('Save'); await sees('9 am and 6 pm'); await tap('Setting up the watch'); await tap('It’s done'); await sees('is set up until'); await tap('My blood pressure'); await pick('oww', 2); await sees('Setting up the watch', false); await tap('Say a reading'); await open('#st-rem'); await tap('Blood pressure'); await tap('Reminders to measure'); await tap('Save'); await sees('My reminders'); await tap('Medicines'); await tap('My reminders');
    // who can see my data: invite, allow, stop
    await open('#st-health'); await tap('Who can see my data'); await tap('Add someone'); await type('newName', 'Zoe <b>'); await tap('Yes'); await tap('Make the invitation'); await tap('Send the invitation'); await tap('WhatsApp'); await tap('Done'); await sees('Zoe', false);
    await pick('owp', 1); await tap('Answer Femi'); await tap('Don’t allow'); await sees('Femi can’t see anything'); await pick('owp', 1); await tap('Answer Femi'); await tap('Allow'); await sees('Femi can now see'); await tap('Femi'); await tap('Femi has a new phone'); await tap('Stop sharing with Femi'); await tap('Stop sharing with Femi'); await sees('Amara and Daniel still can'); await tap('Done'); await sees('Femi\nCan see', false); await tap('Recent changes'); await tap('Who can see my data');
    // features: what fits, then turning off Medicines
    await open('#st-set'); await tap('Features'); await tap('Conditions'); await tap('High blood pressure'); await tap('Losing weight'); await tap('Save'); await sees('This one fits you'); await sees('Suggested: losing weight'); await tap('Meals and calorie budget'); await sees('Turn on 1 feature', false); await tap('Meals and calorie budget'); await tap('Turn on 1 feature'); await sees('fits you', false); await tap('Medicines'); await sees('Turn off Medicines?'); await tap('Turn off Medicines'); await sees('Medicines are off'); await sees('This one fits you'); await tap('Not now'); await sees('fits you', false); await pick('owd', 1); await tap('Not now'); await pick('owd', 2); await sees('Always on: steps and reminders');
    // Notifications, and a caregiver's way to Mum's settings
    await open('#st-set'); await tap('Notifications'); await tap('Quiet hours'); await type('cqs', '7 pm'); await sees('Amlodipine', false); await tap('Save'); await tap('Quiet hours'); await sees('No sound, only shown'); await tap('Amlodipine'); await open('#ow-feat'); await pick('own', 1); await sees('Features for Mum'); await tap('Settings for Mum'); await tap('Simple or Full Home'); await tap('Full'); await tap('Settings for Mum'); await sees('Home is full'); await tap('Save a copy'); await sees('Mum will be told'); await tap('Settings for Mum'); await tap('Mum'); await tap('Settings for Mum');
    // units: the other one shows everywhere, for an owner and for a caregiver
    await open('#st-set'); await sees('Feet and pounds'); await tap('My health'); await tap('My charts'); await sees('157.4 lb'); await open('#st-units'); await tap('cm and kilos'); await tap('Settings'); await sees('cm and kilos'); await tap('About me'); await sees('Weight in kilos'); await tap('My health'); await tap('My charts'); await sees('71.4 kg'); await sees(' lb', false);
    await open('#cg-set'); await tap('Units'); await tap('Feet and pounds'); await run(`location.hash = '#cg-c-kg'`); await pause(40); await sees('157.4 lb'); await sees(' kg', false); await run(`location.hash = '#ow-meas'`); await pause(40); await sees('Weight in pounds');
    await open('#ow-feat'); await tap('Show dark'); await look('features dark'); close();
  };
  // From an invitation to My people (#346): each state at each text size, and every way in from start to end.
  const joining = async z => {
    const { run, size, shoot, open, close } = await tab();
    await size(360, 796); const pause = (ms = 15) => new Promise(r => setTimeout(r, ms));
    const pick = async (id, v) => { used.add('cjset').add('cgset'); await run(`(() => { const e = document.querySelector('#${id}'); e.value = '${v}'; e.dispatchEvent(new Event('change', { bubbles: true })); })()`); await pause(); };
    const tap = async t => { const act = await run(`(() => { const e = [...document.querySelectorAll('#scr button')].find(e => e.innerText.trim().startsWith(${JSON.stringify(t)})); const act = e?.dataset.act ?? ''; e?.click(); return e ? act : null; })()`); if (act === null) bad.push(`joining: no button “${t}”`); else used.add(act.split(':')[0]); await pause(); };
    const sees = async (t, on = true) => { if (await run(`document.querySelector('#scr').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`joining: “${t}” ${on ? 'isn’t' : 'is still'} shown`); };
    const type = (id, v) => run(`(() => { const i = document.querySelector('#${id}'); i.value = '${v}'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    const text = () => run(`(() => { const e = document.querySelector('#size'); e.value = '${z}'; e.dispatchEvent(new Event('change')); })()`);
    const look = async name => { const r = await run(`(() => { const split = [], walk = document.createTreeWalker(document.querySelector('.fh'), NodeFilter.SHOW_TEXT);
        for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) { const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length); if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
        const f = document.querySelector('.fhp, .os');
        return { split, broken: /undefined|null|NaN/.test(f.innerText), long: f.scrollHeight, high: f.clientHeight, filled: document.querySelectorAll('.fh .b:not(.o):not(.x)').length, wide: Math.max(document.documentElement.scrollWidth, ...[...document.querySelectorAll('.fh *')].map(e => e.getBoundingClientRect().right)) }; })()`);
      if (r.split.length) bad.push(`${name}: split word ${r.split}`); if (r.wide > 361) bad.push(`${name}: wider than the phone (${r.wide})`); if (r.filled > 1) bad.push(`${name}: ${r.filled} filled buttons`); if (r.broken) bad.push(`${name}: broken text`);
      console.log(`${name}: ${r.long} px in ${r.high}`); if (shots) await shoot(name.replace(/[^\w@.]+/g, '-'), false); };
    if (z) {
      for (const p of ['cj-page', 'cj-store', 'cj-hello', 'cj-code', 'cj-join', 'cj-ask', 'cj-lock', 'cj-add', 'cj-add-page', 'cj-add-num', 'cj-add-pick', 'cj-add-ok', 'cj-add-bad', 'cj-out', 'cj-in-page', 'cj-in', 'cj-others', 'cj-update']) { await open('#' + p); await text(); await look(`${p} @${z}`); await pick('cgp', 1); await look(`${p} android @${z}`); }
      await open('#cj-page'); await text(); await pick('cgp', 1); for (const a of [1, 2]) { await pick('cja', a); await look(`cj-page android ${a} @${z}`); }
      await open('#cj-join'); await text(); await pick('cju', 1); await look(`join known @${z}`); for (const v of [1, 2]) { await pick('cjv', v); await look(`join ${v} @${z}`); }
      for (const a of [0, 1]) { await open('#cj-wait'); await text(); await pick('cgp', a); for (const o of [0, 1, 2]) { await pick('cjo', o); await look(`wait ${a ? 'android' : 'iphone'} ${o} @${z}`); } if (!a) { await pick('cju', 1); for (const o of [0, 1, 2]) { await pick('cjo', o); await look(`wait known ${o} @${z}`); } } }
      await open('#cj-step'); await text(); await pick('cgp', 1); await look(`step note @${z}`); for (const k of ['bat', 'dnd', 'test']) { await tap(k === 'bat' ? 'Turn on' : 'Open the setting'); await look(`ask @${z}`); await tap('Allow'); await look(`step ${k} @${z}`); }
      for (const y of [1, 2]) { await open('#cj-out'); await text(); await pick('cjs', y); await look(`out ${y} @${z}`); } await open('#cj-update'); await text(); await pick('cjx', 1); await look(`update alert @${z}`);
      return close(); }
    // A, on an iPhone: the store's Open leads back to the link, then Join, two steps, and waiting
    await open('#cj-page'); await tap('The app doesn’t open'); await tap('Copy the code'); await sees('Copied'); await tap('Get the app'); await tap('Open'); await sees('Tap the link again'); await tap('Use a code'); await sees('Address', false); await tap('Paste'); if (await run(`!document.querySelector('#cjco').value`)) bad.push('joining: nothing was pasted'); await tap('Next'); await sees('What do you call Rose'); await type('cjm', 'Mum'); await tap('Join'); await sees('Step 1 of 2');
    await tap('Turn on notifications'); await tap('Don’t Allow'); await sees('Notifications are off'); await tap('Later'); await sees('Waiting for Mum'); await sees('Open Coach again later'); await tap('Set up alerts'); await tap('Open the setting'); await sees('Step 2 of 2'); await tap('Send a test'); await sees('on its way'); await pause(2700); await sees('It arrived'); await tap('Done'); await sees('We’ll tell you when they have'); await sees('Alerts reach this phone');
    await open('#cj-lock'); await tap('Coach'); await sees('You can now see Rose’s health data'); await tap('What we tell you'); await open('#cj-wait'); await pick('cjo', 1); await tap('Open Rose’s page'); await sees('Rose');
    // Android: the list first, then 4 steps, of which two are put off
    await open('#cj-page'); await pick('cgp', 1); await tap('Ask for the app'); await sees('usually within a day'); await pick('cja', 2); await sees('Become a tester'); await tap('Open the app'); await tap('Join'); await sees('Step 1 of 4'); await tap('Turn on'); await tap('Allow'); await tap('Later'); await tap('Later'); await sees('Step 4 of 4'); await tap('Later'); await sees('running in the background, Do Not Disturb and test alert'); await tap('Set up alerts'); await sees('Step 2 of 4');
    // someone who has Coach already: nothing to set up, and no second Grandad
    await open('#cj-page'); await tap('Open the app'); await pick('cju', 1); await type('cjm', 'Grandad'); await tap('Join'); await sees('already call someone Grandad'); await type('cjm', 'Mum'); await tap('Join'); await sees('Waiting for Mum'); await sees('Grandad'); await sees('Set up alerts', false);
    // another phone, and none left
    await open('#cg-set-phones'); await tap('Add a phone'); await tap('The new phone shows'); await tap('82'); await tap('Start again'); await tap('On the new phone'); await tap('Open the app'); await sees('47'); await open('#cj-add-pick'); await tap('47'); await tap('Your phones');
    await open('#cj-web'); await tap('Get the Coach app'); await tap('Open the app'); await tap('Sign in'); await tap('Sign them out'); await sees('signed out'); await open('#cj-update'); await pick('cjx', 1); await tap('I’ll check'); await sees('You’re checking'); await sees('Update Coach to go on');
    await open('#cj-page'); await tap('Show dark'); await look('join dark'); close();
  };
  // Being told about glucose (#327): off until ticked, the warning is there before that, and OK takes the card away.
  const glucose = async () => {
    const { run, open, close } = await tab();
    const tap = async t => { const act = await run(`(() => { const e = [...document.querySelectorAll('#scr button')].find(e => e.innerText.trim().startsWith(${JSON.stringify(t)})); const act = e?.dataset.act ?? ''; e?.click(); return e ? act : null; })()`); if (act === null) bad.push(`glucose: no button “${t}”`); else used.add(act.split(':')[0]); await new Promise(r => setTimeout(r, 15)); };
    const sees = async (t, on = true) => { if (await run(`document.querySelector('#scr').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`glucose: “${t}” ${on ? 'isn’t' : 'is still'} shown`); };
    const ticked = () => run(`[...document.querySelectorAll('#scr [role=checkbox]')].find(e => e.innerText.includes('Low or very high glucose')).getAttribute('aria-checked') === 'true'`);
    await open('#gn-ask'); await sees('Don’t rely on this to catch a low'); await sees('only if the reading is less than an hour old');
    if (await ticked()) bad.push('glucose: the choice starts ticked');
    await tap('A very high blood pressure'); await sees('Don’t wait with very high', false); await tap('A very high blood pressure'); await sees('Don’t wait with very high');
    await tap('Low or very high glucose'); if (!await ticked()) bad.push('glucose: the choice can’t be ticked');
    await tap('Save'); await sees('Your people'); await open('#gn-push'); await sees('There’s an alert for you'); await sees('lucose', false); await tap('Open'); await sees('64 mg/dL'); await sees('I’ll check', false); await tap('OK'); await sees('64 mg/dL', false);
    await open('#gn-high'); await sees('262 mg/dL'); await tap('OK'); await sees('262 mg/dL', false);
    close();
  };
  // Without a connection (#353): each state at four text sizes, and what a tap says when it fails.
  const offline = async z => {
    const { run, size, shoot, open, close } = await tab();
    await size(360, 796); const pause = (ms = 15) => new Promise(r => setTimeout(r, ms));
    const pick = async (id, v) => { used.add('coset').add('cgset'); await run(`(() => { const e = document.querySelector('#${id}'); e.value = '${v}'; e.dispatchEvent(new Event('change', { bubbles: true })); })()`); await pause(); };
    const tap = async t => { const act = await run(`(() => { const e = [...document.querySelectorAll('#scr button, #start .go')].find(e => (e.innerText.trim() || e.getAttribute('aria-label') || '').startsWith(${JSON.stringify(t)})); const act = e?.dataset.act ?? ''; e?.click(); return e ? act : null; })()`); if (act === null) bad.push(`offline: no button “${t}” on ${await run('location.hash')}`); else used.add(act.split(':')[0]); await pause(); };
    const sees = async (t, on = true) => { if (await run(`document.querySelector('.fh').innerText.includes(${JSON.stringify(t)})`) !== on) bad.push(`offline: “${t}” ${on ? 'isn’t' : 'is still'} shown on ${await run('location.hash')}`); };
    const look = async name => { const r = await run(`(() => { const split = [], walk = document.createTreeWalker(document.querySelector('.fh'), NodeFilter.SHOW_TEXT);
        for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}’]+/gu)) { const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length); if (new Set([...g.getClientRects()].map(b => Math.round(b.top))).size > 1) split.push(m[0]); }
        const f = document.querySelector('.fhp'), line = document.querySelector('.cline');
        return { split, broken: /undefined|null|NaN/.test(document.querySelector('.fh').innerText), long: f?.scrollHeight, high: f?.clientHeight, line: Math.round(line?.getBoundingClientRect().height ?? 0), wide: Math.max(document.documentElement.scrollWidth, ...[...document.querySelectorAll('.fh *')].map(e => e.getBoundingClientRect().right)) }; })()`);
      if (r.split.length) bad.push(`${name}: split word ${r.split}`); if (r.wide > 361) bad.push(`${name}: wider than the phone (${r.wide})`); if (r.broken) bad.push(`${name}: broken text`);
      console.log(`${name}: stays on top ${r.line} px, ${r.long} px in ${r.high}`); await shoot(name.replace(/[^\w@.]+/g, '-'), false); };
    const failed = async () => { for (let i = 0; i < 200; i++) { if (await run(`!!document.querySelector('.cof')`)) return; await pause(25); } bad.push('offline: a failed tap says nothing'); }; // a tab in the background has slow timers
    const review = async () => { await open(''); await tap('Without a connection'); };
    const text = () => run(`(() => { const e = document.querySelector('#size'); e.value = '${z}'; e.dispatchEvent(new Event('change')); })()`);
    if (z) { await review(); await text();
      for (const n of [1, 2, 4, 5, 6]) { await pick('co', n); await look(`off people ${n} @${z}`); }
        for (const n of [1, 2, 4, 6]) { await pick('co', n); await tap('Mum'); await look(`off mum ${n} @${z}`); if (n < 6) { await tap('Medicines'); await look(`off medicines ${n} @${z}`); } await tap('My people'); }
      await pick('co', 2); await tap('Lock screen'); await look(`off lock @${z}`); await tap('Coach'); await sees('There’s a new alert'); await look(`off new alert @${z}`); await pick('co', 3); await tap('I’ll check on the medicine'); await failed(); await look(`off failed @${z}`); await pick('co', 7); await tap('I’ll check on the medicine'); await failed(); await look(`off not confirmed @${z}`);
      return close(); }
    await review(); await sees('No connection. This is from 10:40 am.'); await sees('Someone may have taken care of it since'); await sees('I’ll check', false); await sees('so far today', false); await sees('No alerts at 10:40 am');
    await tap('Grandad'); await sees('The list from 10:40 am'); await tap('Medicines'); await sees('Atorvastatin'); await sees('This list is from 10:40 am'); await tap('Grandad'); await tap('My people');
    await tap('Mum'); await sees('last sent data at 10:36 am'); await tap('All charts'); await tap('Sleep'); await sees('This page shows here once'); await tap('All charts'); await tap('Steps'); await sees('This is from 10:40 am'); await sees('Leave these days out', false); await tap('All charts'); await tap('Blood pressure'); await sees('Type in a reading', false); await tap('All charts'); await tap('Mum');
    await tap('Lab reports'); await run(`document.querySelector('.fhp .r').click()`); await pause(); await sees('aren’t kept on this phone'); await tap('Lab reports'); await tap('Mum'); await tap('Medicines:'); await sees('Add a medicine', false); await tap('Amlodipine'); await sees('Pause Mum’s', false);
    await pick('co', 1); await sees('Updating. This is from 10:40 am.'); await tap('My people'); await sees('I’ll check', false); await pick('co', 0); await sees('I’ll check on the medicine'); await sees('10:40 am.', false);
    for (const [n, t] of [[4, 'yesterday'], [5, '14 January']]) { await pick('co', n); await sees('hasn’t answered', false); await sees(`Medicine list from ${t}`); await tap('Mum'); await tap('Medicines'); await sees(`No connection. This list is from ${t}.`); await sees('Amlodipine 5 mg'); await sees('days left', false); await tap('Mum'); await tap('My people'); }
    await pick('co', 6); await sees('Medicine list', false); await tap('Mum'); await sees('This page shows here once'); await tap('My people');
    // a tap that fails: an alert, then a form, then a change that works at once
    await pick('co', 3); await sees('No connection', false); await tap('I’ll check on the medicine'); await sees('Trying…'); await failed(); await sees('Nobody has been told that you’re checking.'); await sees('I’ll check on the medicine'); await sees('No connection. This is from');
    await tap('They took it'); await pick('co', 3); await tap('They took it'); await failed(); await sees('No connection. Nobody has been told.'); await tap('Mum'); await sees('I’ll check', false);
    await pick('co', 3); await tap('All charts'); await tap('Blood pressure'); await tap('Type in a reading'); for (const [id, v] of [['bs', 131], ['bd', 82]]) await run(`(() => { const i = document.querySelector('#${id}'); i.value = '${v}'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    await tap('Next'); await tap('Yes, save it'); await failed(); await sees('No connection. Nothing was changed.'); await look('off save failed'); await tap('Correct it'); if (await run(`document.querySelector('#bs').value`) !== '131') bad.push('offline: what was typed is lost');
    await tap('Blood pressure'); await sees('131/82', false); await sees('Type in a reading', false); await tap('My people');
    await pick('co', 3); await tap('Lock screen'); await tap('I’ll check on the medicine'); await failed(); await sees('Nobody has been told that you’re checking.'); await look('off lock failed'); await tap('My people');
    await pick('co', 7); await sees('No connection', false); await tap('I’ll check on the medicine'); await sees('Trying…'); await failed(); await sees('Not confirmed yet. We don’t know if the others were told that you’re checking.'); await sees('Trying…'); await look('off not confirmed'); await tap('It didn’t'); await sees('Nobody has been told that you’re checking.'); await sees('I’ll check on the medicine');
    await pick('co', 7); await tap('I’ll check on the medicine'); await failed(); await tap('It arrived'); await sees('You’re checking'); await sees('Not confirmed', false); await tap('I can’t check'); await failed(); await sees('if the others were told.'); await tap('It arrived'); await sees('Nobody is checking yet'); await tap('Mum'); await tap('All charts'); await tap('Blood pressure'); await tap('Type in a reading'); await tap('Next'); await tap('Yes, save it'); await failed(); await sees('We don’t know if this was saved.'); await tap('It arrived'); await sees('Type in a reading'); await tap('All charts'); await tap('Mum'); await tap('My people');
    await pick('cgw', 2); await pick('co', 2); await sees('Hello, Amara'); await sees('No connection', false); await sees('I’ll check', false); await look('off owner home'); await tap('My people'); await sees('No connection. This is from'); await pick('cgw', 0); await sees('last sent data at'); await look('off one person'); await tap('Show dark'); await look('off dark');
    close();
  };
  const all = { owner: () => Promise.all([0, 1, 1.3, 1.6, 2].map(owner)), offline: () => Promise.all([0, 1, 1.3, 1.6, 2].map(offline)), joining: () => Promise.all([0, 1, 1.3, 1.6, 2].map(joining)), notifications: () => Promise.all([0, 1, 1.3, 1.6, 2].map(notifications)), medicines: () => Promise.all([0, 1, 1.3, 1.6, 2].map(medicines)), glucose: () => glucose(), person: () => Promise.all([0, 1, 1.3, 1.6, 2].map(person)), caregivers: () => Promise.all([0, 1, 1.3, 1.6, 2].map(caregivers)), charts: () => charts(), settings: () => Promise.all([settings(1), settings(2)]), tryout: () => tryout(), homes: () => homes('d'), simple: () => simple('s'), screens: () => Promise.all([screens(), screens(), screens(), screens()]) };
  const wrong = parts?.filter(p => !all[p]); if (wrong?.length) throw new Error(`no part ${wrong}: ${Object.keys(all)}`);
  await Promise.all((parts ?? Object.keys(all)).map(async p => { const t = Date.now(); await all[p](); console.log(`TIME ${p}: ${((Date.now() - t) / 1000).toFixed(1)} s`); }));
  const idle = parts ? [] : acts.filter(a => !used.has(a)); if (idle.length) bad.push(`actions no button uses: ${idle}`);
  // Screens that open from outside the app (a link, an alarm, a changed text) are reached from the list only.
  console.log('Opened only from the list:', ids.filter(i => !linked.has(i)).join(', '));
  console.log(bad.length ? [...new Set(bad)].join('\n') : `${parts ? `${parts.join(', ')}:` : `${ids.length} screens`} OK`);
  process.exitCode = bad.length ? 1 : 0;
} finally { chrome.kill(); await new Promise(r => setTimeout(r, 300)); rmSync(dir, { recursive: true, force: true, maxRetries: 5 }); }
