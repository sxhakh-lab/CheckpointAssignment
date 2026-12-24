# Feature Flag Service

Turn features on or off per environment (dev, staging, prod), for everyone or only for specific tenants and
regions.
Developers and product managers use the web UI; applications ask the evaluation API whether a flag is on.

**Stack:** Flask, DynamoDB (DynamoDB Local in Docker), React, Docker Compose. The full design is in [plan.md](plan.md).

> The Docker Compose setup is for local use only: its passwords and secrets are public, and ports are bound to
> `127.0.0.1`.

## Status

| Part | Status |
|---|---|
| View, search, create, edit and delete flags; change state per environment | Done |
| Tenant and region targeting | Done |
| Managers adding environments and regions, and deleting any of them | Done |
| Evaluation API, single and bulk, with an in-process cache | Done |
| Redis cache, in the service and in applications | Planned, see [Caching](#caching) |
| Sign-in with roles, and API keys for backend services | Done |
| Publishable keys and rate limiting for browser applications | Planned |
| Audit log and history view | Done |

## How to run

### Before you start

- Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine with Compose) and start
  it. Nothing else is needed: Python, Node and the databases all run in containers.
- Ports 8080 (service), 8180 (Keycloak) and 8001 (DynamoDB) must be free. The optional
  [database UI](#browse-the-database) also needs 8025.

### Start

1. Get the code:

   ```
   git clone https://github.com/sxhakh-lab/CheckpointAssignment.git
   cd CheckpointAssignment
   ```

2. Build and start everything. The first time takes several minutes, because it downloads the images:

   ```
   docker compose up --build -d
   ```

3. Check that `app`, `dynamodb` and `keycloak` are all running:

   ```
   docker compose ps
   ```

4. Open http://localhost:8080 and sign in, for example as `developer` with the password `developer`.

### Stop

| Command | Effect |
|---|---|
| `docker compose down` | Stops everything. Flags and API keys are kept. |
| `docker compose down -v` | Stops everything and deletes the data. The next start creates the sample flags again. |

Either one also resets Keycloak to the test users below.

### If something goes wrong

| Problem | What to do |
|---|---|
| "The sign-in service is not ready yet" | Keycloak is still starting. Wait a minute or two; the page retries. |
| "Sign-in failed" | Use `localhost`, not `127.0.0.1`, in the address. |
| "port is already allocated" | Stop the other program using the port. You can move 8001 with `DYNAMODB_HOST_PORT` and 8025 with `DYNAMODB_ADMIN_HOST_PORT`. |
| `curl` returns 401 | The evaluation API needs an [API key](#authentication). |
| Anything else | Look at the logs: `docker compose logs app` or `docker compose logs keycloak` |

### Sign in

Open http://localhost:8080 (not `127.0.0.1`, which breaks sign-in) and use one of these test users:

| Username | Password | Role | Can do |
|---|---|---|---|
| `manager` | `manager` | `manager` | Change flags in every environment, including turning them on in prod; manage environments and regions |
| `developer` | `developer` | `developer` | Create, edit and delete flags, change dev and staging, turn prod off |
| `product` | `product` | `product_user` | View flags only |

See [Roles](#roles) for the exact rules. These accounts exist only in the local test setup.

### Try it

Three sample flags are created on the first start.

1. As `developer`, create a flag and turn it on in dev. In prod, the On options are greyed out.
2. In a private window, sign in as `manager` and turn the same flag on in prod.
3. In another browser, sign in as `product`. You can see the flag, but not change it.
4. Ask the evaluation API about a flag, as an application would. See [Authentication](#authentication) for the key.

### Run with HTTPS (optional)

[Caddy](https://caddyserver.com) can serve the UI, the API and Keycloak over HTTPS, with a certificate from
[mkcert](https://github.com/FiloSottile/mkcert) that this computer trusts. The setup above doesn't change.

1. Once per computer, install mkcert and let the system trust its certificates. On Windows, open a new terminal after
   installing, and accept the security prompt of the second command. On macOS, use `brew install mkcert`.

   ```
   winget install FiloSottile.mkcert
   mkcert -install
   ```

2. Once per copy of the project, create the certificate in its root folder. Git ignores everything in `certs/`:

   ```
   mkcert -cert-file certs/localhost.pem -key-file certs/localhost-key.pem localhost
   ```

3. Start, or switch from HTTP. Ports 8443 and 8444 must be free too:

   ```
   docker compose -f docker-compose.yml -f docker-compose.https.yml up --build -d
   ```

4. Open https://localhost:8443 and sign in as usual. Keycloak is at https://localhost:8444.

To go back to HTTP, run these. Flags and API keys are kept:

```
docker compose -f docker-compose.yml -f docker-compose.https.yml down
docker compose up -d
```

- Switching resets Keycloak to the [test users](#sign-in).
- In HTTPS mode, use the UI only at https://localhost:8443: changes made at http://localhost:8080 are refused.
  Applications with an API key can use either address.
- The session cookie is `Secure`, `HttpOnly` and `SameSite=Lax`. `Strict` could break signing in, because the browser
  returns from Keycloak through a redirect.
- `mkcert -install` creates a private key that can sign certificates this computer trusts. Never share the folder
  that `mkcert -CAROOT` shows. `mkcert -uninstall` removes the trust.

### Browse the database

[dynamodb-admin](https://github.com/aaronshaf/dynamodb-admin) is an optional web UI for the DynamoDB data. It is not
started by `docker compose up`. To start it:

```
docker compose --profile tools up -d dynamodb-admin
```

Open http://localhost:8025 and choose the `feature_flags` table.

> **Look, but be careful with changes.** Manual edits bypass validation, version checks and permissions: they can break
> a flag, silently overwrite someone's change, or turn a flag on in prod without a manager. Use the service's own UI or
> API to change flags. This tool has no sign-in, so it is for local development only and must never be deployed.

To stop it, run `docker compose --profile tools stop dynamodb-admin`. While it is running, use
`docker compose --profile tools down` to stop everything, because a plain `docker compose down` leaves it running.

## Roles

| | `manager` | `developer` | `product_user` |
|---|---|---|---|
| View flags | Yes | Yes | Yes |
| Add and delete environments and regions | Yes | No | No |
| Create, edit and delete flags | No | Yes | No |
| Change dev, staging and added environments | Yes | Yes | No |
| Turn a flag on in prod, for everyone or targeted | Yes | No | No |
| Turn a flag off in prod | Yes | Yes | No |

Changing the tenants or regions of a flag that is on in prod counts as turning it on. A user with several roles may do what
any of them allows. The server enforces the rules (`backend/app/permissions.py`); the UI only hides what isn't allowed.

To compare roles side by side, use a private window or a second browser. To change users or roles, open the Keycloak
console at http://localhost:8180 (`admin` / `admin`, realm `feature-flags`), or edit `keycloak/realm.json` to make the
change permanent. A role change applies at the next sign-in; sessions last one hour.

## Flag states

| State | Enabled for |
|---|---|
| `OFF` | Nobody |
| `ON` | All tenants in all regions |
| `TARGETED` | The tenants in `tenants`, and everyone in the regions in `regions` |

The built-in regions are `eu`, `il` and `us`. Matching either list is enough: a flag targeted at `acme` and `eu` is on for `acme`
everywhere, and for every tenant in `eu`. If both lists are empty, the flag is off for everyone.

Both lists are kept when the state is `OFF` or `ON`, but only used with `TARGETED`.

## Environments and regions

`dev`, `staging` and `prod`, and the regions `eu`, `il` and `us`, are built in. A manager can add more under
"Environments and regions" in the UI, up to 10 environments and 20 regions. Nothing can be renamed. Any environment can be deleted,
including `dev`, `staging` and `prod`, which also deletes every flag's state there and revokes its API keys. Adding the
same name again starts from nothing.

Any region can be deleted too, including `eu`, `il` and `us`. It is removed from every flag, so a flag targeted only at
that region turns off, also in prod. Evaluation requests that still send it get 400, so update applications first.

> **Only `prod` is protected.** If it is deleted, no change needs a manager until a `prod` environment is added again.

- Existing flags are off in a new environment.
- A new environment follows the rules of dev and staging: developers and managers change flags in it. Only prod is
  protected.
- Evaluation may take a few seconds to accept a new name.
- A page that was already open shows a new environment after a reload.

## API

Base path: `/api/v1`

| Method and path | Purpose |
|---|---|
| `GET /evaluate?flag_key=&environment=&tenant_id=&region=` | **For applications:** is this flag on for this tenant? `region` is optional. |
| `POST /evaluate/bulk` | The same for up to 100 flags |
| `GET /flags?search=&limit=&cursor=` | List and search flags |
| `POST /flags` | Create a flag |
| `GET /flags/{key}` | Flag details, with the state in every environment |
| `PATCH /flags/{key}` | Edit name, description or owner |
| `DELETE /flags/{key}` | Delete a flag; it must be off in prod |
| `PATCH /flags/{key}/environments/{env}` | Change the state, the tenants and/or the regions |
| `GET /flags/{key}/history` | Audit log of the flag, newest first; kept after deletion |
| `GET /settings` | The environments and regions that exist |
| `POST /settings/environments`, `POST /settings/regions` | Add one (`{"name": "qa"}`); managers only |
| `DELETE /settings/environments/{name}` | Delete an environment; managers only |
| `DELETE /settings/regions/{name}` | Delete a region; managers only |
| `POST /flags/{key}/environments/{env}/tenants` | Add tenants |
| `DELETE /flags/{key}/environments/{env}/tenants/{tenant_id}` | Remove a tenant |

`GET /healthz` (no base path) reports that the process is up.

### Audit log

Every change to a flag writes an entry in the same DynamoDB transaction, so there is no change without an entry and
no entry without a change. This includes creating and deleting a flag. An entry has the `actor`, `action`
(`FLAG_CREATED`, `FLAG_UPDATED`, `STATE_CHANGED`, `ENVIRONMENT_DELETED` or `FLAG_DELETED`), `env`, `before` and `after`. For tenant lists
only the IDs in `tenants_added` and `tenants_removed` are stored. API key creation and revocation are not logged.

`GET /flags/{key}/history?limit=20&cursor=` returns `items` and `next_cursor`. Anyone who can view flags can read it.
The flag page shows it under "Show history".

### Authentication

- **Applications** send an API key: `Authorization: Bearer ffs_...`. A key belongs to one application and one
  environment, and only works for evaluation.
- **People** use the session cookie from signing in. Requests that change something must also have the UI's `Origin`.

Create a key, which is shown only once, or revoke it, which takes up to a minute:

```
docker compose exec app python -m app.keys create --app billing --env staging
docker compose exec app python -m app.keys revoke <id>
```

A missing or invalid key returns 401. Another environment, or an action your role doesn't allow, returns 403.

### Evaluate a flag

```
curl -H 'Authorization: Bearer ffs_...' \
  'localhost:8080/api/v1/evaluate?flag_key=new-checkout&environment=staging&tenant_id=acme'
```

```json
{"flag_key": "new-checkout", "environment": "staging", "tenant_id": "acme", "enabled": true, "reason": "TENANT_TARGETED"}
```

Add `&region=eu` to also match flags targeted by region; the response then includes `region`. Without it, only the
tenant is checked. An unknown region returns 400, and so does an unknown or repeated
query parameter. The bulk endpoint accepts an optional `region` too.

| `reason` | `enabled` |
|---|---|
| `ON_FOR_EVERYONE` | `true` |
| `TENANT_TARGETED` (also when the region matches too) | `true` |
| `REGION_TARGETED` | `true` |
| `TENANT_NOT_TARGETED`: neither the tenant nor the region matches | `false` |
| `OFF` | `false` |

Applications should use a short timeout and treat any error as "off".

### Create a flag and turn it on

These need a signed-in user, so the simplest way is the UI. The requests it sends are:

```
POST /api/v1/flags                                   (developer)
{"key": "my-feature", "name": "My feature", "description": "What it does", "owner": "web"}

PATCH /api/v1/flags/my-feature/environments/prod     (manager)
{"status": "TARGETED", "tenants": ["acme", "globex"], "regions": ["eu"], "version": 1}
```

Leaving out `status`, `tenants` or `regions` keeps its stored value.

`version` is the environment's current version. If someone changed it in the meantime, the request fails with 409.

## Caching

### Today

Each worker process keeps evaluation data in its own memory for 5 seconds (`EVAL_CACHE_TTL_SECONDS`, 0 to 10; `0` disables it),
so a change reaches callers within a few seconds. During a storage outage, the last known value is served for up to
5 minutes. The management API and the UI always read current data.

### Planned: Redis

Redis is **not implemented yet**. It will be used in two places:

1. **In this service.** Flag values will be cached in Redis, shared by all workers and containers, instead of in each
   process. This replaces the in-process cache described in plan.md. A change will update or remove the cached value.
2. **In applications.** Each application will cache the evaluation results it receives in Redis, keyed by environment,
   flag, tenant and region. The region must be part of the key, because the result can depend on it. This avoids a call to this service for every check.

```
Application -> application's Redis cache -> Feature Flag Service -> service's Redis cache -> DynamoDB
```

- The two cache lifetimes add up. Together they must stay within the 10-second limit for a change to take effect.
- Redis is only a cache. If it is unavailable, the next step in the chain is used; DynamoDB stays the source of truth.

## Test

```
docker compose --profile test run --rm --build tests
docker compose --profile test run --rm --build frontend-tests
```

GitHub Actions runs both on every push and pull request (`.github/workflows/ci.yml`).

Load test, with the service running and an API key for prod (`RATE` is requests per second, default 1000):

```
docker compose --profile load run --rm -e API_KEY=ffs_... load
```

It passes if p99 is under 50 ms with no failed or skipped requests. **The target is not met yet:** on a busy
development machine the service reached about 930 to 960 requests/s, with a p99 between 245 and 725 ms. `WEB_CONCURRENCY` sets the number of
worker processes (default 6 in Compose).

## Development

With the service running: `cd frontend && npm install && npm run dev`. API calls are proxied to port 8080.
Sign in at http://localhost:8080 first; the development server shares that session.

With the service in [HTTPS mode](#run-with-https-optional), use `npm run dev:https` and sign in at
https://localhost:8443 first.

Successful evaluations are logged only with `LOG_LEVEL=DEBUG`; errors are always logged.

```
backend/app/       routes (HTTP), services (rules), dal (all DynamoDB access:
                   repository.py runs the queries, entities.py is what they return)
backend/tests/     pytest, against DynamoDB Local
frontend/src/      React app and tests
caddy/, certs/     local HTTPS proxy, and its certificate (not in Git)
keycloak/          test realm with the three roles and users
load-test/         k6 script
```
