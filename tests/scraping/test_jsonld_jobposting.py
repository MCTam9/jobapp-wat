"""schema.org JobPosting extraction.

Regression: Dezeen's only <h1> is the SITE banner, so every single-URL fetch
recorded title="Dezeen Jobs" and company="" — and score_match weights the title
2x, so the score was computed against the wrong string.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.scraping.job_scrape_listing import extract_description  # noqa: E402

DEZEEN_SHAPED = """
<html><head>
<script type="application/ld+json">
{"@context":"http://schema.org/","@type":"JobPosting",
 "datePosted":"2026-07-29T10:57:25+01:00","title":"Part 2 architectural assistant",
 "description":"&lt;p&gt;White Arkitekter has an opportunity.&lt;/p&gt;",
 "hiringOrganization":{"@type":"Organization","name":"White Arkitekter"},
 "jobLocation":{"@type":"Place","address":"London, UK"}}
</script></head>
<body><h1 class="site-title">Dezeen Jobs</h1>
<div class="job-description">%s Salary: Undisclosed</div></body></html>
""" % ("Body copy about the role. " * 20)


def test_jsonld_beats_the_site_banner_h1():
    got = extract_description(DEZEEN_SHAPED)
    assert got["title"] == "Part 2 architectural assistant"
    assert got["company"] == "White Arkitekter"
    assert got["location"] == "London, UK"
    assert got["posted"].startswith("2026-07-29")   # combine_jobs._age_days parses this
    assert got["salary"] == "Undisclosed"


def test_falls_back_to_selectors_without_jsonld():
    html = ('<html><body><h1 class="top-card-layout__title">Data Engineer</h1>'
            '<div class="job-description">%s</div></body></html>' % ("Real body. " * 40))
    got = extract_description(html)
    assert got["title"] == "Data Engineer"
    assert got["location"] == "" and got["posted"] == ""


def test_graph_wrapped_and_postal_address():
    html = """<html><head><script type="application/ld+json">
    {"@graph":[{"@type":"WebPage","name":"ignore me"},
     {"@type":"JobPosting","title":"AI Engineer",
      "hiringOrganization":{"name":"Acme"},
      "jobLocation":[{"address":{"addressLocality":"London","addressCountry":"UK"}}]}]}
    </script></head><body><div class="job-description">%s</div></body></html>""" % ("x " * 200)
    got = extract_description(html)
    assert got["title"] == "AI Engineer"
    assert got["company"] == "Acme"
    assert got["location"] == "London, UK"


def test_malformed_jsonld_is_ignored_not_fatal():
    html = ('<html><head><script type="application/ld+json">{not json</script></head>'
            '<body><h1>Fallback Title</h1><div class="job-description">%s</div>'
            '</body></html>' % ("y " * 200))
    assert extract_description(html)["title"] == "Fallback Title"


def test_jsonld_description_used_when_no_container_matches():
    html = """<html><head><script type="application/ld+json">
    {"@type":"JobPosting","title":"Architect",
     "description":"&lt;p&gt;First line.&lt;/p&gt;&lt;p&gt;Second line.&lt;/p&gt;"}
    </script></head><body></body></html>"""
    got = extract_description(html)
    assert "First line." in got["description"] and "<p>" not in got["description"]
