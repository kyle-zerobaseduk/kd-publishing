"""Generate deliberately reduced web imagery from the approved local PDFs.

Usage: python scripts/generate_assets.py ../assets_source ../project_sources
Source PDFs stay outside this repository; only the small WebP exports are committed.
"""
import json
import argparse
from pathlib import Path

import fitz
from PIL import Image
from book_assets import cover_path, preview_path

ROOT = Path(__file__).resolve().parents[1]
books = json.loads((ROOT / 'catalogue/books.json').read_text())
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--book', help='Export only this existing catalogue ID')
parser.add_argument('sources', nargs='+', type=Path)
args = parser.parse_args()
sources = [p.resolve() for p in args.sources]
if args.book:
    books = [b for b in books if b['id'] == args.book]
    if not books:
        parser.error('Unknown catalogue ID')


def find(name):
    matches = [p for directory in sources for p in directory.rglob('*' + name) if p.is_file() and not '.openai-download-' in p.name]
    if not matches:
        raise FileNotFoundError(name)
    if len(matches) > 1:
        raise ValueError(f'Ambiguous source: {name}: {matches}')
    return matches[0]


def image(page, width, max_zoom=1.55):
    zoom = min(max_zoom, width / page.rect.width * 1.25)
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    return Image.frombytes('RGB', (pix.width, pix.height), pix.samples)


def save_web(im, destination, width, quality=78):
    im.thumbnail((width, 1300), Image.Resampling.LANCZOS)
    destination.parent.mkdir(parents=True, exist_ok=True)
    im.save(destination, format='WEBP', quality=quality, method=6)
    assert max(im.size) <= 1300


for book in books:
    ident = book['id']
    quality = 90 if book.get('assetVersion') else 78
    if book['coverSource']:
        pdf = fitz.open(find(book['coverSource']))
        page = pdf[0]
        if book.get('coverTrim'):
            # Trim-sized front panel, excluding the wrap spine and 0.125-inch bleed.
            width, height = book['coverTrim']
            clip = fitz.Rect(page.rect.width - 9 - width, 9, page.rect.width - 9, 9 + height)
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=clip, alpha=False)
            im = Image.frombytes('RGB', (pix.width, pix.height), pix.samples)
        else:
            im = image(page, 1050)
        if not book.get('coverTrim') and page.rect.width / page.rect.height > 1.15:
            # KDP wrap: back, spine, front. Keep only the right-hand front panel.
            front_points = 576 if 'football-coach' in ident or ident == 'season-planner' else 612
            left = round(im.width * (1 - front_points / page.rect.width))
            im = im.crop((left, 0, im.width, im.height))
        save_web(im, ROOT / cover_path(book), 740, quality)
    pdf = fitz.open(find(book['interiorSource']))
    for number in book['previewPages']:
        if not 1 <= number <= len(pdf):
            raise ValueError(f'{ident}: invalid page {number} of {len(pdf)}')
        large = book.get('largePreviews')
        im = image(pdf[number - 1], 950, max_zoom=5 / 3 if large else 1.55)
        save_web(im, ROOT / preview_path(book, number), 850, 90 if large else quality)
print(f'Exported web images for {len(books)} books')
