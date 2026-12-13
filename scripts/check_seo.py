"""Validate SEO output and preservation against the approved deployment.

Run after the build: python3 scripts/check_seo.py --baseline-ref origin/main
"""
import argparse
import json
import re
import subprocess
from collections import deque
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from build_resources import selected
from resource_content import route
from build import BOOKS, CATS, ORIGIN, ROOT, LEGACY_ORIGIN, PHASE_B_ORIGIN, PHASE_B_BASE, e, full_title, series_section, verification_tag, CONSENT_BOOTSTRAP

PRIORITY = {'first-time-football-coach', 'season-planner', 'british-nostalgia',
            'i-deleted-the-honest-version', 'cozy-christmas-word-search'}


FOOTBALL_FILES = {
    'assets/covers/season-planner.webp': '2a786639f80c26295c9edebb416fec9d240afbb00f32d08d2139c73b7cf7a6c2',
    'assets/previews/season-planner-141.webp': 'ffbfb6c81f12ecfd8b41e127f27eca88d5342eb912a2e5f90ae4baffd92fc803',
    'assets/previews/season-planner-32.webp': '55d03ef7a160d827789e9dd0aa04ad2446e5b438a3b58cbdf352ddf2f316e5ad',
    'assets/previews/season-planner-48.webp': '8aca6590a7d42ddf7a57d1af70234740736a5f908ae3c0ac28e706be1040c900',
    'assets/previews/season-planner-8.webp': 'cf8b390afd5ff316e5b8bd7de6dcf8487953f80e1560973839ededbfa61ff95f',
    'assets/responsive/season-planner-370.webp': '730c9ee0996a6bf5f5ede6fb61f7d12f0c31c2e23d687b7a79a4fc5144869e83',
    'books/first-time-football-coach/index.html': 'e793d9eced65451aef1fade6511025ef6e54f9dc26f080a7ac7fe0a31e958d18',
    'books/index.html': '180bb6b83626a69768d3998ecd2a156089981b6e25c85af87ef44b17f2cd6816',
    'books/season-planner/index.html': '638e33595a80919b6175757791483456866ca6891907d97a71c25f3e9ec146fd',
    'catalogue/books.json': 'c27335753832669a18d9706abae7626f20f620fe70b33cd6ca7916df3c872a50',
    'categories/guides/index.html': '79931fef96c66164479f4394ec5e16d17db4619775ccc9e88bc02be7cf9054a5',
}

def check_football_release(baseline):
    """Accept only the reviewed December assets, records and generated pages."""
    changed = set(subprocess.check_output(
        ['git', 'diff', '--name-only', baseline], cwd=ROOT, text=True).splitlines())
    allowed = set(FOOTBALL_FILES) | {'scripts/check_seo.py', 'sitemap.xml'}
    assert not changed - allowed, sorted(changed - allowed)
    for path, checksum in FOOTBALL_FILES.items():
        assert sha256((ROOT / path).read_bytes()).hexdigest() == checksum, path
    # Only the four changed HTML routes may acquire a new commit-derived date.
    from build import sitemap_entry
    previous = subprocess.check_output(['git', 'show', baseline + ':sitemap.xml'], cwd=ROOT, text=True)
    for page in (path for path in FOOTBALL_FILES if path.endswith('/index.html')):
        loc = ORIGIN + '/' + page.removesuffix('index.html')
        pattern = r'<url><loc>' + re.escape(loc) + r'</loc>(?:<lastmod>[^<]+</lastmod>)?</url>'
        previous, count = re.subn(pattern, lambda _: sitemap_entry(page, None), previous)
        assert count == 1, page
    assert (ROOT / 'sitemap.xml').read_text() == previous
    print('PASS: exact football release, including reciprocal links, four previews and preserved unrelated files')


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.links, self.meta, self.ids = [], {}, set()
        self.title, self.canonical, self.h1 = '', '', ''
        self.capture = None
        self.in_svg = False
        self.feed(source)
        self.schemas = [json.loads(s) for s in re.findall(r'<script type="application/ld\+json">(.*?)</script>', source)]

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get('id'): self.ids.add(a['id'])
        if tag == 'a' and a.get('href'): self.links.append(a['href'])
        if tag == 'meta': self.meta[a.get('name', a.get('property'))] = a.get('content', '')
        if tag == 'link' and a.get('rel') == 'canonical': self.canonical = a['href']
        if tag == 'svg': self.in_svg = True
        if tag in ('title', 'h1') and not self.in_svg: self.capture = tag

    def handle_endtag(self, tag):
        if tag == 'svg': self.in_svg = False
        if tag == self.capture: self.capture = None

    def handle_data(self, value):
        if self.capture == 'title': self.title += value
        if self.capture == 'h1': self.h1 += value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-ref')
    parser.add_argument('--phase-a', action='store_true', help='Apply the explicit Phase A preservation contract')
    parser.add_argument('--growth-release', action='store_true', help='Authorised shared-template improvements; protect catalogue, assets and product content semantically')
    parser.add_argument('--updated-book', choices=['80-day-sleep', 'travel-comfort-covers'], help='Explicit edition update, with all other books protected')
    args = parser.parse_args()
    baseline = args.baseline_ref
    pages = {p: Page(p.read_text()) for p in ROOT.rglob('index.html')}
    assert len({p.title for p in pages.values()}) == len(pages)
    assert len({p.meta['description'] for p in pages.values()}) == len(pages)
    assert len({p.canonical for p in pages.values()}) == len(pages)
    for path, page in pages.items():
        assert not re.search(r'noindex|nofollow', page.meta.get('robots', ''), re.I), path
        assert page.canonical == ORIGIN + '/' + path.relative_to(ROOT).as_posix().removesuffix('index.html')
        for href in page.links:
            parsed = urlsplit(href)
            if parsed.scheme or parsed.netloc: continue
            target = (path.parent / parsed.path).resolve() if parsed.path else path
            if target.is_dir(): target /= 'index.html'
            if target.suffix in {'.pdf', '.webp'}:
                assert target.is_file(), (path, href)
                continue
            assert target in pages, (path, href)
            if parsed.fragment: assert parsed.fragment in pages[target].ids, (path, href)
    reached, queue = set(), deque([ROOT / 'index.html'])
    while queue:
        current = queue.popleft()
        if current in reached: continue
        reached.add(current)
        for href in pages[current].links:
            target = urlsplit(href)
            if target.scheme or target.netloc: continue
            local = (current.parent / target.path).resolve() if target.path else current
            if local.is_dir(): local /= 'index.html'
            if local in pages: queue.append(local)
    assert reached == set(pages), 'Orphan pages'
    for book in BOOKS:
        path = ROOT / 'books' / book['id'] / 'index.html'
        page = pages[path]
        assert page.h1 == book.get('pageHeading', book['title'])
        assert page.title == book['seoTitle'] + ' | K.D.Publishing'
        data, trail = page.schemas
        assert data['@type'] == 'Book' and trail['@type'] == 'BreadcrumbList'
        assert data['name'] == full_title(book)
        assert data['url'] == page.canonical and data['@id'] == page.canonical + '#book'
        assert data['identifier'] == {'@type': 'PropertyValue', 'propertyID': 'ASIN', 'value': book['asin']}
        assert data['description'] == book.get('productDescription', book['description'])
        assert data['author'] == {'@type': 'Person', 'name': 'Kyle Dyer'}
        assert data['bookFormat'] == 'https://schema.org/Paperback'
        assert (ROOT / data['image'].removeprefix(ORIGIN + '/')).is_file()
        assert not {'offers', 'review', 'aggregateRating', 'isbn', 'datePublished'} & data.keys()
        assert data['sameAs'] == f"https://www.amazon.co.uk/dp/{book['asin']}"
        assert data['publisher'] == {'@type': 'Organization', 'name': book.get('publisher') or 'K.D.Publishing'}
        assert data.get('numberOfPages') == book.get('pageCount')
        assert data.get('bookEdition') == book.get('edition')
        expected_series = {'@type': 'BookSeries', 'name': book['series']} if book.get('series') else None
        assert data.get('isPartOf') == expected_series
        assert [x['position'] for x in trail['itemListElement']] == [1, 2, 3]
        assert [x['item'] for x in trail['itemListElement']] == [ORIGIN + '/', ORIGIN + '/categories/' + book['category'] + '/', page.canonical]
        assert trail['itemListElement'][1]['name'] == CATS[book['category']][0]
        if book['id'] in PRIORITY:
            assert page.meta['description'] == book['metaDescription']
    assert verification_tag('index.html', '') == ''
    assert verification_tag('index.html', 'owner_supplied-test-token') == '<meta name="google-site-verification" content="owner_supplied-test-token">'
    assert verification_tag('books/index.html', 'owner_supplied-test-token') == ''
    try:
        verification_tag('index.html', '<meta name="google-site-verification">')
        raise AssertionError('Full HTML tag should be rejected')
    except ValueError:
        pass
    if baseline and args.updated_book:
        if args.updated_book == 'travel-comfort-covers':
            from check_travel_comfort_preservation import check
        else:
            from check_edition_preservation import check
        check(baseline)
    football_release = (
        baseline and not args.updated_book and not args.phase_a
        and subprocess.check_output(['git', 'rev-parse', baseline], cwd=ROOT, text=True).strip()
        == 'd6842300c2a91822c27f1a1e666bae94a666c320'
        and sha256((ROOT / 'assets/covers/season-planner.webp').read_bytes()).hexdigest()
        == FOOTBALL_FILES['assets/covers/season-planner.webp']
    )
    if football_release:
        check_football_release(baseline)
    phase_b = (
        baseline and not args.updated_book and not args.phase_a and ORIGIN == PHASE_B_ORIGIN
        and (ROOT / 'sitemap.xml').read_bytes() == subprocess.check_output(
            ['git', 'show', PHASE_B_BASE + ':sitemap.xml'], cwd=ROOT).replace(
                LEGACY_ORIGIN.encode(), PHASE_B_ORIGIN.encode())
        and subprocess.check_output(['git', 'rev-parse', baseline], cwd=ROOT, text=True).strip()
        == PHASE_B_BASE
    )
    if phase_b:
        from check_phase_b import check
        check(baseline)
    if baseline and not args.updated_book and not args.phase_a and not football_release:
        def old(path):
            return subprocess.check_output(['git', 'show', baseline + ':' + path], cwd=ROOT)
        before = json.loads(old('catalogue/books.json'))
        current = {b['id']: b for b in BOOKS}
        additions = [b for b in BOOKS if b['id'] not in {x['id'] for x in before}]
        casebook = 'the-cotswold-village-casebook'
        casebook_volume_2 = casebook + '-volume-2'
        casebook_launch = any(b['id'] == casebook_volume_2 for b in additions)
        # Allow only the verified count on the existing Casebook catalogue record.
        series_updated = {b['id'] for b in before if casebook_launch and b['id'] == casebook
                          and current.get(b['id']) == dict(b, mysteryCount=40)}
        # Protect the previously authorised Book 26 purchase-link activation.
        activated = {b['id'] for b in before
                     if b['id'] == 'easy-word-search-for-dementia'
                     and b.get('amazonLinkEnabled') is False
                     and b.get('asin') == 'B0HNTX86GX'
                     and b.get('amazonUrl') == 'https://www.amazon.co.uk/dp/B0HNTX86GX'
                     and current.get(b['id']) == dict(b, amazonLinkEnabled=True)}
        authorised_changes = activated | series_updated
        dragons = 'high-fantasy-realms-dragons'
        dragons_cover = f'assets/covers/{dragons}.webp'
        previous_dragons = next((b for b in before if b['id'] == dragons), None)
        # The two hashes limit this exception to the reviewed front-cover replacement.
        dragons_correction = (
            not additions and previous_dragons and previous_dragons['asin'] == 'B0HSJ1FY1R'
            and sha256(old(dragons_cover)).hexdigest() == 'af4f54485dc6ee28869c41319cb2c8d7ee41aff33dd914e691f9041ba582eeed'
            and sha256((ROOT / dragons_cover).read_bytes()).hexdigest() == 'a2085ec431075c508fbcecaef785712a574fcb3387bf52f3a2645586f5afa3dc'
        )
        if dragons_correction:
            cover_alt = 'High Fantasy Realms front cover with a dragon, goblins, an ancient tree and a castle in black-and-white line art'
            assert current[dragons] == dict(previous_dragons, coverAlt=cover_alt)
            authorised_changes.add(dragons)
            existing_cover_tag = re.compile(r'(<img\b[^<>]*\bsrc="(?:\.\./)*' + re.escape(dragons_cover)
                                            + r'" alt=")[^"]*(" width="740" height=")959(")')
        assert all(current.get(b['id']) == b or b['id'] in authorised_changes for b in before), 'Existing catalogue metadata changed'
        assert len(BOOKS) == len(before) + len(additions)
        assert (ROOT/'catalogue/search-console.json').read_bytes() == old('catalogue/search-console.json')
        original_assets = subprocess.check_output(['git', 'ls-tree', '-r', '--name-only', baseline, '--', 'assets/covers', 'assets/previews', 'assets/responsive'], cwd=ROOT).decode().splitlines()
        for name in ['robots.txt', *original_assets]:
            if dragons_correction and name == dragons_cover:
                continue
            expected = old(name)
            if phase_b and name == 'robots.txt':
                expected = expected.replace((LEGACY_ORIGIN + '/sitemap.xml').encode(),
                                            (PHASE_B_ORIGIN + '/sitemap.xml').encode())
            assert (ROOT/name).read_bytes() == expected, name
        baseline_css=old('styles.css').decode()
        assert (ROOT/'styles.css').read_text().startswith(baseline_css), 'Existing design CSS altered'
        def protected(markup):
            markup=markup.replace(CONSENT_BOOTSTRAP, "")
            markup=markup.replace('<main id="main" tabindex="-1">', '<main id="main">')
            markup=re.sub(r'<a href="(?:../)*resources/">Resources</a>', '', markup)
            markup=re.sub(r', "resource": null', '', markup)
            markup=re.sub(r' fetchpriority="high"', '', markup)
            markup=re.sub(r' srcset="[^"]+" sizes="[^"]+"', '', markup)
            markup=re.sub(r'<section class="container section book-resources">.*?</section>', '', markup)
            markup=markup.replace('book views, resource views, printable download clicks, related-book clicks, preview opens', 'book views, preview opens')
            return markup
        for path in pages:
            if args.growth_release:
                continue  # Dedicated semantic preservation below replaces exact template bytes.
            if path.is_relative_to(ROOT/'resources'): continue
            if path == ROOT/'free-colouring-pages/index.html': continue  # Declared new page; validated by check_site and test_tracking.
            relative = path.relative_to(ROOT).as_posix()
            if additions:
                new_pages = {f'books/{b["id"]}/index.html' for b in additions}
                collection_pages = {'index.html', 'books/index.html', 'latest/index.html'} | {f'categories/{b["category"]}/index.html' for b in additions}
                if relative in new_pages | collection_pages: continue
            previous=old(path.relative_to(ROOT).as_posix()).decode()
            if phase_b:
                previous = previous.replace(LEGACY_ORIGIN, PHASE_B_ORIGIN)
            if dragons_correction:
                expected = existing_cover_tag.sub(lambda match: f'{match[1]}{e(cover_alt)}{match[2]}964{match[3]}', previous)
                assert path.read_text() == expected, f'Page changed beyond the Dragons cover attributes: {relative}'
            elif casebook_launch and relative == f'books/{casebook}/index.html':
                original_volume_section = series_section(current[casebook], '../../')
                for ident, peer in ((casebook, casebook_volume_2), (casebook_volume_2, casebook)):
                    section = series_section(current[ident], '../../')
                    assert f'href="../../books/{peer}/"' in section and '80 cosy British logic-grid mysteries' in section
                    markup = (ROOT / 'books' / ident / 'index.html').read_text()
                    assert markup.count(section) == 1
                assert path.read_text().replace(original_volume_section, '', 1) == previous, 'Casebook Volume 1 changed beyond the series section'
            elif relative in {f'books/{ident}/index.html' for ident in activated}:
                unavailable = '<p class="review-note">Amazon UK purchase link temporarily unavailable. We’re checking this listing.</p>'
                button = '<a class="button amazon-link" href="https://www.amazon.co.uk/dp/B0HNTX86GX" target="_blank" rel="noopener noreferrer" data-book-id="easy-word-search-for-dementia" data-asin="B0HNTX86GX">Buy on Amazon UK <span aria-hidden="true">↗</span></a>'
                ending = '</div></div><div class="product-details">'
                purchase_note = '<small>Amazon handles your order. Prices and availability may change there.</small>'
                assert previous.count(unavailable) == previous.count(ending) == 1
                expected = previous.replace(unavailable, button).replace(ending, '</div>' + purchase_note + '</div><div class="product-details">')
                assert path.read_text() == expected, 'Book 26 changed beyond its purchase button and order note'
            elif additions:
                assert path.read_text() == previous, f'Existing page changed during catalogue addition: {path}'
            else:
                assert protected(path.read_text())==protected(previous), f'Protected HTML changed beyond declared nav/config/related links/cover hints/privacy additions: {path}'
        if args.growth_release:
            from check_growth_preservation import check
            check(baseline)
        elif dragons_correction:
            print('PASS: verified Dragons cover replacement and alt text only; book data, links and remaining cover and preview assets preserved')
        else:
            print(f'PASS: {len(before)} existing listings preserved with their ASINs, Amazon destinations, original assets, verification token and base CSS; {len(additions)} catalogue additions; protected HTML unchanged outside declared updates')
        if activated:
            print('PASS: Book 26 owner-confirmed link activation only; all other record fields and page content exact')
    if args.phase_a:
        from check_phase_a import check
        check(baseline)
    for r in selected():
        page=pages[ROOT/route(r)]
        article,trail=page.schemas
        assert article['@type']=='Article' and article['headline']==r['title']
        assert article['author']=={'@type':'Organization','name':'K.D.Publishing editorial'}
        assert article['url']==page.canonical and 'datePublished' not in article
        assert trail['@type']=='BreadcrumbList' and [x['position'] for x in trail['itemListElement']]==[1,2,3,4]
        assert trail['itemListElement'][-1]['item']==page.canonical
    print(f'PASS: {len(pages)} unique canonicals, titles and descriptions; all pages reachable; fragments valid; {len(BOOKS)} Book and BreadcrumbList objects; optional verification hook')
    print('JSON syntax and expected schema fields validated locally. Google rich-result eligibility and indexed canonicals require external Google validation.')


if __name__ == '__main__': main()
