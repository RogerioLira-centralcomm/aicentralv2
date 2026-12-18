"""Coarse technology of a visit for Site & Jornada: operating system and browser family from the User-Agent header, screen size
and pixel ratio from the tag. The raw User-Agent is never stored; only these families and numbers leave this module."""
import re

SCREEN_MAX = 10000
ORIENTATIONS = ('portrait', 'landscape')
# In-app browsers come first: they carry the host browser's name too (Instagram on iOS says Safari, on Android Chrome).
_BROWSERS = (
    ('Instagram', r'Instagram'), ('Facebook', r'FBAN|FBAV|FB_IAB'), ('LinkedIn', r'LinkedInApp'),
    ('TikTok', r'TikTok|musical_ly|BytedanceWebview'), ('WebView', r'; wv\)'),
    ('Edge', r'Edg/|EdgA/|EdgiOS/'), ('Opera', r'OPR/|Opera'), ('Samsung Internet', r'SamsungBrowser'),
    ('Firefox', r'Firefox/|FxiOS/'), ('Chrome', r'Chrome/|CriOS/'), ('Safari', r'Safari/'),
)
_SYSTEMS = (('iOS', r'iPhone|iPad|iPod'), ('Android', r'Android'), ('Windows', r'Windows'), ('ChromeOS', r'CrOS'),
            ('macOS', r'Macintosh|Mac OS X'), ('Linux', r'Linux|X11'))
BROWSER_FAMILIES = tuple(name for name, _ in _BROWSERS) + ('Outro',)
SYSTEM_FAMILIES = tuple(name for name, _ in _SYSTEMS) + ('Outro',)


def tech_from_user_agent(user_agent):
    """(system family, browser family) of a User-Agent string; 'Outro' when nothing matches or the header is missing."""
    text = str(user_agent or '')[:512]
    system = next((name for name, pattern in _SYSTEMS if re.search(pattern, text)), 'Outro')
    browser = next((name for name, pattern in _BROWSERS if re.search(pattern, text)), 'Outro')
    return system, browser


# Declared robots (search, ads review, SEO, AI crawlers, link previews, uptime and test tools) and HTTP libraries.
_CRAWLERS = re.compile(
    r'(?<![a-z])bot\b|bot[/;)]|crawler|spider|slurp|mediapartners|adsbot|google-inspectiontool|facebookexternalhit|facebookcatalog|'
    r'bingpreview|embedly|whatsapp/|telegrambot|slackbot|discordbot|linkedinbot|pinterestbot|'
    r'ahrefs|semrush|mj12|dotbot|petalbot|bytespider|gptbot|chatgpt-user|oai-searchbot|claudebot|claude-user|'
    r'perplexity|ccbot|amazonbot|applebot|yandex|baiduspider|duckduckbot|sogou|seznam|'
    r'meta-external|cohere-ai|mistralai|anthropic-ai|'
    r'lighthouse|pagespeed|gtmetrix|pingdom|uptimerobot|statuscake|site24x7|webpagetest|ptst/|screaming frog|'
    r'curl/|wget/|python-requests|python-urllib|aiohttp|go-http-client|okhttp|java/|libwww|httpclient|axios/|node-fetch|undici',
    re.IGNORECASE)
_AUTOMATION = re.compile(r'headlesschrome|phantomjs|puppeteer|playwright|selenium|webdriver|electron/.*headless', re.IGNORECASE)


# Known robot families, most specific first: (pattern, name, group). The group says why it visits.
BOT_GROUPS = {'search': 'Buscador', 'ai': 'IA', 'seo': 'Ferramenta de SEO', 'preview': 'Prévia de link',
              'ads': 'Verificação de anúncio', 'monitor': 'Monitoramento', 'script': 'Script', 'automation': 'Navegador automatizado',
              'other': 'Outro robô'}
_BOT_FAMILIES = [(re.compile(pattern, re.IGNORECASE), name, group) for pattern, name, group in (
    (r'adsbot-google', 'AdsBot Google', 'ads'), (r'mediapartners-google', 'Google AdSense', 'ads'),
    (r'google-inspectiontool', 'Google Search Console', 'search'), (r'googlebot', 'Googlebot', 'search'),
    (r'bingpreview', 'Bing Preview', 'preview'), (r'bingbot', 'Bingbot', 'search'), (r'slurp', 'Yahoo', 'search'),
    (r'duckduckbot', 'DuckDuckGo', 'search'), (r'yandex', 'Yandex', 'search'), (r'baiduspider', 'Baidu', 'search'),
    (r'applebot', 'Applebot', 'search'), (r'petalbot', 'PetalBot', 'search'), (r'sogou', 'Sogou', 'search'), (r'seznam', 'Seznam', 'search'),
    (r'oai-searchbot', 'OpenAI Search', 'ai'), (r'chatgpt-user', 'ChatGPT (usuário)', 'ai'), (r'gptbot', 'GPTBot', 'ai'),
    (r'claude-user', 'Claude (usuário)', 'ai'), (r'claudebot', 'ClaudeBot', 'ai'), (r'perplexity', 'Perplexity', 'ai'),
    (r'ccbot', 'Common Crawl', 'ai'), (r'bytespider', 'Bytespider (TikTok)', 'ai'), (r'amazonbot', 'Amazonbot', 'ai'),
    (r'meta-external', 'Meta (IA)', 'ai'), (r'duckassistbot', 'DuckDuckGo IA', 'ai'), (r'mistralai', 'Mistral (Le Chat)', 'ai'),
    (r'cohere-ai', 'Cohere', 'ai'), (r'anthropic-ai', 'Anthropic', 'ai'), (r'google-cloudvertexbot', 'Google Vertex IA', 'ai'),
    (r'youbot', 'You.com', 'ai'), (r'diffbot', 'Diffbot', 'ai'), (r'timpibot', 'Timpi', 'ai'), (r'imagesiftbot', 'ImageSift', 'ai'),
    (r'ahrefs', 'Ahrefs', 'seo'), (r'semrush', 'Semrush', 'seo'), (r'mj12', 'Majestic', 'seo'), (r'dotbot', 'Moz', 'seo'),
    (r'screaming frog', 'Screaming Frog', 'seo'),
    (r'facebookexternalhit|facebookcatalog', 'Facebook (prévia)', 'preview'), (r'whatsapp/', 'WhatsApp (prévia)', 'preview'),
    (r'telegrambot', 'Telegram (prévia)', 'preview'), (r'slackbot', 'Slack (prévia)', 'preview'), (r'discordbot', 'Discord (prévia)', 'preview'),
    (r'linkedinbot', 'LinkedIn (prévia)', 'preview'), (r'pinterestbot', 'Pinterest', 'preview'), (r'twitterbot', 'X/Twitter (prévia)', 'preview'),
    (r'embedly', 'Embedly', 'preview'),
    (r'lighthouse|pagespeed', 'Google Lighthouse', 'monitor'), (r'gtmetrix', 'GTmetrix', 'monitor'), (r'pingdom', 'Pingdom', 'monitor'),
    (r'uptimerobot', 'UptimeRobot', 'monitor'), (r'statuscake', 'StatusCake', 'monitor'), (r'site24x7', 'Site24x7', 'monitor'),
    (r'webpagetest|ptst/', 'WebPageTest', 'monitor'),
    (r'python-requests|python-urllib|aiohttp', 'Python', 'script'), (r'curl/', 'curl', 'script'), (r'wget/', 'wget', 'script'),
    (r'go-http-client', 'Go', 'script'), (r'okhttp|java/', 'Java', 'script'), (r'axios/|node-fetch|undici', 'Node.js', 'script'),
    (r'headlesschrome', 'Chrome sem tela', 'automation'), (r'puppeteer', 'Puppeteer', 'automation'), (r'playwright', 'Playwright', 'automation'),
    (r'selenium|webdriver', 'Selenium', 'automation'), (r'phantomjs', 'PhantomJS', 'automation'),
)]


def bot_identity(user_agent, automated=False):
    """(name, group) of a robot visit, ('', '') for a person. Unknown robots get a generic name in their group."""
    kind = bot_from_user_agent(user_agent, automated)
    if not kind:
        return '', ''
    text = str(user_agent or '')[:512]
    if not text.strip():
        return 'Sem identificação', 'other'
    for pattern, name, group in _BOT_FAMILIES:
        if pattern.search(text):
            return name, group
    return ('Navegador automatizado', 'automation') if kind == 'automation' else ('Robô não identificado', 'other')


def bot_from_user_agent(user_agent, automated=False):
    """'crawler' for a declared robot, 'automation' for a headless or driven browser, '' for a regular visit.

    ``automated`` is the tag's own signal (navigator.webdriver), which a driven browser cannot hide from the page.
    A missing User-Agent is a robot too: every real browser sends one.
    """
    text = str(user_agent or '')[:512]
    if not text.strip() or _CRAWLERS.search(text):
        return 'crawler'
    if automated or _AUTOMATION.search(text):
        return 'automation'
    return ''
