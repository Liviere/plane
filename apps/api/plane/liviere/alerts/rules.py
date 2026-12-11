# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Levels, states and the validation of alerts and alert settings (no database access).

Levels, from quiet to loud: log (only stored, closed at once), info (push), warning (push and one e-mail),
critical (push and e-mail at once, then every `critical_repeat_minutes` until acknowledged or resolved).

States: open → acknowledged (a person in the browser) → resolved (the source, or a person), or closed. An open or
acknowledged alert holds its `key`: the same key reported again bumps it instead of creating a new alert, until it
is resolved (owner's decision of 2026-12-09: acknowledging must not let the next report of a problem that still
lasts ring again).

Flows (owner's decision of 2026-12-11): what an alert needs before it is over, chosen per project for log and
info, fixed for warning and critical, and stored on the alert when it is created (a changed setting applies to new
alerts only):
- none: closed at once (a log by default; an info still pushes once);
- acknowledge: open until "Acknowledge", which closes it and frees its key, so for info and log the next report of
  the same key is a new alert that notifies again (the 2026-12-09 rule above holds for the full flow only);
- full: open → acknowledged → resolved (always for warning and critical; info before 2026-12-11).
See LIVIERE.md ("Alerts").

Error messages never quote what the client sent: they reach the client only, but the alert text must not end up
in logs either."""

import unicodedata

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

LOG, INFO, WARNING, CRITICAL = "log", "info", "warning", "critical"
LEVELS = (LOG, INFO, WARNING, CRITICAL)
RANK = {level: rank for rank, level in enumerate(LEVELS)}
PUSH_LEVELS = (INFO, WARNING, CRITICAL)
EMAIL_LEVELS = (WARNING, CRITICAL)

OPEN, ACKNOWLEDGED, RESOLVED, CLOSED = "open", "acknowledged", "resolved", "closed"
STATUSES = (OPEN, ACKNOWLEDGED, RESOLVED, CLOSED)
# States in which a pending notification (`next_notify_at`) is still sent: open alerts, and an info of the "none"
# flow, which is closed from the start but pushes once
NOTIFIABLE_STATUSES = (OPEN, CLOSED)
# Flows: what an alert needs before it is over (see the module docstring)
NONE, ACKNOWLEDGE, FULL = "none", "acknowledge", "full"
FLOWS = (NONE, ACKNOWLEDGE, FULL)
# Levels whose flow a project chooses, with the default of each; warning and critical always have the full flow
DEFAULT_FLOWS = {LOG: NONE, INFO: ACKNOWLEDGE}
FLOW_SETTING = {LOG: "log_flow", INFO: "info_flow"}

# States in which an alert holds its key (partial unique index of the migration, bumping, resolving by key)
KEY_HOLDING_STATUSES = (OPEN, ACKNOWLEDGED)

# Results of a report
CREATED, BUMPED, ESCALATED = "created", "bumped", "escalated"

MAX_TITLE = 200
MAX_BODY = 10_000
MAX_SOURCE = 100
MAX_KEY = 200
MAX_EMAIL = 254
MAX_RECIPIENTS = 20
MIN_REPEAT_MINUTES = 5
MAX_REPEAT_MINUTES = 1440
DEFAULT_REPEAT_MINUTES = 60

ALERT_FIELDS = ("level", "title", "body", "source", "key", "email_to")
SETTINGS_FIELDS = ("enabled", "email_recipients", "critical_repeat_minutes", "log_flow", "info_flow")


class AlertError(ValueError):
    """A request the client got wrong (400): `field` says where, `code` what."""

    def __init__(self, message, field=None, code="validation_error"):
        super().__init__(message)
        self.field = field
        self.code = code

    def as_dict(self):
        return {"error": str(self), "code": self.code, "field": self.field}


def body_object(data):
    if not isinstance(data, dict):
        raise AlertError("The body must be a JSON object")
    return data


def only(data, allowed):
    for name in data:
        if name not in allowed:
            raise AlertError(f"Unknown field '{name}'", name, code="unknown_field")


def _has_control(text, allow_newlines=False):
    for char in text:
        if allow_newlines and char in "\n\r\t":
            continue
        if unicodedata.category(char) == "Cc":
            return True
    return False


def line(value, field, maximum, required=False):
    """One line of text (no control characters: titles end up in e-mail subjects), trimmed; None when empty."""
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise AlertError(f"'{field}' is required", field, code="required")
        return None
    if not isinstance(value, str):
        raise AlertError(f"'{field}' must be text", field)
    value = value.strip()
    if _has_control(value):
        raise AlertError(f"'{field}' must be one line without control characters", field, code="invalid_text")
    if len(value) > maximum:
        raise AlertError(f"'{field}' is longer than {maximum} characters", field, code="too_long")
    return value


def body_text(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise AlertError("'body' must be text", "body")
    if _has_control(value, allow_newlines=True):
        raise AlertError("'body' must not contain control characters", "body", code="invalid_text")
    if len(value) > MAX_BODY:
        raise AlertError(f"'body' is longer than {MAX_BODY} characters", "body", code="too_long")
    return value


def key_value(value, field="key", required=False):
    if value is None or value == "":
        if required:
            raise AlertError(f"'{field}' is required", field, code="required")
        return None
    if not isinstance(value, str):
        raise AlertError(f"'{field}' must be text", field)
    if any(char.isspace() or unicodedata.category(char) == "Cc" for char in value):
        raise AlertError(f"'{field}' must not contain spaces or control characters", field, code="invalid_key")
    if len(value) > MAX_KEY:
        raise AlertError(f"'{field}' is longer than {MAX_KEY} characters", field, code="too_long")
    return value


def level_value(value):
    if value is None or value == "":
        raise AlertError("'level' is required", "level", code="required")
    if value not in LEVELS:
        raise AlertError(f"'level' must be one of {', '.join(LEVELS)}", "level", code="invalid_level")
    return value


def email_address(value, field):
    """A lower-case e-mail address (addresses are compared without regard to case)."""
    if not isinstance(value, str):
        raise AlertError(f"'{field}' must list e-mail addresses", field, code="invalid_email")
    value = value.strip().lower()
    if len(value) > MAX_EMAIL:
        raise AlertError(f"An address in '{field}' is too long", field, code="invalid_email")
    try:
        validate_email(value)
    except ValidationError:
        raise AlertError(f"'{field}' contains an invalid e-mail address", field, code="invalid_email")
    return value


def email_list(value, field):
    """Distinct addresses in the given order."""
    if not isinstance(value, list):
        raise AlertError(f"'{field}' must be a list of e-mail addresses", field)
    addresses = []
    for item in value:
        address = email_address(item, field)
        if address not in addresses:
            addresses.append(address)
    return addresses


def recipients_value(value):
    addresses = email_list(value, "email_recipients")
    if len(addresses) > MAX_RECIPIENTS:
        raise AlertError(
            f"At most {MAX_RECIPIENTS} addresses are allowed", "email_recipients", code="too_many_recipients"
        )
    return addresses


def email_to_value(value, allowed):
    """None (every address of the project) or a subset of the project's addresses (may be empty: no e-mail)."""
    if value is None:
        return None
    addresses = email_list(value, "email_to")
    allowed = set(allowed or [])
    if any(address not in allowed for address in addresses):
        raise AlertError(
            "'email_to' may only contain addresses from the project's alert settings",
            "email_to",
            code="email_not_allowed",
        )
    return addresses


def repeat_minutes_value(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise AlertError("'critical_repeat_minutes' must be a whole number", "critical_repeat_minutes")
    if not MIN_REPEAT_MINUTES <= value <= MAX_REPEAT_MINUTES:
        raise AlertError(
            f"'critical_repeat_minutes' must be between {MIN_REPEAT_MINUTES} and {MAX_REPEAT_MINUTES}",
            "critical_repeat_minutes",
            code="out_of_range",
        )
    return value


def flow_value(value, field):
    if value not in FLOWS:
        raise AlertError(f"'{field}' must be one of {', '.join(FLOWS)}", field, code="invalid_flow")
    return value


def flow_of(level, settings):
    """The flow of a new alert of `level` by the project's settings (None: the defaults)."""
    if level not in DEFAULT_FLOWS:
        return FULL
    return getattr(settings, FLOW_SETTING[level], None) or DEFAULT_FLOWS[level]


def boolean(value, field):
    if not isinstance(value, bool):
        raise AlertError(f"'{field}' must be true or false", field)
    return value


def parse_alert(data, allowed_emails):
    """The fields of a new report, validated."""
    data = body_object(data)
    only(data, ALERT_FIELDS)
    return {
        "level": level_value(data.get("level")),
        "title": line(data.get("title"), "title", MAX_TITLE, required=True),
        "body": body_text(data.get("body")),
        "source": line(data.get("source"), "source", MAX_SOURCE),
        "key": key_value(data.get("key")),
        "email_to": email_to_value(data.get("email_to"), allowed_emails),
    }


def parse_settings(data):
    """The settings fields sent (any of SETTINGS_FIELDS, at least one), validated."""
    data = body_object(data)
    only(data, SETTINGS_FIELDS)
    if not data:
        raise AlertError(f"Send at least one of {', '.join(SETTINGS_FIELDS)}")
    parsers = {
        "enabled": lambda value: boolean(value, "enabled"),
        "email_recipients": recipients_value,
        "critical_repeat_minutes": repeat_minutes_value,
        "log_flow": lambda value: flow_value(value, "log_flow"),
        "info_flow": lambda value: flow_value(value, "info_flow"),
    }
    return {name: parsers[name](value) for name, value in data.items()}


def parse_key(data):
    data = body_object(data)
    only(data, ("key",))
    return key_value(data.get("key"), required=True)
