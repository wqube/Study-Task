const content = document.querySelector('#content');
const modal = document.querySelector('#dialog');
const dialogContent = document.querySelector('#dialog-content');
const statusLabels = { todo: 'К работе', doing: 'В работе', done: 'Готово' };
const readinessLabels = {
  noTasks: 'Без задач', inProgress: 'В работе',
  missingResultLinks: 'Нет подтверждений', ready: 'Готово к проверке',
};
const pillTone = { noTasks: 'orange', inProgress: 'blue', missingResultLinks: 'orange', ready: 'green' };
const dateFormat = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' });
let me;
let demo = false;
let lastRoute = 0;
let toastTimer;
let selectedCourse;
let selectedProject;
const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);
const date = value => value ? dateFormat.format(new Date(value)) : 'Не задан';
const heading = (small, label, subtitle = '', extra = '') => `<div class="title-row">
  <div><span class="eyebrow">${escape(small)}</span><h1>${escape(label)}</h1>${subtitle ? `<p class="muted">${escape(subtitle)}</p>` : ''}</div>${extra}</div>`;
const empty = text => `<div class="card empty">${escape(text)}</div>`;
const option = (value, text, selected = false) =>
  `<option value="${escape(value)}" ${selected ? 'selected' : ''}>${escape(text)}</option>`;
const projectPath = (id, tab = 'overview') => `#/project/${id}/${tab}`;
const coursePath = id => `#/course/${id}`;
const evidenceName = id => escape(me?.user.id === id ? me.user.fullName : 'Участник команды');

async function api(path, method = 'GET', data) {
  const headers = {};
  if (data !== undefined) headers['Content-Type'] = 'application/json';
  if (method !== 'GET') headers['X-CSRF-Token'] = me?.csrfToken ?? '';
  const response = await fetch(`/api/v1${path}`, { method, headers, body: JSON.stringify(data) });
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

async function list(path) {
  const items = [];
  let cursor;
  do {
    const base = path.includes('?') ? '&' : '?';
    const page = await api(cursor ? `${path}${base}cursor=${encodeURIComponent(cursor)}` : path);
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

function message(error) {
  const last = error.details?.lastSyncedAt;
  return `${error.message}${last ? ` Последняя успешная синхронизация: ${date(last)}.` : ''}`;
}

function openDialog(title, inner, submit, label = 'Сохранить') {
  dialogContent.innerHTML = `<h2>${escape(title)}</h2>${inner}`;
  const form = dialogContent.querySelector('form');
  if (form && submit) {
    form.insertAdjacentHTML('beforeend', `<button type="submit" class="primary">${escape(label)}</button>
      <p class="form-errors" role="alert"></p>`);
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const button = form.querySelector('button[type=submit]');
      button.disabled = true;
      try {
        await submit(Object.fromEntries(new FormData(form)));
        modal.close();
      } catch (error) {
        form.querySelector('.form-errors').textContent = message(error);
      } finally {
        button.disabled = false;
      }
    });
  }
  if (!modal.open) modal.showModal();
}

const titleInput = title => `<div class="field"><label for="title">Название</label>
  <input id="title" name="title" value="${escape(title)}" maxlength="200" required></div>`;
const descriptionInput = (label, key, text = '', required = false) => `<div class="field">
  <label for="${key}">${escape(label)}</label><textarea id="${key}" name="${key}" maxlength="4000"
  ${required ? 'required' : ''}>${escape(text)}</textarea></div>`;

async function courses() {
  const rows = await list('/courses');
  const cards = rows.map(course => `<a class="card card-link" href="${coursePath(course.id)}">
    <h2>${escape(course.title)}</h2><span class="muted">Открыть курс →</span></a>`).join('');
  const settings = me.adminConnectionIds.length ? '<a class="button" href="#/settings">Открыть настройки Moodle</a>' : '';
  return heading('Рабочее пространство', 'Курсы') + (cards ? `<div class="grid">${cards}</div>` : empty('В сессии нет доступных курсов.')) + settings;
}

async function courseOverview(id) {
  selectedCourse = id;
  const rows = await list(`/courses/${id}/projects`);
  const role = me.courseRoles.find(item => item.courseId === id)?.role;
  const add = role === 'student' ? '<button data-action="choose" class="primary">Новый проект</button>' : '';
  const course = (await list('/courses')).find(item => item.id === id);
  const links = rows.map(row => `<tr><td><strong>${escape(row.teamName)}</strong>${escape(row.assignmentTitle)}</td>
    <td>${row.counts.noTasks}</td><td>${row.counts.inProgress}</td><td>${row.counts.missingResultLinks}</td><td>${row.counts.ready}</td>
    <td><a href="${projectPath(row.project.id)}">Открыть проект</a></td></tr>`).join('');
  return heading('Курс Moodle', course?.title ?? 'Команды курса', '', add) +
    (links ? `<div class="card table-card"><table><thead><tr><th>Команда и задание</th><th>Без задач</th>
    <th>В работе</th><th>Нет подтверждений</th><th>Готово к проверке</th><th></th></tr></thead><tbody>${links}</tbody></table></div>`
      : empty(role === 'teacher' ? 'В курсе пока нет проектов.' : 'У вашей группы пока нет проектов.'));
}

async function chooseAssignment() {
  const id = selectedCourse;
  const [assignments, teams] = await Promise.all([list(`/courses/${id}/assignments`), list(`/courses/${id}/teams`)]);
  const grouped = assignments.filter(row => row.teamSubmission);
  const individual = assignments.filter(row => !row.teamSubmission);
  const notices = individual.map(row => `<p class="hint">${escape(row.title)} — в Moodle отключена групповая сдача.</p>`).join('');
  if (!grouped.length) {
    openDialog('Новый проект', '<p>В курсе нет заданий с групповой сдачей.</p>' + notices);
    return;
  }
  const teamOptions = teams.map(row => option(row.id, row.name)).join('');
  openDialog('Новый проект', `<form><div class="field"><label for="assignment">Задание из Moodle</label>
    <select id="assignment" name="assignment" required>${grouped.map(row => option(row.moodleAssignmentId, row.title)).join('')}</select></div>
    <div class="field"><label for="team">Группа Moodle</label>
    <select id="team" name="team">${option('', 'Определить по группировке задания')}${teamOptions}</select></div>${notices}</form>`,
  async form => {
    const project = await api('/projects', 'POST', { moodleAssignmentId: Number(form.assignment), teamId: form.team || null });
    location.hash = projectPath(project.id);
  }, 'Создать проект');
}

function stats(summary, projectId, activeState) {
  return `<div class="stats">${Object.entries(readinessLabels).map(([state, name]) => {
    const active = activeState === state;
    const href = projectPath(projectId, active ? 'readiness' : `readiness/${state}`);
    return `<a class="stat" href="${href}" aria-label="${name} · ${summary.counts[state]}" ${active ? 'aria-current="true"' : ''}>
      <strong>${summary.counts[state]}</strong><span>${name}</span></a>`;
  }).join('')}</div>`;
}

function assignmentSource(project, writable, expanded) {
  const assignment = project.assignment;
  const warning = project.reviewedRevision !== assignment.revision ?
    `<div class="notice">Задание обновилось. Сверьте требования с редакцией ${assignment.revision}.
      ${project.canCoordinate ? '<button data-action="review">Подтвердить сверку</button>' : ''}</div>` : '';
  const actions = [
    `<a class="button" href="${escape(assignment.sourceUrl)}" target="_blank" rel="noopener noreferrer">Открыть в Moodle ↗</a>`,
    project.canCoordinate || !writable ? '<button data-action="sync">Обновить из Moodle</button>' : '',
  ].join('');
  return warning + `<section class="card assignment-card">
    <details ${expanded ? 'open' : ''}><summary><h2>Исходное задание Moodle</h2></summary>
      <div class="source source-text">${escape(assignment.description)}</div></details>
    <div class="field-grid"><p>Срок сдачи<br><strong>${date(assignment.dueAt)}</strong></p>
      <p>Крайний срок<br><strong>${date(assignment.cutoffAt)}</strong></p></div>
    <p class="hint">Редакция ${assignment.revision} · Последнее обновление ${date(assignment.lastSyncedAt)}</p>
    <div class="actions">${actions}</div></section>`;
}

function projectOverview(project) {
  const people = project.members.map(row => escape(row.fullName)).join(', ');
  const invite = project.canCoordinate ? '<button data-action="invite">Создать приглашение</button>' : '';
  return `<div class="card"><h2>${escape(project.team.name)}</h2>
    <p>${people || 'Участники появятся после первого входа из Moodle.'}</p>${invite}</div>`;
}

async function requirements(project, writable) {
  const [rows, summary, tasks] = await Promise.all([
    list(`/projects/${project.id}/requirements`), api(`/projects/${project.id}/readiness`),
    list(`/projects/${project.id}/tasks`),
  ]);
  const states = new Map(summary.items.map(row => [row.requirementId, row.state]));
  const actions = writable ? '<button data-action="requirement-new" class="primary">Добавить требование</button>' : '';
  const html = rows.map(row => `<div class="requirement" id="requirement-${row.id}">
    <div class="row"><strong>${escape(row.code)} · ${escape(row.text)}</strong>
      <span class="pill ${pillTone[states.get(row.id)]}">${readinessLabels[states.get(row.id)]}</span></div>
    <p>${row.taskIds.length ? 'Связанные задачи: ' + row.taskIds.map(id => {
      const task = tasks.find(item => item.id === id);
      return task ? `<button type="button" class="quiet" data-action="task" data-id="${id}">${escape(task.code)} · ${escape(task.title)}</button>` : '';
    }).join(' ') : 'Нет связанных задач'}</p>
    ${writable ? `<button data-action="requirement-edit" data-id="${row.id}">Изменить</button>` : ''}</div>`).join('');
  return { html: `<div class="actions actions-block">${actions}</div>${html || empty('Выделите первое требование из задания Moodle.')}`, rows };
}

async function board(project, writable, mine) {
  const rows = await list(`/projects/${project.id}/tasks${mine ? '?assignee=me' : ''}`);
  const members = new Map(project.members.map(row => [row.id, row.fullName]));
  const columns = Object.entries(statusLabels).map(([status, label]) => {
    const visible = rows.filter(row => row.status === status);
    const cards = visible.map(task => `<button class="task" data-action="task" data-id="${task.id}">
      <span class="pill">${escape(task.code)}${task.parentId ? ' · Подзадача' : ''}</span><strong>${escape(task.title)}</strong>
      <span class="task-foot"><span>${escape(members.get(task.assigneeId) ?? 'Без ответственного')}</span>
      <span>Ссылки: ${task.resultLinks.length}</span></span></button>`).join('');
    return `<section class="column"><h3>${label}<span>${visible.length}</span></h3>${cards || '<p class="hint">Нет задач</p>'}</section>`;
  }).join('');
  return `<div class="actions actions-block">
    ${writable ? '<button class="primary" data-action="task-new">Добавить задачу</button>' : ''}
    ${writable ? `<a class="button" href="${projectPath(project.id, mine ? 'board' : 'board/mine')}">${mine ? 'Все задачи' : 'Мои задачи'}</a>` : ''}</div>
    <div class="board">${columns}</div>`;
}

async function readiness(project, state) {
  const summary = await api(`/projects/${project.id}/readiness`);
  const activeState = Object.hasOwn(readinessLabels, state) ? state : null;
  const items = activeState ? summary.items.filter(row => row.state === activeState) : summary.items;
  const rows = items.map(row => `<tr><td><a href="${projectPath(project.id, 'requirements/' + row.requirementId)}">
    ${escape(row.code)} · ${escape(row.text)}</a></td>
    <td><span class="pill ${pillTone[row.state]}">${readinessLabels[row.state]}</span></td><td>${row.taskIds.length}</td></tr>`).join('');
  const notice = summary.needsReview ? '<div class="notice">Требуется сверка новой редакции задания.</div>' : '';
  return `${notice}${stats(summary, project.id, activeState)}<p class="actions">
    <a class="button" href="/api/v1/projects/${project.id}/export.csv">Скачать CSV</a>
    ${activeState ? `<a class="button" href="${projectPath(project.id, 'readiness')}">Все требования</a>` : ''}</p>
    ${rows ? `<div class="card table-card"><table><thead><tr><th>Требование</th><th>Состояние</th><th>Задач</th></tr></thead>
      <tbody>${rows}</tbody></table></div>` : empty(activeState ? 'В этом состоянии нет требований.' : 'Требования пока не добавлены.')}`;
}

async function openProject(id, tab = 'overview', subpage) {
  const project = await api(`/projects/${id}`);
  selectedProject = project;
  selectedCourse = project.assignment.courseId;
  const writable = me.courseRoles.find(row => row.courseId === selectedCourse)?.role === 'student';
  const tabs = Object.entries({ overview: 'Обзор', requirements: 'Требования', board: 'Доска', readiness: 'Готовность' });
  const navigation = tabs.map(([key, label]) => `<a role="tab" aria-selected="${key === tab}" href="${projectPath(id, key)}">${label}</a>`).join('');
  let details;
  if (tab === 'requirements') details = (await requirements(project, writable)).html;
  else if (tab === 'board') details = await board(project, writable, subpage === 'mine');
  else if (tab === 'readiness') details = await readiness(project, subpage);
  else details = projectOverview(project);
  return heading(project.team.name, project.assignment.title) + assignmentSource(project, writable, tab === 'overview') +
    `<nav class="tabs" role="tablist" aria-label="Разделы проекта">${navigation}</nav>${details}`;
}

async function taskDialog(taskId) {
  const project = selectedProject;
  const [task, requirementsList, comments] = await Promise.all([
    api(`/tasks/${taskId}`), list(`/projects/${project.id}/requirements`),
    api(`/tasks/${taskId}/comments`),
  ]);
  const readOnly = me.courseRoles.find(row => row.courseId === project.assignment.courseId)?.role !== 'student';
  const members = option('', 'Не назначен') + project.members.map(row => option(row.id, row.fullName, task.assigneeId === row.id)).join('');
  const choices = requirementsList.map(row => `<label class="check">
    <input type="checkbox" data-link="${row.id}" ${task.requirementIds.includes(row.id) ? 'checked' : ''} ${readOnly ? 'disabled' : ''}>
    ${escape(row.code)} · ${escape(row.text)}</label>`).join('');
  const links = task.resultLinks.map(link => `<li><a href="${escape(link.url)}" target="_blank" rel="noopener noreferrer">${escape(link.url)}</a>
    ${readOnly ? '' : `<button type="button" class="quiet" data-delete-link="${link.id}">Удалить</button>`}</li>`).join('');
  const related = `<fieldset class="related-requirements"><legend>Связанные требования</legend>${choices || 'Требований пока нет.'}</fieldset>`;
  const controls = readOnly ? `<p>${escape(task.description)}</p><p>Статус: ${statusLabels[task.status]}</p>
      <p>Срок задачи: ${date(task.dueAt)}</p><p>Ответственный: ${escape(project.members.find(row => row.id === task.assigneeId)?.fullName ?? 'Не назначен')}</p>`
    : `<form>${titleInput(task.title)}${descriptionInput('Описание', 'description', task.description)}
      <div class="field-grid"><div class="field"><label for="status">Статус</label><select id="status" name="status">
      ${Object.entries(statusLabels).map(([key, label]) => option(key, label, key === task.status)).join('')}</select></div>
      <div class="field"><label for="assignee">Ответственный</label><select id="assignee" name="assignee" ${project.canCoordinate ? '' : 'disabled'}>${members}</select></div></div>
      <div class="field"><label for="due">Срок задачи</label><input id="due" name="due" type="datetime-local" value="${localDate(task.dueAt)}"></div></form>`;
  openDialog(`${task.code} · ${task.title}`, controls + related + `
    <section><h3>Ссылки на результаты</h3><ul class="link-list">${links || '<li>Ссылок пока нет.</li>'}</ul>
    ${readOnly ? '' : '<div class="actions"><input aria-label="Ссылка на результат" id="result-url" type="url" placeholder="https://…"><button type="button" data-add-link>Добавить ссылку</button></div>'}</section>
    <section class="task-extras"><h3>Комментарии</h3>${comments.items.map(row => `<p><small>${evidenceName(row.authorId)} · ${date(row.createdAt)}</small><br>${escape(row.body)}</p>`).join('')}
    ${readOnly ? '' : '<div class="field"><label for="comment">Комментарий</label><textarea id="comment" maxlength="4000"></textarea><button type="button" data-add-comment>Опубликовать</button></div><button type="button" data-subtask>Добавить подзадачу</button>'}</section>
    <p role="alert" id="task-error"></p>`, readOnly ? null : async form => {
    const patch = { version: task.version, title: form.title, description: form.description, status: form.status,
      dueAt: form.due ? new Date(form.due).toISOString() : null };
    if (project.canCoordinate) patch.assigneeId = form.assignee || null;
    await api(`/tasks/${task.id}`, 'PATCH', patch);
    toast('Задача сохранена');
    void render();
  });
  if (!readOnly) bindTaskActions(task);
}

function localDate(iso) {
  if (!iso) return '';
  const parsed = new Date(iso);
  return new Date(parsed.valueOf() - parsed.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function bindTaskActions(task) {
  const error = document.querySelector('#task-error');
  const apply = async (event, action, reload = false) => {
    const control = event.currentTarget;
    control.disabled = true;
    try {
      await action();
      if (reload) await taskDialog(task.id);
      else error.textContent = '';
      void render();
    } catch (issue) {
      if (control.type === 'checkbox') control.checked = !control.checked;
      error.textContent = message(issue);
    } finally {
      control.disabled = false;
    }
  };
  dialogContent.querySelectorAll('[data-link]').forEach(input => input.addEventListener('change', event => {
    void apply(event, () => api(`/requirements/${input.dataset.link}/tasks/${task.id}`, input.checked ? 'PUT' : 'DELETE'));
  }));
  dialogContent.querySelectorAll('[data-delete-link]').forEach(button => button.addEventListener('click', event => {
    void apply(event, () => api(`/result-links/${button.dataset.deleteLink}`, 'DELETE'), true);
  }));
  dialogContent.querySelector('[data-add-link]').addEventListener('click', event => {
    const url = dialogContent.querySelector('#result-url').value;
    void apply(event, () => api(`/tasks/${task.id}/result-links`, 'POST', { url }), true);
  });
  dialogContent.querySelector('[data-add-comment]').addEventListener('click', event => {
    const body = dialogContent.querySelector('#comment').value;
    void apply(event, () => api(`/tasks/${task.id}/comments`, 'POST', { body }), true);
  });
  dialogContent.querySelector('[data-subtask]').addEventListener('click', () => createTask(task.id));
}

function createTask(parentId = null) {
  openDialog(parentId ? 'Новая подзадача' : 'Новая задача',
    `<form>${titleInput('')}${descriptionInput('Описание', 'description')}</form>`, async form => {
      await api(`/projects/${selectedProject.id}/tasks`, 'POST', { title: form.title, description: form.description, parentId });
      toast('Задача создана');
      void render();
    }, 'Создать');
}

async function editRequirement(id) {
  const project = selectedProject;
  const seen = await list(`/projects/${project.id}/requirements`);
  const row = seen.find(item => item.id === id);
  const next = Math.max(0, ...seen.map(item => Number(/^R-(\d+)$/.exec(item.code)?.[1] ?? 0))) + 1;
  const input = row ? '' : `<div class="field"><label for="code">Код</label>
    <input id="code" name="code" maxlength="20" value="R-${String(next).padStart(2, '0')}" required></div>`;
  openDialog(row ? 'Изменить требование' : 'Новое требование',
    `<form>${input}${descriptionInput('Текст требования', 'text', row?.text, true)}</form>`, async form => {
      const path = row ? `/requirements/${row.id}` : `/projects/${project.id}/requirements`;
      await api(path, row ? 'PATCH' : 'POST', form);
      toast('Требование сохранено');
      void render();
    });
}

async function settings() {
  const id = me.adminConnectionIds[0];
  if (!id) return empty('Настройки доступны администратору установки.');
  const connection = await api(`/connections/${id}`);
  const labels = { baseUrl: 'Адрес Moodle', issuer: 'Issuer', clientId: 'Client ID', deploymentId: 'Deployment ID', jwksUrl: 'JWKS URL', authUrl: 'Authorization URL' };
  const fields = Object.entries(labels).map(([key, label]) => `<div class="field"><label for="${key}">${label}</label>
    <input id="${key}" name="${key}" value="${escape(connection[key])}" required></div>`).join('');
  return heading('Администрирование', 'Настройки Moodle') + `<form id="connection-form" class="card settings" data-id="${id}">
    ${fields}<div class="field"><label for="serviceSecret">Токен Web Services</label>
      <input id="serviceSecret" name="serviceSecret" type="password" autocomplete="new-password"></div>
    <div class="actions"><button class="primary" type="submit">Сохранить</button><button data-action="check-connection" data-id="${id}" type="button">Проверить подключение</button></div>
    <p role="status" id="connection-status"></p></form>`;
}

async function render() {
  const route = ++lastRoute;
  const [section, id, tab, subpage] = location.hash.replace(/^#\/?/, '').split('/');
  let html;
  if (!me) {
    const title = section === 'error' ? 'Запуск не подтверждён' : 'Вход через Moodle';
    html = heading('StudyTask', title, 'Откройте внешний инструмент StudyTask в курсе Moodle.') +
      (demo ? '<a class="button primary" href="/demo/moodle">Открыть учебный Moodle</a>' : '');
  } else {
    try {
      if (section === 'course' && id) html = await courseOverview(id);
      else if (section === 'project' && id) html = await openProject(id, tab, subpage);
      else if (section === 'settings') html = await settings();
      else if (section === 'invite') {
        html = heading('Команда', 'Принять приглашение') + `<form id="invitation-form" class="card settings">
          <div class="field"><label for="invite-token">Токен приглашения</label><input id="invite-token" name="token" value="${escape(id)}" required></div>
          <button type="submit" class="primary">Подтвердить</button></form>`;
      } else html = await courses();
    } catch (error) {
      html = heading('StudyTask', error.status === 404 ? 'Объект недоступен' : 'Не удалось открыть страницу') +
        `<div class="notice error" role="alert">${escape(message(error))}</div><a href="#/courses">К курсам</a>`;
    }
  }
  if (route !== lastRoute) return;
  content.innerHTML = '<div id="page-error" hidden role="alert" class="notice error"></div>' + html;
  const teamsNav = document.querySelector('#teams-nav');
  teamsNav.hidden = !selectedCourse;
  if (selectedCourse) teamsNav.href = coursePath(selectedCourse);
  const projectNav = document.querySelector('#project-nav');
  projectNav.hidden = !selectedProject;
  if (selectedProject) projectNav.href = projectPath(selectedProject.id);
  const profile = document.querySelector('#profile');
  profile.hidden = !me;
  if (me) {
    const role = me.courseRoles[0]?.role;
    profile.textContent = `${me.user.fullName} · ${role === 'teacher' ? 'Преподаватель' : role === 'student' ? 'Студент' : 'Администратор'}`;
  }
  document.querySelector('#settings-nav').hidden = !me?.adminConnectionIds.length;
  document.querySelectorAll('[data-demo]').forEach(row => { row.hidden = !demo; });
  document.querySelector('#breadcrumb').textContent = { course: 'Команды курса', project: 'Проект команды', settings: 'Настройки Moodle' }[section] ?? 'Курсы';
  if (section === 'project' && tab === 'requirements' && subpage) {
    document.getElementById(`requirement-${subpage}`)?.scrollIntoView({ block: 'center' });
  }
}

function showError(error, syncFailure = false) {
  const box = document.querySelector('#page-error');
  box.hidden = false;
  box.textContent = message(error);
  if (syncFailure) {
    box.insertAdjacentHTML('beforeend', `<div class="actions sync-recovery">
      <button type="button" data-action="sync">Повторить</button>
      <a class="button" href="${projectPath(selectedProject.id, 'board')}">Продолжить работу</a>
    </div>`);
  }
}

content.addEventListener('click', async event => {
  const button = event.target.closest('button[data-action]');
  if (!button) return;
  button.disabled = true;
  const box = document.querySelector('#page-error');
  box.hidden = true;
  const project = selectedProject;
  try {
    switch (button.dataset.action) {
      case 'choose': await chooseAssignment(); break;
      case 'task': await taskDialog(button.dataset.id); break;
      case 'task-new': createTask(); break;
      case 'requirement-new': await editRequirement(); break;
      case 'requirement-edit': await editRequirement(button.dataset.id); break;
      case 'sync':
        await api(`/assignments/${project.assignment.id}/sync`, 'POST');
        toast('Данные Moodle обновлены');
        await render();
        break;
      case 'review':
        await api(`/projects/${project.id}/review`, 'POST', { revision: project.assignment.revision });
        await render();
        break;
      case 'check-connection':
        await api(`/connections/${button.dataset.id}/check`, 'POST');
        document.querySelector('#connection-status').textContent = 'Подключение доступно.';
        break;
      case 'invite': {
        const invitation = await api(`/teams/${project.teamId}/invitations`, 'POST',
          { expiresAt: new Date(Date.now() + 24 * 3600 * 1000).toISOString() });
        const url = `${location.origin}/#/invite/${invitation.token}`;
        openDialog('Приглашение в команду', `<p>Передайте ссылку участнику этой группы Moodle.</p>
          <input value="${escape(url)}" aria-label="Ссылка для приглашения" readonly>
          <p class="hint">Действительно до ${date(invitation.expiresAt)}.</p>`);
        break;
      }
    }
  } catch (error) {
    showError(error, button.dataset.action === 'sync' && error.status === 503);
  } finally {
    button.disabled = false;
  }
});

content.addEventListener('submit', async event => {
  if (!['connection-form', 'invitation-form'].includes(event.target.id)) return;
  event.preventDefault();
  const form = event.target;
  const data = Object.fromEntries(new FormData(form));
  try {
    if (form.id === 'invitation-form') {
      await api('/invitations/accept', 'POST', data);
      toast('Приглашение подтверждено');
      location.hash = '/courses';
    } else {
      if (!data.serviceSecret) delete data.serviceSecret;
      await api(`/connections/${form.dataset.id}`, 'PUT', data);
      toast('Настройки сохранены');
      await render();
    }
  } catch (error) {
    showError(error);
  }
});

document.querySelector('#close-dialog').addEventListener('click', () => modal.close());
window.addEventListener('hashchange', () => {
  if (modal.open) modal.close();
  void render();
});
try {
  demo = (await api('/ui-config')).demo;
  me = await api('/me');
} catch (error) {
  if (error.status !== 401) toast(message(error));
}
await render();
