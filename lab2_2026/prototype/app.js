'use strict';
// Изменения связей и редакции хранятся в открытой вкладке браузера.
const content = document.querySelector('#content');
const roleSelect = document.querySelector('#role');
const modal = document.querySelector('#dialog');
const dialogContent = document.querySelector('#dialog-content');
let tab = 'requirements';
let mine = false;
let lastFocus = null;
let toastTimer;

const writable = () => ['Координатор', 'Студент'].includes(roleSelect.value);
const coordinated = () => roleSelect.value === 'Координатор';

const assignments = {
  1: { due: '30.10.2026', description: 'Спроектировать систему и подготовить интерактивный прототип.' },
  2: { due: '02.11.2026', description: 'Спроектировать систему, подготовить интерактивный прототип и описать сценарий отказа Moodle.' }
};
const publishedRevision = 2;
let assignmentRevision = 1;
let reviewedRevision = 1;
let lastSyncedAt = Date.parse('2026-10-23T08:30:00Z');
const syncTimeFormat = new Intl.DateTimeFormat('ru-RU', {
  day: '2-digit', month: '2-digit', year: 'numeric',
  hour: '2-digit', minute: '2-digit', timeZone: 'UTC'
});

function syncAssignment() {
  const changed = assignmentRevision !== publishedRevision;
  assignmentRevision = publishedRevision;
  lastSyncedAt += 5 * 60_000;
  return changed;
}

const requirements = [
  { id: 'R-01', title: 'Спроектировать модель данных' },
  { id: 'R-02', title: 'Описать программные интерфейсы' },
  { id: 'R-03', title: 'Нарисовать wireframe экранов' },
  { id: 'R-04', title: 'Описать резервное копирование' }
];
const tasks = [
  { id: 'T-17', title: 'Описать API', status: 'doing', assignee: 'Михаил', resultUrl: '', boardNote: 'до 27.10' },
  { id: 'T-12', title: 'ER-диаграмма', status: 'done', assignee: 'Никита', resultUrl: 'https://example.edu/demo/er', boardNote: 'ссылка есть' },
  { id: 'T-21', title: 'Макеты экранов', status: 'done', assignee: 'Михаил', resultUrl: '', boardNote: 'нет ссылки' }
];
const taskLinks = new Map([
  ['T-17', ['R-02']],
  ['T-12', ['R-01']],
  ['T-21', ['R-03']]
]);
const taskStatuses = [['todo', 'К работе'], ['doing', 'В работе'], ['done', 'Готово']];
const readinessStates = {
  noTasks: { label: 'Без задач', color: '' },
  inProgress: { label: 'В работе', color: 'blue' },
  missingResultLinks: { label: 'Нет подтверждений', color: 'orange' },
  ready: { label: 'Готово к проверке', color: 'green' }
};

function readinessState(linkedTasks) {
  if (!linkedTasks.length) return 'noTasks';
  if (linkedTasks.some(task => task.status !== 'done')) return 'inProgress';
  if (linkedTasks.some(task => !task.resultUrl)) return 'missingResultLinks';
  return 'ready';
}

function requirementViews() {
  return requirements.map(requirement => {
    const linkedTasks = tasks.filter(task => taskLinks.get(task.id).includes(requirement.id));
    return {
      ...requirement,
      state: readinessState(linkedTasks),
      taskNames: linkedTasks.map(task => `${task.id} · ${task.title}`)
    };
  });
}

function readinessCounts(entries) {
  const counts = { noTasks: 0, inProgress: 0, missingResultLinks: 0, ready: 0 };
  for (const entry of entries) counts[entry.state]++;
  return counts;
}

function stats(entries) {
  const counts = readinessCounts(entries);
  const cards = Object.entries(readinessStates).map(([state, { label }]) => `
    <div class="stat"><strong>${counts[state]}</strong><span>${label}</span></div>`);
  return `<div class="stats">${cards.join('')}</div>`;
}

const title=(small,name,sub,extra='')=>`<div class="title-row"><div><span class="eyebrow">${small}</span><h1>${name}</h1><p class="muted">${sub}</p></div>${extra}</div>`;
function toast(text){const el=document.querySelector('#toast');el.textContent=text;el.style.display='block';clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.style.display='none',4200);}
function goProject(next='requirements'){tab=next;if(location.hash==='#project')render();else location.hash='project';}
function reqRows(entries) {
  return entries.map(({ id, title, state, taskNames }) => {
    const { label, color } = readinessStates[state];
    return `<div class="requirement row" data-requirement="${id}">
      <div><span class="eyebrow">${id}</span><h3>${title}</h3>
        <p>${taskNames.join('; ') || 'Задачи ещё не связаны'}</p></div>
      <div><span class="pill ${color}">${label}</span><br>
        <button type="button" class="quiet" data-req="${id}">Подробнее →</button></div>
    </div>`;
  }).join('');
}

function project() {
  const assignment = assignments[assignmentRevision];
  const needsReview = reviewedRevision !== assignmentRevision;
  const entries = requirementViews();
  const reviewControl = coordinated()
    ? '<button type="button" data-action="review">Подтвердить сверку редакции</button>'
    : 'Координатору необходимо сверить требования.';
  const notice = needsReview ? `
    <div class="notice"><strong>Задание изменилось.</strong>
      Новая редакция ${assignmentRevision}, срок ${assignment.due}. Требования и задачи сохранены.
      ${reviewControl}
    </div>` : '';
  const syncControl = roleSelect.value === 'Преподаватель' || coordinated()
    ? '<button type="button" data-action="sync">Обновить из Moodle</button>' : '';
  const tabs = [['requirements', 'Требования'], ['board', 'Доска'], ['readiness', 'Готовность']]
    .map(([id, label]) => `<button type="button" role="tab" aria-selected="${tab === id}" data-tab="${id}">${label}</button>`);
  const sections = {
    requirements: () => `<div class="row" style="margin-bottom:18px">
      <p class="muted">${entries.length} требования · выделены из задания вручную</p>
      ${writable() ? '<button type="button" class="primary" data-action="add-requirement">Добавить требование</button>' : ''}
      </div>${reqRows(entries)}`,
    board,
    readiness: () => `${stats(entries)}<div class="card"><h2>Покрытие требований</h2>
      <p class="muted">Ссылки и статусы помогают выбрать, что проверить. Качество результата оценивает преподаватель.</p>
      ${reqRows(entries)}</div>`
  };

  return `<a class="back" href="#teams">← Команды курса</a>
    ${title('КОМАНДА АЛЬФА', 'Семестровый проект', 'Проектирование ПО · 4 участника', '<span class="pill green">Проект активен</span>')}
    ${notice}
    <div class="source"><div class="row">
      <div><h3>Исходное задание Moodle</h3><p>${assignment.description}</p>
        <span class="hint">Срок Moodle: ${assignment.due} · Редакция ${assignmentRevision} · Последняя синхронизация: ${syncTimeFormat.format(lastSyncedAt)}</span>
      </div>
      <div class="actions">${syncControl}<button type="button" class="quiet" data-action="moodle">Открыть в Moodle ↗</button></div>
    </div></div>
    <div class="tabs" role="tablist" aria-label="Раздел проекта">${tabs.join('')}</div>
    ${sections[tab]()}
    <div class="actions">
      <button type="button" class="quiet" data-action="error">Показать отказ Moodle</button>
      ${coordinated() ? '<button type="button" class="quiet" data-action="invite">Пригласить участника</button>' : ''}
    </div>`;
}

function taskCard(task) {
  const labels = taskLinks.get(task.id).join(', ') || 'Без требований';
  return `<button type="button" class="task" data-task="${task.id}">
    <span class="eyebrow">${task.id} · ${labels}</span><strong>${task.title}</strong>
    <div class="task-foot"><span>${task.assignee}</span><span>${task.boardNote}</span></div>
  </button>`;
}

function board() {
  const shownTasks = mine ? tasks.filter(task => task.assignee === 'Михаил') : tasks;
  const columns = taskStatuses.map(([status, label]) => {
    const columnTasks = shownTasks.filter(task => task.status === status);
    return `<section class="column"><h3>${label.toUpperCase()} <span>${columnTasks.length}</span></h3>
      ${columnTasks.map(taskCard).join('') || '<p class="hint">Задач нет</p>'}</section>`;
  });
  return `<div class="row" style="margin-bottom:20px">
    <label class="check"><input type="checkbox" id="mine" ${mine ? 'checked' : ''}>Только мои задачи (Михаил)</label>
    ${writable() ? '<button type="button" class="primary" data-action="add-task">Добавить задачу</button>' : ''}
    </div><div class="board">${columns.join('')}</div>`;
}

function render(){
 const route=location.hash.slice(1)||'courses';
 const admin=roleSelect.value==='Администратор';
 document.querySelector('#profile').textContent=roleSelect.value+' · '+(admin?'Администратор вуза':roleSelect.value==='Преподаватель'?'Анна Смирнова':'Михаил Баранов');
 document.querySelector('#settings-link').hidden=!admin;
 document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('active',a.hash==='#'+route));
 document.querySelector('#breadcrumb').textContent=({courses:'Курсы',teams:'Проектирование ПО / Команды',project:'Проектирование ПО / Альфа',settings:'Настройки / Moodle',error:'Проект / Обновление задания'}[route]||'Курсы');
 if(admin&&route!=='settings'){content.innerHTML=title('АДМИНИСТРАТОР','Интеграция вуза','Настройте подключение учебной установки Moodle.')+'<div class="card"><h2>Moodle университета</h2><p class="muted">Доступ к содержимому команд не выдан роли администратора.</p><a class="button primary" href="#settings">Настройки Moodle</a></div>';return;}
 if(route==='settings'){
  if(!admin){content.innerHTML=title('ДОСТУП','Настройки недоступны','Этот экран предназначен для администратора вуза.')+'<a class="button" href="#courses">Вернуться к курсам</a>';return;}
  content.innerHTML=title('АДМИНИСТРИРОВАНИЕ','Подключение Moodle','Параметры регистрации внешнего инструмента в учебной установке.')+`<form id="settings-form" class="card settings"><h2>Moodle университета</h2><p class="muted">В демо запросы не отправляются, секреты не сохраняются.</p><div class="field"><label for="base-url">Адрес Moodle</label><input id="base-url" type="url" value="https://moodle.example.edu" required></div><div class="field-grid"><div class="field"><label for="client">Client ID</label><input id="client" value="studytask-demo-client" required></div><div class="field"><label for="deployment">Deployment ID</label><input id="deployment" value="university-demo-01" required></div></div><div class="field"><label for="secret">Сервисный секрет · только заглушка</label><input id="secret" type="password" placeholder="Не вводите настоящий токен" autocomplete="off"></div><p class="hint">Issuer, JWKS и authorization URL в рабочей системе задаются по проверенным параметрам регистрации. Здесь показана сокращённая форма.</p><div class="actions"><button type="button" data-action="check">Проверить подключение</button><button class="primary" type="submit">Показать результат сохранения</button></div><div id="connection-result" style="margin-top:18px" aria-live="polite"></div></form>`;
 }else if(route==='project')content.innerHTML=project();
 else if (route === 'teams') {
  const counts = readinessCounts(requirementViews());
  const deadline = assignments[assignmentRevision].due;
  const teamAction = coordinated()
    ? '<button class="primary" data-action="create-project">Создать проект команды</button>'
    : '<button data-action="join">Присоединиться по приглашению</button>';
  const otherTeam = roleSelect.value === 'Преподаватель' ? `
    <tr><td><strong>Бета</strong><span class="muted">Нужна помощь с планированием</span></td>
      <td>5</td><td>0 из 3</td><td>2</td>
      <td><button data-action="beta">Посмотреть сводку</button></td></tr>` : '';

  content.innerHTML = `<a class="back" href="#courses">← Курсы</a>
    ${title('КУРС · ОСЕНЬ 2026', 'Проектирование ПО', 'Задание: Семестровый проект · срок ' + deadline)}
    ${writable() ? '<p>' + teamAction + '</p>' : ''}
    <div class="card table-card"><table><thead><tr>
      <th>КОМАНДА</th><th>УЧАСТНИКОВ</th><th>ГОТОВО К ПРОВЕРКЕ</th><th>БЕЗ ЗАДАЧ</th><th></th>
    </tr></thead><tbody>
      <tr><td><strong>Альфа</strong></td><td>4</td>
        <td><span class="pill green">${counts.ready} из ${requirements.length}</span></td>
        <td>${counts.noTasks}</td><td><a href="#project" class="button">Открыть проект</a></td></tr>
      ${otherTeam}
    </tbody></table></div>
    <p class="hint">Студент видит свою команду. Преподаватель видит команды курса.</p>`;
 }
 else if(route==='error')content.innerHTML=`<a class="back" href="#project">← Проект команды</a><div class="card error-box"><div class="error-symbol">!</div><h1>Moodle недоступен</h1><p class="muted">Не удалось обновить исходное задание. Вы можете продолжить работу с задачами команды.</p><div class="source"><p>Последняя успешная синхронизация: ${syncTimeFormat.format(lastSyncedAt)}</p><span class="hint">Описание, требования и задачи сохранены в демонстрационном состоянии.</span></div><div class="actions"><button class="primary" data-action="retry">Повторить</button><button data-action="continue">Продолжить работу</button></div><p class="hint" style="margin-top:20px">Смоделированная ошибка · запросы в сеть не выполняются</p></div>`;
 else content.innerHTML=title('УЧЕБНЫЙ ВУЗ · ОСЕННИЙ СЕМЕСТР','Курсы и проекты','Смотрите, как команды продвигаются от задания к результату.')+`<div class="grid"><a href="#teams" class="card card-link"><div class="course-art">ПО / 26</div><span class="pill green">Учебный проект</span><h2 style="margin-top:16px">Проектирование ПО</h2><p class="muted">Семестровый проект · 3 курс</p><div class="row"><span class="hint">${roleSelect.value==='Преподаватель'?'2 команды':'Моя команда: Альфа'}</span><strong style="color:var(--green)">Открыть курс →</strong></div></a><div class="card"><span class="eyebrow">КАК ЧИТАТЬ СВОДКУ</span><h2 style="margin-top:20px">Сначала требования</h2><p class="muted">Откройте команду, проверьте задачи и ссылки на результаты по каждому пункту задания.</p><p class="hint">Готовность к проверке не равна выставленной оценке.</p></div></div>`;
}
function openDialog(body){lastFocus=document.activeElement;dialogContent.innerHTML=body;modal.showModal();}
function closeDialog(){modal.close();}
modal.addEventListener('close',()=>{if(lastFocus?.isConnected)lastFocus.focus();});
document.querySelector('#close-dialog').onclick=closeDialog;
function taskDialog(id) {
  const task = tasks.find(item => item.id === id);
  const disabled = writable() ? '' : 'disabled';
  let linkFields = '';
  if (task) {
    const selected = taskLinks.get(task.id);
    const choices = requirements.map(requirement => `
      <label class="check">
        <input type="checkbox" name="related-requirement" value="${requirement.id}"
          ${selected.includes(requirement.id) ? 'checked' : ''}>
        ${requirement.id} · ${requirement.title}
      </label>`);
    linkFields = `<fieldset class="related-requirements" data-linked-task="${task.id}" ${disabled}>
      <legend>Связанные требования</legend>${choices.join('')}
    </fieldset>`;
  }
  const people = ['Михаил', 'Никита'].map(name =>
    `<option ${name === (task?.assignee || 'Михаил') ? 'selected' : ''}>${name}</option>`);
  const statuses = taskStatuses.map(([status, label]) =>
    `<option ${status === (task?.status || 'todo') ? 'selected' : ''}>${label}</option>`);

  openDialog(`<h2>${task ? task.id : 'Новая задача'}</h2>
    <p class="muted">Семестровый проект</p>
    <div class="field"><label for="task-title">Название</label>
      <input id="task-title" required value="${task?.title || ''}" ${disabled}></div>
    <div class="field-grid">
      <div class="field"><label for="assignee">Ответственный</label>
        <select id="assignee" ${disabled}>${people.join('')}</select></div>
      <div class="field"><label for="status">Статус</label>
        <select id="status" ${disabled}>${statuses.join('')}</select></div>
    </div>
    <div class="field"><label for="task-date">Срок задачи</label>
      <input id="task-date" type="date" value="2026-10-27" ${disabled}></div>
    <div class="field"><label for="result-url">Ссылка на результат</label>
      <input id="result-url" type="url" placeholder="https://…" value="${task?.resultUrl || ''}" ${disabled}></div>
    ${linkFields}
    <div class="actions">
      ${writable()
        ? '<button type="submit" class="primary">Показать результат сохранения</button>'
        : '<span class="pill">Режим просмотра преподавателя</span>'}
      <button type="button" data-action="close">Закрыть</button>
    </div>`);
}

function requirementDialog(id) {
  const entry = requirementViews().find(requirement => requirement.id === id);
  const { label, color } = readinessStates[entry.state];
  const list = entry.taskNames.length
    ? `<ul>${entry.taskNames.map(name => `<li>${name}</li>`).join('')}</ul>`
    : '<p>Задачи ещё не связаны</p>';
  openDialog(`<h2>${entry.id} · ${entry.title}</h2>
    <p><span class="pill ${color}">${label}</span></p>
    <h3>Связанные задачи</h3>${list}
    <p class="muted">Текущая редакция задания Moodle — ${assignmentRevision}.</p>
    <button type="button" data-action="close">Закрыть</button>`);
}

function doAction(action){
 if(action==='close')closeDialog();
 else if(action==='create-project')openDialog('<h2>Создать проект команды</h2><div class="field"><label for="assignment-select">Задание Moodle</label><select id="assignment-select"><option>Семестровый проект</option></select></div><div class="field"><label for="team-select">Команда</label><select id="team-select"><option>Альфа</option></select></div><p class="hint">Подготовленный сценарий: проект этой команды уже существует, поэтому открывается без дублирования.</p><button type="button" class="primary" data-action="open-project">Открыть проект команды</button>');
 else if(action==='open-project'){closeDialog();goProject();}
 else if(action==='join')openDialog('<h2>Присоединиться к команде</h2><div class="field"><label for="invite-code">Приглашение</label><input id="invite-code" placeholder="Демонстрационный код" required></div><p class="hint">В рабочей системе проверяются вуз, курс и срок приглашения.</p><button type="submit" class="primary">Показать результат сохранения</button>');
 else if(action==='add-task')taskDialog('new');
 else if(action==='add-requirement')openDialog('<h2>Добавить требование</h2><p class="muted">Пункт выделяется из текста задания вручную.</p><div class="field"><label for="req-text">Формулировка</label><textarea id="req-text" required placeholder="Например: описать резервное копирование"></textarea></div><button type="submit" class="primary">Показать результат сохранения</button>');
 else if (action === 'sync') {
  const changed = syncAssignment();
  render();
  if (!changed) toast('Демо: задание уже в актуальной редакции.');
 } else if (action === 'review') {
  reviewedRevision = assignmentRevision;
  render();
  toast(`Демо: сверка редакции ${reviewedRevision} подтверждена.`);
 } else if (action === 'error') {
  location.hash = 'error';
 } else if (action === 'retry') {
  syncAssignment();
  goProject(tab);
  toast('Демо: обновление после повтора выполнено.');
 }
 else if(action==='continue')goProject('board');
 else if(action==='check')document.querySelector('#connection-result').innerHTML='<div class="success">Демо: параметры подключения проверены. Сеть не использовалась.</div>';
 else if(action==='moodle')openDialog('<h2>Переход в Moodle</h2><p>В рабочей системе здесь откроется исходный Assignment. В прототипе внешняя навигация не выполняется.</p><button type="button" data-action="close">Вернуться в проект</button>');
 else if(action==='invite')openDialog('<h2>Пригласить участника</h2><p class="muted">В рабочей системе координатор получит одноразовую ссылку. Получатель должен принадлежать тому же курсу.</p><div class="source">Демо-приглашение: ALPHA-2026 · не является действительным токеном</div><button type="button" data-action="close">Закрыть</button>');
 else if(action==='beta')openDialog('<h2>Команда Бета</h2><p>Фиксированная сводка: 3 требования, 2 без задач, 1 в работе, 0 готовы к проверке.</p><p class="muted">Детализированный сценарий показан на команде Альфа.</p><button type="button" data-action="close">Закрыть</button>');
}
document.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (!button) return;
  if (button.dataset.action) doAction(button.dataset.action);
  if (button.dataset.tab) {
    tab = button.dataset.tab;
    render();
  }
  if (button.dataset.task) taskDialog(button.dataset.task);
  if (button.dataset.req) requirementDialog(button.dataset.req);
});
document.addEventListener('change', event => {
  if (event.target.id === 'mine') {
    mine = event.target.checked;
    render();
    document.querySelector('#mine').focus();
  }
});
document.querySelector('#demo-form').addEventListener('submit', event => {
  event.preventDefault();
  const linksField = dialogContent.querySelector('[data-linked-task]');
  let message = 'Показан результат заполнения формы. Введённые поля не записываются.';
  if (linksField && writable()) {
    const taskId = linksField.dataset.linkedTask;
    const selected = Array.from(linksField.querySelectorAll('input:checked'), input => input.value);
    taskLinks.set(taskId, selected);
    render();
    lastFocus = content.querySelector(`[data-task="${taskId}"]`);
    message = 'Связи применены. Их видно в карточках и сводке до перезагрузки страницы.';
  }
  dialogContent.innerHTML = `<div class="success"><h2>Изменения готовы</h2><p>${message}</p></div>
    <div class="actions" style="margin-top:20px">
    <button type="button" class="primary" data-action="close">Вернуться в проект</button></div>`;
  dialogContent.querySelector('button').focus();
});

document.addEventListener('submit',e=>{if(e.target.id==='settings-form'){e.preventDefault();document.querySelector('#connection-result').innerHTML='<div class="success">Демо: настройки сохранены. Введённые значения не записаны и исчезнут при переходе.</div>';}});
roleSelect.addEventListener('change',()=>{clearTimeout(toastTimer);document.querySelector('#toast').style.display='none';mine=false;tab='requirements';const dest=roleSelect.value==='Администратор'?'settings':'courses';if(location.hash==='#'+dest)render();else location.hash=dest;});
window.addEventListener('hashchange',render);render();
