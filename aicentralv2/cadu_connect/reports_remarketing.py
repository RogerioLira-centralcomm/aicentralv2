"""Which visits came from a remarketing ad, read from the ad's own link: one rule for every screen.

Nothing in a click says who the ad was aimed at (a gclid or fbclid only says it was an ad), so the link has to: a
utm_source, utm_medium or utm_campaign that names remarketing. A visit without that name is "not identified", which is
different from "not remarketing"; and it is not the same as a returning visitor, who may come back by any way.
"""
import re

# Written once for Python and Postgres (~*): the short codes only count alone, never inside another word.
PATTERN = r'remarketing|retarget|(^|[^a-z])(remkt|rmkt|rmk)([^a-z]|$)'
# "Prospecção | excluir RMKT" names the audience left out: those mentions are taken away before looking.
# (Ã is spelled out: a Postgres with the C locale does not match it to ã.)
LEFT_OUT = r'(^|[^a-z])(sem|exceto|n[aãÃ]o|excl?|exclu[a-z]*)[ _.:(+-]+(o |a |de )?(remarketing|retarget[a-z]*|remkt|rmkt|rmk)'
# Between the link's fields: utm_medium=sem (search ads) before a campaign must not read as "sem remarketing".
BETWEEN = ' | '
_FOUND, _LEFT_OUT = re.compile(PATTERN, re.I), re.compile(LEFT_OUT, re.I)


def is_remarketing(source=None, medium=None, campaign=None):
    named = BETWEEN.join(str(value) for value in (source, medium, campaign) if value)
    return bool(_FOUND.search(_LEFT_OUT.sub(' ', named)))


def remarketing_sql(attribution='attribution'):
    """The same rule over a jsonb attribution column; false (never null) when the link had no parameters."""
    return (f"(REGEXP_REPLACE(CONCAT_WS('{BETWEEN}',{attribution}->>'utm_source',{attribution}->>'utm_medium',{attribution}->>'utm_campaign'),"
            f"'{LEFT_OUT}',' ','gi') ~* '{PATTERN}')")
