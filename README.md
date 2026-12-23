# Feature Flag Service

Turn features on or off per environment (dev, staging, prod), for everyone or only for specific tenants.
Developers and product managers use the web UI; applications ask the evaluation API whether a flag is on.

**Stack:** Flask, DynamoDB (DynamoDB Local in Docker), React, Docker Compose. The full design is in [plan.md](plan.md).

> **There is no authentication yet.** Ports are bound to `127.0.0.1`; do not expose or deploy the service.

## Status

| Part | Status |
|---|---|
| View, search, create, edit and delete flags; change state per environment | Done |
| Tenant targeting | Done |
| Evaluation API, single and bulk, with an in-process cache | Done |
| Redis cache, in the service and in applications | Planned, see [Caching](#caching) |
| Authentication and API keys | Planned |
| Audit log | Planned |

## Run

Requires Docker.

```
docker compose up --build
```

Open http://localhost:8080. Three sample flags are created on the first start.

Data survives `docker compose down`; `docker compose down -v` resets it.

DynamoDB Local is published on `127.0.0.1:8001`. Set `DYNAMODB_HOST_PORT` to use another port.

## Flag states

| State | Enabled for |
|---|---|
| `OFF` | Nobody |
| `ON` | All tenants |
| `TARGETED` | Only the tenants in the list |

The tenant list is kept when the state is `OFF` or `ON`, but only used with `TARGETED`.

## API

Base path: `/api/v1`

| Method and path | Purpose |
|---|---|
| `GET /evaluate?flag_key=&environment=&tenant_id=` | **For applications:** is this flag on for this tenant? |
| `POST /evaluate/bulk` | The same for up to 100 flags |
| `GET /flags?search=&limit=&cursor=` | List and search flags |
| `POST /flags` | Create a flag |
| `GET /flags/{key}` | Flag details, with the state in every environment |
| `PATCH /flags/{key}` | Edit name, description or owner |
| `DELETE /flags/{key}` | Delete a flag; it must be off in prod |
| `PATCH /flags/{key}/environments/{env}` | Change the state and/or the tenant list |
| `POST /flags/{key}/environments/{env}/tenants` | Add tenants |
| `DELETE /flags/{key}/environments/{env}/tenants/{tenant_id}` | Remove a tenant |

`GET /healthz` (no base path) reports that the process is up.

### Evaluate a flag

```
curl 'localhost:8080/api/v1/evaluate?flag_key=new-checkout&environment=staging&tenant_id=acme'
```

```json
{"flag_key": "new-checkout", "environment": "staging", "tenant_id": "acme", "enabled": true, "reason": "TENANT_TARGETED"}
```

Applications should use a short timeout and treat any error as "off".

### Create a flag and turn it on

```
curl -X POST localhost:8080/api/v1/flags -H 'Content-Type: application/json' \
  -d '{"key": "my-feature", "name": "My feature", "description": "What it does", "owner": "web"}'

curl -X PATCH localhost:8080/api/v1/flags/my-feature/environments/prod -H 'Content-Type: application/json' \
  -d '{"status": "TARGETED", "tenants": ["acme", "globex"], "version": 1}'
```

`version` is the environment's current version. If someone changed it in the meantime, the request fails with 409.

## Caching

### Today

Each worker process keeps evaluation data in its own memory for 5 seconds (`EVAL_CACHE_TTL_SECONDS`; `0` disables it),
so a change reaches callers within a few seconds. During a storage outage, the last known value is served for up to
5 minutes. The management API and the UI always read current data.

### Planned: Redis

Redis is **not implemented yet**. It will be used in two places:

1. **In this service.** Flag values will be cached in Redis, shared by all workers and containers, instead of in each
   process. This replaces the in-process cache described in plan.md. A change will update or remove the cached value.
2. **In applications.** Each application will cache the evaluation results it receives in Redis, keyed by environment,
   flag and tenant. This avoids a call to this service for every check.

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

Load test, with the service running (`RATE` is requests per second, default 1000):

```
docker compose --profile load run --rm load
```

It passes if p99 is under 50 ms with no failed or skipped requests. **The target is not met yet:** on a busy
development machine the service reached about 960 requests/s with a p99 of 245 ms. `WEB_CONCURRENCY` sets the number of
worker processes (default 6 in Compose).

## Development

With the service running: `cd frontend && npm install && npm run dev`. API calls are proxied to port 8080.

Successful evaluations are logged only with `LOG_LEVEL=DEBUG`; errors are always logged.

```
backend/app/       routes (HTTP), services (rules), repository.py (all DynamoDB access)
backend/tests/     pytest, against DynamoDB Local
frontend/src/      React app and tests
load-test/         k6 script
```
