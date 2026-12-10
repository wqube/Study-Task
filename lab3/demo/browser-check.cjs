const assert = require('node:assert/strict');
const { join } = require('node:path');
const { chromium, firefox } = require(process.env.STUDYTASK_PLAYWRIGHT || 'playwright');

const origin = process.env.STUDYTASK_TEST_ORIGIN || 'http://127.0.0.1:8000';
const captures = process.env.STUDYTASK_CAPTURE_DIR;
const record = process.env.STUDYTASK_RECORD === '1';
const viewport = { width: 1366, height: 768 };
const courseOne = 'Проектирование ПО';
const courseTwo = 'Другой учебный курс';
const assignmentOne = 'Семестровый проект';
const exampleProjects = [
  ['Базы данных', 'Модель базы данных', 'Индекс', 'Собрать ER-диаграмму'],
  ['Веб-разработка', 'Веб-приложение для расписания', 'Спектр', 'Сделать фильтр по дню недели'],
];
const requirements = [
  'Спроектировать модель данных', 'Описать программные интерфейсы',
  'Нарисовать wireframe экранов', 'Описать резервное копирование',
];

async function visible(locator) {
  await locator.waitFor({ state: 'visible', timeout: 12000 });
}

async function caption(page, text, delay = 3600) {
  if (!record) return;
  await page.evaluate(value => {
    let banner = document.querySelector('#demo-caption');
    if (!banner) {
      banner = document.createElement('div');
      banner.id = 'demo-caption';
      banner.setAttribute('popover', 'manual');
      Object.assign(banner.style, {
        position: 'fixed', inset: 'auto 24px 12px', margin: '0 auto',
        color: '#fff', background: '#222', border: '1px solid #fff', padding: '7px 12px',
        maxWidth: '90vw', pointerEvents: 'none', font: '16px system-ui, sans-serif',
      });
      document.body.append(banner);
    }
    banner.textContent = value;
    if (!banner.matches(':popover-open')) banner.showPopover();
  }, text);
  await page.waitForTimeout(delay);
  await page.evaluate(() => document.querySelector('#demo-caption')?.hidePopover());
}

async function capture(page, name) {
  if (captures) await page.screenshot({ path: join(captures, name + '.png'), fullPage: true });
}

async function switchRole(page, role) {
  await visible(page.getByLabel('Демо-роль'));
  await page.getByLabel('Демо-роль').selectOption(role);
}

function openCourseCard(page, name) {
  return page.locator('.course-card').filter({ has: page.getByRole('heading', { name, exact: true }) })
    .getByRole('link', { name: 'Открыть курс →' });
}

async function openAssignment(page, assignmentId = 1011) {
  await page.goto(`${origin}/demo/moodle/mod/assign/view.php?id=${assignmentId}`);
  await page.getByRole('link', { name: 'Открыть в StudyTask' }).click();
}

async function createTeam(page, name) {
  await page.getByRole('button', { name: 'Создать команду' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Название команды').fill(name);
  if (name === 'Альфа') await caption(page, 'Координатор вводит название команды в StudyTask и создаёт проект по выбранному заданию.');
  await dialog.getByRole('button', { name: 'Создать команду' }).click();
  await visible(page.getByRole('tab', { name: 'Требования' }));
}

async function addRequirement(page, text) {
  await page.getByRole('button', { name: 'Добавить требование' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Текст требования').fill(text);
  await dialog.getByRole('button', { name: 'Сохранить' }).click();
  await visible(page.getByRole('heading', { name: text, exact: true }));
}

async function addTask(page, title, requirement, status, resultUrl) {
  await page.getByRole('button', { name: 'Добавить задачу' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Название').fill(title);
  await dialog.getByRole('button', { name: 'Создать', exact: true }).click();
  await page.getByRole('button', { name: new RegExp(title) }).click();
  const linked = page.waitForResponse(response =>
    response.request().method() === 'PUT' && response.url().includes('/requirements/'));
  await dialog.getByRole('checkbox', { name: new RegExp(requirement) }).check();
  assert.equal((await linked).status(), 204);
  await dialog.getByLabel('Статус').selectOption(status);
  await dialog.getByLabel('Ответственный').selectOption({ label: 'Никита Малышонков' });
  if (resultUrl) await dialog.getByLabel('Ссылка на результат').fill(resultUrl);
  return dialog;
}

async function main() {
  const browser = process.env.STUDYTASK_FIREFOX === '1'
    ? await firefox.launch()
    : await chromium.launch({ executablePath: process.env.STUDYTASK_CHROME || undefined });
  console.log('Browser version:', browser.version());
  const context = await browser.newContext({
    viewport, locale: 'ru-RU', timezoneId: 'Europe/Samara',
    ...(record ? { recordVideo: { dir: process.env.STUDYTASK_VIDEO_DIR || '/tmp/studytask-videos', size: viewport } } : {}),
  });
  const page = await context.newPage();
  await page.addInitScript(() => { delete Map.groupBy; });
  const video = page.video();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.setDefaultTimeout(12000);
  const projectNav = page.getByRole('navigation', { name: 'Основная навигация' });
  const coursesLink = projectNav.getByRole('link', { name: 'Курсы', exact: true });
  const teamsLink = projectNav.getByRole('link', { name: 'Команды курса', exact: true });
  const projectLink = projectNav.getByRole('link', { name: 'Проект команды', exact: true });
  const save = dialog => dialog.getByRole('button', { name: 'Показать результат сохранения' }).click();
  try {
    await page.goto(origin + '/demo/moodle');
    await visible(page.getByRole('heading', { name: assignmentOne }));
    await caption(page, 'Открываем конкретное задание в учебном Moodle. Это источник курса, условия и срока.');
    await page.getByRole('link', { name: 'Открыть в StudyTask' }).click();
    await visible(page.getByRole('button', { name: 'Создать команду' }));
    assert.equal(await page.locator('#project-nav a').getAttribute('aria-disabled'), 'true');
    await visible(page.getByText('Спроектировать систему', { exact: false }).first());
    await caption(page, 'StudyTask проверил подписанный вход и открыл то же задание. Студент создаёт команду.');
    await createTeam(page, 'Альфа');
    const firstProject = page.url().split('#/project/')[1].split('/')[0];
    await page.getByRole('button', { name: 'Пригласить участника' }).click();
    const inviteField = page.getByLabel('Ссылка для приглашения');
    const invitation = await inviteField.inputValue();
    if (record) await inviteField.evaluate(field => { field.style.webkitTextSecurity = 'disc'; field.blur(); });
    await caption(page, 'Координатор получает ссылку. Она даёт право вступить в команду подтверждённому однокурснику.');

    await context.clearCookies();
    await page.goto(invitation);
    await page.reload();
    await visible(page.getByRole('heading', { name: 'Вход через Moodle' }));
    await switchRole(page, 'student');
    await visible(page.getByRole('dialog').getByRole('button', { name: 'Принять приглашение' }));
    await caption(page, 'Никита входит через Moodle и подтверждает вступление.');
    await page.getByRole('dialog').getByRole('button', { name: 'Принять приглашение' }).click();
    await visible(page.getByRole('tab', { name: 'Требования' }));
    assert.ok(page.url().includes(firstProject));
    assert.equal(await page.getByRole('button', { name: 'Пригласить участника' }).count(), 0);

    await switchRole(page, 'coordinator');
    await visible(openCourseCard(page, courseOne));
    await openAssignment(page);
    await visible(page.getByRole('tab', { name: 'Требования' }));
    assert.ok(page.url().includes(firstProject));

    await openAssignment(page, 2021);
    await visible(page.getByRole('heading', { name: courseTwo }));
    await visible(page.getByRole('button', { name: 'Создать команду' }));
    await coursesLink.click();
    await visible(openCourseCard(page, courseOne));
    assert.equal(await page.getByRole('heading', { name: courseTwo }).count(), 0);
    await caption(page, 'В «Курсах» виден курс с проектом. Просто открытое задание другого курса сюда не добавляется.');
    await page.reload();
    await visible(openCourseCard(page, courseOne));
    await teamsLink.click();
    await visible(page.getByRole('cell', { name: 'Альфа', exact: true }));
    await projectLink.click();
    await visible(page.getByRole('tab', { name: 'Требования' }));
    assert.ok(page.url().includes(firstProject));

    for (const [course, assignment, team, task] of exampleProjects) {
      await coursesLink.click();
      await openCourseCard(page, course).click();
      await visible(page.getByRole('cell', { name: team, exact: true }));
      assert.equal(await page.getByRole('cell', { name: team, exact: true }).count(), 1);
      await projectLink.click();
      await visible(page.getByRole('heading', { name: assignment, exact: true }));
      await page.getByRole('tab', { name: 'Доска' }).click();
      await visible(page.getByRole('button', { name: new RegExp(task) }));
    }
    await coursesLink.click();
    await openCourseCard(page, courseOne).click();
    await visible(page.getByRole('cell', { name: 'Альфа', exact: true }));
    await projectLink.click();
    await visible(page.getByRole('tab', { name: 'Требования' }));
    await coursesLink.click();
    await visible(openCourseCard(page, courseOne));
    await projectLink.click();
    await visible(page.getByRole('tab', { name: 'Требования' }));
    assert.ok(page.url().includes(firstProject));

    for (const requirement of requirements) await addRequirement(page, requirement);
    await page.getByRole('tab', { name: 'Доска' }).click();
    const result = 'https://example.org/studytask/er-diagram';
    const diagram = await addTask(page, 'ER-диаграмма', requirements[0], 'done', result);
    await caption(page, 'Сохраняем статус и ссылку на результат вместе. Сводка пересчитает готовность требования.');
    await save(diagram);
    await save(await addTask(page, 'Описать API', requirements[1], 'doing'));
    await save(await addTask(page, 'Макеты экранов', requirements[2], 'done'));
    await page.getByRole('button', { name: /Описать API/ }).click();
    await visible(page.getByRole('dialog').getByLabel('Статус'));
    await capture(page, 'wf-04');
    await caption(page, 'На доске карточка открывается поверх проекта, как в макете ЛР2. Назначаем участника и связываем задачу с требованием.');
    const taskDialog = page.getByRole('dialog');
    await taskDialog.getByText('Описание, ссылки и комментарии', { exact: true }).click();
    const description = taskDialog.getByLabel('Описание', { exact: true });
    await description.fill('Черновик описания');
    await taskDialog.getByLabel('Комментарий', { exact: true }).fill('Проверили сигнатуры методов');
    await taskDialog.getByRole('button', { name: 'Опубликовать', exact: true }).click();
    await visible(taskDialog.locator('#task-comments p').filter({ hasText: 'Проверили сигнатуры методов' }));
    assert.equal(await description.inputValue(), 'Черновик описания');
    await taskDialog.getByRole('button', { name: 'Закрыть', exact: true }).click();
    await page.getByRole('tab', { name: 'Требования' }).click();
    await visible(page.getByRole('heading', { name: requirements[0] }));
    await capture(page, 'wf-03');
    await page.getByRole('tab', { name: 'Готовность' }).click();
    await visible(page.getByRole('heading', { name: 'Покрытие требований' }));
    assert.deepEqual((await page.locator('.stats strong').allTextContents()).map(Number), [1, 1, 1, 1]);
    await page.reload();
    await visible(page.getByRole('heading', { name: 'Покрытие требований' }));
    assert.deepEqual((await page.locator('.stats strong').allTextContents()).map(Number), [1, 1, 1, 1]);
    await caption(page, 'Сводка показывает все четыре состояния. Результат и связи сохраняются после перезагрузки.');

    await page.getByRole('button', { name: 'Показать отказ Moodle' }).click();
    await visible(page.getByRole('heading', { name: 'Moodle недоступен' }));
    await visible(page.getByText(/Последняя успешная синхронизация:/));
    await capture(page, 'wf-05-failure');
    await caption(page, 'Отдельный экран отказа показывает время последней успешной синхронизации.');
    await page.getByRole('link', { name: 'Продолжить работу' }).click();
    await visible(page.getByRole('button', { name: /Описать API/ }));
    await page.getByRole('button', { name: 'Показать отказ Moodle' }).click();
    await visible(page.getByRole('heading', { name: 'Moodle недоступен' }));
    await page.getByRole('button', { name: 'Повторить' }).click();
    await visible(page.getByRole('button', { name: /Описать API/ }));

    const source = await context.newPage();
    await source.goto(origin + '/demo/moodle');
    await source.getByText('Управление демостендом', { exact: true }).click();
    await source.getByRole('button', { name: 'Изменить описание и срок' }).click();
    await source.close();
    await page.getByRole('button', { name: 'Обновить из Moodle' }).click();
    await visible(page.getByText(/Добавьте описание формата обмена данными/));
    await visible(page.locator('.source').getByText(/Редакция 2 · Обновлено/));
    await page.getByRole('button', { name: 'Подтвердить сверку' }).click();
    await page.getByRole('button', { name: 'Подтвердить сверку' }).waitFor({ state: 'hidden' });
    await caption(page, 'Повтор восстанавливает связь с учебным Moodle. Новую редакцию можно сверить, а задачи остаются в StudyTask.');

    const second = await browser.newPage({ viewport, locale: 'ru-RU' });
    await second.goto(origin + '/demo/moodle/start/other-team?assignmentId=1011');
    await visible(second.getByRole('button', { name: 'Создать команду' }));
    await createTeam(second, 'Бета');
    await second.close();

    await switchRole(page, 'teacher');
    await visible(openCourseCard(page, courseOne));
    await capture(page, 'wf-01');
    await openCourseCard(page, courseOne).click();
    await visible(page.getByRole('cell', { name: 'Бета' }));
    assert.deepEqual(await page.locator('thead th').allTextContents(), ['Команда', 'Участников', 'Готово к проверке', 'Без задач', '']);
    await capture(page, 'wf-02');
    await caption(page, 'Преподаватель видит команды и готовность по исходному заданию своего курса.');
    const alpha = page.getByRole('row').filter({ hasText: 'Альфа' }).getByRole('link');
    await alpha.click();
    await page.getByRole('tab', { name: 'Готовность' }).click();
    await visible(page.getByRole('heading', { name: 'Покрытие требований' }));
    await capture(page, 'wf-05');
    assert.equal(await page.getByRole('button', { name: 'Добавить требование' }).count(), 0);
    await caption(page, 'У преподавателя доступна сводка команды. Командные задачи редактируют студенты.');

    await switchRole(page, 'admin');
    await page.getByRole('link', { name: 'Открыть настройки Moodle' }).click();
    await visible(page.getByRole('heading', { name: 'Подключение Moodle' }));
    await capture(page, 'wf-06');
    await page.getByRole('button', { name: 'Проверить подключение' }).click();
    await visible(page.getByText('Подключение доступно.'));
    await page.getByRole('button', { name: 'Показать результат сохранения' }).click();
    await visible(page.getByText('Настройки сохранены.'));
    await caption(page, 'На шестом экране администратор может сохранить параметры и проверить подключение.');
    assert.deepEqual(errors, []);
    console.log('StudyTask defense checks passed');
  } finally {
    await context.close();
    if (video) console.log('Recording:', await video.path());
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
