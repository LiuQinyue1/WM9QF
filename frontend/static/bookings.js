// Appointments, notifications, and profile pages. All dates are consistently displayed and submitted in UTC.
import {el, button, field, input, select, badge, formatDate, formatTime, formatDateTime, label} from './core.js';

const utcDay = seconds => new Date(seconds * 1000).toISOString().slice(0, 10);
const utcClock = seconds => new Date(seconds * 1000).toISOString().slice(11, 16);
const nowSeconds = () => Math.floor(Date.now() / 1000);
const textarea = (name, value = '', maximum = 1000) => el('textarea', {name, rows: 4, maxLength: maximum}, value);
const detail = (name, value) => el('div', {}, el('dt', {}, name), el('dd', {}, value ?? '—'));
const safeAction = (app, work) => async () => {
  try { await work(); } catch (error) { app.toast(error.message, 'error'); }
};
// Capture the account and page generation/version at the start of a read operation; discard old responses following page navigation, exit, or re-login.
const currentView = app => {
  const userId = app.user?.user_id;
  const generation = app.generation;
  return () => userId != null && app.user?.user_id === userId && app.generation === generation;
};

function safeLink(value, text) {
  try {
    const target = new URL(value);
    if (!['http:', 'https:'].includes(target.protocol)) return el('span', {}, value);
    return el('a', {href: target.href, target: '_blank', rel: 'noopener noreferrer'}, text || value);
  } catch { return el('span', {}, value); }
}

// Generic Paginator: Verify that the page still exists when a request completes, preventing an outdated response from overwriting the current page after a page change.
function paged(app, root, list, endpoint, params, renderItem, emptyMessage) {
  let offset = 0;
  let count = 0;
  let busy = false;
  const state = el('p', {class: 'muted', role: 'status'}, 'Loading…');
  const more = button('Load more', () => load(), 'btn');
  more.hidden = true;
  root.append(state, more);
  async function load() {
    if (busy || offset === null) return;
    busy = true;
    more.disabled = true;
    state.textContent = 'Loading…';
    try {
      const data = await app.api.get(endpoint, {...params, limit: 20, offset});
      if (!root.isConnected) return;
      for (const item of data.items) list.append(renderItem(item));
      count += data.items.length;
      offset = data.next_offset;
      state.textContent = count ? `${count} record${count === 1 ? '' : 's'} shown` : emptyMessage;
      state.className = count ? 'muted' : 'empty';
      more.textContent = 'Load more';
      more.hidden = offset === null;
    } catch (error) {
      if (!root.isConnected) return;
      state.textContent = error.message;
      state.className = 'notice notice-error';
      more.textContent = 'Try again';
      more.hidden = false;
    } finally { busy = false; more.disabled = false; }
  }
  load();
}

function defaultPeriod() {
  const date = new Date();
  date.setUTCSeconds(0, 0);
  date.setUTCMinutes(Math.ceil((date.getUTCMinutes() + 1) / 15) * 15);
  if (date.getUTCHours() < 9) date.setUTCHours(9, 0, 0, 0);
  if (date.getUTCHours() >= 21) { date.setUTCDate(date.getUTCDate() + 1); date.setUTCHours(9, 0, 0, 0); }
  const start = Math.floor(date.getTime() / 1000);
  const close = Date.parse(`${utcDay(start)}T21:00:00Z`) / 1000;
  return {start_at: start, end_at: Math.min(start + 3600, close)};
}

async function readBase64(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = '';
  for (let index = 0; index < bytes.length; index += 8192) {
    binary += String.fromCharCode(...bytes.subarray(index, index + 8192));
  }
  return btoa(binary);
}

export async function openBooking(app, resource, options = {}) {
  const isCurrent = currentView(app);
  if (!isCurrent()) return false;
  const booking = options.booking;
  const offer = options.offer;
  if (!booking && !resource.can_book) throw new Error(resource.denial_reason || 'This resource cannot be booked.');
  const preset = {...defaultPeriod(), ...options, ...(booking || {}), ...(offer || {})};
  const fixedTime = Boolean(offer || booking?.is_special || booking?.is_takeover || booking?.time_editable === false);
  const dateInput = input('date', utcDay(preset.start_at), 'date', {required: true, min: utcDay(nowSeconds()), max: utcDay(nowSeconds() + 90 * 86400)});
  const startInput = input('start', utcClock(preset.start_at), 'time', {required: true, min: '09:00', max: '20:45', step: 900});
  const endInput = input('end', utcClock(preset.end_at), 'time', {required: true, min: '09:15', max: '21:00', step: 900});
  [dateInput, startInput, endInput].forEach(control => { control.disabled = fixedTime; });
  const reasonInput = textarea('booking_reason', booking?.booking_reason || '');
  reasonInput.required = true;
  reasonInput.placeholder = 'Briefly describe what you will use this space or equipment for.';
  const content = el('div', {class: 'stack'},
    el('div', {class: 'notice'}, el('strong', {}, resource.resource_name), el('p', {class: 'muted'}, `${resource.location || 'Campus resource'} · ${label(resource.type_code)}`)),
    el('div', {class: 'form-grid'}, field('Date · UTC', dateInput), field('Start time · UTC', startInput), field('End time · UTC', endInput)),
    el('p', {class: 'muted'}, 'Open 09:00–21:00 UTC. Choose 15-minute intervals, up to 2 hours per booking.'),
    field('Booking reason', reasonInput));
  if (booking && fixedTime) content.append(el('p', {class: 'notice'}, 'Only the booking reason can be updated. This booking’s time and resource are fixed. Bookings cannot be cancelled on their usage date (UTC).'));
  if (offer) content.append(el('p', {class: 'notice'}, 'You are taking over a released interval. The time is fixed, and you will need to check in with your own ID card. Availability is checked again when submitted.'));

  let courseInput;
  let specialInput;
  let proofText;
  let proofURL;
  let proofFile;
  let uploadedFile = null;
  let uploadedId = null;
  if (!booking) {
    const courses = [];
    let offset = 0;
    do {
      const page = await app.api.get('/api/courses', {limit: 100, offset});
      if (!isCurrent()) return false;
      courses.push(...page.items.filter(item => item.is_active));
      offset = page.next_offset;
    } while (offset !== null);
    courseInput = select('course_id', [{value: '', label: 'No linked course'}, ...courses.map(course => ({value: String(course.course_id), label: `${course.course_code} · ${course.course_name}`}))], '');
    content.append(field('Course (optional)', courseInput));
    specialInput = input('is_special', '', 'checkbox');
    specialInput.checked = Boolean(offer?.requires_special || (app.user.suspended_until && app.user.suspended_until > nowSeconds()));
    specialInput.disabled = Boolean(offer?.requires_special);
    proofText = textarea('evidence_text', '', 4000);
    proofURL = input('evidence_url', '', 'url', {maxLength: 2048, placeholder: 'https://…'});
    proofFile = input('evidence_file', '', 'file', {accept: '.pdf,.png,.jpg,.jpeg'});
    const evidence = el('div', {class: 'stack'},
      el('p', {class: 'muted'}, 'Provide at least one form of evidence. Special requests require administrator approval and still follow resource access rules.'),
      field('Supporting explanation', proofText), field('Evidence link (optional)', proofURL), field('Attachment · PDF, PNG or JPEG, up to 2 MiB', proofFile));
    const syncSpecial = () => {
      evidence.hidden = !specialInput.checked;
      [proofText, proofURL, proofFile].forEach(control => { control.disabled = !specialInput.checked; });
    };
    specialInput.addEventListener('change', syncSpecial);
    syncSpecial();
    content.append(field('Request special approval', specialInput), el('p', {class: 'muted'}, 'Use special approval for dates beyond the normal 7-day window, a suspension, or an academic support allowance exception.'), evidence);
  }
  if (!isCurrent()) return false;
  let unconfirmedPayload = null;
  let originalDisabledStates = null;
  const pendingNotice = el('p', {class: 'notice warning', role: 'status', hidden: true}, 'The previous result is unconfirmed. Submit again to safely check the same request. To make a different booking, close this form and refresh your bookings first.');
  content.append(pendingNotice);
  async function submitPayload(payload) {
    if (!isCurrent()) throw new Error('This form is no longer current. Reopen it from your current page.');
    try {
      const result = await app.api.write(booking ? `/api/bookings/${booking.booking_id}` : '/api/bookings', {method: booking ? 'PATCH' : 'POST', body: payload});
      unconfirmedPayload = null;
      if (isCurrent()) app.toast(result.booking_status === 'PENDING' ? 'Request submitted for approval.' : booking ? 'Booking updated.' : 'Your booking is confirmed.');
    } catch (error) {
      if (error.uncertain) {
        // Freeze input when the network outcome is uncertain; retain the original payload so that the ApiClient can reuse the existing idempotency key.
        // Allow subsequent queries for the result of the original operation, even if the scheduled start time has already passed.
        unconfirmedPayload = payload;
        if (!originalDisabledStates) originalDisabledStates = [...content.querySelectorAll('input, textarea, select')].map(control => [control, control.disabled]);
        originalDisabledStates.forEach(([control]) => { control.disabled = true; });
        pendingNotice.hidden = false;
      } else {
        unconfirmedPayload = null;
        originalDisabledStates?.forEach(([control, disabled]) => { control.disabled = disabled; });
        originalDisabledStates = null;
        pendingNotice.hidden = true;
      }
      throw error;
    }
  }
  const saved = await app.dialog({
    title: booking ? 'Edit booking' : offer ? 'Take over this slot' : 'Book a resource',
    content,
    submitLabel: booking ? 'Save changes' : 'Submit booking',
    onSubmit: async () => {
      if (!isCurrent()) throw new Error('This form is no longer current. Reopen it from your current page.');
      if (unconfirmedPayload) { await submitPayload(unconfirmedPayload); return; }
      const reason = reasonInput.value.trim();
      if (!reason) throw new Error('Enter a booking reason.');
      const start = fixedTime ? preset.start_at : Date.parse(`${dateInput.value}T${startInput.value}:00Z`) / 1000;
      const end = fixedTime ? preset.end_at : Date.parse(`${dateInput.value}T${endInput.value}:00Z`) / 1000;
      if (!Number.isInteger(start) || !Number.isInteger(end) || end <= start || end - start > 7200 || end - start < 900) throw new Error('Choose a booking between 15 minutes and 2 hours.');
      if (start % 900 || end % 900) throw new Error('Start and end times must use 15-minute intervals.');
      if (utcClock(start) < '09:00' || utcClock(end) > '21:00' || utcDay(start) !== utcDay(end)) throw new Error('Bookings must stay within 09:00–21:00 UTC on one day.');
      if (!(booking && fixedTime) && start <= nowSeconds()) throw new Error('This slot has already started. Choose a future time or refresh the calendar.');
      const payload = {booking_reason: reason};
      if (booking) {
        payload.version = booking.version;
        // For same-day appointments, specially approved appointments, and transferred appointments, only the reason for the appointment may be submitted; the editing function cannot be used to bypass cancellation restrictions.
        if (!fixedTime) Object.assign(payload, {resource_id: resource.resource_id, start_at: start, end_at: end});
      } else {
        Object.assign(payload, {resource_id: resource.resource_id, start_at: start, end_at: end, is_special: specialInput.checked});
        if (courseInput.value) payload.course_id = Number(courseInput.value);
        if (offer) payload.takeover_of = offer.takeover_of;
        if (specialInput.checked) {
          const explanation = proofText.value.trim();
          const url = proofURL.value.trim();
          const file = proofFile.files[0];
          if (!explanation && !url && !file) throw new Error('Add supporting text, a link, or an attachment for special approval.');
          if (url) {
            let parsed;
            try { parsed = new URL(url); } catch { throw new Error('Enter a valid HTTP or HTTPS evidence link.'); }
            if (!['http:', 'https:'].includes(parsed.protocol)) throw new Error('Evidence links must use HTTP or HTTPS.');
            payload.evidence_url = url;
          }
          if (explanation) payload.evidence_text = explanation;
          if (file) {
            if (!/\.(pdf|png|jpe?g)$/i.test(file.name) || file.size < 1 || file.size > 2 * 1024 * 1024) throw new Error('Choose a PDF, PNG or JPEG attachment between 1 byte and 2 MiB.');
            if (uploadedFile !== file) {
              const contentBase64 = await readBase64(file);
              if (!isCurrent()) throw new Error('This form is no longer current. Reopen it from your current page.');
              const evidence = await app.api.write('/api/evidence', {body: {filename: file.name, content_base64: contentBase64}});
              if (!isCurrent()) throw new Error('This form is no longer current. Reopen it from your current page.');
              uploadedFile = file;
              uploadedId = evidence.evidence_id;
            }
            payload.evidence_id = uploadedId;
          }
        }
      }
      await submitPayload(payload);
    }
  });
  if (saved && isCurrent()) await app.refresh();
  return saved;
}

async function showBookingDetails(app, bookingId) {
  const isCurrent = currentView(app);
  if (!isCurrent()) return;
  const item = await app.api.get(`/api/bookings/${bookingId}`);
  if (!isCurrent()) return;
  const data = el('dl', {class: 'detail-grid'},
    detail('Reference', `#${item.booking_id}`), detail('Status', badge(item.booking_status)),
    detail('Resource', item.resource_name), detail('Date', formatDate(item.start_at)),
    detail('Time · UTC', `${formatTime(item.start_at)}–${formatTime(item.end_at)}`),
    detail('Booking reason', item.booking_reason), detail('Request type', item.is_takeover ? 'Takeover' : item.is_special ? 'Special approval' : 'Standard'),
    detail('Checked in', item.checkin_at ? formatDateTime(item.checkin_at) : 'Not checked in'),
    detail('Checked out', item.checkout_at ? formatDateTime(item.checkout_at) : 'Not checked out'));
  if (item.checkout_available_at) data.append(detail('Earliest check-out', formatDateTime(item.checkout_available_at)));
  if (item.cancel_reason) data.append(detail('Cancellation reason', label(item.cancel_reason)));
  if (item.decision_reason) data.append(detail('Administrator decision', item.decision_reason));
  if (item.evidence_text) data.append(detail('Supporting explanation', item.evidence_text));
  if (item.evidence_url) data.append(detail('Evidence link', safeLink(item.evidence_url)));
  if (item.evidence_id) data.append(detail('Attachment', el('a', {href: `/api/evidence/${item.evidence_id}`, download: ''}, 'Download evidence')));
  await app.dialog({title: 'Booking details', content: data, submitLabel: 'Close', onSubmit: async () => {}});
}

async function bookingAction(app, item, action) {
  const isCurrent = currentView(app);
  if (!isCurrent()) return;
  const cardInput = input('card_id', '', 'text', {required: true, maxLength: 200, autocomplete: 'off'});
  if (action === 'cancel' && utcDay(item.start_at) <= utcDay(nowSeconds())) throw new Error('Bookings can only be cancelled before their usage date (UTC). Same-day cancellation is not available.');
  const title = action === 'cancel' ? 'Cancel booking' : action === 'check-in' ? 'Check in' : 'Check out';
  const content = el('div', {class: 'stack'}, el('strong', {}, item.resource_name),
    el('p', {class: 'muted'}, `${formatDate(item.start_at)} · ${formatTime(item.start_at)}–${formatTime(item.end_at)} UTC`));
  if (action === 'cancel') content.append(el('p', {}, 'This will cancel your reservation and release the slot. Cancellation is only available before the booking’s usage date (UTC).'));
  if (action === 'check-in') content.append(el('p', {}, 'Enter the ID card identifier linked to your account. Check-in is allowed from 15 minutes before the start until 15 minutes after, or the end time if earlier.'), field('ID card identifier', cardInput));
  if (action === 'check-out') content.append(el('p', {}, 'Confirm that you have finished using this resource. Check-out opens up to 30 minutes before the end, but never before the booking starts. Your booking will move to history.'));
  const saved = await app.dialog({title, content, submitLabel: action === 'cancel' ? 'Confirm cancellation' : title, onSubmit: async () => {
    if (!isCurrent()) throw new Error('This form is no longer current. Reopen it from your current page.');
    const body = {version: item.version};
    if (action === 'check-in') {
      if (!cardInput.value.trim()) throw new Error('Enter your ID card identifier.');
      body.card_id = cardInput.value.trim();
    }
    await app.api.write(`/api/bookings/${item.booking_id}/${action}`, {body});
    if (isCurrent()) app.toast(action === 'cancel' ? 'Booking cancelled.' : action === 'check-in' ? 'You are checked in.' : 'You are checked out.');
  }});
  if (saved && isCurrent()) await app.refresh();
}

function bookingCard(app, item, scope) {
  const actions = el('div', {class: 'toolbar'});
  actions.append(button('Details', safeAction(app, () => showBookingDetails(app, item.booking_id)), 'btn'));
  for (const action of item.actions || []) {
    if (action === 'edit') actions.append(button(item.time_editable === false ? 'Edit reason' : 'Edit', safeAction(app, async () => {
      const isCurrent = currentView(app);
      if (!isCurrent()) return;
      const current = await app.api.get(`/api/bookings/${item.booking_id}`);
      if (!isCurrent()) return;
      const resource = await app.api.get(`/api/resources/${current.resource_id}`);
      if (!isCurrent()) return;
      await openBooking(app, resource, {booking: current});
    }), 'btn'));
    else {
      const actionButton = button(action === 'check-in' ? 'Check in' : action === 'check-out' ? 'Check out' : 'Cancel', safeAction(app, () => bookingAction(app, item, action)), action === 'cancel' ? 'btn btn-danger' : 'btn btn-primary');
      if (action === 'cancel') actionButton.setAttribute('title', 'Cancel before the booking’s usage date (UTC). Same-day cancellation is not available.');
      actions.append(actionButton);
    }
  }
  return el('article', {class: 'booking-card panel'},
    el('div', {class: 'toolbar'}, el('span', {class: 'eyebrow'}, `${label(item.type_code)} · #${item.booking_id}`), badge(item.booking_status)),
    el('h3', {}, item.resource_name),
    el('p', {}, `${formatDate(item.start_at)} · ${formatTime(item.start_at)}–${formatTime(item.end_at)} UTC`),
    el('p', {class: 'muted'}, item.booking_reason),
    scope === 'all' ? el('p', {class: 'muted'}, `Account #${item.user_id}`) : null,
    item.is_special ? el('span', {class: 'badge'}, 'Special approval') : null,
    item.is_takeover ? el('span', {class: 'badge'}, 'Takeover') : null,
    item.checkin_at && !item.checkout_at && item.checkout_available_at > nowSeconds() ? el('p', {class: 'notice'}, `Check-out opens at ${formatDateTime(item.checkout_available_at)}. Refresh this page when you are ready to check out.`) : null,
    ['PENDING', 'CONFIRMED'].includes(item.booking_status) && utcDay(item.start_at) === utcDay(nowSeconds()) ? el('p', {class: 'muted'}, 'Same-day cancellation is not available (UTC).') : null,
    actions);
}

export async function renderBookings(app, history = false, initialScope = 'mine') {
  const root = el('section', {class: 'stack'});
  const scope = select('scope', [{value: 'mine', label: 'My bookings'}, {value: 'all', label: 'All users'}], initialScope);
  const statuses = history ? ['COMPLETED', 'CANCELLED', 'REJECTED'] : ['CONFIRMED', 'PENDING', 'CHECKED_IN', 'CANCEL_PENDING'];
  const status = select('status', [{value: '', label: 'All statuses'}, ...statuses.map(value => ({value, label: label(value)}))], '');
  const filters = el('div', {class: 'toolbar'}, field('Status', status), button('Refresh', () => rebuild(), 'btn'));
  if (app.user.role === 'ADMIN') filters.prepend(field('Scope', scope));
  if (!history && app.user.role !== 'ADMIN' && app.user.role !== 'OTHER') filters.append(button('Find a resource', () => app.navigate('resources'), 'btn btn-primary'));
  const results = el('div', {class: 'stack'});
  root.append(el('div', {class: 'page-heading'}, el('div', {}, el('span', {class: 'eyebrow'}, history ? 'LOOKING BACK' : 'YOUR TIME ON CAMPUS'), el('h1', {}, history ? 'Booking history' : 'My bookings'), el('p', {class: 'muted'}, history ? 'Your completed, cancelled and rejected reservations.' : 'Manage upcoming bookings, check in with your ID card, and check out when you finish.'))), filters, results);
  app.content.replaceChildren(root);
  function rebuild() {
    const page = el('div', {class: 'stack'});
    const list = el('div', {class: 'stack'});
    page.append(list);
    results.replaceChildren(page);
    const params = {history: history ? 1 : 0, scope: app.user.role === 'ADMIN' ? scope.value : 'mine'};
    if (status.value) params.status = status.value;
    paged(app, page, list, '/api/bookings', params, item => bookingCard(app, item, params.scope), history ? 'No booking history yet.' : 'No active bookings. Choose a resource to get started.');
  }
  status.addEventListener('change', rebuild);
  scope.addEventListener('change', rebuild);
  rebuild();
}

export async function renderNotifications(app) {
  const root = el('section', {class: 'stack'}, el('div', {class: 'page-heading'}, el('div', {}, el('span', {class: 'eyebrow'}, 'STAY IN THE KNOW'), el('h1', {}, 'Notifications'), el('p', {class: 'muted'}, 'Booking decisions, attendance reminders and account updates.'))));
  const list = el('div', {class: 'stack'});
  root.append(list);
  app.content.replaceChildren(root);
  paged(app, root, list, '/api/notifications', {}, item => {
    const state = el('span', {class: 'badge'}, item.read_at ? 'Read' : 'Unread');
    const row = el('article', {class: 'panel notification-card'},
      el('div', {class: 'toolbar'}, el('strong', {}, label(item.kind)), state),
      el('p', {}, item.message), el('p', {class: 'muted'}, formatDateTime(item.created_at)));
    if (!item.read_at) {
      const mark = button('Mark as read', async () => {
        mark.disabled = true;
        try {
          await app.api.write(`/api/notifications/${item.notification_id}/read`, {body: {version: item.version}});
          state.textContent = 'Read';
          mark.remove();
          app.toast('Notification marked as read.');
        } catch (error) { app.toast(error.message, 'error'); mark.disabled = false; }
      }, 'btn');
      row.append(mark);
    }
    return row;
  }, 'You are all caught up. No notifications yet.');
}

// The standard password-change pop-up and the first-login page share the same fields and submission logic; this function does not create a form.
function passwordEditor(app, user, isCurrent) {
  const passwordField = (name, text, autocomplete) => {
    // HTML `minlength`/`maxlength` attributes count based on UTF-16 code units; switch to validation using Unicode code points to ensure consistency with the backend.
    const control = input(name, '', 'password', {required: true, autocomplete, spellcheck: 'false', autocapitalize: 'none', 'aria-invalid': 'false'});
    const toggle = button('Show', () => {
      const visible = control.type === 'password';
      control.type = visible ? 'text' : 'password';
      toggle.textContent = visible ? 'Hide' : 'Show';
      toggle.setAttribute('aria-label', `${visible ? 'Hide' : 'Show'} ${text.toLowerCase()}`);
      toggle.setAttribute('aria-pressed', String(visible));
    }, 'password-toggle');
    toggle.setAttribute('aria-label', `Show ${text.toLowerCase()}`);
    toggle.setAttribute('aria-pressed', 'false');
    const group = field(text, el('div', {class: 'password-wrap'}, control, toggle));
    toggle.setAttribute('aria-controls', control.id);
    const error = el('p', {id: `${control.id}-error`, class: 'field-error', hidden: true});
    group.append(error);
    control.addEventListener('invalid', () => {
      error.textContent = `Enter ${text.toLowerCase()}.`;
      error.hidden = false;
      control.setAttribute('aria-invalid', 'true');
    });
    control.addEventListener('input', () => {
      error.textContent = '';
      error.hidden = true;
      control.setAttribute('aria-invalid', 'false');
    });
    return {control, toggle, group, error};
  };
  const current = passwordField('current_password', 'Current password', 'current-password');
  const next = passwordField('new_password', 'New password', 'new-password');
  const confirm = passwordField('confirm_password', 'Confirm new password', 'new-password');
  const entries = [current, next, confirm];
  const rulesId = `${next.control.id}-rules`;
  for (const entry of entries) entry.control.setAttribute('aria-describedby', `${entry === current ? '' : `${rulesId} `}${entry.error.id}`);
  const content = el('div', {class: 'password-editor'},
    input('username', user.school_id, 'hidden', {autocomplete: 'username'}),
    el('div', {id: rulesId, class: 'password-policy'},
      el(user.must_change_password ? 'h2' : 'h3', {}, 'Choose a strong password'),
      el('ul', {class: 'password-policy-list'},
        el('li', {}, 'Use 8–32 characters; spaces and Unicode are allowed.'),
        el('li', {}, 'Avoid common passwords, only numbers, or your account details.'),
        el('li', {}, 'Choose a password different from your current one.')),
      el('p', {class: 'muted'}, 'No required mix of uppercase letters, numbers or symbols.')),
    el('div', {class: 'password-fields'}, current.group, next.group, confirm.group),
    el('p', {class: 'password-session-note'}, 'After saving, all sessions will end. Sign in again with your new password.'));
  const clear = () => {
    for (const entry of entries) {
      entry.control.value = '';
      entry.control.type = 'password';
    }
  };
  const invalid = (entry, message) => {
    entry.error.textContent = message;
    entry.error.hidden = false;
    entry.control.setAttribute('aria-invalid', 'true');
    const error = new Error(message);
    error.focusTarget = entry.control;
    return error;
  };
  let busy = false;
  async function send() {
    if (busy || !isCurrent() || !content.isConnected) throw new Error('Reopen this form from your current account.');
    for (const entry of entries) {
      entry.error.textContent = '';
      entry.error.hidden = true;
      entry.control.setAttribute('aria-invalid', 'false');
    }
    if (!current.control.value || Array.from(current.control.value).length > 256) throw invalid(current, 'Enter your current password.');
    const length = Array.from(next.control.value).length;
    if (length < 8 || length > 32) throw invalid(next, 'Your new password must contain 8–32 characters.');
    if (next.control.value !== confirm.control.value) throw invalid(confirm, 'The new passwords do not match.');
    if (next.control.value === current.control.value) throw invalid(next, 'Choose a password different from your current password.');
    busy = true;
    entries.forEach(({control, toggle}) => { control.disabled = toggle.disabled = true; });
    try {
      await app.api.write('/api/auth/change-password', {body: {
        current_password: current.control.value, new_password: next.control.value, confirm_password: confirm.control.value,
      }});
      clear();
    } catch (error) {
      if (error.code === 'CURRENT_PASSWORD_INCORRECT') throw invalid(current, error.message);
      if (['INVALID_PASSWORD', 'PASSWORD_UNCHANGED'].includes(error.code)) throw invalid(next, error.message);
      if (error.code === 'PASSWORD_CONFIRMATION_MISMATCH') throw invalid(confirm, error.message);
      throw error;
    } finally {
      busy = false;
      entries.forEach(({control, toggle}) => { control.disabled = toggle.disabled = false; });
    }
  }
  return {content, send, clear};
}

async function openPasswordChange(app, user, isCurrent) {
  if (!isCurrent()) return;
  const editor = passwordEditor(app, user, isCurrent);
  let changed = false;
  try {
    changed = await app.dialog({
      title: 'Change password', className: 'password-dialog',
      description: `Update the password for ${user.school_id}.`,
      content: editor.content, submitLabel: 'Change password', busyLabel: 'Changing password…',
      onSubmit: editor.send,
    });
  } finally {
    // Clear the password stored within the control object upon cancellation, pressing the Esc key, navigating to another page, or successful closure.
    editor.clear();
  }
  if (changed && isCurrent()) app.passwordChanged();
}

function renderRequiredPassword(app, root, user, isCurrent) {
  const editor = passwordEditor(app, user, isCurrent);
  const feedback = el('p', {class: 'form-error', role: 'alert', tabindex: '-1'});
  const submit = el('button', {type: 'submit', class: 'btn btn-primary'}, 'Change password');
  const form = el('form', {class: 'panel password-required-form', 'aria-label': 'Change password'},
    editor.content, feedback, el('div', {class: 'password-actions'}, submit));
  let submitting = false;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (submitting || !isCurrent()) return;
    submitting = true;
    submit.disabled = true;
    submit.textContent = 'Changing password…';
    feedback.textContent = '';
    try {
      await editor.send();
      if (isCurrent()) app.passwordChanged();
    } catch (error) {
      if (root.isConnected && isCurrent()) {
        feedback.textContent = error.message;
        (error.focusTarget || feedback).focus();
      }
    } finally {
      submitting = false;
      submit.disabled = false;
      submit.textContent = 'Change password';
    }
  });
  root.className = 'password-required-page stack';
  root.replaceChildren(
    el('div', {class: 'page-heading'}, el('div', {}, el('span', {class: 'eyebrow'}, 'SECURE YOUR ACCOUNT'),
      el('h1', {}, 'Change password'), el('p', {class: 'muted'}, 'Set a new password before accessing bookings or other campus services.'))),
    el('div', {class: 'password-identity'}, el('strong', {}, user.user_name),
      el('span', {}, `${user.school_id} · ${user.programme_name || 'Programme not assigned'}`)),
    form);
  // Clear passwords when the DOM is removed due to account switching or sign-out; in test or legacy environments where observers are unavailable, rely on successful completion or closure to trigger the cleanup.
  if (typeof MutationObserver !== 'undefined') {
    const observer = new MutationObserver(() => {
      if (!root.isConnected) { editor.clear(); observer.disconnect(); }
    });
    observer.observe(document.body, {childList: true, subtree: true});
  }
}

export async function renderAccount(app) {
  const isCurrent = currentView(app);
  const root = el('section', {class: 'stack'}, el('p', {class: 'muted'}, 'Loading your account…'));
  app.content.replaceChildren(root);
  const session = await app.api.get('/api/auth/me');
  if (!root.isConnected || !isCurrent()) return;
  const user = session.user;
  app.user = user;
  if (session.csrf_token) app.api.csrf = session.csrf_token;
  if (user.must_change_password) { renderRequiredPassword(app, root, user, isCurrent); return; }
  const department = app.catalog.departments?.find(item => item.id === user.department_id);
  root.replaceChildren(el('div', {class: 'page-heading'}, el('div', {}, el('span', {class: 'eyebrow'}, 'YOUR CAMPUS IDENTITY'), el('h1', {}, 'My account'))), el('div', {class: 'panel'}, el('h2', {}, user.user_name), el('dl', {class: 'detail-grid'},
    detail('University username', user.school_id), detail('Email', user.email_address), detail('Role', label(user.role)),
    detail('Department', user.department_name || department?.name || 'Not assigned'), detail('Programme', user.programme_name || 'Not assigned'), detail('Account status', user.is_active ? 'Active' : 'Inactive'),
    detail('Booking access', user.suspended_until && user.suspended_until > nowSeconds() ? `Suspended until ${formatDateTime(user.suspended_until)}` : 'No current suspension')),
  el('p', {class: 'muted'}, 'Contact an administrator to update your university username, programme or ID card.')));
  const change = button('Change password', safeAction(app, () => openPasswordChange(app, user, isCurrent)), 'btn btn-primary');
  change.setAttribute('aria-haspopup', 'dialog');
  root.append(el('section', {class: 'panel account-security-card', 'aria-label': 'Account security'},
    el('span', {class: 'account-security-icon', 'aria-hidden': 'true'}),
    el('div', {class: 'account-security-copy'}, el('h2', {}, 'Account security'), el('p', {class: 'muted'}, 'Keep your account private with a unique password. You can update it here at any time.')),
    change));
  root.append(el('div', {class: 'notice'}, el('strong', {}, 'Attendance matters'), el('p', {}, 'Check in within your booking window and check out when finished. Two valid no-shows within a rolling 30-day period can suspend normal booking access. An administrator can review an incorrectly recorded absence.')));
  // When no administrator is present, the API returns all users; therefore, the scope is explicitly indicated on the personal page.
  root.append(el('h2', {}, user.role === 'ADMIN' ? 'All attendance records' : 'My attendance records'));
  const list = el('div', {class: 'stack'});
  root.append(list);
  paged(app, root, list, '/api/no-shows', {}, item => el('article', {class: 'panel'},
    el('div', {class: 'toolbar'}, el('strong', {}, `Booking #${item.booking_id}`), badge(item.revoked_at ? 'REVOKED' : 'NO_SHOW')),
    el('p', {class: 'muted'}, formatDateTime(item.occurred_at)),
    user.role === 'ADMIN' ? el('p', {class: 'muted'}, `Account #${item.user_id}`) : null,
    item.revoked_at ? el('p', {}, `Revoked ${formatDateTime(item.revoked_at)} · ${item.revocation_reason}`) : null),
  'No recorded absences.');
}
