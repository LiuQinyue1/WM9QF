// Browser-based audits use purely synthetic API data; all requests are intercepted, with no connections to actual databases or external networks.
// To run: node tests/frontend_browser_audit.mjs
// Use the PLAYWRIGHT_MODULE environment variable for non-standard dependency locations, and CAMPUS_BROWSER_EXECUTABLE to specify a browser executable.
// The DOM checks performed by this script are not equivalent to the Nu HTML Checker or a full WCAG compliance certification.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {existsSync} from 'node:fs';
import {dirname, join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const project = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const output = resolve(process.env.CAMPUS_AUDIT_OUTPUT || join(project, '..', 'work', 'frontend-audit-browser'));
const require = createRequire(import.meta.url);
let playwright;
try { playwright = require(process.env.PLAYWRIGHT_MODULE || 'playwright'); }
catch (error) {
  console.error('Playwright is unavailable. Install the development dependency or set PLAYWRIGHT_MODULE to its package directory.');
  process.exitCode = 1;
  throw error;
}
await mkdir(output, {recursive: true});
const result = {status: 'starting', scope: 'Synthetic API fixtures; real browser rendering and keyboard checks', checks: [], snapshots: [], errors: [], limitations: ['Not a Nu HTML/CSS validation result.', 'Not a complete WCAG 2.2 audit or assistive-technology certification.']};
const report = () => writeFile(join(output, 'browser-audit.json'), JSON.stringify(result, null, 2) + '\n');
const resource = {resource_id: 1, resource_code: 'STUDY-01', resource_name: 'Example Study Room', type_code: 'STUDY_ROOM', capacity: 8, location: 'Example building', resource_status: 'ACTIVE', eligible: true, can_book: true, department_id: null, version: 1};
const programme = {programme_id: 1, programme_code: 'CS-BSC', programme_name: 'Computer Science BSc', department_id: 1, is_active: true};
const student = {user_id: 1, school_id: 'u1000001', user_name: 'Example Student', email_address: 'example@example.test', role: 'STUDENT', department_id: 1, programme_id: 1, programme_name: programme.programme_name, is_active: true, must_change_password: false, version: 1};
const admin = {...student, user_id: 2, school_id: 'example-admin', user_name: 'Example Administrator', role: 'ADMIN'};
const now = Math.floor(Date.now() / 1000);
const tomorrow = Math.floor(Date.now() / 86400000) * 86400 + 86400 + 10 * 3600;
const booking = {booking_id: 1, resource_id: 1, resource_name: resource.resource_name, type_code: resource.type_code, user_id: 1, course_id: 1, start_at: tomorrow, end_at: tomorrow + 3600, booking_status: 'CONFIRMED', booking_reason: 'Example group preparation', checkout_available_at: tomorrow + 1800, time_editable: true, is_special: false, is_takeover: false, actions: ['edit', 'cancel'], version: 1};
const course = {course_id: 1, course_code: 'CS118', course_name: 'Programming for Computer Scientists', programme_ids: [1], programme_names: [programme.programme_name], is_active: true, version: 1};
const catalog = {departments: [{id: 1, code: 'CS', name: 'Computer Science'}], programmes: [programme], roles: ['STUDENT', 'TEACHER', 'OTHER', 'ADMIN'], resource_types: ['STUDY_ROOM', 'COMPUTER_LAB', 'GROUP_WORK', 'CLASSROOM', 'ACADEMIC_SUPPORT', 'SPECIALIST_EQUIPMENT']};
let browser;
try {
  const edge = process.env.CAMPUS_BROWSER_EXECUTABLE || (process.platform === 'win32' ? 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe' : null);
  browser = await playwright.chromium.launch({headless: true, ...(edge && existsSync(edge) ? {executablePath: edge} : {})});
} catch (error) {
  result.status = 'blocked-before-browser-tests';
  result.errors.push({stage: 'browser-launch', message: error.message});
  await report();
  console.error('Browser launch failed. No browser, screenshot, keyboard, or rendered-DOM checks passed. See browser-audit.json.');
  process.exitCode = 1;
}

async function contextFor(user, width = 1440) {
  const context = await browser.newContext({viewport: {width, height: 1000}, locale: 'en-GB', timezoneId: 'UTC'});
  const state = {user: user ? {...user} : null, writes: [], unexpected: []};
  await context.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== 'http://campus.test') { state.unexpected.push(url.origin); return route.abort(); }
    const path = url.pathname;
    if (path === '/' || /^\/assets\/(app\.js|core\.js|bookings\.js|admin\.js|styles\.css)$/.test(path)) {
      const file = path === '/' ? join(project, 'frontend', 'index.html') : join(project, 'frontend', 'static', path.split('/').at(-1));
      return route.fulfill({status: 200, contentType: path === '/' ? 'text/html; charset=utf-8' : path.endsWith('.css') ? 'text/css; charset=utf-8' : 'text/javascript; charset=utf-8', body: await readFile(file)});
    }
    const reply = (data, status = 200) => route.fulfill({status, contentType: 'application/json', body: JSON.stringify(status < 400 ? {data} : {error: data})});
    const list = items => reply({items, next_offset: null});
    if (path === '/api/auth/csrf') return reply({csrf_token: 'synthetic-test-token'});
    if (path === '/api/auth/me') return state.user ? reply({user: state.user, csrf_token: 'synthetic-test-token'}) : reply({code: 'AUTH_REQUIRED', message: 'Sign in to continue.'}, 401);
    if (request.method() !== 'GET') {
      // Only the path and number of attempts are recorded; password entries are not included in the acceptance report.
      state.writes.push(path);
      if (path === '/api/auth/change-password') { state.user = null; return reply({password_changed: true, reauthenticate: true}); }
      if (path === '/api/auth/logout') { state.user = null; return reply({logged_out: true}); }
      if (path === '/api/auth/login') { state.user = {...student}; return reply({user: state.user, csrf_token: 'synthetic-test-token'}); }
      return reply(booking);
    }
    if (path === '/api/catalog') return reply(catalog);
    if (path === '/api/resources') return list([resource]);
    if (path === '/api/resources/1') return reply(resource);
    if (path === '/api/calendar') return reply({resource, events: [], takeover_offers: [], occupied_now: false});
    if (path === '/api/courses') return list([course]);
    if (path === '/api/users') return list([student, admin]);
    if (path === '/api/bookings') return list([{...booking, ...(url.searchParams.get('history') === '1' ? {booking_status: 'COMPLETED', actions: []} : {})}]);
    if (path === '/api/bookings/1') return reply(booking);
    if (path === '/api/notifications') return list([{notification_id: 1, kind: 'BOOKING', message: 'Example booking update', created_at: now, read_at: null, version: 1}]);
    if (path === '/api/no-shows') return list([{no_show_id: 1, booking_id: 1, user_id: 1, occurred_at: now - 86400, revoked_at: null}]);
    if (path === '/api/approvals') return list([{...booking, booking_status: 'PENDING', is_special: true, evidence_text: 'Example evidence explanation'}]);
    if (path === '/api/audit') return list([{audit_id: 1, actor_id: 2, action: 'user.create', entity: 'user', entity_id: '1', created_at: now, metadata: {example: true}}]);
    if (path === '/api/analytics') return reply({summary: {total_users: 2, total_resources: 1, total_bookings: 1, completed: 0, cancelled: 0, no_shows: 1}, metrics: {booking_count: 'Number of bookings'}, by_hour: [{hour: 10, booking_count: 1}], by_day: [{date: new Date().toISOString().slice(0, 10), booking_count: 1}], by_resource: [{...resource, booking_count: 1}]});
    state.unexpected.push(path);
    return reply({code: 'UNEXPECTED_TEST_ENDPOINT', message: path}, 404);
  });
  const page = await context.newPage();
  page.on('pageerror', error => result.errors.push({stage: 'pageerror', message: error.message}));
  return {context, page, state};
}

async function ready(page) {
  await page.waitForFunction(() => document.querySelector('main h1') &&
    !document.querySelector('main .loading, main [aria-busy="true"]') &&
    ![...document.querySelectorAll('main [role="status"]')].some(node => /^(Loading|Finding|Opening)/.test(node.textContent.trim())));
}

async function inspect(page, name) {
  await ready(page);
  const findings = await page.evaluate(() => {
    const failures = [], warnings = [];
    const ids = new Set();
    const visible = node => Boolean(node.getClientRects().length) && getComputedStyle(node).visibility !== 'hidden';
    for (const node of document.querySelectorAll('[id]')) { if (ids.has(node.id)) failures.push(`Duplicate id: ${node.id}`); ids.add(node.id); }
    for (const node of document.querySelectorAll('[aria-labelledby], [aria-describedby], [aria-controls]')) {
      for (const attr of ['aria-labelledby', 'aria-describedby', 'aria-controls']) {
        for (const id of (node.getAttribute(attr) || '').split(/\s+/).filter(Boolean)) if (!document.getElementById(id)) failures.push(`Broken ${attr}: ${id}`);
      }
    }
    for (const label of document.querySelectorAll('label[for]')) {
      const control = document.getElementById(label.htmlFor);
      if (!control || !control.matches('input:not([type=hidden]),select,textarea,button,meter,progress,output')) failures.push(`Invalid label target: ${label.htmlFor}`);
    }
    const accessibleName = node => node.getAttribute('aria-label') || (node.getAttribute('aria-labelledby') || '').split(/\s+/).map(id => document.getElementById(id)?.textContent || '').join(' ').trim();
    for (const node of document.querySelectorAll('input:not([type=hidden]):not([type=submit]),select,textarea')) {
      if (visible(node) && !(accessibleName(node) || node.labels?.length)) failures.push(`Unnamed field: ${node.name || node.outerHTML.slice(0, 90)}`);
      const pattern = node.getAttribute('pattern');
      if (pattern) { try { new RegExp(pattern, 'v'); } catch { failures.push(`Invalid HTML pattern: ${node.name}`); } }
    }
    for (const node of document.querySelectorAll('button,a[href]')) if (visible(node) && !(accessibleName(node) || node.textContent.trim() || node.querySelector('img[alt]')?.getAttribute('alt'))) failures.push(`Unnamed ${node.tagName}`);
    const bad = 'form form,button button,button a,button input,button select,button textarea,a a,a button,label label,p div,p section,p form,p ul,p ol';
    for (const node of document.querySelectorAll(bad)) failures.push(`Invalid nesting near ${node.tagName}`);
    for (const table of document.querySelectorAll('table')) if (!(table.querySelector('caption') || accessibleName(table))) failures.push('Table without a name');
    if (!document.documentElement.lang) failures.push('Missing document language');
    if (!document.title) failures.push('Missing page title');
    if (document.querySelectorAll('main').length !== 1) failures.push('Expected one main landmark');
    if (document.documentElement.scrollWidth > window.innerWidth + 2) failures.push('Page overflows viewport horizontally');
    let heading = 0;
    for (const node of document.querySelectorAll('h1,h2,h3,h4,h5,h6')) if (visible(node)) { const level = Number(node.tagName[1]); if (heading && level > heading + 1) warnings.push(`Heading level jumps h${heading} to h${level}`); heading = level; }
    return {failures, warnings, title: document.title, viewport: {width: innerWidth, height: innerHeight}};
  });
  result.checks.push({name, ...findings});
  await writeFile(join(output, `${name}.html`), await page.content());
  result.snapshots.push(`${name}.html`);
  assert.deepEqual(findings.failures, [], `${name}: ${findings.failures.join('; ')}`);
}

async function routeTo(page, route) {
  await page.goto(`http://campus.test/#${route}`);
  await ready(page);
}

async function modalCheck(page, triggerName, name) {
  const trigger = page.getByRole('button', {name: triggerName, exact: true}).first();
  await trigger.click();
  await page.locator('dialog[open]').waitFor();
  await inspect(page, name);
  assert.equal(await page.evaluate(() => Boolean(document.activeElement.closest('dialog'))), true, 'Initial focus belongs inside dialog');
  for (let index = 0; index < 18; index++) {
    await page.keyboard.press(index % 2 ? 'Shift+Tab' : 'Tab');
    assert.equal(await page.evaluate(() => Boolean(document.activeElement.closest('dialog'))), true, 'Tab focus remains inside modal');
  }
  await page.keyboard.press('Escape');
  await page.locator('dialog[open]').waitFor({state: 'detached'});
  assert.equal(await trigger.evaluate(node => node === document.activeElement), true, 'Closing restores trigger focus');
}

if (browser) {
  try {
    const login = await contextFor(null);
    await login.page.goto('http://campus.test/');
    await inspect(login.page, 'login-desktop');
    await login.page.screenshot({path: join(output, 'login-desktop.png'), fullPage: true});
    await login.context.close();
    const regular = await contextFor(student);
    for (const route of ['resources', 'bookings', 'history', 'notifications', 'account']) { await routeTo(regular.page, route); await inspect(regular.page, `student-${route}`); }
    await regular.page.screenshot({path: join(output, 'account-desktop.png'), fullPage: true});
    await modalCheck(regular.page, 'Change password', 'password-modal');
    await regular.page.setViewportSize({width: 390, height: 844});
    await inspect(regular.page, 'account-mobile');
    await regular.page.getByRole('button', {name: 'Change password', exact: true}).click();
    await regular.page.locator('dialog[open]').waitFor();
    await inspect(regular.page, 'password-modal-mobile');
    await regular.page.screenshot({path: join(output, 'password-modal-mobile.png'), fullPage: true});
    await regular.page.locator('[name=current_password]').fill('Synthetic previous phrase');
    await regular.page.locator('[name=new_password]').fill('short');
    await regular.page.locator('[name=confirm_password]').fill('short');
    await regular.page.getByRole('dialog').getByRole('button', {name: 'Change password', exact: true}).click();
    assert.equal(regular.state.writes.length, 0, 'Invalid password never submitted');
    await regular.page.locator('[name=new_password][aria-invalid=true]').waitFor();
    await regular.page.locator('[name=new_password]').fill('Synthetic next phrase 27');
    await regular.page.locator('[name=confirm_password]').fill('Synthetic next phrase 27');
    await regular.page.getByRole('dialog').getByRole('button', {name: 'Change password', exact: true}).click();
    await regular.page.locator('.login-form').waitFor();
    assert.deepEqual(regular.state.writes, ['/api/auth/change-password']);
    assert.deepEqual(regular.state.unexpected, []);
    await regular.context.close();
    const forced = await contextFor({...student, must_change_password: true}, 390);
    await routeTo(forced.page, 'resources');
    await inspect(forced.page, 'forced-password-mobile');
    assert.equal(await forced.page.locator('form[aria-label="Change password"]').count(), 1);
    assert.equal(await forced.page.locator('dialog').count(), 0);
    await forced.context.close();
    const manager = await contextFor(admin);
    for (const route of ['approvals', 'users', 'manage-resources', 'courses', 'analytics', 'no-shows', 'audit']) {
      await routeTo(manager.page, route);
      await inspect(manager.page, `admin-${route}`);
      const trigger = {approvals: 'Review request', users: 'Create account', 'manage-resources': 'Create resource', courses: 'Create course', 'no-shows': 'Revoke'}[route];
      if (trigger) await modalCheck(manager.page, trigger, `dialog-${route}`);
    }
    assert.deepEqual(manager.state.unexpected, []);
    await manager.context.close();
    assert.deepEqual(result.errors, []);
    result.status = 'passed-scoped-browser-checks';
  } catch (error) {
    result.status = 'failed';
    result.errors.push({stage: 'checks', message: error.message});
    process.exitCode = 1;
  } finally {
    await browser.close();
    await report();
    console.log(`${result.status}: ${result.checks.length} rendered page/dialog inspections. Report: ${join(output, 'browser-audit.json')}`);
  }
}
