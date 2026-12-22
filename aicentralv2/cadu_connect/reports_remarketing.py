"""Which visits came from a remarketing ad, read from the ad's own link: one rule for every screen.

Nothing in a click says who the ad was aimed at (a gclid or fbclid only says it was an ad), so the link has to: a
utm_source, utm_medium or utm_campaign that names remarketing. A visit without that name is "not identified", which is
different from "not remarketing"; and it is not the same as a returning visitor, who may come back by any way.
"""
import re

# Written once for Python and Postgres (~*): the short codes only count alone, never inside another word.
PATTERN = r'remarketing|retarget|(^|[^a-z])(remkt|rmkt|rmk)([^a-z]|$)'
_FOUND = re.compile(PATTERN, re.I)


def is_remarketing(source=None, medium=None, campaign=None):
    return bool(_FOUND.search(' '.join(str(value) for value in (source, medium, campaign) if value)))


def remarketing_sql(attribution='attribution'):
    """The same rule over a jsonb attribution column; false (never null) when the link had no parameters."""
    return (f"(CONCAT_WS(' ',{attribution}->>'utm_source',{attribution}->>'utm_medium',{attribution}->>'utm_campaign') "
            f"~* '{PATTERN}')")
