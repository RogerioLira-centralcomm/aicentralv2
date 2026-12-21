"""Conta as palavras visíveis de cada tela de uma apresentação e aponta as que passam do limite.

Uso: python .claude/skills/apresentacao-interativa/scripts/contar_palavras.py <template.html> [--limite 30]

Uma tela pode ter limite próprio com data-limite (abertura, números e diagrama: até 40).

Conta o texto dentro de cada <section class="tela ...">, sem .fonte, .nota, <script>, <style> e tags Jinja.
Num trecho horizontal (data-horizontal), conta cada .cartao ou .marco como uma tela.
Sai com código 1 se alguma tela passar do limite.
"""
import re
import sys
from html.parser import HTMLParser

SKIP_CLASSES = {'fonte', 'nota', 'gaveta', 'sr-only'}
SKIP_TAGS = {'script', 'style', 'template'}
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}


class Telas(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []  # (tag, kind) where kind in {'tela', 'cartao', 'skip', None}
        self.units = []  # [name, words, limit]
        self.current = None

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            return
        attrs = dict(attrs)
        classes = set((attrs.get('class') or '').split())
        kind = None
        if tag in SKIP_TAGS or classes & SKIP_CLASSES or 'aria-hidden' in attrs and attrs['aria-hidden'] == 'true':
            kind = 'skip'
        elif tag == 'section' and 'tela' in classes:
            kind = 'tela'
            if 'data-horizontal' not in attrs:
                self.units.append([attrs.get('data-tela') or f'tela {len(self.units) + 1}', 0, attrs.get('data-limite')])
                self.current = self.units[-1]
            else:
                self.current = None
        elif classes & {'cartao', 'marco'}:
            kind = 'cartao'
            self.units.append([attrs.get('data-tela') or f'cartão {len(self.units) + 1}', 0, attrs.get('data-limite')])
            self.current = self.units[-1]
        self.stack.append((tag, kind))

    def handle_endtag(self, tag):
        while self.stack:
            open_tag, kind = self.stack.pop()
            if kind in ('tela', 'cartao'):
                self.current = None
                # A card closing inside a horizontal section returns to "no unit" until the next card.
            if open_tag == tag:
                break

    def handle_data(self, data):
        if self.current is None or any(kind == 'skip' for _, kind in self.stack):
            return
        self.current[1] += len(re.findall(r"[\wÀ-ÿ%$€.,+-]*\w[\wÀ-ÿ%$€.,+-]*", data))


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    limit = 30
    if '--limite' in argv:
        limit = int(argv[argv.index('--limite') + 1])
    source = open(argv[0], encoding='utf-8').read()
    source = re.sub(r'{#.*?#}|{%.*?%}|{{.*?}}', ' ', source, flags=re.S)
    parser = Telas()
    parser.feed(source)
    over = 0
    for name, words, own in parser.units:
        cap = min(int(own), 40) if own else limit
        flag = f'  <-- acima do limite ({cap})' if words > cap else ''
        over += bool(flag)
        print(f'{words:4d}  {name}{flag}')
    print(f'\n{len(parser.units)} telas/cartões, {sum(u[1] for u in parser.units)} palavras, {over} acima do limite.')
    return 1 if over else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
