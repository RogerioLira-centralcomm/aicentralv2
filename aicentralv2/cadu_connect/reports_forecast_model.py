"""Forecast arithmetic of the Previsão screen: pure functions, no database, no AI.

Method (Hyndman & Athanasopoulos, "Forecasting: Principles and Practice"): each origin's daily visits are forecast by a
simple average of three plain methods, the whole thing is replayed on past dates (rolling origin) and the error found
there sets the ranges shown. Conversions are visits times each origin's rate, the rate of a small origin being pulled
towards the site's. A day is None when the tag recorded nothing: missing, never zero.
"""
import math
from statistics import NormalDist

HORIZONS = (7, 14, 30)
MIN_DAYS, MIN_CONVERSIONS = 28, 100
RATE_DAYS = 28                 # rates come from the last four weeks
SES_ALPHA = 0.3
TREND_DAYS = 56                # Theta reads the last eight weeks: an older level says little about the next days
MIN_REPLAYS = 8                # fewer past dates than this cannot size a range for the horizon
PAID = ('google', 'meta', 'tiktok', 'linkedin', 'youtube', 'campaign')
SIMPLE = ('last_week', 'weekday_mean')      # the plain methods the combination has to beat
Z80, Z95 = NormalDist().inv_cdf(0.9), NormalDist().inv_cdf(0.975)
GAP_LEVELS = {'low': 0.10, 'likely': 0.25, 'high': 0.50}    # premise: how much of the phone × computer gap a better page closes
MIN_DEVICE_VISITS, MIN_DEVICE_CONVERSIONS = 100, 10
DEVICE_PRIOR = 100             # visits' worth of the origin's own rate added to each device's rate
# Browne & Swarbrick Jones (2017): mean effect and spread between tests, percent of revenue per visitor.
STUDY_EFFECTS = {'mobile_navigation': (-1.7, 1.9), 'redesign': (0.2, 0.9), 'call_to_action': (-0.3, 0.5),
                 'social_proof': (2.3, 2.5), 'urgency': (1.5, 2.8)}


# ---- one series -----------------------------------------------------------------------------------------------------

def _score(value):
    """Half goes up, as in the browser: Python's own round() would turn 32.5 into 32."""
    return int(value + 0.5)


def _start(series):
    """Index of the first day with something in it: an origin that appeared last month has no zeros before that."""
    return next((index for index, value in enumerate(series) if value), len(series))


def _same_weekday(series, step, limit):
    """Up to `limit` known values of the weekday of day len+step, from the latest back."""
    found, index = [], len(series) - 7 + step % 7
    while index >= 0 and len(found) < limit:
        if series[index] is not None:
            found.append(series[index])
        index -= 7
    return found


def _mean(values):
    return sum(values) / len(values) if values else 0.0


def last_week(series, horizon):
    fallback = _mean([value for value in series[-28:] if value is not None])
    return [float(found[0]) if (found := _same_weekday(series, step, 1)) else fallback for step in range(horizon)]


def weekday_mean(series, horizon):
    fallback = _mean([value for value in series[-28:] if value is not None])
    return [_mean(found) if (found := _same_weekday(series, step, 4)) else fallback for step in range(horizon)]


def theta(series, horizon):
    """Theta method (Assimakopoulos & Nikolopoulos, 2000): deseasonalised smoothing plus half of the linear trend."""
    series = series[-TREND_DAYS:]
    known = [value for value in series if value is not None]
    if len(known) < 14 or not sum(known):
        return weekday_mean(series, horizon)
    level = _mean(known)
    size = len(series)
    index = []
    for weekday in range(7):
        same = [series[at] for at in range(weekday, size, 7) if series[at] is not None]
        index.append(max(0.1, (sum(same) + level / 4) / (len(same) + 0.25) / level))     # slightly pulled to "no pattern"
    points = [(at, series[at] / index[at % 7]) for at in range(size) if series[at] is not None]
    middle, average = _mean([at for at, _ in points]), _mean([value for _, value in points])
    slope = sum((at - middle) * (value - average) for at, value in points) / (sum((at - middle) ** 2 for at, _ in points) or 1)
    smooth = points[0][1]
    for _, value in points[1:]:
        smooth = SES_ALPHA * value + (1 - SES_ALPHA) * smooth
    return [max(0.0, (smooth + slope / 2 * (step + 1)) * index[(size + step) % 7]) for step in range(horizon)]


METHODS = {'last_week': last_week, 'weekday_mean': weekday_mean, 'theta': theta}


def forecast_series(series, horizon, method='combination'):
    series = series[_start(series):]
    if not series:
        return [0.0] * horizon
    if method != 'combination':
        return METHODS[method](series, horizon)
    return [_mean(day) for day in zip(*(run(series, horizon) for run in METHODS.values()))]


# ---- rates ----------------------------------------------------------------------------------------------------------

def wilson(converted, visits, z=Z95):
    """Wilson score interval of a rate, in 0..1, or None without visits."""
    if not visits:
        return None
    rate, square = converted / visits, z * z
    middle = (rate + square / (2 * visits)) / (1 + square / visits)
    half = z * math.sqrt(rate * (1 - rate) / visits + square / (4 * visits * visits)) / (1 + square / visits)
    return max(0.0, middle - half), min(1.0, middle + half)


def prior_strength(pairs):
    """How many visits the site's average is worth when an origin has few of its own (beta-binomial, method of moments)."""
    pairs = [(converted, visits) for converted, visits in pairs if visits]
    total = sum(visits for _, visits in pairs)
    if len(pairs) < 2 or not total:
        return 50.0
    mean = sum(converted for converted, _ in pairs) / total
    if not 0 < mean < 1:
        return 50.0
    spread = sum(visits * (converted / visits - mean) ** 2 for converted, visits in pairs)
    noise = (len(pairs) - 1) * mean * (1 - mean)
    weight = total - sum(visits * visits for _, visits in pairs) / total
    between = max(0.0, (spread - noise) / weight) if weight else 0.0
    return min(500.0, max(10.0, mean * (1 - mean) / between - 1)) if between else 500.0


def _recent(series, days=RATE_DAYS):
    return sum(value for value in series[-days:] if value is not None)


def origin_rates(visits, conversions):
    """{origin: rate} from the last four weeks, small origins pulled towards the site's rate."""
    counts = {key: (_recent(conversions[key]), _recent(visits[key])) for key in visits}
    total = sum(count for _, count in counts.values())
    mean = sum(converted for converted, _ in counts.values()) / total if total else 0.0
    strength = prior_strength(counts.values())
    return {key: (converted + strength * mean) / (count + strength) for key, (converted, count) in counts.items()}


# ---- the whole site -------------------------------------------------------------------------------------------------

def _site_forecast(visits, conversions, horizon, method):
    rates = origin_rates(visits, conversions)
    by_origin = {key: forecast_series(series, horizon, method) for key, series in visits.items()}
    days = [sum(values[step] for values in by_origin.values()) for step in range(horizon)]
    converted = [sum(by_origin[key][step] * rates[key] for key in by_origin) for step in range(horizon)]
    return by_origin, rates, days, converted


def _total(series_by_origin, missing):
    size = len(missing)
    return [None if missing[at] else sum(series[at] or 0 for series in series_by_origin.values()) for at in range(size)]


def replay(visits, conversions, missing, horizon, method):
    """Forecasts redone on past dates: [(predicted, actual)] totals for visits and conversions, over the days that exist."""
    size, out = len(missing), {'visits': [], 'conversions': []}
    actual = {'visits': _total(visits, missing), 'conversions': _total(conversions, missing)}
    for cut in range(MIN_DAYS, size - horizon + 1):
        known = [step for step in range(horizon) if not missing[cut + step]]
        if len(known) < horizon * 0.7:
            continue
        past = {key: series[:cut] for key, series in visits.items()}, {key: series[:cut] for key, series in conversions.items()}
        _, _, days, converted = _site_forecast(*past, horizon, method)
        for name, predicted in (('visits', days), ('conversions', converted)):
            out[name].append((sum(predicted[step] for step in known), sum(actual[name][cut + step] for step in known)))
    return out


def error_of(pairs):
    """Average miss of the period's total, as a share of what happened."""
    pairs = [(predicted, real) for predicted, real in pairs if real > 0]
    return _mean([abs(predicted - real) / real for predicted, real in pairs]) if pairs else None


def spread_of(pairs):
    """Typical size of the miss on a log scale, so a range never goes below zero."""
    logs = [math.log(real / predicted) for predicted, real in pairs if real > 0 and predicted > 0]
    return math.sqrt(_mean([value * value for value in logs])) if logs else None


def _range(value, spread, z):
    return [round(value * math.exp(-z * spread), 1), round(value * math.exp(z * spread), 1)]


def forecast_site(visits, conversions, missing):
    """{method, horizons: {7|14|30: totals, ranges, error, by origin, by day}}; a series is a list of daily counts or None."""
    replays = {method: {horizon: replay(visits, conversions, missing, horizon, method) for horizon in HORIZONS}
               for method in ('combination', *SIMPLE)}

    def score(method):
        errors = [error for horizon in HORIZONS for name in ('visits', 'conversions')
                  if (error := error_of(replays[method][horizon][name])) is not None]
        return _mean(errors) if errors else 0.0
    # The combination has to earn its place: when a plainer method missed less on this site, that one is used.
    method = min(('combination', *SIMPLE), key=score)
    horizons, widest = {}, {'visits': 0.15, 'conversions': 0.2}      # floor: a short past must not promise precision
    for horizon in HORIZONS:
        by_origin, rates, days, converted = _site_forecast(visits, conversions, horizon, method)
        entry = {'replays': len(replays[method][horizon]['visits']),
                 'origins': {key: {'visits': round(sum(values), 1), 'conversions': round(sum(values) * rates[key], 1)}
                             for key, values in by_origin.items()}}
        for name, series in (('visits', days), ('conversions', converted)):
            pairs = replays[method][horizon][name]
            tested = len(pairs) >= MIN_REPLAYS
            # A longer horizon is never shown as surer than a shorter one.
            widest[name] = max(widest[name], (spread_of(pairs) or 0) if tested else 0)
            total, spread = sum(series), widest[name]
            entry[name] = {'total': round(total, 1), 'range80': _range(total, spread, Z80), 'range95': _range(total, spread, Z95),
                           'spread': round(spread, 4), 'error': round(error_of(pairs) * 100, 1) if tested and error_of(pairs) is not None else None,
                           'daily': [round(value, 1) for value in series]}
        horizons[str(horizon)] = entry
    return {'method': method, 'rates': {key: round(value, 6) for key, value in origin_rates(visits, conversions).items()}, 'horizons': horizons}


# ---- improvements ---------------------------------------------------------------------------------------------------

def mobile_gap(devices):
    """Per origin: extra conversions per visit if phones converted like computers. `devices` = {origin: {device: (visits, converted)}}.
    Compared inside each origin, since the ads that bring phones are not the ones that bring computers."""
    out = {}
    for origin, found in devices.items():
        phone, computer = found.get('mobile', (0, 0)), found.get('desktop', (0, 0))
        visits = sum(count for count, _ in found.values())
        if min(phone[0], computer[0]) < MIN_DEVICE_VISITS or min(phone[1], computer[1]) < MIN_DEVICE_CONVERSIONS:
            continue
        own = sum(converted for _, converted in found.values()) / visits
        rate = {name: (converted + DEVICE_PRIOR * own) / (count + DEVICE_PRIOR) for name, (count, converted) in (('mobile', phone), ('desktop', computer))}
        out[origin] = {'mobile_rate': round(phone[1] / phone[0], 6), 'desktop_rate': round(computer[1] / computer[0], 6),
                       'mobile_visits': phone[0], 'desktop_visits': computer[0],
                       'gain_per_visit': round(max(0.0, rate['desktop'] - rate['mobile']) * phone[0] / visits, 8)}
    return out


def study_effect(key):
    """Low, likely and high of one kind of change: the band where 8 in 10 of the study's tests fall."""
    mean, spread = STUDY_EFFECTS[key]
    return {'low': round(mean - Z80 * spread, 1), 'likely': mean, 'high': round(mean + Z80 * spread, 1)}


def simulate(origins, gap, media=None, closed=0.0, effects=()):
    """Totals of one scenario. The screen has the same arithmetic in forecastMath.js; tests keep both in step.
    `media` multiplies an origin's visits; `closed` is the share (0..1) of the phone gap closed; `effects` are percents."""
    visits = conversions = 0.0
    for key, base in origins.items():
        factor = max(0.0, (media or {}).get(key, 1.0))
        count = base['visits'] * factor
        visits += count
        conversions += base['conversions'] * factor + count * gap.get(key, {}).get('gain_per_visit', 0.0) * min(1.0, max(0.0, closed))
    for effect in effects:
        conversions *= 1 + effect / 100
    return {'visits': round(visits, 2), 'conversions': round(conversions, 2)}


# ---- the pentagon ---------------------------------------------------------------------------------------------------

CONVERSION_SCALE = ((0, 0), (1, 20), (3, 45), (6, 65), (10, 80), (20, 100))      # percent → score; a Reports convention


def conversion_score(rate):
    for (left, low), (right, high) in zip(CONVERSION_SCALE, CONVERSION_SCALE[1:]):
        if rate <= right:
            return _score(low + (high - low) * (rate - left) / (right - left))
    return 100


def mobile_score(gap):
    """How close phones come to computers in the same origin, weighted by phone visits; None without a fair comparison."""
    weight = sum(item['mobile_visits'] for item in gap.values())
    if not weight:
        return None
    return _score(sum(min(1.0, item['mobile_rate'] / item['desktop_rate']) * item['mobile_visits'] for item in gap.values()) / weight * 100)


def origins_score(conversions):
    """Four origins sharing the conversions equally is 100; a single one is 0 (inverse of the concentration index)."""
    total = sum(conversions.values())
    if not total:
        return None
    effective = 1 / sum((value / total) ** 2 for value in conversions.values())
    return _score(min(100.0, (effective - 1) / 3 * 100))
