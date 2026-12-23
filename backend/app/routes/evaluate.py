from flask import Blueprint, current_app, jsonify, request

from ..validation import parse_bulk_evaluation, parse_evaluation
from . import json_body

bp = Blueprint("evaluate", __name__, url_prefix="/api/v1/evaluate")


def _service():
    return current_app.extensions["evaluation"]


@bp.get("")
def evaluate():
    return jsonify(_service().evaluate_flag(*parse_evaluation(request.args)))


@bp.post("/bulk")
def evaluate_bulk():
    return jsonify(_service().evaluate_flags(*parse_bulk_evaluation(json_body())))
