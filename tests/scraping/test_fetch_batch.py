"""Coverage rules for the batch JD fetch (tools/scraping/job_scrape_listing.py).

THE AUDIT THIS CAME FROM (2026-09-15). The pipeline pre-ranked stubs on TITLE
alone, cut a shortlist, and fetched JDs only for the shortlist. A title-only
score has four possible values (0/33/67/100), so a role whose title carries no
profile keyword ("Software Engineer, Agents", "Product Engineer") scored 0 and
never got a JD however good the advert was. Measured over two sweeps: 290 of 368
survivors never fetched, then 22 of 37 and 26 of 38.

The rule now: every survivor gets a JD, the pre-rank decides only the ORDER, and
a cap that bites has to NAME what it skipped. These tests pin that, with no
browser: plan_batch is pure.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "scraping"))

import job_scrape_listing as J  # noqa: E402


def _stub(company, position, fit=None, desc=""):
    j = {"company": company, "position": position, "link": f"https://fixture.co.uk/{position}",
         "description": desc}
    if fit is not None:
        j["fit_score"] = fit
    return j


def test_the_cap_spends_its_budget_on_the_highest_preranks():
    jobs = [_stub("Acme", "a", 0), _stub("Northgate", "b", 67),
            _stub("Beacon", "c", 33), _stub("Calder", "d", 100)]
    _, to_fetch, over = J.plan_batch(jobs, 2)
    assert [j["position"] for j in to_fetch] == ["d", "b"]
    assert [j["position"] for j in over] == ["c", "a"], "the cap falls on the lowest"


def test_nothing_is_dropped_by_the_cap():
    """The whole point. A capped stub is returned, flagged, and countable."""
    jobs = [_stub("Acme", str(i), i) for i in range(10)]
    have, to_fetch, over = J.plan_batch(jobs, 3)
    assert len(have) + len(to_fetch) + len(over) == 10


def test_stubs_that_already_carry_a_jd_are_not_refetched():
    """ATS adapters embed the JD. Re-fetching one through a browser re-exposes it
    to Cloudflare for nothing, and the workflow's 'filter these out first' step
    was a thing to remember rather than a thing enforced."""
    jobs = [_stub("Acme", "ats", 50, desc="We are hiring an engineer."),
            _stub("Northgate", "linkedin", 50)]
    have, to_fetch, over = J.plan_batch(jobs, 10)
    assert [j["position"] for j in have] == ["ats"]
    assert [j["position"] for j in to_fetch] == ["linkedin"]
    assert over == []


def test_an_inline_jd_does_not_consume_the_budget():
    """A sweep that is mostly ATS rows must still fetch every aggregator stub."""
    jobs = ([_stub("Acme", f"ats{i}", 90, desc="JD text") for i in range(20)]
            + [_stub("Northgate", f"li{i}", 10) for i in range(3)])
    have, to_fetch, over = J.plan_batch(jobs, 3)
    assert len(have) == 20
    assert len(to_fetch) == 3 and over == []


def test_a_negative_cap_means_no_cap():
    jobs = [_stub("Acme", str(i), i) for i in range(200)]
    _, to_fetch, over = J.plan_batch(jobs, -1)
    assert len(to_fetch) == 200 and over == []


def test_unscored_stubs_still_get_fetched_and_sort_last():
    """A stub with no fit_score is not evidence of a bad role, only of a step not
    run. It must never be silently preferred over a scored one, nor dropped."""
    jobs = [_stub("Acme", "unscored"), _stub("Northgate", "scored", 20)]
    _, to_fetch, over = J.plan_batch(jobs, 2)
    assert [j["position"] for j in to_fetch] == ["scored", "unscored"]
    assert over == []


def test_the_default_cap_covers_a_real_sweep():
    """150 was chosen against measured sweeps: 37 and 38 survivors at a 4-day
    window, 368 at 30 days. The default must not bite on an ordinary run, so it
    is pinned here: lowering it silently would re-introduce the coverage gap."""
    src = Path(J.__file__).read_text(encoding="utf-8")
    assert '"--max-fetch", type=int, default=150' in src


def test_fetch_batch_flags_and_returns_capped_stubs(monkeypatch):
    """End to end through fetch_batch with the browser stubbed out."""
    class _FakePage:
        pass

    class _FakeCtx:
        def __enter__(self):
            return _FakePage()

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(J, "open_browser", lambda: _FakeCtx())
    monkeypatch.setattr(J, "polite_delay", lambda *a, **k: None)
    monkeypatch.setattr(J, "_grab_html", lambda page, url, *a, **k: ("<html></html>", True))
    monkeypatch.setattr(J, "extract_description",
                        lambda html: {"description": "fetched body"})

    jobs = [_stub("Acme", "top", 90), _stub("Northgate", "low", 1),
            _stub("Beacon", "inline", 50, desc="already here")]
    out = J.fetch_batch(jobs, max_fetch=1)

    by_pos = {j["position"]: j for j in out}
    assert len(out) == 3, "everything comes back"
    assert by_pos["top"]["description"] == "fetched body"
    assert by_pos["inline"]["description"] == "already here", "not re-fetched"
    assert by_pos["low"]["_jd_unfetched"] == "cap"
    assert not (by_pos["low"].get("description") or "").strip()


def test_a_refetched_stub_loses_its_stale_cap_flag(monkeypatch):
    """Re-running the batch on its own output fetches the capped rows, and the
    `_jd_unfetched` flag must go with them. On 2026-10-24 the second pass fetched
    all 55 capped rows and still reported "55 past the cap", because _merge_jd
    cleared `_jd_blocked` and left `_jd_unfetched` behind."""
    monkeypatch.setattr(J, "extract_description",
                        lambda html: {"description": "a real advert"})
    stub = {"position": "X", "link": "https://example.com/1",
            "_jd_unfetched": "cap", "_jd_blocked": True}
    merged = J._merge_jd(stub, "<html></html>")
    assert merged["description"] == "a real advert"
    assert "_jd_unfetched" not in merged
    assert "_jd_blocked" not in merged
