# Playbook: scraping Instagram post captions (how the hurdle was solved)

A reproducible record of how `tools/scraping/instagram_search.py` gets open-call captions off Instagram,
the dead-ends, the working method, and how to re-derive it when IG changes (it will). Solved live
against a real session on 2026-06-14. There is no separate operational SOP; this file is the
*technical* writeup, and `workflows/scrape_jobs.md` routes the phase.

## The problem
Instagram is the channel where small collectives/curators post open calls (it's how Cinque found the
Warbling call), but IG actively fights scraping: logged-out access is walled, and the post captions
are **not in the page HTML** — the web app loads them via authenticated XHR after render.

## Prerequisites (non-negotiable)
1. **AdsPower running** with a profile **LOGGED IN to Instagram** (your own account). Without login
   you get the wall. Point `.env: ADSPOWER_IG_PROFILE_ID` at that profile (else the tool falls back
   to the first profile — fine if that's the logged-in one).
2. Drive it with Playwright over CDP via `scraper.AdsPowerFetcher` (already wired).

## What does NOT work (dead-ends — don't repeat these)
1. **Regex the static HTML** for `"caption":"…"` / `edge_media_to_caption` / `accessibility_caption`
   → **0 matches.** Modern IG doesn't ship post captions in the initial HTML.
   *Symptom:* `grep` of the page for words you'd expect in a post ("exhibition", "open call") = 0 hits.
2. **`og:description` meta tag** → returns only the profile summary
   (`"50K followers, 5,224 following, 2,847 posts – see Instagram photos…"`), never post text.
3. **The `web_profile_info` API** — `GET /api/v1/users/web_profile_info/?username=<h>` with header
   `x-ig-app-id: 936619743392459`, fetched from inside the authenticated page → **HTTP 200 but
   `edge_owner_to_timeline_media.edges == []`** (0 posts). IG has locked this endpoint's post list.

## What WORKS — eavesdrop on IG's own authenticated requests
Let IG's *own* logged-in JS fetch the posts, and capture those network responses. We don't make the
API call; we read the ones the page makes.

1. Open the profile page in the authenticated browser:
   `page.goto("https://www.instagram.com/<handle>/")`, settle ~2.5 s.
2. Register a response listener BEFORE/at navigation:
   `page.on("response", handler)`.
3. In the handler, keep response bodies where **all** hold:
   - url contains `graphql` **or** `/api/v1/`
   - `content-type` contains `json`
   - body contains `edge_media_to_caption` **or** `"caption"`
4. **Scroll to trigger lazy-load:** `page.mouse.wheel(0, 4000)` + `wait_for_timeout(~1800)`, ~4–5×.
   This is what makes IG fetch the posts; without scrolling you capture little.
5. After scrolling, `json.loads` each captured body and **recursively** pull captions, handling BOTH
   shapes that coexist:
   - GraphQL: `…->edge_media_to_caption->edges[]->node->text`
   - api/v1:  `…->caption->text`

This is `live_captions()` (capture+scroll) + `find_caps()` (recursive both-shape parser) in
`tools/scraping/instagram_search.py`. `find_caps` is offline-unit-tested (the verified core); `live_captions`
needs the real session. Result on 2026-06-14: 74 captions from `@warblingcollective`, real
OPEN CALL/JOB/SYMPOSIUM captions from `@call_for_curators`.

## Re-debug recipe (when IG changes and captures drop to 0)
Run these inline against the live session to re-find the structure, then update `find_caps`/filters:

```python
# 1) Confirm login (not walled) and that the static HTML still lacks captions:
#    fetch the profile, print len(html) and html.lower().count('exhibition') etc. — expect ~0.
# 2) Capture caption-bearing responses while scrolling (the core test):
grabbed = []
def h(resp):
    try:
        u = resp.url
        if ("graphql" in u or "/api/v1/" in u) and "json" in resp.headers.get("content-type",""):
            b = resp.text()
            if "edge_media_to_caption" in b or '"caption"' in b: grabbed.append(b)
    except Exception: pass
page.on("response", h)
page.goto("https://www.instagram.com/<handle>/", wait_until="domcontentloaded")
page.wait_for_timeout(2500)
for _ in range(5): page.mouse.wheel(0,4000); page.wait_for_timeout(2000)
# 3) If grabbed>0 but find_caps returns 0 → the JSON KEYS changed. Inspect:
#    keys = set(re.findall(r'"([a-z_]{4,30})":', max(grabbed, key=len)))
#    print(sorted(k for k in keys if any(x in k for x in ('text','cap','title','desc'))))
#    then extend find_caps() with the new key path.
```

## 2026-06-14 re-debug finding (JobApp port — capture did NOT reproduce)
Ported the method into JobApp as `tools/scraping/instagram_search.py` (live-capture +
`find_posts`, plus job-specific extras: shortcode/permalink + `taken_at` metadata, a
hiring keyword filter, owner-filtering, early-stop scroll, `--since`). The pure parser
is unit-tested (5 passing). **But the live capture did not reproduce here** — the
target's own timeline never came back.

Diagnostic against `@zahahadidarchitects` (logged-in default JobApp profile, 8 scrolls):
- **only 3 JSON responses total**; url stems `/graphql/query` ×2, `/api/v1/web/fxcal/ig_sso_users/` ×1
- **0 responses contained `edge_owner_to_timeline_media`**
- only **1** had any caption marker, and **0 responses contained the handle string** (`zahahadid`)
- what DID parse out was cross-account noise (`dezeenjobs`, a random user, an ad) — i.e.
  suggested/feed/ad content, never the profile grid.

So scrolling is **not** triggering the profile-grid timeline fetch in this session
(window `mouse.wheel` may not scroll the grid container; or IG moved the timeline to a
different `graphql/query` doc-id for this account/session). The capture mechanism itself
works (responses are intercepted); the *right* response is simply never fired.

**Next time, before re-debugging:** use a DEDICATED throwaway IG account on its own
AdsPower profile (`ADSPOWER_IG_PROFILE_ID`), not a personal account — iterating costs
many live loads and risks a flag. Then work the recipe below, focusing on:
1. Is the grid actually scrolling? Try scrolling a specific element / `page.keyboard.press("End")`
   / clicking into the first post and paging, instead of window wheel.
2. Capture EVERY `graphql/query` body (not just caption-marked ones) and grep the largest
   for `edge_owner_to_timeline_media` / `xdt_api__v1__feed__user_timeline` to find the new
   doc-id and key path, then extend `find_posts`.
3. Confirm the session isn't soft-walled (3 responses for a big account is suspiciously low).

### 2026-06-14 finding #2 — it was the home feed, and the account is cold
Re-debugged with a harder scroll (`End` key + `mouse.wheel` ×6) on `@grimshaw_architects`
from a freshly-created throwaway IG account (same JobApp-LinkedIn AdsPower profile):
- still only **3 JSON responses**; the biggest (84 KB) WAS a media payload
  (`caption`, `code`, `carousel_media`, `edges`, `media_type`…)
- but it contained **0 mentions of "grimshaw"** → it was the logged-in account's **home
  feed / suggested content, not the target's profile grid**. The grid query never fired.

Two causes, in order of importance:
1. **Cold account.** A brand-new IG account is served a throttled/restricted experience
   (feed-only, sparse loads, extra verification). "3 responses + home-feed content" is the
   classic new-account signature. **Warm it up first** (manual use for a few days: verify
   email/phone, follow 20–30 accounts, browse/like) before any automation.
2. **Wrong trigger.** The profile grid paginates via a specific `user timeline` GraphQL doc
   that window-scroll/`End` does not fire. More reliable: read the grid's post links from
   the rendered HTML (`<a href="/p/<code>/">`, which ARE present even though captions are
   not) and then load each post, where the caption arrives via `api/v1`.

**Implemented in response:** `instagram_search.py` now has `--mode posts` (default):
`extract_shortcodes()` pulls codes from the grid HTML (pure, unit-tested) and
`live_capture_via_posts()` visits each post to capture its caption. `--mode scroll` keeps
the original lazy-load path. Neither is verified live yet — both need a WARMED account.

## Guardrails
- **Personal-use, low volume.** A handful of curated handles, modest frequency. IG is ToS-sensitive
  about automation and the logged-in account is the one with skin in the game.
- **Isolated.** IG discovery is wrapped in try/except in `runner.py --instagram` so a break never
  stops the rest of the pipeline.
- **Fragile by nature.** Expect to re-run the re-debug recipe periodically; it's normal maintenance,
  not a regression in our code.