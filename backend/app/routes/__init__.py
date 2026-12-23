from flask import request
from werkzeug.exceptions import BadRequest, UnsupportedMediaType

from ..errors import ValidationError


def json_body():
    try:
        return request.get_json()
    except (BadRequest, UnsupportedMediaType) as error:
        raise ValidationError({"body": "Must be valid JSON with Content-Type application/json."}) from error
