from flask import Blueprint, current_app, g, jsonify

from ..validation import parse_new_name
from . import json_body

bp = Blueprint("settings", __name__, url_prefix="/api/v1/settings")


def _catalog():
    return current_app.extensions["catalog"]


def _settings():
    return {"environments": _catalog().environments(), "regions": _catalog().regions()}


def _add(kind: str):
    g.user.check_can_manage_settings()
    _catalog().add(kind, parse_new_name(json_body()), g.user.username)
    return jsonify(_settings()), 201


def _delete(kind: str, name: str):
    g.user.check_can_manage_settings()
    _catalog().delete(kind, name, g.user.username)
    return jsonify(_settings())


@bp.get("")
def get_settings():
    return jsonify(_settings())


@bp.post("/environments")
def add_environment():
    return _add("environment")


@bp.post("/regions")
def add_region():
    return _add("region")


@bp.delete("/environments/<name>")
def delete_environment(name):
    return _delete("environment", name)


@bp.delete("/regions/<name>")
def delete_region(name):
    return _delete("region", name)
