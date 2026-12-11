const content = document.querySelector('#content');
const modal = document.querySelector('#dialog');
const dialogContent = document.querySelector('#dialog-content');
const screen = document.querySelector('#screen');
const syncScreen = document.querySelector('#sync-screen');
const statusLabels = { todo: 'К работе', doing: 'В работе', done: 'Готово' };
const readinessLabels = {
  noTasks: 'Без задач', inProgress: 'В работе',
  missingResultLinks: 'Нет подтверждений', ready: 'Готово к проверке',
};
const tabs = { requirements: 'Требования', board: 'Доска', readiness: 'Готовность' };
const formatter = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' });
const shortDate = new Intl.DateTimeFormat('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' });
const plural = new Intl.PluralRules('ru');
const amount = (count, forms) => count + ' ' + forms[plural.select(count)];
const invitationPattern = /^[A-Za-z0-9_-]{20,200}$/;
let me;
let demo = false;
let lastRoute = 0;
let toastTimer;
let selectedCourse;
let selectedAssignment;
let selectedProject;
let currentTab;
let failure;
let settingsConnection;

const escape = value => String(value ?? '').replace(/[&<>"']/g, character => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[character]);
const date = value => value ? formatter.format(new Date(value)) : 'Не задан';
const day = value => value ? shortDate.format(new Date(value)) : 'Не задан';
const option = (value, label, selected = false) =>
  `<option value="${escape(value)}" ${selected ? 'selected' : ''}>${escape(label)}</option>`;
const projectPath = (id, tab = 'requirements') => `#/project/${id}/${tab}`;
const coursePath = id => `#/course/${id}`;
const assignmentPath = (course, assignment) => `${coursePath(course)}/assignment/${assignment}`;
const projectInCoursePath = (course, assignment) =>
  `${coursePath(course)}/project${assignment ? `/${assignment}` : ''}`;
const courseRole = id => me?.courseRoles.find(row => row.courseId === id);
const navigationKey = key => `studytask-navigation:${me.user.id}:${key}`;
const remembered = key => me ? sessionStorage.getItem(navigationKey(key)) : null;
const heading = (label, subtitle = '') =>
  `<div class="row"><div><h1>${escape(label)}</h1>${subtitle ? `<p class="sub">${escape(subtitle)}</p>` : ''}</div></div>`;
const empty = text => `<p class="panel">${escape(text)}</p>`;
const back = (path, label) => `<a class="back" href="${escape(path)}">← ${escape(label)}</a>`;
const button = (label, action, { id = '', primary = false } = {}) =>
  `<button type="button" class="button${primary ? ' primary' : ''}" data-action="${action}"${id ? ` data-id="${escape(id)}"` : ''}>${label}</button>`;

async function request(path, method = 'GET', data) {
  const headers = {};
  if (data !== undefined) headers['Content-Type'] = 'application/json';
  if (method !== 'GET') headers['X-CSRF-Token'] = me?.csrfToken ?? '';
  const response = await fetch(path, { method, headers, body: JSON.stringify(data) });
  if (response.status === 204) return null;
  const parsed = await response.json();
  if (!response.ok) {
    const error = parsed.error ?? {};
    throw Object.assign(new Error(error.message ?? 'Не удалось выполнить действие.'), {
      status: response.status, code: error.code, details: error.details,
    });
  }
  return parsed;
}

const api = (path, method, data) => request('/api/v1' + path, method, data);

async function list(path) {
  const items = [];
  let cursor;
  do {
    const separator = path.includes('?') ? '&' : '?';
    const page = await api(cursor ? `${path}${separator}cursor=${encodeURIComponent(cursor)}` : path);
    items.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return items;
}

function toast(text) {
  const element = document.querySelector('#toast');
  element.textContent = text;
  element.style.display = 'block';
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { element.style.display = 'none'; }, 3400);
}

function showError(error) {
  const box = document.querySelector('#page-error');
  box.hidden = false;
  box.textContent = error.message;
}

function openDialog(title, body, submit, { label = 'Сохранить', action = '' } = {}) {
  dialogContent.innerHTML = `<h2 id="dialog-title">${escape(title)}</h2>${body}`;
  const form = dialogContent.querySelector('form');
  const footer = `<div class="actions">
    ${form && submit ? `<button type="submit" class="button primary">${escape(label)}</button>` : ''}
    ${action}
    <button type="button" class="button" data-close-dialog>Закрыть</button></div>`;
  (form ?? dialogContent).insertAdjacentHTML('beforeend', footer);
  dialogContent.querySelector('[data-close-dialog]').addEventListener('click', () => modal.close());
  if (form && submit) {
    form.insertAdjacentHTML('beforeend', '<p class="form-errors" role="alert"></p>');
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const control = form.querySelector('button[type=submit]');
      control.disabled = true;
      try {
        await submit(Object.fromEntries(new FormData(form)));
        if (form.isConnected) modal.close();
      } catch (error) {
        form.querySelector('.form-errors').textContent = error.message;
      } finally {
        control.disabled = false;
      }
    });
  }
  if (!modal.open) modal.showModal();
}

const field = (label, name, value = '', attributes = '') =>
  `<label class="field"><strong>${label}</strong>
    <input class="field-box" name="${name}" value="${escape(value)}" ${attributes}></label>`;
const area = (label, name, value = '', required = false) =>
  `<label class="field"><strong>${label}</strong><textarea class="field-box" name="${name}" maxlength="4000" ${required ? 'required' : ''}>${escape(value)}</textarea></label>`;

function projectTitle(project) {
  const course = courseRole(project.assignment.courseId);
  const count = project.members.length;
  return `${back(coursePath(project.assignment.courseId), 'Команды курса')}
    <div><h1>${escape(project.assignment.title)}</h1>
    <p class="team-name">${escape(project.team.name)}</p>
    <p class="sub">${escape(course?.title)} · ${amount(count, { one: 'участник', few: 'участника', many: 'участников', other: 'участника' })}</p></div>`;
}

const courseLists = {
  courses: { title: 'Курсы и проекты', action: 'Открыть курс →', destination: coursePath },
  teams: { title: 'Команды курса', hint: 'Выберите курс, чтобы увидеть его команды.', action: 'Показать команды', destination: coursePath },
  projects: { title: 'Проекты команд', hint: 'Выберите курс, чтобы открыть доступный проект.', action: 'Выбрать проект', destination: projectInCoursePath },
};

function noCourses() {
  if (me.adminConnectionIds.length && !me.courseRoles.length) {
    return empty('Подключение к курсам настраивается в разделе «Настройки Moodle».');
  }
  if (me.courseRoles.some(row => row.role === 'teacher')) {
    return empty('Проекты появятся, когда студенты курса создадут команды.');
  }
  return `<div class="panel empty-state"><p>Откройте задание в Moodle, чтобы создать команду, или примите приглашение в проект.</p>
    ${demo ? '<a class="button primary" href="/demo/moodle">Открыть учебный Moodle</a>' : ''}</div>`;
}

async function courses(section) {
  const view = Object.hasOwn(courseLists, section) ? courseLists[section] : courseLists.courses;
  const rows = (await list('/courses')).filter(course => section !== 'projects' || course.teamCount > 0);
  const recent = remembered('course');
  if (section !== 'courses') rows.sort((a, b) => Number(b.id === recent) - Number(a.id === recent));
  const cards = rows.map(course => `<article class="panel course-card">
    <h2>${escape(course.title)}</h2>
    ${course.assignmentTitle ? `<p class="sub">${escape(course.assignmentTitle)}${course.studyYear ? ` · ${course.studyYear} курс` : ''}</p>` : ''}
    <div class="row course-card-footer"><span class="note">${amount(course.teamCount, { one: 'команда', few: 'команды', many: 'команд', other: 'команды' })}</span>
    <a class="button primary" href="${view.destination(course.id)}">${view.action}</a></div>
  </article>`).join('');
  return heading(view.title, view.hint) + (cards ? `<div class="courses">${cards}</div>` : noCourses()) +
    (section === 'courses' && me.adminConnectionIds.length ? '<div><a class="button" href="#/settings">Открыть настройки Moodle</a></div>' : '');
}

function teamTable(rows, chooseProject = false) {
  if (!rows.length) return empty('По этому заданию пока нет проектов.');
  const body = rows.map((row, index) => {
    const counts = row.counts;
    const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
    const open = chooseProject || index === 0;
    return `<tr role="row"><td role="cell" class="team-name">${escape(row.teamName)}</td>
      <td role="cell"><span class="mobile-label" aria-hidden="true">Участников</span>${row.memberCount}</td>
      <td role="cell"><span class="mobile-label" aria-hidden="true">Готово к проверке</span>${counts.ready} из ${total}</td>
      <td role="cell"><span class="mobile-label" aria-hidden="true">Без задач</span>${counts.noTasks}</td>
      <td role="cell" class="team-action"><a class="button${open ? ' primary' : ''}" href="${projectPath(row.project.id, open ? 'requirements' : 'readiness')}">${open ? 'Открыть проект' : 'Посмотреть сводку'}</a></td></tr>`;
  }).join('');
  return `<div class="panel team-list"><table role="table"><thead role="rowgroup"><tr role="row"><th scope="col">Команда</th><th scope="col">Участников</th>
    <th scope="col">Готово к проверке</th><th scope="col">Без задач</th><th scope="col" aria-label="Действие"></th></tr></thead><tbody role="rowgroup">${body}</tbody></table></div>`;
}

async function openCourse(id, moodleAssignmentId, openTeamProject) {
  const course = courseRole(id);
  const byAssignment = moodleAssignmentId === undefined ? '' : `?moodleAssignmentId=${encodeURIComponent(moodleAssignmentId)}`;
  const rows = await list(`/courses/${encodeURIComponent(id)}/projects${byAssignment}`);
  if (openTeamProject && rows.length === 1) {
    return { redirect: projectPath(rows[0].project.id) };
  }
  if (!openTeamProject && moodleAssignmentId !== undefined && course?.role === 'student' && rows.length) {
    return { redirect: projectPath(rows[0].project.id) };
  }
  if (!openTeamProject && moodleAssignmentId !== undefined) {
    const assignment = rows[0]?.project.assignment ??
      await api(`/courses/${encodeURIComponent(id)}/assignments/${encodeURIComponent(moodleAssignmentId)}`);
    const body = course?.role === 'student'
      ? sourcePanel(assignment) + `<div class="actions">${button('Создать команду', 'create-team', { primary: true })}</div>`
      : teamTable(rows);
    return {
      courseId: id,
      assignment,
      hasProjects: rows.length > 0,
      body: back(coursePath(id), 'Курс') +
        heading(course?.title || 'Курс', `Задание: ${assignment.title} · срок ${day(assignment.dueAt)}`) + body,
    };
  }
  const groups = new Map();
  for (const row of rows) {
    const assignmentId = row.project.assignment.moodleAssignmentId;
    if (!groups.has(assignmentId)) groups.set(assignmentId, []);
    groups.get(assignmentId).push(row);
  }
  const body = [...groups.values()].map(group => {
    const assignment = group[0].project.assignment;
    return `<section class="course-assignment"><h2>${escape(assignment.title)}</h2>
      <p class="sub">Срок сдачи ${day(assignment.dueAt)}</p>${teamTable(group, openTeamProject)}</section>`;
  }).join('');
  return {
    courseId: id, choosingProject: openTeamProject,
    hasProjects: rows.length > 0,
    body: (openTeamProject ? back('#/projects', 'Все проекты команд') : back('#/teams', 'Выбрать другой курс')) +
      (openTeamProject ? heading('Проекты курса', course?.title) : heading(course?.title || 'Команды курса')) +
      (body || empty('В этом курсе пока нет проектов.')),
  };
}

function createTeam(courseId, assignment) {
  openDialog('Создать команду',
    `<p class="note">${escape(assignment.title)}</p><form>${field('Название команды', 'teamName', '', 'maxlength="200" required')}</form>`,
    async input => {
      const project = await api('/projects', 'POST', {
        courseId, moodleAssignmentId: assignment.moodleAssignmentId, teamName: input.teamName,
      });
      location.hash = projectPath(project.id);
    }, { label: 'Создать команду' });
}

function sourcePanel(assignment, canSync = false) {
  const synced = assignment.lastSyncedAt ? ` · Обновлено ${date(assignment.lastSyncedAt)}` : '';
  return `<div class="panel source row">
    <div><h2>Исходное задание Moodle</h2>
    <p class="sub">${escape(assignment.description || 'Описание в Moodle пока недоступно.')}</p>
    <p class="note">Срок Moodle: ${day(assignment.dueAt)} · Редакция ${assignment.revision}${synced}</p></div>
    <div class="actions source-actions">
      ${canSync ? button('Обновить из Moodle', 'sync') : ''}
      <a class="button" href="${escape(assignment.sourceUrl)}" target="_blank" rel="noopener noreferrer">Открыть в Moodle ↗</a>
    </div></div>`;
}

function workflowActions(project, canSync) {
  const actions = (demo && canSync ? button('Показать отказ Moodle', 'demo-failure') : '') +
    (project.canCoordinate ? button('Пригласить участника', 'invite') : '');
  return actions ? `<div class="actions">${actions}</div>` : '';
}

function requirementCard(row, state, taskMap) {
  const linked = row.taskIds.map(id => taskMap.get(id)).filter(Boolean);
  return `<div class="panel requirement" id="requirement-${row.id}">
    <div><span class="note">${escape(row.code)}</span><h3>${escape(row.text)}</h3>
      <p class="note">${linked.length ? linked.map(task =>
        `<button class="text-button" type="button" data-action="task" data-id="${task.id}">${escape(task.code)} · ${escape(task.title)}</button>`
      ).join(', ') : 'Нет связанных задач'}</p></div>
    <div class="requirement-actions"><span class="status" data-state="${escape(state)}">${readinessLabels[state]}</span>
      ${button('Подробнее →', 'requirement-detail', { id: row.id })}</div>
  </div>`;
}

async function requirements(project, writable) {
  const [rows, summary, tasks] = await Promise.all([
    list(`/projects/${project.id}/requirements`), api(`/projects/${project.id}/readiness`),
    list(`/projects/${project.id}/tasks`),
  ]);
  const states = new Map(summary.items.map(row => [row.requirementId, row.state]));
  const taskMap = new Map(tasks.map(task => [task.id, task]));
  const cards = rows.map(row => requirementCard(row, states.get(row.id), taskMap)).join('');
  return `<div class="row"><p class="note">${amount(rows.length, { one: 'требование', few: 'требования', many: 'требований', other: 'требования' })} · выделены из задания вручную</p>
    ${writable ? button('Добавить требование', 'requirement-new', { primary: true }) : ''}</div>
    ${cards || empty('Выделите первое требование из задания Moodle.')}`;
}

async function board(project, writable, mine) {
  const [tasks, requirementsList] = await Promise.all([
    list(`/projects/${project.id}/tasks${mine ? '?assignee=me' : ''}`),
    list(`/projects/${project.id}/requirements`),
  ]);
  const members = new Map(project.members.map(row => [row.id, row.fullName]));
  const requirementCodes = new Map(requirementsList.map(row => [row.id, row.code]));
  const columns = Object.entries(statusLabels).map(([status, label]) => {
    const rows = tasks.filter(task => task.status === status);
    const cards = rows.map(task => {
      const extra = task.requirementIds.map(id => requirementCodes.get(id)).filter(Boolean);
      if (task.parentId) extra.push('Подзадача');
      return `<button class="panel task" type="button" data-action="task" data-id="${task.id}">
        <small>${escape([task.code, ...extra].join(' · '))}</small><strong>${escape(task.title)}</strong>
        <small>${escape(members.get(task.assigneeId) || 'Без ответственного')}${task.dueAt ? ` · до ${day(task.dueAt).slice(0, 5)}` : ''}</small>
      </button>`;
    }).join('');
    return `<section class="panel column" data-status="${status}"><h2>${label} · ${rows.length}</h2>${cards || '<p class="note">Задач нет</p>'}</section>`;
  }).join('');
  return `<div class="row">${writable ? `<label class="note"><input type="checkbox" id="mine-filter" ${mine ? 'checked' : ''}>
    Только мои задачи (${escape(me.user.fullName.split(' ')[0])})</label>
    ${button('Добавить задачу', 'task-new', { primary: true })}` : ''}</div>
    <div class="board">${columns}</div>`;
}

async function readiness(project, state) {
  const [summary, tasks] = await Promise.all([
    api(`/projects/${project.id}/readiness`), list(`/projects/${project.id}/tasks`),
  ]);
  const filter = Object.hasOwn(readinessLabels, state) ? state : null;
  const taskMap = new Map(tasks.map(task => [task.id, task]));
  const items = summary.items.filter(row => !filter || row.state === filter);
  const stats = Object.entries(readinessLabels).map(([key, label]) =>
    `<a class="panel stat" data-state="${key}" href="${projectPath(project.id, filter === key ? 'readiness' : `readiness/${key}`)}"
      ${filter === key ? 'aria-current="true"' : ''}><strong>${summary.counts[key]}</strong>${label}</a>`).join('');
  const cards = items.map(row => requirementCard({ ...row, id: row.requirementId }, row.state, taskMap)).join('');
  return `<div class="stats">${stats}</div><section><h2>Покрытие требований</h2>
    ${cards || empty(filter ? 'В этом состоянии нет требований.' : 'Требования пока не добавлены.')}</section>`;
}

async function openProject(id, tab, subpage) {
  const project = await api(`/projects/${encodeURIComponent(id)}`);
  const writable = courseRole(project.assignment.courseId)?.role === 'student';
  const canSync = project.canCoordinate || !writable;
  const active = Object.hasOwn(tabs, tab) ? tab : 'requirements';
  if (tab === 'moodle-unavailable') {
    return { project, courseId: project.assignment.courseId, outage: true };
  }
  const navigation = Object.entries(tabs).map(([key, label]) =>
    `<a role="tab" aria-selected="${key === active}" ${key === active ? 'aria-current="page"' : ''}
      href="${projectPath(project.id, key)}">${label}</a>`).join('');
  const warning = project.reviewedRevision !== project.assignment.revision
    ? `<div class="notice row">Требуется сверка новой редакции задания.
        ${project.canCoordinate ? button('Подтвердить сверку', 'review') : ''}</div>` : '';
  let details;
  if (active === 'board') details = await board(project, writable, subpage === 'mine');
  else if (active === 'readiness') details = await readiness(project, subpage);
  else details = await requirements(project, writable);
  return {
    project, courseId: project.assignment.courseId, active,
    body: projectTitle(project) + sourcePanel(project.assignment, canSync) + warning +
      `<nav class="tabs" role="tablist" aria-label="Разделы проекта">${navigation}</nav>` +
      details + workflowActions(project, canSync) + (active === 'readiness' ?
        `<div><a class="back" href="/api/v1/projects/${project.id}/export.csv">Скачать CSV</a></div>` : ''),
  };
}

function localDate(iso) {
  if (!iso) return '';
  const parsed = new Date(iso);
  return new Date(parsed.valueOf() - parsed.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function taskComment(project, row) {
  const member = project.members.find(person => person.id === row.authorId);
  return `<p><small>${escape(member?.fullName || 'Участник команды')} · ${date(row.createdAt)}</small><br>${escape(row.body)}</p>`;
}

async function taskDialog(taskId) {
  const project = selectedProject;
  const [task, requirementsList, comments] = await Promise.all([
    api(`/tasks/${taskId}`), list(`/projects/${project.id}/requirements`), api(`/tasks/${taskId}/comments`),
  ]);
  const writable = courseRole(project.assignment.courseId)?.role === 'student';
  const members = option('', 'Не назначен') +
    project.members.map(row => option(row.id, row.fullName, row.id === task.assigneeId)).join('');
  const statuses = Object.entries(statusLabels).map(([key, label]) => option(key, label, key === task.status)).join('');
  const controls = writable
    ? field('Название', 'title', task.title, 'maxlength="200" required') + `<div class="field-row">
      <label class="field"><strong>Ответственный</strong><select class="field-box" name="assignee" ${project.canCoordinate ? '' : 'disabled'}>${members}</select></label>
      <label class="field"><strong>Статус</strong><select class="field-box" name="status">${statuses}</select></label></div>` +
      field('Срок задачи', 'due', localDate(task.dueAt), 'type="datetime-local"') +
      field('Ссылка на результат', 'resultUrl', '', 'type="url" maxlength="2000" placeholder="https://…"')
    : `<p>${escape(task.title)}</p><p>Ответственный: ${escape(project.members.find(row => row.id === task.assigneeId)?.fullName || 'Не назначен')}</p>
      <p>Статус: ${statusLabels[task.status]}</p><p>Срок задачи: ${date(task.dueAt)}</p>`;
  const choices = requirementsList.map(row => `<label><input type="checkbox" data-link="${row.id}"
    ${task.requirementIds.includes(row.id) ? 'checked' : ''} ${writable ? '' : 'disabled'}>
    ${escape(row.code)} · ${escape(row.text)}</label>`).join('');
  const related = `<fieldset class="panel field-group"><legend>Связанные требования</legend>
    ${choices || 'Требований пока нет.'}</fieldset>`;
  const links = task.resultLinks.map(link => `<li><a href="${escape(link.url)}" target="_blank" rel="noopener noreferrer">${escape(link.url)}</a>
    ${writable ? `<button type="button" class="text-button" data-delete-link="${link.id}">Удалить</button>` : ''}</li>`).join('');
  const commentsHtml = comments.items.map(row => taskComment(project, row)).join('');
  const extras = `<details class="extras"><summary>Описание, ссылки и комментарии</summary>
    ${writable ? area('Описание', 'description', task.description) : `<p>${escape(task.description)}</p>`}
    ${links ? `<ul class="link-list">${links}</ul>` : '<p class="note">Ссылок пока нет.</p>'}
    <div id="task-comments">${commentsHtml}</div>
    ${writable ? `${area('Комментарий', 'comment')}<div class="actions">
      <button class="button" type="button" data-add-comment>Опубликовать</button>
      <button class="button" type="button" data-subtask>Добавить подзадачу</button></div>` : ''}
  </details>`;
  const body = `<p class="note">${escape(project.assignment.title)}</p>
    <div class="fields">${controls}${related}${extras}</div><p role="alert" id="task-error"></p>`;
  openDialog(`Задача ${task.code}`, writable ? `<form>${body}</form>` : body, writable ? async input => {
    const patch = {
      version: task.version, title: input.title, description: input.description, status: input.status,
      dueAt: input.due ? new Date(input.due).toISOString() : null,
    };
    if (project.canCoordinate) patch.assigneeId = input.assignee || null;
    if (input.resultUrl.trim()) patch.resultUrl = input.resultUrl.trim();
    await api(`/tasks/${task.id}`, 'PATCH', patch);
    toast('Задача сохранена');
    await render();
  } : null, { label: 'Сохранить задачу' });
  if (writable) bindTaskActions(task, project);
}

function bindTaskActions(task, project) {
  const error = document.querySelector('#task-error');
  const apply = async (control, action) => {
    control.disabled = true;
    try {
      await action();
      error.textContent = '';
      await render();
    } catch (issue) {
      if (control.type === 'checkbox') control.checked = !control.checked;
      error.textContent = issue.message;
    } finally {
      control.disabled = false;
    }
  };
  dialogContent.querySelectorAll('[data-link]').forEach(input => input.addEventListener('change', () => {
    void apply(input, () => api(`/requirements/${input.dataset.link}/tasks/${task.id}`, input.checked ? 'PUT' : 'DELETE'));
  }));
  dialogContent.querySelectorAll('[data-delete-link]').forEach(control => control.addEventListener('click', () => {
    void apply(control, async () => {
      await api(`/result-links/${control.dataset.deleteLink}`, 'DELETE');
      const item = control.closest('li');
      const links = item.parentElement;
      item.remove();
      if (!links.children.length) {
        links.insertAdjacentHTML('afterend', '<p class="note">Ссылок пока нет.</p>');
        links.remove();
      }
    });
  }));
  dialogContent.querySelector('[data-add-comment]').addEventListener('click', event => {
    const comments = dialogContent.querySelector('#task-comments');
    const input = dialogContent.querySelector('[name="comment"]');
    const body = input.value;
    void apply(event.currentTarget, async () => {
      const comment = await api(`/tasks/${task.id}/comments`, 'POST', { body });
      comments.insertAdjacentHTML('beforeend', taskComment(project, comment));
      if (input.value === body) input.value = '';
    });
  });
  dialogContent.querySelector('[data-subtask]').addEventListener('click', () => createTask(task.id));
}

function createTask(parentId = null) {
  const project = selectedProject;
  openDialog(parentId ? 'Новая подзадача' : 'Новая задача',
    `<form>${field('Название', 'title', '', 'maxlength="200" required')}${area('Описание', 'description')}</form>`,
    async input => {
      await api(`/projects/${project.id}/tasks`, 'POST', { ...input, parentId });
      toast('Задача создана');
      await render();
    }, { label: 'Создать' });
}

async function requirementDetails(id) {
  const project = selectedProject;
  const row = await api(`/requirements/${id}`);
  const writable = courseRole(project.assignment.courseId)?.role === 'student';
  const tasks = await list(`/projects/${project.id}/tasks`);
  const linked = tasks.filter(task => row.taskIds.includes(task.id));
  const items = linked.map(task => `<li>${button(escape(task.title), 'task', { id: task.id })}</li>`).join('');
  const action = writable ? button('Изменить требование', 'requirement-edit', { id, primary: true }) : '';
  openDialog(`Требование ${row.code}`, `<p class="requirement-text">${escape(row.text)}</p>
    <section>
      <h3>Связанные задачи</h3>
      ${items ? `<ul class="requirement-tasks">${items}</ul>` : '<p class="note">Нет связанных задач</p>'}
    </section>`, undefined, { action });
}

async function editRequirement(id) {
  const project = selectedProject;
  const seen = await list(`/projects/${project.id}/requirements`);
  const row = seen.find(item => item.id === id);
  const next = Math.max(0, ...seen.map(item => Number(/^R-(\d+)$/.exec(item.code)?.[1] ?? 0))) + 1;
  const code = row ? '' : field('Код', 'code', `R-${String(next).padStart(2, '0')}`, 'maxlength="20" required');
  openDialog(row ? 'Изменить требование' : 'Новое требование',
    `<form>${code}${area('Текст требования', 'text', row?.text, true)}</form>`, async input => {
      const path = row ? `/requirements/${row.id}` : `/projects/${project.id}/requirements`;
      await api(path, row ? 'PATCH' : 'POST', input);
      toast('Требование сохранено');
      await render();
    });
}

async function settings() {
  const id = me.adminConnectionIds[0];
  if (!id) return empty('Настройки доступны администратору установки.');
  settingsConnection = await api(`/connections/${id}`);
  const label = (name, key) => field(name, key, settingsConnection[key], 'required');
  const registration = demo ? '' : `<details class="extras"><summary>Параметры LTI</summary>
    ${label('Issuer', 'issuer')}${label('JWKS URL', 'jwksUrl')}${label('Authorization URL', 'authUrl')}</details>`;
  return heading('Подключение Moodle', 'Параметры регистрации внешнего инструмента в учебной установке.') +
    `<form id="connection-form" class="panel settings"><h2>Moodle университета</h2><div class="fields">
      ${label('Адрес Moodle', 'baseUrl')}
      <div class="field-row">${label('Client ID', 'clientId')}${label('Deployment ID', 'deploymentId')}</div>
      ${field(demo ? 'Сервисный секрет · только заглушка' : 'Сервисный секрет', 'serviceSecret', '',
          `type="password" autocomplete="new-password" ${demo ? 'placeholder="Не вводите настоящий токен"' : ''}`)}
      ${registration}</div>
      <div class="actions">${button('Проверить подключение', 'check-connection', { id })}
        <button class="button primary" type="submit">Сохранить настройки</button></div>
      <p role="status" id="connection-status"></p></form>`;
}

function invitationDialog(token) {
  openDialog('Принять приглашение', '<form><p>Подтвердите вступление в команду проекта.</p></form>', async () => {
    const joined = await api('/invitations/accept', 'POST', { token });
    sessionStorage.removeItem('studytask-pending-invitation');
    toast('Вы вступили в команду');
    location.hash = projectPath(joined.projectId);
  }, { label: 'Принять приглашение' });
}

function outageBody(project) {
  const lastSynced = failure?.projectId === project.id ? failure.lastSyncedAt : project.assignment.lastSyncedAt;
  return `${back(projectPath(project.id), 'Проект команды')}
    <h1>Moodle недоступен</h1><p class="sub">Не удалось обновить исходное задание.</p>
    <div class="panel">Последняя успешная синхронизация: ${date(lastSynced)}</div>
    <div class="actions">${button('Повторить', 'sync', { primary: true })}
    <a class="button" href="${projectPath(project.id, 'board')}">Продолжить работу</a></div>
    <p id="sync-error" class="error" role="alert"></p>`;
}

function navigation(section, context) {
  const { courseId, assignment, project, choosingProject, hasProjects } = context;
  const course = courseRole(courseId);
  const projectTarget = project || choosingProject ? location.hash :
    hasProjects && courseId ? projectInCoursePath(courseId, assignment?.moodleAssignmentId) : '#/projects';
  const entries = {
    'courses-nav': ['#/courses', section === 'courses'],
    'teams-nav': [courseId && (!assignment || hasProjects) ? coursePath(courseId) : '#/teams',
      section === 'teams' || (section === 'course' && !choosingProject)],
    'project-nav': [projectTarget, section === 'projects' || Boolean(project || choosingProject)],
    'settings-nav': ['#/settings', section === 'settings'],
  };
  for (const [id, [href, active]] of Object.entries(entries)) {
    const link = document.querySelector(`#${id} a`);
    link.href = href;
    if (active) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  document.querySelector('#settings-nav').hidden = !me?.adminConnectionIds.length;
  const profile = document.querySelector('#profile');
  profile.hidden = !me;
  const role = course?.role ?? me?.courseRoles[0]?.role;
  const label = section === 'settings' && me?.adminConnectionIds.length ? 'Администратор' :
    role === 'teacher' ? 'Преподаватель' : project?.canCoordinate ? 'Координатор' : role === 'student' ? 'Студент' : 'Администратор';
  if (me) profile.textContent = `${label} · ${me.user.fullName}`;
  document.querySelector('#breadcrumb').textContent =
    section === 'project' && project ? `${course?.title || 'Курс'} / ${project.team.name}` :
    section === 'course' ? `${course?.title || 'Курс'} / ${choosingProject ? 'Проекты' : 'Команды'}` :
    section === 'settings' ? 'Настройки / Moodle' : 'Курсы';
  document.querySelectorAll('[data-demo]').forEach(row => { row.hidden = !demo; });
  const demoRole = document.querySelector('#demo-role');
  demoRole.value = !me ? '' : label === 'Преподаватель' ? 'teacher' : label === 'Администратор' ? 'admin' :
    me.user.fullName.startsWith('Анна') ? 'other-team' :
    project?.canCoordinate || me.user.fullName.startsWith('Михаил') ? 'coordinator' : 'student';
}

async function render() {
  const route = ++lastRoute;
  const [section = 'courses', id, tab, subpage] = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  let context = {};
  if (!me) {
    if (section === 'invite' && invitationPattern.test(id)) sessionStorage.setItem('studytask-pending-invitation', id);
    context.body = heading(section === 'error' ? 'Запуск не подтверждён' : 'Вход через Moodle',
      'Откройте внешний инструмент StudyTask в курсе Moodle.') +
      (demo ? '<div><a class="button primary" href="/demo/moodle">Открыть учебный Moodle</a></div>' : '');
  } else {
    try {
      if (section === 'course' && id) {
        const assignmentId = tab === 'assignment' || tab === 'project' ? subpage : undefined;
        context = await openCourse(id, assignmentId, tab === 'project');
      }
      else if (section === 'project' && id) context = await openProject(id, tab, subpage);
      else if (section === 'settings') context.body = await settings();
      else if (section === 'invite') {
        context.body = heading('Приглашение в команду');
        if (invitationPattern.test(id)) context.invitation = id;
        else context.body += empty('Ссылка-приглашение недействительна.');
      } else context.body = await courses(section);
    } catch (error) {
      context.body = heading(error.status === 404 ? 'Объект недоступен' : 'Не удалось открыть страницу') +
        `<div class="notice error" role="alert">${escape(error.message)}</div>${back('#/courses', 'Курсы')}`;
    }
  }
  if (route !== lastRoute) return;
  if (context.redirect) {
    location.replace(context.redirect);
    return;
  }
  if (context.courseId && (!context.assignment || context.hasProjects)) {
    sessionStorage.setItem(navigationKey('course'), context.courseId);
  }
  selectedCourse = context.courseId;
  selectedAssignment = context.assignment;
  selectedProject = context.project;
  currentTab = context.active;
  screen.hidden = Boolean(context.outage);
  syncScreen.hidden = !context.outage;
  if (context.outage) {
    syncScreen.innerHTML = outageBody(selectedProject);
  } else {
    content.innerHTML = '<div id="page-error" hidden role="alert" class="notice error"></div>' + context.body;
    if (section === 'project' && tab === 'requirements' && subpage) {
      document.getElementById(`requirement-${subpage}`)?.scrollIntoView({ block: 'center' });
    }
  }
  navigation(section, context);
  if (context.invitation && !modal.open) invitationDialog(context.invitation);
}

async function syncProject(project, simulate = false) {
  try {
    if (simulate) await request('/demo/moodle/next-sync-fails', 'POST');
    await api(`/assignments/${project.assignment.id}/sync`, 'POST');
    toast('Данные Moodle обновлены');
    if (!syncScreen.hidden) {
      const returnTab = failure?.projectId === project.id ? failure.tab : 'requirements';
      failure = undefined;
      location.hash = projectPath(project.id, returnTab);
    } else await render();
  } catch (error) {
    if (error.status !== 503) throw error;
    if (syncScreen.hidden) {
      failure = {
        projectId: project.id, tab: currentTab || 'requirements',
        lastSyncedAt: error.details?.lastSyncedAt || project.assignment.lastSyncedAt,
      };
      location.hash = projectPath(project.id, 'moodle-unavailable');
    } else document.querySelector('#sync-error').textContent = error.message;
  }
}

async function handleAction(event) {
  const control = event.target.closest('button[data-action]');
  if (!control) return;
  control.disabled = true;
  const errorBox = document.querySelector('#page-error');
  if (errorBox) errorBox.hidden = true;
  const project = selectedProject;
  try {
    switch (control.dataset.action) {
      case 'create-team': createTeam(selectedCourse, selectedAssignment); break;
      case 'task': await taskDialog(control.dataset.id); break;
      case 'task-new': createTask(); break;
      case 'requirement-new': await editRequirement(); break;
      case 'requirement-detail': await requirementDetails(control.dataset.id); break;
      case 'requirement-edit': await editRequirement(control.dataset.id); break;
      case 'sync': await syncProject(project); break;
      case 'demo-failure': await syncProject(project, true); break;
      case 'review':
        await api(`/projects/${project.id}/review`, 'POST', { revision: project.assignment.revision });
        await render();
        break;
      case 'check-connection':
        await api(`/connections/${control.dataset.id}/check`, 'POST');
        document.querySelector('#connection-status').textContent = 'Подключение доступно.';
        break;
      case 'invite': {
        const invitation = await api(`/projects/${project.id}/invitations`, 'POST',
          { expiresAt: new Date(Date.now() + 24 * 3600 * 1000).toISOString() });
        const url = `${location.origin}/#/invite/${invitation.token}`;
        openDialog('Приглашение в команду', `<div class="fields">
          <p>Передайте ссылку студенту этого курса.</p>
          ${field('Ссылка для приглашения', 'inviteLink', url, 'readonly')}
          <p class="note">Действительно до ${date(invitation.expiresAt)}.</p></div>`);
        dialogContent.querySelector('[name="inviteLink"]').select();
        break;
      }
    }
  } catch (error) {
    if (!syncScreen.hidden) document.querySelector('#sync-error').textContent = error.message;
    else showError(error);
  } finally {
    control.disabled = false;
  }
}

for (const area of [content, syncScreen, dialogContent]) area.addEventListener('click', event => void handleAction(event));
content.addEventListener('change', event => {
  if (event.target.id === 'mine-filter') {
    location.hash = projectPath(selectedProject.id, event.target.checked ? 'board/mine' : 'board');
  }
});
content.addEventListener('submit', async event => {
  if (event.target.id !== 'connection-form') return;
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.target));
  if (!data.serviceSecret) delete data.serviceSecret;
  const registration = Object.fromEntries(['issuer', 'jwksUrl', 'authUrl'].map(key => [key, settingsConnection[key]]));
  try {
    settingsConnection = await api(`/connections/${settingsConnection.id}`, 'PUT', { ...registration, ...data });
    document.querySelector('#connection-status').textContent = 'Настройки сохранены.';
    event.target.elements.serviceSecret.value = '';
  } catch (error) {
    showError(error);
  }
});
document.querySelector('#demo-role').addEventListener('change', event => {
  if (demo && event.target.value) location.assign(`/demo/moodle/start/${encodeURIComponent(event.target.value)}`);
});
window.addEventListener('hashchange', () => {
  if (modal.open) modal.close();
  window.scrollTo(0, 0);
  void render();
});
try {
  demo = (await api('/ui-config')).demo;
  me = await api('/me');
} catch (error) {
  if (error.status !== 401) toast(error.message);
}
const pendingInvitation = sessionStorage.getItem('studytask-pending-invitation');
if (me && invitationPattern.test(pendingInvitation) && !location.hash.startsWith('#/invite/')) {
  sessionStorage.removeItem('studytask-pending-invitation');
  history.replaceState(null, '', `#/invite/${pendingInvitation}`);
}
await render();
