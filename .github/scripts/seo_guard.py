#!/usr/bin/env python3
"""Read-only pre-release regression guard for Boxenstopp static websites.
Run from repo root: python3 .github/scripts/seo_guard.py BASE HEAD
Any protected metadata/routing change requires separate human review.
Existing defects are not silently 'fixed' and don't block unrelated edits.
"""
import argparse
import json
import posixpath
import subprocess
import sys
from collections import Counter
from functools import lru_cache
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree

PROTECTED = {'robots.txt', 'sitemap.xml', '_redirects', '_headers', 'CNAME', '404.html'}


def git(*args):
    return subprocess.check_output(['git', *args], stderr=subprocess.PIPE)


@lru_cache(maxsize=None)
def tree(ref):
    return set(git('ls-tree', '-r', '-z', '--name-only', ref).decode().split('\0')) - {''}


@lru_cache(maxsize=1024)
def read(ref, path):
    return git('show', f'{ref}:{path}').decode('utf-8-sig', errors='strict')


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.metadata = {'canonical': [], 'hreflang': [], 'robots': [], 'base': [], 'lang': []}
        self.links = set()
        self.ld_errors = []
        self.ld = None
        self.feed(source)
        self.close()
        if self.ld is not None:
            self.ld_errors.append('unclosed JSON-LD script')

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        rel = set((a.get('rel') or '').lower().split())
        href = a.get('href') or ''
        if tag == 'html':
            self.metadata['lang'].append(a.get('lang') or '')
        if tag == 'link':
            if 'canonical' in rel:
                self.metadata['canonical'].append(href)
            if 'alternate' in rel and 'hreflang' in a:
                self.metadata['hreflang'].append((a.get('hreflang') or '', href))
        if tag == 'meta' and (a.get('name') or '').lower() in {'robots', 'googlebot', 'bingbot'}:
            self.metadata['robots'].append(((a.get('name') or '').lower(), (a.get('content') or '').lower()))
        if tag == 'base':
            self.metadata['base'].append(href)
        if tag == 'script' and (a.get('type') or '').lower() == 'application/ld+json':
            self.ld = []
        if tag == 'a' and href:
            self.links.add(href)
        if tag in {'img', 'script', 'source', 'video', 'audio'} and a.get('src'):
            self.links.add(a['src'])
        if tag == 'link' and rel.intersection({'stylesheet', 'icon', 'preload'}) and href:
            self.links.add(href)

    def handle_data(self, data):
        if self.ld is not None:
            self.ld.append(data)

    def handle_endtag(self, tag):
        if tag == 'script' and self.ld is not None:
            try:
                json.loads(''.join(self.ld))
            except (ValueError, TypeError):
                self.ld_errors.append('invalid JSON-LD')
            self.ld = None


@lru_cache(maxsize=1024)
def parsed(ref, path):
    return Page(read(ref, path))


def local_target(link, path, host):
    # Cloudflare Pages uses extensionless HTML URLs; don't treat the other site as local.
    if link.startswith(('#', 'mailto:', 'tel:', 'javascript:', 'data:')):
        return None
    page = '/' + (path[:-10] if path.endswith('index.html') else path.removesuffix('.html'))
    try:
        u = urlsplit(urljoin('https://' + host + page, link))
        if u.scheme not in {'http', 'https'} or (u.hostname or '').removeprefix('www.') != host:
            return None
        raw = unquote(u.path)
    except (ValueError, UnicodeError):
        return None
    return posixpath.normpath(raw).lstrip('/') + ('/' if raw.endswith('/') and raw != '/' else '')


def resolves(target, files):
    s = target.rstrip('/')
    if not s or s == '.':
        return 'index.html' in files
    return any(p in files for p in (s, s + '.html', s + '/index.html'))


def broken(page, path, files, host):
    return {t for link in page.links if (t := local_target(link, path, host)) is not None and not resolves(t, files)}


def guard(base, head, host):
    old, new = tree(base), tree(head)
    altered = set(git('diff', '--name-only', '-z', base, head).decode().split('\0')) - {''}
    errors = []
    for p in sorted(altered | (old-new) | (new-old)):
        if posixpath.basename(p) in PROTECTED:
            errors.append(f'{p}: protected routing/indexing file changed; separate review required')
        if p.endswith('.html') and p in old and p not in new:
            errors.append(f'{p}: existing HTML URL removed; separate review required')
    for p in sorted(new):
        if not p.endswith('.html') or (p not in altered and not (old-new)):
            continue
        try:
            after = parsed(head, p)
            before = parsed(base, p) if p in old else None
        except (UnicodeError, ValueError, subprocess.CalledProcessError) as exc:
            errors.append(f'{p}: cannot parse HTML ({type(exc).__name__})')
            continue
        if p in altered:
            if before:
                for name in after.metadata:
                    if Counter(before.metadata[name]) != Counter(after.metadata[name]):
                        errors.append(f'{p}: {name} changed; separate review required')
                if len(after.ld_errors) > len(before.ld_errors):
                    errors.append(f'{p}: new malformed structured data (JSON-LD)')
            else:
                errors.append(f'{p}: new HTML URL; indexability/canonical/language review required')
                if after.ld_errors:
                    errors.append(f'{p}: malformed structured data (JSON-LD)')
        new_broken = broken(after, p, new, host)
        old_broken = broken(before, p, old, host) if before else set()
        for target in sorted(new_broken - old_broken):
            errors.append(f'{p}: new unresolved internal path /{target}')
    for p in sorted(altered & new):
        if posixpath.basename(p) == 'sitemap.xml':
            try:
                ElementTree.fromstring(read(head, p))
            except (ElementTree.ParseError, UnicodeError):
                errors.append(f'{p}: malformed XML')
    return errors, len(altered)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('base')
    ap.add_argument('head')
    ap.add_argument('--host', required=True, choices=['boxenstopp-hn.de', 'gutachter-boxenstopp.de'])
    a = ap.parse_args()
    try:
        errors, count = guard(a.base, a.head, a.host)
    except (subprocess.CalledProcessError, UnicodeError) as exc:
        print(f'CHECK FAILED: Git snapshot or encoding unavailable ({type(exc).__name__})', file=sys.stderr)
        return 2
    for e in errors:
        print('FAIL:', e)
    print(f'{count} changed files; {len(errors)} blocking findings; existing defects not assessed by this regression guard.')
    return int(bool(errors))


if __name__ == '__main__':
    sys.exit(main())
