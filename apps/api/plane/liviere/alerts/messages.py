# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Texts of alert notifications (push and e-mail). The server builds them, so they do not go through the web i18n
# files: Polish for a "pl…" language (the recipient's profile, plane/liviere/push/messages.is_polish), English
# otherwise. The level prefix of e-mail subjects stays English in both languages, for mail filters.

from plane.liviere.alerts.rules import CRITICAL, INFO, LOG, WARNING
from plane.liviere.push.messages import is_polish

LEVEL_NAMES = {
    "en": {LOG: "Log", INFO: "Info", WARNING: "Warning", CRITICAL: "Critical"},
    "pl": {LOG: "Log", INFO: "Informacja", WARNING: "Ostrzeżenie", CRITICAL: "Krytyczny"},
}
# Colours of the e-mail: the same family as the badges of the web page (grey, blue, yellow, red)
LEVEL_COLOURS = {LOG: "#60646C", INFO: "#3B82F6", WARNING: "#D97706", CRITICAL: "#DC2626"}

TEXTS = {
    "en": {
        "project": "Project",
        "time": "Time",
        "source": "Source",
        "occurrences": "Reported",
        "times": "times",
        "reminder": "Reminder",
        "open": "Open the alert in Plane",
        "footer": "Alerts of this project are sent to the addresses in its alert settings.",
    },
    "pl": {
        "project": "Projekt",
        "time": "Czas",
        "source": "Źródło",
        "occurrences": "Zgłoszony",
        "times": "razy",
        "reminder": "Przypomnienie",
        "open": "Otwórz alert w Plane",
        "footer": "Alerty tego projektu trafiają na adresy z jego ustawień alertów.",
    },
}


# The digest of e-mails held back by the limit (plane/liviere/alerts/email_limit.py)
DIGEST_TEXTS = {
    "en": {
        "heading": "Alerts held back by the e-mail limit",
        "intro": "These alerts went past the limit of alert e-mails of the project, so they are sent together. "
        "They are still open.",
        "more": "and {more} more",
        "open_page": "Open the alerts of the project",
        "times_in": "Times in",
    },
    "pl": {
        "heading": "Alerty wstrzymane przez limit e-maili",
        "intro": "Te alerty przekroczyły limit e-maili alertowych projektu, więc przychodzą razem. Nadal są otwarte.",
        "more": "i {more} więcej",
        "open_page": "Otwórz alerty projektu",
        "times_in": "Czas w strefie",
    },
}


def language(value):
    return "pl" if is_polish(value) else "en"


def level_name(level, lang):
    return LEVEL_NAMES[lang][level]


def push_title(identifier, level, title, lang):
    return f"{identifier} · {level_name(level, lang).upper()}: {title}"


def email_subject(identifier, level, title):
    return f"[{level.upper()}] {identifier}: {title}"


def digest_subject(identifier, count, lang):
    """The prefix stays English in both languages, for mail filters, like the level prefix of alert e-mails."""
    noun = ("alert" if count == 1 else "alerts") if lang == "en" else _polish_alerts(count)
    return f"[DIGEST] {identifier}: {count} {noun}"


def _polish_alerts(count):
    if count == 1:
        return "alert"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "alerty"
    return "alertów"
