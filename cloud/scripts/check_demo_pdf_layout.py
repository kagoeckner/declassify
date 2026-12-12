#!/usr/bin/env python3
"""Check printed source/packet content against fixed footers without network use."""
import json
from pathlib import Path
import importlib.util
import sys

from playwright.sync_api import sync_playwright

# The operator's existing Conda environment supplies Playwright; use the already
# installed project pypdf if that optional operator environment lacks it.
if importlib.util.find_spec('pypdf') is None:
    for site in (Path(__file__).resolve().parents[1] / '.venv/lib').glob('python*/site-packages'):
        sys.path.append(str(site))

from build_demo_pdfs import ROOT, authored_scenarios, build_html, chromium_path


def main():
    folder = ROOT / 'docs/document_reviews_2026-12-12'
    folder.mkdir(parents=True, exist_ok=True)
    results = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium_path(), headless=True,
                                             args=['--no-sandbox', '--disable-background-networking'])
        context = browser.new_context(offline=True, viewport={'width': 816, 'height': 1056})
        page = context.new_page()
        page.emulate_media(media='print')
        for source in authored_scenarios():
            page.set_content(build_html(source), wait_until='load')
            page.evaluate('document.fonts.ready')
            bounds = page.locator('section.page').evaluate_all('''sections => sections.map(section => {
                const footer = section.querySelector('.footer').getBoundingClientRect();
                const children = [...section.children].filter(el => !el.classList.contains('footer'));
                const bottom = Math.max(...children.map(el => el.getBoundingClientRect().bottom));
                return {content_bottom:bottom, footer_top:footer.top, gap:footer.top-bottom,
                        training_label:section.querySelector('.training').innerText,
                        horizontal_overflow:section.scrollWidth > section.clientWidth};
            })''')
            good = len(bounds) == 3 and all(b['gap'] >= 5 and not b['horizontal_overflow']
                                            and 'EXAMPLE DOCUMENT' in b['training_label'] for b in bounds)
            results.append({'record_id': source['record_id'], 'passed': good, 'pages': bounds})
            if source['number'] in {1, 6, 63, 71, 81, 91, 97, 100}:
                for index in (0, 2):
                    page.locator('section.page').nth(index).screenshot(
                        path=str(folder / f'case_{source["number"]:03d}_page_{index+1}.png'))
        context.close()
        browser.close()
    report = {'all_passed': all(r['passed'] for r in results), 'record_count': len(results),
              'network_requests': 0, 'results': results}
    (folder / 'layout_checks.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'record_count': len(results), 'all_passed': report['all_passed'],
                      'failures': [r['record_id'] for r in results if not r['passed']]}))
    if not report['all_passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
