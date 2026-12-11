const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { mkdir, mkdtemp } = require('node:fs/promises');
const { join } = require('node:path');
const { setTimeout: pause } = require('node:timers/promises');
const { chromium } = require(process.env.STUDYTASK_PLAYWRIGHT || 'playwright');
const { installDemoCursor, setDemoCaption } = require('./demo-overlays.cjs');

const origin = process.env.STUDYTASK_TEST_ORIGIN || 'http://127.0.0.1:8000';
const viewport = { width: 1366, height: 768 };
const fps = 25;
const fadeFrames = 5;
const teamName = 'Альфа';
const requirementName = 'Спроектировать модель данных';
const taskName = 'Собрать ER-диаграмму';
const courseName = 'Проектирование ПО';

const visible = locator => locator.waitFor({ state: 'visible', timeout: 12000 });
const button = (page, name) => page.getByRole('button', { name, exact: true });
const heading = (page, name) => page.getByRole('heading', { name, exact: true });
const tab = (page, name) => page.getByRole('tab', { name, exact: true });

function presenter(page, startedAt) {
  const elapsed = () => (performance.now() - startedAt) / 1000;
  const cuts = [];
  let start;
  let position = { x: 1120, y: 630 };

  async function point(locator) {
    await visible(locator);
    const scrolled = await locator.evaluate(element => {
      const box = element.getBoundingClientRect();
      const stickyBar = document.querySelector('.bar');
      const top = stickyBar?.getBoundingClientRect().bottom ?? 0;
      const insideDialog = element.closest('dialog[open]');
      if (box.top >= (insideDialog ? 0 : top) && box.bottom <= innerHeight - 20) return false;
      element.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
      return true;
    });
    if (scrolled) await pause(370);
    const box = await locator.boundingBox();
    assert.ok(box, 'The control must be visible before moving the cursor');
    const target = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    const steps = 16;
    for (let step = 1; step <= steps; step++) {
      const fraction = step / steps;
      const progress = fraction ** 2 * (3 - 2 * fraction);
      await page.mouse.move(
        position.x + (target.x - position.x) * progress,
        position.y + (target.y - position.y) * progress,
      );
      if (step < steps) await pause(21);
    }
    position = target;
  }

  // Keep the pressed button and the loaded page, and omit the LTI handoff.
  async function landed(after, departedAt) {
    await visible(after);
    // Recording starts asynchronously, so leave a margin around the navigation.
    cuts.push({ start: departedAt - 0.24, end: elapsed() + 0.18 });
    await pause(220);
    await page.mouse.move(position.x + 1, position.y);
  }

  async function click(locator, after) {
    await point(locator);
    await pause(120);
    await page.mouse.down();
    await pause(after ? 440 : 160);
    const departedAt = elapsed();
    await page.mouse.up();
    if (after) await landed(after, departedAt);
  }

  async function choose(locator, value, after) {
    await point(locator);
    await locator.focus();
    await pause(after ? 480 : 240);
    const departedAt = elapsed();
    await locator.selectOption(value);
    if (after) await landed(after, departedAt);
  }

  return {
    page,
    cuts,
    get start() { return start; },
    async begin(text, delay) {
      await page.mouse.move(position.x, position.y);
      await setDemoCaption(page, text);
      start = elapsed();
      await pause(delay);
    },
    async caption(text, delay = 0) {
      await setDemoCaption(page, text);
      if (delay) await pause(delay);
    },
    click,
    choose,
    async type(locator, text) {
      await click(locator);
      await locator.pressSequentially(text, { delay: 64 });
      assert.equal(await locator.inputValue(), text);
      await pause(420);
    },
  };
}

async function captureChapter(browser, directory, name, perform, storageState) {
  console.log(`Recording ${name}`);
  const context = await browser.newContext({
    viewport, locale: 'ru-RU', timezoneId: 'Europe/Samara', storageState,
    recordVideo: { dir: directory, size: viewport },
  });
  let video;
  let scene;
  let result;
  const errors = [];
  try {
    await context.addInitScript(installDemoCursor);
    const startedAt = performance.now();
    const page = await context.newPage();
    video = page.video();
    page.on('pageerror', error => errors.push(error.message));
    scene = presenter(page, startedAt);
    result = await perform(scene, context);
    assert.deepEqual(errors, []);
  } finally {
    await context.close();
  }
  return { name, file: await video.path(), start: scene.start, cuts: scene.cuts, result };
}

async function createTeam({ page, begin, click, type, caption }, context) {
  await page.addInitScript(() => {
    document.addEventListener('DOMContentLoaded', () => {
      const style = document.createElement('style');
      style.textContent = 'input[name="inviteLink"] { -webkit-text-security: disc; }';
      document.head.append(style);
    }, { once: true });
  });
  await page.goto(origin + '/demo/moodle');
  await visible(heading(page, 'Семестровый проект'));
  await begin('Учебный Moodle · «Семестровый проект»', 3200);

  const create = button(page, 'Создать команду');
  await click(page.getByRole('link', { name: 'Открыть в StudyTask', exact: true }), create);
  await caption('StudyTask открыл это же задание. Координатор создаёт команду.', 1800);
  await click(create);

  const dialog = page.getByRole('dialog');
  await type(dialog.getByLabel('Название команды'), teamName);
  await click(button(dialog, 'Создать команду'));
  await visible(tab(page, 'Требования'));
  const project = page.url();
  await pause(1400);

  await click(button(page, 'Пригласить участника'));
  const invite = await dialog.getByLabel('Ссылка для приглашения').inputValue();
  await caption('Координатор передаёт приглашение однокурснику.', 2850);
  return { project, invite, storageState: await context.storageState() };
}

async function joinTeam({ page, begin, choose, click, caption }, { invite, project }) {
  await page.goto(invite);
  await visible(heading(page, 'Вход через Moodle'));
  await begin('Однокурсник · вход по ссылке-приглашению', 2500);

  const accept = button(page.getByRole('dialog'), 'Принять приглашение');
  await choose(page.getByLabel('Демо-роль'), 'student', accept);
  await caption('Никита подтверждает вступление в команду.', 1600);
  await click(accept);
  await visible(heading(page, 'Семестровый проект'));
  assert.equal(page.url(), project);
  await caption('Участник видит проект той же команды.', 3200);
}

async function projectWork({ page, begin, click, type, choose, caption }, project) {
  await page.goto(project);
  await visible(tab(page, 'Требования'));
  await begin('Координатор · требования и задачи команды', 2200);

  const dialog = page.getByRole('dialog');
  await click(button(page, 'Добавить требование'));
  await type(dialog.getByLabel('Текст требования'), requirementName);
  await click(button(dialog, 'Сохранить'));
  await visible(heading(page, requirementName));
  await pause(950);

  await click(tab(page, 'Доска'));
  await visible(button(page, 'Добавить задачу'));
  await caption('Создаём задачу по выделенному требованию.', 850);
  await click(button(page, 'Добавить задачу'));
  await type(dialog.getByLabel('Название'), taskName);
  await click(button(dialog, 'Создать'));
  const task = page.getByRole('button', { name: new RegExp(taskName) });
  await visible(task);
  await pause(1000);
  await click(task);
  await caption('Связываем задачу с требованием и назначаем ответственного.');

  const link = page.waitForResponse(response =>
    response.request().method() === 'PUT' && response.url().includes('/requirements/'));
  await click(dialog.getByRole('checkbox', { name: new RegExp(requirementName) }));
  assert.equal((await link).status(), 204);
  await choose(dialog.getByLabel('Ответственный'), { label: 'Никита Малышонков' });
  await choose(dialog.getByLabel('Статус'), 'done');
  await type(dialog.getByLabel('Ссылка на результат'), 'https://example.org/er');
  await click(button(dialog, 'Сохранить задачу'));
  await visible(task);
  await pause(1150);

  await click(tab(page, 'Готовность'));
  await visible(page.locator('.stat[data-state="ready"]').getByText('1', { exact: true }));
  await caption('Завершённая задача со ссылкой отмечена в сводке.', 3150);

  const simulate = button(page, 'Показать отказ Moodle');
  await click(simulate);
  await visible(heading(page, 'Moodle недоступен'));
  await visible(page.getByText(/Последняя успешная синхронизация:/));
  await caption('При отказе видна дата последнего успешного обновления.', 3200);
  await click(page.getByRole('link', { name: 'Продолжить работу', exact: true }));
  await visible(task);
  await caption('Сохранённые задачи остаются на доске.', 2500);

  await click(simulate);
  const retry = button(page, 'Повторить');
  await visible(retry);
  await caption('Отправляем запрос к Moodle повторно.', 2000);
  await click(retry);
  await visible(task);
  await visible(page.getByText('Данные Moodle обновлены', { exact: true }));
  await caption('Связь восстановилась. Задачи команды на месте.', 3200);
}

async function teacherOverview({ page, begin, click, caption }) {
  await page.goto(origin + '/demo/moodle/start/teacher');
  const course = page.locator('.course-card').filter({ has: heading(page, courseName) });
  await visible(course);
  await begin('Преподаватель · команды курса', 2350);

  await click(course.getByRole('link', { name: 'Открыть курс →', exact: true }));
  const team = page.getByRole('row').filter({ has: page.getByRole('cell', { name: teamName, exact: true }) });
  await visible(team.getByRole('cell', { name: '1 из 1', exact: true }));
  await caption('В списке видны участники и готовность команды.', 2100);
  await click(team.getByRole('link', { name: 'Открыть проект', exact: true }));
  await click(tab(page, 'Готовность'));
  await visible(heading(page, 'Покрытие требований'));
  await caption('Преподаватель открывает сводку проекта.', 2850);
}

async function connectionCheck({ page, begin, click, caption }) {
  await page.goto(origin + '/demo/moodle/start/admin');
  const settings = page.getByRole('link', { name: 'Открыть настройки Moodle', exact: true });
  await visible(settings);
  await begin('Администратор · настройки Moodle', 2200);
  await click(settings);
  await visible(heading(page, 'Подключение Moodle'));
  await pause(1650);
  await click(button(page, 'Проверить подключение'));
  await visible(page.getByText('Подключение доступно.', { exact: true }));
  await caption('Стенд подтвердил доступность учебного Moodle.', 3450);
}

function assemble(chapters, destination) {
  const filters = [];
  let offset = 0;
  chapters.forEach(({ name, file, start, cuts }, index) => {
    const duration = Number(execFileSync('ffprobe', [
      '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', file,
    ], { encoding: 'utf8' }));
    const intervals = [];
    let from = start;
    for (const cut of cuts) {
      intervals.push([from, cut.start]);
      from = cut.end;
    }
    intervals.push([from, duration]);
    const fragments = intervals.map(([first, last], part) => {
      const startFrame = Math.ceil(first * fps);
      const endFrame = Math.floor(last * fps);
      assert.ok(endFrame > startFrame, `Empty fragment in ${name}`);
      const label = `[segment${index}_${part}]`;
      filters.push(`[${index}:v]fps=${fps},trim=start_frame=${startFrame}:end_frame=${endFrame},setpts=PTS-STARTPTS,setsar=1${label}`);
      return { label, frames: endFrame - startFrame };
    });
    const track = `[chapter${index}]`;
    const clips = fragments.map(({ label }) => label).join('');
    const concat = fragments.length > 1 ? `concat=n=${fragments.length}:v=1:a=0,` : '';
    filters.push(`${clips}${concat}settb=1/${fps},format=yuv444p${track}`);
    const frames = fragments.reduce((total, fragment) => total + fragment.frames, 0);
    if (index === 0) {
      filters.push(`${track}null[mix0]`);
      offset = frames;
    } else {
      const at = (offset - fadeFrames) / fps;
      filters.push(`[mix${index - 1}]${track}xfade=transition=fade:duration=${fadeFrames / fps}:offset=${at}[mix${index}]`);
      offset += frames - fadeFrames;
    }
    console.log(`${name}: ${(frames / fps).toFixed(2)} s`);
  });
  execFileSync('ffmpeg', [
    '-hide_banner', '-loglevel', 'error', '-nostdin', '-filter_complex_threads', '2',
    ...chapters.flatMap(({ file }) => ['-i', file]),
    '-filter_complex', filters.join(';'), '-map', `[mix${chapters.length - 1}]`,
    '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18', '-preset', 'fast',
    '-movflags', '+faststart', destination,
  ], { stdio: 'inherit' });
}

async function main() {
  const parent = process.env.STUDYTASK_VIDEO_DIR || '/tmp/studytask-videos';
  await mkdir(parent, { recursive: true });
  const directory = await mkdtemp(join(parent, 'showcase-'));
  const browser = await chromium.launch({ executablePath: process.env.STUDYTASK_CHROME || undefined });
  const chapters = [];
  try {
    const intro = await captureChapter(browser, directory, 'Moodle and team', createTeam);
    chapters.push(intro);
    const team = intro.result;
    chapters.push(await captureChapter(browser, directory, 'Invitation', scene => joinTeam(scene, team)));
    chapters.push(await captureChapter(browser, directory, 'Project and outage',
      scene => projectWork(scene, team.project), team.storageState));
    chapters.push(await captureChapter(browser, directory, 'Teacher', teacherOverview));
    chapters.push(await captureChapter(browser, directory, 'Connection check', connectionCheck));
  } finally {
    await browser.close();
  }
  const destination = join(directory, 'studytask-demo.mp4');
  assemble(chapters, destination);
  console.log(`Recording: ${destination}`);
}

main().catch(error => { console.error(error); process.exitCode = 1; });
