// The form and event behavior used by the page modules in the Node test runner.
import { CampusApp } from '../../frontend/static/app.js';
import { el } from '../../frontend/static/core.js';

class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.nodeType = 1;
    this.attributes = new Map();
    this.dataset = {};
    this.children = [];
    this.events = new Map();
    this.disabled = false;
    this.checked = false;
    this.files = [];
  }

  setAttribute(name, value) { this.attributes.set(name.toLowerCase(), String(value)); }
  removeAttribute(name) { this.attributes.delete(name.toLowerCase()); }
  getAttribute(name) {
    if (name.startsWith('data-')) {
      const key = name.slice(5).replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
      if (Object.hasOwn(this.dataset, key)) return String(this.dataset[key]);
    }
    return this.attributes.get(name.toLowerCase()) ?? null;
  }

  get id() { return this.getAttribute('id') || ''; }
  set id(value) { this.setAttribute('id', value); }
  get className() { return this.getAttribute('class') || ''; }
  set className(value) { this.setAttribute('class', value); }
  get classList() {
    const classes = new Set(this.className.split(/\s+/).filter(Boolean));
    const toggle = (name, enabled = !classes.has(name)) => {
      if (enabled) classes.add(name);
      else classes.delete(name);
      this.className = [...classes].join(' ');
      return enabled;
    };
    return { contains: name => classes.has(name), toggle, add: name => toggle(name, true),
      remove: name => toggle(name, false) };
  }
  get type() { return this.getAttribute('type') || ''; }
  set type(value) { this.setAttribute('type', value); }
  get value() {
    if (this.tagName === 'SELECT' && !this.children.some(option => option.value === this.storedValue)) return '';
    return this.storedValue ?? (this.tagName === 'TEXTAREA' ? this.textContent : '');
  }
  set value(value) { this.storedValue = String(value); }
  get isConnected() { return this.isRoot || Boolean(this.parentNode?.isConnected); }
  get textContent() { return this.children.map(child => child.textContent).join(''); }
  set textContent(value) { this.replaceChildren({ nodeType: 3, textContent: String(value) }); }
  get elements() { return { namedItem: name => this.querySelector(`[name="${name}"]`) }; }

  addEventListener(name, handler, { once = false } = {}) {
    if (!this.events.has(name)) this.events.set(name, []);
    this.events.get(name).push({ handler, once });
  }
  async emit(name) {
    const event = { target: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
    const listeners = this.events.get(name) || [];
    if (name === 'click' && this.disabled) return event;
    for (const entry of [...listeners]) {
      if (entry.once) listeners.splice(listeners.indexOf(entry), 1);
      await entry.handler(event);
    }
    return event;
  }
  requestSubmit() { return this.emit('submit'); }

  append(...children) {
    for (const child of children) child.parentNode = this;
    this.children.push(...children);
  }
  prepend(...children) {
    for (const child of children) child.parentNode = this;
    this.children.unshift(...children);
  }
  contains(target) {
    for (let node = target; node; node = node.parentNode) if (node === this) return true;
    return false;
  }
  replaceChildren(...children) {
    for (const child of this.children) {
      if (document.activeElement === child || child.contains?.(document.activeElement)) {
        document.activeElement = document.body;
      }
      child.parentNode = null;
    }
    this.children = [];
    this.append(...children);
  }
  remove() {
    if (this.contains(document.activeElement)) document.activeElement = document.body;
    if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(child => child !== this);
    this.parentNode = null;
  }

  matches(selector) {
    return selector.split(',').some(part => {
      const rule = part.trim();
      if (rule === ':disabled') return this.disabled;
      for (const [, negative] of rule.matchAll(/:not\(([^()]+)\)/g)) if (this.matches(negative)) return false;
      const positive = rule.replace(/:not\([^()]+\)/g, '');
      if (positive.startsWith('#')) return this.id === positive.slice(1);
      if (positive.startsWith('.')) return this.classList.contains(positive.slice(1));
      const match = positive.match(/^([a-z][a-z0-9]*)?(?:\[([\w-]+)(?:="([^"]*)")?\])?$/i);
      if (!match || (match[1] && this.tagName !== match[1].toUpperCase())) return false;
      if (!match[2]) return true;
      const value = this.getAttribute(match[2]);
      return match[3] === undefined ? value !== null : value === match[3];
    });
  }
  querySelectorAll(selector) {
    return this.children.flatMap(child => child.nodeType === 1 ?
      [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)] : []);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  focus() { document.activeElement = this; }
  scrollIntoView(options) { this.scrollOptions = options; }

  showModal() { this.open = true; this.setAttribute('open', ''); }
  close() {
    if (!this.open) return;
    this.open = false;
    this.removeAttribute('open');
    queueMicrotask(() => this.emit('close'));
  }
}

export function installDOM(context, hash = '') {
  const document = new Element('document');
  document.body = new Element('body');
  document.body.isRoot = true;
  document.activeElement = document.body;
  document.createElement = tag => new Element(tag);
  document.createElementNS = (_namespace, tag) => new Element(tag);
  document.createTextNode = text => ({ nodeType: 3, textContent: text });
  document.append(document.body);
  document.getElementById = id => document.querySelector(`#${id}`);

  const window = new Element('window');
  const intervals = new Map();
  let nextInterval = 0;
  window.setInterval = callback => { intervals.set(++nextInterval, callback); return nextInterval; };
  window.clearInterval = id => intervals.delete(id);
  const location = {
    get hash() { return hash; },
    set hash(value) { hash = value && !value.startsWith('#') ? `#${value}` : value; },
  };
  const history = { replaceState(_state, _title, value) { location.hash = value; } };
  class PageFormData {
    constructor(form) {
      this.controls = form.querySelectorAll('input, select, textarea')
        .filter(control => !control.disabled && (control.type !== 'checkbox' || control.checked));
    }
    get(name) { return this.getAll(name)[0] ?? null; }
    getAll(name) {
      return this.controls.filter(control => control.getAttribute('name') === name).map(control => control.value);
    }
  }
  const globals = { document, window, location, history, FormData: PageFormData };
  const originalGlobals = Object.keys(globals).map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)]);
  context.after(() => {
    for (const [name, descriptor] of originalGlobals) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor);
      else delete globalThis[name];
    }
  });
  Object.assign(globalThis, globals);
  return { document, window, location, intervals };
}

export const fieldControl = (root, name) => root.querySelector(`[name="${name}"]`);
export const findButton = (root, label) => root.querySelectorAll('button').find(button => button.textContent === label);
export const flushEvents = () => new Promise(resolve => setImmediate(resolve));

export const student = { user_id: 12, school_id: 'u7012486', user_name: 'Example Student', role: 'STUDENT' };
export const administrator = { user_id: 31, school_id: 'campus-admin', user_name: 'Example Admin', role: 'ADMIN' };
export const catalog = {
  departments: [{ id: 7, name: 'Physics' }],
  programmes: [],
  resource_types: ['STUDY_ROOM', 'SPECIALIST_EQUIPMENT'],
};

export function mountCampus(context, { hash = '#resources', user = null } = {}) {
  const dom = installDOM(context, hash);
  const skipLink = el('a', { class: 'skip-link', href: '#main-content' }, 'Skip to main content');
  const root = el('div', { id: 'app' });
  dom.document.body.append(skipLink, root);
  const app = new CampusApp();
  app.user = user;
  app.catalog = catalog;
  const toasts = [];
  app.toast = (message, type = 'success') => toasts.push({ message, type });
  return { ...dom, app, root, skipLink, toasts };
}
