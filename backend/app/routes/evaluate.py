from flask import Blueprint, current_app, jsonify, request

from ..auth import check_key_environment
from ..validation import parse_bulk_evaluation, parse_evaluation
from . import json_body

bp = Blueprint("evaluate", __name__, url_prefix="/api/v1/evaluate")


def _catalog():
    return current_app.extensions["catalog"]


def _service():
    return current_app.extensions["evaluation"]


@bp.get("")
def evaluate():
    flag_key, environment, tenant_id, region = parse_evaluation(request.args, _catalog())
    check_key_environment(environment)
    return jsonify(_service().evaluate_flag(flag_key, environment, tenant_id, region))


@bp.post("/bulk")
def evaluate_bulk():
    environment, tenant_id, flag_keys, region = parse_bulk_evaluation(json_body(), _catalog())
    check_key_environment(environment)
    return jsonify(_service().evaluate_flags(environment, tenant_id, flag_keys, region))
