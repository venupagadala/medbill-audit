# Runbook

The web app is on Vercel, the two services on Render and the database on Supabase, all on free plans. **Venu runs these steps; nothing is put online without Venu's approval.** [Issue #52](https://github.com/venupagadala/medbill-audit/issues/52) must be merged before the site is shown publicly: until then a visitor over a session limit is told that the service did not answer. Keep every password and key in the hosts' settings, never in this repository, an issue or a chat.

Host behaviour noted here was read from their documentation on 2026-12-22 and has not been tried on a live deployment.

| What | Where it is configured |
|---|---|
| Both services | [`render.yaml`](../render.yaml) |
| Web app | [`apps/web/vercel.json`](../apps/web/vercel.json), with the root directory and `API_URL` set on Vercel |
| Database logins | [`scripts/hosted-logins.sql`](../scripts/hosted-logins.sql) |
| Sweep | [`.github/workflows/sweep.yml`](../.github/workflows/sweep.yml), hourly |
| Check after a deployment | [`.github/workflows/check-live.yml`](../.github/workflows/check-live.yml) |

## Limits of the free plans

- Render gives **750 instance hours a month to the whole workspace**, shared by both services. A service sleeps after 15 minutes without requests and takes about a minute to wake. When the hours run out, every free service stops until the next month.
  - Both services awake all month would need 2 × 730 = 1,460 hours.
  - The hourly sweep wakes only the API, for about 16 minutes each time: 24 × 16 minutes × 31 days ≈ 200 hours. That leaves about 550 for visitors and for the AI service, which is woken only when work is waiting. Do not add a more frequent ping.
- A free instance has 512 MB of memory and 0.1 CPU.
- GitHub can start a scheduled run late or drop it, so a stuck job can wait more than an hour. GitHub also **disables schedules after 60 days without activity** in a public repository; enable the workflow again in the Actions tab.
- Supabase pauses a free project after a week of low activity.

## Limits on new sessions

When hosted, the API accepts 10 new sessions an hour and 20 a day from one visitor (an IPv4 address or an IPv6 /64), 40 a day from one IPv6 /48, and 200 a day from everyone together. The visitor and /48 counts are kept in memory only, so **every restart or sleep of the free service forgets them**. Only the total is counted from the database. These limits slow a determined caller down; one who waits for restarts or has many addresses can still use up the total, and then nobody gets a new session until older ones are a day old.

## First deployment

First, require a pull request on `main` (GitHub: **Settings → Branches**, the rule for `main`, **Require a pull request before merging**). Every commit on `main` is deployed, and today a commit whose checks passed on another branch can be pushed there without one.

### 1. Database (Supabase)

1. In the project's **Settings**, turn off the **Data API**: the app does not use it, and the migration tool keeps its version table in the `public` schema.
2. Under **Database Settings → SSL Configuration**, download the CA certificate. Both services need it: without it, no database connection succeeds.
3. Under **Connect**, copy the **Session pooler** string (port 5432). The direct address is IPv6 only, and the transaction pooler (port 6543) does not support what the services use. The user name has the form `role.project-ref`.
4. From the repository root, run the migrations as the owner, then make the two limited logins. The password is read without being shown or saved in the shell history:

```bash
export CA="$HOME/Downloads/prod-ca-2021.crt"
export OWNER_URL="postgres://postgres.PROJECT_REF@POOLER_HOST:5432/postgres?sslmode=verify-full&sslrootcert=$CA"
read -rs "PGPASSWORD?Owner password: " && export PGPASSWORD
(cd services/api && go tool goose -dir migrations postgres "$OWNER_URL" up)
psql "$OWNER_URL" -v ON_ERROR_STOP=1 --single-transaction -f scripts/hosted-logins.sql
psql "$OWNER_URL"
```

In `psql`, set a password for each login, then leave. Use long random passwords of letters and digits only, so that they need no escaping in an address:

```text
\password medbill_api
\password medbill_ai_service
\q
```

Then `unset PGPASSWORD`. (`read -rs "NAME?prompt"` is for zsh.)

### 2. Services (Render)

1. Check the region in `render.yaml`: it should be the nearest to the database, and cannot be changed later.
2. **New → Blueprint** and choose this repository. Check that both services show the **Free** plan.
3. Render asks for these values only now, when the blueprint is first created. Later changes are made on each service's **Environment** page.

| Service | Variable | Value |
|---|---|---|
| medbill-api | `DATABASE_URL` | `postgres://medbill_api.PROJECT_REF:PASSWORD@POOLER_HOST:5432/postgres?sslmode=verify-full&sslrootcert=/etc/secrets/supabase-ca.crt` |
| medbill-api | `WEB_ORIGIN` | the web app's address, `https://…vercel.app`, with no `/` at the end |
| medbill-api | `AI_URL` | the AI service's address, `https://…onrender.com` |
| medbill-ai | `AI_DATABASE_URL` | as `DATABASE_URL`, with `medbill_ai_service.PROJECT_REF` and its password |
| medbill-ai | `GEMINI_API_KEY` | may be left empty |

`AI_WAKE_SECRET` and `SWEEP_SECRET` are generated by Render. If an address is not known yet, enter `https://pending.invalid` and correct it afterwards.

4. On **both** services, add the certificate under **Environment → Secret Files**, named `supabase-ca.crt`, and deploy again.
5. Check the logs: the AI service says `database ready`.

A service refuses to start on unsafe settings and names the variable. Each also refuses a database login that may do more than its own, such as the owner's; if the database cannot be reached at startup, the check is made at the first connection instead. `DATABASE_URL is not a valid connection string, or its sslrootcert file cannot be read` usually means the secret file is missing.

### 3. Web app (Vercel)

1. Import the repository. Set **Root Directory** to `apps/web` and the Node.js version to 22. Leave **Include files outside the root directory in the Build Step** on: the build also type-checks tests that read `data/samples`, and fails without it.
2. Set `API_URL` to the API's address, with no `/` at the end.
3. Leave **Automatically expose System Environment Variables** on; the check after a deployment uses the commit it provides.
4. Under **Settings → Build and Deployment → Root Directory**, set **Skip deployment** to **Disabled**. The check waits for every commit to reach Vercel, also one that changes only the services or the documents. Vercel documents skipping only for repositories with a workspace at their root, which this one does not have, so it may never skip here; the setting costs nothing.
5. Deploy, then put the address Vercel gave into `WEB_ORIGIN` on Render if it differs.

### 4. Schedule and checks (GitHub)

Nothing runs until these are set. Copy `SWEEP_SECRET` from the API's Environment page; `gh secret set` asks for it, so it stays out of the shell history.

```bash
gh variable set WEB_URL --body "https://WEB_ADDRESS"
gh variable set API_URL --body "https://API_ADDRESS"
gh variable set AI_URL --body "https://AI_ADDRESS"
gh secret set SWEEP_SECRET
gh workflow run sweep
gh workflow run "check live"
```

From then on, every commit on `main` is deployed by Render and Vercel, and **check live** runs by itself: it waits up to 20 minutes until all three services run the new commit, then checks them. The hosts do not wait for the checks on `main`, so keep `verify` required and require pull requests there.

### 5. Once, on the first deployment and after a change of host

**The session limit.** This measures it through the host's real proxies, with forged address headers. It uses up your own sessions for an hour.

```bash
WEB_URL=https://WEB_ADDRESS API_URL=https://API_ADDRESS AI_URL=https://AI_ADDRESS PROBE_LIMIT=1 uv run python scripts/check_live.py
```

Then search the API's logs for `no client address header`. It must not be there: it means that `CF-Connecting-IP` does not arrive and all visitors share one limit.

**Memory while reading a sample.** Visitors never make the AI service read the sample, because its results are saved in advance. To measure it, queue one reading by hand in the Supabase SQL editor:

```sql
WITH s AS (INSERT INTO app.sessions (token_hash, expires_at)
    VALUES (sha256(gen_random_uuid()::text::bytea), now() + interval '1 hour') RETURNING id),
c AS (INSERT INTO app.cases (session_id, title) SELECT id, 'memory test' FROM s RETURNING id),
d AS (INSERT INTO app.documents (case_id, kind, storage_path, content_sha256, page_count)
    SELECT id, kind, path, hash, 1 FROM c, (VALUES
        ('bill', 'er-001/bill.pdf', 'BILL_SHA256'), ('eob', 'er-001/eob.pdf', 'EOB_SHA256')) AS v(kind, path, hash))
INSERT INTO app.jobs (case_id, kind) SELECT id, 'extract' FROM c;
```

The two hashes come from `shasum -a 256 data/samples/er-001/*.pdf`. Run `gh workflow run sweep`, which wakes the AI service, and watch its **Metrics** page: the case should become `ready` and memory should stay well under 512 MB. The session's token is random and is written down nowhere, so nobody can use it. Afterwards, remove the session and its case:

```sql
DELETE FROM app.sessions WHERE id IN (SELECT session_id FROM app.cases WHERE title = 'memory test');
```

On 2026-12-22, in a Linux container limited to 512 MB and 0.1 CPU, the service used about 120 MB idle and 170 MB at most.

## Undoing a deployment

- **A service:** on its **Deploys** page in Render, choose **Rollback** on an earlier deploy. This turns automatic deploys **off**; turn them on again under **Settings** after the fix. A free service's old builds expire after 7 days; after that, revert the commit with a pull request.
- **The web app:** **Instant Rollback** on the Vercel project. The free plan goes back one deployment only. New pushes then stay unpublished until you **promote** a deployment.
- Then run `gh workflow run "check live"`.
- **The database is not rolled back with either.** Undo a migration only when the older code cannot run with it, as the owner, one step at a time: `go tool goose -dir migrations postgres "$OWNER_URL" down`, from `services/api`.
  - Undoing `00003` drops the count of model calls, so **the day's count starts again at zero** and the daily limit can be exceeded that day.
  - Undoing `00001` **deletes all data**.
- After a new migration that adds a table, grant it in `scripts/hosted-logins.sql` and in `intendedRights` in `services/api/internal/httpapi/login.go`, then run the script again as in step 1.
  - Run the script and deploy the new version together. The API refuses a login with any right it does not know, so from the moment the script has run until the new version is live, the running version refuses new database connections. `/healthz` still answers 200 during that time.
  - The same happens after going back to a version from before such a migration: it refuses to start. Run `scripts/hosted-logins.sql` **from that older commit**, which takes the newer rights away.

## Replacing a secret

Replace a secret at once if it may have been seen. Render restarts a service when its variables change.

| Secret | How |
|---|---|
| `SWEEP_SECRET` | New random value of 32 or more characters on medbill-api, then `gh secret set SWEEP_SECRET`. Run the sweep |
| `AI_WAKE_SECRET` | The same new random value on medbill-ai **and** medbill-api. Calls fail while they differ; the next sweep recovers waiting jobs |
| API database password | `\password medbill_api` in `psql` as the owner, then `DATABASE_URL` |
| AI database password | `\password medbill_ai_service`, then `AI_DATABASE_URL` |
| Owner password | Reset it under Supabase's Database Settings. No service uses it |
| `GEMINI_API_KEY` | Create a new key in AI Studio, set it on medbill-ai, delete the old one |
| Database CA certificate | Replace the secret file `supabase-ca.crt` on both services |
| Visitors' session tokens | As the owner: `DELETE FROM app.sessions;`. This deletes every visitor's cases |

`openssl rand -base64 32` makes a random value.

## Restoring a paused database

1. In the Supabase dashboard, open the project and choose **Resume project**. This is possible for one year after the pause.
2. When it is up, run `gh workflow run sweep`, then `gh workflow run "check live"`.

The services do not need to be restarted: they connect again on their own.
