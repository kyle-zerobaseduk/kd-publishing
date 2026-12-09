"""Check Phase A against the annotated recovery commit and published URL inventory."""
from collections import Counter
from datetime import date
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
import subprocess
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from build import BOOKS, ORIGIN, ROOT
from check_seo import Page

RECOVERY = '73abf290f4c1678d6f48c6587977cd64803eaf02'
BASELINE = 'docs/preserve-baseline-2026-12-09.txt'
CASEBOOK = 'the-cotswold-village-casebook'
VOLUMES = (CASEBOOK, CASEBOOK + '-volume-2', CASEBOOK + '-volume-3')
COACH = 'first-time-football-coach'
DRAGONS = 'high-fantasy-realms-dragons'
NOSTALGIA = 'resources/puzzles/british-nostalgia-word-search-printable/index.html'
U8 = 'resources/football/u8-small-squad-training-session/index.html'
CASSETTE = 'resources/puzzles/eighties-cassette-drawer/index.html'
TITLES = {
    f'books/{CASEBOOK}/index.html': 'Cotswold Village Casebook: Logic Puzzles',
    f'books/{DRAGONS}/index.html': 'Fantasy Colouring: Dragons, Goblins & Ents',
    'resources/puzzles/brackenwold-shadow-show/index.html': 'Free Printable Shadow Show Mystery Puzzle',
    CASSETTE: 'Free 1980s Cassette Word Search Printable',
    U8: 'U8 football training session plan (60 minutes, 5–8 players)',
    'free-colouring-pages/index.html': 'Free dragon and dinosaur colouring pages (printable PDF)',
}
METAS = {
    'index.html': 'Discover K.D.Publishing word searches, colouring books, football coaching guides and gifts. See real interior previews, try free printables, buy on Amazon UK.',
    f'books/{COACH}/index.html': 'New to U7 or U8 football coaching? A practical guide for parents and volunteers: 12 ready-to-run sessions, a first-season toolkit and real previews.',
    f'books/{DRAGONS}/index.html': 'Intricate fine-line art of epic castles, mighty dragons, goblin hordes and ancient tree ents. A colouring book for adults and teens.',
    'contact/index.html': 'Book enquiries, Amazon order help and privacy choices for K.D.Publishing, independent publisher of word searches, colouring and football coaching books.',
    CASSETTE: 'Rewind to the 1980s with a free printable word search of ten words from the cassette drawer, plus answers.',
    'categories/colouring/index.html': "Adult and children's colouring books: fine-line fantasy scenes and dinosaur pages, with real interior samples before you buy on Amazon UK.",
    'categories/guides/index.html': 'Practical football coaching books for first-time U7 and U8 grassroots coaches, with session plans and real interior previews.',
    'categories/journals/index.html': 'Planners and guided journals for reflection, routines and gratitude, with real interior samples before you buy on Amazon UK.',
}


class Links(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.anchors, self.resources, self.canonicals = [], [], []
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'a' and 'href' in a:
            self.anchors.append(a)
        if tag == 'link' and a.get('rel') == 'canonical':
            self.canonicals.append(a['href'])
        for key in ('href', 'src', 'data-preview'):
            if key in a:
                self.resources.append(a[key])
        self.resources.extend(item.strip().split()[0] for item in a.get('srcset', '').split(',') if item.strip())


def check(ref):
    assert ref, 'Use the recovery snapshot as baseline'
    baseline = json.loads((ROOT / BASELINE).read_text())
    assert baseline['recovery_commit'] == RECOVERY

    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT)

    def old(path):
        return git('show', f'{ref}:{path}')

    assert git('ls-tree', '-r', '--name-only', ref).decode().splitlines() == baseline['files']
    assert all((ROOT / path).is_file() for path in baseline['files'])
    assert not list(ROOT.rglob('CNAME'))
    expect_urls = [x.text for x in ET.fromstring(old('sitemap.xml')).findall('.//{*}loc')]
    entries = ET.parse(ROOT / 'sitemap.xml').getroot()
    assert [x.findtext('{*}loc') for x in entries] == expect_urls == baseline['sitemap_urls']
    assert len(set(expect_urls)) == 54 and expect_urls[0] == ORIGIN + '/'
    for entry in entries:
        page = entry.findtext('{*}loc').removeprefix(ORIGIN + '/') + 'index.html'
        stamp = entry.findtext('{*}lastmod')
        commit_stamp = git('log', '-1', '--format=%cs', 'HEAD', '--', page).decode().strip()
        if stamp:
            assert re.fullmatch(r'\d{4}-\d{2}-\d{2}', stamp)
            assert date.fromisoformat(stamp) <= date.today()
        assert stamp == commit_stamp, (page, stamp, commit_stamp)

    for path in [p for p in baseline['files'] if p.startswith('assets/')] + ['robots.txt', 'site.js', 'discovery.js', 'catalogue/search-console.json']:
        assert (ROOT / path).read_bytes() == old(path), path
    pdfs = {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest() for p in ROOT.glob('assets/**/*.pdf')}
    assert len(pdfs) == 15 and pdfs == baseline['pdf_sha256']
    assert (ROOT / 'styles.css').read_bytes().startswith(old('styles.css'))
    assert (ROOT / 'site.js').read_text().count('send_page_view: false') == 2

    records = json.loads(old('catalogue/books.json'))
    assert [b['id'] for b in records] == [b['id'] for b in BOOKS]
    current = {b['id']: b for b in BOOKS}
    for original in records:
        slug = original['id']
        book = current[slug]
        page = f'books/{slug}/index.html'
        expected = original.copy()
        if page in TITLES:
            expected['seoTitle'] = TITLES[page]
        if page in METAS:
            expected['metaDescription'] = METAS[page]
        if slug in VOLUMES:
            expected['relatedBookIds'] = [other for other in VOLUMES if other != slug]
        if slug in (COACH, 'season-planner'):
            expected['relatedBookIds'] = ['season-planner' if slug == COACH else COACH]
        assert book == expected, slug

    tracked_pdfs = set()
    for path in set(baseline['files']):
        if not path.endswith('index.html'):
            continue
        source = (ROOT / path).read_text()
        previous = old(path).decode()
        page, original = Page(source), Page(previous)
        links, old_links = Links(source), Links(previous)
        assert page.h1 == original.h1
        assert links.canonicals == old_links.canonicals == [ORIGIN + '/' + path.removesuffix('index.html')]
        assert Counter(old_links.resources) <= Counter(links.resources), path
        title = TITLES.get(path)
        expected_title = title + ' | K.D.Publishing' if title else original.title
        assert page.title == ('Contact K.D.Publishing' if path == 'contact/index.html' else expected_title), path
        assert page.meta['description'] == METAS.get(path, original.meta['description']), path
        if path in METAS:
            assert len(page.meta['description']) <= 160
        check_text = source.replace(ORIGIN + '/', '')
        assert not re.search(r'kdpublishing\.(?:org|co\.uk|com)|zerobaseduk', check_text, re.I), path
        assert not re.search(r'rel="(?:icon|apple-touch-icon)"|G-39N85J9B26', source), path
        assert 'utm_' not in ' '.join(links.resources).lower(), path
        conf = json.loads(re.search(r'id="site-config">(.*?)</script>', source)[1])
        assert conf['ga4'] == 'G-64LMW6KFB7'
        assert not any(a.get('href', '').startswith(ORIGIN) for a in links.anchors), path
        amazon = [a for a in links.anchors if 'amazon-link' in a.get('class', '').split()]
        expected_hrefs = baseline['amazon_links'].get(path, [])
        old_amazon = [a['href'] for a in old_links.anchors if 'amazon-link' in a.get('class', '').split()]
        assert expected_hrefs == old_amazon
        product = path.startswith('books/') and path != 'books/index.html'
        if product and expected_hrefs:
            assert [a.get('data-placement') for a in amazon] == ['product_top', 'after_preview', 'preview_dialog']
            expected_hrefs = [*expected_hrefs, expected_hrefs[0]]
        assert [a['href'] for a in amazon] == expected_hrefs, path
        for a in amazon:
            book = current[a['data-book-id']]
            assert a['data-asin'] == book['asin']
            assert a['href'] == f"https://www.amazon.co.uk/dp/{book['asin']}"
        for a in links.anchors:
            href = urlsplit(a['href'])
            if href.hostname == 'www.amazon.co.uk' and a not in amazon:
                # This is customer order support, not a book purchase or analytics event.
                assert path == 'contact/index.html' and href.path == '/gp/your-account/order-history'
            if not href.netloc and href.path.endswith('.pdf'):
                pdf = (ROOT / path).parent.joinpath(href.path).resolve().relative_to(ROOT).as_posix()
                assert {'data-resource-download', 'data-free-page-download'} & a.keys(), (path, pdf)
                assert not href.query and a['data-asset-id'] == pdf.rsplit('/', 1)[1]
                tracked_pdfs.add(pdf)
        top_graph = [s for s in page.schemas if '@graph' in s]
        if path == 'index.html':
            assert len(top_graph) == 1
            org, website = top_graph[0]['@graph']
            assert org == {'@type': 'Organization', '@id': ORIGIN + '/#publisher',
                           'name': 'K.D.Publishing', 'url': ORIGIN + '/',
                           'founder': {'@type': 'Person', 'name': 'Kyle Dyer'}}
            assert website == {'@type': 'WebSite', '@id': ORIGIN + '/#website',
                               'url': ORIGIN + '/', 'name': 'K.D.Publishing',
                               'inLanguage': 'en-GB', 'publisher': {'@id': org['@id']}}
        else:
            assert not top_graph
        if path == NOSTALGIA:
            assert '12 × 12 grid with seven words' in source
            assert 'See inside British Nostalgia Word Search' in source
        if path == U8:
            download_section = source.split('class="resource-downloads"', 1)[1].split('</section>', 1)[0]
            assert all(f'books/{bid}/' in download_section for bid in (COACH, 'season-planner'))
            assert 'not FA-endorsed' in source
        if product and path.split('/')[1] in VOLUMES:
            section = source.split('aria-labelledby="book-series-heading"', 1)[1].split('</section>', 1)[0]
            assert all(f'books/{peer}/' in section for peer in current[path.split('/')[1]]['relatedBookIds'])
            assert '120 standalone British mysteries' in section
    assert tracked_pdfs == set(pdfs), tracked_pdfs ^ set(pdfs)
    print('PASS: Phase A preserves 54 URLs, all baseline paths, scoped catalogue changes, original links, 15 PDF hashes, canonicals and consent code')
    print('PASS: source-history dates, approved metadata, homepage schema and identical Amazon destinations with explicit placements')
