"""Preview images (og:image) of the Super Tag links: one look for every site, drawn on request.

1200x630 JPEG over the blue mark of the sign-in screen. The name and the screenshots come from the link itself, so every
domain gets its own picture with nothing to set up; a site without screenshots gets a drawn page instead. No traffic or
conversion numbers: a preview is copied by WhatsApp, Slack and others and cannot be taken back.
"""
import io
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H = 1200, 630
S = 2                                                          # drawn at twice the size, so edges come out smooth
WHITE, SOFT, INK = (255, 255, 255), (226, 238, 255), (9, 13, 18)
BLUE, SKY, GREEN = (6, 109, 239), (142, 193, 255), (18, 183, 106)
ARROW = ((44, 0), (95, 0), (52, 60), (91, 120), (40, 120), (0, 60))
STATIC = Path(__file__).resolve().parent.parent / 'static'
FONTS = STATIC / 'fonts' / 'brand'
LOGO = STATIC / 'images' / 'cadu' / 'products' / 'connect-icon.png'
LEFT, TEXT_WIDTH = 64, 540


def _font(size, bold=True):
    try:
        return ImageFont.truetype(str(FONTS / ('Inter-Bold.ttf' if bold else 'Inter-Regular.ttf')), round(size * S))
    except OSError:
        return ImageFont.load_default(round(size * S))


def _box(*values):
    return tuple(round(value * S) for value in values)


def _fit(draw, text, font, width):
    """Cut the text with an ellipsis so it fits the width."""
    if draw.textlength(text, font=font) <= width * S:
        return text
    while text and draw.textlength(text + '…', font=font) > width * S:
        text = text[:-1]
    return text.rstrip() + '…'


def _wrap(draw, text, font, width):
    lines, current = [], ''
    for word in text.split():
        trial = f'{current} {word}'.strip()
        if current and draw.textlength(trial, font=font) > width * S:
            lines.append(current)
            trial = word
        current = trial
    return [*lines, current] if current else lines


def _title(draw, text, width):
    """The largest size at which the name fits in three lines; past the smallest one, it is cut."""
    for size in (72, 60, 50, 42, 36):
        font = _font(size)
        lines = _wrap(draw, text, font, width)
        if len(lines) <= 3 and all(draw.textlength(line, font=font) <= width * S for line in lines):
            return size, font, lines
    if len(lines) > 3:
        lines = [*lines[:2], ' '.join(lines[2:])]
    return size, font, [_fit(draw, line, font, width) for line in lines]


def _gradient(top, bottom):
    """Diagonal blend of two colours, the size of the card."""
    ramp = Image.new('L', (64, 64))
    ramp.putdata([round((x + y) * 255 / 126) for y in range(64) for x in range(64)])
    size = (W * S, H * S)
    return Image.composite(Image.new('RGB', size, bottom), Image.new('RGB', size, top), ramp.resize(size, Image.BICUBIC))


@lru_cache(maxsize=1)
def _background():
    """The two arrows of the Super Tag mark, drawn large, as on the sign-in screen. The same for every card."""
    card = Image.new('RGB', (W * S, H * S), BLUE)
    for x, tones in ((-560, ((10, 95, 208), (4, 64, 154))), (0, ((24, 122, 246), (5, 92, 205))), (560, ((13, 26, 51), (9, 13, 18)))):
        mask = Image.new('L', card.size, 0)
        ImageDraw.Draw(mask).polygon([(round((x + px * 10.4) * S), round((py * 10.4 - 309) * S)) for px, py in ARROW], fill=255)
        card.paste(_gradient(*tones), (0, 0), mask)
    return card


def _shot(path, size):
    """The first screen of a page capture, cropped (never stretched) to the box's proportion."""
    try:
        with Image.open(path) as source:
            top = source.crop((0, 0, source.width, min(source.height, round(source.width * size[1] / size[0]))))
            return ImageOps.fit(top.convert('RGB'), size, Image.LANCZOS, centering=(.5, 0))
    except (OSError, ValueError):
        return None


def _sketch(width, height):
    """A page in blocks, for a site with no screenshot yet."""
    image = Image.new('RGB', (round(width * S), round(height * S)), WHITE)
    draw = ImageDraw.Draw(image)
    unit = width / 250

    def block(x0, y0, x1, y1, fill, radius=5):
        draw.rounded_rectangle(_box(x0 * unit, y0 * unit, x1 * unit, y1 * unit), radius * unit * S, fill=fill)
    block(16, 14, 34, 32, BLUE)
    block(42, 18, 120, 28, (208, 213, 221))
    block(0, 46, 250, 226, BLUE, 0)
    block(18, 84, 176, 104, WHITE)
    block(18, 114, 130, 134, WHITE)
    block(18, 162, 118, 194, SKY, 8)
    for y in range(252, round(height / unit), 62):
        block(18, y, 78, y + 48, (224, 229, 238), 8)
        block(90, y + 8, 222, y + 18, (208, 213, 221))
        block(90, y + 28, 180, y + 37, (234, 236, 240))
    return image


def _place(card, picture, x, y, radius):
    """Puts a picture on the card with round corners and a shadow."""
    mask = Image.new('L', picture.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, picture.width - 1, picture.height - 1), radius * S, fill=255)
    shadow = Image.new('L', card.size, 0)
    shadow.paste(mask.point(lambda value: value * 3 // 5), _box(x, y + 14))
    card.paste((0, 4, 18), (0, 0), shadow.filter(ImageFilter.GaussianBlur(18 * S)))
    card.paste(picture, _box(x, y), mask)


def _phone(card, path, x, y, width):
    border, inner, height = 9, width - 18, round((width - 18) * 1.9)
    screen = (_shot(path, _box(inner, height)) if path else None) or _sketch(inner, height)
    body = Image.new('RGB', _box(width, height + 2 * border), (30, 45, 80))
    mask = Image.new('L', screen.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, screen.width - 1, screen.height - 1), 24 * S, fill=255)
    body.paste(screen, _box(border, border), mask)
    _place(card, body, x, y, 33)


def _sheet(card, x, y, width=330):
    """A report page in blocks: no curve, so the picture never suggests a result."""
    image = Image.new('RGB', _box(width, width * 1.36), WHITE)
    draw = ImageDraw.Draw(image)

    def block(x0, y0, x1, y1, fill, radius=5):
        draw.rounded_rectangle(_box(x0, y0, x1, y1), radius * S, fill=fill)
    block(28, 30, 190, 48, INK)
    block(28, 60, 140, 70, (208, 213, 221))
    for left in (28, 122, 216):
        block(left, 94, left + 84, 152, (239, 244, 255), 10)
        block(left + 12, 108, left + 52, 120, BLUE)
        block(left + 12, 130, left + 68, 138, (178, 204, 255))
    for index, (size, color) in enumerate(((230, BLUE), (150, SKY), (190, (178, 204, 255)), (110, (209, 224, 255)))):
        block(28, 184 + index * 34, 28 + size, 204 + index * 34, color, 6)
    for index, right in enumerate((302, 302, 220)):
        block(28, 340 + index * 24, right, 350 + index * 24, (228, 231, 236))
    _place(card, image, x, y, 18)


def _browser(card, path, x, y, width=480):
    height = round(width * .68)
    shot = _shot(path, _box(width, height - 34)) if path else None
    if shot is None:
        return False
    image = Image.new('RGB', _box(width, height), WHITE)
    draw = ImageDraw.Draw(image)
    for index in range(3):
        draw.ellipse(_box(16 + index * 18, 12, 26 + index * 18, 22), fill=(208, 213, 221))
    image.paste(shot, _box(0, 34))
    _place(card, image, x, y, 14)
    return True


def _path(card, path):
    """Origins, a page and the conversion, joined by lines: what a flow is, without its numbers."""
    draw = ImageDraw.Draw(card)

    def curve(start, end):
        middle = (start[0] + end[0]) / 2
        points = []
        for step in range(41):
            t, u = step / 40, 1 - step / 40
            points.append((S * (u ** 3 * start[0] + 3 * u * t * middle + t ** 3 * end[0]),
                           S * (u ** 3 * start[1] + 3 * u * u * t * start[1] + 3 * u * t * t * end[1] + t ** 3 * end[1])))
        draw.line(points, fill=SKY, width=5 * S, joint='curve')
        for step in (14, 27):
            px, py = points[step]
            draw.ellipse((px - 7 * S, py - 7 * S, px + 7 * S, py + 7 * S), fill=WHITE)
    for y in (195, 315, 435):
        curve((690, y), (840, 315))
    curve((1000, 315), (1110, 315))
    for y, color in ((195, SKY), (315, WHITE), (435, SKY)):
        draw.ellipse(_box(664, y - 24, 712, y + 24), fill=color)
        draw.ellipse(_box(680, y - 8, 696, y + 8), fill=BLUE)
    draw.ellipse(_box(1078, 281, 1146, 349), fill=GREEN)
    draw.line([_box(1096, 316), _box(1108, 328), _box(1129, 303)], fill=WHITE, width=7 * S, joint='curve')
    _phone(card, path, 806, 114, 212)


def _phones(card, screens=()):
    if len(screens) != 1:
        _phone(card, screens[1] if screens else None, 716, 176, 206)
    _phone(card, screens[0] if screens else None, 880, 74, 256)


def _lock(draw, x, y, size):
    draw.arc(_box(x + size * .2, y, x + size * .8, y + size * .7), 180, 360, fill=WHITE, width=round(size * .12 * S))
    for left in (.2, .68):
        draw.rectangle(_box(x + size * left, y + size * .33, x + size * (left + .12), y + size * .5), fill=WHITE)
    draw.rounded_rectangle(_box(x + size * .06, y + size * .45, x + size * .94, y + size), size * .12 * S, fill=WHITE)
    draw.ellipse(_box(x + size * .41, y + size * .62, x + size * .59, y + size * .8), fill=BLUE)


def _card(kicker, title, subtitle, art=None, sign=None):
    card = _background().copy()
    if art:
        art(card)
    draw = ImageDraw.Draw(card)
    size, font, lines = _title(draw, title, TEXT_WIDTH)
    x, y = LEFT, 96 if len(lines) == 3 else 128
    if sign == 'live':
        draw.ellipse(_box(x, y + 7, x + 22, y + 29), fill=GREEN)
        x += 36
    elif sign == 'lock':
        _lock(draw, x, y + 1, 31)
        x += 42
    draw.text(_box(x, y), kicker, font=_font(30), fill=WHITE)
    y += 58
    for line in lines:
        draw.text(_box(LEFT, y), line, font=font, fill=WHITE)
        y += size * 1.16
    if subtitle:
        draw.text(_box(LEFT, y + 14), _fit(draw, subtitle, _font(30, False), TEXT_WIDTH), font=_font(30, False), fill=SOFT)
    name, product, by = _font(25), 'Super Tag', _font(25, False)
    middle = draw.textlength(product, font=name) / S + 8
    draw.rounded_rectangle(_box(LEFT, 512, LEFT + 66 + middle + draw.textlength('do Cadu', font=by) / S + 20, 568), 18 * S, fill=WHITE)
    try:
        with Image.open(LOGO) as source:
            logo = source.convert('RGBA').resize(_box(44, 44), Image.LANCZOS)
            card.paste(logo, _box(LEFT + 14, 518), logo)
    except OSError:
        pass
    draw.text(_box(LEFT + 66, 540), product, font=name, fill=INK, anchor='lm')
    draw.text(_box(LEFT + 66 + middle, 540), 'do Cadu', font=by, fill=(93, 102, 112), anchor='lm')
    buffer = io.BytesIO()
    card.resize((W, H), Image.LANCZOS).save(buffer, format='JPEG', quality=88, optimize=True)
    return buffer.getvalue()


# ------------------------------------------------------------------------------------------------- one per link

def live_card(label, host, screens=()):
    """Ao vivo: the site's name and up to two of its pages, the main one in front."""
    return _card('Ao vivo', label or host, 'Quem está no site agora', lambda card: _phones(card, [*screens][:2]), 'live')


def flow_card(kicker, title, host, screen=None):
    """Fluxo and Fluxo base: the way from the origins to the conversion, through a page of the site."""
    return _card(kicker, title, host if host != title else 'Da origem à conversão', lambda card: _path(card, screen))


def report_card(title, subtitle):
    return _card('Relatório', title, subtitle, lambda card: _sheet(card, 790, 90))


def link_test_card(host, subtitle, desktop=None, mobile=None):
    def art(card):
        if not _browser(card, desktop, 660, 150):
            _phone(card, mobile, 850, 74, 256)
    return _card('Diagnóstico de link', host, subtitle, art)


def plans_card():
    """The public pricing page."""
    return _card('Planos', 'Depois do clique no anúncio', 'Cliques, páginas e conversões', _phones)


def locked_card(title, subtitle):
    """A link that asks for a password or an account: drawn pages, without the name of the campaign or of the client."""
    return _card('Acesso restrito', title, subtitle, _phones, 'lock')


# ------------------------------------------------------------------------------------------------- serving

def absolute(path):
    """Absolute https address for link previews: the proxy does not pass the scheme on."""
    from flask import request
    host = request.host
    local = host.split(':')[0] in ('localhost', '127.0.0.1') or host.endswith('.localhost')
    return f"{'http' if local else 'https'}://{host}{path}"


def version(seconds):
    """Changes every `seconds`: apps that keep a preview per address (WhatsApp, Slack) fetch the new picture."""
    import time
    return int(time.time() // seconds)


OG_SECONDS = 3600              # names and screenshots change slowly
CACHE_ITEMS = 100
_cache = {}


def og_url(path):
    """Address of a link's picture. `path` is the link's own address; the number renews copies kept by other apps."""
    return absolute(f'{path}/og.jpg?v={version(OG_SECONDS)}')


def og_response(key, build):
    """One picture per link every hour; crawlers and repeated shares reuse it."""
    import time
    from flask import make_response
    hit = _cache.get(key)
    if not hit or time.monotonic() - hit[0] >= OG_SECONDS:
        hit = (time.monotonic(), build())
        _cache.pop(key, None)
        while len(_cache) >= CACHE_ITEMS:
            _cache.pop(next(iter(_cache)), None)
        _cache[key] = hit
    response = make_response(hit[1])
    response.headers['Content-Type'] = 'image/jpeg'
    response.headers['Cache-Control'] = f'public, max-age={OG_SECONDS}'
    response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    return response
