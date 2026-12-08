// Narrow-scope DOM structure regression testing; this does not replace browser testing, screen reader testing, or full WCAG acceptance testing.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { runInNewContext } from 'node:vm';
import { el, field, input, button } from '../frontend/static/core.js';

const elements = [];

// Mock only the DOM interfaces that the helper functions depend on; use assertions to verify the tag relationships and attribute values ​​of the nodes actually generated.
class Element {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.nodeType = 1; this.attributes = {}; this.children = []; this.dataset = {}; elements.push(this); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  set id(value) { this.setAttribute('id', value); }
  get id() { return this.getAttribute('id') || ''; }
  set className(value) { this.setAttribute('class', value); }
  get className() { return this.getAttribute('class') || ''; }
  addEventListener() {}
  append(...nodes) { this.children.push(...nodes); }
  matches(selector) {
    return selector.split(',').some(part => {
      const trimmed = part.trim();
      if (trimmed.startsWith('input:not(')) return this.tagName === 'INPUT' && this.getAttribute('type') !== 'hidden';
      return this.tagName === trimmed.toUpperCase();
    });
  }
  querySelector(selector) {
    for (const child of this.children) {
      if (child.nodeType !== 1) continue;
      if (child.matches(selector)) return child;
      const nested = child.querySelector(selector);
      if (nested) return nested;
    }
    return null;
  }
}

globalThis.document = {
  createElement: (tag) => new Element(tag),
  createTextNode: (text) => ({ nodeType: 3, textContent: text }),
  getElementById: (id) => elements.find((node) => node.id === id) || null,
};

test('Labels can be explicitly associated with a unique control ID using the `for` attribute.', () => {
  const first = input('reason');
  const second = input('reason');
  const firstGroup = field('Booking reason', first);
  const secondGroup = field('Booking reason', second);
  assert.equal(firstGroup.tagName, 'DIV');
  assert.equal(firstGroup.children[0].tagName, 'LABEL');
  assert.equal(firstGroup.children[0].getAttribute('for'), first.id);
  assert.equal(secondGroup.children[0].getAttribute('for'), second.id);
  assert.ok(first.id);
  assert.notEqual(first.id, second.id);
});

test('The password group label does not include a `div` or an additional button for displaying the password.', () => {
  const password = input('password', '', 'password');
  const toggle = button('Show password', () => {});
  const group = field('Password', el('div', { class: 'password-wrap' }, password, toggle));
  const label = group.children[0];
  assert.equal(label.getAttribute('for'), password.id);
  assert.equal(label.querySelector('div, button, input'), null);
  assert.equal(group.children[1].children[1], toggle);
  assert.equal(toggle.getAttribute('type'), 'button');
});

test('ID already reserved; hidden controls cannot serve as label targets for fields.', () => {
  const named = input('email', '', 'email', { id: 'account-email' });
  assert.equal(field('Email', named).children[0].getAttribute('for'), 'account-email');
  assert.throws(() => field('Internal data', input('token', '', 'hidden')), /labelable control/);
});

test('ARIA boolean states accept valid strings; do not conflate them with HTML boolean attributes.', () => {
  const node = el('button', { 'aria-expanded': false, 'aria-hidden': true, disabled: false });
  assert.equal(node.getAttribute('aria-expanded'), 'false');
  assert.equal(node.getAttribute('aria-hidden'), 'true');
  assert.equal(node.getAttribute('disabled'), null);
  const hidden = el('section', { hidden: true });
  assert.equal(hidden.hidden, true);
});

test('Business strings generate only text nodes; they do not produce nested interactive content or scripts.', () => {
  const malicious = '<button onclick="alert(1)">unexpected</button>';
  const element = el('p', {}, malicious);
  assert.equal(element.children.length, 1);
  assert.equal(element.children[0].nodeType, 3);
  assert.equal(element.children[0].textContent, malicious);
  assert.throws(() => el('div', { innerHTML: malicious }), /Unsafe/);
});

test('Page entry declaration: English language, UTF-8 encoding, title, and scalable viewport', async () => {
  const html = await readFile(new URL('../frontend/index.html', import.meta.url), 'utf8');
  assert.match(html, /^<!doctype html>/i);
  assert.match(html, /<html\s+lang="en">/i);
  assert.match(html, /<meta\s+charset="utf-8">/i);
  assert.equal((html.match(/<title>/gi) || []).length, 1);
  assert.match(html, /name="viewport"[^>]*width=device-width/);
  assert.doesNotMatch(html, /user-scalable\s*=\s*no|maximum-scale\s*=\s*1/);
  assert.doesNotMatch(html, /\son\w+\s*=|\sstyle\s*=/i);
});

test('The student ID pattern conforms to the HTML `v` (validation) pattern; it allows for alphanumeric characters and hyphens, while rejecting invalid characters.', async () => {
  const admin = await readFile(new URL('../frontend/static/admin.js', import.meta.url), 'utf8');
  // Extract string literals from the source code; do not copy regular expressions, so as to avoid missing any future form modifications.
  const literal = admin.match(/\bpattern:\s*('(?:\\.|[^'\\])*')/)?.[1];
  assert.ok(literal, 'The username input must keep its explicit pattern.');
  const pattern = runInNewContext(literal, Object.create(null), {timeout: 100});
  const expression = new RegExp(`^(?:${pattern})$`, 'v');
  for (const identifier of ['u5839963', 'student-cs', 'a.b_c-7', 'a'.repeat(150)]) {
    assert.equal(expression.test(identifier), true, identifier);
  }
  for (const identifier of ['', '-student', 'student name', 'student@example.test', 'a/b', 'a'.repeat(151)]) {
    assert.equal(expression.test(identifier), false, identifier);
  }
});
