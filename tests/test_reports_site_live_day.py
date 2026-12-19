"""Ao vivo (Supervisão): today's totals — people's visits, interest signals and confirmed results."""
from datetime import datetime, timezone

from aicentralv2.cadu_connect.reports_site_live import count_day, day_start


def test_day_starts_at_midnight_in_sao_paulo():
    assert day_start(datetime(2026, 12, 18, 2, 30, tzinfo=timezone.utc)) == datetime(2026, 12, 17, 3, 0, tzinfo=timezone.utc)
    assert day_start(datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)) == datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)


def test_counts_people_signals_and_confirmed_once_per_visit():
    sessions = [{'session_id': 'a'}, {'session_id': 'b'}, {'session_id': 'c'}, {'session_id': 'd'},
                {'session_id': 'bot', 'bot': True}, {'session_id': 'adm', 'internal': True}]
    actions = [
        {'session_id': 'a', 'event_kind': 'whatsapp_click'},
        {'session_id': 'a', 'event_kind': 'form_submit'},          # interest and confirmed in one visit
        {'session_id': 'b', 'event_kind': 'contact_click'},
        {'session_id': 'b', 'event_kind': 'whatsapp_click'},       # still one visit with a signal
        {'session_id': 'c', 'event_kind': 'conversion'},
        {'session_id': 'd', 'event_kind': 'outbound_click', 'link_host': 'facebook.com'},  # not a goal exit
        {'session_id': 'bot', 'event_kind': 'conversion'},          # robots never count
        {'session_id': 'adm', 'event_kind': 'form_submit'},
    ]
    assert count_day(sessions, actions, 'site.com.br') == {'sessions': 4, 'signals': 2, 'confirmed': 2}


def test_empty_day():
    assert count_day([], [], 'site.com.br') == {'sessions': 0, 'signals': 0, 'confirmed': 0}
