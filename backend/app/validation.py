"""Input validation. Functions return cleaned values or raise an ApiError."""
import base64
import binascii
import re
import unicodedata

from .errors import TenantLimitExceeded, ValidationError

# Built in. A manager can add more of both, and delete any of them, see catalog.py.
ENVIRONMENTS = ("dev", "staging", "prod")
STATUSES = ("OFF", "ON", "TARGETED")
REGIONS = ("eu", "il", "us")
MAX_ENVIRONMENTS = 10  # creating or deleting a flag writes all of them in one transaction
MAX_REGIONS = 20
MAX_NAME_LENGTH = 20  # of an environment or a region
MAX_TENANTS = 1000
MAX_KEY_LENGTH = 64
MAX_TENANTS_PER_ADD = 100
MAX_BULK_FLAGS = 100
MAX_SEARCH_LENGTH = 64
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100
DEFAULT_HISTORY_SIZE = 20
RESERVED_KEYS = {"new"}  # /flags/new is the create page in the UI
MAX_VERSION = 10**15  # keeps the number within what DynamoDB can store

_KEY = re.compile(r"[A-Za-z0-9]+(-[A-Za-z0-9]+)*")  # flag keys, case-sensitive
_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")  # environments, regions and applications
_TENANT = re.compile(r"[A-Za-z0-9._:-]{1,64}")


def is_flag_key(value) -> bool:
    return isinstance(value, str) and len(value) <= MAX_KEY_LENGTH and _KEY.fullmatch(value) is not None


def is_name(value) -> bool:
    return isinstance(value, str) and len(value) <= MAX_KEY_LENGTH and _NAME.fullmatch(value) is not None


def clean_tenant_id(value) -> str | None:
    """The trimmed tenant ID, or None if it is invalid."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if _TENANT.fullmatch(value) else None


def clean_tenants(value, field: str = "tenants") -> list[str]:
    if not isinstance(value, list):
        raise ValidationError({field: "Must be a list of tenant IDs."})
    cleaned = set()
    for item in value:
        tenant = clean_tenant_id(item)
        if tenant is None:
            raise ValidationError({
                field: f"Invalid tenant ID {str(item)[:80]!r}. "
                "Use 1 to 64 letters, digits, or the characters . _ : -"
            })
        cleaned.add(tenant)
    check_tenant_count(len(cleaned))
    return sorted(cleaned)


def check_tenant_count(count: int) -> None:
    if count > MAX_TENANTS:
        raise TenantLimitExceeded(
            f"A flag can target at most {MAX_TENANTS} tenants per environment.",
            {"limit": MAX_TENANTS, "received": count},
        )


def clean_regions(value, catalog) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) and catalog.has_region(item) for item in value):
        raise ValidationError({"regions": f"Must be a list containing only {', '.join(catalog.regions())}."})
    return sorted(set(value))


def _check_region(source, problems: dict, catalog) -> str | None:
    """The optional `region` of an evaluation, or None if it wasn't sent."""
    if "region" not in source:
        return None
    region = source["region"]
    if not (isinstance(region, str) and catalog.has_region(region, cached=True)):
        problems["region"] = f"Must be one of {', '.join(catalog.regions(cached=True))}."
    return region


def _check_fields(body, allowed: set[str]) -> dict:
    """Require a JSON object; return a problem for every unknown field."""
    if not isinstance(body, dict):
        raise ValidationError({"body": "Must be a JSON object."})
    return {field: "Unknown field." for field in body.keys() - allowed}


def _check_params(args, allowed: set[str]) -> dict:
    """Return a problem for every unknown or repeated query parameter."""
    problems = {name: "Unknown parameter." for name in args.keys() - allowed}
    problems.update({name: "Must be sent only once."
                     for name in args.keys() & allowed if len(args.getlist(name)) > 1})
    return problems


def _check_version(body: dict, problems: dict) -> int:
    version = body.get("version")
    # bool is a subclass of int, so check the exact type.
    if type(version) is not int or not 1 <= version <= MAX_VERSION:
        problems["version"] = "Required. Must be a positive integer."
    return version


def parse_new_name(body) -> str:
    """The name of a new environment or region."""
    problems = _check_fields(body, {"name"})
    name = body.get("name")
    if not is_name(name) or len(name) > MAX_NAME_LENGTH:
        problems["name"] = (
            f"Required. Use 1 to {MAX_NAME_LENGTH} lowercase letters and digits, separated by single hyphens."
        )
    if problems:
        raise ValidationError(problems)
    return name


def parse_state_change(body, catalog) -> tuple[int, str | None, list[str] | None, list[str] | None]:
    """Return (version, status, tenants, regions); None means "keep the stored value"."""
    problems = _check_fields(body, {"version", "status", "tenants", "regions"})
    version = _check_version(body, problems)
    if not body.keys() & {"status", "tenants", "regions"}:
        problems["body"] = "Provide status, tenants or regions."
    if "status" in body and body["status"] not in STATUSES:
        problems["status"] = f"Must be one of {', '.join(STATUSES)}."
    if problems:
        raise ValidationError(problems)

    tenants = clean_tenants(body["tenants"]) if "tenants" in body else None
    regions = clean_regions(body["regions"], catalog) if "regions" in body else None
    return version, body.get("status"), tenants, regions


def parse_evaluation(args, catalog) -> tuple[str, str, str, str | None]:
    """Return (flag_key, environment, tenant_id, region) from query parameters."""
    problems = _check_params(args, {"flag_key", "environment", "tenant_id", "region"})
    flag_key = args.get("flag_key")
    environment = args.get("environment")
    tenant_id = clean_tenant_id(args.get("tenant_id"))
    if not is_flag_key(flag_key):
        problems["flag_key"] = "Required. Must be a valid flag key."
    if not catalog.has_environment(environment, cached=True):
        problems["environment"] = f"Required. Must be one of {', '.join(catalog.environments(cached=True))}."
    if tenant_id is None:
        problems["tenant_id"] = "Required. Must be a valid tenant ID."
    region = _check_region(args, problems, catalog)
    if problems:
        raise ValidationError(problems)
    return flag_key, environment, tenant_id, region


_METADATA_LENGTHS = {"name": (1, 100), "description": (0, 500), "owner": (0, 100)}
# These reorder the text around them. The marks U+200E and U+200F are allowed: Hebrew and Arabic need them.
_TEXT_DIRECTION = set("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def _has_forbidden_character(text: str, multiline: bool) -> bool:
    """Control and text-direction characters, line separators, and halves of surrogate pairs."""
    return any(
        char in _TEXT_DIRECTION or unicodedata.category(char) in ("Cc", "Cs", "Zl", "Zp")
        for char in text if not (multiline and char in "\n\r\t")
    )


def _is_visible(text: str) -> bool:
    """Whether anything is left without spaces and invisible characters."""
    return any(unicodedata.category(char)[0] not in "CZ" for char in text)


def _clean_metadata(body: dict, problems: dict) -> dict[str, str]:
    """Trim and check whichever metadata fields are present."""
    cleaned = {}
    for field, (shortest, longest) in _METADATA_LENGTHS.items():
        if field not in body:
            continue
        value = body[field].strip() if isinstance(body[field], str) else None
        if value is None or not shortest <= len(value) <= longest:
            problems[field] = f"Must be text of {shortest} to {longest} characters."
        elif _has_forbidden_character(value, multiline=field == "description"):
            problems[field] = "Contains a control, text-direction or invalid character."
        elif field == "name" and not _is_visible(value):
            problems[field] = "Must contain a visible character."
        else:
            cleaned[field] = value
    return cleaned


def parse_new_flag(body) -> dict[str, str]:
    problems = _check_fields(body, {"key", *_METADATA_LENGTHS})
    key = body.get("key")
    if not is_flag_key(key):
        problems["key"] = (
            f"Required. Use 1 to {MAX_KEY_LENGTH} letters and digits, separated by single hyphens."
        )
    elif key.lower() in RESERVED_KEYS:  # the UI's routes ignore case
        problems["key"] = "This key is reserved."
    if "name" not in body:
        problems["name"] = "Required."
    metadata = _clean_metadata(body, problems)
    if problems:
        raise ValidationError(problems)
    return {"key": key, "description": "", "owner": "", **metadata}


def parse_metadata_change(body) -> tuple[int, dict[str, str]]:
    """Return (version, changed fields)."""
    problems = _check_fields(body, {"version", *_METADATA_LENGTHS})
    if "key" in problems:
        problems["key"] = "The key can't be changed."
    version = _check_version(body, problems)
    changes = _clean_metadata(body, problems)
    if not problems and not changes:
        problems["body"] = "Provide name, description or owner."
    if problems:
        raise ValidationError(problems)
    return version, changes


def parse_added_tenants(body) -> list[str]:
    problems = _check_fields(body, {"tenant_ids"})
    ids = body.get("tenant_ids")
    if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_TENANTS_PER_ADD:
        problems["tenant_ids"] = f"Required. Must be a list of 1 to {MAX_TENANTS_PER_ADD} tenant IDs."
    if problems:
        raise ValidationError(problems)
    return clean_tenants(ids, field="tenant_ids")


def parse_bulk_evaluation(body, catalog) -> tuple[str, str, list[str], str | None]:
    """Return (environment, tenant_id, flag_keys without duplicates, region)."""
    problems = _check_fields(body, {"environment", "tenant_id", "flag_keys", "region"})
    environment, keys = body.get("environment"), body.get("flag_keys")
    tenant_id = clean_tenant_id(body.get("tenant_id"))
    if not catalog.has_environment(environment, cached=True):
        problems["environment"] = f"Required. Must be one of {', '.join(catalog.environments(cached=True))}."
    if tenant_id is None:
        problems["tenant_id"] = "Required. Must be a valid tenant ID."
    if not isinstance(keys, list) or not 1 <= len(keys) <= MAX_BULK_FLAGS or not all(map(is_flag_key, keys)):
        problems["flag_keys"] = f"Required. Must be a list of 1 to {MAX_BULK_FLAGS} valid flag keys."
    region = _check_region(body, problems, catalog)
    if problems:
        raise ValidationError(problems)
    return environment, tenant_id, list(dict.fromkeys(keys)), region


def encode_cursor(key: str) -> str:
    return base64.urlsafe_b64encode(key.encode()).decode().rstrip("=")


def _decode(cursor: str) -> str | None:
    try:
        return base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True).decode()
    except (binascii.Error, ValueError):
        return None


def _decode_cursor(cursor: str) -> str | None:
    key = _decode(cursor)
    return key if is_flag_key(key) else None


_AUDIT_ID = re.compile(r"[0-9T:.Z-]{20,32}#[0-9a-f]{8}")


def _check_limit(args, default: int, problems: dict) -> int:
    limit = args.get("limit", str(default))
    if not re.fullmatch(r"[0-9]{1,3}", limit) or not 1 <= int(limit) <= MAX_PAGE_SIZE:
        problems["limit"] = f"Must be a number from 1 to {MAX_PAGE_SIZE}."
        return default
    return int(limit)


def parse_history(args) -> tuple[int, str | None]:
    """Return (limit, ID of the entry to start after) from query parameters."""
    problems = _check_params(args, {"limit", "cursor"})
    limit = _check_limit(args, DEFAULT_HISTORY_SIZE, problems)
    after = None
    if args.get("cursor"):
        after = _decode(args["cursor"])
        if after is None or not _AUDIT_ID.fullmatch(after):
            problems["cursor"] = "Invalid cursor."
    if problems:
        raise ValidationError(problems)
    return limit, after


def parse_listing(args) -> tuple[str, int, str | None]:
    """Return (search, limit, key to start after) from query parameters."""
    problems = _check_params(args, {"search", "limit", "cursor"})
    search = args.get("search", "").strip().lower()
    if len(search) > MAX_SEARCH_LENGTH:
        problems["search"] = f"Must be at most {MAX_SEARCH_LENGTH} characters."
    limit = _check_limit(args, DEFAULT_PAGE_SIZE, problems)
    after = None
    if args.get("cursor"):
        after = _decode_cursor(args["cursor"])
        if after is None:
            problems["cursor"] = "Invalid cursor."
    if problems:
        raise ValidationError(problems)
    return search, limit, after
