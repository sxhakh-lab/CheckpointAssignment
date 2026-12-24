# Feature Flag Service: Implementation Plan

## 1. Milestone 1: working MVP in 1 hour

**Goal:** `docker compose up` starts the service. At http://localhost:8080 you can pick a seeded flag, see its state in dev, staging and prod, and change it. The change is stored in DynamoDB and visible through the evaluation API.

### In the MVP

- `GET /api/v1/flags/{key}`: flag details, including targeted tenants per environment
- `PATCH /api/v1/flags/{key}/environments/{env}`: set state and tenant list
- `GET /api/v1/flags`: all flags, no search or paging. The UI needs it to fill the flag picker.
- `GET /api/v1/evaluate`: small once the above exists, and it proves the product end to end
- One React screen, table creation, seeding, and a small test suite

### Ordered steps

These estimates assume a coding agent implements while you review and test. Your review is the bottleneck, not writing the code.

| # | Step | Agent | You | Done when |
|---|---|---|---|---|
| 1 | Skeleton: project structure, `.gitignore`, `.gitattributes`, multi-stage Dockerfile, `docker-compose.yml`, Flask app with `/healthz` | 5 min (mostly image pulls) | 3 min | `docker compose up --build` runs and `/healthz` returns 200 |
| 2 | Bootstrap: create table and index, seed 3 flags once | 1 min | 3 min | A second start changes nothing |
| 3 | Domain and repository: validation, evaluation function, get, list, update state with version check | 1 min | 6 min | Unit tests pass |
| 4 | API: the four endpoints and JSON errors | 1 min | 6 min | `curl` works for success, 400, 404 and 409 |
| 5 | React screen: flag picker, three environment cards, state selector, tenant text area, Save | 2 min | 6 min | A change survives a page reload |
| 6 | API tests, then the acceptance check below | 4 min | 7 min | Everything passes |
| | **Subtotal** | **14 min** | **31 min** | |
| | **Buffer** | | **15 min** | **Total: 60 min** |

### Acceptance check

1. From a clean checkout, run `docker compose up --build` and open http://localhost:8080.
2. Pick `new-checkout`. All three environments show their state.
3. Set prod to "Targeted" with `acme` and `globex`, then save.
4. Evaluate `new-checkout` in prod: `acme` returns `enabled: true`, `initech` returns `false`.
5. Set prod to Off: `acme` returns `false`. Set it back to "Targeted": the list is still there.
6. Open the flag in two tabs and save in both. The second save shows a conflict message.
7. Run `docker compose down`, then `up`. The changes are still there.

### What does not fit in the hour

Creating, editing and deleting flags; search and paging; the list table with quick changes; single-tenant add/remove endpoints; authentication; caching; audit log; frontend tests.

**If you fall behind, cut in this order:**

1. Styling: use plain HTML controls.
2. The evaluation endpoint: it becomes the first step of Milestone 2.
3. The flag picker and `GET /flags`: replace them with a text box for the key.

Do not cut the version check, the index, or the seed marker. They are cheap now and awkward to retrofit.

### Why later milestones don't require a rewrite

- The table and index already support listing, creating, deleting and per-environment changes.
- Every response shape is final. For example, `GET /flags` already returns `next_cursor`, which is always `null` for now.
- All DynamoDB access is in one repository module (`dal/repository.py`), so caching and auditing are added in one place.

## 2. Assumptions and scope

### Assumptions

| Topic | Decision |
|---|---|
| Propagation | A change takes effect within 10 seconds (immediately in the MVP) |
| Evaluation load | About 1,000 requests/s, p99 under 50 ms. These are targets to be measured, not results. |
| Scale | Up to 1,000 flags, and 1,000 tenants per flag and environment (enforced) |
| Tenants | Opaque, case-sensitive IDs. Not checked against a tenant registry. |
| Environments and regions | `dev`, `staging`, `prod` and `eu`, `il`, `us` are built in. A manager can add more, and delete any of them, but not rename anything. Stored under `PK = SETTINGS`; see `catalog.py`. A flag gets an item for an added environment when first changed there. |
| Tenant list and regions | Kept when the state becomes Off or On, but ignored |
| Unknown flag | 404. Callers must treat any error as "off". |
| Unknown tenant | Not an error; it is simply not targeted |
| Unknown region | An error, because the list is closed. Leaving the region out is allowed. |
| Permissions | Three roles: `manager`, `developer` and `product_user` (section 7). Prod changes need confirmation in the UI. |
| Deployment | Local Docker only. Environment variables allow pointing at real DynamoDB. |

### Scope by milestone

| Milestone | Content |
|---|---|
| **M1** | MVP (section 1) |
| **M2** | Flag list table, search, paging, quick state change, details page, tenant add/remove |
| **M3** | Create, edit and delete flags |
| **M4** | Evaluation cache, bulk evaluation, load test |
| **M5** | Authentication: SSO for people, API keys for applications |
| **M6** | Audit log and history view |

**Until M5 there is no authentication.** Ports are bound to `127.0.0.1`, and the service must not be exposed or deployed before then.

**Out of scope:** percentage rollouts, user-level targeting, non-boolean flags, scheduled changes, approval flows, client SDKs, AWS infrastructure.

## 3. Architecture

```
 Browser (developers, PMs)       Backend services and frontends
            |                                  |
     UI + management API                evaluation API
            |                                  |
            +----------------+-----------------+
                             v
          +--------------------------------------+
          |  app container: gunicorn + Flask     |
          |    /            built React app      |
          |    /api/v1/...  API routes           |
          |         |                            |
          |      services   (rules, evaluation)  |
          |         |                            |
          |     repository  (+ cache from M4)    |
          +-------------------+------------------+
                              v
                    DynamoDB Local container
```

- **Routes** parse and validate HTTP. **Services** hold the rules. The **repository** is the only module that uses boto3.
- Evaluation is a pure function: `evaluate(status, tenants, tenant_id, regions, region) -> (enabled, reason)`.
- Unknown non-API paths return `index.html` so React routes work. Unknown `/api/*` paths return a JSON 404, never HTML.

## 4. DynamoDB design

### Critique of the initial proposal

**What works:** prefix search per environment is efficient, tenants are unlimited, and evaluation reads two small items.

| Concern | Problem in the proposal | Resolution |
|---|---|---|
| Flag metadata | It has no home. Copying it to each environment item means three updates per rename. | One `META` item per flag |
| Listing all environments | Needs three queries merged in code, and a partial create shows up as a missing environment | One index query returns everything |
| "Contains" search | `begins_with` can't do it, and DynamoDB has no index for it | Read the small index and filter in the app |
| Create and delete | Tenant items are unbounded, but a transaction holds at most 100 items. Deleting a large flag can't be atomic and can leave orphans, which would silently re-target tenants if the key were reused. | Always exactly 4 items, in one transaction |
| Replacing a tenant list | Same limit: a large replacement passes through half-applied states | One atomic update |
| Evaluation | `BatchGetItem` isn't a snapshot, so it can combine an old status with a new tenant list. It can also return `UnprocessedKeys`, which need retries. | One `GetItem` |
| Hot partition | All prod evaluations hit the single `ENV#prod` partition key | Load is spread by flag key |

**What we give up:** a hard limit on tenants, and larger reads for flags with long lists. The cache offsets the read cost.

### Table `feature_flags`

| Item | PK | SK | Attributes |
|---|---|---|---|
| Flag metadata | `FLAG#<key>` | `META` | `name`, `description`, `owner`, `created_at`, `updated_at`, `updated_by`*, `version` |
| State per environment (3) | `FLAG#<key>` | `ENV#<env>` | `status`, `tenants` (string set), `regions` (string set), `tenant_count`, `updated_at`, `updated_by`*, `version` |
| Seed marker | `SYSTEM` | `SEED` | `seeded_at` |
| API key (M5) | `APIKEY#<id>` | `META` | `hash`, `type`, `app`, `env`, `allowed_origins`, `revoked_at` |
| Audit entry (M6) | `AUDIT#<key>` | `<timestamp>#<id>` | `timestamp`, `actor`, `action`, `env`, `before`, `after`, `tenants_added`, `tenants_removed` |

\* Written from M5. Flag items also carry `entity`, `flag_key` and, for state items, `env`.

`status` is `OFF`, `ON` or `TARGETED`.

### Index `GSI1`: listing

| | Value |
|---|---|
| GSI1PK | `FLAGS`, set only on metadata and state items |
| GSI1SK | `<key>#META` or `<key>#ENV#<env>` |
| Projection | INCLUDE: `entity`, `flag_key`, `env`, `name`, `owner`, `status`, `tenant_count`, `version`, `updated_at`, `updated_by` |

**`tenants` and `regions` are deliberately not projected.** This keeps the index small: about 4,000 items and 1 MB at 1,000 flags, however long the tenant lists are. A projection can't be changed after creation, which is why `updated_by` is included from day one. It also means the list API can't return regions, so the UI doesn't claim to know them there.

The index is eventually consistent, so the UI applies the write response directly instead of refetching the list.

### Access patterns

| Pattern | Operation |
|---|---|
| Evaluate | `GetItem(FLAG#<key>, ENV#<env>)`, strongly consistent |
| Flag details | `Query PK = FLAG#<key>`, strongly consistent; returns 4 items |
| List and search | `Query GSI1PK = FLAGS`, following `LastEvaluatedKey`; group by flag, filter and page in the app |
| Change state, tenant list or regions | Read, then `TransactWriteItems`: update the state item if unchanged, and put the audit entry |
| History | `Query PK = AUDIT#<key>`, newest first |
| Add or remove tenants | Read, modify, conditional `UpdateItem`; up to 3 attempts on conflict |
| Edit metadata | As a state change, on `META` |
| Create flag | `TransactWriteItems`: 4 puts, each if `attribute_not_exists(PK)`, and the audit entry |
| Delete flag | Read, then `TransactWriteItems`: 4 deletes of unchanged items and the audit entry; refused unless prod is `OFF` |
| Bulk evaluate (M4) | `BatchGetItem` for cache misses, retrying `UnprocessedKeys` |

### Implementation notes

- **Versions are per item**, so editing dev never conflicts with editing prod.
- Updates require the item to exist. Otherwise, `UpdateItem` could recreate part of a flag that was just deleted.
- Use `ReturnValuesOnConditionCheckFailure=ALL_OLD` to tell failures apart: no item returned means 404, an item means 409.
- DynamoDB rejects empty sets. Remove the `tenants` or `regions` attribute when the list is empty and read a missing attribute as `[]`. Items from before regions existed need no migration.
- `status`, `name` and `owner` need checking against DynamoDB's reserved words. Always use expression attribute names.
- **Size:** 1,000 tenants at 64 characters is about 64 KB, well under the 400 KB item limit.

### Caching and propagation (M4)

- Each process keeps a cache keyed by `(env, flag_key)` with a **5-second TTL**. "Flag not found" is cached too.
- Fills use strongly consistent reads, so a change is visible within about 5 seconds, inside the 10-second target.
- Processes expire entries independently. For up to 5 seconds after a change, repeated calls may alternate between old and new values.
- Evaluation responses send `Cache-Control: no-store`, so no other cache extends the delay.
- If DynamoDB is unavailable, serve the last known value for up to 5 minutes and log it. With no cached value, return 503.
- The management API never reads from this cache.

## 5. API design

Base path is `/api/v1`. Bodies are JSON and timestamps are ISO 8601 UTC.

| Method and path | Purpose | Success | Errors | Milestone |
|---|---|---|---|---|
| `GET /flags?search=&limit=&cursor=` | List and search | 200 | 400 | M1 basic, M2 full |
| `POST /flags` | Create | 201 | 400, 409 | M3 |
| `GET /flags/{key}` | Details | 200 | 404 | M1 |
| `PATCH /flags/{key}` | Edit name, description, owner | 200 | 400, 404, 409 | M3 |
| `DELETE /flags/{key}` | Delete | 204 | 404, 409 | M3 |
| `PATCH /flags/{key}/environments/{env}` | Change state, tenant list and/or regions | 200 | 400, 404, 409 | M1 |
| `POST /flags/{key}/environments/{env}/tenants` | Add tenants | 200 | 400, 404, 409 | M2 |
| `DELETE /flags/{key}/environments/{env}/tenants/{tenant_id}` | Remove a tenant | 200 | 400, 404, 409 | M2 |
| `GET /evaluate?flag_key=&environment=&tenant_id=&region=` | Evaluate one flag | 200 | 400, 404 | M1 |
| `POST /evaluate/bulk` | Evaluate up to 100 flags | 200 | 400 | M4 |
| `GET /flags/{key}/history` | Audit entries, newest first | 200 | 400 | M6 |
| `GET /healthz` (no base path) | Process is up | 200 | | M1 |

Any endpoint can return 503 when DynamoDB is unavailable. From M5, any endpoint except `/healthz` can return 401 or 403, and evaluation can return 429.

### Flag details

`GET /api/v1/flags/new-checkout`

```json
{
  "key": "new-checkout",
  "name": "New checkout",
  "description": "Redesigned checkout flow",
  "owner": "payments",
  "created_at": "2026-12-23T10:00:00Z",
  "updated_at": "2026-12-23T10:00:00Z",
  "version": 1,
  "environments": {
    "dev":     {"status": "ON", "tenants": [], "regions": [], "tenant_count": 0, "version": 1, "updated_at": "2026-12-23T10:00:00Z"},
    "staging": {"status": "TARGETED", "tenants": ["acme", "globex"], "regions": ["eu"], "tenant_count": 2, "version": 3, "updated_at": "2026-12-23T11:30:00Z"},
    "prod":    {"status": "OFF", "tenants": [], "regions": [], "tenant_count": 0, "version": 1, "updated_at": "2026-12-23T10:00:00Z"}
  }
}
```

### Change state

`PATCH /api/v1/flags/new-checkout/environments/prod`

```json
{"status": "TARGETED", "tenants": ["acme", "globex"], "regions": ["eu"], "version": 1}
```

- `version` is required, along with at least one of `status`, `tenants` and `regions`.
- Omitting `tenants` or `regions` keeps the stored list. Sending one replaces it, and `[]` clears it.
- `TARGETED` with no tenants and no regions is allowed and means off for everyone. The UI shows a warning.

The response is the updated environment object:

```json
{"environment": "prod", "status": "TARGETED", "tenants": ["acme", "globex"], "regions": ["eu"], "tenant_count": 2, "version": 2, "updated_at": "2026-12-23T12:00:00Z"}
```

### Add and remove tenants

`POST .../environments/prod/tenants` with `{"tenant_ids": ["initech"]}` accepts 1 to 100 IDs.

Both operations change only the tenant list, never the status or regions, and return the environment object. They are idempotent and need no `version`, because the server retries conflicts. A 409 is returned only if all retries fail.

### List and search

`GET /api/v1/flags?search=check&limit=50`

```json
{
  "items": [
    {
      "key": "new-checkout",
      "name": "New checkout",
      "owner": "payments",
      "version": 1,
      "environments": {
        "dev":     {"status": "ON", "tenant_count": 0, "version": 1},
        "staging": {"status": "TARGETED", "tenant_count": 2, "version": 3},
        "prod":    {"status": "OFF", "tenant_count": 0, "version": 1}
      }
    }
  ],
  "next_cursor": null
}
```

- `search` is a case-insensitive "contains" match on the key, up to 64 characters.
- `limit` is 1 to 100, default 50. Results are sorted by key.
- `cursor` is an opaque encoding of the last key returned; the next page starts after it. It stays valid if that flag is deleted.

### Create, edit and delete

`POST /api/v1/flags` returns 201 with the details body and a `Location` header. All environments start `OFF`.

```json
{"key": "dark-mode", "name": "Dark mode", "description": "", "owner": "web"}
```

`PATCH /api/v1/flags/{key}` takes `version` and any of `name`, `description` and `owner`. Sending `key` returns 400.

`DELETE /api/v1/flags/{key}` returns 409 `FLAG_ENABLED_IN_PROD` unless prod is Off.

### Evaluate

`GET /api/v1/evaluate?flag_key=new-checkout&environment=prod&tenant_id=acme`

```json
{"flag_key": "new-checkout", "environment": "prod", "tenant_id": "acme", "enabled": true, "reason": "TENANT_TARGETED"}
```

`reason` is `OFF`, `ON_FOR_EVERYONE`, `TENANT_TARGETED`, `REGION_TARGETED` or `TENANT_NOT_TARGETED`.

- `region` is optional here and in the bulk request. The single response includes it only if it was sent.
- With `TARGETED`, the flag is on if the tenant or the region matches. A tenant match takes precedence in `reason`.
- `TENANT_NOT_TARGETED` means that neither matched. The name predates regions and is kept for existing clients.

`POST /api/v1/evaluate/bulk`

```json
{"environment": "prod", "tenant_id": "acme", "flag_keys": ["new-checkout", "typo-flag"]}
```

```json
{"results": {"new-checkout": true}, "not_found": ["typo-flag"]}
```

Callers must name the flags they want. This keeps the request bounded and avoids exposing every flag name to browsers.

### Validation

| Field | Rule |
|---|---|
| `key` | `^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$`, 1 to 64 characters, case-sensitive, immutable |
| `name` | Required, 1 to 100 characters after trimming, at least one of them visible |
| `description` | Up to 500 characters |
| `owner` | Up to 100 characters |
| `name`, `description`, `owner` | No control, text-direction or invalid characters; `description` may have line breaks and tabs |
| Tenant ID | `^[A-Za-z0-9._:-]{1,64}$`, trimmed, duplicates removed |
| Tenant list | Up to 1,000 per flag and environment |
| `regions`, `region` | `eu`, `il` or `us`, lowercase; duplicates in `regions` removed |
| `version` | Positive integer |
| Request body | Up to 256 KB, unknown fields rejected |
| Query parameters | Unknown and repeated ones rejected |

### Error format

```json
{"error": {"code": "VERSION_CONFLICT", "message": "This environment was changed by someone else.", "details": {"current_version": 4}}}
```

| Status | Codes |
|---|---|
| 400 | `VALIDATION_ERROR` (`details` maps field to problem), `TENANT_LIMIT_EXCEEDED` |
| 401 / 403 | `UNAUTHENTICATED` / `FORBIDDEN` |
| 404 | `FLAG_NOT_FOUND`, `ENVIRONMENT_NOT_FOUND` (path only), `NOT_FOUND` |
| 409 | `FLAG_ALREADY_EXISTS`, `VERSION_CONFLICT`, `FLAG_ENABLED_IN_PROD` |
| 413 / 429 | `PAYLOAD_TOO_LARGE` / `RATE_LIMITED` |
| 500 / 503 | `INTERNAL_ERROR` / `STORAGE_UNAVAILABLE` |

An invalid `environment` in a query string or body is a 400.

## 6. UI

### MVP: one screen

- Flag picker, then the flag's name and key
- Three `EnvironmentCard`s, each with a state selector, a tenant text area (one ID per line) and Save
- Loading, saved and error messages
- Changing prod asks for confirmation

### Full UI

| Route | Screen | Milestone |
|---|---|---|
| `/` | Table with a state badge per environment, search box, "Load more". Clicking a badge opens the quick change menu. | M2 |
| `/flags/:key` | Details, environment cards, tenant editor. Edit and delete come in M3, history in M6. | M2 |
| `/flags/new` | Create form | M3 |

**Components:** `FlagTable`, `StateBadge`, `QuickStateMenu`, `EnvironmentCard`, `TenantEditor`, `RegionEditor`, `ConfirmDialog`, `FlagForm`, `ErrorBanner`, and an `api.js` client that turns error responses into typed errors.

**Behavior:**

- Search waits 300 ms after typing and ignores responses that arrive out of order.
- Quick change to Off or On applies directly. "Targeted" reuses the stored tenants and regions, or opens the details page if there are no tenants.
- On a 409, keep the user's unsaved input, explain what happened and offer a reload. Never overwrite silently.
- State is shown with text as well as color.
- Deleting requires typing the flag key.

React's own state is sufficient. Add `react-router-dom` in M2; no state library.

## 7. Authentication (M5)

| | People (web UI) | Backend services | Browser frontends |
|---|---|---|---|
| Method | OIDC single sign-on, authorization code flow with PKCE | Secret API key | Publishable key |
| Sent as | Session cookie: `HttpOnly`, `Secure`, `SameSite=Lax` | `Authorization: Bearer ffs_...` | `Authorization: Bearer ffp_...` |
| Can access | Management and evaluation | Evaluation, one environment | Evaluation, one environment, allowed origins |

Roles come from the identity provider at sign-in. Sessions last one hour, which bounds how long a role change takes.

| | `manager` | `developer` | `product_user` |
|---|---|---|---|
| View flags | Yes | Yes | Yes |
| Create, edit and delete flags | No | Yes | No |
| Change dev and staging | No | Yes | No |
| Turn on in prod, or change the tenants or regions while it is on | Yes | No | No |
| Turn off in prod | Yes | Yes | No |

- Each key belongs to one application and one environment. A request for another environment gets 403.
- Only a SHA-256 hash of the key is stored, which is sufficient for long random values. The full key is shown once.
- Key lookups are cached for 60 seconds, so revocation takes up to a minute.
- State-changing requests that use a cookie must be JSON and have a matching `Origin` header, which blocks CSRF.
- Keys are created with a CLI command at first; a UI can follow.
- **Publishable keys are public.** Origin checks only restrict browsers, so anyone can evaluate any tenant ID. Flag results must never be used for authorization or treated as secret. Rate limiting applies.

## 8. Error handling and edge cases

| Case | Behavior |
|---|---|
| Two people edit the same environment | The second save gets 409 |
| Two people create the same key | One gets 201, the other 409 |
| State changes while the flag is deleted | The update gets 404; nothing is recreated |
| Prod is turned on during a delete | The delete transaction fails with 409 |
| DynamoDB isn't ready at startup | Bootstrap retries for 30 seconds, then exits with a clear error |
| DynamoDB is slow or down | Short timeouts (1 s connect, 2 s read) and 2 retries, then 503 |
| A flag has a missing environment item | Shown as Off and logged as an error |
| Unexpected exception | 500 with a generic message; the stack trace goes only to the log |
| Service is unreachable | Callers use a short timeout and treat the flag as off |

Logs are JSON lines on stdout with request ID, route, status and duration.

## 9. Testing strategy

| Level | Covers | From |
|---|---|---|
| Unit (pytest) | Evaluation for every state, validation limits | M1 |
| API and repository (pytest, DynamoDB Local) | Each endpoint's success and errors, version conflicts, list kept when Off, bootstrap run twice | M1 |
| Concurrency | Parallel tenant adds lose nothing; delete against state change | M2, M3 |
| Frontend (Vitest, Testing Library) | Quick change, prod confirmation, conflict handling | M2 |
| Cache | Expiry with a fake clock, stale value during an outage | M4 |
| Load (k6 or Locust) | 1,000 requests/s, p99 under 50 ms | M4 |
| Auth | Wrong environment, revoked key, API key on management routes | M5 |

Tests use DynamoDB Local instead of mocks, because conditions and transactions are where the bugs would be. Each run uses its own table name, so development data is never touched.

Run them with `docker compose --profile test run --rm --build tests`.

## 10. Project structure

```
.
├── plan.md
├── README.md
├── Dockerfile
├── docker-compose.yml
├── .dockerignore
├── .gitattributes          # force LF line endings
├── .gitignore              # .idea/, node_modules/, dist/, __pycache__/, .env
├── backend/
│   ├── requirements.txt    # pinned
│   ├── requirements-dev.txt
│   ├── app/
│   │   ├── __init__.py     # create_app(), React fallback
│   │   ├── config.py
│   │   ├── errors.py
│   │   ├── validation.py
│   │   ├── bootstrap.py    # python -m app.bootstrap
│   │   ├── routes/         # flags.py, evaluate.py
│   │   ├── services/       # flags.py, evaluation.py
│   │   └── dal/            # repository.py (the only boto3 user), entities.py (what it returns)
│   └── tests/
└── frontend/
    ├── package.json
    ├── package-lock.json
    ├── vite.config.js      # proxies /api to :8080 in development
    ├── index.html
    └── src/                # main.jsx, App.jsx, api.js, components/, pages/
```

The existing `main.py` is PyCharm's sample file and can be deleted.

## 11. Docker setup

### Dockerfile stages

1. **`frontend`** (`node:22-alpine`): `npm ci`, then `npm run build`.
2. **`base`** (`python:3.12-slim`): install `requirements.txt`, copy the backend.
3. **`test`** (from `base`): add dev requirements; runs `pytest`.
4. **`runtime`** (from `base`, last so it is the default): copy the React build, switch to a non-root user, then run:

```
sh -c "python -m app.bootstrap && exec gunicorn -b 0.0.0.0:8080 --worker-class gthread --workers 2 --threads 8 'app:create_app()'"
```

Bootstrap runs before gunicorn starts, so workers don't race to create the table. Keeping the command in the Dockerfile avoids a shell script that Windows line endings could break.

### docker-compose services

| Service | Setup |
|---|---|
| `app` | Builds `runtime`; port `127.0.0.1:8080:8080`; depends on `dynamodb` |
| `dynamodb` | `amazon/dynamodb-local`, pinned version; port `127.0.0.1:8000:8000`; volume `dynamodb-data:/home/dynamodblocal/data`; `user: root`; command `-jar DynamoDBLocal.jar -sharedDb -dbPath /home/dynamodblocal/data` |
| `tests` | Builds `test`; profile `test`, so `docker compose up` never starts it |

`user: root` is needed because a new named volume is typically owned by root, which the image's default user can't write to. This applies to local development only.

### Environment variables

| Variable | Compose value | Purpose |
|---|---|---|
| `TABLE_NAME` | `feature_flags` | Table name |
| `DYNAMODB_ENDPOINT` | `http://dynamodb:8000` | Leave unset for real AWS |
| `AWS_REGION` | `us-east-1` | Passed explicitly to boto3 |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | `local` | Dummy values; use an IAM role on AWS |
| `CREATE_TABLE` | `true` | `false` on AWS |
| `SEED_DATA` | `true` | `false` outside development |
| `LOG_LEVEL` | `INFO` | |
| `EVAL_CACHE_TTL_SECONDS` | `5` | M4; 0 to 10, `0` disables the cache |
| `SESSION_SECRET`, `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | from `.env` | M5; never committed. `SESSION_SECRET` needs 32 characters unless `APP_URL` is on localhost |

### Persistence and seeding

- Data survives `docker compose down`. `docker compose down -v` resets it.
- Seeding never overwrites a flag. It writes a marker when finished and is then skipped, so **a seeded flag you delete doesn't return on restart**.
- Seed flags, covering every state:

| Key | dev | staging | prod |
|---|---|---|---|
| `new-checkout` | On | Tenants: `acme`, `globex` | Off |
| `dark-mode` | On | On | On |
| `beta-reports` | Tenants: `acme` | Off | Off |

## 12. Implementation steps after the MVP

Each milestone ends with passing tests and a working `docker compose up`.

**M2: list and targeting**
1. Add search, limit and cursor to `GET /flags`.
2. Add the tenant add and remove endpoints with conflict retries.
3. Add routing, the flag table, search and quick state change.
4. Move the MVP cards into the details page and add the tenant editor.

**M3: flag lifecycle**
1. Create and delete transactions; edit metadata.
2. Create form, edit form and delete dialog.

**M4: evaluation at scale**
1. Thread-safe cache around the evaluation read, with stale fallback.
2. Bulk evaluation.
3. Load test, then tune workers and threads. If one container isn't enough, run more; the app is stateless.

**M5: authentication** (required before any deployment)
1. API keys, the CLI and evaluation checks.
2. OIDC login, sessions, CSRF protection; write `updated_by`.
3. CORS and rate limiting for publishable keys.

**M6: audit log**
1. Write an audit entry in the same transaction as every change. For tenant lists, store only the IDs added and removed.
2. History endpoint and view. Entries are kept after a flag is deleted.

Done. An update or delete reads the current items first, because a transaction returns no old values, and its
conditions then require the items to be unchanged. API keys are not audited.

## 13. Trade-offs and rejected alternatives

| Decision | Rejected | Why, and when to revisit |
|---|---|---|
| Tenants inside the state item | One item per tenant (initial proposal) | Atomic changes and a single read. Revisit if a flag needs several thousand tenants; the change stays inside the repository, plus a data migration. |
| Four items per flag | One item for the whole flag | One item is simpler, but every evaluation would read all environments' tenants, and dev edits would conflict with prod edits. |
| Index without tenants | `Scan` the table | A scan reads, and charges for, every tenant list. |
| Index without tenants | Copy a state summary into `META` | It would turn every state change into a two-item transaction. |
| Filter search in the app | OpenSearch, n-gram items | Unjustified for 1,000 flags. Each search reads about 1 MB; cache the list briefly if that matters. Revisit at around 10,000 flags. |
| In-process cache | Redis, DAX | Another component to run, for a target a 5-second TTL already meets. |
| Polling by TTL | Push updates (streams, SSE) | Only needed for sub-second propagation. |
| 404 for an unknown flag | `enabled: false` | Silent `false` hides typos. |
| `version` in the body | `ETag` and `If-Match` | Equivalent, but easier to use when one response contains several versions. |
| Single Flask service | Separate evaluation service | Required, and simpler. The cost is that UI and evaluation traffic share capacity. |
| Bootstrap in the app container | A separate init container | Keeps to two containers. Disabled on AWS. |
