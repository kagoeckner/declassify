"""Exercise the reference pane against an isolated local fixture; no submissions.

Requires the existing Playwright installation and an explicit fixture metadata
file containing origin and accounts.admin/accounts.analyst credentials. Never run
against the user's live database. Output contains geometry and test assertions,
not credentials, source text, browser storage, cookies, or submitted work.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from playwright.async_api import async_playwright, expect

DRAFT = "Draft retained while I compare the source and its supporting guidance."


async def run(args):
    fixture = json.loads(args.fixture.read_text())
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    checks = []
    errors = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=str(args.chromium), headless=True, args=["--no-sandbox"])
        for role in ("analyst", "admin"):
            context = await browser.new_context(viewport={"width": 1366, "height": 900})
            page = await context.new_page()
            page.set_default_timeout(10000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.goto(fixture["origin"] + "/login")
            await page.get_by_label("Username").fill(fixture["accounts"][role]["username"])
            await page.get_by_label("Password", exact=True).fill(fixture["accounts"][role]["password"])
            await page.get_by_role("button", name="Sign in", exact=True).click()
            await page.goto(fixture["origin"] + "/documents/DOD-TRN-001")
            pane = page.locator("#suggestions-panel")
            opener = page.locator("#reveal-recommendation")
            rationale = page.locator("#analyst-rationale")
            await expect(pane).to_be_hidden()
            await rationale.fill(DRAFT)
            await opener.click()
            await expect(page.locator("#suggestions-status")).to_contain_text("Suggestions loaded.")
            await expect(opener).to_have_attribute("aria-expanded", "true")
            assert await page.locator(":modal, [inert]").count() == 0
            await rationale.fill(DRAFT + " Edited with suggestions still open.")
            await expect(pane).to_be_visible()
            # A reference is not a focus trap: tabbing after Close reaches case links.
            await page.locator("#close-suggestions").focus()
            await page.keyboard.press("Tab")
            await expect(pane.locator('a[href="#document-text"]')).to_be_focused()
            await pane.locator('a[href="#document-text"]').click()
            await expect(page.locator("#document-text")).to_be_focused()
            # Arrow keys in the reference must not trigger case navigation.
            await page.locator("#suggestions-title").focus()
            current = page.url
            await page.keyboard.press("ArrowRight")
            assert page.url == current
            # Escape outside the reference leaves it open; inside it closes and
            # returns to the last case control, without clearing the draft.
            await rationale.focus()
            await page.keyboard.press("Escape")
            await expect(pane).to_be_visible()
            await page.locator("#suggestions-title").focus()
            await page.keyboard.press("Escape")
            await expect(pane).to_be_hidden()
            await expect(rationale).to_be_focused()
            await expect(rationale).to_have_value(DRAFT + " Edited with suggestions still open.")
            await opener.click()
            await expect(page.locator("#suggestions-status")).to_contain_text("Suggestions loaded.")
            # Guidance choices are preserved while the reference is closed/reopened.
            finding = page.locator('input[name="finding_ids"]').first
            if await finding.count():
                await finding.check()
                selected = await finding.input_value()
                await page.locator("#close-suggestions").click()
                await opener.click()
                await expect(page.locator("#suggestions-status")).to_contain_text("Suggestions loaded.")
                await expect(page.locator(f'input[name="finding_ids"][value="{selected}"]')).to_be_checked()
            # Test an actual candidate blackout created through the keyboard UI.
            redaction_choice = page.locator('input[name="assessment"][value="declassify_with_redactions"]')
            if await redaction_choice.count():
                await redaction_choice.check()
                if await page.locator("#redaction-dialog").is_visible():
                    await page.locator("#start-redacting").click()
                await page.locator("#passage-picker > summary").click()
                source = await page.locator("#document-text").text_content()
                query = next(line.strip() for line in source.splitlines() if 15 <= len(line.strip()) <= 100)
                await page.locator("#passage-query").fill(query)
                await page.locator("#find-passage").click()
                await page.get_by_role("button", name="Black out occurrence 1", exact=True).click()
                await page.locator("#redaction-reason").fill("Synthetic candidate for reference-pane draft preservation testing.")
                await page.get_by_role("button", name="Apply blackout", exact=True).click()
                candidates = await page.locator("#redactions-json").input_value()
                await page.locator("#close-suggestions").click()
                await opener.click()
                await expect(page.locator("#suggestions-status")).to_contain_text("Suggestions loaded.")
                await expect(page.locator("#redactions-json")).to_have_value(candidates)
                await expect(page.locator("#redaction-count")).to_have_text("1")
            for width in (1440, 1366, 1100, 950, 720, 390):
                await page.set_viewport_size({"width": width, "height": 900})
                await page.locator("#suggestions-title").focus()
                await page.locator("#suggestions-panel").evaluate("element => element.scrollIntoView({block: 'start'})")
                geometry = await page.evaluate("""() => {
                    const box = selector => { const r = document.querySelector(selector).getBoundingClientRect(); return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height}; };
                    return {viewport:innerWidth,scrollWidth:document.documentElement.scrollWidth,
                        primary:box('#case-primary-work'),pane:box('#suggestions-panel'),
                        source:box('#document-text'),form:box('#assessment-form'),
                        modal:document.querySelector(':modal') !== null,
                        panePosition:getComputedStyle(document.querySelector('#suggestions-panel')).position};
                }""")
                assert geometry["scrollWidth"] <= width + 1, geometry
                assert not geometry["modal"]
                if width > 950:
                    assert geometry["primary"]["right"] <= geometry["pane"]["left"] - 8, geometry
                    assert geometry["source"]["width"] >= 250, geometry
                    assert geometry["form"]["width"] >= 300, geometry
                else:
                    assert geometry["primary"]["bottom"] <= geometry["pane"]["top"] - 8, geometry
                    assert geometry["panePosition"] == "static", geometry
                checks.append({"role": role, "width": width, "result": "pass", "geometry": geometry})
                if width in (1366, 390):
                    await page.screenshot(path=str(args.evidence_dir / f"{role}-{width}-reference.png"))
            # Deterministic failure-path check: block only one suggestions POST;
            # successful loads elsewhere use the real authenticated server response.
            await page.set_viewport_size({"width": 1366, "height": 900})
            await page.locator("#close-suggestions").click()
            async def offline(route):
                await route.abort("internetdisconnected")
            pattern = "**/documents/DOD-TRN-001/suggestions"
            await page.route(pattern, offline)
            await opener.click()
            await expect(page.locator("#retry-suggestions")).to_be_visible()
            await expect(page.locator("#suggestions-status")).to_contain_text("Your entries are still here")
            await expect(rationale).to_have_value(DRAFT + " Edited with suggestions still open.")
            await page.unroute(pattern, offline)
            await page.locator("#retry-suggestions").click()
            await expect(page.locator("#suggestions-status")).to_contain_text("Suggestions loaded.")
            # Closing a pending request aborts it; late content cannot reopen it.
            await page.locator("#close-suggestions").click()
            pending = asyncio.Event()
            release = asyncio.Event()
            async def delayed(route):
                pending.set()
                await release.wait()
                try:
                    await route.abort("aborted")
                except Exception:
                    pass
            await page.route(pattern, delayed)
            await opener.click()
            await asyncio.wait_for(pending.wait(), timeout=10)
            await page.locator("#close-suggestions").click()
            release.set()
            await page.unroute(pattern, delayed)
            await expect(pane).to_be_hidden()
            await expect(opener).to_have_attribute("aria-expanded", "false")
            assert await page.evaluate("() => localStorage.length + sessionStorage.length") == 0
            checks.append({"role": role, "interaction_checks": ["real_authenticated_load", "editable_rationale", "no_modal_or_inert", "tab_not_trapped", "return_to_case_text", "reference_arrow_navigation_suppressed", "escape_scoped_and_focus_restored", "draft_and_finding_preservation", "candidate_preservation_when_available", "offline_retry_real_response", "close_aborts_pending", "no_browser_storage"], "result": "pass"})
            await context.close()
        await browser.close()
    assert not errors, errors
    report = {"fixture": "isolated synthetic local fixture", "case": "DOD-TRN-001", "submissions": 0, "model_calls": 0, "page_errors": errors, "checks": checks}
    (args.evidence_dir / "browser-checks.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Reference panel: {len(checks)} viewport/interaction groups passed; both roles; no submissions or model calls.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--chromium", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
