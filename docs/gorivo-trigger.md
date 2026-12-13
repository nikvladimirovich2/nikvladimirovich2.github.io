# Gorivo: пятничный запуск сборщика через cron-job.org

> **TODO (до пт 18.12.2026, с компьютера):** выполнить шаги 1–3 ниже, затем написать ассистенту «Test run сделан».
> Задача: https://github.com/nikvladimirovich2/gorivo/issues/17

## Зачем
GitHub Actions запускает задания по расписанию с опозданием или пропускает их. 11.12.2026 не сработал ни один из
двух пятничных cron, и новые цены попали в приложение только в субботу, примерно на 10 ч позже. Поэтому пятничный
запуск `.github/workflows/gorivo.yml` теперь делается извне: cron-job.org вызывает GitHub API `workflow_dispatch`
с `poll=true`. Такой запуск проверяет must.gov.rs каждые 5 минут (до 5 ч), пока не появится уведомление этой
недели. Если уведомление уже есть, запуск сразу завершается.

Код уже в `main` (PR #5). Осталось сделать только шаги ниже.

## Чек-лист
- [ ] 1. Создать токен GitHub (fine-grained PAT)
- [ ] 2. Создать задание на cron-job.org
- [ ] 3. Нажать Test run и проверить запуск в Actions
- [ ] 4. Написать ассистенту, что Test run сделан: он проверит запуск со стороны GitHub
- [ ] 5. Пт 18.12: ассистент проверяет, что цены пришли в пятницу, и закрывает gorivo#17
- [ ] 6. Поставить в календарь напоминание за неделю до окончания срока токена: продлить токен и обновить заголовок в задании

## 1. Токен GitHub (fine-grained PAT)
Делать **с компьютера**: в приложении GitHub Mobile этого раздела нет, а в мобильном браузере кнопка
Generate token может не срабатывать.

Прямая ссылка: https://github.com/settings/personal-access-tokens/new
(или github.com → Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token)

- **Token name:** `cron-job.org gorivo trigger`
- **Expiration:** Custom → дата через 1 год (максимум)
- **Resource owner:** `nikvladimirovich2`
- **Repository access:** Only select repositories → выбрать `nikvladimirovich2.github.io`
- **Permissions** → Repository permissions → **Actions: Read and write**.
  Больше ничего не менять: Metadata: Read-only добавится сама.
- Нажать **Generate token**. Откроется окно подтверждения со списком прав — в нём ещё раз нажать **Generate token**.
- Сразу скопировать токен `github_pat_…`: второй раз GitHub его не покажет.

С этим токеном можно только запускать и смотреть workflow этого одного репозитория. Читать код и пушить нельзя.
Токен вставлять **только** в cron-job.org, никому его не отправлять, в том числе ассистенту.

Если кнопка не срабатывает: прокрутить форму вверх и поискать красный текст ошибки. Частые причины: не выбран
репозиторий, пустое имя, дата Expiration дальше чем через год.

## 2. Задание на cron-job.org
https://console.cron-job.org → зарегистрироваться → Cronjobs → **Create cronjob**

**Common**
- **Title:** `Gorivo prices (Friday)`
- **URL:**
  `https://api.github.com/repos/nikvladimirovich2/nikvladimirovich2.github.io/actions/workflows/gorivo.yml/dispatches`
- **Enable job:** вкл.
- **Execution schedule:** Custom
  - Days of week: только **Friday**
  - Hours: **13** и **16**
  - Minutes: **5**
  - Days of month / Months: все
- **Time zone:** **Europe/Belgrade**. Задаётся в настройках расписания задания или в Settings аккаунта.

**Advanced**
- **Request method:** `POST`
- **Headers** (4 штуки):
  - `Accept: application/vnd.github+json`
  - `Authorization: Bearer <ТОКЕН>`, где `<ТОКЕН>` — токен `github_pat_…` из шага 1
  - `X-GitHub-Api-Version: 2022-11-28`
  - `Content-Type: application/json`
- **Request body:**
  ```json
  {"ref":"main","inputs":{"poll":"true"}}
  ```
- **Timeout:** оставить по умолчанию, GitHub отвечает сразу.

**Notifications:** включить уведомление на e-mail при ошибке выполнения и при отключении задания после
повторных ошибок.

**Save.**

## 3. Проверка
1. cron-job.org → задание → **Test run** → ответ должен быть **`204 No Content`** (или `200`).
2. https://github.com/nikvladimirovich2/nikvladimirovich2.github.io/actions/workflows/gorivo.yml →
   появился запуск **«Gorivo prices (poll, dispatch)»**, и он завершился меньше чем за минуту
   («no new notices»: цены этой недели уже есть).

Ошибки в Test run:
- `401` / `403`: неверный токен, у токена нет права *Actions: Read and write* или срок токена истёк;
- `404`: опечатка в URL или токену не дан доступ к репозиторию `nikvladimirovich2.github.io`;
- `422`: ошибка в теле запроса (`ref` или имя input).

## Как это работает
- **Пт 13:05:** запуск проверяет сайт каждые 5 мин, пока не выйдет уведомление (обычно между 13:00 и 15:00).
  Новые цены попадают в `gorivo/prices.json` примерно через 5 мин после публикации.
- **Пт 16:05:** запасной вызов на случай, если первый не прошёл. Если цены уже есть, он сразу завершается.
- Пятничные cron в самом workflow и ежедневный запуск остаются запасными. У всех запусков общая concurrency group,
  поэтому одновременно в файл они не пишут.
- must.gov.rs иногда отвечает раннерам GitHub `403` (защита от ботов). При опросе в пятницу запрос просто
  повторится через 5 мин.
- Ручной запуск: Actions → Gorivo prices → Run workflow → отметить *poll*.
