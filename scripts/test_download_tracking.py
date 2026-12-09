"""Offline browser tests for Phase A tracking and before/after review evidence."""
import argparse
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
NOSTALGIA = 'resources/puzzles/british-nostalgia-word-search-printable/'
U8 = 'resources/football/u8-small-squad-training-session/'
FREE = 'free-colouring-pages/'
BOOK = 'books/british-nostalgia/'
COACH = 'books/first-time-football-coach/'
TARGETS = ('', BOOK, COACH, NOSTALGIA, U8, FREE, 'contact/', 'categories/colouring/')
GA = 'https://www.googletagmanager.com/gtag/js?id=G-64LMW6KFB7'


@contextmanager
def serve(root):
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), partial(Handler, directory=root)) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}/'
        finally:
            server.shutdown()
            thread.join()


def context(browser, base, choice=None, **kwargs):
    ctx = browser.new_context(**kwargs)
    intercepted = []

    def handler(route):
        url = route.request.url
        if url.startswith(base):
            route.continue_()
        else:
            intercepted.append(url)
            if url == GA:
                route.fulfill(status=200, content_type='application/javascript', body='')
            else:
                route.abort()

    ctx.route('**/*', handler)
    ctx.add_init_script(f"""
        const choice = {json.dumps(choice)};
        if (choice !== null) localStorage.setItem('kd_analytics_consent', choice);
        document.addEventListener('click', event => {{
            if (event.target.closest('.amazon-link,[data-resource-download],[data-free-page-download]'))
                event.preventDefault();
        }});
    """)
    return ctx, intercepted


def capture_calls(page):
    return page.evaluate('Array.from(window.dataLayer || [], args => Array.from(args))')


def event_calls(page, name):
    return [parameters for kind, event, *tail in capture_calls(page)
            if kind == 'event' and event == name for parameters in tail]


def assert_amazon(page, selector, placement, keyboard=False):
    link = page.locator(selector)
    previous = len(event_calls(page, 'amazon_click'))
    expected = link.get_attribute('href')
    if keyboard:
        assert link.evaluate('(link) => document.activeElement === link')
        page.keyboard.press('Enter')
    else:
        link.click()
    events = event_calls(page, 'amazon_click')
    assert len(events) == previous + 1, placement
    params = events[-1]
    assert params['placement'] == placement
    assert params['book_id'] == link.get_attribute('data-book-id')
    assert params['asin'] == link.get_attribute('data-asin')
    assert params['destination_url'] == expected == f"https://www.amazon.co.uk/dp/{params['asin']}"


def open_preview(page):
    page.locator('[data-preview]').first.click()
    dialog = page.locator('.preview-dialog')
    assert dialog.is_visible()
    dialog.locator('img').evaluate('(image) => image.decode()')
    return dialog


def track(browser, base):
    ctx, network = context(browser, base, 'yes')
    try:
        page = ctx.new_page()
        for suffix, is_internal in [('?kd_internal=1', True), ('?kd_internal=0', False)]:
            network.clear()
            page.goto(base + BOOK + suffix, wait_until='networkidle')
            cfg = [args for args in capture_calls(page) if args[0] == 'config']
            options = {'send_page_view': False}
            if is_internal:
                options['traffic_type'] = 'internal'
            assert cfg == [['config', 'G-64LMW6KFB7', options]]
            assert network == [GA]
            assert len(event_calls(page, 'page_view')) == 1
        assert_amazon(page, '[data-placement="product_top"]', 'product_top')
        assert_amazon(page, '[data-placement="after_preview"]', 'after_preview')
        dialog = open_preview(page)
        params = event_calls(page, 'preview_open')
        assert len(params) == 1 and params[0]['preview_source'] == 'thumbnail'
        assert_amazon(page, '[data-placement="preview_dialog"]', 'preview_dialog')
        page.keyboard.press('Escape')
        assert not dialog.is_visible()
        for target in (NOSTALGIA, U8, FREE):
            network.clear()
            page.goto(base + target, wait_until='networkidle')
            assert len(event_calls(page, 'page_view')) == 1 and network == [GA]
            downloads = page.locator('[data-resource-download],[data-free-page-download]')
            for link in downloads.all():
                name = ('free_page_download' if link.get_attribute('data-free-page-download') else
                        'resource_download' if link.get_attribute('data-activity-id') else 'printable_download')
                count = len(event_calls(page, name))
                link.click()
                events = event_calls(page, name)
                assert len(events) == count + 1
                expected = link.get_attribute('data-asset-id')
                assert events[-1]['asset_id'] == expected
                dest = urlsplit(events[-1]['destination_url'])
                assert dest.path.endswith('/' + expected) and expected.endswith('.pdf')
                assert not dest.query
            if target == FREE:
                for asin in page.locator('.amazon-link').evaluate_all('(links) => links.map(a => a.dataset.asin)'):
                    assert_amazon(page, f'.amazon-link[data-asin="{asin}"]', 'free_colouring_page')
    finally:
        ctx.close()

    for choice in (None, 'no'):
        ctx, network = context(browser, base, choice)
        try:
            page = ctx.new_page()
            for target in (BOOK, NOSTALGIA, FREE):
                page.goto(base + target, wait_until='networkidle')
                assert page.locator('#cookie-notice').is_visible() == (choice is None)
                for link in page.locator('.amazon-link:visible,[data-resource-download],[data-free-page-download]').all():
                    link.click()
                if target == BOOK:
                    dialog = open_preview(page)
                    dialog.locator('.amazon-link').click()
                    page.keyboard.press('Escape')
                assert not network
                assert page.evaluate("typeof window.gtag === 'undefined' && typeof window.dataLayer === 'undefined'")
        finally:
            ctx.close()
    print('PASS A12: active and declined/unset consent; four Amazon placements; three PDF event types; preview_open; one page_view; internal flag on/off')


def visual(browser, base, output, variant):
    results = []
    for width, height in [(390, 844), (1440, 900)]:
        ctx, network = context(browser, base, viewport={'width': width, 'height': height})
        try:
            page = ctx.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('console', lambda message: errors.append(message.text) if message.type == 'error' else None)
            for target in TARGETS:
                page.goto(base + target, wait_until='networkidle')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (variant, target, width)
                page.evaluate("""async () => {
                    for (const image of document.images) if (image.getAttribute('src')) {
                        image.loading = 'eager';
                        await image.decode();
                    }
                }""")
                for link in page.locator('a[href$=".pdf"],.amazon-link:visible').all():
                    assert link.is_visible()
                    link.click(trial=True)
                page.evaluate('scrollTo(0, 0)')
                slug = target.strip('/').replace('/', '-') or 'home'
                if target in (BOOK, COACH):
                    dialog = open_preview(page)
                    if variant == 'after':
                        button = dialog.locator('[data-placement="preview_dialog"]')
                        box = button.bounding_box()
                        assert box and box['height'] >= 44
                        assert 0 <= box['x'] <= box['x'] + box['width'] <= width
                        assert 0 <= box['y'] <= box['y'] + box['height'] <= height
                        assert button.evaluate("""link => {
                            const r = link.getBoundingClientRect();
                            return link.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2));
                        }""")
                        dialog.locator('.dialog-close').focus()
                        page.keyboard.press('Tab')
                        assert button.evaluate('(link) => document.activeElement === link')
                        page.evaluate('''() => document.querySelector('[data-placement="preview_dialog"]')
                            .addEventListener('click', () => document.body.dataset.keyboardPurchase = 'yes', {once:true})''')
                        page.keyboard.press('Enter')
                        assert page.locator('body').get_attribute('data-keyboard-purchase') == 'yes'
                page.screenshot(path=output / f'{variant}-{slug}-{width}.png', full_page=True)
                if target in (BOOK, COACH):
                    page.keyboard.press('Escape')
                    assert not dialog.is_visible()
                    dialog = open_preview(page)
                    dialog.locator('.dialog-close').click()
                    assert not dialog.is_visible()
                    dialog = open_preview(page)
                    page.mouse.click(2, 2)
                    assert not dialog.is_visible()
                    assert page.locator('[data-preview]').first.evaluate('(button) => document.activeElement === button')
                assert not errors, (target, width, errors)
                assert not network, (target, width, network)
                results.append(f'| {variant} | /{target} | {width} × {height} | Pass |')
        finally:
            ctx.close()
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-dir', type=Path, required=True)
    parser.add_argument('--report-dir', type=Path, required=True)
    args = parser.parse_args()
    args.report_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get('CHROME_PATH'))
        with serve(ROOT) as after:
            track(browser, after)
            with serve(args.baseline_dir) as before:
                rows = visual(browser, before, args.report_dir, 'before')
            rows += visual(browser, after, args.report_dir, 'after')
        browser.close()
    table = ['# Phase A browser results', '', '| Build | Route | Viewport | Result |', '| --- | --- | --- | --- |', *rows]
    (args.report_dir / 'results.md').write_text('\n'.join(table) + '\n')
    print(f'PASS V1: {len(rows)} before/after renders and screenshots; tap checks, images, dialog Enter/Tab/Close/Escape/backdrop and focus return')


if __name__ == '__main__':
    main()
