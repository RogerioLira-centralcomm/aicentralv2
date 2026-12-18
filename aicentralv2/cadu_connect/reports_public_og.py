"""Preview images (og:image) of the public links: drawn on request from the same aggregates the pages show.

1200x630 PNG. The flow card draws a miniature of the monitored flow with its connections and visits on them; the
Ao vivo card shows who is on the site now and the busiest pages with their screens. Nothing a page would not show.
"""
import io
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1200, 630
INK, TEXT, MUTED, LINE, SOFT = (16, 24, 40), (52, 64, 84), (102, 112, 133), (234, 236, 240), (249, 250, 251)
BLUE, GREEN, AMBER, GREY = (37, 84, 235), (18, 183, 106), (181, 71, 8), (152, 162, 179)
FONTS = Path(__file__).resolve().parent.parent / 'static' / 'fonts' / 'brand'


def _font(size, bold=False):
    try:
        return ImageFont.truetype(str(FONTS / ('Inter-Bold.ttf' if bold else 'Inter-Regular.ttf')), size)
    except OSError:
        return ImageFont.load_default()


def _number(value):
    return '–' if value is None else f'{int(value):,}'.replace(',', '.')


def _fit(draw, text, font, width):
    """Cut the text with an ellipsis so it fits the width."""
    text = text or ''
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + '…', font=font) > width:
        text = text[:-1]
    return text.rstrip() + '…'


def _wrap(draw, text, font, width, lines):
    words, out, current = (text or '').split(), [], ''
    for word in words:
        trial = f'{current} {word}'.strip()
        if draw.textlength(trial, font=font) <= width:
            current = trial
        else:
            out.append(current)
            current = word
    out.append(current)
    out = [line for line in out if line]
    if len(out) > lines:
        out = out[:lines]
        out[-1] = _fit(draw, out[-1] + ' …', font, width)
    return out


def _canvas():
    image = Image.new('RGB', (W, H), (255, 255, 255))
    draw = ImageDraw.Draw(image, 'RGBA')
    for x in range(0, W, 24):                                  # the canvas' dotted grid
        for y in range(0, H, 24):
            draw.point((x, y), fill=(228, 231, 236))
    return image, draw


def _header(draw, kicker, title, subtitle, live=True, width=W - 112, size=46):
    x = 56
    if live:
        draw.ellipse((x, 56, x + 14, 70), fill=GREEN)
        draw.ellipse((x - 5, 51, x + 19, 75), outline=(18, 183, 106, 90), width=3)
        x += 28
    draw.text((x, 50), kicker.upper(), font=_font(19, True), fill=GREEN if live else MUTED)
    y = 88
    for line in _wrap(draw, title, _font(size, True), width, 3 if width < W - 112 else 2):
        draw.text((56, y), line, font=_font(size, True), fill=INK)
        y += round(size * 1.22)
    if subtitle:
        draw.text((56, y + 4), _fit(draw, subtitle, _font(24), width), font=_font(24), fill=MUTED)
        y += 36
    return y + 14


def _chips(draw, y, items, stack=False):
    x = 56
    for value, label in items:
        big, small = _font(28, True), _font(20)
        width = draw.textlength(value, font=big) + 10 + draw.textlength(label, font=small) + 40
        draw.rounded_rectangle((x, y, x + width, y + 50), radius=25, fill=(255, 255, 255), outline=(208, 213, 221), width=2)
        draw.text((x + 20, y + 9), value, font=big, fill=INK)
        draw.text((x + 20 + draw.textlength(value, font=big) + 10, y + 15), label, font=small, fill=MUTED)
        if stack:
            y += 62
        else:
            x += width + 12
    return y - 12 if stack else y + 50


def _footer(draw, image):
    text = 'Super Tag · Centralcomm'
    font = _font(20, True)
    width = draw.textlength(text, font=font)
    draw.rounded_rectangle((W - width - 92, H - 62, W - 40, H - 22), radius=20, fill=INK)
    draw.text((W - width - 66, H - 53), text, font=font, fill=(255, 255, 255))


def _png(image):
    buffer = io.BytesIO()
    image.save(buffer, format='PNG', optimize=True)
    return buffer.getvalue()


def _shot(path, size):
    """The first screen of a page capture, cropped to the box's proportion."""
    try:
        with Image.open(path) as source:
            ratio = size[1] / size[0]
            top = source.crop((0, 0, source.width, min(source.height, round(source.width * ratio))))
            return top.convert('RGB').resize(size, Image.LANCZOS)
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------------------------------------- flow

def _height(node):
    if node['type'] == 'source':
        return 54
    return 261 if node.get('image') else (124 if node['type'] == 'page' else 100)


def _width(node):
    return 210 if node['type'] == 'source' else 220


def flow_layout(nodes):
    """The public page's layout: origins in one tight column, cards of a column never covering each other."""
    pos = {node['id']: [node['x'], node['y']] for node in nodes}
    sources = sorted((node for node in nodes if node['type'] == 'source'), key=lambda node: node['y'])
    if sources:
        x = min(node['x'] for node in sources)
        total = sum(_height(node) for node in sources) + 10 * (len(sources) - 1)
        y = sum(node['y'] for node in sources) / len(sources) - total / 2
        for node in sources:
            pos[node['id']] = [x, y]
            y += _height(node) + 10
    columns = []
    for node in sorted((node for node in nodes if node['type'] != 'source'), key=lambda node: node['x']):
        column = next((column for column in columns if abs(column['x'] - node['x']) <= 140), None)
        if column:
            column['items'].append(node)
        else:
            columns.append({'x': node['x'], 'items': [node]})
    for column in columns:
        bottom = -math.inf
        for node in sorted(column['items'], key=lambda node: node['y']):
            y = max(node['y'], bottom + 34)
            pos[node['id']] = [node['x'], y]
            bottom = y + _height(node)
    return pos


def _bezier(a, b, steps=40):
    bend = max(40, abs(b[0] - a[0]) / 2)
    c1, c2 = (a[0] + bend, a[1]), (b[0] - bend, b[1])
    points = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        points.append((u ** 3 * a[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * b[0],
                       u ** 3 * a[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * b[1]))
    return points


def flow_card(view, screens=None):
    """og:image of a flow link. `screens` maps node id to the path of its page capture."""
    screens = screens or {}
    image, draw = _canvas()
    flow = view.get('flow') or {}
    totals = view.get('totals') or {}
    # Text on the left, the map on the right at full height: a flow is as tall as it is wide.
    top = _header(draw, 'Fluxo monitorado', flow.get('name') or 'Fluxo', flow.get('host'), width=440, size=38)
    if totals.get('arrived') is not None:
        chips = [(_number(totals['arrived']), f"chegaram em {view.get('period_days') or 30} dias")]
        if totals.get('pages_per_session') is not None:
            chips.append((f"{float(totals['pages_per_session']):.1f}".replace('.', ','), 'páginas por visita'))
        if totals.get('converted'):
            chips.append((_number(totals['converted']), 'converteram'))
        _chips(draw, top + 6, chips, stack=True)
    nodes = view.get('nodes') or []
    if not nodes:
        _footer(draw, image)
        return _png(image)
    # The map fills the space left, below the title and above the footer.
    box = (540, 36, W - 36, H - 80)
    pos = flow_layout(nodes)
    min_x = min(pos[n['id']][0] for n in nodes)
    min_y = min(pos[n['id']][1] for n in nodes)
    max_x = max(pos[n['id']][0] + _width(n) for n in nodes)
    max_y = max(pos[n['id']][1] + _height(n) for n in nodes)
    scale = min((box[2] - box[0]) / (max_x - min_x), (box[3] - box[1]) / (max_y - min_y), 0.9)
    off_x = box[0] + ((box[2] - box[0]) - (max_x - min_x) * scale) / 2 - min_x * scale
    off_y = box[1] + ((box[3] - box[1]) - (max_y - min_y) * scale) / 2 - min_y * scale

    def at(x, y):
        return off_x + x * scale, off_y + y * scale

    by_id = {node['id']: node for node in nodes}
    edges = [edge for edge in view.get('edges') or [] if edge['from'] in by_id and edge['to'] in by_id]
    busiest = max([1] + [edge.get('sessions') or 0 for edge in edges])
    paths = []
    for edge in edges:
        a, b = by_id[edge['from']], by_id[edge['to']]
        start = at(pos[a['id']][0] + _width(a), pos[a['id']][1] + _height(a) / 2)
        end = at(pos[b['id']][0], pos[b['id']][1] + _height(b) / 2)
        points = _bezier(start, end)
        sessions = edge.get('sessions') or 0
        if sessions > 0:
            width = max(1, round((1.4 + 7 * math.sqrt(sessions / busiest)) * scale * 1.4))
            draw.line(points, fill=(37, 84, 235, 120), width=width, joint='curve')
            paths.append((points, sessions))
        else:
            for i in range(0, len(points) - 1, 2):
                draw.line(points[i:i + 2], fill=GREY + (200,), width=1)
    radius = max(3, min(6, 9 * scale))
    for points, sessions in paths:
        count = max(1, min(10, round(10 * math.sqrt(sessions / busiest))))
        for i in range(count):
            x, y = points[min(len(points) - 1, round((i + 0.5) / count * (len(points) - 1)))]
            draw.ellipse((x - radius - 1.5, y - radius - 1.5, x + radius + 1.5, y + radius + 1.5), fill=(255, 255, 255))
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=BLUE)
    title_font, number_font = _font(max(10, round(26 * scale)), True), _font(max(11, round(30 * scale)), True)
    for node in nodes:
        x0, y0 = at(*pos[node['id']])
        x1, y1 = at(pos[node['id']][0] + _width(node), pos[node['id']][1] + _height(node))
        planned = node.get('planned')
        draw.rounded_rectangle((x0, y0, x1, y1), radius=max(3, round(12 * scale)), fill=(255, 255, 255),
                               outline=(GREY if planned else (208, 213, 221)), width=1)
        inner = max(3, round(8 * scale))
        text_top = y0 + inner
        if node.get('image') and node['id'] in screens:
            shot_h = round(137 * scale)
            shot = _shot(screens[node['id']], (max(1, round(x1 - x0) - 2), max(1, shot_h)))
            if shot:
                image.paste(shot, (round(x0) + 1, round(y0) + 1))
            text_top = y0 + shot_h + inner
        label = node.get('title') or node.get('path') or ''
        if node['type'] == 'source':
            # An origin is one line: its name, and its visits on the right.
            count = _number(node.get('sessions')) if node.get('sessions') is not None else ''
            room = x1 - x0 - 2 * inner - (draw.textlength(count, font=title_font) + 4 if count else 0)
            middle = (y0 + y1) / 2 - title_font.size * .6
            draw.text((x0 + inner, middle), _fit(draw, label, title_font, room), font=title_font, fill=INK)
            if count:
                draw.text((x1 - inner - draw.textlength(count, font=title_font), middle), count, font=title_font, fill=BLUE)
            continue
        draw.text((x0 + inner, text_top), _fit(draw, label, title_font, x1 - x0 - 2 * inner),
                  font=title_font, fill=INK if not planned else MUTED)
        if node.get('sessions') is not None and not planned and text_top + title_font.size + 4 + number_font.size <= y1:
            draw.text((x0 + inner, text_top + title_font.size + 3), _number(node['sessions']), font=number_font, fill=BLUE)
    _footer(draw, image)
    return _png(image)


# ------------------------------------------------------------------------------------------------- Ao vivo

def live_card(view, label, host, screens=None):
    """og:image of an Ao vivo link: who is on the site now and the busiest pages. `screens` maps page name to a capture."""
    screens = screens or {}
    image, draw = _canvas()
    totals = view.get('totals') or {}
    top = _header(draw, 'Ao vivo agora', label or host, host if label and label != host else None)
    chips = [(_number(totals.get('active')), 'online agora'), (_number(totals.get('people')), 'pessoas em 30 min')]
    if totals.get('with_signal'):
        chips.append((_number(totals['with_signal']), 'com sinal de conversão'))
    top = _chips(draw, top, chips) + 26
    pages = (view.get('pages') or [])[:4]
    if pages:
        gap, width = 20, (W - 112 - 20 * 3) // 4
        height = H - 74 - top
        for index, page in enumerate(pages):
            x = 56 + index * (width + gap)
            draw.rounded_rectangle((x, top, x + width, top + height), radius=14, fill=SOFT, outline=LINE, width=2)
            shot_h = max(40, height - 76)
            shot = _shot(screens[page['name']], (width - 4, shot_h)) if page.get('name') in screens else None
            if shot:
                image.paste(shot, (x + 2, top + 2))
            else:
                draw.rectangle((x + 2, top + 2, x + width - 2, top + shot_h), fill=(242, 244, 247))
            draw.text((x + 14, top + shot_h + 12), _fit(draw, page.get('name') or '', _font(20, True), width - 28), font=_font(20, True), fill=INK)
            people = page.get('people') or 0
            draw.text((x + 14, top + shot_h + 40), f"{_number(people)} {'pessoa' if people == 1 else 'pessoas'} agora",
                      font=_font(18), fill=MUTED)
    else:
        draw.text((56, top + 20), 'Acompanhe quem está no site, de onde vem e o que faz.', font=_font(26), fill=TEXT)
    _footer(draw, image)
    return _png(image)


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


_png_cache = {}


def cached_png(key, seconds, build):
    """One picture per link every `seconds`; crawlers and repeated shares reuse it."""
    import time
    hit = _png_cache.get(key)
    if hit and time.monotonic() - hit[0] < seconds:
        return hit[1]
    body = build()
    _png_cache[key] = (time.monotonic(), body)
    return body


def png_response(body, seconds):
    from flask import make_response
    response = make_response(body)
    response.headers['Content-Type'] = 'image/png'
    response.headers['Cache-Control'] = f'public, max-age={seconds}'
    response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    return response
