# StudyTask · лабораторная работа № 3

StudyTask помогает команде разложить задание Moodle на требования и задачи, распределить работу, приложить результаты и проверить готовность каждого требования. Преподаватель видит сводки команд своего курса. Сдача и оценивание проходят в Moodle.

[Отчёт для защиты](Отчёт.md) · [Видеодемонстрация](demo/studytask-demo.mp4) · [Последний комплект ЛР2](../lab2_2026/README.md)

## Запуск демостенда

Требуется Python 3.12 или новее. Команды запускаются из корня репозитория.

```sh
cd lab3
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
cd backend
STUDYTASK_DEMO=1 ../.venv/bin/python -m uvicorn studytask.main:app --host 127.0.0.1 --port 8000
```

Откройте [учебный Moodle](http://127.0.0.1:8000/demo/moodle). Вход выполняет полный обмен LTI 1.3 с подписью RS256, а задания и составы групп импортируются через HTTP. SQLite создаётся при первом запуске в `backend/studytask.sqlite3`. Для отдельного прогона укажите `STUDYTASK_DATABASE_URL=sqlite:////путь/к/новому.sqlite3`.

1. Откройте StudyTask как Михаил, выберите курс и создайте проект по групповому заданию. Для проверки назначения второго участника войдите как Никита один раз, затем вернитесь к Михаилу через учебный Moodle.
2. Создайте требование и задачу. Свяжите их, назначьте участника, завершите задачу и добавьте ссылку на результат. Проверьте четыре состояния готовности.
3. Измените описание и срок на странице учебного Moodle. В проекте обновите данные и подтвердите сверку редакции. Затем отключите веб-сервисы Moodle и повторите обновление. Доска останется доступна, а сообщение покажет время последней успешной синхронизации.
4. Откройте проект как преподаватель Ирина и проверьте сводку. Для проверки изоляции также доступны другая группа, другой курс, студент без группы и студент с неоднозначным членством.

Документация работающего API доступна по [OpenAPI UI](http://127.0.0.1:8000/docs).

## Проверки

```sh
cd lab3/backend
../.venv/bin/python -m pytest -q
```

Браузерный сценарий [browser-check.cjs](demo/browser-check.cjs) запускается на свежей демонстрационной базе, поскольку он создаёт проект и меняет состояние учебного Moodle. Из `lab3` установите Playwright командой `npm install --no-save playwright`, затем выполните `npx playwright install chromium firefox`. Запустите `node demo/browser-check.cjs` для Chromium или `STUDYTASK_FIREFOX=1 node demo/browser-check.cjs` для Firefox. Сценарий принимает `STUDYTASK_TEST_ORIGIN` для другого адреса. При `STUDYTASK_RECORD=1` он записывает WebM и выводит путь к файлу.

## PostgreSQL и подключение Moodle

1. В каталоге `lab3` скопируйте `.env.example` в `.env`, задайте внешний HTTPS-адрес, пароль PostgreSQL и токен веб-сервисов Moodle. Для подстановки в строку подключения используйте URL-безопасный пароль. Сохраните сертификат и его ключ в `certs/fullchain.pem` и `certs/privkey.pem`.
2. Выполните `docker compose up -d --build`. Сервис `migrate` применяет [SQL-миграции](backend/migrations) перед запуском приложения. Режим учебного Moodle включается отдельной переменной и в Compose выключен.
3. Зарегистрируйте внешний инструмент LTI 1.3 в Moodle с URL инициации `https://<адрес-study-task>/lti/login` и точным URL запуска `https://<адрес-study-task>/lti/launch`. Настройте открытие инструмента в новом окне или вкладке и передачу имени и идентификатора пользователя. Для непрямого сопоставления идентификаторов можно передать подписанные параметры `studytask_user_id=$User.id` и `studytask_course_id=$Context.id`.
4. Сопоставьте регистрацию и курс командой ниже. Параметр `--admin-sub` опционален и создаёт явное разрешение на настройки интеграции для указанного Moodle subject.
5. Для служебного токена включите только методы чтения `mod_assign_get_assignments`, `core_group_get_course_groups`, `core_group_get_groupings`, `core_group_get_group_members`. Проверьте права на чтение нужного курса и полей задания. Результат проверки можно увидеть в настройках Moodle под учётной записью с AdminGrant.

```sh
docker compose exec app python -m studytask.provision \
  --base-url 'https://moodle.example.edu' \
  --issuer 'https://moodle.example.edu' \
  --client-id '<client-id>' --deployment-id '<deployment-id>' \
  --auth-url 'https://moodle.example.edu/mod/lti/auth.php' \
  --jwks-url 'https://moodle.example.edu/mod/lti/certs.php' \
  --moodle-course-id 101 --lti-context-id 101 \
  --course-title 'Конструирование и проектирование ПО'
```

Адреса issuer, OIDC и JWKS возьмите из параметров реальной регистрации Moodle. StudyTask проверяет входящий токен платформы по её JWKS. Для исходящих сервисов LTI Advantage в этом сценарии ключи инструмента не требуются. Контракт параметров и последовательность запуска приведены в [LTI 1.3 Core](https://www.imsglobal.org/spec/lti/v1p3/).

Стенд проверен на локальной интеграции. Для подключения установки вуза нужны её параметры регистрации, доступ к курсу и служебный токен.
