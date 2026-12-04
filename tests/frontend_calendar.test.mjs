// Run with: node --test tests/frontend_calendar.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import {CampusApp, calendarSlotState, updateCalendarSlot} from '../frontend/static/app.js';

const utc = value => Date.parse(`2026-12-03T${value}Z`) / 1000;

test('14:12 on today leaves 14:15 available while the 14:00 slot has started', () => {
  assert.deepEqual(calendarSlotState(utc('14:15:00'), null, true, utc('14:12:00')), {
    colour:'free', past:false, disabled:false, label:'Available',
  });
  const started = calendarSlotState(utc('14:00:00'), null, true, utc('14:12:00'));
  assert.equal(started.colour, 'past');
  assert.equal(started.disabled, true);
  assert.equal(calendarSlotState(utc('14:15:00'), null, true, utc('14:15:00')).disabled, true);
});

test('available slots are independent of whether they fall today or another day', () => {
  const now = utc('14:12:00');
  assert.deepEqual(calendarSlotState(utc('14:15:00'), null, true, now), calendarSlotState(utc('14:15:00') + 86400, null, true, now));
  assert.equal(calendarSlotState(utc('14:15:00') - 86400, null, true, now).colour, 'past');
});

test('event colours remain inspectable and ineligible resources cannot be selected', () => {
  for (const colour of ['reserved', 'occupied', 'unavailable']) {
    const state = calendarSlotState(utc('14:15:00'), {colour, status:'CONFIRMED'}, false, utc('14:12:00'));
    assert.equal(state.colour, colour);
    assert.equal(state.disabled, false, 'Occupied slots remain accessible to inspect event information.');
  }
  assert.equal(calendarSlotState(utc('14:15:00'), {colour:'unknown', status:'PENDING'}, true, utc('14:12:00')).colour, 'unavailable');
  assert.deepEqual(calendarSlotState(utc('14:15:00'), null, false, utc('14:12:00')), {
    colour:'blocked', past:false, disabled:true, label:'Not eligible',
  });
});

test('clock update changes an existing button and its accessible label at the boundary', () => {
  const attributes = {};
  const children = ['persistent child'];
  const slotButton = {children, setAttribute(key,value) { attributes[key]=value; }};
  updateCalendarSlot(slotButton, utc('14:15:00'), null, true, utc('14:14:59'));
  assert.equal(slotButton.className, 'slot free');
  assert.equal(slotButton.disabled, false);
  assert.match(attributes['aria-label'], /14:15 UTC: Available$/);
  updateCalendarSlot(slotButton, utc('14:15:00'), null, true, utc('14:15:00'));
  assert.equal(slotButton.className, 'slot past');
  assert.equal(slotButton.disabled, true);
  assert.match(attributes['aria-label'], /Past or already started$/);
  assert.equal(slotButton.title, attributes['aria-label']);
  assert.equal(slotButton.children, children, 'The clock update must not replace DOM children or reopen a dialog.');
});

test('calendar accessible names include the same visible booking or occupancy labels', () => {
  for (const [event, visible] of [
    [null, '+ Book'],
    [{colour:'reserved',status:'CONFIRMED'}, 'Reserved'],
    [{colour:'occupied',status:'CHECKED_IN'}, 'In use'],
    [{colour:'unavailable',status:'PENDING'}, 'Pending'],
    [{colour:'reserved',status:'CONFIRMED',owned:true}, 'Your booking'],
  ]) {
    const attributes = {};
    const slot = {setAttribute(name, value) { attributes[name] = value; }};
    updateCalendarSlot(slot, utc('14:15:00'), event, true, utc('14:12:00'));
    assert.ok(attributes['aria-label'].startsWith(`${visible} — `));
    assert.match(attributes['aria-label'], /14:15 UTC:/);
  }
});

test('mandatory password change enters account shell without requesting protected catalogue', async () => {
  const calls = [];
  const app = {
    user:{user_id:12,must_change_password:true}, generation:0,
    api:{get:async path=>{calls.push(path);throw new Error('Protected API should not be fetched.');}},
    buildShell(){calls.push('shell');}, async renderRoute(){calls.push('route');},
  };
  await CampusApp.prototype.enter.call(app);
  assert.deepEqual(calls, ['shell','route']);
  assert.deepEqual(app.catalog, {departments:[],programmes:[],resource_types:[]});
});

test('normal account still loads the catalogue before rendering', async () => {
  const catalogue = {departments:[{id:3}], programmes:[], resource_types:['STUDY_ROOM']};
  const calls = [];
  const app = {
    user:{user_id:12,must_change_password:false}, generation:0,
    api:{get:async path=>{calls.push(path);return catalogue;}},
    buildShell(){calls.push('shell');}, async renderRoute(){calls.push('route');},
  };
  await CampusApp.prototype.enter.call(app);
  assert.deepEqual(calls, ['/api/catalog','shell','route']);
  assert.equal(app.catalog, catalogue);
});

test('mandatory password change cannot navigate away from account', () => {
  const previous = globalThis.location;
  globalThis.location = {hash:'#resources'};
  try {
    const app = {user:{must_change_password:true},refresh(){this.refreshed=true;}};
    CampusApp.prototype.navigate.call(app, 'bookings');
    assert.equal(globalThis.location.hash, 'account');
    globalThis.location.hash='#account';
    CampusApp.prototype.navigate.call(app, 'resources');
    assert.equal(app.refreshed, true);
  } finally {
    if(previous===undefined)delete globalThis.location;else globalThis.location=previous;
  }
});

test('password change resets local session without calling logout against an invalidated session', () => {
  const previous = globalThis.document;
  let closed=0,reset=0;
  globalThis.document = {querySelectorAll:()=>[{close(){closed++;}}]};
  try {
    const app = {
      user:{user_id:12},resourceState:{selected:{resource_id:1}},
      api:{resetSession(){reset++;},write(){assert.fail('No network logout should be sent.');}},
      showLogin(message){this.message=message;},
    };
    CampusApp.prototype.passwordChanged.call(app);
    assert.equal(reset,1);assert.equal(closed,1);
    assert.equal(app.user,null);assert.equal(app.resourceState.selected,null);
    assert.match(app.message,/Password changed.*sign in again/i);
  } finally {
    if(previous===undefined)delete globalThis.document;else globalThis.document=previous;
  }
});
