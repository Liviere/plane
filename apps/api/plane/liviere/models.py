# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Models of the Liviere/plane fork. They live in their own Django app (label "liviere") with its own
# migrations, so they never clash with upstream migrations in plane/db.

# Django imports
from django.conf import settings
from django.db import models

# Module imports
from plane.liviere.activity.kinds import DEFAULT_KINDS
from plane.liviere.alerts.rules import DEFAULT_FLOWS, FLOWS, INFO, KEY_HOLDING_STATUSES, LOG


def default_activity_kinds():
    return list(DEFAULT_KINDS)


class ActivityEvent(models.Model):
    """One action in a project, counted by the activity heatmap (plane/liviere/activity)."""

    SOURCE_ISSUE_ACTIVITY = "issue_activity"
    SOURCE_PAGE = "page"
    SOURCE_CYCLE = "cycle"
    SOURCE_MODULE = "module"
    SOURCE_VIEW = "view"
    # Activity log entry written by a person or an AI agent (plane/liviere/activity/logs.py)
    SOURCE_LOG = "log"

    id = models.BigAutoField(primary_key=True)
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    occurred_at = models.DateTimeField()
    kind = models.CharField(max_length=40)
    source = models.CharField(max_length=20)
    # Id of the IssueActivity row the event was copied from; makes the copy idempotent
    source_id = models.UUIDField(null=True)
    # The object acted on (no foreign keys: events outlive deleted objects)
    issue_id = models.UUIDField(null=True)
    page_id = models.UUIDField(null=True)
    object_id = models.UUIDField(null=True)
    # Log entries only: end of the time range (occurred_at is its start) and the text
    ended_at = models.DateTimeField(null=True)
    note = models.TextField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(null=True)

    class Meta:
        db_table = "liviere_activity_events"
        constraints = [
            models.UniqueConstraint(
                fields=["source", "source_id"],
                condition=models.Q(source_id__isnull=False),
                name="liviere_activity_event_unique_source",
            )
        ]
        indexes = [
            models.Index(fields=["project", "occurred_at"], name="liviere_act_project_time"),
            models.Index(fields=["project", "actor", "occurred_at"], name="liviere_act_project_actor"),
            models.Index(
                fields=["project", "ended_at"],
                condition=models.Q(ended_at__isnull=False),
                name="liviere_act_project_range",
            ),
        ]


class ProjectActivitySettings(models.Model):
    """Per-project switch of the "Activity" feature and the actions it counts."""

    project = models.OneToOneField("db.Project", on_delete=models.CASCADE, related_name="+", primary_key=True)
    enabled = models.BooleanField(default=False)
    kinds = models.JSONField(default=default_activity_kinds)
    # Time report (plane/liviere/activity/report.py): actions closer than the gap join a series, which lasts
    # from its first action to its last one plus the padding
    series_gap_minutes = models.PositiveSmallIntegerField(default=15)
    series_padding_minutes = models.PositiveSmallIntegerField(default=5)
    # Remind about past days with activity but without a day summary (plane/liviere/activity/missing.py)
    remind_missing_summaries = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        db_table = "liviere_project_activity_settings"


class ActivityDaySummary(models.Model):
    """
    What happened in a project on one day, in a few sentences by a person or an AI agent
    (plane/liviere/activity/summaries.py). One per project, day and author; shown on the Activity page and
    in the time report. Not an activity event: writing it adds no time.
    """

    id = models.BigAutoField(primary_key=True)
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    # Local date in the project time zone
    day = models.DateField()
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "liviere_activity_day_summaries"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "day", "author"],
                condition=models.Q(author__isnull=False),
                name="liviere_day_summary_unique_author",
            )
        ]
        indexes = [models.Index(fields=["project", "day"], name="liviere_day_summary_day")]


class ActivitySkipPeriod(models.Model):
    """
    A period the time report of a project leaves out, e.g. a night of automated tests
    (plane/liviere/activity/skips.py). The Activity grid only marks it; its numbers do not change.
    """

    id = models.BigAutoField(primary_key=True)
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    description = models.CharField(max_length=500, blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "liviere_activity_skip_periods"
        indexes = [models.Index(fields=["project", "starts_at"], name="liviere_skip_project_start")]


class ActivitySummaryDismissal(models.Model):
    """
    A past day of a project marked as not needing a day summary, so it is no longer reported as missing
    (plane/liviere/activity/missing.py). Set and removed in the app only. One per project and local day.
    """

    id = models.BigAutoField(primary_key=True)
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    # Local date in the project time zone
    day = models.DateField()
    dismissed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "liviere_activity_summary_dismissals"
        constraints = [models.UniqueConstraint(fields=["project", "day"], name="liviere_summary_dismissal_day")]


class WorkItemOpen(models.Model):
    """A person opened a work item (peek or full page) for the first time; see plane/liviere/unread."""

    id = models.BigAutoField(primary_key=True)
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    opened_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "liviere_work_item_opens"
        constraints = [
            models.UniqueConstraint(fields=["user", "issue"], name="liviere_work_item_open_unique"),
        ]
        indexes = [
            models.Index(fields=["user", "project"], name="liviere_open_user_project"),
        ]


class UnreadWorkspaceCutoff(models.Model):
    """Work items created up to `since` are read for everybody (set to the deployment time by a migration)."""

    workspace = models.OneToOneField("db.Workspace", on_delete=models.CASCADE, related_name="+", primary_key=True)
    since = models.DateTimeField()

    class Meta:
        db_table = "liviere_unread_workspace_cutoffs"


class UnreadProjectCutoff(models.Model):
    """Work items of a project created up to `since` are read for one person ("Mark all as read")."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    since = models.DateTimeField()

    class Meta:
        db_table = "liviere_unread_project_cutoffs"
        constraints = [
            models.UniqueConstraint(fields=["user", "project"], name="liviere_unread_project_cutoff_unique"),
        ]


class UnreadMembershipState(models.Model):
    """Last seen state of a project membership, kept by plane.liviere.tasks.sync_unread_memberships.

    Plane re-activates an old ProjectMember row (bulk_update, no signal, old created_at) when a person is added to
    a project again; the task notices the change and moves the person's cutoff of the project, so the time they
    were away does not show up as "New"."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    is_active = models.BooleanField()
    # Last time the membership was seen in this state (moved forward only while it is inactive)
    checked_at = models.DateTimeField()

    class Meta:
        db_table = "liviere_unread_membership_states"
        constraints = [
            models.UniqueConstraint(fields=["user", "project"], name="liviere_unread_membership_unique"),
        ]


class PushSubscription(models.Model):
    """Web push subscription of one browser (plane/liviere/push); removed when the push service answers 404/410."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    endpoint = models.TextField(unique=True)
    p256dh = models.CharField(max_length=128)
    auth = models.CharField(max_length=64)
    user_agent = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    last_success_at = models.DateTimeField(null=True)
    failure_count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "liviere_push_subscriptions"
        indexes = [models.Index(fields=["user"], name="liviere_push_sub_user")]


class PushProject(models.Model):
    """A project the person wants push notifications about (for all their browsers)."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="+")

    class Meta:
        db_table = "liviere_push_projects"
        constraints = [
            models.UniqueConstraint(fields=["user", "project"], name="liviere_push_project_unique"),
        ]
        indexes = [models.Index(fields=["project"], name="liviere_push_project_project")]


# Decision register (plane/liviere/decisions): one decision is one rule of a project, with a state and a history.


class DecisionSettings(models.Model):
    """Per-project switch of the "Decisions" feature and the counter of decision numbers.

    The row is created when the feature is enabled, so the counter exists before the first decision: every write
    locks it (select_for_update) and takes the next number, which is never handed out again."""

    project = models.OneToOneField("db.Project", on_delete=models.CASCADE, related_name="+", primary_key=True)
    enabled = models.BooleanField(default=False)
    last_number = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        db_table = "liviere_decision_settings"


class DecisionArea(models.Model):
    """An area of a project's decisions (parent empty) or a mechanism of an area (parent set); two levels only."""

    id = models.BigAutoField(primary_key=True)
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    parent = models.ForeignKey("self", on_delete=models.CASCADE, null=True, related_name="mechanisms")
    key = models.CharField(max_length=40)
    name = models.CharField(max_length=100)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "liviere_decision_areas"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "key"],
                condition=models.Q(parent__isnull=True),
                name="liviere_decision_area_unique_key",
            ),
            models.UniqueConstraint(
                fields=["parent", "key"],
                condition=models.Q(parent__isnull=False),
                name="liviere_decision_mechanism_unique_key",
            ),
        ]


class Decision(models.Model):
    """One decision of a project (plane/liviere/decisions/rules.py has the states and the operations)."""

    id = models.BigAutoField(primary_key=True)
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    # Next number of the project (DecisionSettings.last_number), shown as "<project identifier>-D<number>"
    number = models.PositiveIntegerField()
    title = models.CharField(max_length=500)
    rationale = models.TextField(null=True)
    rejected = models.TextField(null=True)
    note = models.TextField(null=True)
    # RESTRICT, not PROTECT: an area with decisions cannot be deleted on its own, but a project (or workspace)
    # deleted for good takes its areas and decisions with it (plane/bgtasks/deletion_task.py, hard_delete)
    area = models.ForeignKey(DecisionArea, on_delete=models.RESTRICT, related_name="+")
    mechanism = models.ForeignKey(DecisionArea, on_delete=models.RESTRICT, null=True, related_name="+")
    area2 = models.ForeignKey(DecisionArea, on_delete=models.RESTRICT, null=True, related_name="+")
    kind = models.CharField(max_length=20)
    status = models.CharField(max_length=20)
    decided_by = models.CharField(max_length=20)
    confirmed = models.BooleanField(default=False)
    decided_on = models.DateField(null=True)
    review_on = models.DateField(null=True)
    review_condition = models.CharField(max_length=500, null=True)
    sources = models.JSONField(default=list)
    # A decision split into several rules has several successors
    supersedes = models.ForeignKey("self", on_delete=models.RESTRICT, null=True, related_name="successors")
    # "Waiting for rollout": a change the project coordinator still has to carry into rules and code
    pending_rollout = models.BooleanField(default=False)
    rollout_reason = models.CharField(max_length=20, null=True)
    rollout_at = models.DateTimeField(null=True)
    rollout_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    rollout_channel = models.CharField(max_length=10, null=True)
    # Imported with an unknown author or date, or with estimated values ("estimated" lists the fields)
    needs_review = models.BooleanField(default=False)
    estimated = models.JSONField(default=list)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "liviere_decisions"
        constraints = [
            models.UniqueConstraint(fields=["project", "number"], name="liviere_decision_unique_number"),
        ]
        indexes = [
            models.Index(fields=["project", "status"], name="liviere_decision_status"),
            models.Index(fields=["project", "area"], name="liviere_decision_area"),
            models.Index(fields=["project", "area2"], name="liviere_decision_area2"),
            models.Index(
                fields=["project"],
                condition=models.Q(pending_rollout=True),
                name="liviere_decision_rollout",
            ),
        ]


class DecisionIssue(models.Model):
    """A work item of the workspace a decision points to (any project, archived work items too)."""

    id = models.BigAutoField(primary_key=True)
    decision = models.ForeignKey(Decision, on_delete=models.CASCADE, related_name="issue_links")
    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="+")

    class Meta:
        db_table = "liviere_decision_issues"
        constraints = [
            models.UniqueConstraint(fields=["decision", "issue"], name="liviere_decision_issue_unique"),
        ]


class DecisionRelation(models.Model):
    """Two related decisions of a project, symmetric: `low` has the smaller number."""

    id = models.BigAutoField(primary_key=True)
    low = models.ForeignKey(Decision, on_delete=models.CASCADE, related_name="+")
    high = models.ForeignKey(Decision, on_delete=models.CASCADE, related_name="+")

    class Meta:
        db_table = "liviere_decision_relations"
        constraints = [
            models.UniqueConstraint(fields=["low", "high"], name="liviere_decision_relation_unique"),
        ]
        indexes = [models.Index(fields=["high"], name="liviere_decision_relation_high")]


class DecisionEvent(models.Model):
    """One change of a decision: who, when, through which channel (app session or API key) and what changed."""

    id = models.BigAutoField(primary_key=True)
    decision = models.ForeignKey(Decision, on_delete=models.CASCADE, related_name="events")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    channel = models.CharField(max_length=10)
    kind = models.CharField(max_length=30)
    # {field: [old value, new value]}
    changes = models.JSONField(default=dict)
    note = models.TextField(null=True)
    occurred_at = models.DateTimeField()

    class Meta:
        db_table = "liviere_decision_events"
        indexes = [models.Index(fields=["decision", "occurred_at"], name="liviere_decision_event_time")]


# Alerts (plane/liviere/alerts): messages of scripts and agents to the people of a project, with push and e-mail
# notifications that get louder with the level. The states and levels are defined in plane/liviere/alerts/rules.py.


class AlertSettings(models.Model):
    """Per-project switch of the "Alerts" feature, the addresses alert e-mails may go to and how often an
    unacknowledged critical alert notifies again. Changed only by project admins in the browser."""

    project = models.OneToOneField("db.Project", on_delete=models.CASCADE, related_name="+", primary_key=True)
    enabled = models.BooleanField(default=False)
    # Lower-case addresses, distinct; an alert may choose a subset (Alert.email_to), never another address
    email_recipients = models.JSONField(default=list)
    critical_repeat_minutes = models.PositiveSmallIntegerField(default=60)
    # The flows of new log and info alerts (rules.FLOWS); warning and critical always have the full flow
    log_flow = models.CharField(max_length=12, default=DEFAULT_FLOWS[LOG])
    info_flow = models.CharField(max_length=12, default=DEFAULT_FLOWS[INFO])
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        db_table = "liviere_alert_settings"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(log_flow__in=list(FLOWS)), name="liviere_alert_settings_log_flow"
            ),
            models.CheckConstraint(
                condition=models.Q(info_flow__in=list(FLOWS)), name="liviere_alert_settings_info_flow"
            ),
        ]


class Alert(models.Model):
    """One alert of a project. A report with the `key` of an alert that is still open or acknowledged bumps it
    (occurrences, last_seen_at) instead of creating a new one.

    Notifications: `next_notify_at` is the moment the next notification is due (NULL: none). A notification is
    sent only after its alert was reserved by a conditional UPDATE of this column (plane/liviere/alerts/delivery.py),
    so overlapping runs never notify twice."""

    id = models.BigAutoField(primary_key=True)
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    level = models.CharField(max_length=10)
    status = models.CharField(max_length=15)
    # The flow chosen when the alert was created (rules.FLOWS; escalation recomputes it): which buttons it has and
    # whether "Acknowledge" closes it. No default: every writer sets it.
    flow = models.CharField(max_length=12)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True, default="")
    source = models.CharField(max_length=100, null=True)
    key = models.CharField(max_length=200, null=True)
    occurrences = models.PositiveIntegerField(default=1)
    first_seen_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    # NULL: every address of the project's settings; a list: those of them still in the settings when sending
    email_to = models.JSONField(null=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    acknowledged_at = models.DateTimeField(null=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    resolved_at = models.DateTimeField(null=True)
    notify_count = models.PositiveIntegerField(default=0)
    last_notified_at = models.DateTimeField(null=True)
    next_notify_at = models.DateTimeField(null=True)
    # The API key that reported (or escalated) it, NULL from the browser: its budget of e-mails (alerts/email_limit.py)
    api_token_id = models.UUIDField(null=True)
    # Set while its e-mail waits for the digest because the e-mail limit was reached
    email_deferred_at = models.DateTimeField(null=True)

    class Meta:
        db_table = "liviere_alerts"
        indexes = [
            models.Index(fields=["project", "-last_seen_at"], name="liviere_alert_project_seen"),
            models.Index(fields=["project", "status"], name="liviere_alert_project_status"),
            models.Index(
                fields=["next_notify_at"],
                name="liviere_alert_due",
                condition=models.Q(next_notify_at__isnull=False),
            ),
            models.Index(
                fields=["project", "email_deferred_at"],
                name="liviere_alert_email_deferred",
                condition=models.Q(email_deferred_at__isnull=False),
            ),
        ]
        constraints = [
            # One alert per key among those holding it (rules.KEY_HOLDING_STATUSES)
            models.UniqueConstraint(
                fields=["project", "key"],
                name="liviere_alert_holding_key",
                condition=models.Q(key__isnull=False, status__in=list(KEY_HOLDING_STATUSES)),
            ),
            models.CheckConstraint(condition=models.Q(flow__in=list(FLOWS)), name="liviere_alert_flow_known"),
        ]


class AlertEmailSend(models.Model):
    """One alert e-mail sent (to all its addresses) or one digest, for the rolling window of the e-mail limit
    (plane/liviere/alerts/email_limit.py). Rows older than the window are removed by the periodic task."""

    ALERT = "alert"
    DIGEST = "digest"

    id = models.BigAutoField(primary_key=True)
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    # The budget: the API key of the alerts, NULL for alerts from the browser
    api_token_id = models.UUIDField(null=True)
    alert = models.ForeignKey(Alert, on_delete=models.SET_NULL, null=True, related_name="+")
    kind = models.CharField(max_length=10)
    sent_at = models.DateTimeField()

    class Meta:
        db_table = "liviere_alert_email_sends"
        indexes = [models.Index(fields=["project", "sent_at"], name="liviere_alert_send_window")]


class AlertPushOptOut(models.Model):
    """A person who turned off push notifications about the alerts of one project (Profile → Notifications).
    Push about alerts is on by default for every admin and member of a project with a subscribed browser."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="+")
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "liviere_alert_push_opt_outs"
        constraints = [models.UniqueConstraint(fields=["user", "project"], name="liviere_alert_push_opt_out")]


# API key scopes (plane/liviere/api_scopes): what an API key may do beyond its account's roles. A key without a row
# here is a full key, exactly as upstream.


class ApiTokenScope(models.Model):
    """The scope of one API key (`read_only` or `alerts`) and, when `pinned`, the only projects it may reach.

    The row lives and dies with the key only: it is the key's primary key with CASCADE (a hard delete of the key; a
    soft-deleted key no longer authenticates anyway). The workspace and the projects are plain UUIDs, not foreign
    keys, on purpose: deleting a project or a workspace must never delete this row, because a key without a row is a
    full key. A project that no longer exists stays in the list and leads nowhere; an empty list means "nothing"."""

    READ_ONLY = "read_only"
    ALERTS = "alerts"
    SCOPES = (READ_ONLY, ALERTS)

    api_token = models.OneToOneField("db.APIToken", on_delete=models.CASCADE, primary_key=True, related_name="+")
    scope = models.CharField(max_length=20)
    pinned = models.BooleanField(default=False)
    workspace_id = models.UUIDField(null=True)
    # UUID strings of the pinned projects (all in `workspace_id`)
    project_ids = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "liviere_api_token_scopes"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(scope__in=["read_only", "alerts"]), name="liviere_api_token_scope_known"
            ),
            # The alerts scope is always pinned to projects
            models.CheckConstraint(
                condition=~models.Q(scope="alerts") | models.Q(pinned=True),
                name="liviere_api_token_scope_alerts_pinned",
            ),
            models.CheckConstraint(
                condition=models.Q(pinned=False) | models.Q(workspace_id__isnull=False),
                name="liviere_api_token_scope_pinned_workspace",
            ),
        ]
