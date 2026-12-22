"""What Google and Meta report for a site: a zero only when the platform reported zero, otherwise the reason."""
from datetime import date, datetime, timezone

from aicentralv2.cadu_connect import reports_platform_conversions as module
from aicentralv2.cadu_connect.reports_campaign_sites import build_links
from aicentralv2.cadu_connect.reports_platform_conversions import platform_reading

START, END = date(2026, 1, 1), date(2026, 1, 3)


def _row(day, conversions, clicks=10, campaign=1, platform='google_ads'):
    return {'platform': platform, 'campaign_id': campaign, 'campaign': f'Campanha {campaign}', 'day': day, 'conversions': conversions,
            'clicks': clicks, 'read_at': datetime(2026, 1, 4, tzinfo=timezone.utc)}


def test_reported_days_are_added_and_a_day_without_data_is_not_zero():
    found = platform_reading([_row(START, 2), _row(START, 1.5, campaign=2), _row(END, 0), _row(date(2025, 12, 31), 9)], START, END, True, 'script')
    assert found['status'] == 'reported' and found['conversions'] == 3.5 and found['clicks'] == 30
    assert [item['conversions'] for item in found['daily']] == [3.5, None, 0]
    assert [item['campaign'] for item in found['campaigns']] == ['Campanha 1', 'Campanha 2']


def test_old_numbers_are_stale_and_say_what_they_were():
    found = platform_reading([_row(date(2025, 11, 2), 3, 594)], START, END, True, 'script')
    assert found['status'] == 'stale' and found['last_day'] == '2025-11-02' and 'conversions' not in found
    assert found['before'] == {'start': '2025-11-02', 'end': '2025-11-02', 'conversions': 3, 'clicks': 594}


def test_a_period_before_the_first_numbers_says_when_they_start():
    found = platform_reading([_row(date(2026, 2, 1), 3), _row(date(2026, 2, 5), 1)], START, END, True, 'script')
    assert found['status'] == 'later' and found['first_day'] == '2026-02-01' and 'conversions' not in found
    mixed = platform_reading([_row(date(2025, 11, 2), 3), _row(date(2026, 2, 1), 8)], START, END, True, 'script')
    assert mixed['status'] == 'stale' and mixed['last_day'] == '2025-11-02' and mixed['before']['conversions'] == 3


def test_file_totals_are_one_line_per_period_with_every_campaign():
    ranges = [{'campaign_id': n, 'period_start': date(2025, 11, 1), 'period_end': date(2025, 11, 30), 'conversions': 10} for n in range(8)]
    ranges.append({'campaign_id': 1, 'period_start': date(2025, 10, 1), 'period_end': date(2025, 10, 31), 'conversions': 4})
    files = platform_reading([], START, END, True, ranges=ranges)['files']
    assert files == [{'start': '2025-11-01', 'end': '2025-11-30', 'conversions': 80}, {'start': '2025-10-01', 'end': '2025-10-31', 'conversions': 4}]


def test_nothing_received_is_told_apart_from_nothing_connected():
    assert platform_reading([], START, END, True)['status'] == 'empty'
    assert platform_reading([], START, END, False)['status'] == 'missing'


def test_only_the_sites_campaigns_count_and_script_and_file_are_never_added(monkeypatch):
    site = {'id': 's1', 'customer_id': 1, 'allowed_host': 'example.com'}
    other = {'id': 's2', 'customer_id': 2, 'allowed_host': 'outro.com'}
    accounts = [{'id': 1, 'customer_id': 1}, {'id': 2, 'customer_id': 2}]
    campaigns = [{'id': 1, 'customer_id': 1, 'account_id': 1, 'external_id': 'a'}, {'id': 2, 'customer_id': 2, 'account_id': 2, 'external_id': 'b'}]
    monkeypatch.setattr(module, 'load_links', lambda client: build_links([site, other], accounts, campaigns))
    asked = []

    def rows(sql, params=()):
        if 'to_regclass' in sql:
            return [{'daily': True, 'ranges': False}]
        if 'DISTINCT platform' in sql:
            asked.append(params[1])
            return [{'platform': 'google_ads'}]
        asked.append(params['campaigns'])
        return [_row(START, 2 if 'campaign_daily_metrics' in sql else 50)]

    monkeypatch.setattr(module, '_rows', rows)
    google, meta = module.platform_conversions(174, 's1', START, END)
    assert asked == [[1], [1], [1]]
    assert (google['source'], google['conversions']) == ('script', 2) and meta['status'] == 'missing'


def test_a_file_from_before_the_period_wins_over_a_script_that_starts_after_it(monkeypatch):
    site = {'id': 's1', 'customer_id': 1, 'allowed_host': 'example.com'}
    campaigns = [{'id': 1, 'customer_id': 1, 'account_id': 1, 'external_id': 'a'}]
    monkeypatch.setattr(module, 'load_links', lambda client: build_links([site], [{'id': 1, 'customer_id': 1}], campaigns))

    def rows(sql, params=()):
        if 'to_regclass' in sql:
            return [{'daily': True, 'ranges': False}]
        if 'DISTINCT platform' in sql:
            return [{'platform': 'google_ads'}]
        return [_row(date(2026, 2, 1), 2) if 'campaign_daily_metrics' in sql else _row(date(2025, 11, 2), 50)]

    monkeypatch.setattr(module, '_rows', rows)
    google = module.platform_conversions(174, 's1', START, END)[0]
    assert (google['source'], google['status'], google['before']['conversions']) == ('import', 'stale', 50)
