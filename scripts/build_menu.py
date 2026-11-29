#!/usr/bin/env python3
"""Write the menu from includes/ into every page that has a menu slot.

On a slow connection a menu fetched by a script arrives seconds after the words, and without JavaScript it
never arrives. This puts it in the page itself. includes/ stays the only place to edit the menu. The site
has no build step, so the generated HTML is committed.

    python3 scripts/build_menu.py          rewrite the menu in every page
    python3 scripts/build_menu.py --check  exit 1 if any page differs from includes/

Standard library only.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ('index.html', 'about/index.html', 'how/index.html', 'now/index.html', 'privacy/index.html')
ALL = PAGES + tuple('pt/' + p for p in PAGES) + ('404.html',)
SLOTS = (('nav-container', 'nav', 'nav.html'), ('mobile-menu-container', 'div', 'mobile-menu.html'))
# Without JavaScript the phone menu button cannot open anything, so the menu shows as a row of links under the logo.
NOSCRIPT = ('<noscript><style>@media (max-width:1200px){.hamburger,.theme-toggle,.mobile-menu .mobile-lang{display:none}'
            '#mobile-menu-container .mobile-menu{display:flex;position:static;flex-direction:row;flex-wrap:wrap;'
            'align-items:center;gap:0 16px;padding:0 16px 4px;border-bottom:1px solid rgba(0,0,0,.08)}'
            '#mobile-menu-container .mobile-menu a{display:inline-flex;align-items:center;min-height:44px;'
            'border-bottom:0;padding:0 2px;font-size:16px}'
            '#mobile-menu-container .mobile-menu a[target="_blank"]{min-height:44px;margin:4px 0;padding:0 14px;'
            'border-radius:6px;background:var(--purple);color:#fff;font-weight:750;font-size:14px}'
            '#mobile-menu-container .mobile-menu a:focus-visible{outline:3px solid var(--sun,#FED801);outline-offset:2px}}'
            '</style></noscript>')


def read(path):
    with open(os.path.join(ROOT, path), encoding='utf-8') as f:
        return f.read()


def menu(page, filename):
    """The include for this page, with the current page and language marked as js/nav-loader.js marks them."""
    pt = page.startswith('pt/')
    text = read(('includes/pt/' if pt else 'includes/') + filename)
    text = re.sub(r'[ \t]*<!--.*?-->\n?', '', text, flags=re.S).strip()
    if page == '404.html':
        # The 404 page answers any missing address. Without JavaScript its flags lead to the home page of each
        # language; with JavaScript js/nav-loader.js points them at the same address in the other language.
        base, key = '', None
    else:
        base = (page[3:] if pt else page)[:-len('index.html')]  # '' for home, 'how/' and so on
        key = base.rstrip('/') or 'intro'
    if key:
        marker = 'data-nav="%s"' % key

        def activate(m):
            tag = m.group(0)
            if marker not in tag:
                return tag
            if 'class="' in tag:
                return tag.replace('class="', 'class="active ', 1)
            return tag.replace(marker, 'class="active" ' + marker)
        text = re.sub(r'<a\b[^>]*>', activate, text)

    def flag(m):
        tag, lang = m.group(0), m.group(1)
        href = ('/pt/' if lang == 'pt' else '/') + base
        tag = re.sub(r'href="[^"]*"', 'href="%s"' % href, tag)
        if (lang == 'pt') == pt:
            tag = tag.replace('class="nav-flag"', 'class="nav-flag is-current" aria-current="true"')
        return tag
    text = re.sub(r'<a\b[^>]*class="nav-flag"[^>]*data-lang="(en|pt)"[^>]*>', flag, text)
    # A closed phone menu is display:none, which already hides it from screen readers, and js/nav-loader.js sets
    # aria-hidden when the menu opens or closes. Without JavaScript the menu is visible, so it must not say hidden.
    return text.replace('<div class="mobile-menu" id="mobile-menu" aria-hidden="true">', '<div class="mobile-menu" id="mobile-menu">')


def build(page):
    text = read(page)
    for slot, tag, filename in SLOTS:
        body = menu(page, filename)
        if slot == 'mobile-menu-container':
            body += '\n' + NOSCRIPT
        pattern = re.compile(r'(<%s id="%s">)(?:<!-- menu:start -->.*?<!-- menu:end -->)?(</%s>)' % (tag, slot, tag), re.S)
        block = '<!-- menu:start -->\n%s\n<!-- menu:end -->' % body
        text, n = pattern.subn(lambda m: m.group(1) + block + m.group(2), text)
        if n != 1:
            raise SystemExit('%s: expected one menu slot #%s, found %d' % (page, slot, n))
    return text


def main():
    check = '--check' in sys.argv[1:]
    stale = []
    for page in ALL:
        new = build(page)
        if new == read(page):
            continue
        stale.append(page)
        if not check:
            with open(os.path.join(ROOT, page), 'w', encoding='utf-8', newline='\n') as f:
                f.write(new)
    if check and stale:
        print('menu differs from includes/: ' + ', '.join(stale))
        return 1
    print(('checked' if check else 'wrote') + ' %d pages, %d changed' % (len(ALL), len(stale)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
