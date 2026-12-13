"""Validate the exact Phase B host-only candidate without contacting any service."""
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path

from build import LEGACY_ORIGIN, PHASE_B_BASE, PHASE_B_ORIGIN, ROOT, phase_b_preserved_lastmods


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def check(baseline):
    assert git('rev-parse', baseline).decode().strip() == PHASE_B_BASE
    legacy, apex = LEGACY_ORIGIN.encode(), PHASE_B_ORIGIN.encode()

    def old(path):
        return git('show', baseline + ':' + path)

    def stamped_routes(xml):
        return [(node.findtext('{*}loc'), node.findtext('{*}lastmod'))
                for node in ET.fromstring(xml).findall('.//{*}url')]

    legacy_sitemap = old('sitemap.xml')
    original = stamped_routes(legacy_sitemap)
    current = stamped_routes((ROOT / 'sitemap.xml').read_bytes())
    assert len(original) == len(current) == len(set(current)) == 54
    assert (ROOT / 'sitemap.xml').read_bytes() == legacy_sitemap.replace(legacy, apex)
    assert current == [(url.replace(LEGACY_ORIGIN, PHASE_B_ORIGIN, 1), stamp)
                       for url, stamp in original]
    assert (ROOT / 'robots.txt').read_bytes() == old('robots.txt').replace(
        legacy + b'/sitemap.xml', apex + b'/sitemap.xml')
    assert not (ROOT / 'CNAME').exists(), 'Separate Pages binding only'

    class Links(HTMLParser):
        def __init__(self, html):
            super().__init__()
            self.canonical, self.shop_links = [], []
            self.feed(html.decode())

        def handle_starttag(self, tag, attrs):
            props = dict(attrs)
            if tag == 'link' and props.get('rel') == 'canonical':
                self.canonical.append(props.get('href'))
            if tag == 'a' and props.get('href', '').startswith('https://www.amazon.co.uk/dp/'):
                self.shop_links.append(props['href'])

    previous_purchase, current_purchase = Counter(), Counter()
    preserve = phase_b_preserved_lastmods()
    approved_html_paths = set()
    for (url, date), (target, _) in zip(original, current):
        path = url.removeprefix(LEGACY_ORIGIN).lstrip('/') + 'index.html'
        before = old(path)
        after = (ROOT / path).read_bytes()
        assert after == before.replace(legacy, apex), path
        assert preserve[path] == [date, sha256(before).hexdigest()], path
        approved_html_paths.add(path)
        a, b = Links(before), Links(after)
        assert a.canonical == [url] and b.canonical == [target], path
        assert a.shop_links == b.shop_links, path
        previous_purchase.update(a.shop_links)
        current_purchase.update(b.shop_links)
    assert set(preserve) == approved_html_paths
    assert current_purchase == previous_purchase and sum(current_purchase.values()) == 99
    tracked = git('ls-tree', '-r', '--name-only', baseline, '--', 'assets', 'site.js',
                  'styles.css', 'discovery.js', 'catalogue/books.json',
                  'catalogue/search-console.json', 'marketing', 'content').decode().splitlines()
    pdfs = [p for p in tracked if p.endswith('.pdf') and p.startswith('assets/')]
    assert len(pdfs) == 15
    for path in tracked:
        assert (ROOT / path).read_bytes() == old(path), path
    allowed_other = {'robots.txt', 'sitemap.xml', 'catalogue/phase-b-lastmod-baseline.json',
                     'scripts/build.py', 'scripts/check_phase_b.py', 'scripts/check_resources.py',
                     'scripts/check_seo.py', 'scripts/check_campaign.py',
                     '.github/workflows/seo-validation.yml',
                     '.github/workflows/sleep-live-verification.yml'}
    changed = set(git('diff', '--name-only', baseline).decode().splitlines())
    assert changed <= approved_html_paths | allowed_other, sorted(changed - approved_html_paths - allowed_other)
    print('PASS Phase B: 54 routes and dates; 15 PDF hashes; 99 Amazon hrefs; exact origin-only HTML, robots sitemap-only, and unchanged static assets, catalogue, GA4 and marketing.')

if __name__ == '__main__':
    check(PHASE_B_BASE)
