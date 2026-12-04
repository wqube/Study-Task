# Контракты StudyTask (проект, не работающий API)

## Общие правила

Основание: FR-01–FR-19, NFR-01–NFR-03 и FR-V01–FR-V03. StudyTask использует HTTPS, префикс `/api/v1` и JSON UTF-8. Внутренние идентификаторы передаются строками UUID, идентификаторы Moodle — целыми числами. Даты передаются в ISO 8601 UTC или null. Для пагинируемых списков используются `items` и `next_cursor`. Лимит по умолчанию 50, максимум 100. Сессия хранится в HttpOnly Secure cookie с SameSite=Lax после завершения LTI. Для изменяющих запросов нужен CSRF-токен. LTI callback отдельно проверяется через одноразовые state и nonce. UI и API работают на одном origin. Роль определяется по установленной сессии и членству.

Для каждого обращения сервер выводит вуз из проверенной сессии, а не из доверенного поля тела запроса, затем проверяет курс и команду. На чужой объект возвращает 404, не раскрывая существование. 401 — сессии нет, 403 — действие недоступно роли над видимым объектом. Секреты и id_token не попадают в журналы.

## Основные endpoint-ы

Запрос `POST /tasks/{id}/result-links` прикрепляет ссылку на результат задачи. `TaskResultLinkDto` содержит адрес ссылки и идентификатор задачи `taskId`.

| Метод и путь | Вход | Успех | Кто |
| --- | --- | --- | --- |
| GET /me | — | 200: user, courseRoles, adminConnectionIds | Любая подтверждённая сессия |
| GET /courses | cursor?, limit? | 200: items CourseDto | Курсы пользователя; admin не получает их автоматически |
| GET /courses/{id}/projects | cursor?, limit? | 200: items ProjectSummaryDto | Преподаватель курса; студент получает только свои команды |
| GET /courses/{id}/assignments | cursor?, limit? | 200: items AssignmentChoiceDto; отказ Moodle 503 | Пользователь курса |
| GET /courses/{id}/teams | cursor?, limit? | 200: items TeamDto | Преподаватель — все; студент — свои |
| POST /projects | moodleAssignmentId: integer, teamId: UUID | 201 ProjectDto, существующий 200, отказ при первом импорте 503 | Координатор этой команды |
| POST /teams/{id}/invitations | expiresAt | 201: id, token (однократно), expiresAt | Координатор |
| POST /invitations/accept | token | 200 TeamMemberDto | Студент соответствующего курса |
| POST /assignments/{id}/sync | — | 200: assignment (AssignmentDto), changed (boolean); отказ 503 | Преподаватель курса или координатор команды с проектом по этому заданию |
| POST /projects/{id}/review | revision: integer | 200 ProjectDto; устаревшая revision → 409 | Координатор проекта |
| GET /projects/{id} | — | 200 ProjectDto | Команда или преподаватель курса |
| GET /projects/{id}/requirements | cursor?, limit? | 200: items RequirementDto | Чтение проекта |
| POST /projects/{id}/requirements | text: string (1..4000), code: string (1..20) | 201 RequirementDto | Команда |
| PATCH /requirements/{id} | text: string (1..4000) | 200 RequirementDto | Команда |
| GET /projects/{id}/tasks | assignee=me?, cursor?, limit? | 200: items TaskDto | Чтение проекта |
| POST /projects/{id}/tasks | title, description?, assigneeId?, dueAt?, parentId? | 201 TaskDto (todo) | Команда |
| PATCH /tasks/{id} | version, title?, description?, status?, assigneeId?, dueAt? | 200 TaskDto; конфликт 409 | Команда |
| PUT /requirements/{rid}/tasks/{tid} | — | 204, повтор также 204 | Команда общего проекта |
| DELETE /requirements/{rid}/tasks/{tid} | — | 204 | Команда общего проекта |
| POST /tasks/{id}/result-links | url: HTTP(S) до 2000 символов | 201 TaskResultLinkDto | Команда |
| DELETE /result-links/{id} | — | 204 | Команда |
| POST /tasks/{id}/comments | body: string (1..4000) | 201 CommentDto | Команда; Could |
| GET /projects/{id}/readiness | — | 200: counts, items, needsReview | Команда или преподаватель |
| GET /projects/{id}/export.csv | — | 200 text/csv UTF-8 | Чтение проекта; Could |
| GET /connections/{id} | — | 200 ConnectionPublicDto | AdminGrant своей установки |
| PUT /connections/{id} | baseUrl, issuer, clientId, deploymentId, jwksUrl, authUrl, serviceSecret? | 200 ConnectionPublicDto (без секрета) | AdminGrant своей установки |
| POST /connections/{id}/check | — | 200: available, checkedAt; отказ 503 | AdminGrant своей установки |

Регистрация первого подключения и AdminGrant — операция администратора развёртывания вне пользовательского API MVP. Методы управления составом курса и командами берут данные из заранее проверенного контекста/настроек; массовое управление вузами не входит в прототип.

### Первичное получение задания

`GET /courses/{id}/assignments` получает разрешённые задания проверенного курса для выбора в форме. При `POST /projects` сервер проверяет роль координатора и определяет курс по `teamId`. Он связывает `moodleAssignmentId` с этим курсом и использует существующую копию либо запрашивает задание через адаптер. При первом импорте копия Assignment и проект фиксируются в одной транзакции. Повторное создание возвращает существующий ProjectDto. После создания проекта `POST /assignments/{id}/sync` обновляет копию по её внутреннему UUID.

## DTO и примеры

CourseDto: `{id, title}`. TeamDto: `{id, courseId, name}`. TeamMemberDto: `{teamId, userId, role}`. ProjectDto: `{id, assignmentId, teamId, reviewedRevision, version}`. RequirementDto: `{id, projectId, code, text, taskIds}`. TaskDto: `{id, projectId, title, description, assigneeId, dueAt, parentId, status, version, requirementIds, resultLinks}`. TaskResultLinkDto: `{id, taskId, authorId, url, createdAt}`. CommentDto: `{id, taskId, authorId, body, createdAt}`.

AssignmentChoiceDto: `{moodleAssignmentId, title, dueAt}`. AssignmentDto: `{id, courseId, title, description, dueAt, sourceUrl, revision, lastSyncedAt}`. ProjectSummaryDto: `{project, teamName, assignmentTitle, counts, needsReview}`. ConnectionPublicDto: `{id, baseUrl, issuer, clientId, deploymentId, jwksUrl, authUrl, status}`. Внутренние связи работают по UUID. Код «T-17» используется как подпись в интерфейсе. Коды `todo`, `doing` и `done` ссылаются на справочник TaskStatus.

PATCH `/api/v1/tasks/70000000-0000-4000-8000-000000000017`:

```json
{"version": 3, "status": "done"}
```

Ответ 200:

```json
{"id":"70000000-0000-4000-8000-000000000017","projectId":"60000000-0000-4000-8000-000000000001","title":"Описать API","description":"Основные методы","assigneeId":null,"dueAt":null,"parentId":null,"status":"done","version":4,"requirementIds":[],"resultLinks":[]}
```

Завершение задачи без ссылки разрешено; сводка отдельно покажет отсутствие подтверждения. Некорректный статус, пустое название и ссылка с javascript: возвращают 422. Сервер только хранит ссылку и не загружает её содержимое. HTML из Moodle очищается разрешённым sanitization-слоем либо выводится как текст; пользовательский текст экранируется.

GET readiness возвращает:

```json
{"counts":{"noTasks":1,"inProgress":1,"missingResultLinks":1,"ready":1},"needsReview":false,"items":[{"requirementId":"80000000-0000-4000-8000-000000000001","state":"noTasks","taskIds":[]},{"requirementId":"80000000-0000-4000-8000-000000000002","state":"inProgress","taskIds":["70000000-0000-4000-8000-000000000017"]},{"requirementId":"80000000-0000-4000-8000-000000000003","state":"missingResultLinks","taskIds":["70000000-0000-4000-8000-000000000018"]},{"requirementId":"80000000-0000-4000-8000-000000000004","state":"ready","taskIds":["70000000-0000-4000-8000-000000000019"]}]}
```

Это отдельный демонстрационный ответ, не продолжение предыдущего PATCH. Сводка возвращается по всему проекту, без пагинации счётчиков; items при больших данных следует вынести в отдельный пагинируемый endpoint до production.

Ошибка 503:

```json
{"error":{"code":"MOODLE_UNAVAILABLE","message":"Не удалось обновить задание","details":{"lastSyncedAt":"2026-10-23T05:30:00Z"},"requestId":"demo-request-01"}}
```

Прочие коды: VALIDATION_ERROR (422), VERSION_CONFLICT (409), REVISION_CHANGED (409), FORBIDDEN (403), NOT_FOUND (404). Транзакции создания проекта и принятия приглашения защищаются UNIQUE и блокировкой; повтор создания проекта возвращает существующий.

## LTI и адаптер Moodle

`GET|POST /lti/login`: получает iss, login_hint, target_link_uri, lti_message_hint?; выбирает зарегистрированную конфигурацию, создаёт одноразовые state/nonce и перенаправляет в разрешённый authorization endpoint. `POST /lti/launch`: form-urlencoded `{id_token,state}`; проверяет state, подпись JWT по доверенному JWKS, iss, aud/azp, exp/iat, nonce, message_type, version, deployment_id, target_link_uri. Неподтверждённые issuer и URL отклоняются. Начало login не является выдачей доступа. Для межсайтового POST одноразовое состояние хранится сервером с безопасным механизмом корреляции; обычную SameSite=Lax cookie нельзя считать гарантированно переданной в callback.

После проверки LTI subject связывается с User, context — с Course, роль — с CourseMember. Роль преподавателя действует в рамках этого курса. StudyTask использует сопоставленный Moodle Course ID для получения списка заданий. Конкретное задание выбирается из списка и проверяется в этом же курсе. Успех запуска ведёт к созданию сессии и 303 в интерфейс, отказ — к 401/403.

### Методы внешнего API Moodle

| Метод | Назначение | Вход | Что используется из ответа |
| --- | --- | --- | --- |
| `mod_assign_get_assignments` | Список заданий курса, первичный импорт и обновление выбранного Assignment | `courseids` с одним ID курса Moodle | `courses[].assignments[]`: `id`, `name`, `intro`, `duedate`, `cmid`. Для импорта или обновления выбирается запись по `id`. |

Метод указан как кандидат по [контракту Moodle 5.0](https://github.com/moodle/moodle/blob/MOODLE_500_STABLE/mod/assign/externallib.php). Администратор вуза подтверждает его наличие, доступ к нужному курсу и разрешённый набор полей на конкретной установке. Если Moodle вернул отказ или отсутствуют обязательные поля, операция сообщает об ошибке. Для URL задания адаптер использует адрес установки Moodle и идентификатор модуля курса `cmid`.

### Сигнатуры внутренних интерфейсов

```python
class MoodleGateway:
    async def list_assignments(self, connection_id: UUID,
                               course_id: int) -> list[AssignmentChoiceDto]: ...

    async def fetch_assignment(self, connection_id: UUID,
                               course_id: int, assignment_id: int) -> AssignmentSnapshot: ...

class AccessService:
    async def require_project(self, user_id: UUID, project_id: UUID,
                              action: Literal['read', 'write', 'coordinate']) -> ProjectScope: ...

class AssignmentService:
    async def sync(self, scope: AssignmentScope) -> SyncResult: ...

class ReadinessService:
    async def get(self, scope: ProjectScope) -> ReadinessDto: ...
```

AssignmentSnapshot содержит externalCourseId, externalAssignmentId, title, description, dueAt и sourceUrl. Перед внешним вызовом сервер проверяет права пользователя на курс. Срок 0 или отсутствие срока Moodle преобразуется в null, даты нормализуются в UTC. Успешное обновление меняет время синхронизации. Номер редакции повышается при изменении описания или срока. При отказе последняя успешная копия и её время сохраняются.

Конфигурация разрешает только заранее проверенные HTTPS-хосты; нельзя передавать произвольный URL в fetch_assignment. Общий бюджет внешнего запроса 8 секунд, автоматических повторов нет; ошибки сети и прав переводятся в контролируемый ответ без частичной перезаписи. Внутренние задачи продолжают работать с PostgreSQL.
