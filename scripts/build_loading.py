#!/usr/bin/env python3
"""Write each page's loading order, so the words reach the screen first on a slow connection.

On 2G the stylesheets and scripts of the whole page share one slow line with the first screen, and the first
words wait for all of them. data/loading.json lists, for each page:

    critical  style files the first screen needs; they stay in the head and block the first paint
    now       scripts that start as soon as the page is parsed and the first paint has happened (the menu and theme switch)
    later     style files for the rest of the page; added once the first paint has happened
    js        scripts, in their old order; added after the later style files have loaded, so every script
              measures a finished layout

The page itself carries one small inline script that does the adding, and a <noscript> copy of the later
style files for a visitor without JavaScript. Late style files go in before the page's own <style>, as they
always sat before it, so the cascade stays the same.

On a phone or browser with data saver on (navigator.connection.saveData), the duck game scripts (GAME below) are
left out; every other visitor gets the game (owner, 29 Nov).

flockReady: three scripts (motion, duck play, game) start themselves once the page is parsed, after every other script
has run. Loaded late they would start the moment they arrive, before the scripts they rely on, so the loading block
defines window.flockReady(fn), which runs fn after the last script of the page has loaded.

    python3 scripts/build_loading.py --init   read the pages as they are now and write data/loading.json
    python3 scripts/build_loading.py          rewrite the loading block in every listed page
    python3 scripts/build_loading.py --check  exit 1 if any page differs from data/loading.json

The site has no build step, so the generated HTML is committed. Standard library only.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'data', 'loading.json')
PAGES = ('index.html', 'about/index.html', 'how/index.html', 'now/index.html', 'privacy/index.html')
ALL = PAGES + tuple('pt/' + p for p in PAGES)
START, END = '<!-- loading:start -->', '<!-- loading:end -->'
TSTART, TEND = '<!-- theme:start -->', '<!-- theme:end -->'
# The duck game scripts: left out when the visitor has data saver on.
GAME = r'/js/(flock-duck|flock-lines|flock-lines-pt|flock-events-\d|flock-game)\.js'
# Style files the first screen needs, found by blocking each file in turn and comparing the first screen
# (390 and 1280 px) with the full page. How and Privacy add the duck pill; How adds the circle.
CRITICAL = {'nav.css', 'bonzi-footer.css', 'bonzi-design.css', 'motion.css'}
CRITICAL_EXTRA = {'how/index.html': {'flock-duck-play.css', 'flock-circle.css'}, 'privacy/index.html': {'flock-duck-play.css'}}

REDIRECT = """<script>
        /* A visitor who chose Portuguese, or whose browser is Portuguese, goes to the Portuguese page before anything else downloads (the rule of js/nav-loader.js, which stays the fallback). */
        (function () { var l = location, s = null, r = document.referrer || ''; try { s = localStorage.getItem('flock-lang'); } catch (e) {} if ((s === 'pt' || (!s && (navigator.language || '').toLowerCase().indexOf('pt') === 0)) && r.indexOf(l.origin + '/pt/') !== 0) { try { localStorage.setItem('flock-lang', 'pt'); } catch (e) {} l.replace('/pt' + l.pathname + l.search + l.hash); } })();
    </script>"""
THEME = '<script>try{if(localStorage.getItem("bonzi_theme")==="dark")document.body.classList.add("dark-mode")}catch(e){}</script>'

LOADER = """<script>
        /* Words first: once the first paint has happened and the page is parsed, the menu script and the later style files are added, then the other scripts. */
        (function () {
            var d = document, L = %s, c = navigator.connection, started = 0;
            var skip = !!(c && c.saveData), game = new RegExp(%s);
            if (skip) d.documentElement.classList.add('no-game');
            function addCss(done) {
                var left = L.css.length, at = d.head.getElementsByTagName('style')[0] || null;
                if (!left) return done();
                L.css.forEach(function (h) {
                    var l = d.createElement('link'); l.rel = 'stylesheet'; l.href = h;
                    l.onload = l.onerror = function () { if (--left === 0) done(); };
                    d.head.insertBefore(l, at);
                });
            }
            /* js/flock-motion.js, flock-duck-play.js and flock-game.js used to start when the page was parsed, after every
               script had run. flockReady gives them the same moment: it calls them once the last script has loaded. */
            var queue = [], ran = false;
            window.flockReady = function (f) { if (ran) f(); else queue.push(f); };
            function addJs(list, done) {
                var todo = list.filter(function (u) { return !(skip && game.test(u)); }), left = todo.length;
                if (!left) return done && done();
                todo.forEach(function (u) {
                    var s = d.createElement('script'); s.src = u; s.async = false;
                    s.onload = s.onerror = function () { if (--left === 0 && done) done(); };
                    d.body.appendChild(s);
                });
            }
            function ready() { ran = true; queue.splice(0).forEach(function (f) { try { f(); } catch (e) { if (window.console) console.error(e); } }); }
            function go() {
                if (started++) return;
                function run() { addJs(L.now); addCss(function () { addJs(L.js, ready); }); }
                if (d.readyState === 'loading') d.addEventListener('DOMContentLoaded', run); else run();
            }
            var seen = false;
            try {
                new PerformanceObserver(function (list, o) {
                    list.getEntries().forEach(function (e) { if (e.name === 'first-contentful-paint') { seen = true; o.disconnect(); setTimeout(go, 0); } });
                }).observe({ type: 'paint', buffered: true });
            } catch (e) {}
            window.addEventListener('load', function () { setTimeout(go, seen ? 0 : 50); });
        })();
    </script>"""


def read(path):
    with open(os.path.join(ROOT, path), encoding='utf-8') as f:
        return f.read()


def head_of(text):
    a, b = text.index('<head>'), text.index('</head>')
    return a, b


def init():
    spec = {}
    for page in ALL:
        text = read(page)
        a, b = head_of(text)
        head = text[a:b]
        links = re.findall(r'<link rel="stylesheet" href="([^"]+)">', head)
        scripts = re.findall(r'<script src="([^"]+)" defer></script>', head)
        loader = re.search(r'<script>\s*/\* The duck game.*?</script>', head, re.S)
        if loader:
            scripts += re.findall(r'"(/js/[^"]+)"', loader.group(0))
        extra = CRITICAL | CRITICAL_EXTRA.get(page.replace('pt/', ''), set())
        name = lambda u: u.split('?')[0].rsplit('/', 1)[1]
        spec[page] = {
            'critical': [u for u in links if name(u) in extra],
            'now': [u for u in scripts if name(u) == 'nav-loader.js'],
            'later': [u for u in links if name(u) not in extra],
            'js': [u for u in scripts if name(u) != 'nav-loader.js'],
        }
    with open(DATA, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(spec, f, indent=1)
        f.write('\n')
    print('wrote data/loading.json for %d pages' % len(spec))


def block(entry, page):
    pad = '    '
    lines = [START]
    if not page.startswith('pt/'):
        lines.append(pad + REDIRECT)
    lines += [pad + '<link rel="stylesheet" href="%s">' % u for u in entry['critical']]
    if entry['later']:
        lines.append(pad + '<noscript>' + ''.join('<link rel="stylesheet" href="%s">' % u for u in entry['later']) + '</noscript>')
    lines.append(pad + LOADER % (json.dumps({'css': entry['later'], 'now': entry['now'], 'js': entry['js']}, separators=(',', ':')), json.dumps(GAME)))
    lines.append(pad + END)
    return '\n'.join(lines)


def build(page, entry):
    text = read(page)
    a, b = head_of(text)
    head = text[a:b]
    if START in head:
        s, e = head.index(START), head.index(END) + len(END)
        # the block starts at the line's indent
        s = head.rfind('\n', 0, s) + 1
        head = head[:s] + '@@LOADING@@' + head[e:]
    else:
        first = re.search(r'[ \t]*<link rel="stylesheet" href="[^"]+">\n', head)
        removable = [r'[ \t]*<link rel="stylesheet" href="[^"]+">\n', r'[ \t]*<script src="[^"]+" defer></script>\n',
                     r'[ \t]*<script>\s*/\* The duck game.*?</script>\n']
        head = head[:first.start()] + '@@LOADING@@\n' + head[first.start():]
        for pat in removable:
            head = re.sub(pat, '', head, flags=re.S)
    head = head.replace('@@LOADING@@', block(entry, page), 1)
    text = text[:a] + head + text[b:]
    # the saved dark theme is set as the body opens, so the page is never drawn light first
    text = re.sub(r'\n?[ \t]*' + re.escape(TSTART) + r'.*?' + re.escape(TEND), '', text, flags=re.S)
    return re.sub(r'(<body[^>]*>)', lambda m: m.group(1) + '\n    ' + TSTART + THEME + TEND, text, count=1)


def main():
    args = sys.argv[1:]
    if '--init' in args:
        return init()
    spec = json.load(open(DATA, encoding='utf-8'))
    stale = []
    for page in ALL:
        new = build(page, spec[page])
        if new == read(page):
            continue
        stale.append(page)
        if '--check' not in args:
            with open(os.path.join(ROOT, page), 'w', encoding='utf-8', newline='\n') as f:
                f.write(new)
    if '--check' in args:
        if stale:
            print('loading block differs from data/loading.json: ' + ', '.join(stale))
            return 1
        print('checked %d pages, 0 changed' % len(ALL))
        return 0
    print('wrote %d pages, %d changed' % (len(ALL), len(stale)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
