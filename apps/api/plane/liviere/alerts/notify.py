# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Channels of alert notifications: web push and e-mail. Called for an alert already reserved by delivery.py.

Push: every active admin and member of the project (not guests) with a subscribed browser, minus those who turned
alerts of the project off in their profile (AlertPushOptOut). The choice of projects for pushes about new work
items (PushProject) plays no part, and the author of the alert is not left out. One tag per alert; a critical
alert sets `renotify` (a repeat replacing the notification rings again) and `requireInteraction` (it stays until
clicked). Sending reuses deliver()/send_to() of plane/liviere/push/notify.py unchanged.

E-mail (warning and critical): the instance's SMTP configuration, as the password reset
(plane/bgtasks/forgot_password_task.py); without an SMTP host nothing is sent. One message per address – the
addresses of the project's settings, or the alert's subset of them still in the settings – so no address sees the
others and each gets its language (Polish when the address belongs to a Plane account with a Polish profile).
An SMTP error is logged by its type only (its text could quote the alert) and never stops push or other addresses.

E-mail is limited (plane/liviere/alerts/email_limit.py): send_email asks `claim` just before connecting, and an
e-mail over the limit waits for the digest (send_digest), one message per address listing the alerts meant for it.
"""

import logging
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db.models.functions import Lower
from django.template.loader import render_to_string

from plane.app.permissions import ROLE
from plane.db.models import Profile, ProjectMember, User
from plane.license.utils.instance_value import get_email_configuration
from plane.liviere.alerts import messages
from plane.liviere.alerts.email_limit import DIGEST_MAX_ITEMS
from plane.liviere.alerts.rules import CRITICAL, EMAIL_LEVELS
from plane.liviere.alerts.serialize import alert_path
from plane.liviere.models import AlertPushOptOut, AlertSettings, PushSubscription
from plane.liviere.push.config import vapid_config
from plane.liviere.push.notify import language_of, send_to

logger = logging.getLogger("plane.worker")


# Push


def push_recipients(project_id):
    opted_out = AlertPushOptOut.objects.filter(project_id=project_id).values("user_id")
    subscribed = PushSubscription.objects.values("user_id")
    rows = (
        ProjectMember.objects.filter(
            project_id=project_id,
            is_active=True,
            role__in=[ROLE.ADMIN.value, ROLE.MEMBER.value],
            member__is_active=True,
            member_id__in=subscribed,
        )
        .exclude(member_id__in=opted_out)
        .select_related("member")
    )
    return [row.member for row in rows]


def push_message(alert, lang):
    message = {
        "title": messages.push_title(alert.project.identifier, alert.level, alert.title, lang),
        # webpush.payload_bytes cuts it to 500 characters
        "body": alert.body.strip() or (alert.source or ""),
        "tag": f"liviere-alert-{alert.id}",
        "url": alert_path(alert.project.workspace.slug, alert.project_id, alert.id),
        "kind": "alert",
    }
    if alert.level == CRITICAL:
        message.update(renotify=True, requireInteraction=True)
    return message


def send_push(alert):
    """Returns the number of messages accepted by push services (0 without VAPID keys)."""
    config = vapid_config()
    if config is None:
        return 0
    return sum(
        send_to(user, lambda user: push_message(alert, messages.language(language_of(user.id))), config)
        for user in push_recipients(alert.project_id)
    )


# E-mail


def email_addresses(alert):
    """The alert's addresses that are still in the project's settings (never another one)."""
    obj = AlertSettings.objects.filter(project_id=alert.project_id).first()
    allowed = list(obj.email_recipients) if obj else []
    if alert.email_to is None:
        return allowed
    return [address for address in alert.email_to if address in allowed]


def languages_of(addresses):
    """{address: "pl"|"en"}: Polish for addresses of Plane accounts with a Polish profile."""
    users = dict(
        User.objects.annotate(address=Lower("email")).filter(address__in=addresses).values_list("address", "id")
    )
    profile_languages = dict(Profile.objects.filter(user_id__in=users.values()).values_list("user_id", "language"))
    return {address: messages.language(profile_languages.get(users.get(address))) for address in addresses}


def base_url():
    return (getattr(settings, "WEB_URL", None) or getattr(settings, "APP_BASE_URL", None) or "").rstrip("/")


def email_context(alert, lang):
    project = alert.project
    tz_name = project.timezone or "UTC"
    seen = alert.last_seen_at.astimezone(ZoneInfo(tz_name))
    root = base_url()
    return {
        "texts": messages.TEXTS[lang],
        "lang": lang,
        "level": alert.level,
        "level_name": messages.level_name(alert.level, lang),
        "colour": messages.LEVEL_COLOURS[alert.level],
        "title": alert.title,
        "body": alert.body,
        "source": alert.source,
        "project_name": project.name,
        "project_identifier": project.identifier,
        "time": f"{seen:%Y-%m-%d %H:%M} ({tz_name})",
        "occurrences": alert.occurrences,
        # notify_count counts this notification: 1 is the first one, 2 the first reminder
        "reminder": alert.notify_count - 1 if alert.notify_count > 1 else None,
        "link": f"{root}{alert_path(project.workspace.slug, alert.project_id, alert.id)}" if root else None,
    }


def email_message(alert, address, lang, sender, connection):
    context = email_context(alert, lang)
    message = EmailMultiAlternatives(
        subject=messages.email_subject(alert.project.identifier, alert.level, alert.title),
        body=render_to_string("liviere/alerts/alert.txt", context),
        from_email=sender,
        to=[address],
        connection=connection,
    )
    message.attach_alternative(render_to_string("liviere/alerts/alert.html", context), "text/html")
    return message


def _log_email_failure(e):
    logger.warning("liviere alerts: e-mail failed: %s", type(e).__name__)


def _deliver(config, addresses, build):
    """Sends `build(address, lang, sender, connection)` to every address over one SMTP connection; returns the number
    of messages sent."""
    host, user, password, port, use_tls, use_ssl, sender = config
    try:
        connection = get_connection(
            host=host,
            port=int(port),
            username=user,
            password=password,
            use_tls=use_tls == "1",
            use_ssl=use_ssl == "1",
        )
        connection.open()
    except Exception as e:
        _log_email_failure(e)
        return 0
    languages = languages_of(addresses)
    sent = 0
    try:
        for address in addresses:
            try:
                sent += build(address, languages[address], sender, connection).send()
            except Exception as e:
                _log_email_failure(e)
    finally:
        try:
            connection.close()
        except Exception as e:
            _log_email_failure(e)
    return sent


def send_email(alert, claim=None):
    """Returns the number of messages sent (0 for info and log, without addresses or without an SMTP host, and when
    `claim()` – the e-mail limit – says the e-mail has to wait)."""
    if alert.level not in EMAIL_LEVELS:
        return 0
    addresses = email_addresses(alert)
    if not addresses:
        return 0
    config = get_email_configuration()
    if not config[0]:
        return 0
    if claim is not None and not claim():
        return 0
    return _deliver(config, addresses, lambda *args: email_message(alert, *args))


# Digest of the e-mails held back by the limit


def digest_context(project, alerts, lang):
    tz_name = project.timezone or "UTC"
    zone = ZoneInfo(tz_name)
    root = base_url()
    shown = alerts[:DIGEST_MAX_ITEMS]
    return {
        "texts": messages.TEXTS[lang],
        "digest": messages.DIGEST_TEXTS[lang],
        "lang": lang,
        "project_name": project.name,
        "project_identifier": project.identifier,
        "count": len(alerts),
        "items": [
            {
                "level_name": messages.level_name(alert.level, lang),
                "colour": messages.LEVEL_COLOURS[alert.level],
                "title": alert.title,
                "time": f"{alert.last_seen_at.astimezone(zone):%Y-%m-%d %H:%M}",
                "link": f"{root}{alert_path(project.workspace.slug, project.id, alert.id)}" if root else None,
            }
            for alert in shown
        ],
        "more_text": messages.DIGEST_TEXTS[lang]["more"].format(more=len(alerts) - len(shown))
        if len(alerts) > len(shown)
        else None,
        "time_zone": tz_name,
        "page": f"{root}/{project.workspace.slug}/projects/{project.id}/alerts/" if root else None,
    }


def digest_message(project, alerts, address, lang, sender, connection):
    context = digest_context(project, alerts, lang)
    message = EmailMultiAlternatives(
        subject=messages.digest_subject(project.identifier, len(alerts), lang),
        body=render_to_string("liviere/alerts/digest.txt", context),
        from_email=sender,
        to=[address],
        connection=connection,
    )
    message.attach_alternative(render_to_string("liviere/alerts/digest.html", context), "text/html")
    return message


def send_digest(alerts):
    """One message per address with the alerts meant for it (their `email_to` still in the settings), newest last.
    Returns the number of messages sent."""
    config = get_email_configuration()
    if not alerts or not config[0]:
        return 0
    project = alerts[0].project
    per_address = {}
    for alert in alerts:
        if alert.level not in EMAIL_LEVELS:
            continue
        for address in email_addresses(alert):
            per_address.setdefault(address, []).append(alert)
    if not per_address:
        return 0
    return _deliver(
        config,
        list(per_address),
        lambda address, *args: digest_message(project, per_address[address], address, *args),
    )
