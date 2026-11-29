# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Liviere/plane fork: the local days a log entry touches (plane/liviere/activity/missing.py, entry_days).

from datetime import date, datetime, timezone as dt_timezone
from zoneinfo import ZoneInfo

from plane.liviere.activity.missing import entry_days

WARSAW = ZoneInfo("Europe/Warsaw")


def at(day, clock):
    hour, minute = map(int, clock.split(":"))
    return datetime(*day, hour, minute, tzinfo=WARSAW).astimezone(dt_timezone.utc)


def local(days):
    return {
        day: (first.astimezone(WARSAW).strftime("%d %H:%M"), last.astimezone(WARSAW).strftime("%d %H:%M"))
        for day, (first, last) in days.items()
    }


def test_one_day():
    days = entry_days(at((2026, 11, 16), "09:00"), at((2026, 11, 16), "10:30"), WARSAW)
    assert local(days) == {date(2026, 11, 16): ("16 09:00", "16 10:30")}


def test_over_midnight_both_days():
    days = entry_days(at((2026, 11, 16), "23:30"), at((2026, 11, 17), "00:30"), WARSAW)
    assert local(days) == {
        date(2026, 11, 16): ("16 23:30", "17 00:00"),
        date(2026, 11, 17): ("17 00:00", "17 00:30"),
    }


def test_ending_at_midnight_does_not_touch_the_next_day():
    days = entry_days(at((2026, 11, 16), "22:00"), at((2026, 11, 17), "00:00"), WARSAW)
    assert list(days) == [date(2026, 11, 16)]


def test_skipped_parts_are_cut_first():
    skipped = [(at((2026, 11, 16), "22:00"), at((2026, 11, 17), "06:00"))]
    # 21:30-22:30: only the half hour before the period
    days = entry_days(at((2026, 11, 16), "21:30"), at((2026, 11, 16), "22:30"), WARSAW, skipped)
    assert local(days) == {date(2026, 11, 16): ("16 21:30", "16 22:00")}
    # 23:00-07:00 over midnight: only the hour after the period, on the second day
    days = entry_days(at((2026, 11, 16), "23:00"), at((2026, 11, 17), "07:00"), WARSAW, skipped)
    assert local(days) == {date(2026, 11, 17): ("17 06:00", "17 07:00")}
    # Wholly inside: no day
    assert entry_days(at((2026, 11, 17), "01:00"), at((2026, 11, 17), "03:00"), WARSAW, skipped) == {}


def test_a_skipped_period_in_the_middle_keeps_one_day():
    skipped = [(at((2026, 11, 16), "12:00"), at((2026, 11, 16), "13:00"))]
    days = entry_days(at((2026, 11, 16), "11:00"), at((2026, 11, 16), "14:00"), WARSAW, skipped)
    assert local(days) == {date(2026, 11, 16): ("16 11:00", "16 14:00")}


def test_clipped_to_the_window():
    until = at((2026, 11, 17), "00:00")
    days = entry_days(at((2026, 11, 16), "23:00"), at((2026, 11, 17), "01:00"), WARSAW, until=until)
    assert local(days) == {date(2026, 11, 16): ("16 23:00", "17 00:00")}
    since = at((2026, 11, 17), "00:00")
    days = entry_days(at((2026, 11, 16), "23:00"), at((2026, 11, 17), "01:00"), WARSAW, since=since)
    assert list(days) == [date(2026, 11, 17)]


def test_the_day_clocks_go_back():
    # 2026-10-25 has 25 hours in Warsaw; an entry over its end still touches two days
    days = entry_days(at((2026, 10, 25), "23:00"), at((2026, 10, 26), "01:00"), WARSAW)
    assert list(days) == [date(2026, 10, 25), date(2026, 10, 26)]
