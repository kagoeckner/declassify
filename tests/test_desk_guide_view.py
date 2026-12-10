"""The mock desk guide uses the app shell without changing its cited source."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil

import httpx
import pytest

from app import db, guidance, main
from app.settings import Settings


FILENAME = "dod_synthetic_declassification_analyst_desk_guide.html"
SOURCE_ID = "DOD-SYNTHETIC-ANALYST-GUIDE-1.0"
SOURCE_SHA256 = "e82f895fa4cabb446cd29c58a6127a737bd6ab5c47061692bd6f9f7160baf8db"
ORIGINAL_ROOT = guidance.GUIDANCE_ROOT
GUIDE_PATH = "/guidance/files/" + FILENAME
PASSWORD = "synthetic-desk-guide-test-password"
ANCHORS = {"workflow", "decisions", "equities", "content", "redaction", "quality"}


class Page(HTMLParser):
    def __init__(self, value: str):
        super().__init__(convert_charrefs=True)
        self.elements: list[tuple[str, dict]] = []
        self.text: list[str] = []
        self._skip = 0
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        self.elements.append((tag, dict(attributes)))
        if tag in {"head", "script", "style"}:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in {"head", "script", "style"}:
            self._skip -= 1

    def handle_data(self, value):
        if not self._skip:
            self.text.append(value)

    def csrf(self):
        return next(attrs["value"] for tag, attrs in self.elements
                    if tag == "input" and attrs.get("name") == "csrf_token")

    def count(self, name):
        return sum(tag == name for tag, _ in self.elements)

    def normalized_text(self):
        return " ".join(" ".join(self.text).split())


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "desk-guide.db")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("desk-admin", PASSWORD)
    db.create_regular_user(admin["id"], "desk-analyst", PASSWORD)
    root = tmp_path / "guidance"
    shutil.copytree(ORIGINAL_ROOT, root)
    monkeypatch.setattr(guidance, "GUIDANCE_ROOT", root)
    return root


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as client:
        yield client


async def login(client):
    response = await client.get("/login")
    response = await client.post("/login", data={"username": "desk-analyst", "password": PASSWORD,
                                                 "csrf_token": Page(response.text).csrf()})
    assert response.status_code == 303


def matching_source_hash(root: Path):
    """Update only disposable source records to test structural parsing separately."""
    raw = (root / "source" / FILENAME).read_bytes()
    for name in ("guidance_manifest.json", "evidence_catalog.json"):
        path = root / name
        value = json.loads(path.read_text())
        source = next(item for item in value["sources"] if item["id"] == SOURCE_ID)
        source.update(sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
        path.write_text(json.dumps(value))


def test_guide_view_uses_verified_source_content_and_leaves_frozen_bytes_unchanged(workspace):
    original = (ORIGINAL_ROOT / "source" / FILENAME).read_bytes()
    assert hashlib.sha256(original).hexdigest() == SOURCE_SHA256
    before = (workspace / "source" / FILENAME).read_bytes()
    view = guidance.get_desk_guide_view()
    assert view is not None and view["source"]["id"] == SOURCE_ID
    assert view["source"]["local_verified"]
    assert view["source"]["source_sha256"] == SOURCE_SHA256
    expected = before.decode().split("<main>", 1)[1].split("</main>", 1)[0]
    assert Page(view["content"]).normalized_text() == Page(expected).normalized_text()
    assert not {"html", "body", "head", "header", "style", "script"} & {
        tag for tag, _ in Page(view["content"]).elements
    }
    assert (workspace / "source" / FILENAME).read_bytes() == before
    assert (ORIGINAL_ROOT / "source" / FILENAME).read_bytes() == original


def test_authenticated_guide_has_the_app_shell_and_all_original_sections(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get(GUIDE_PATH)
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/html")
            page = Page(response.text)
            assert page.count("html") == page.count("body") == page.count("main") == 1
            assert page.count("header") == page.count("footer") == 1
            assert any(tag == "header" and "site-header" in attrs.get("class", "")
                       for tag, attrs in page.elements)
            assert any(tag == "footer" and "site-footer" in attrs.get("class", "")
                       for tag, attrs in page.elements)
            assert any(tag == "nav" and attrs.get("aria-label") == "Primary navigation"
                       for tag, attrs in page.elements)
            assert any(tag == "link" and attrs.get("href", "").endswith("/static/app.css")
                       for tag, attrs in page.elements)
            assert not any(tag == "style" for tag, _ in page.elements)
            ids = [attrs["id"] for _, attrs in page.elements if "id" in attrs]
            assert ANCHORS <= set(ids)
            assert all(ids.count(anchor) == 1 for anchor in ANCHORS)
            links = {attrs.get("href") for tag, attrs in page.elements if tag == "a"}
            assert {"#" + anchor for anchor in ANCHORS} <= links
            text = page.normalized_text()
            for label in ("Declassify without redactions", "Declassify with redactions",
                          "Retain classification", "Specialist review", "Insufficient information"):
                assert label in text
            assert page.count("table") == 2
            assert "desk-analyst" in text
            assert "synthetic" in text.casefold() and "not official" in text.casefold()
            raw = (workspace / "source" / FILENAME).read_text()
            original_main = raw.split("<main>", 1)[1].split("</main>", 1)[0]
            assert Page(original_main).normalized_text() in text
    asyncio.run(scenario())


def test_guide_requires_login_and_unknown_files_remain_unavailable(workspace):
    async def scenario():
        async with browser() as client:
            response = await client.get(GUIDE_PATH)
            assert response.status_code == 303 and response.headers["location"] == "/login"
            await login(client)
            response = await client.get("/guidance/files/unlisted-guide.html")
            assert response.status_code == 404
    asyncio.run(scenario())


@pytest.mark.parametrize("mutation", ["missing", "tampered_bytes", "catalogue_mismatch", "missing_main"])
def test_unverified_or_unreadable_guide_has_a_safe_app_error(workspace, mutation):
    source = workspace / "source" / FILENAME
    marker = "UNTRUSTED-DESK-GUIDE-CONTENT"
    if mutation == "missing":
        source.unlink()
    elif mutation == "tampered_bytes":
        source.write_text(source.read_text() + '<script>alert("' + marker + '")</script>')
    elif mutation == "catalogue_mismatch":
        path = workspace / "evidence_catalog.json"
        value = json.loads(path.read_text())
        record = next(item for item in value["sources"] if item["id"] == SOURCE_ID)
        record["sha256"] = "0" * 64
        path.write_text(json.dumps(value))
    else:
        source.write_text(source.read_text().replace("<main>", "<article>").replace("</main>", "</article>"))
        matching_source_hash(workspace)
    assert guidance.get_desk_guide_view() is None

    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get(GUIDE_PATH)
            assert response.status_code == 503
            assert response.headers["content-type"].startswith("text/html")
            assert marker not in response.text
            assert "alert(" not in response.text
            assert any(tag == "header" and "site-header" in attrs.get("class", "")
                       for tag, attrs in Page(response.text).elements)
            assert "Initial-review workflow" not in response.text
    asyncio.run(scenario())


def test_original_publication_pdf_is_served_as_unchanged_bytes(workspace):
    filename = "dodi_5200_01_change_2.pdf"
    raw = (ORIGINAL_ROOT / "source" / filename).read_bytes()

    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get("/guidance/files/" + filename)
            assert response.status_code == 200
            assert response.content == raw
            assert response.headers["content-type"].startswith("application/pdf")
    asyncio.run(scenario())


def test_original_reader_alias_uses_app_layout_without_changing_its_frozen_source(workspace):
    filename = "dodi_5200_01_change_2_demonstration_reader.html"
    raw = (ORIGINAL_ROOT / "source" / filename).read_bytes()

    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get("/guidance/files/" + filename)
            assert response.status_code == 200
            assert response.content != raw
            assert any(tag == "header" and "site-header" in attrs.get("class", "")
                       for tag, attrs in Page(response.text).elements)
            assert (ORIGINAL_ROOT / "source" / filename).read_bytes() == raw
    asyncio.run(scenario())
