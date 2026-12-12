"""Build static, linkable catalogue pages. Run `python scripts/build.py`."""
import html
import json
import os
import re
import subprocess
from datetime import date
from functools import cache
from hashlib import sha256
from pathlib import Path
from book_assets import cover_path, preview_path
from growth import resource_teasers, catalogue_controls, related_books
import reader_reviews

ROOT = Path(__file__).resolve().parents[1]
BOOKS = json.loads((ROOT / 'catalogue/books.json').read_text())
# Verified GitHub Pages production address. Override only when the live domain changes.
LEGACY_ORIGIN = 'https://kyle-zerobaseduk.github.io/kd-publishing'
PHASE_B_ORIGIN = 'https://kdpublishing.co.uk'
PHASE_B_BASE = 'fd0e59eeb95860f80e5b7c50e3073b66360889e6'
ORIGIN = os.environ.get('KD_SITE_URL', PHASE_B_ORIGIN).rstrip('/')
GA_ID = os.environ.get('KD_GA4_ID', 'G-64LMW6KFB7')
SEARCH_CONSOLE_TOKEN = json.loads((ROOT / 'catalogue/search-console.json').read_text())['verificationToken']
HOME_LATEST_COUNT = 4
LATEST_RELEASE_COUNT = 8
# Resolve presentation before main parses; reads a preference only, never activates GA.
CONSENT_BOOTSTRAP = '<script>(()=>{const c=JSON.parse(document.getElementById("site-config").textContent);if(!/^G-[A-Z0-9]+$/.test(c.ga4))return;let v;try{v=localStorage.getItem("kd_analytics_consent");}catch{}if(v!=="yes"&&v!=="no")document.getElementById("cookie-notice").hidden=false;})();</script>'

CATS = {
    'puzzles': ('Word Search & Puzzle Books', 'Find a puzzle for a quiet moment, a favourite subject or a thoughtful gift.'),
    'colouring': ('Colouring & Activity Books', 'Detailed scenes and creative places to make your own.'),
    'guides': ('Football Coaching Books', 'Practical support for first-time U7 and U8 grassroots coaches.'),
    'journals': ('Planners & Journals', 'Space for reflection, routines and the things worth recording.'),
    'humour': ('Humour & Gift Books', 'Dry humour for familiar moments, and small gifts for people who will recognise them.'),
}
def full_title(book):
    return book['title'] + (': ' + book['subtitle'] if book.get('subtitle') else '')


def short_title(book):
    return book.get('shortTitle') or book['title']


def e(s):
    return html.escape(str(s), quote=True)


def prefix(path):
    return '../' * (len(Path(path).parts) - 1)


def url(path):
    return f'{ORIGIN}/{path.removesuffix("index.html")}' if ORIGIN else ''


def verification_tag(path, token=SEARCH_CONSOLE_TOKEN):
    """Optional, owner-supplied URL-prefix verification; never emit a placeholder."""
    if not isinstance(token, str) or (token and not re.fullmatch(r'[A-Za-z0-9_-]+', token)):
        raise ValueError('Search Console verificationToken must be the content value from Google, not an HTML tag')
    return f'<meta name="google-site-verification" content="{e(token)}">' if token and path == 'index.html' else ''


def book_markup(book, path, image):
    """Describe the actual edition and the existing visible breadcrumb trail."""
    data = {'@context': 'https://schema.org', '@type': 'Book', 'name': full_title(book),
            'author': {'@type': 'Person', 'name': 'Kyle Dyer'},
            'description': book.get('productDescription', book['description']),
            'bookFormat': 'https://schema.org/Paperback', 'inLanguage': 'en-GB'}
    if book.get('publisher'):
        data['publisher'] = {'@type': 'Organization', 'name': book['publisher']}
    if book.get('edition'):
        data['bookEdition'] = book['edition']
    if book.get('pageCount'):
        data['numberOfPages'] = book['pageCount']
    if book.get('series'):
        data['isPartOf'] = {'@type': 'BookSeries', 'name': book['series']}
    if book['asin']:
        data['identifier'] = {'@type': 'PropertyValue', 'propertyID': 'ASIN', 'value': book['asin']}
        data['sameAs'] = f"https://www.amazon.co.uk/dp/{book['asin']}"
        data.setdefault('publisher', {'@type': 'Organization', 'name': 'K.D.Publishing'})
    items = [data]
    if ORIGIN:
        data['@id'] = url(path) + '#book'
        data['url'] = url(path)
        if image:
            data['image'] = url(image)
        crumbs = [('Home', url('')), (CATS[book['category']][0], url(f'categories/{book["category"]}/')),
                  (short_title(book), url(path))]
        items.append({'@context': 'https://schema.org', '@type': 'BreadcrumbList',
                      'itemListElement': [{'@type': 'ListItem', 'position': i, 'name': name, 'item': link}
                                          for i, (name, link) in enumerate(crumbs, 1)]})
    return ''.join('<script type="application/ld+json">' + json.dumps(item, ensure_ascii=False).replace('<', '\\u003c') + '</script>' for item in items)


@cache
def webp_size(image):
    """Read exported WebP dimensions without a build-time imaging dependency."""
    with image.open('rb') as file:
        header = file.read(30)
    assert header[:4] == b'RIFF' and header[8:12] == b'WEBP', image
    kind = header[12:16]
    if kind == b'VP8 ' and header[23:26] == b'\x9d\x01\x2a':
        return (int.from_bytes(header[26:28], 'little') & 0x3fff,
                int.from_bytes(header[28:30], 'little') & 0x3fff)
    if kind == b'VP8X':
        return (1 + int.from_bytes(header[24:27], 'little'),
                1 + int.from_bytes(header[27:30], 'little'))
    if kind == b'VP8L' and header[20] == 0x2f:
        bits = int.from_bytes(header[21:25], 'little')
        return (1 + (bits & 0x3fff), 1 + ((bits >> 14) & 0x3fff))
    raise ValueError(f'Unsupported WebP header: {image}')


def preview(book, pre, page):
    image_path = preview_path(book, page)
    width, height = webp_size(ROOT / image_path)
    name = e(short_title(book))
    if book.get('previewLabel') == 'sample':
        # Sample order only, for previews whose interior page numbers are unverified.
        return f'''<button class="preview" type="button" data-preview="{pre}{image_path}" data-page="{page}" aria-label="Enlarge interior sample {page} of {name}"><img src="{pre}{image_path}" alt="Sample interior page {page} from {name}" width="{width}" height="{height}" loading="lazy"><span>Sample {page}<span class="preview-action">Enlarge <span aria-hidden="true">↗</span></span></span></button>'''
    alt = book.get('previewAlt', {}).get(str(page)) or f'Actual interior page {page} from {short_title(book)}'
    aspect_ratio = f' style="aspect-ratio: {width} / {height}"' if book.get('largePreviews') else ''
    return f'''<button class="preview" type="button" data-preview="{pre}{image_path}" data-page="{page}" aria-label="Enlarge interior sample page {page} of {name}"><img src="{pre}{image_path}" alt="{e(alt)}" width="{width}" height="{height}" loading="lazy"{aspect_ratio}><span>Page {page}<span class="preview-action">Enlarge <span aria-hidden="true">↗</span></span></span></button>'''


def cover(book, pre, loading='lazy'):
    image_path = cover_path(book)
    image = ROOT / image_path
    if image.exists():
        width, height = webp_size(image)
        small = f'assets/responsive/{Path(image_path).stem}-370.webp'
        responsive = f' srcset="{pre}{small} 370w, {pre}{image_path} {width}w" sizes="(max-width: 600px) 70vw, (max-width: 800px) 40vw, 370px"' if (ROOT / small).exists() else ''
        return f'<img{responsive} src="{pre}{image_path}" alt="{e(book.get('coverAlt', 'Front cover of ' + short_title(book)))}" width="{width}" height="{height}" loading="{loading}"{(' fetchpriority="high"' if loading == 'eager' else '')}>'
    return f'<div class="cover-pending" role="img" aria-label="Cover artwork pending for {e(short_title(book))}"><span>K.D.PUBLISHING</span><strong>{e(short_title(book))}</strong><small>Cover image pending</small></div>'


def card(book, pre, heading=3):
    name = short_title(book)
    status = '<span class="pill">In review</span>' if book['status'] != 'live' else ''
    return f'''<a class="book-card" data-title="{e(name)}" data-added="{e(book.get('catalogueAdded') or book.get('released') or '')}" href="{pre}books/{book['id']}/" aria-label="View {e(name)} and its interior preview">
      <div class="book-art">{cover(book, pre)}</div><div class="book-copy"><span class="eyebrow">{e(CATS[book['category']][0])}</span>
      <h{heading}>{e(name)}</h{heading}><p>{e(book['description'])}</p>{status}<span class="text-link">See inside <span aria-hidden="true">↗</span></span></div></a>'''


def cards(books, pre, heading=3):
    layout = {1: ' book-grid-single', 2: ' book-grid-pair', 3: ' book-grid-trio'}.get(len(books), '')
    return f'<div class="book-grid{layout}">' + ''.join(card(b, pre, heading) for b in books) + '</div>'


def series_section(book, pre):
    series = book.get('series')
    if not series:
        return ''
    volumes = [b for b in BOOKS if b.get('series') == series and b['status'] == 'live'
               and (b['id'] == book['id'] or b['id'] in book.get('relatedBookIds', [])
                    or not b.get('excludeFromEarlierSeriesSections'))]
    other_volumes = [b for b in volumes if b['id'] != book['id']]
    if not other_volumes:
        return ''
    summary = ''
    if all(b.get('mysteryCount') for b in volumes):
        total = sum(b['mysteryCount'] for b in volumes)
        kind = ('standalone British mysteries' if any(b.get('excludeFromEarlierSeriesSections') for b in volumes)
                else 'cosy British logic-grid mysteries')
        summary = f'<p>{total} {kind} across {len(volumes)} volumes.</p>'
    return f'''<section class="section container" aria-labelledby="book-series-heading"><div class="section-heading"><h2 id="book-series-heading">{e(series)} series</h2>{summary}</div>{cards(other_volumes, pre)}</section>'''


def shell(path, title, description, main, image=None, book=None, resource=None, extra_structured=''):
    pre = prefix(path)
    image = image or 'assets/covers/high-fantasy-realms.webp'
    canonical = f'<link rel="canonical" href="{e(url(path))}">' if ORIGIN else ''
    ogurl = f'<meta property="og:url" content="{e(url(path))}">' if ORIGIN else ''
    ogimage = f'<meta property="og:image" content="{e(url(image) if ORIGIN else pre + image)}"><meta property="og:image:alt" content="{e(short_title(book) + " front cover" if book else title)}">' if image else ''
    structured = ''
    structured += extra_structured
    if book:
        structured += book_markup(book, path, image)
    nav = f'''<header class="header"><div class="container header-inner"><a class="brand" href="{pre}" aria-label="K.D.Publishing home"><span class="brand-mark">K<span>.</span>D<span>.</span></span><span class="brand-type">PUBLISHING</span></a>
      <button class="menu-toggle" type="button" aria-expanded="false" aria-controls="primary-nav" aria-label="Open navigation"><span></span><span></span><span></span></button>
      <nav id="primary-nav" class="nav" aria-label="Primary"><a href="{pre}">Home</a><div class="nav-group"><a href="{pre}books/">Books</a><button class="submenu-toggle" type="button" aria-expanded="false" aria-controls="book-categories" aria-label="Show book categories">⌄</button><div class="submenu" id="book-categories">{''.join(f'<a href="{pre}categories/{key}/">{e(label)}</a>' for key,(label,_) in CATS.items())}</div></div><a href="{pre}latest/">Latest releases</a><a href="{pre}resources/">Resources</a><a href="{pre}about/">About</a><a href="{pre}contact/">Contact</a></nav></div></header>'''
    current_href = pre + path.removesuffix('index.html')
    if path == 'index.html':
        current_href = pre
    nav = nav.replace(f'href="{current_href}"', f'href="{current_href}" aria-current="page"')
    footer = f'''<footer class="footer"><div class="container footer-inner"><div><a class="footer-brand" href="{pre}">K.D.PUBLISHING</a><p>Books for curiosity, creativity and everyday life.</p></div><div><a href="{pre}books/">All books</a><a href="{pre}about/">About</a><a href="{pre}contact/">Contact</a><a href="{pre}privacy/">Privacy & analytics</a></div><small>© {date.today().year} K.D.Publishing</small></div></footer>'''
    consent = '<aside class="cookie-notice" id="cookie-notice" aria-label="Optional analytics" hidden><div class="container consent-inner"><p>May we use optional analytics to understand which books and previews people view? <a href="'+pre+'privacy/">Privacy details</a></p><div class="consent-actions"><button class="button button-secondary button-small" type="button" data-consent="reject">No thanks</button><button type="button" class="button button-small" data-consent="accept">Allow analytics</button></div></div></aside>'
    config = json.dumps({'ga4':GA_ID,'book':({'id':book['id'],'title':short_title(book),'category':book['category'],'asin':book['asin']} if book else None), 'resource':resource}).replace('<','\\u003c')
    title_suffix = '' if path == 'contact/index.html' and title == 'Contact K.D.Publishing' else ' | K.D.Publishing'
    out = f'''<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="light"><title>{e(title + title_suffix)}</title><meta name="description" content="{e(description)}">{canonical}<meta property="og:type" content="{'book' if book else 'website'}"><meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(description)}">{ogurl}{ogimage}<meta name="twitter:card" content="summary_large_image"><link rel="stylesheet" href="{pre}styles.css"><script type="application/json" id="site-config">{config}</script><script defer src="{pre}site.js"></script><script defer src="{pre}discovery.js"></script>{structured}{verification_tag(path)}</head><body><a class="skip-link" href="#main">Skip to content</a>{nav}{consent}{CONSENT_BOOTSTRAP}<main id="main" tabindex="-1">{main}</main>{footer}</body></html>'''
    destination = ROOT / path
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text(out,encoding='utf-8')


def titleblock(kicker, title, text=''):
    return f'<div class="page-head container"><span class="eyebrow">{e(kicker)}</span><h1>{e(title)}</h1><p>{e(text)}</p></div>'


def home():
    pre=''
    hero=next(b for b in BOOKS if b['id']=='high-fantasy-realms')
    latest=sorted((b for b in BOOKS if b['status']=='live'),key=lambda b:b.get('catalogueAdded') or b.get('released') or '',reverse=True)[:HOME_LATEST_COUNT]
    categorytiles=''.join(f'<a class="category-tile" href="categories/{key}/"><span class="eyebrow">{str(sum(b["category"]==key for b in BOOKS))} {"title" if sum(b["category"]==key for b in BOOKS)==1 else "titles"}</span><h3>{e(label)}</h3><span aria-hidden="true">↗</span></a>' for key,(label,_) in CATS.items())
    main=f'''<section class="hero"><div class="container hero-grid"><div class="hero-copy"><span class="eyebrow">K.D.Publishing · Independent books by Kyle Dyer</span><h1>Find your next <em>page to enjoy.</em></h1><p>Word searches for curious minds, colouring for creative moments, practical football coaching guides and thoughtful gifts. Find your kind of book and see real pages before buying on Amazon.</p><div class="actions"><a class="button" href="books/">Explore all books <span aria-hidden="true">↗</span></a><a class="quiet-link" href="resources/">Try a free printable</a></div></div><a class="hero-book" href="books/high-fantasy-realms/" aria-label="Explore High Fantasy Realms"><span class="hero-book-image">{cover(hero,pre,'eager')}</span><span class="hero-book-caption"><span class="eyebrow">From our collection</span><strong>High Fantasy Realms</strong><span class="text-link">See the artwork <span aria-hidden="true">↗</span></span></span></a></div></section>
      <section class="section container"><div class="section-heading"><div><span class="eyebrow">Browse the collection</span><h2>Follow your curiosity</h2></div><p>Explore the collections of published books.</p></div><div class="category-grid">{categorytiles}</div></section>
      <section class="section section-tint"><div class="container"><div class="section-heading"><div><span class="eyebrow">New on our shelves</span><h2>The latest additions</h2></div><a class="text-link" href="latest/">Explore the latest books <span aria-hidden="true">↗</span></a></div>{cards(latest,pre)}</div></section>
      <section class="feature container"><div><span class="eyebrow">A closer look</span><h2>See what’s inside before you shop.</h2><p>Every available sample on this site comes from the actual finished interior. Explore genuine pages, then follow the book’s link to Amazon when you’re ready.</p><a class="button button-dark" href="books/">Browse books</a></div><img src="assets/previews/high-fantasy-realms-3.webp" alt="A detailed waterfall kingdom colouring illustration from High Fantasy Realms" loading="lazy" width="{webp_size(ROOT / "assets/previews/high-fantasy-realms-3.webp")[0]}" height="{webp_size(ROOT / "assets/previews/high-fantasy-realms-3.webp")[1]}"></section>'''
    main += resource_teasers()
    structured = ''
    if ORIGIN:
        publisher_id = url('') + '#publisher'
        graph = {'@context': 'https://schema.org', '@graph': [
            {'@type': 'Organization', '@id': publisher_id, 'name': 'K.D.Publishing',
             'url': url(''), 'founder': {'@type': 'Person', 'name': 'Kyle Dyer'}},
            {'@type': 'WebSite', '@id': url('') + '#website', 'url': url(''),
             'name': 'K.D.Publishing', 'inLanguage': 'en-GB', 'publisher': {'@id': publisher_id}},
        ]}
        structured = '<script type="application/ld+json">' + json.dumps(graph) + '</script>'
    shell('index.html','Word searches, colouring, coaching & gifts','Discover K.D.Publishing word searches, colouring books, football coaching guides and gifts. See real interior previews, try free printables, buy on Amazon UK.',main,'assets/covers/high-fantasy-realms.webp',extra_structured=structured)


def catalogue():
    main=titleblock('The collection','Books to explore','Browse by category, open a book and see genuine interior pages before visiting Amazon.')
    main+=f'<section class="container section"><div class="collection-meta"><span>{len(BOOKS)} books · {len(CATS)} collections</span></div><nav class="filter-row" aria-label="Book categories">' + ''.join(f'<a href="../categories/{key}/">{e(label)}</a>' for key,(label,_) in CATS.items())+'</nav>'+catalogue_controls()+cards(BOOKS,'../',heading=2).replace('<div class="book-grid', '<div id="catalogue-results" class="book-grid',1)+'</section>'
    shell('books/index.html','All books',f'Browse {len(BOOKS)} K.D.Publishing book listings, including genuine interior previews.',main)
    for key,(name,desc) in CATS.items():
        subset=[b for b in BOOKS if b['category']==key]
        count = f'{len(subset)} ' + ('book' if len(subset) == 1 else 'books')
        content=titleblock('Browse by category',name,desc)+f'<section class="container section"><div class="collection-meta"><span>{count} in this collection</span><a class="text-link" href="../../books/">All books <span aria-hidden="true">↗</span></a></div>'+cards(subset,'../../',heading=2)+'</section>'
        content += resource_teasers('../../', key)
        meta = {
            'colouring': "Adult and children's colouring books: fine-line fantasy scenes and dinosaur pages, with real interior samples before you buy on Amazon UK.",
            'guides': 'Practical football coaching books for first-time U7 and U8 grassroots coaches, with session plans and real interior previews.',
            'journals': 'Planners and guided journals for reflection, routines and gratitude, with real interior samples before you buy on Amazon UK.',
        }
        shell(f'categories/{key}/index.html',name,meta.get(key,desc),content,cover_path(subset[0]))


def products():
    from build_resources import book_resources
    for b in BOOKS:
        pre='../../';name=short_title(b); image=cover_path(b) if b.get('coverImage') or b['coverSource'] else None
        amazon_url=b.get('amazonUrl') or f'https://www.amazon.co.uk/dp/{b["asin"]}'
        purchase=(f'<a class="button amazon-link" data-placement="product_top" href="{e(amazon_url)}" target="_blank" rel="noopener noreferrer" data-book-id="{b["id"]}" data-asin="{b["asin"]}">Buy on Amazon UK <span aria-hidden="true">↗</span></a>' if b['status']=='live' and b.get('amazonLinkEnabled',True) else '<p class="review-note">Amazon UK purchase link temporarily unavailable. We’re checking this listing.</p>' if b['status']=='live' else '<p class="review-note">Paperback in review. An Amazon purchase link will be added after publication.</p>')
        purchase_note = '<small>Amazon handles your order. Prices and availability may change there.</small>' if b['status']=='live' and b.get('amazonLinkEnabled',True) else ''
        specs=f'<dl class="facts"><div><dt>Format</dt><dd>{e(b.get("format","Paperback"))}</dd></div><div><dt>Author</dt><dd>Kyle Dyer</dd></div><div><dt>Collection</dt><dd>{e(CATS[b["category"]][0])}</dd></div>'+(f'<div><dt>Publisher</dt><dd>{e(b["publisher"])}</dd></div>' if b.get('publisher') else '')+(f'<div><dt>ASIN</dt><dd>{b["asin"]}</dd></div>' if b['asin'] else '')
        specs += ''.join(f'<div><dt>{label}</dt><dd>{e(b[key])}</dd></div>'
                         for key, label in [('edition', 'Edition'), ('trimSize', 'Trim size'), ('pageCount', 'Pages')]
                         if b.get(key))
        specs += '</dl>'
        details=('<ul>'+''.join(f'<li>{e(feature)}</li>' for feature in b['features'])+'</ul>' if b.get('features') else '')+(f'<p>{e(b["giftNote"])}</p>' if b.get('giftNote') else '')
        if b.get('companion'):
            companion = next(x for x in BOOKS if x['id'] == b['companion']['id'])
            details += f'<p>{e(b["companion"]["text"])} <a href="../{e(companion["id"])}/">{e(short_title(companion))}</a>.</p>'
        subtitle = f'<p class="product-subtitle">{e(b["subtitle"])}</p>' if b.get('subtitle') else ''
        samples=''.join(preview(b, pre, page) for page in b['previewPages'])
        preview_layout = ' preview-grid-large' if b.get('largePreviews') else ''
        dialog_image = '<img alt="Enlarged book interior sample">'
        full_size = ''
        if b.get('largePreviews') or b.get('previewDialogPage'):
            first_sample = preview_path(b, b.get('previewDialogPage', b['previewPages'][0]))
            width, height = webp_size(ROOT / first_sample)
            dialog_image = f'<img alt="Enlarged book interior sample" src="{pre}{first_sample}" width="{width}" height="{height}" loading="lazy">'
            if b.get('largePreviews'):
                full_size = f'<div class="preview-full-size"><a class="text-link" href="{pre}{first_sample}" data-full-preview target="_blank" rel="noopener">Open full-size image <span aria-hidden="true">↗</span></a></div>'
        series = b.get('series')
        shelf = [other for other in BOOKS if other.get('series') != series] if series else BOOKS
        related=related_books(b, shelf)
        product_collection = series if series and series != b['title'] else CATS[b['category']][0]
        product_label = '· In review' if b['status'] != 'live' else ('· ' + e(b['edition']) if b.get('edition') else '')
        second_purchase = purchase.replace('data-placement="product_top"', 'data-placement="after_preview"')
        dialog_purchase = (purchase.replace('data-placement="product_top"', 'data-placement="preview_dialog"')
                           if purchase_note else '')
        after_preview = (f'<div class="after-preview"><div><h3>Is this the book for you?</h3><p>Check today’s price and paperback availability on Amazon UK.</p></div>{second_purchase}</div>' if b['status']=='live' and b.get('amazonLinkEnabled',True) else '')
        related_section = f'''<section class="section container"><div class="section-heading"><div><span class="eyebrow">Keep exploring</span><h2>More from this shelf</h2></div><a class="text-link" href="{pre}categories/{b['category']}/">View category <span aria-hidden="true">↗</span></a></div>{cards(related,pre)}</section>''' if related else ''
        main=f'''<section class="container product"><nav class="breadcrumbs" aria-label="Breadcrumb"><a href="{pre}">Home</a> / <a href="{pre}categories/{b['category']}/">{e(CATS[b['category']][0])}</a> / <span>{e(name)}</span></nav><div class="product-grid"><div class="product-cover">{cover(b,pre,'eager')}</div><div class="product-info"><span class="eyebrow">{e(product_collection)} {product_label}</span><h1>{e(b.get('pageHeading', b['title']))}</h1>{subtitle}<p class="lead">{e(b.get('productDescription', b['description']))}</p><div class="purchase" id="purchase"><div class="product-actions">{purchase}<a class="button button-secondary" href="#inside">Look inside <span aria-hidden="true">↓</span></a></div>{purchase_note}</div><div class="product-details">{details}</div>{specs}</div></div></section><section class="section section-tint" id="inside"><div class="container"><div class="section-heading"><div><span class="eyebrow">Actual book pages</span><h2>Look inside</h2></div><p>Reduced-size samples from the finished interior. Tap a page for a closer look.</p></div><div class="preview-grid{preview_layout}">{samples}</div>{after_preview}</div></section>{series_section(b, pre)}{reader_reviews.render(b,pre)}{related_section}<dialog class="preview-dialog" aria-label="Enlarged interior preview"><button type="button" class="dialog-close" aria-label="Close preview">Close ×</button>{dialog_image}<p></p>{dialog_purchase}{full_size}</dialog>'''
        main += book_resources(b["id"], pre)
        main += free_page_link(b, pre)
        shell(f'books/{b["id"]}/index.html', b.get('seoTitle', full_title(b)), b.get('metaDescription', b['description']+' See actual interior pages and book information.'), main, image, b)


@cache
def phase_b_preserved_lastmods():
    return json.loads((ROOT / "catalogue/phase-b-lastmod-baseline.json").read_text())


def sitemap_lastmod(page, book=None):
    """Read the last committed content change, ignoring the approved host-only move."""
    if ORIGIN == PHASE_B_ORIGIN:
        preserved = phase_b_preserved_lastmods().get(page)
        if preserved:
            stamp, approved = preserved
            # Normalise only the exact hostname migration; any other edit uses
            # the usual committed content date rather than the preserved date.
            markup = (ROOT / page).read_bytes()
            legacy_markup = markup.replace(PHASE_B_ORIGIN.encode(), LEGACY_ORIGIN.encode())
            if sha256(legacy_markup).hexdigest() == approved:
                return stamp
    try:
        stamp = subprocess.check_output(
            ['git', 'log', '-1', '--format=%cs', '--', page],
            cwd=ROOT, stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        stamp = ''
    if not stamp and book:
        stamp = book.get('catalogueAdded') or book.get('released') or ''
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', stamp):
        return ''
    try:
        return stamp if date.fromisoformat(stamp) <= date.today() else ''
    except ValueError:
        return ''


def sitemap_entry(page, book):
    stamp = sitemap_lastmod(page, book)
    lastmod = f'<lastmod>{stamp}</lastmod>' if stamp else ''
    return f'<url><loc>{e(url(page))}</loc>{lastmod}</url>'


def simple():
    latest=sorted((b for b in BOOKS if b['status']=='live'),key=lambda b:b.get('catalogueAdded') or b.get('released') or '',reverse=True)[:LATEST_RELEASE_COUNT]
    main=titleblock('New on the shelf','Latest releases','Explore the books most recently added to our catalogue, with genuine interior pages to browse.')+'<section class="container section">'+cards(latest,'../',heading=2)+'</section>'
    shell('latest/index.html','Latest releases','The latest K.D.Publishing book releases, with genuine page previews.',main)
    shell('about/index.html','About K.D.Publishing','K.D.Publishing is an independent publishing brand creating puzzle, colouring, practical and reflective books.',titleblock('Who we are','Independent books, many ways to explore','K.D.Publishing is the independent publishing brand of author Kyle Dyer.')+'<section class="container prose section"><h2>A growing collection</h2><p>Our books range from themed word searches and detailed colouring scenes to practical grassroots football guides and guided journals. Each book has its own purpose, while care with the finished pages ties the collection together.</p><p>Explore a book’s page to see genuine samples from its interior before visiting Amazon.</p><a class="button button-dark" href="../books/">Browse the collection</a></section>')
    contact = titleblock('Here to help','Contact K.D.Publishing','Book enquiries, Amazon order help and your privacy choices.') + '''<div class="container section contact-grid">
      <section class="contact-card contact-enquiries" aria-labelledby="publisher-enquiries"><span class="eyebrow">K.D.Publishing</span><h2 id="publisher-enquiries">Book &amp; publishing enquiries</h2><p>For book questions, feedback or permission requests, email K.D.Publishing:</p><p><a class="contact-email" href="mailto:kdpublishingkyle@gmail.com">kdpublishingkyle@gmail.com</a></p><p>Include the book title and ASIN, if known. If your question concerns a particular interior page, include its page number.</p><a class="button button-dark" href="../books/">Explore the books</a></section>
      <section class="contact-card" aria-labelledby="amazon-orders"><span class="eyebrow">Order support</span><h2 id="amazon-orders">Help with an Amazon order</h2><p>Amazon handles purchases made through our book links. For delivery, returns, refunds or payment questions, use the help options for your order in your Amazon account.</p><p>K.D.Publishing does not take payments or manage Amazon orders.</p><a class="button button-dark" href="https://www.amazon.co.uk/gp/your-account/order-history">Your Orders on Amazon UK</a></section>
      <section class="contact-card" aria-labelledby="privacy-choices"><span class="eyebrow">Your choices</span><h2 id="privacy-choices">Privacy &amp; analytics</h2><p>You can browse our books and previews whether you allow optional analytics or decline.</p><p>Our privacy page explains how analytics and Amazon links work. You can also change your analytics choice there.</p><a class="button button-dark" href="../privacy/">Privacy &amp; analytics</a></section>
    </div>'''
    shell('contact/index.html','Contact K.D.Publishing','Book enquiries, Amazon order help and privacy choices for K.D.Publishing, independent publisher of word searches, colouring and football coaching books.',contact)
    shell('privacy/index.html','Privacy & analytics','Learn how optional website analytics and Amazon links work on K.D.Publishing.',titleblock('Your choices','Privacy & analytics','How we measure interest in our books.')+'''<section class="container prose section"><h2>Optional analytics</h2><p>Google Analytics 4 is configured, but it does not load until you choose “Allow analytics”. If enabled, Google may set analytics cookies and receive page URLs, referrers, campaign tags, book identifiers and interaction events, including page views, book views, resource views, printable download clicks, related-book clicks, preview opens and outbound Amazon-button clicks. You can decline and still use every part of the site.</p><p>A decision is stored in your browser so the choice remains in effect. You can change it below. Measurement cannot prove that a purchase occurred on Amazon.</p><button class="button button-dark" type="button" id="reset-consent">Change analytics choice</button><h2>Amazon links</h2><p>Clicking “Buy on Amazon UK” opens Amazon in a new tab. Amazon handles its own site, checkout and privacy choices. This website does not collect payment details.</p>'''+reader_reviews.privacy()+'</section>')
    (ROOT/'robots.txt').write_text('User-agent: *\nAllow: /\n'+(f'Sitemap: {ORIGIN}/sitemap.xml\n' if ORIGIN else ''),encoding='utf-8')
    from build_resources import build_resources
    resource_paths = build_resources()
    if ORIGIN:
        paths=['index.html','books/index.html','latest/index.html','about/index.html','contact/index.html','privacy/index.html']+[f'categories/{k}/index.html' for k in CATS]+[f'books/{b["id"]}/index.html' for b in BOOKS]+[FREE_PAGES_PATH]+resource_paths
        book_by_page = {f'books/{book["id"]}/index.html': book for book in BOOKS}
        (ROOT/'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+''.join(sitemap_entry(page, book_by_page.get(page)) for page in paths)+'</urlset>',encoding='utf-8')


FREE_PAGES_PATH = 'free-colouring-pages/index.html'


@cache
def free_pages():
    """Owner-reviewed free printables: one real interior page per book."""
    return json.loads((ROOT / 'content/free-colouring-pages.json').read_text())['items']


def free_page_link(book, pre):
    """Small book-page pointer to its free printable; no other book is affected."""
    if not any(item['bookId'] == book['id'] for item in free_pages()):
        return ''
    return f'<section class="container section book-resources"><h2>Free colouring page</h2><p><a class="text-link" href="{pre}free-colouring-pages/">Download a free printable page from this book <span aria-hidden="true">↗</span></a></p></section>'


def free_colouring():
    pre = '../'
    books = {b['id']: b for b in BOOKS}
    main = titleblock('Free printables', 'Free printable colouring pages', 'Download a real page from one of our colouring books, print it at home and start colouring.')
    for item in free_pages():
        b = books[item['bookId']]
        name = short_title(b)
        label = CATS[b['category']][0]
        width, height = webp_size(ROOT / item['thumbnail'])
        size_kb = max(1, round((ROOT / item['pdf']).stat().st_size / 1024))
        size = f'{size_kb / 1024:.1f} MB' if size_kb >= 1024 else f'{size_kb} KB'
        amazon_url = b.get('amazonUrl') or f'https://www.amazon.co.uk/dp/{b["asin"]}'
        activity = (f' data-activity-id="{e(item["activityId"])}" data-book-id="{b["id"]}"' if item.get('activityId') else '')
        print_hint = '' if item.get('a4') else ' On A4 paper, choose “Fit to page” when printing.'
        anchor_id = f'free-{b["id"]}'
        main += (f'<section class="container section" aria-labelledby="{anchor_id}"><div class="product-grid"><div class="product-cover">'
                 f'<img src="{pre}{item["thumbnail"]}" alt="{e(item["alt"])}" width="{width}" height="{height}" loading="eager"></div>'
                 f'<div class="product-info"><span class="eyebrow">{e(label)} · {e(name)}</span><h2 id="{anchor_id}">{e(item["heading"])}</h2>'
                 f'<p class="lead">{e(item["summary"])}</p><p>Page {item["interiorPage"]} of <a class="text-link" href="{pre}books/{b["id"]}/">{e(name)}</a>, taken from the finished book interior.</p>'
                 f'<div class="product-actions"><a class="button button-dark" href="{pre}{item["pdf"]}" download{activity} data-free-page-download="{b["id"]}" data-asin="{b["asin"]}" data-asset-id="{e(item["pdf"].split("/")[-1])}">Download free page (PDF) <span aria-hidden="true">↓</span></a>'
                 f'<a class="button amazon-link" data-placement="free_colouring_page" href="{e(amazon_url)}" target="_blank" rel="noopener noreferrer" data-book-id="{b["id"]}" data-asin="{b["asin"]}" data-book-title="{e(name)}" data-category="{b["category"]}">Buy on Amazon UK <span aria-hidden="true">↗</span></a></div>'
                 f'<small>PDF · {size} · {e(item["printNotes"])}.{print_hint}</small>'
                 f'<p><a class="text-link" href="{pre}books/{b["id"]}/">See more pages from {e(name)} <span aria-hidden="true">↗</span></a></p></div></div></section>')
    main += ('<section class="container prose section"><h2>Using these pages</h2><p>Free for personal use. Please don’t resell. Print as many copies as you like for yourself, your family or your classroom; '
             'please share a link to this page rather than uploading the files elsewhere.</p><p>© K.D.Publishing. The labelled book extracts come from the finished paperback interiors; Amazon handles book orders, prices and availability.</p></section>')
    first = free_pages()[0]
    shell(FREE_PAGES_PATH, 'Free dragon and dinosaur colouring pages (printable PDF)',
          'Download free printable colouring pages from K.D.Publishing books: a dragon over a fantasy castle and a T. rex for kids, as print-ready PDFs.',
          main, first['thumbnail'], resource={'id': 'free-colouring-pages', 'cluster': 'colouring'})


if __name__ == '__main__':
    assert len({b['id'] for b in BOOKS})==len(BOOKS)
    assert all(b['category'] in CATS and b['status'] in ('live','in-review') for b in BOOKS)
    assert all(len(short_title(b)) <= 100 for b in BOOKS)
    assert all(bool(b['asin']) == (b['status']=='live') for b in BOOKS)
    assert len({b['asin'] for b in BOOKS if b['asin']})==sum(b['status']=='live' for b in BOOKS)
    home();catalogue();products();free_colouring();simple()
    print(f'Built {len(BOOKS)} product pages')
