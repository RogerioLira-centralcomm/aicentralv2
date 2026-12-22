import math

import pytest

from aicentralv2.cadu_connect import reports_forecast_model as model

WEEK = [100, 110, 120, 130, 90, 40, 30]


def site(days=84, rate=0.1):
    visits = {'google': [WEEK[at % 7] for at in range(days)], 'meta': [WEEK[at % 7] * 2 for at in range(days)]}
    return visits, {key: [value * rate for value in series] for key, series in visits.items()}, [False] * days


def test_a_repeating_week_is_forecast_exactly():
    for method in ('last_week', 'weekday_mean', 'theta', 'combination'):
        got = model.forecast_series(WEEK * 8, 7, method)
        assert got == pytest.approx(WEEK, rel=0.08), method


def test_a_missing_day_is_skipped_not_read_as_zero():
    series = WEEK * 8
    holed = [None if at in (50, 51) else value for at, value in enumerate(series)]
    zeroed = [0 if at in (50, 51) else value for at, value in enumerate(series)]
    assert sum(model.forecast_series(holed, 7)) == pytest.approx(sum(WEEK), rel=0.03)
    assert sum(model.forecast_series(zeroed, 7)) < sum(model.forecast_series(holed, 7))


def test_an_origin_that_started_late_has_no_zeros_before_it():
    late = [0] * 60 + [10] * 14
    assert sum(model.forecast_series(late, 7)) == pytest.approx(70, rel=0.02)
    assert model.forecast_series([0] * 30, 7) == [0.0] * 7


def test_site_forecast_adds_up_and_widens_with_the_horizon():
    out = model.forecast_site(*site())
    for horizon in ('7', '14', '30'):
        entry = out['horizons'][horizon]
        for name in ('visits', 'conversions'):
            assert entry[name]['total'] == pytest.approx(sum(item[name] for item in entry['origins'].values()), abs=0.5)
            low, high = entry[name]['range80']
            assert low < entry[name]['total'] < high
            assert entry[name]['range95'][0] < low and entry[name]['range95'][1] > high
    spreads = [out['horizons'][key]['visits']['spread'] for key in ('7', '14', '30')]
    assert spreads == sorted(spreads) and spreads[0] >= 0.15


def test_replay_ignores_periods_mostly_missing_and_reports_untested_horizons():
    visits, conversions, missing = site(35)
    out = model.forecast_site(visits, conversions, missing)
    assert out['horizons']['30']['replays'] == 0 and out['horizons']['30']['visits']['error'] is None
    missing = [False] * 84
    for at in range(40, 60):
        missing[at] = True
    visits, conversions, _ = site()
    holed = {key: [None if missing[at] else value for at, value in enumerate(series)] for key, series in visits.items()}
    pairs = model.replay(holed, conversions, missing, 7, 'combination')['visits']
    assert 0 < len(pairs) < 84 - 28 - 7 and all(real > 0 for _, real in pairs)


def test_wilson_matches_the_known_interval():
    low, high = model.wilson(17, 123)
    assert (round(low * 100, 1), round(high * 100, 1)) == (8.8, 21.0)
    assert model.wilson(0, 0) is None


def test_a_small_origin_is_pulled_to_the_site_rate_and_a_large_one_is_not():
    visits = {'google': [200] * 28, 'meta': [400] * 28, 'tiny': [0] * 27 + [4]}
    conversions = {'google': [44] * 28, 'meta': [20] * 28, 'tiny': [0] * 27 + [4]}
    rates = model.origin_rates(visits, conversions)
    assert rates['google'] == pytest.approx(0.22, abs=0.002) and rates['meta'] == pytest.approx(0.05, abs=0.002)
    assert 0.1 < rates['tiny'] < 0.6      # 4 of 4 is not a 100% origin


def test_mobile_gap_needs_sample_and_never_turns_into_a_loss():
    gap = model.mobile_gap({'google': {'mobile': (4000, 800), 'desktop': (800, 200)}, 'organic': {'mobile': (450, 45), 'desktop': (350, 28)},
                            'chatgpt': {'mobile': (98, 12), 'desktop': (25, 5)}})
    assert gap['google']['gain_per_visit'] > 0 and gap['organic']['gain_per_visit'] == 0 and 'chatgpt' not in gap


def test_simulation_is_capped_by_the_gap_and_media_moves_only_its_origin():
    origins = {'google': {'visits': 1000, 'conversions': 200}, 'organic': {'visits': 100, 'conversions': 10}}
    gap = {'google': {'gain_per_visit': 0.04}}
    assert model.simulate(origins, gap) == {'visits': 1100, 'conversions': 210}
    assert model.simulate(origins, gap, closed=5)['conversions'] == model.simulate(origins, gap, closed=1)['conversions'] == 250
    assert model.simulate(origins, gap, {'google': 0}) == {'visits': 100, 'conversions': 10}
    assert model.simulate(origins, gap, effects=(2.3,))['conversions'] == pytest.approx(214.83)


def test_study_effects_keep_the_sign_the_study_found():
    assert model.study_effect('mobile_navigation')['likely'] < 0
    assert model.study_effect('social_proof') == {'low': -0.9, 'likely': 2.3, 'high': 5.5}


def test_scores():
    assert model.conversion_score(0) == 0 and model.conversion_score(10) == 80 and model.conversion_score(55) == 100
    assert model.origins_score({'a': 1}) == 0 and model.origins_score({key: 5 for key in 'abcd'}) == 100 and model.origins_score({}) is None
    assert model.mobile_score({}) is None
    assert math.isclose(model.mobile_score({'x': {'mobile_visits': 10, 'mobile_rate': .1, 'desktop_rate': .2}}), 50)


def test_the_screen_and_the_server_simulate_the_same():
    """tests/frontend/reports-forecast.test.mjs reads the same file with forecastMath.js."""
    import json
    from pathlib import Path
    shared = json.loads((Path(__file__).parent / 'fixtures/forecast_simulation.json').read_text())
    for case in shared['cases']:
        assert model.simulate(shared['origins'], shared['gap'], case.get('media'), case.get('closed', 0), case.get('effects', ())) == case['expected']
    assert [[rate, model.conversion_score(rate)] for rate, _ in shared['scores']['conversion']] == shared['scores']['conversion']
    assert model.mobile_score(shared['gap']) == shared['scores']['mobile']
    assert [list(point) for point in model.CONVERSION_SCALE] == shared['scale']
