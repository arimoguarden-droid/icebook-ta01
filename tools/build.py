#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Сборка HTML и PDF из Markdown-исходника досье ICEBOOK TA01.

Использование (из корня репозитория):
    python3 tools/build.py                 # найти dossier-v*.md, собрать docs/index.html + docs/report-*.pdf
    python3 tools/build.py --no-pdf        # только HTML
    python3 tools/build.py --src dossier-v2.5.md --out docs/index.html

Что делает:
  * markdown -> HTML (таблицы, код, html-блоки);
  * цитаты -> жёлто-синие «боксы» с заголовком <span class="t">;
  * одинокий курсив -> примечание (p.note), одинокий жирный -> подзаголовок (p.subh);
  * ✔ ⚠ ✘ -> цветные метки .tag;
  * картинки встраиваются в HTML как data:URI (файл самодостаточен);
  * шапка (до первого ---) оборачивается в <div class="cover">;
  * CSS берётся из tools/style.css;
  * PDF — через headless Chrome/Chromium, если он есть.
"""
import base64
import glob
import io
import os
import re
import shutil
import subprocess
import sys

import markdown

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSS_PATH = os.path.join(ROOT, 'tools', 'style.css')


def die(msg):
    print('ОШИБКА:', msg, file=sys.stderr)
    sys.exit(1)


def parse_args(argv):
    a = {'src': None, 'out': None, 'pdf': True, 'embed': True}
    i = 0
    while i < len(argv):
        k = argv[i]
        if k == '--src':
            a['src'] = argv[i + 1]; i += 2
        elif k == '--out':
            a['out'] = argv[i + 1]; i += 2
        elif k == '--no-pdf':
            a['pdf'] = False; i += 1
        elif k == '--no-embed':
            a['embed'] = False; i += 1
        elif k in ('-h', '--help'):
            print(__doc__); sys.exit(0)
        else:
            die('неизвестный аргумент: ' + k)
    return a


def pick_src():
    cands = sorted(glob.glob(os.path.join(ROOT, 'dossier-v*.md')))
    if not cands:
        die('не найден dossier-v*.md в ' + ROOT)
    return cands[-1]


def data_uri(path):
    p = os.path.join(ROOT, path)
    if not os.path.exists(p):
        print('!! нет файла', p)
        return path
    b = io.open(p, 'rb').read()
    ext = 'png' if p.lower().endswith('.png') else 'jpeg'
    return 'data:image/%s;base64,%s' % (ext, base64.b64encode(b).decode())


def fig(m):
    alt, src = m.group(1), m.group(2)
    if src.startswith('data:') is False:
        src = data_uri(src)
    return '<figure><img src="%s" alt="%s"></figure>' % (src, alt)


def tagify_text(m):
    s = m.group(0)
    s = s.replace('✔', '<span class="tag t-ok">✔</span>')
    s = s.replace('✘', '<span class="tag t-bad">✘</span>')
    s = s.replace('⚠', '<span class="tag t-w">⚠</span>')
    return s


def build(src, out, do_pdf=True, embed=True):
    raw = io.open(src, encoding='utf-8').read()

    ver, date = '', ''
    m = re.search(r'\*\*Версия:\*\*\s*([0-9.]+)\s*·?\s*([0-9.]*)', raw)
    if m:
        ver, date = m.group(1), m.group(2)

    html_body = markdown.markdown(
        raw,
        extensions=['tables', 'fenced_code', 'sane_lists', 'md_in_html'],
    )

    # --- шапка -> cover ---
    i = html_body.find('<hr />')
    if i > 0:
        head, rest = html_body[:i], html_body[i + len('<hr />'):]
    else:
        head, rest = '', html_body
    head = re.sub(r'<h2>(.*?)</h2>', r'<div class="kicker">\1</div>', head, count=1, flags=re.S)
    head = '<div class="cover">' + head + '</div>'
    html_body = head + rest

    # --- картинки -> figure + data:URI ---
    if embed:
        # снять <p> вокруг одиночной картинки, затем каждую картинку -> <figure> с data:URI
        html_body = re.sub(r'<p>\s*(<img [^>]*?>)\s*</p>', r'\1', html_body)
        html_body = re.sub(r'<img alt="([^"]*)" src="([^"]*)"\s*/?>', fig, html_body)

    # --- подпись сразу после figure -> figcaption ---
    def absorb_cap(m):
        return m.group(1).replace('</figure>', '<figcaption>%s</figcaption></figure>' % m.group(2), 1)
    html_body = re.sub(r'(<figure>.*?</figure>)\s*<p><em>(.*?)</em></p>', absorb_cap, html_body, flags=re.S)

    # --- цитаты -> боксы ---
    def boxify(m):
        inner = m.group(1)
        bcls = ''
        mc = re.search(r'<!--\s*box:(ok|warn|bad)\s*-->', inner)
        if mc:
            bcls = ' ' + mc.group(1)
            inner = re.sub(r'\s*<!--\s*box:(?:ok|warn|bad)\s*-->\s*', '', inner, count=1)
        inner = re.sub(r'^\s*<p><strong>(.+?)</strong></p>',
                       r'<span class="t">\1</span>', inner, count=1)
        return '<div class="box flow%s">' % bcls + inner + '</div>'
    html_body = re.sub(r'<blockquote>(.*?)</blockquote>', boxify, html_body, flags=re.S)

    # --- одинокий курсив -> примечание, одинокий жирный -> подзаголовок ---
    html_body = re.sub(r'<p><em>(.*?)</em></p>',
                       lambda m: '<p class="note">%s</p>' % m.group(1), html_body, flags=re.S)
    html_body = re.sub(r'<p><strong>([^<]{1,160})</strong></p>',
                       r'<p class="subh"><strong>\1</strong></p>', html_body)

    # --- статусные метки (только в тексте, не в тегах) ---
    html_body = re.sub(r'(?<=>)[^<]+(?=<)', tagify_text, html_body)

    # --- цены не рвать ---
    html_body = re.sub(r'\d[\d\s\u00a0]*[–—-]\s*\d[\d\s\u00a0]*\s*₽',
                       lambda m: '<span class="nw">%s</span>' % m.group(0), html_body)
    html_body = re.sub(r'(?<![\w>])\d[\d\s\u00a0]*\s*₽',
                       lambda m: '<span class="nw">%s</span>' % m.group(0), html_body)

    # --- CSS ---
    css = io.open(CSS_PATH, encoding='utf-8').read()

    title = 'ICEBOOK TA01 (TOPC TA1) — досье %s' % (ver or '')
    out_html = ('<!DOCTYPE html>\n<html lang="ru">\n<head>\n<meta charset="utf-8">\n'
                '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
                '<title>%s</title>\n<style>%s</style>\n</head>\n<body>\n<div class="wrap">\n'
                % (title, css)) + html_body + '\n</div>\n</body>\n</html>\n'

    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    io.open(out, 'w', encoding='utf-8').write(out_html)
    print('html:', out, round(len(out_html) / 1e6, 2), 'МБ')

    if do_pdf:
        stem = os.path.splitext(out)[0]
        # docs/index.html -> docs/report.pdf (постоянное имя для ссылок с форума)
        pdf = os.path.join(os.path.dirname(stem), 'report.pdf') if os.path.basename(stem) == 'index' else stem + '.pdf'
        chrome = None
        for c in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'):
            chrome = shutil.which(c)
            if chrome:
                break
        if not chrome:
            print('Chrome/Chromium не найден — PDF пропущен')
            return out, None
        subprocess.run([chrome, '--headless=new', '--disable-gpu', '--no-sandbox',
                        '--print-to-pdf=' + pdf, '--no-pdf-header-footer',
                        '--virtual-time-budget=20000', os.path.abspath(out)],
                       check=True, capture_output=True)
        d = open(pdf, 'rb').read()
        print('pdf:', pdf, 'страниц:', d.count(b'/Type /Page') - d.count(b'/Type /Pages'),
              'МБ:', round(len(d) / 1e6, 2))
        return out, pdf
    return out, None


def main():
    a = parse_args(sys.argv[1:])
    src = a['src'] or pick_src()
    if not os.path.isabs(src):
        src = os.path.join(ROOT, src)
    out = a['out'] or os.path.join(ROOT, 'docs', 'index.html')
    if not os.path.isabs(out):
        out = os.path.join(ROOT, out)
    build(src, out, do_pdf=a['pdf'], embed=a['embed'])


if __name__ == '__main__':
    main()
