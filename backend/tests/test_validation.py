"""Query parameters, text fields and configuration."""
import pytest

from app.config import Config
from app.errors import ValidationError
from app.validation import parse_metadata_change, parse_new_flag

EVALUATE = "/api/v1/evaluate?flag_key=dark-mode&environment=dev&tenant_id=acme"


@pytest.mark.parametrize("url, field", [
    (f"{EVALUATE}&regoin=eu", "regoin"),
    (f"{EVALUATE}&tenant_id=globex", "tenant_id"),
    (f"{EVALUATE}&region=eu&region=us", "region"),
    ("/api/v1/flags?serach=dark", "serach"),
    ("/api/v1/flags?limit=1&limit=2", "limit"),
    ("/api/v1/flags/dark-mode/history?page=2", "page"),
    ("/api/v1/flags/dark-mode/history?limit=1&limit=2", "limit"),
])
def test_unknown_and_repeated_parameters_are_rejected(client, url, field):
    response = client.get(url)
    assert response.status_code == 400
    assert set(response.json["error"]["details"]) == {field}


@pytest.mark.parametrize("url", [
    f"{EVALUATE}&region=eu", "/api/v1/flags?search=dark&limit=1&cursor=", "/api/v1/flags/dark-mode/history?limit=1",
])
def test_known_parameters_are_accepted(client, url):
    assert client.get(url).status_code == 200


@pytest.mark.parametrize("field", ["name", "description", "owner"])
@pytest.mark.parametrize("text", ["a\x00b", "a\x1bb", "a\x7fb", "a\u202eb", "a\u2066b", "a\u2028b", "a\ud800b"])
def test_forbidden_characters(field, text):
    with pytest.raises(ValidationError) as error:
        parse_new_flag({"key": "x", "name": "X", field: text})
    assert set(error.value.details) == {field}
    with pytest.raises(ValidationError):
        parse_metadata_change({"version": 1, field: text})


def test_only_the_description_may_have_several_lines():
    text = "one\r\n\ttwo\nthree"
    assert parse_new_flag({"key": "x", "name": "X", "description": text})["description"] == text
    for field in ("name", "owner"):
        with pytest.raises(ValidationError):
            parse_new_flag({"key": "x", "name": "X", field: text})


@pytest.mark.parametrize("name", ["\u200b", "\u200b \u200d", "\ufeff", "\u200f"])
def test_invisible_names(name):
    with pytest.raises(ValidationError) as error:
        parse_new_flag({"key": "x", "name": name})
    assert set(error.value.details) == {"name"}


# Including a joined emoji, and Hebrew with a right-to-left mark.
@pytest.mark.parametrize("name", ["Café", "結帳", "👩\u200d💻", "תשלום\u200f (EU)"])
def test_international_names(name):
    assert parse_new_flag({"key": "x", "name": name})["name"] == name


@pytest.fixture
def env(monkeypatch):
    for name in ("SESSION_COOKIE_SECURE", "SESSION_SECRET", "EVAL_CACHE_TTL_SECONDS", "APP_URL"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.mark.parametrize("value, expected", [
    ("true", True), ("on", True), (" YES ", True), ("1", True), ("", True),  # the default
    ("false", False), ("off", False), ("no", False), ("0", False),
])
def test_boolean_settings(env, value, expected):
    env.setenv("SESSION_COOKIE_SECURE", value)
    assert Config.from_env().session_cookie_secure is expected


@pytest.mark.parametrize("name, value", [
    ("SESSION_COOKIE_SECURE", "ture"),
    *(("EVAL_CACHE_TTL_SECONDS", value) for value in ("-1", "nan", "inf", "10.1", "five", "")),
])
def test_invalid_settings(env, name, value):
    env.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        Config.from_env()


@pytest.mark.parametrize("value", ["0", "2.5", "10"])
def test_cache_lifetime(env, value):
    env.setenv("EVAL_CACHE_TTL_SECONDS", value)
    assert Config.from_env().eval_cache_ttl_seconds == float(value)


def test_short_session_secret_is_for_local_use_only(env):
    env.setenv("SESSION_SECRET", "short-secret")
    assert Config.from_env().session_secret == "short-secret"
    env.setenv("APP_URL", "https://flags.example.com")
    with pytest.raises(ValueError, match="SESSION_SECRET") as error:
        Config.from_env()
    assert "short-secret" not in str(error.value)
    env.setenv("SESSION_SECRET", "s" * 32)
    assert Config.from_env().session_secret == "s" * 32
