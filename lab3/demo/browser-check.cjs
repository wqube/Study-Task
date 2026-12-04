const assert = require('node:assert/strict');
const { chromium, firefox } = require(process.env.STUDYTASK_PLAYWRIGHT || 'playwright');

const origin = process.env.STUDYTASK_TEST_ORIGIN || 'http://127.0.0.1:8000';
const recording = process.env.STUDYTASK_RECORD === '1';
const useFirefox = process.env.STUDYTASK_FIREFOX === '1';
const course = /Конструирование и проектирование ПО/;
const title = 'Подготовить ER-диаграмму';
const requirement = 'Описать структуру данных на ER-диаграмме';
const url = 'https://example.org/studytask/er-diagram';
const limit = { timeout: 12000 };

async function visible(locator) {
  await locator.waitFor({ state: 'visible', ...limit });
}

async function caption(page, text, milliseconds = 3250) {
  if (!recording) return;
  await page.evaluate(value => {
    let element = document.getElementById('studytask-demo-caption');
    if (!element) {
      element = document.createElement('div');
      element.id = 'studytask-demo-caption';
      Object.assign(element.style, {
        position: 'fixed', zIndex: 100000, inset: 'auto', left: '50%', bottom: '18px', margin: 0,
        transform: 'translateX(-50%)', background: 'rgba(15, 30, 48, .96)',
        border: '1px solid #4b6177', color: '#fff', padding: '12px 22px',
        borderRadius: '10px', font: '500 18px/1.4 system-ui, sans-serif',
        maxWidth: 'calc(100vw - 32px)', width: 'max-content', textAlign: 'center',
        boxShadow: '0 8px 28px rgba(0,0,0,.26)', pointerEvents: 'none',
      });
      element.setAttribute('popover', 'manual');
      document.body.append(element);
    }
    element.textContent = value;
    if (element.matches(':popover-open')) element.hidePopover();
    element.showPopover();
  }, text);
  await page.waitForTimeout(milliseconds);
}

async function login(page, name) {
  await page.goto(origin + '/demo/moodle');
  await page.getByRole('link', { name }).click();
  await page.getByRole('heading', { name: 'Курсы', exact: true }).waitFor(limit);
}

async function main() {
  const browser = useFirefox ? await firefox.launch() : await chromium.launch({
    executablePath: process.env.STUDYTASK_CHROME || undefined,
  });
  console.log('Browser version:', browser.version());
  const context = await browser.newContext({
    viewport: { width: 1366, height: 768 },
    locale: 'ru-RU', timezoneId: 'Europe/Samara',
    ...(recording ? { recordVideo: { dir: '/tmp/studytask-videos', size: { width: 1366, height: 768 } } } : {}),
  });
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const video = page.video();
  page.setDefaultTimeout(limit.timeout);
  try {
    const member = await browser.newContext();
    const memberPage = await member.newPage();
    await login(memberPage, /Никита · участник/);
    await member.close();

    await page.goto(origin);
    await visible(page.getByRole('heading', { name: 'Вход через Moodle' }));
    await caption(page, 'StudyTask · Лабораторная работа № 3. Командный проект на основе задания Moodle.', 4000);
    await page.getByRole('link', { name: 'Открыть учебный Moodle' }).click();
    await caption(page, 'Запускаем StudyTask из учебного Moodle. Платформа подписывает запуск LTI 1.3.');
    await page.getByRole('link', { name: /Михаил · координатор/ }).click();
    await visible(page.getByRole('heading', { name: 'Курсы', exact: true }));
    await page.getByRole('link', { name: course }).click();
    await page.getByRole('button', { name: 'Новый проект' }).click();
    await visible(page.getByText(/Индивидуальный отчёт.*отключена группова/));
    await caption(page, 'Выбираем групповое задание. Для индивидуального задания видна причина недоступности.', 3600);
    await page.getByRole('button', { name: 'Создать проект' }).click();
    await visible(page.getByText('Исходное задание Moodle', { exact: true }));
    const project = page.url().split('#/project/')[1].split('/')[0];
    await visible(page.getByText('Срок сдачи', { exact: false }).first());
    await caption(page, 'Проект привязан к группе 11. StudyTask показывает исходное описание и два срока Moodle.', 3800);
    await page.getByRole('tab', { name: 'Требования' }).click();
    await page.getByRole('button', { name: 'Добавить требование' }).click();
    await page.getByLabel('Текст требования').fill(requirement);
    await page.getByRole('button', { name: 'Сохранить', exact: true }).click();
    await visible(page.getByText(new RegExp(requirement)).first());
    await page.getByRole('tab', { name: 'Готовность' }).click();
    const requirementRow = () => page.getByRole('row').filter({ hasText: requirement });
    await visible(requirementRow().getByText('Без задач', { exact: true }));
    await caption(page, 'Выделяем отдельное требование. Сводка сразу показывает, что к нему ещё нет задач.');

    await page.getByRole('tab', { name: 'Доска' }).click();
    await page.getByRole('button', { name: 'Добавить задачу' }).click();
    await page.getByLabel('Название').fill(title);
    await page.getByLabel('Описание').fill('Показать связи команд, требований и задач.');
    await page.getByRole('button', { name: 'Создать', exact: true }).click();
    await page.getByRole('button', { name: new RegExp(title) }).click();
    await visible(page.getByRole('dialog'));
    const linkResponse = page.waitForResponse(response => response.request().method() === 'PUT' && response.url().includes('/requirements/'));
    await page.getByRole('checkbox', { name: new RegExp(requirement) }).check();
    assert.equal((await linkResponse).status(), 204);
    await page.getByLabel('Ответственный').selectOption({ label: 'Никита Малышонков' });
    await page.getByLabel('Статус').selectOption('doing');
    await caption(page, 'Связываем задачу с требованием, назначаем ответственного из группы и переводим задачу в работу.', 3750);
    await page.getByRole('button', { name: 'Сохранить', exact: true }).click();
    await visible(page.getByRole('button', { name: new RegExp(title) }));
    await page.getByRole('tab', { name: 'Готовность' }).click();
    await visible(requirementRow().getByText('В работе', { exact: true }));
    await caption(page, 'Сводка пересчиталась после изменения статуса задачи.', 2900);

    await page.getByRole('tab', { name: 'Доска' }).click();
    await page.getByRole('button', { name: new RegExp(title) }).click();
    await page.getByLabel('Статус').selectOption('done');
    await page.getByRole('button', { name: 'Сохранить', exact: true }).click();
    await page.getByRole('tab', { name: 'Готовность' }).click();
    await visible(requirementRow().getByText('Нет подтверждений', { exact: true }));
    await caption(page, 'Задача завершена. До проверки нужно приложить ссылку на результат.');

    await page.getByRole('tab', { name: 'Доска' }).click();
    await page.getByRole('button', { name: new RegExp(title) }).click();
    await page.getByLabel('Ссылка на результат').fill(url);
    await page.getByRole('button', { name: 'Добавить ссылку' }).click();
    await visible(page.getByRole('link', { name: url }));
    await caption(page, 'Прикладываем ссылку на результат. Можно использовать ссылку на коммит или запрос на слияние.');
    await page.getByRole('button', { name: 'Закрыть диалог' }).click();
    await page.getByRole('tab', { name: 'Готовность' }).click();
    await visible(requirementRow().getByText('Готово к проверке', { exact: true }));
    await page.reload();
    await visible(requirementRow().getByText('Готово к проверке', { exact: true }));
    await caption(page, 'Результат сохранён на сервере. После перезагрузки требование остаётся готовым к проверке.', 3900);

    const controls = await browser.newContext();
    const source = await controls.newPage();
    await source.goto(origin + '/demo/moodle');
    await source.getByRole('button', { name: 'Изменить описание и срок' }).click();
    await page.getByRole('tab', { name: 'Обзор' }).click();
    await page.getByRole('button', { name: 'Обновить из Moodle' }).click();
    await visible(page.getByRole('button', { name: 'Подтвердить сверку' }));
    await caption(page, 'После изменения задания Moodle появляется новая редакция. Команда отдельно подтверждает сверку.', 3800);
    await page.getByRole('button', { name: 'Подтвердить сверку' }).click();
    await page.getByRole('button', { name: 'Подтвердить сверку' }).waitFor({ state: 'hidden' });
    await source.getByRole('button', { name: 'Отключить веб-сервисы' }).click();
    await page.getByRole('button', { name: 'Обновить из Moodle' }).click();
    await visible(page.getByText(/Последняя успешная синхронизация/));
    await caption(page, 'Moodle недоступен. StudyTask сообщает время последнего обновления, локальная доска доступна.', 4400);
    const continueButton = page.getByRole('button', { name: 'Продолжить работу' });
    const continueLink = page.getByRole('link', { name: 'Продолжить работу' });
    if (await continueButton.isVisible()) await continueButton.click();
    else if (await continueLink.isVisible()) await continueLink.click();
    else await page.getByRole('tab', { name: 'Доска' }).click();
    await visible(page.getByRole('button', { name: new RegExp(title) }));
    await caption(page, 'Задача, связи и подтверждения доступны во время отказа Moodle.', 2750);
    await page.getByRole('tab', { name: 'Обзор' }).click();
    await page.getByRole('button', { name: 'Обновить из Moodle' }).click();
    await visible(page.getByRole('button', { name: 'Повторить', exact: true }));
    await source.getByRole('button', { name: 'Восстановить веб-сервисы' }).click();
    await page.getByRole('button', { name: 'Повторить', exact: true }).click();
    await visible(page.getByText('Данные Moodle обновлены', { exact: true }));
    assert.equal(await page.getByRole('button', { name: 'Подтвердить сверку' }).count(), 0);
    await caption(page, 'Повторяем запрос после восстановления Moodle. Подтверждённая редакция сохранена.');
    await controls.close();

    await login(page, /Ирина · преподаватель/);
    await page.getByRole('link', { name: course }).click();
    await visible(page.getByText('Группа 11', { exact: true }).first());
    await caption(page, 'Преподаватель открывает список команд своего курса и видит их готовность.');
    await page.getByRole('link', { name: 'Открыть проект' }).first().click();
    await visible(page.getByText('Исходное задание Moodle', { exact: true }));
    assert.ok(page.url().includes(project));
    await page.getByRole('tab', { name: 'Готовность' }).click();
    await visible(requirementRow().getByText('Готово к проверке', { exact: true }));
    await caption(page, 'Преподаватель видит готовность требования и может открыть результат команды.', 3500);
    await page.getByRole('tab', { name: 'Доска' }).click();
    await visible(page.getByRole('button', { name: new RegExp(title) }));
    assert.equal(await page.getByRole('button', { name: 'Добавить задачу' }).count(), 0);
    await caption(page, 'Задачи команды доступны преподавателю для чтения. Редактирование остаётся у команды.', 4400);
    assert.deepEqual(errors, []);
    console.log('Exercise succeeded:', origin, project);
  } catch (error) {
    await page.screenshot({ path: '/tmp/studytask-' + (useFirefox ? 'firefox' : 'chrome') + '-failed.png' }).catch(() => {});
    throw error;
  } finally {
    await context.close();
    if (video) console.log('Recording:', await video.path());
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
