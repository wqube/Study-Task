// Запуск: NODE_PATH=<каталог с playwright> node checks/ui-check.cjs
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const root=path.resolve(__dirname,'..');
(async()=>{
const browser=await chromium.launch({headless:true,executablePath:process.env.STUDYTASK_CHROME||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
const page=await browser.newPage({viewport:{width:1440,height:1000}});
const errors=[],external=[];
page.on('pageerror',e=>errors.push(e.message));
page.on('request',r=>{if(/^https?:/.test(r.url()))external.push(r.url())});
const tests=[];
async function check(label,fn){await fn();tests.push(label);}
const visible=async text=>{await page.getByText(text,{exact:true}).waitFor({state:'visible'});};
const tab=async name=>page.getByRole('tab',{name,exact:true}).click();
await page.goto('file://'+root+'/prototype/index.html');
await check('Преподаватель: курс → команды → проект → готовность',async()=>{
 await page.getByRole('link',{name:/Проектирование ПО Семестровый/}).click();
 await page.getByRole('link',{name:'Открыть проект',exact:true}).click();
 await tab('Готовность');await visible('Покрытие требований');
 await page.getByRole('button',{name:'Подробнее →'}).first().click();
 assert(await page.getByRole('dialog').isVisible());
 await page.keyboard.press('Escape');assert(!await page.getByRole('dialog').isVisible());
});
await page.screenshot({path:root+'/checks/01_teacher.png',fullPage:true});
await check('Преподаватель: задача доступна в режиме чтения',async()=>{
 await tab('Доска');await page.getByRole('button',{name:/T-17/}).click();
 assert(await page.locator('#task-title').isDisabled());await visible('Режим просмотра преподавателя');
 assert(await page.getByRole('checkbox',{name:/R-02/}).isDisabled());
 await page.getByRole('button',{name:'Закрыть',exact:true}).click();
});
await check('Координатор: форма создания проекта открывает существующий проект',async()=>{
 await page.locator('#role').selectOption('Координатор');
 await page.getByRole('link',{name:'Команды курса',exact:true}).click();
 await page.getByRole('button',{name:'Создать проект команды',exact:true}).click();
 await page.getByRole('button',{name:'Открыть проект команды',exact:true}).click();await page.getByRole('heading',{name:'Семестровый проект',exact:true}).waitFor();
});
await check('Координатор: форма требования, обязательное поле, подтверждение, без записи',async()=>{
 await page.getByRole('button',{name:'Добавить требование',exact:true}).click();
 assert.equal(await page.locator('#req-text').evaluate(e=>e.checkValidity()),false);
 await page.locator('#req-text').fill('Резервное копирование');
 await page.getByRole('button',{name:'Показать результат сохранения',exact:true}).click();await visible('Изменения готовы');
 await page.getByRole('button',{name:'Вернуться в проект',exact:true}).click();
 assert.equal(await page.locator('.requirement').count(),4);
});
await check('Координатор: доска, фильтр по участнику, диалог задачи',async()=>{
 await tab('Доска');assert.equal(await page.locator('.task').count(),3);
 await page.locator('#mine').check();assert.equal(await page.locator('.task').count(),2);
 await page.getByRole('button',{name:/T-17/}).click();
 await page.locator('#status').selectOption({label:'Готово'});
 await page.locator('#result-url').fill('https://example.edu/demo/result');
 await page.getByRole('button',{name:'Показать результат сохранения',exact:true}).click();await visible('Изменения готовы');
 await page.getByRole('button',{name:'Вернуться в проект',exact:true}).click();
});
await page.screenshot({path:root+'/checks/02_board.png',fullPage:true});
await check('FR-11: привязка и отвязка отражаются в задаче, требованиях и сводке',async()=>{
 await page.getByRole('button',{name:/T-17/}).click();
 const link = page.getByRole('checkbox',{name:/R-04/});
 const save = page.getByRole('button',{name:'Показать результат сохранения',exact:true});
 const back = page.getByRole('button',{name:'Вернуться в проект',exact:true});
 const r04 = page.locator('[data-requirement="R-04"]');
 await link.check();
 await save.click();await back.click();
 assert.match(await page.getByRole('button',{name:/T-17/}).innerText(),/R-02, R-04/);
 await tab('Готовность');
 assert.match(await r04.innerText(),/T-17/);
 assert.equal(await r04.locator('.pill').innerText(),'В работе');
 assert.equal(await page.locator('.stat').filter({hasText:'Без задач'}).locator('strong').innerText(),'0');
 await r04.getByRole('button',{name:'Подробнее →'}).click();
 await page.getByRole('dialog').getByText('T-17 · Описать API',{exact:true}).waitFor();
 await page.getByRole('dialog').getByRole('button',{name:'Закрыть',exact:true}).click();
 await tab('Доска');
 await page.getByRole('button',{name:/T-17/}).click();
 assert(await link.isChecked());
 await link.uncheck();
 await save.click();await back.click();
 assert.doesNotMatch(await page.getByRole('button',{name:/T-17/}).innerText(),/R-04/);
 await tab('Готовность');
 assert.equal(await r04.locator('.pill').innerText(),'Без задач');
 assert.equal(await page.locator('.stat').filter({hasText:'Без задач'}).locator('strong').innerText(),'1');
});
await check('Изменение задания: предупреждение и подтверждение сверки',async()=>{
 await page.getByRole('button',{name:'Обновить из Moodle',exact:true}).click();
 await visible('Задание изменилось.');
 assert.match(await page.locator('.source p').innerText(),/описать сценарий отказа Moodle/);
 assert.match(await page.locator('.source .hint').innerText(),/02\.11\.2026.*08:35/);
 await page.getByRole('button',{name:'Подтвердить сверку редакции',exact:true}).click();
 assert.equal(await page.locator('.notice').count(),0);
 assert((await page.locator('.source').innerText()).includes('02.11.2026'));
});
await check('Отказ Moodle: продолжение работы и повтор сохраняют редакцию задания',async()=>{
 await page.getByRole('button',{name:'Показать отказ Moodle',exact:true}).click();await visible('Moodle недоступен');
 assert.match(await page.locator('.source p').innerText(),/08:35/);
 await page.getByRole('button',{name:'Продолжить работу',exact:true}).click();
 assert.equal(await page.getByRole('tab',{name:'Доска',exact:true}).getAttribute('aria-selected'),'true');
 await page.getByRole('button',{name:'Показать отказ Moodle',exact:true}).click();
 await page.getByRole('button',{name:'Повторить',exact:true}).click();await page.getByRole('heading',{name:'Семестровый проект',exact:true}).waitFor();
 assert.match(await page.locator('.source .hint').innerText(),/02\.11\.2026.*Редакция 2.*08:40/);
 assert.equal(await page.locator('.notice').count(),0);
});
await check('Студент: только своя команда, форма приглашения, настройки закрыты в UI',async()=>{
 await page.locator('#role').selectOption('Студент');
 await page.getByRole('link',{name:'Команды курса',exact:true}).click();assert.equal(await page.getByText('Бета',{exact:true}).count(),0);
 await page.getByRole('button',{name:'Присоединиться по приглашению',exact:true}).click();
 await page.locator('#invite-code').fill('DEMO');await page.getByRole('button',{name:'Показать результат сохранения',exact:true}).click();
 await page.getByRole('button',{name:'Вернуться в проект',exact:true}).click();
 await page.goto('file://'+root+'/prototype/index.html#settings');await visible('Настройки недоступны');
});
await check('Администратор: проверка и состояние сохранения подключения',async()=>{
 await page.locator('#role').selectOption('Администратор');await visible('Подключение Moodle');
 await page.getByRole('button',{name:'Проверить подключение',exact:true}).click();assert((await page.locator('#connection-result').innerText()).includes('Сеть не использовалась'));
 await page.getByRole('button',{name:'Показать результат сохранения',exact:true}).click();assert((await page.locator('#connection-result').innerText()).includes('не записаны'));
});
await page.screenshot({path:root+'/checks/03_settings.png',fullPage:true});
await check('Узкий экран 390px: без горизонтального переполнения оболочки',async()=>{
 await page.setViewportSize({width:390,height:844});
 for(const route of ['courses','teams','project','error','settings']){
  await page.locator('#role').selectOption(route==='settings'?'Администратор':'Координатор');
  await page.goto('file://'+root+'/prototype/index.html#'+route);
  if(route==='settings')await page.locator('#role').selectOption('Администратор');
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),route);
 }
});
await check('Нулевые ошибки JavaScript и сетевые обращения',async()=>{assert.deepEqual(errors,[]);assert.deepEqual(external,[]);});
// SVG рендерятся как самостоятельные изображения, без сетевых ресурсов.
await page.setViewportSize({width:1800,height:1300});
for(const file of fs.readdirSync(root+'/diagrams').filter(f=>f.endsWith('.svg'))){
 await page.setContent('<html><body style="margin:0;background:white"><img style="display:block;max-width:1780px;max-height:1280px;margin:10px auto" src="file://'+root+'/diagrams/'+file+'"></body></html>');
 await page.locator('img').evaluate(e=>e.decode());await page.screenshot({path:'/tmp/studytask-'+file.replace('.svg','.png')});
}
fs.writeFileSync(root+'/checks/result.json',JSON.stringify({browser:await browser.version(),viewport:'1440×1000; mobile 390×844',tests,errors,externalRequests:external},null,2));
console.log(JSON.stringify({passed:tests.length,browser:await browser.version(),errors,external},null,2));
await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
