/** Management interface: All permissions, version checks, and business logic evaluations are still handled by the backend. */
import { el, button, field, input, select, badge, formatDateTime } from './core.js';

const names = {
  STUDENT: 'Student', TEACHER: 'Teacher', OTHER: 'Other', ADMIN: 'Administrator',
  STUDY_ROOM: 'Study room', COMPUTER_LAB: 'Computer lab', SPECIALIST_EQUIPMENT: 'Specialist equipment',
  ACADEMIC_SUPPORT: 'Academic support', GROUP_WORK: 'Group-work space', CLASSROOM: 'Classroom',
};
const label = value => names[value] || String(value || '').replaceAll('_', ' ').toLowerCase();
const option = value => ({ value, label: label(value) });
const valueOf = (form, name) => String(new FormData(form).get(name) || '').trim();
const checked = (form, name) => Boolean(form.elements.namedItem(name)?.checked);
const requiredText = (form, name) => {
  const value = valueOf(form, name);
  if (!value) throw new Error('Please complete all required fields.');
  return value;
};
const departmentOptions = app => [
  { value: '', label: 'No department' },
  ...(app.catalog.departments || []).map(dept => ({ value: dept.id, label: `${dept.code} · ${dept.name}` })),
];
const departmentName = (app, id) => app.catalog.departments?.find(dept => dept.id === id)?.name || '—';
const textarea = (name, value = '', maximum = 1000) => el('textarea', {
  name, rows: 4, maxLength: maximum, required: true,
}, value);

function notice(message) {
  return el('p', { class: 'muted' }, message);
}

function header(title, description, action) {
  return el('div', { class: 'page-heading toolbar' },
    el('div', {}, el('h1', {}, title), notice(description)), action || null);
}

function table(columns, rows, caption) {
  return el('div', { class: 'table-wrap', tabindex: '0', role: 'region', 'aria-label': caption }, el('table', { class: 'data-table' },
    el('caption', { class: 'table-caption' }, caption),
    el('thead', {}, el('tr', {}, ...columns.map(name => el('th', { scope: 'col' }, name)))),
    el('tbody', {}, ...rows.map(cells => el('tr', {}, ...cells.map(cell => el('td', {}, cell)))))));
}

function checkField(name, text, value) {
  const control = input(name, '1', 'checkbox');
  control.checked = Boolean(value);
  return field(text, control);
}

function actionGroup(...buttons) {
  return el('div', { class: 'row-actions' }, ...buttons);
}

// Only standard web links are permitted; evidentiary documents must be accessed via a same-origin download endpoint and may not be executed inline.
function evidenceLink(url) {
  try {
    const parsed = new URL(url);
    if (!['http:', 'https:'].includes(parsed.protocol)) return notice('Evidence link unavailable.');
    return el('a', { href: parsed.href, target: '_blank', rel: 'noopener noreferrer', class: 'text-link' }, 'Open evidence link');
  } catch {
    return notice('Evidence link unavailable.');
  }
}

function detail(labelText, value) {
  return el('div', { class: 'detail-item' }, el('dt', { class: 'muted' }, labelText),
    el('dd', {}, value == null || value === '' ? '—' : value));
}

/** Pagination within the page; data is replaced upon refresh; in the event of an error, the user remains on the current page with an option to retry. */
function paginated(app, target, path, params, renderItems) {
  let items = [];
  let nextOffset = 0;
  let generation = 0;
  let pending = false;
  const body = el('div', {});
  const feedback = el('div', { role: 'status', 'aria-live': 'polite' });
  const more = button('Load more', () => load(false), 'btn');
  const footer = el('div', { class: 'pagination toolbar' }, feedback, more);
  target.append(body, footer);

  async function load(reset = false) {
    if (!reset && (pending || nextOffset === null)) return;
    const token = reset ? ++generation : generation;
    if (reset) { items = []; nextOffset = 0; body.replaceChildren(); }
    pending = true;
    body.setAttribute('aria-busy', 'true');
    more.disabled = true;
    feedback.textContent = 'Loading…';
    try {
      const result = await app.api.get(path, { ...params(), limit: 30, offset: nextOffset || 0 });
      if (token !== generation) return;
      items.push(...result.items);
      nextOffset = result.next_offset;
      body.replaceChildren(renderItems(items));
      feedback.textContent = `${items.length} record${items.length === 1 ? '' : 's'} loaded`;
      more.hidden = nextOffset === null;
    } catch (error) {
      if (token !== generation) return;
      feedback.replaceChildren(el('span', { class: 'error-text' }, error.message),
        button('Retry', () => load(items.length === 0), 'btn'));
      more.hidden = true;
    } finally {
      if (token === generation) { pending = false; more.disabled = false; body.setAttribute('aria-busy', 'false'); }
    }
  }
  const refresh = () => load(true);
  return { refresh };
}

function empty(title, detailText = 'New records will appear here.') {
  return el('div', { class: 'empty' }, el('p', { class: 'empty-title' }, el('strong', {}, title)), notice(detailText));
}

function deleteRecord(app, kind, item, onComplete) {
  const ids = { users: 'user_id', resources: 'resource_id', courses: 'course_id' };
  const display = item.user_name || item.resource_name || item.course_name;
  app.dialog({
    title: `Delete ${kind === 'users' ? 'account' : kind === 'resources' ? 'resource' : 'course'}?`,
    content: el('div', {}, el('p', {}, `Delete “${display}”? This cannot be undone.`),
      notice('Records with protected booking history cannot be deleted. You can deactivate an account or course, or retire a resource instead.')),
    submitLabel: 'Delete permanently',
    onSubmit: async () => {
      await app.api.write(`/api/${kind}/${item[ids[kind]]}`, { method: 'DELETE', body: { version: item.version } });
      app.toast('Record deleted.');
      await onComplete();
    },
  });
}

function userForm(app, item, onComplete) {
  const editing = Boolean(item);
  const user = item || { role: 'STUDENT', is_active: true };
  const school = input('school_id', user.school_id || '', 'text', {
    // When using the Unicode Sets (v) mode for HTML patterns, hyphens within character classes must be escaped.
    required: true, maxLength: 150, pattern: '[A-Za-z0-9][A-Za-z0-9._\\-]{0,149}',
    autoComplete: 'off',
  });
  if (editing) school.disabled = true;
  const role = select('role', (app.catalog.roles || []).map(option), user.role);
  const department = select('department_id', departmentOptions(app), user.department_id ?? '');
  const programme = select('programme_id', [], '');
  const updateProgramme = (selection = programme.value) => {
    const choices = (app.catalog.programmes || []).filter(item => String(item.department_id) === department.value && (item.is_active || item.programme_id === user.programme_id));
    programme.replaceChildren(el('option', {value: ''}, 'No programme assigned'), ...choices.map(item => el('option', {value: String(item.programme_id)}, `${item.programme_code} · ${item.programme_name}${item.is_active ? '' : ' (inactive)'}`)));
    programme.value = choices.some(item => String(item.programme_id) === String(selection)) ? String(selection) : '';
    department.required = ['STUDENT', 'TEACHER'].includes(role.value);
    // For existing records where no major has been assigned, other fields may be modified; however, when creating a new student record or changing a student's department, a major must be specified.
    const unchangedLegacyStudent = editing && user.role === 'STUDENT' && !user.programme_id && department.value === String(user.department_id ?? '');
    programme.required = role.value === 'STUDENT' && !unchangedLegacyStudent;
  };
  role.addEventListener('change', () => updateProgramme());
  department.addEventListener('change', () => updateProgramme());
  updateProgramme(user.programme_id);
  const active = checkField('is_active', 'Account active', user.is_active);
  const ownAccount = user.user_id === app.user.user_id;
  if (ownAccount) active.querySelector('input').disabled = true;
  const content = el('div', {}, el('div', { class: 'form-grid' },
    field('University username', school),
    field('Full name', input('user_name', user.user_name || '', 'text', { required: true, maxLength: 150, autoComplete: 'off' })),
    field('Email address', input('email_address', user.email_address || '', 'email', { required: true, maxLength: 254, autoComplete: 'off' })),
    field('Role', role), field('Department', department), field('Programme', programme),
    field(editing ? 'New password (optional)' : 'Password', input('password', '', 'password', {
      required: !editing, autoComplete: 'new-password',
    })),
    field(editing ? 'Replace card ID (optional)' : 'Card ID (optional)', input('card_id', '', 'text', { maxLength: 200, autoComplete: 'off' })),
    active),
    notice(editing ? 'Leave password and card ID blank to keep the current values. University usernames cannot be changed. Assign a programme to let a student access its courses.' : 'University usernames can contain letters and digits, such as u5839963. Students require a department and programme; teachers require a department.'),
    notice('Passwords use 8–32 characters. Common passwords and passwords similar to account details are not accepted. New and reset passwords must be changed at the next sign-in.'));
  app.dialog({
    title: editing ? 'Edit account' : 'Create account', content,
    submitLabel: editing ? 'Save changes' : 'Create account',
    onSubmit: async form => {
      const payload = {
        user_name: requiredText(form, 'user_name'), email_address: requiredText(form, 'email_address'),
        role: valueOf(form, 'role'), department_id: valueOf(form, 'department_id') ? Number(valueOf(form, 'department_id')) : null,
        is_active: ownAccount ? true : checked(form, 'is_active'),
      };
      if (['STUDENT', 'TEACHER'].includes(payload.role) && !payload.department_id) throw new Error('Choose a department for this role.');
      const programmeId = programme.value ? Number(programme.value) : null;
      if (programme.required && !programmeId) throw new Error('Choose a programme for this student.');
      if (!editing || programmeId !== (user.programme_id ?? null)) payload.programme_id = programmeId;
      // Passwords should not be trimmed; whitespace might be a character chosen by the user for their password.
      const password = String(new FormData(form).get('password') || '');
      if ((password || !editing) && (Array.from(password).length < 8 || Array.from(password).length > 32)) throw new Error('Passwords must contain 8–32 characters.');
      if (password) payload.password = password;
      if (!editing) { payload.school_id = requiredText(form, 'school_id'); payload.password = password; }
      if (valueOf(form, 'card_id')) payload.card_id = valueOf(form, 'card_id');
      if (editing) payload.version = user.version;
      await app.api.write(editing ? `/api/users/${user.user_id}` : '/api/users', { method: editing ? 'PATCH' : 'POST', body: payload });
      app.toast(editing ? 'Account updated.' : 'Account created.');
      // Changes to your role or password will affect the current session, requiring your identity to be re-read and the navigation to be rebuilt.
      if (ownAccount && typeof app.start === 'function') await app.start();
      else await onComplete();
    },
  });
}

function resourceForm(app, item, onComplete) {
  const editing = Boolean(item);
  const resource = item || { type_code: 'STUDY_ROOM', resource_status: 'ACTIVE', capacity: 1 };
  const type = select('type_code', (app.catalog.resource_types || []).map(option), resource.type_code);
  const department = select('department_id', departmentOptions(app), resource.department_id ?? '');
  const updateDepartment = () => { department.required = type.value === 'SPECIALIST_EQUIPMENT'; };
  type.addEventListener('change', updateDepartment);
  updateDepartment();
  const content = el('div', {}, el('div', { class: 'form-grid' },
    field('Resource code', input('resource_code', resource.resource_code || '', 'text', { required: true, maxLength: 200 })),
    field('Resource name', input('resource_name', resource.resource_name || '', 'text', { required: true, maxLength: 200 })),
    field('Resource type', type), field('Department', department),
    field('Status', select('resource_status', ['ACTIVE', 'MAINTENANCE', 'RETIRED'].map(option), resource.resource_status)),
    field('Capacity', input('capacity', resource.capacity, 'number', { required: true, min: 1, max: 1000, step: 1 })),
    field('Location', input('location', resource.location || '', 'text', { maxLength: 200 }))),
    notice('Each booking reserves the whole resource. Capacity is descriptive. Specialist equipment requires a department.'));
  app.dialog({
    title: editing ? 'Edit resource' : 'Create resource', content,
    submitLabel: editing ? 'Save changes' : 'Create resource',
    onSubmit: async form => {
      let payload = {
        resource_code: requiredText(form, 'resource_code'), resource_name: requiredText(form, 'resource_name'),
        type_code: valueOf(form, 'type_code'), resource_status: valueOf(form, 'resource_status'),
        department_id: valueOf(form, 'department_id') ? Number(valueOf(form, 'department_id')) : null,
        capacity: Number(valueOf(form, 'capacity')), location: valueOf(form, 'location'),
      };
      if (payload.type_code === 'SPECIALIST_EQUIPMENT' && !payload.department_id) throw new Error('Choose the department allowed to book this equipment.');
      // The backend checks for conflicts when receiving access rule fields; only fields that have actually changed should be submitted, to prevent name modifications from being inadvertently blocked.
      if (editing) payload = {
        ...Object.fromEntries(Object.entries(payload).filter(([key, value]) => value !== resource[key])),
        version: resource.version,
      };
      await app.api.write(editing ? `/api/resources/${resource.resource_id}` : '/api/resources', { method: editing ? 'PATCH' : 'POST', body: payload });
      app.toast(editing ? 'Resource updated.' : 'Resource created.');
      await onComplete();
    },
  });
}

function courseForm(app, item, onComplete) {
  const editing = Boolean(item);
  const course = item || { is_active: true };
  const assigned = new Set(course.programme_ids || []);
  const programmes = (app.catalog.programmes || []).filter(programme => programme.is_active || assigned.has(programme.programme_id));
  const memberships = el('fieldset', {class: 'stack'}, el('legend', {}, 'Programmes'),
    notice('Students can only see courses linked to their programme. A shared course may belong to more than one programme.'),
    ...programmes.map(programme => {
      const control = input('programme_ids', programme.programme_id, 'checkbox');
      control.checked = assigned.has(programme.programme_id);
      return field(`${programme.programme_code} · ${programme.programme_name}${programme.is_active ? '' : ' (inactive)'}`, control);
    }));
  app.dialog({
    title: editing ? 'Edit course' : 'Create course',
    content: el('div', {class: 'stack'}, el('div', { class: 'form-grid' },
      field('Course code', input('course_code', course.course_code || '', 'text', { required: true, maxLength: 30 })),
      field('Course name', input('course_name', course.course_name || '', 'text', { required: true, maxLength: 160 })),
      checkField('is_active', 'Course active', course.is_active)), memberships,
      notice('A course with no linked programme is not visible in student course lists.')),
    submitLabel: editing ? 'Save changes' : 'Create course',
    onSubmit: async form => {
      const payload = { course_code: requiredText(form, 'course_code'), course_name: requiredText(form, 'course_name'), is_active: checked(form, 'is_active'), programme_ids: new FormData(form).getAll('programme_ids').map(Number) };
      if (editing) payload.version = course.version;
      await app.api.write(editing ? `/api/courses/${course.course_id}` : '/api/courses', { method: editing ? 'PATCH' : 'POST', body: payload });
      app.toast(editing ? 'Course updated.' : 'Course created.');
      await onComplete();
    },
  });
}

async function renderUsers(app, root) {
  const search = input('q', '', 'search', { placeholder: 'Enter a username prefix', maxLength: 150 });
  let term = '';
  let list;
  const filter = el('form', { class: 'toolbar filter-toolbar', 'aria-label': 'Filter accounts' }, field('Search university username', search), el('button', { type: 'submit', class: 'btn' }, 'Search'),
    button('Clear', () => { search.value = ''; term = ''; list.refresh(); }, 'btn'));
  root.append(header('Accounts', 'Manage campus identities, access, departments and programmes.', actionGroup(
    button('Refresh', () => list.refresh(), 'btn'), button('Create account', () => userForm(app, null, list.refresh), 'btn btn-primary'))));
  const panel = el('section', { class: 'panel' }, filter);
  root.append(panel);
  list = paginated(app, panel, '/api/users', () => term ? { q: term } : {}, items => items.length ? table(
    ['Account', 'Role', 'Department', 'Programme', 'Status', 'Actions'],
    items.map(user => [
      el('div', {}, el('strong', {}, user.user_name), el('div', { class: 'muted' }, user.school_id), el('div', { class: 'muted' }, user.email_address)),
      label(user.role), departmentName(app, user.department_id), user.programme_name || 'Not assigned',
      el('div', {}, badge(user.is_active ? 'ACTIVE' : 'INACTIVE'),
        user.must_change_password ? notice('Password change required') : null,
        user.suspended_until && user.suspended_until > Date.now() / 1000 ? notice(`Booking suspended until ${formatDateTime(user.suspended_until)}`) : null),
      actionGroup(button('Edit', () => userForm(app, user, list.refresh), 'btn btn-small'),
        user.user_id !== app.user.user_id ? button('Delete', () => deleteRecord(app, 'users', user, list.refresh), 'btn btn-small btn-danger') : null),
    ]), 'Campus accounts') : empty('No matching accounts', 'Try another school ID prefix or create an account.'));
  filter.addEventListener('submit', event => { event.preventDefault(); term = search.value.trim(); list.refresh(); });
  await list.refresh();
}

async function renderResources(app, root) {
  const search = input('q', '', 'search', { placeholder: 'Name or code', maxLength: 100 });
  const type = select('type_code', [{ value: '', label: 'All resource types' }, ...(app.catalog.resource_types || []).map(option)], '');
  const status = select('status', [{ value: '', label: 'All statuses' }, ...['ACTIVE', 'MAINTENANCE', 'RETIRED'].map(option)], '');
  let filters = {};
  let list;
  root.append(header('Manage resources', 'Keep campus spaces, equipment and availability up to date.', actionGroup(
    button('Refresh', () => list.refresh(), 'btn'), button('Create resource', () => resourceForm(app, null, list.refresh), 'btn btn-primary'))));
  const filter = el('form', { class: 'toolbar filter-toolbar', 'aria-label': 'Filter resources' }, field('Search resources', search), field('Resource type', type), field('Status', status), el('button', { type: 'submit', class: 'btn' }, 'Apply filters'));
  const panel = el('section', { class: 'panel' }, filter);
  root.append(panel);
  list = paginated(app, panel, '/api/resources', () => filters, items => items.length ? table(
    ['Resource', 'Type / department', 'Capacity', 'Status', 'Actions'],
    items.map(resource => [
      el('div', {}, el('strong', {}, resource.resource_name), el('div', { class: 'muted' }, `${resource.resource_code} · ${resource.location || 'Location not set'}`)),
      el('div', {}, label(resource.type_code), el('div', { class: 'muted' }, resource.department_name || 'All departments')),
      String(resource.capacity), badge(resource.resource_status),
      actionGroup(button('Edit', () => resourceForm(app, resource, list.refresh), 'btn btn-small'),
        button('Delete', () => deleteRecord(app, 'resources', resource, list.refresh), 'btn btn-small btn-danger')),
    ]), 'Campus resources') : empty('No matching resources', 'Change the filters or create a resource.'));
  filter.addEventListener('submit', event => {
    event.preventDefault();
    filters = Object.fromEntries([['q', search.value.trim()], ['type_code', type.value], ['status', status.value]].filter(([, value]) => value));
    list.refresh();
  });
  await list.refresh();
}

async function renderCourses(app, root) {
  const isAdmin = app.user.role === 'ADMIN';
  let list;
  root.append(header('Course catalogue', isAdmin ? 'Link courses to programmes to control student access. Courses provide context for bookings.' : 'Courses for your programme. Linking a course to a booking is optional.', actionGroup(
    button('Refresh', () => list.refresh(), 'btn'), isAdmin ? button('Create course', () => courseForm(app, null, list.refresh), 'btn btn-primary') : null)));
  const panel = el('section', { class: 'panel' });
  root.append(panel);
  list = paginated(app, panel, '/api/courses', () => ({}), items => items.length ? table(
    ['Code', 'Course', ...(isAdmin ? ['Programmes'] : []), 'Status', ...(isAdmin ? ['Actions'] : [])],
    items.map(course => [el('strong', {}, course.course_code), course.course_name, ...(isAdmin ? [(course.programme_names || []).join('; ') || 'No programme assigned'] : []), badge(course.is_active ? 'ACTIVE' : 'INACTIVE'),
      ...(isAdmin ? [actionGroup(button('Edit', () => courseForm(app, course, list.refresh), 'btn btn-small'),
        button('Delete', () => deleteRecord(app, 'courses', course, list.refresh), 'btn btn-small btn-danger'))] : []),
    ]), 'Course catalogue') : empty('No courses yet'));
  await list.refresh();
}

function reviewBooking(app, item, onComplete) {
  const cancellation = item.booking_status === 'CANCEL_PENDING';
  const decision = select('decision', [
    { value: 'APPROVE', label: cancellation ? 'Approve cancellation' : 'Approve booking' },
    { value: 'REJECT', label: cancellation ? 'Reject cancellation' : 'Reject booking' },
  ], 'APPROVE');
  const content = el('div', {},
    el('dl', { class: 'detail-grid' }, detail('Resource', item.resource_name), detail('Booking', `#${item.booking_id}`),
      detail('Account ID', String(item.user_id)), detail('Start (UTC)', formatDateTime(item.start_at)),
      detail('End (UTC)', formatDateTime(item.end_at)), detail('Request', cancellation ? 'Same-day cancellation' : 'Special approval'),
      detail('Booking reason', item.booking_reason), detail('Evidence', item.evidence_text)),
    item.evidence_url ? evidenceLink(item.evidence_url) : null,
    item.evidence_id ? el('p', {}, el('a', { href: `/api/evidence/${item.evidence_id}`, class: 'text-link', download: '' }, 'Download evidence attachment')) : null,
    cancellation ? notice('Approving releases the reserved time. Rejecting restores the booking and applies the original attendance rules.') : null,
    field('Decision', decision), field('Decision reason', textarea('reason')));
  app.dialog({
    title: cancellation ? 'Review cancellation' : 'Review special request', content, submitLabel: 'Submit decision',
    onSubmit: async form => {
      await app.api.write(`/api/bookings/${item.booking_id}/decision`, {
        body: { version: item.version, decision: valueOf(form, 'decision'), reason: requiredText(form, 'reason') },
      });
      app.toast('Decision recorded.');
      await onComplete();
    },
  });
}

async function renderApprovals(app, root) {
  let list;
  root.append(header('Approval queue', 'Review special bookings and same-day cancellation requests.', button('Refresh', () => list.refresh(), 'btn')));
  const panel = el('section', { class: 'panel' });
  root.append(panel);
  list = paginated(app, panel, '/api/approvals', () => ({}), items => items.length ? table(
    ['Request', 'Resource / reason', 'Time (UTC)', 'Status', 'Action'], items.map(item => [
      el('div', {}, el('strong', {}, `Booking #${item.booking_id}`), notice(`Account #${item.user_id}`)),
      el('div', {}, el('strong', {}, item.resource_name), el('p', { class: 'table-description' }, item.booking_reason)),
      el('div', {}, formatDateTime(item.start_at), notice(`until ${formatDateTime(item.end_at)}`)),
      badge(item.booking_status), button('Review request', () => reviewBooking(app, item, list.refresh), 'btn btn-small btn-primary'),
    ]), 'Requests awaiting approval') : empty('All caught up', 'There are no requests waiting for a decision.'));
  await list.refresh();
}

async function renderNoShows(app, root) {
  const isAdmin = app.user.role === 'ADMIN';
  let list;
  root.append(header('Attendance record', isAdmin ? 'Review no-shows and revoke incorrect records with a reason.' : 'Your recorded absences and any corrections.',
    button('Refresh', () => list.refresh(), 'btn')));
  const panel = el('section', { class: 'panel' });
  root.append(panel);
  const revoke = item => app.dialog({
    title: 'Revoke no-show',
    content: el('div', {}, el('p', {}, `Correct the absence recorded for booking #${item.booking_id}.`),
      notice('The penalty is recalculated. The cancelled booking is not restored.'), field('Correction reason', textarea('reason'))),
    submitLabel: 'Revoke record',
    onSubmit: async form => {
      await app.api.write(`/api/no-shows/${item.no_show_id}/revoke`, { body: { reason: requiredText(form, 'reason') } });
      app.toast('No-show revoked.');
      await list.refresh();
    },
  });
  list = paginated(app, panel, '/api/no-shows', () => ({}), items => items.length ? table(
    ['Booking', ...(isAdmin ? ['Account'] : []), 'Recorded (UTC)', 'Status', 'Correction / action'],
    items.map(item => [`#${item.booking_id}`, ...(isAdmin ? [`#${item.user_id}`] : []), formatDateTime(item.occurred_at),
      badge(item.revoked_at ? 'REVOKED' : 'NO_SHOW'), item.revoked_at ? el('div', {}, item.revocation_reason, notice(formatDateTime(item.revoked_at))) :
        isAdmin ? button('Revoke', () => revoke(item), 'btn btn-small') : '—',
    ]), 'Attendance records') : empty('No absences recorded', 'Your attendance records are clear.'));
  await list.refresh();
}

async function renderAudit(app, root) {
  let list;
  root.append(header('Audit trail', 'Recorded administrative and booking activity, newest first.', button('Refresh', () => list.refresh(), 'btn')));
  const panel = el('section', { class: 'panel' });
  root.append(panel);
  list = paginated(app, panel, '/api/audit', () => ({}), items => items.length ? table(
    ['Time (UTC)', 'Actor', 'Action', 'Record', 'Details'],
    items.map(item => [formatDateTime(item.created_at), item.actor_id ? `Account #${item.actor_id}` : 'System',
      el('code', {}, item.action), `${item.entity} #${item.entity_id}`,
      Object.keys(item.metadata || {}).length ? el('details', {}, el('summary', {}, 'View details'), el('pre', { class: 'audit-metadata' }, JSON.stringify(item.metadata, null, 2))) : '—',
    ]), 'Audit events') : empty('No audit events yet'));
  await list.refresh();
}

function stat(title, value, subtext) {
  return el('div', { class: 'stat-card' }, el('span', { class: 'muted' }, title), el('strong', { class: 'stat-value' }, String(value)),
    subtext ? notice(subtext) : null);
}

function bars(title, points) {
  const maximum = Math.max(1, ...points.map(point => point.value));
  return el('section', { class: 'panel' }, el('h2', {}, title),
    points.length ? el('div', { class: 'report-bars' }, ...points.map(point => el('div', { class: 'report-bar-row' },
      el('span', {}, point.label), el('meter', { min: 0, max: maximum, value: point.value, 'aria-label': `${point.label}: ${point.value} bookings` }),
      el('strong', {}, String(point.value))))) : empty('No booking demand in this period'));
}

async function renderAnalytics(app, root) {
  const now = new Date();
  const defaultEnd = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1));
  const defaultStart = new Date(defaultEnd.getTime() - 30 * 86400000);
  const start = input('start_date', defaultStart.toISOString().slice(0, 10), 'date', { required: true });
  const end = input('end_date', new Date(defaultEnd.getTime() - 86400000).toISOString().slice(0, 10), 'date', { required: true });
  const submit = el('button', { type: 'submit', class: 'btn btn-primary' }, 'Update report');
  const filters = el('form', { class: 'toolbar analytics-filter', 'aria-label': 'Report date range' }, field('From (UTC)', start), field('Through (UTC)', end), submit);
  const message = el('p', { class: 'muted', role: 'status', 'aria-live': 'polite' });
  const results = el('div', { class: 'analytics-results' });
  root.append(header('Campus insights', 'Understand booking demand, attendance and resource use.'), el('section', { class: 'panel' }, filters, message), results);
  let generation = 0;
  async function load() {
    const token = ++generation;
    submit.disabled = true;
    message.textContent = 'Loading report…';
    try {
      const startAt = Date.parse(`${start.value}T00:00:00Z`) / 1000;
      const endAt = Date.parse(`${end.value}T00:00:00Z`) / 1000 + 86400;
      if (!Number.isInteger(startAt) || !Number.isInteger(endAt) || endAt <= startAt || endAt - startAt > 366 * 86400) throw new Error('Choose a valid range of no more than 366 days.');
      const data = await app.api.get('/api/analytics', { start_at: startAt, end_at: endAt });
      if (token !== generation) return;
      const summary = data.summary;
      results.replaceChildren(
        el('div', { class: 'stats-grid' }, stat('Campus accounts', summary.total_users, 'All accounts'), stat('Resources', summary.total_resources, 'Across all resource types'),
          stat('Bookings', summary.total_bookings, 'Starting in selected period'), stat('Completed', summary.completed), stat('Cancelled', summary.cancelled), stat('No-shows', summary.no_shows, 'Excludes revoked records')),
        notice(data.metrics.booking_count),
        el('div', { class: 'report-grid' }, bars('Popular start times · UTC', data.by_hour.map(row => ({ label: `${String(row.hour).padStart(2, '0')}:00`, value: row.booking_count }))),
          bars('Daily booking demand', data.by_day.map(row => ({ label: row.date, value: row.booking_count })))),
        el('section', { class: 'panel' }, el('h2', {}, 'Resource demand'), notice('Sorted by booking count, lowest first. These are booking counts, not occupancy percentages.'),
          data.by_resource.length ? table(['Resource', 'Type', 'Bookings'], [...data.by_resource].sort((a, b) => a.booking_count - b.booking_count || a.resource_id - b.resource_id)
            .map(resource => [resource.resource_name, label(resource.type_code), String(resource.booking_count)]), 'Booking demand by resource') : empty('No resources')),
      );
      message.textContent = `${start.value} to ${end.value}, inclusive · UTC`;
    } catch (error) {
      if (token === generation) { message.textContent = error.message; message.classList.add('error-text'); }
    } finally {
      if (token === generation) submit.disabled = false;
    }
  }
  filters.addEventListener('submit', event => { event.preventDefault(); message.classList.remove('error-text'); load(); });
  await load();
}

/** A unified entry point manages routing; the course catalog and individual absence records are also accessible to regular users. */
export async function renderAdmin(app, section) {
  const root = el('div', { class: 'admin-page' });
  app.content.replaceChildren(root);
  if (!['courses', 'no-shows'].includes(section) && app.user.role !== 'ADMIN') {
    root.append(empty('Administrator access required', 'This page is available only to campus administrators.'));
    return;
  }
  const pages = {
    approvals: renderApprovals, users: renderUsers, 'manage-resources': renderResources,
    courses: renderCourses, analytics: renderAnalytics, audit: renderAudit, 'no-shows': renderNoShows,
  };
  const render = pages[section];
  if (render) await render(app, root);
  else root.append(empty('Page not found'));
}
