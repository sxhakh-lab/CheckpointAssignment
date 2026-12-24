import pytest
import requests
from authlib.integrations.base_client import MismatchingStateError, OAuthError

from app import create_app, keys
from app.config import Config
from app.errors import StorageUnavailable, Unauthenticated
from app.services.api_keys import ApiKeyService, create_key

from conftest import APP_URL, sign_in

FLAGS = "/api/v1/flags"
CHECKOUT = f"{FLAGS}/new-checkout"  # prod is OFF
DARK = f"{FLAGS}/dark-mode"  # prod is ON
EVALUATE = "/api/v1/evaluate?flag_key=dark-mode&tenant_id=acme&environment="


def error_code(response):
    return response.get_json()["error"]["code"]


# --- roles ---------------------------------------------------------------

def env(url, name):
    return f"{url}/environments/{name}"


M, D, P = "manager", "developer", "product_user"

# (method, url, body, roles that may do it)
RULES = [
    ("GET", FLAGS, None, {M, D, P}),
    ("GET", CHECKOUT, None, {M, D, P}),
    ("GET", EVALUATE + "prod", None, {M, D, P}),
    ("POST", FLAGS, {"key": "sso", "name": "SSO"}, {D}),
    ("PATCH", CHECKOUT, {"name": "x", "version": 1}, {D}),
    ("DELETE", CHECKOUT, None, {D}),
    # dev and staging
    ("PATCH", env(CHECKOUT, "dev"), {"status": "OFF", "version": 1}, {M, D}),
    ("PATCH", env(CHECKOUT, "staging"), {"status": "ON", "version": 1}, {M, D}),
    ("POST", env(CHECKOUT, "staging") + "/tenants", {"tenant_ids": ["x"]}, {M, D}),
    ("DELETE", env(CHECKOUT, "staging") + "/tenants/acme", None, {M, D}),
    # turning prod on
    ("PATCH", env(CHECKOUT, "prod"), {"status": "ON", "version": 1}, {M}),
    ("PATCH", env(CHECKOUT, "prod"), {"status": "TARGETED", "tenants": ["acme"], "version": 1}, {M}),
    ("PATCH", env(CHECKOUT, "prod"), {"status": "TARGETED", "regions": ["eu"], "version": 1}, {M}),
    # turning prod off
    ("PATCH", env(DARK, "prod"), {"status": "OFF", "version": 1}, {M, D}),
    # the prod lists: free to prepare while off, but live while on
    ("PATCH", env(CHECKOUT, "prod"), {"tenants": ["acme"], "version": 1}, {M, D}),
    ("POST", env(CHECKOUT, "prod") + "/tenants", {"tenant_ids": ["x"]}, {M, D}),
    ("PATCH", env(CHECKOUT, "prod"), {"regions": ["eu"], "version": 1}, {M, D}),
    ("PATCH", env(DARK, "prod"), {"tenants": ["acme"], "version": 1}, {M}),
    ("PATCH", env(DARK, "prod"), {"regions": ["eu"], "version": 1}, {M}),
    ("POST", env(DARK, "prod") + "/tenants", {"tenant_ids": ["x"]}, {M}),
    ("DELETE", env(DARK, "prod") + "/tenants/x", None, {M}),
]


@pytest.mark.parametrize("method, url, body, allowed", RULES)
def test_role_rules(app, method, url, body, allowed):
    # Refused roles first, so that they see the original data.
    for role in sorted({M, D, P} - allowed):
        before = sign_in(app, P).get(FLAGS).get_json()
        response = sign_in(app, role).open(url, method=method, json=body)
        assert (response.status_code, error_code(response)) == (403, "FORBIDDEN"), role
        assert sign_in(app, P).get(FLAGS).get_json() == before
    for role in sorted(allowed)[:1]:
        assert sign_in(app, role).open(url, method=method, json=body).status_code < 300, role


@pytest.mark.parametrize("role", [M, D])
def test_both_can_turn_prod_off(app, role):
    response = sign_in(app, role).patch(env(DARK, "prod"), json={"status": "OFF", "version": 1})
    assert response.status_code == 200
    assert response.get_json()["updated_by"] == "test-user"


def test_developer_with_stale_version_gets_a_conflict(app):
    sign_in(app, M).patch(env(CHECKOUT, "prod"), json={"status": "ON", "version": 1})
    response = sign_in(app, D).patch(env(CHECKOUT, "prod"), json={"tenants": ["x"], "version": 1})
    assert error_code(response) == "VERSION_CONFLICT"


def test_user_without_a_role(app):
    client = sign_in(app)
    assert client.get("/api/v1/me").get_json() == {"username": "test-user", "name": "Test User", "roles": []}
    assert error_code(client.get(FLAGS)) == "FORBIDDEN"


# --- sessions ------------------------------------------------------------

def test_everything_needs_authentication(app):
    client = app.test_client()
    for url in (FLAGS, CHECKOUT, "/api/v1/me", EVALUATE + "prod", "/api/v1/nope"):
        response = client.get(url)
        assert (response.status_code, error_code(response)) == (401, "UNAUTHENTICATED")
    assert client.post(FLAGS, json={"key": "a", "name": "a"}).status_code == 401
    assert client.get("/healthz").status_code == 200
    assert client.get("/").status_code == 200


@pytest.mark.parametrize("origin", [None, "null", "http://evil.example", "http://localhost:8080.evil.example"])
def test_forged_request_is_refused(app, origin):
    client = sign_in(app, D)
    del client.environ_base["HTTP_ORIGIN"]
    headers = {"Origin": origin} if origin else {}
    response = client.post(FLAGS, json={"key": "a", "name": "a"}, headers=headers)
    assert error_code(response) == "FORBIDDEN"
    assert client.post("/auth/logout", headers=headers).status_code == 403


def test_cookie_with_wrong_signature_is_ignored(app, config):
    other = create_app(Config(**{**vars(config), "session_secret": "other"}))
    cookie = sign_in(other, M).get_cookie("session").value
    client = app.test_client()
    client.set_cookie("session", cookie)
    assert client.get(FLAGS).status_code == 401


def test_session_secret_is_required():
    with pytest.raises(RuntimeError):
        create_app(Config())


def test_sign_in_and_out(app, monkeypatch):
    oidc = app.extensions["oidc"]
    monkeypatch.setattr(oidc, "authorize_access_token", lambda: {
        "id_token": "the-id-token",
        "userinfo": {"sub": "1", "preferred_username": "dana", "name": "Dana", "roles": ["developer", "other"]}})
    monkeypatch.setattr(oidc, "load_server_metadata", lambda: {"end_session_endpoint": "http://idp/logout"})
    client = app.test_client()
    with client.session_transaction() as session:
        session["next"] = "//evil.example"
    response = client.get("/auth/callback")
    assert response.headers["Location"].startswith(APP_URL + "/")
    cookie = response.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Expires" in cookie
    assert client.get("/api/v1/me").get_json() == {"username": "dana", "name": "Dana", "roles": ["developer"]}

    redirect = client.post("/auth/logout", headers={"Origin": APP_URL}).get_json()["redirect"]
    assert redirect.startswith("http://idp/logout?id_token_hint=the-id-token&")
    assert client.get("/api/v1/me").status_code == 401


def test_failed_sign_in(app, monkeypatch):
    def fail():
        raise MismatchingStateError()

    monkeypatch.setattr(app.extensions["oidc"], "authorize_access_token", fail)
    client = app.test_client()
    assert client.get("/auth/callback").status_code == 401
    assert client.get("/api/v1/me").status_code == 401


@pytest.mark.parametrize("error, status, retries", [
    (requests.ConnectionError(), 503, True), (OAuthError("mismatching_issuer"), 500, False)])
def test_login_when_the_provider_fails(app, monkeypatch, error, status, retries):
    def fail(_):
        raise error

    monkeypatch.setattr(app.extensions["oidc"], "authorize_redirect", fail)
    response = app.test_client().get("/auth/login")
    assert response.status_code == status
    assert (b"http-equiv" in response.data) is retries


# --- API keys ------------------------------------------------------------

def bearer(key):
    return {"Authorization": f"Bearer {key}"}


def test_api_key(app, repository):
    _, key = create_key(repository, "billing", "staging")
    client = app.test_client()
    assert client.get(EVALUATE + "staging", headers=bearer(key)).get_json()["enabled"] is True
    assert client.get(EVALUATE + "prod", headers=bearer(key)).status_code == 403
    bulk = {"environment": "staging", "tenant_id": "acme", "flag_keys": ["dark-mode"]}
    assert client.post("/api/v1/evaluate/bulk", json=bulk, headers=bearer(key)).status_code == 200
    bulk["environment"] = "dev"
    assert client.post("/api/v1/evaluate/bulk", json=bulk, headers=bearer(key)).status_code == 403
    for method, url in (("GET", FLAGS), ("DELETE", CHECKOUT), ("GET", "/api/v1/me")):
        assert client.open(url, method=method, headers=bearer(key)).status_code == 403


def test_invalid_api_keys(app, repository):
    key_id, key = create_key(repository, "billing", "staging")
    client = app.test_client()
    wrong_secret = f"ffs_{key_id}_{'A' * 43}"
    for header in (bearer(wrong_secret), bearer(key[:-1]), bearer("x"), bearer(f"ffs_{'0' * 16}_{'A' * 43}"),
                   {"Authorization": f"Basic {key}"}, {"Authorization": ""}):
        assert client.get(EVALUATE + "staging", headers=header).status_code == 401


def test_only_the_hash_is_stored(config, repository):
    _, key = create_key(repository, "billing", "staging")
    items = str(repository.client.scan(TableName=config.table_name)["Items"])
    assert "billing" in items
    assert key.rsplit("_", 1)[0] not in items and key[21:] not in items


def test_revoked_key_stops_working_within_a_minute(repository):
    now = [0.0]
    service = ApiKeyService(repository, clock=lambda: now[0])
    key_id, key = create_key(repository, "billing", "prod")
    service.authenticate(f"Bearer {key}")
    assert repository.revoke_api_key(key_id) is True
    assert repository.revoke_api_key("missing") is False
    service.authenticate(f"Bearer {key}")
    now[0] = 60
    with pytest.raises(Unauthenticated):
        service.authenticate(f"Bearer {key}")


def test_known_key_survives_a_storage_outage(repository, monkeypatch):
    now = [0.0]
    service = ApiKeyService(repository, clock=lambda: now[0])
    _, key = create_key(repository, "billing", "prod")
    service.authenticate(f"Bearer {key}")

    def down(_):
        raise StorageUnavailable()

    monkeypatch.setattr(repository, "get_api_key", down)
    now[0] = 299
    service.authenticate(f"Bearer {key}")
    now[0] = 301
    with pytest.raises(StorageUnavailable):
        service.authenticate(f"Bearer {key}")


def test_key_commands(config, app, monkeypatch, capsys):
    monkeypatch.setenv("TABLE_NAME", config.table_name)
    assert keys.main(["create", "--app", "billing", "--env", "prod"]) == 0
    lines = capsys.readouterr().out.splitlines()
    key_id, key = lines[0].split()[1], lines[1].split()[1]
    assert app.test_client().get(EVALUATE + "prod", headers=bearer(key)).status_code == 200
    assert keys.main(["revoke", key_id]) == 0
    assert keys.main(["revoke", "missing"]) == 1
    with pytest.raises(SystemExit):
        keys.main(["create", "--app", "billing", "--env", "qa"])
