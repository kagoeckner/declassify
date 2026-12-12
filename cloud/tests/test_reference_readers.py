"""Verified publications share the app reader without changing original bytes."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import hashlib
from html.parser import HTMLParser
import json
import shutil
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pypdf import PdfReader

from app import db, guidance, main
from app.settings import Settings


ORIGINAL_ROOT = guidance.GUIDANCE_ROOT
SYNTHETIC_ID = guidance._SYNTHETIC_ID
DESK_URL = "/guidance/read/" + SYNTHETIC_ID
MANIFEST = json.loads((ORIGINAL_ROOT / "guidance_manifest.json").read_text())
PUBLICATIONS = [item for item in MANIFEST["sources"] if not item.get("synthetic")]
SOURCE_ID = "DODM-5200.01-V1-CH3"
PASSWORD = "synthetic-reference-reader-test-password"


class Page(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        self.elements.append((tag, dict(attributes)))

    def csrf(self):
        return next(attrs["value"] for tag, attrs in self.elements
                    if tag == "input" and attrs.get("name") == "csrf_token")

    def iframes(self):
        return [attrs for tag, attrs in self.elements if tag == "iframe"]

    def links(self):
        return [attrs.get("href") for tag, attrs in self.elements if tag == "a"]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "reference-reader.db")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("reference-admin", PASSWORD)
    db.create_regular_user(admin["id"], "reference-analyst", PASSWORD)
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
    initial = await client.get("/login")
    response = await client.post("/login", data={"username": "reference-analyst", "password": PASSWORD,
                                                 "csrf_token": Page(initial.text).csrf()})
    assert response.status_code == 303


def assert_app_reader(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    page = Page(response.text)
    assert sum(tag == "html" for tag, _ in page.elements) == 1
    assert any(tag == "header" and "site-header" in attrs.get("class", "") for tag, attrs in page.elements)
    assert any(tag == "footer" and "site-footer" in attrs.get("class", "") for tag, attrs in page.elements)
    stylesheets = [urlsplit(attrs.get("href", "")) for tag, attrs in page.elements
                   if tag == "link" and attrs.get("rel") == "stylesheet"]
    assert any(url.path == "/static/app.css" and url.netloc in {"", "testserver"}
               and url.scheme in {"", "http"} for url in stylesheets)
    assert response.headers["x-frame-options"] == "DENY"
    policy = response.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in policy and "object-src 'none'" in policy and "frame-src 'self'" in policy
    assert not any(tag == "object" for tag, _ in page.elements)
    assert len(page.iframes()) == 1
    return page


@pytest.mark.parametrize("publication", PUBLICATIONS, ids=lambda item: item["id"])
def test_each_publication_and_legacy_alias_share_reader_and_preserve_pdf_bytes(workspace, publication):
    raw_pdf = (ORIGINAL_ROOT / "source" / publication["filename"]).read_bytes()
    raw_wrapper = (ORIGINAL_ROOT / "source" / publication["reader_filename"]).read_bytes()
    assert hashlib.sha256(raw_pdf).hexdigest() == publication["sha256"]
    assert hashlib.sha256(raw_wrapper).hexdigest() == publication["reader_sha256"]
    metadata = guidance.get_reference_reader(publication["id"])
    assert metadata is not None and metadata["source"]["id"] == publication["id"]
    assert metadata["source"]["local_verified"]
    assert metadata["pdf_page_count"] == len(PdfReader(ORIGINAL_ROOT / "source" / publication["filename"]).pages)
    assert metadata["content"] == raw_pdf

    async def scenario():
        async with browser() as client:
            await login(client)
            canonical = assert_app_reader(await client.get("/guidance/read/" + publication["id"]))
            alias = assert_app_reader(await client.get("/guidance/files/" + publication["reader_filename"]))
            expected = "/guidance/files/" + publication["filename"]
            for page in (canonical, alias):
                iframe = page.iframes()[0]
                assert urlsplit(iframe["src"]).path == expected
                assert parse_qs(urlsplit(iframe["src"]).fragment).get("page") == ["1"]
                assert iframe.get("title")
            assert canonical.iframes()[0]["src"] == alias.iframes()[0]["src"]
            original = await client.get(expected)
            assert original.status_code == 200 and original.content == raw_pdf
            assert original.headers["content-type"].startswith("application/pdf")
            assert original.headers["x-frame-options"] == "SAMEORIGIN"
            assert "frame-ancestors 'self'" in original.headers["content-security-policy"]
            assert "object-src 'self'" in original.headers["content-security-policy"]
    asyncio.run(scenario())
    assert (ORIGINAL_ROOT / "source" / publication["filename"]).read_bytes() == raw_pdf
    assert (ORIGINAL_ROOT / "source" / publication["reader_filename"]).read_bytes() == raw_wrapper


@pytest.mark.parametrize("page_value", ["2", "0", "-3", "invalid", "1.2", "1000000"])
def test_reader_page_selection_is_validated_and_bounded(workspace, page_value):
    count = guidance.get_reference_reader(SOURCE_ID)["pdf_page_count"]
    expected = 2 if page_value == "2" else count if page_value == "1000000" else 1

    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get("/guidance/read/" + SOURCE_ID, params={"page": page_value})
            frame = assert_app_reader(response).iframes()[0]
            assert parse_qs(urlsplit(frame["src"]).fragment).get("page") == [str(expected)]
    asyncio.run(scenario())


def test_reader_page_links_keep_fragments_and_never_inject_page_text(workspace):
    reader_url = main.TEMPLATES.env.filters["reader_page_url"]
    base = "/guidance/read/" + SOURCE_ID + "?existing=value&page=7#section"
    result = urlsplit(reader_url(base, 52))
    assert result.path == "/guidance/read/" + SOURCE_ID
    assert result.fragment == "section"
    assert parse_qs(result.query) == {"existing": ["value"], "page": ["52"]}
    assert reader_url(DESK_URL + "#workflow", None) == DESK_URL + "#workflow"
    assert reader_url(DESK_URL + "#redaction", "") == DESK_URL + "#redaction"
    for value, expected in ((0, "1"), (-2, "1"), ("malformed", "1"), ('2" onclick="alert(1)', "1"), (10000000, "1000")):
        parsed = urlsplit(reader_url("/guidance/read/" + SOURCE_ID, value))
        assert parse_qs(parsed.query).get("page") == [expected]
        assert "alert" not in parsed.query
    for unsupported in (None, "", "/admin/users", "javascript:alert(1)", "//example.invalid/guidance/read/x", "https://example.invalid/guidance/read/x"):
        assert reader_url(unsupported, 2) == guidance.DESK_GUIDE_URL


def test_only_authenticated_successful_fixed_pdfs_allow_same_origin_embedding(workspace):
    publication = PUBLICATIONS[0]

    async def scenario():
        async with browser() as client:
            for path in ("/guidance/read/" + publication["id"], "/guidance/files/" + publication["filename"],
                         "/guidance/files/" + publication["reader_filename"], DESK_URL):
                response = await client.get(path)
                assert response.status_code == 303 and response.headers["location"] == "/login"
                assert response.headers["x-frame-options"] == "DENY"
                assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
                assert "object-src 'none'" in response.headers["content-security-policy"]
            await login(client)
            for path in ("/guidance/read/unknown-source", "/guidance/files/unknown.pdf"):
                response = await client.get(path)
                assert response.status_code == 404 and response.headers["x-frame-options"] == "DENY"
                assert "object-src 'none'" in response.headers["content-security-policy"]
            synthetic = await client.get(DESK_URL)
            assert synthetic.status_code == 200 and not Page(synthetic.text).iframes()
            assert synthetic.headers["x-frame-options"] == "DENY"
    asyncio.run(scenario())


@pytest.mark.parametrize("mutation", ["missing", "tampered_pdf", "metadata_mismatch"])
def test_bad_original_source_cannot_appear_in_a_trusted_app_reader(workspace, mutation):
    publication = next(item for item in PUBLICATIONS if item["id"] == SOURCE_ID)
    path = workspace / "source" / publication["filename"]
    marker = "UNTRUSTED-REFERENCE-READER-CONTENT"
    if mutation == "missing":
        path.unlink()
    elif mutation == "tampered_pdf":
        path.write_bytes(path.read_bytes() + marker.encode())
    else:
        catalogue_path = workspace / "evidence_catalog.json"
        catalogue = json.loads(catalogue_path.read_text())
        next(item for item in catalogue["sources"] if item["id"] == SOURCE_ID)["sha256"] = "0" * 64
        catalogue_path.write_text(json.dumps(catalogue))
    assert guidance.get_reference_reader(SOURCE_ID) is None
    source = next(item for item in guidance.get_guidance_catalog() if item["id"] == SOURCE_ID)
    assert source["app_reader_url"] is None

    async def scenario():
        async with browser() as client:
            await login(client)
            for reader in ("/guidance/read/" + SOURCE_ID,
                           "/guidance/files/" + publication["reader_filename"],
                           "/guidance/files/" + publication["filename"]):
                response = await client.get(reader)
                assert response.status_code == 503
                assert response.headers["content-type"].startswith("text/html")
                assert not Page(response.text).iframes()
                assert marker not in response.text
                assert response.headers["x-frame-options"] == "DENY"
                assert "object-src 'none'" in response.headers["content-security-policy"]
    asyncio.run(scenario())


def test_new_reader_does_not_depend_on_an_old_wrapper_integrity_match(workspace):
    publication = PUBLICATIONS[0]
    path = workspace / "source" / publication["reader_filename"]
    path.write_text("<html>Changed old presentation wrapper</html>")
    source = next(item for item in guidance.get_guidance_catalog() if item["id"] == publication["id"])
    assert source["local_verified"] and not source["reader_verified"]
    assert source["reader_url"] is None
    assert source["app_reader_url"] == "/guidance/read/" + publication["id"]
    assert guidance.get_reference_reader(publication["id"]) is not None

    async def scenario():
        async with browser() as client:
            await login(client)
            assert_app_reader(await client.get(source["app_reader_url"]))
    asyncio.run(scenario())


def test_primary_training_guide_remains_prominent_under_reference_search(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            for path in ("/", "/answers", "/guidance?q=NO-REFERENCE-WILL-MATCH-THIS"):
                response = await client.get(path)
                assert response.status_code == 200
                assert guidance.DESK_GUIDE_URL in Page(response.text).links()
                assert "Analyst Guide" in response.text
                if path == "/":
                    assert 'class="panel primary-guide-feature"' in response.text
            searched = await client.get("/guidance?q=NO-REFERENCE-WILL-MATCH-THIS")
            assert "Historical Declassification Analyst Desk Guide" in searched.text
            assert "synthetic" in searched.text.casefold()
            assert searched.text.index('id="primary-guide-title"') < searched.text.index('id="supporting-publications"')
            normal = await client.get("/guidance")
            links = Page(normal.text).links()
            assert all("/guidance/read/" + publication["id"] in links for publication in PUBLICATIONS)
    asyncio.run(scenario())


def test_passages_keep_provenance_urls_and_gain_correct_canonical_links(workspace):
    synthetic = guidance.get_guidance_passage("syn-redaction")
    assert synthetic is not None
    assert synthetic["reader_url"].endswith(".html#redaction")
    assert synthetic["app_reader_url"] == DESK_URL + "#redaction"
    official = guidance.get_guidance_passage("official-age")
    assert official is not None
    assert "_demonstration_reader.html" in official["reader_url"]
    assert official["app_reader_url"] == "/guidance/read/" + SOURCE_ID
    assert official["pdf_page"] > 0
