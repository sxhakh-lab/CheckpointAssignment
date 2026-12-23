from flask import Blueprint, current_app, jsonify, request, url_for

from . import json_body

bp = Blueprint("flags", __name__, url_prefix="/api/v1/flags")


def _service():
    return current_app.extensions["flags"]


@bp.get("")
def list_flags():
    return jsonify(_service().list_flags(request.args))


@bp.post("")
def create_flag():
    flag = _service().create_flag(json_body())
    return jsonify(flag), 201, {"Location": url_for("flags.get_flag", key=flag["key"])}


@bp.get("/<key>")
def get_flag(key):
    return jsonify(_service().get_flag(key))


@bp.patch("/<key>")
def edit_flag(key):
    return jsonify(_service().edit_flag(key, json_body()))


@bp.delete("/<key>")
def delete_flag(key):
    _service().delete_flag(key)
    return "", 204


@bp.patch("/<key>/environments/<env>")
def change_state(key, env):
    return jsonify(_service().change_state(key, env, json_body()))


@bp.post("/<key>/environments/<env>/tenants")
def add_tenants(key, env):
    return jsonify(_service().add_tenants(key, env, json_body()))


@bp.delete("/<key>/environments/<env>/tenants/<tenant_id>")
def remove_tenant(key, env, tenant_id):
    return jsonify(_service().remove_tenant(key, env, tenant_id))
