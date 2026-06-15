"""Offline tests for the Instagram adapter parser/classifier (no network)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from scraping import instagram_search as ig  # noqa: E402

# GraphQL shape (edge_media_to_caption) and api/v1 shape (caption) coexist in IG
# responses; the parser must handle both, wherever they sit in the JSON tree.
GRAPHQL = {"data": {"user": {"edge_owner_to_timeline_media": {"edges": [
    {"node": {
        "shortcode": "ABC123",
        "taken_at_timestamp": 1_750_000_000,   # 2025-06-15 UTC
        "owner": {"username": "studioone"},
        "edge_media_to_caption": {"edges": [
            {"node": {"text": "We're hiring a Part II architectural assistant. Apply by Friday."}}]},
    }}]}}}}

APIV1 = {"items": [
    {"code": "XYZ789", "taken_at": 1_750_500_000, "user": {"username": "studiotwo"},
     "caption": {"text": "New project photos from our Hackney house."}},
    {"code": "JOB456", "taken_at": 1_750_600_000, "user": {"username": "studiotwo"},
     "caption": {"text": "Join our team: looking for a computational designer in London."}},
]}


def test_find_posts_both_shapes():
    posts = ig.find_posts([GRAPHQL, APIV1])
    by_code = {p["shortcode"]: p for p in posts}
    assert set(by_code) == {"ABC123", "XYZ789", "JOB456"}
    g = by_code["ABC123"]
    assert g["url"] == "https://www.instagram.com/p/ABC123/"
    assert g["owner"] == "studioone"
    assert g["taken_at"] == "2025-06-15"
    assert "Part II" in g["caption"]
    assert by_code["XYZ789"]["caption"].startswith("New project")


def test_find_posts_parses_raw_string_bodies_and_dedups():
    import json
    posts = ig.find_posts([json.dumps(GRAPHQL), json.dumps(GRAPHQL)])  # same body twice
    assert len(posts) == 1  # deduped by shortcode


def test_extract_shortcodes():
    html = """
    <div><a href="/p/ABC123/"><img></a>
    <a href="/p/ABC123/">dup</a>
    <a href="/reel/REEL99/">reel</a>
    <a href="/zahahadidarchitects/">profile link, ignore</a>
    <a href="https://www.instagram.com/p/XYZ_8-8/?img_index=1">full url</a></div>
    """
    codes = ig.extract_shortcodes(html)
    shorts = [c["shortcode"] for c in codes]
    assert shorts == ["ABC123", "REEL99", "XYZ_8-8"]  # deduped, ordered, reels included
    assert codes[0]["url"] == "https://www.instagram.com/p/ABC123/"


def test_is_hiring():
    assert ig.is_hiring("We're hiring a Part II assistant")
    assert ig.is_hiring("Join our team: computational designer wanted")
    assert ig.is_hiring("Applications are open for our 2026 placement")
    assert not ig.is_hiring("New project photos from our Hackney house")
    assert not ig.is_hiring("")


def test_guess_role():
    assert ig.guess_role("We're hiring a Part II architectural assistant").lower().startswith("part")
    assert "computational designer" in ig.guess_role("looking for a computational designer").lower()
    assert ig.guess_role("") == "Open role - see caption"


def test_post_to_job_shape_and_hiring_filter():
    posts = ig.find_posts([GRAPHQL, APIV1])
    hiring = [ig.post_to_job(p) for p in posts if ig.is_hiring(p["caption"])]
    assert len(hiring) == 2  # the project-photos post is dropped
    j = hiring[0]
    assert j["source"] == "Instagram"
    assert j["link"].startswith("https://www.instagram.com/p/")
    assert j["description"] and j["posted"]
