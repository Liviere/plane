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


def language(value):
    return "pl" if is_polish(value) else "en"


def level_name(level, lang):
    return LEVEL_NAMES[lang][level]


def push_title(identifier, level, title, lang):
    return f"{identifier} · {level_name(level, lang).upper()}: {title}"


def email_subject(identifier, level, title):
    return f"[{level.upper()}] {identifier}: {title}"
