"""Sign-in for people (OIDC) and API keys for applications."""
import logging
from datetime import timedelta
from urllib.parse import urlencode

import requests
from authlib.common.errors import AuthlibBaseError
from authlib.integrations.flask_client import OAuth
from flask import Blueprint, Flask, current_app, g, jsonify, redirect, request, session

from .config import Config
from .errors import Forbidden, Unauthenticated
from .permissions import ROLES, User
from .services.api_keys import ApiKeyService

log = logging.getLogger(__name__)

# Roles are read at sign-in, so this is also how long a role change can take to apply.
SESSION_LIFETIME = timedelta(hours=1)
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

bp = Blueprint("auth", __name__)


def register_auth(app: Flask, config: Config, api_keys: ApiKeyService) -> None:
    if not config.session_secret:
        raise RuntimeError("SESSION_SECRET must be set")
    app.secret_key = config.session_secret
    app.config.update(
        APP_URL=config.app_url,
        PERMANENT_SESSION_LIFETIME=SESSION_LIFETIME,
        SESSION_REFRESH_EACH_REQUEST=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=config.session_cookie_secure,
    )
    app.extensions["api_keys"] = api_keys
    app.extensions["oidc"] = OAuth(app).register(
        "oidc",
        server_metadata_url=config.oidc_metadata_url,
        issuer=config.oidc_issuer,
        client_id=config.oidc_client_id,
        client_secret=config.oidc_client_secret,
        client_kwargs={"scope": "openid profile", "code_challenge_method": "S256", "timeout": 5},
    )
    app.before_request(_authenticate)
    app.register_blueprint(bp)


def _authenticate() -> None:
    """Every /api/ request needs a signed-in user or, for evaluation only, an API key."""
    if not request.path.startswith("/api/"):
        return
    header = request.headers.get("Authorization")
    if header is not None:
        g.api_key = current_app.extensions["api_keys"].authenticate(header)
        if request.blueprint != "evaluate":
            raise Forbidden("API keys can only be used for evaluation.")
        return
    if "user" not in session:
        raise Unauthenticated("Sign in, or send an API key to use the evaluation API.")
    # Browsers send the cookie with forged requests too, but can't fake the origin.
    if request.method not in SAFE_METHODS and request.headers.get("Origin") != current_app.config["APP_URL"]:
        raise Forbidden("This request did not come from the feature flag UI.")
    user = session["user"]
    g.user = User(user["username"], user["name"], frozenset(user["roles"]))
    if request.endpoint != "auth.me":
        g.user.check_can_view()


def check_key_environment(env: str) -> None:
    """An API key may only read its own environment. Signed-in users may read all."""
    key = g.get("api_key")
    if key and key["env"] != env:
        raise Forbidden(f"This API key is for {key['env']} only.")


@bp.get("/api/v1/me")
def me():
    return jsonify({"username": g.user.username, "name": g.user.name, "roles": sorted(g.user.roles)})


@bp.get("/auth/login")
def login():
    target = request.args.get("next", "/")
    session["next"] = target if target.startswith("/") else "/"
    try:
        return current_app.extensions["oidc"].authorize_redirect(
            current_app.config["APP_URL"] + "/auth/callback")
    except requests.RequestException as error:
        log.warning("identity provider unavailable: %s", error)
        return _page("The sign-in service is not ready yet. This page retries automatically.", retry=True), 503
    except AuthlibBaseError:
        log.exception("identity provider is misconfigured")
        return _page("Sign-in is not set up correctly. See the service log."), 500


@bp.get("/auth/callback")
def callback():
    try:
        # Checks state, PKCE and nonce, and the ID token's signature, issuer, audience and expiry.
        token = current_app.extensions["oidc"].authorize_access_token()
    except (requests.RequestException, AuthlibBaseError, ValueError):
        log.warning("sign-in failed", exc_info=True)
        return _page("Sign-in failed."), 401
    claims = token["userinfo"]
    username = claims.get("preferred_username") or claims["sub"]
    # Appended to our own URL, so it can't redirect to another site.
    target = current_app.config["APP_URL"] + session.get("next", "/")
    session.clear()
    session.permanent = True
    session["user"] = {
        "username": username,
        "name": claims.get("name") or username,
        "roles": [role for role in ROLES if role in claims.get("roles", [])],
    }
    session["id_token"] = token["id_token"]
    return redirect(target)


@bp.post("/auth/logout")
def logout():
    """End our session, and return the URL that ends the identity provider's session."""
    if request.headers.get("Origin") != current_app.config["APP_URL"]:
        raise Forbidden("This request did not come from the feature flag UI.")
    id_token = session.get("id_token")
    session.clear()
    home = current_app.config["APP_URL"] + "/"
    try:
        end_session = current_app.extensions["oidc"].load_server_metadata().get("end_session_endpoint")
    except (requests.RequestException, AuthlibBaseError):
        end_session = None
    if not (end_session and id_token):
        return jsonify({"redirect": home})
    query = urlencode({"id_token_hint": id_token, "post_logout_redirect_uri": home})
    return jsonify({"redirect": f"{end_session}?{query}"})


def _page(message: str, retry: bool = False) -> str:
    refresh = '<meta http-equiv="refresh" content="3">' if retry else ""
    return (f'<!doctype html><html lang="en"><head><title>Sign in</title>{refresh}</head>'
            f'<body><p>{message}</p><p><a href="/">Try again</a></p></body></html>')
