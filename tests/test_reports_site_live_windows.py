"""Ao vivo windows: minutes, the last day, yesterday (São Paulo calendar day), week and month."""
from datetime import datetime, timedelta, timezone

import pytest

from aicentralv2.cadu_connect.reports_site_live import LONG_WINDOWS, window_bounds


NOW = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)   # 12:00 in São Paulo


def test_minute_window_reaches_a_little_past_now():
    start, end, label, minutes = window_bounds('60', NOW)
    assert (start, minutes, label) == (NOW - timedelta(minutes=60), 60, '60 min')
    assert end > NOW


def test_yesterday_is_the_whole_previous_day_in_sao_paulo():
    start, end, label, minutes = window_bounds('yesterday', NOW)
    assert label == 'Ontem' and minutes == 1440
    assert start == datetime(2026, 12, 17, 3, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize('key,days', [('1d', 1), ('7d', 7), ('30d', 30)])
def test_long_windows_end_now(key, days):
    start, end, _, minutes = window_bounds(key, NOW)
    assert (start, end, minutes) == (NOW - timedelta(days=days), NOW, days * 1440)
    assert key in LONG_WINDOWS


def test_unknown_window_is_refused():
    with pytest.raises((KeyError, ValueError)):
        window_bounds('2h', NOW)


def test_six_hours_and_today():
    start, end, label, minutes = window_bounds('6h', NOW)
    assert (start, end, minutes) == (NOW - timedelta(hours=6), NOW, 360)
    start, end, label, minutes = window_bounds('today', NOW)
    assert (start, end, label) == (datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc), NOW, 'Hoje')
    assert minutes == 720   # 00:00 to 12:00 in São Paulo
