# Gorivo: Friday trigger from cron-job.org

GitHub Actions starts scheduled runs late or drops them (on 11 Dec 2026 neither Friday cron ran, the prices
arrived 10 h late). So the Friday runs of `.github/workflows/gorivo.yml` are started from outside: cron-job.org
calls the GitHub API `workflow_dispatch` with `poll=true`. Such a run checks must.gov.rs every 5 minutes (up to
5 h) until this week's notice is in, and exits at once when it already is.

## 1. GitHub token (fine-grained PAT)
github.com → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token
- Token name: `cron-job.org gorivo trigger`
- Expiration: 1 year (add a calendar reminder to renew it and update the job)
- Resource owner: `nikvladimirovich2`
- Repository access: **Only select repositories** → `nikvladimirovich2.github.io`
- Permissions → Repository permissions → **Actions: Read and write** (Metadata: Read-only is added automatically).
  Nothing else: the token can start and view workflow runs of this one repository, it cannot read or push code.

Copy the token (`github_pat_…`); it is shown once. Paste it only into cron-job.org.

## 2. Job on cron-job.org
console.cron-job.org → sign up → Cronjobs → **Create cronjob**

**Common**
- Title: `Gorivo prices (Friday)`
- URL: `https://api.github.com/repos/nikvladimirovich2/nikvladimirovich2.github.io/actions/workflows/gorivo.yml/dispatches`
- Enable job: on
- Execution schedule: **Custom** → Days of week: **Friday** only, Hours: **13** and **16**, Minutes: **5**
  (days of month / months: every)
- Time zone (in the job's schedule settings, or Settings → account time zone): **Europe/Belgrade**

**Advanced**
- Request method: **POST**
- Headers:
  - `Accept: application/vnd.github+json`
  - `Authorization: Bearer github_pat_…`
  - `X-GitHub-Api-Version: 2022-11-28`
  - `Content-Type: application/json`
- Request body: `{"ref":"main","inputs":{"poll":"true"}}`
- Timeout: default (30 s) is plenty — GitHub answers at once.

**Notifications**: on failure of an execution (and on the job being disabled after repeated failures).

Save.

## 3. Check
- cron-job.org → the job → **Test run**: the response must be `204 No Content` (or `200`).
- GitHub → nikvladimirovich2.github.io → Actions → Gorivo prices: a run named **Gorivo prices (poll, dispatch)**
  appears and finishes in under a minute (this week's notice is already in).
- `401`/`403` in the test run = wrong token or missing *Actions: Read and write*; `404` = wrong URL or the token
  is not allowed this repository; `422` = wrong `ref` or input name.

## Schedule logic
- 13:05: polls until the notice appears (usually 13:00–15:00), so the new prices are in `prices.json` within
  ~5 minutes of publication.
- 16:05: backup if the first call or run failed; exits at once when the prices are already in.
- The workflow's own Friday crons and the daily run stay as fallbacks. Runs share a concurrency group, so they
  never write at the same time.
