#!/usr/bin/env python3
"""
Halal Tech Daily — Content Aggregation & Newsletter Sender
Fetches from HN, TechCrunch, Ars Technica, Lobste.rs, Inc42, The Verge, Wired,
Rest of World, Muslim Tech Wire, Fintechnews Middle East.
Filters for halal-friendly content, summarizes, formats HTML email, sends through the configured newsletter provider.
"""

import requests
import time
import re
import html
import os
import secrets
from collections import defaultdict, deque
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit, parse_qs

from config import RESEND_API_KEY, FROM_EMAIL, SUPPORT_URL, NEWSLETTER_EMAIL_PROVIDER
from newsletter_delivery import send_newsletter
from db import (get_db, get_subscriber_token,
                get_approved_flags, save_newsletter_to_archive,
                get_subscribers_by_region, get_regions_for_current_hour,
                claim_newsletter_send, finish_newsletter_send, init_newsletter_sends_table,
                get_all_active_sources, get_source_key_map, source_name_to_key,
                get_setting, get_hadiths, get_last_send,
                update_subscriber_token)
from data.haram_keywords import is_halal_friendly
from data.friday import FRIDAY_HADITH, FRIDAY_QURAN, SUNNAH_ACTIONS, FRIDAY_BLESSINGS

IST = timezone(timedelta(hours=5, minutes=30))


# Display order for category sections in the newsletter (clean, emoji-free labels)
CATEGORY_ORDER = ["AI & Agents", "Startups & Funding", "MENA & Asia Tech",
                  "Dev Tools & Engineering", "Security", "Big Tech",
                  "Cloud & Infrastructure", "General Tech"]


def _is_preferences_link(link):
    """True when the given banner link points at the preferences page.

    Matches on the URL path (`/preferences`), ignoring scheme/host, a trailing
    slash, query string, and fragment — so `https://…/preferences`,
    `/preferences`, `/preferences/`, and `/preferences#flag` all count.
    """
    try:
        path = urlsplit(link).path.rstrip("/")
    except (ValueError, TypeError):
        return False
    if path and not path.startswith("/"):
        path = "/" + path
    return path == "/preferences"


def _has_prefs_token(prefs_url):
    """True when the preferences URL carries a non-empty token parameter."""
    try:
        params = parse_qs(urlsplit(prefs_url).query)
    except (ValueError, TypeError):
        return False
    token = (params.get("token") or [""])[0]
    return bool(token and token.strip())


def get_whats_new(prefs_url=None):
    """Return the What's New announcement as a dict for the email structure,
    or None if inactive/expired. All fields are editable from the config page.

    When the configured banner link points at the preferences page (see
    _is_preferences_link) and a personal `prefs_url` is available, the CTA is
    personalized to the recipient so clicking it opens their own settings.
    Any other banner link is used verbatim — a subscriber token is never
    appended to a non-preferences destination. If the link or link text is
    blank, the CTA is omitted (the box still shows title and message).
    """
    import time as _time
    if get_setting("banner_active") != "1":
        return None
    expiry_str = get_setting("banner_expiry")
    if expiry_str:
        try:
            # Assumes YYYY-MM-DD
            expiry_ts = int(datetime.strptime(expiry_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
            if _time.time() > expiry_ts:
                return None
        except Exception:
            pass

    link = (get_setting("banner_link") or "").strip()
    link_text = (get_setting("banner_link_text") or "").strip()
    if prefs_url and _has_prefs_token(prefs_url) and _is_preferences_link(link):
        fragment = urlsplit(link).fragment
        link = prefs_url + (f"#{fragment}" if fragment else "")
        link_text = "Update my preferences"

    return {
        "title": get_setting("banner_title") or "What's New",
        "description": get_setting("banner_message") or "",
        "link": link,
        "link_text": link_text,
        "color": get_setting("banner_color") or "plum",
    }


def get_user_notification(prefs_url=None, is_default=False):
    """Return the "User Notification" reminder as a dict, or None.

    The audience is hard-limited to subscribers still on **default** preferences
    (preferences_updated_at IS NULL) — the reminder nudges them to set their own.
    Returns None when the card is inactive, expired, or the recipient is not on
    default preferences. Mirrors get_whats_new(): the CTA is personalised with
    the recipient's token when it points at the preferences page.
    """
    import time as _time
    if get_setting("user_notify_active") != "1":
        return None
    if not is_default:
        return None
    expiry_str = get_setting("user_notify_expiry")
    if expiry_str:
        try:
            expiry_ts = int(datetime.strptime(expiry_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
            if _time.time() > expiry_ts:
                return None
        except Exception:
            pass

    link = (get_setting("user_notify_link") or "/preferences").strip()
    link_text = (get_setting("user_notify_link_text") or "").strip() or "Update my preferences"
    if prefs_url and _has_prefs_token(prefs_url) and _is_preferences_link(link):
        fragment = urlsplit(link).fragment
        link = prefs_url + (f"#{fragment}" if fragment else "")

    return {
        "title": get_setting("user_notify_title") or "Update your preferences",
        "description": get_setting("user_notify_message") or "",
        "link": link,
        "link_text": link_text,
        "color": get_setting("user_notify_color") or "plum",
    }


def get_support_config():
    """Return the support card content (editable from the config page), or None
    when disabled. `url` is resolved to absolute form by the renderer."""
    if (get_setting("support_enabled") or "1") != "1":
        return None
    return {
        "url": get_setting("support_url") or SUPPORT_URL,
        "heading": get_setting("support_heading") or "Keep it free",
        "text": get_setting("support_text") or "If this brings you benefit, consider supporting us.",
        "button_text": get_setting("support_button_text") or "Support us",
    }


def get_friday(friday_enabled=True):
    """Return the Friday section as a dict for the email structure,
    or None if not Friday or disabled."""
    if not friday_enabled:
        return None
    now = datetime.now(IST)
    if now.weekday() != 4:  # 4 = Friday
        return None

    # Pick a random blessing for variety
    import random
    random.seed(now.strftime("%Y-%m-%d"))
    blessing = random.choice(FRIDAY_BLESSINGS)

    return {
        "hadith_text": FRIDAY_HADITH["text"],
        "hadith_source": FRIDAY_HADITH["source"],
        "quran_text": FRIDAY_QURAN["text"],
        "quran_attrib": f'{FRIDAY_QURAN["source"]} {FRIDAY_QURAN["ref"]}',
        "sunnah": [{"action": item["action"], "reference": item["reference"]} for item in SUNNAH_ACTIONS],
        "blessing_text": blessing["text"],
        "blessing_source": blessing["source"],
    }


def get_daily_hadith():
    hadiths = get_hadiths()
    if not hadiths:
        # Fallback to hardcoded if DB empty
        from data.hadiths import HADITHS
        day_of_year = datetime.now(IST).timetuple().tm_yday
        h = HADITHS[day_of_year % len(HADITHS)]
        return {"text": h, "source": "Daily Hadith"}
    
    import random
    random.seed(datetime.now(IST).strftime("%Y-%m-%d"))
    h = random.choice(hadiths)
    return {"text": h["content"], "source": h.get("author") or "Hadith"}


def fetch_hn(limit=20):
    try:
        resp = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=10)
        if resp.status_code == 429:
            return []
        ids = resp.json()[:limit]
        stories = []
        for sid in ids:
            try:
                item = requests.get(
                    f"https://hacker-news.firebaseio.com/v0/item/{sid}.json", timeout=5
                ).json()
                if item and item.get("title") and item.get("url"):
                    if is_halal_friendly(item["title"]):
                        score = item.get("score", 0)
                        comments = item.get("descendants", 0)
                        stories.append({
                            "title": item["title"],
                            "url": item["url"],
                            "summary": f"{score} upvotes · {comments} comments on Hacker News",
                            "score": score,
                            "source": "Hacker News",
                        })
            except Exception:
                continue
            time.sleep(0.1)
        return stories
    except Exception as e:
        print(f"HN fetch error: {e}")
        return []


def _url_is_safe(url):
    """Return True only for http(s) URLs that resolve to public IPs.

    Guards the pipeline's outbound fetches (custom-source RSS) against SSRF:
    refuses internal/private/loopback/link-local/reserved addresses so a
    community source can never reach the newsletter host or AWS metadata
    (169.254.169.254).
    """
    from urllib.parse import urlparse
    import socket
    import ipaddress
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        resolved = False
        for family, _, _, _, sockaddr in socket.getaddrinfo(parsed.hostname, None):
            try:
                ip = ipaddress.ip_address(sockaddr[0])
            except ValueError:
                continue
            resolved = True
            if (ip.is_private or ip.is_loopback or ip.is_link_local
                    or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
                return False
        return resolved
    except Exception as e:
        print(f"URL safety check failed ({url}): {e}")
        return False


def _safe_get(url, timeout=15, headers=None, max_hops=5):
    """GET that validates the target (and every redirect hop) as public http(s).

    Returns None when the URL is unsafe or redirects exceed max_hops; otherwise
    the final response with the connection already open.
    """
    from urllib.parse import urljoin
    current = url
    for _ in range(max_hops + 1):
        if not _url_is_safe(current):
            return None
        resp = requests.get(current, timeout=timeout, headers=headers, allow_redirects=False)
        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location")
            resp.close()
            if not location:
                return None
            current = urljoin(current, location)
            continue
        return resp
    return None


def _fetch_feed(url, source_name, limit=10, max_age_hours=24, timeout=15,
                print_notes=True):
    """Fetch and classify one feed. Returns (articles, meta).

    meta records why a feed produced nothing (used by the Telegram
    /sources check command and, later, add-source validation):
      kind: ok | no_fresh | filtered | html | feed_error | empty_feed |
            http_403 | http_429 | http_4xx | unsafe | exception
      http_status, total_items, old, filtered, error
    """
    meta = {"kind": "exception", "http_status": None, "total_items": 0,
            "old": 0, "filtered": 0, "error": None}

    def note(msg):
        if print_notes:
            print(msg)

    try:
        import feedparser
        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; HalalTechDaily/1.0; +https://halaltechdaily.xyz)",
            "Accept": "application/rss+xml, application/xml, text/xml, */*",
        }
        resp = _safe_get(url, timeout=timeout, headers=headers)
        if resp is None:
            meta["kind"] = "unsafe"
            note(f"RSS fetch error ({source_name}): blocked (unsafe URL or redirect loop) — is the source URL a real feed?")
            return [], meta
        meta["http_status"] = resp.status_code
        if resp.status_code == 429:
            meta["kind"] = "http_429"
            note(f"RSS fetch error ({source_name}): HTTP 429 — source is rate-limiting/throttling us")
            return [], meta
        if resp.status_code >= 400:
            meta["kind"] = "http_403" if resp.status_code == 403 else "http_4xx"
            note(f"RSS fetch error ({source_name}): HTTP {resp.status_code} — feed missing or bot-blocked (Cloudflare/anti-scrape)")
            return [], meta
        content_type = (resp.headers.get("Content-Type") or "").lower()
        feed = feedparser.parse(resp.content)
        meta["total_items"] = len(feed.entries)
        if not feed.entries:
            hint = ""
            if "html" in content_type:
                meta["kind"] = "html"
                hint = " — got an HTML page: source URL is a homepage, not a feed"
            elif feed.bozo:
                meta["kind"] = "feed_error"
                meta["error"] = str(feed.bozo_exception)[:200]
                hint = f" — feed parse error: {str(feed.bozo_exception)[:120]}"
            else:
                meta["kind"] = "empty_feed"
            note(f"RSS fetch error ({source_name}): feed returned 0 items{hint}")
            return [], meta
        articles = []
        old_count = filtered_count = 0
        for entry in feed.entries[:limit]:
            # Skip articles older than the age window (default 24 hours)
            published = entry.get("published_parsed") or entry.get("updated_parsed")
            if published:
                try:
                    import time as _time
                    pub_ts = _time.mktime(published)  # type: ignore[arg-type]
                    if pub_ts < _time.time() - max_age_hours * 3600:
                        old_count += 1
                        continue
                except (TypeError, ValueError, OverflowError):
                    pass  # keep article if date is unparseable
            title = html.unescape(entry.get("title", "").strip())
            link = entry.get("link", "").strip()
            summary_raw = entry.get("summary", "") or entry.get("description", "")
            summary = re.sub(r'<[^>]+>', '', summary_raw).strip()[:200]
            summary = html.unescape(summary)
            if title and link and is_halal_friendly(title, summary):
                articles.append({"title": title, "url": link, "summary": summary, "source": source_name})
            elif title and link:
                filtered_count += 1
        meta["old"] = old_count
        meta["filtered"] = filtered_count
        if articles:
            meta["kind"] = "ok"
            return articles, meta
        if old_count and not filtered_count:
            meta["kind"] = "no_fresh"
        elif filtered_count and not old_count:
            meta["kind"] = "filtered"
        elif old_count and filtered_count:
            meta["kind"] = "no_fresh"  # meta carries both counts for the report
        else:
            meta["kind"] = "empty_feed"
        why = []
        if old_count:
            why.append(f"{old_count}/{min(meta['total_items'], limit)} item(s) older than the 24h fetch window")
        if filtered_count:
            why.append(f"{filtered_count} item(s) removed by the haram content filter")
        if why:
            note(f"RSS fetch note ({source_name}): 0 of {meta['total_items']} feed item(s) kept — " + "; ".join(why))
        return [], meta
    except Exception as e:
        meta["kind"] = "exception"
        meta["error"] = str(e)
        note(f"RSS fetch error ({source_name}): {e}")
        return [], meta


def fetch_rss(url, source_name, limit=10):
    """Daily-pipeline entry point: fetch articles, printing 0-result reasons."""
    articles, _meta = _fetch_feed(url, source_name, limit=limit, print_notes=True)
    return articles


def probe_source(src):
    """Probe one source for the /sources check command. Never prints.

    Returns a flat dict: name, url, kind, http_status, total_items, old,
    filtered, count (articles produced), error.
    """
    name = src.get("name", "?")
    url = src.get("url", "")
    limit = src.get("fetch_limit") or 10
    if src.get("source_type") == "hn":
        try:
            articles = fetch_hn(limit=limit)
            kind = "ok" if articles else "empty_feed"
            error = None
        except Exception as exc:
            articles, kind, error = [], "exception", str(exc)
        return {"name": name, "url": url, "kind": kind, "http_status": None,
                "total_items": None, "old": 0, "filtered": 0,
                "count": len(articles), "error": error}
    articles, meta = _fetch_feed(url, name, limit=limit, timeout=10,
                                 print_notes=False)
    meta.update({"name": name, "url": url, "count": len(articles)})
    return meta


def summarize_article(article):
    summary = article.get("summary", "")
    if summary:
        clean = summary[:150].strip()
        return clean + "..." if len(summary) > 150 else clean
    return f"Discussion on {article.get('source', '')}"


def categorize(title):
    import re
    t = title.lower()

    def has_word(w):
        """Match whole words only — avoids 'ai' matching 'raises' or 'api'."""
        return bool(re.search(r'\b' + re.escape(w) + r'\b', t))

    if any(has_word(w) for w in ["ai", "machine learning", "llm", "gpt", "neural", "deep learning", "model", "openai", "anthropic", "gemini", "agent"]):
        return "AI & Agents", "tech"
    if any(has_word(w) for w in ["startup", "funding", "raised", "series", "vc", "investor", "valuation", "unicorn", "acquired", "ipo", "venture capital", "invests", "raises funding", "seed round", "pre-seed"]):
        return "Startups & Funding", "startups"
    if any(has_word(w) for w in ["india", "indian", "bengaluru", "mumbai", "delhi", "desi", "uae", "dubai", "gcc", "saudi", "malaysia", "indonesia", "mena", "middle east", "fintech"]):
        return "MENA & Asia Tech", "general"
    if any(has_word(w) for w in ["python", "javascript", "rust", "go", "golang", "react", "angular", "docker", "kubernetes", "api", "framework", "library", "open source", "github", "database", "sql"]):
        return "Dev Tools & Engineering", "devtools"
    if any(has_word(w) for w in ["security", "hack", "breach", "vulnerability", "exploit", "ransomware", "cyber", "encryption"]):
        return "Security", "security"
    if any(has_word(w) for w in ["apple", "google", "microsoft", "meta", "amazon", "tesla", "nvidia", "samsung"]):
        return "Big Tech", "bigtech"
    if any(has_word(w) for w in ["cloud", "aws", "azure", "gcp", "serverless", "infra", "devops"]):
        return "Cloud & Infrastructure", "cloud"
    return "General Tech", "general"


def build_sections_structure(categories, cat_order, prefs=None, source_prefs=None,
                             source_key_map=None, max_each=5, user_added_keys=None):
    """Convert the categorized article buckets into the sections structure the email
    renderer consumes. Returns (sections, hero) where hero is the first article of
    the first present section (promoted to the Top Story and excluded from its grid).
    prefs/source_prefs filter by subscriber topic/source preferences (None = include all).
    user_added_keys is the set of preference keys for subscriber-submitted sources;
    those sources are off for a subscriber until they explicitly enable them (missing
    preference means excluded), whereas platform sources are on unless disabled."""
    topic_prefs = prefs or {}
    sections = []
    for cat in cat_order:
        if cat not in categories:
            continue
        cat_key = categories[cat][0].get("_cat_key", "")
        if topic_prefs.get(cat_key) is False:
            continue
        articles = []
        for a in categories[cat][:max_each]:
            src_key = (source_key_map or {}).get(a.get("source", ""), "")
            if src_key:
                pref = source_prefs.get(src_key) if source_prefs else None
                if user_added_keys and src_key in user_added_keys:
                    # Subscriber-submitted source: only included when explicitly enabled.
                    if pref is not True:
                        continue
                elif pref is False:
                    continue
            articles.append({
                "title": a["title"],
                "url": a["url"],
                "summary": summarize_article(a),
                "source": a.get("source", ""),
            })
        if articles:
            sections.append({"label": cat, "articles": articles})

    hero = None
    if sections:
        hero = sections[0]["articles"][0]
        sections[0]["articles"] = sections[0]["articles"][1:]
    return sections, hero


def build_spotlight_structure(muslim_tech_articles, limit=4):
    """Convert Muslim-tech standout articles into the spotlight structure."""
    out = []
    for a in muslim_tech_articles[:limit]:
        out.append({
            "title": a["title"],
            "url": a["url"],
            "summary": summarize_article(a),
            "source": a.get("source", ""),
        })
    return out


def _edition_article_count(sections, hero):
    return sum(len(s["articles"]) for s in sections) + (1 if hero else 0)


FREQUENCY_MIN_DAYS = {
    "daily": 1,
    "every_2_days": 2,
    "weekly": 7,
    "monthly": 30,
}


def _should_send(frequency, last_sent_ts, now_ts=None):
    """Whether a subscriber is due for their frequency's cadence.

    Measured from their last successful send (rolling). Never sent -> send now.
    Daily always sends (same-day duplicates are already prevented by the
    region-level .sent_today.json dedupe).
    """
    if frequency == "daily":
        return True
    min_days = FREQUENCY_MIN_DAYS.get(frequency, 1)
    if last_sent_ts is None:
        return True
    now_ts = now_ts if now_ts is not None else time.time()
    return (now_ts - last_sent_ts) / 86400 >= min_days


def _frequency_bounds(frequency, min_articles, max_articles):
    """Effective article bounds per cadence. Rarely-delivered editions ship fuller:
    weekly/monthly get at least 30 and up to 40 unless the config is stricter.
    max_articles=0 (no cap) stays uncapped."""
    if frequency not in ("weekly", "monthly"):
        return min_articles, max_articles
    eff_max = max(max_articles, 40) if max_articles else 0
    return max(min_articles, 30), eff_max


def _merge_to_minimum(sections, hero, fill_sections, fill_hero, target):
    """Merge articles from the relaxed fill into the personalized base until the
    issue reaches `target` articles. Deduped by URL, base order/hero preserved,
    new categories appended in fill order. Never pulls in articles whose topic
    the subscriber disabled (the fill already respects topic prefs)."""
    seen = set()
    order = []
    result = {}
    if hero:
        seen.add(hero["url"].rstrip("/"))
    for sec in sections:
        order.append(sec["label"])
        result[sec["label"]] = []
        for a in sec.get("articles", []):
            result[sec["label"]].append(a)
            seen.add(a["url"].rstrip("/"))
    if not hero and fill_hero:
        hero = fill_hero
        seen.add(hero["url"].rstrip("/"))
    total = _edition_article_count([{"label": lbl, "articles": result[lbl]} for lbl in order], hero)

    for fsec in fill_sections:
        if total >= target:
            break
        label = fsec["label"]
        if label not in result:
            order.append(label)
            result[label] = []
        for a in fsec.get("articles", []):
            if total >= target:
                break
            key = a["url"].rstrip("/")
            if key in seen:
                continue
            result[label].append(a)
            seen.add(key)
            total += 1

    out_sections = [{"label": lbl, "articles": result[lbl]} for lbl in order if result[lbl]]
    return out_sections, hero, total


def _trim_sections_to_max(sections, hero, max_articles):
    """Trim the tail (last section's last article first) down to max_articles,
    keeping the hero and as much category breadth as possible."""
    while _edition_article_count(sections, hero) > max_articles:
        if not sections:
            break
        sec = sections[-1]
        if len(sec["articles"]) > 1:
            sec["articles"].pop()
        else:
            sections.pop()
    return sections, hero


def build_subscriber_edition(categories, cat_order, topic_prefs=None, source_prefs=None,
                             source_key_map=None, user_added_keys=None, max_each=5,
                             min_articles=20, max_articles=30):
    """Personalized edition bounded by the configured min/max article counts.

    Mirrors build_sections_structure but guarantees each issue carries between
    min_articles and max_articles articles:
    - Below the minimum, articles are topped up from the subscriber's enabled
      topics while ignoring source toggles only (policy A), so a thin selection
      never ships as-is. If even the relaxed pool is short, what exists ships.
    - Above the maximum (max_articles > 0), the tail is trimmed while keeping
      the hero and category breadth.
    Returns (sections, hero, count).
    """
    if max_articles and max_articles < min_articles:
        max_articles = min_articles

    sections, hero = build_sections_structure(
        categories, cat_order, prefs=topic_prefs, source_prefs=source_prefs,
        source_key_map=source_key_map, max_each=max_each, user_added_keys=user_added_keys,
    )
    count = _edition_article_count(sections, hero)

    if count < min_articles:
        fill_sections, fill_hero = build_sections_structure(
            categories, cat_order, prefs=topic_prefs, source_prefs=None,
            source_key_map=source_key_map, max_each=max_each, user_added_keys=None,
        )
        sections, hero, count = _merge_to_minimum(sections, hero, fill_sections, fill_hero, min_articles)

    if max_articles and count > max_articles:
        sections, hero = _trim_sections_to_max(sections, hero, max_articles)
        count = _edition_article_count(sections, hero)

    return sections, hero, count


def _ensure_subscriber_token(subscriber_id):
    """Return the subscriber's preferences/unsubscribe token, or None.

    Every subscriber is created with a token and blanks are backfilled by
    heal_blank_subscriber_tokens(), so this is a plain read in practice. The
    write is kept as a safety net, but it verifies the row was actually
    updated: a missing subscriber_id updates 0 rows, and the token would then
    be embedded in an email link that can never validate.

    Returns None rather than raising, because this runs inside the per-
    subscriber send loop: one unresolvable token must not abort the whole
    send for everybody else.
    """
    token = get_subscriber_token(subscriber_id)
    if token:
        return token
    token = secrets.token_urlsafe(32)
    if update_subscriber_token(subscriber_id, token) != 1:
        print(f"⚠ Subscriber id={subscriber_id} no longer exists — "
              f"cannot issue a preferences link")
        return None
    print(f"⚠ Regenerated missing token for subscriber id={subscriber_id}")
    return token


def build_email(sections, date_str, hadith, prefs_url=None, unsub_url=None,
                preview_mode=False, hero=None, spotlight=None,
                whats_new=None, friday=None, support=None, user_notification=None):
    """Render the complete newsletter HTML from structured content.

    sections = [{"label", "articles": [{title, url, summary, why, source}]}]
    hero = the article dict promoted to the Top Story (usually first article).
    spotlight = [article dicts] or None (Muslim Tech Spotlight).
    hadith = {"text", "source", "ref"} or None.
    whats_new = get_whats_new() result or None.
    user_notification = get_user_notification() result or None (reminder band,
        rendered above the What's New banner; default-prefs audience only).
    friday = get_friday() result or None.
    support = get_support_config() result or None (defaults to the configured
        support card so every caller gets it automatically; pass support=False
        to omit it).
    """
    from email_design import render_newsletter
    if support is None:
        support = get_support_config()
    return render_newsletter({
        "date_str": date_str,
        "sections": sections or [],
        "hero": hero,
        "spotlight": spotlight,
        "hadith": hadith,
        "whats_new": whats_new,
        "user_notification": user_notification,
        "friday": friday,
        "prefs_url": prefs_url,
        "unsub_url": unsub_url,
        "support": support,
    }, preview_mode=preview_mode)


def send_resend_email(to, subject, html, retries=3):
    import re as _re
    plain_text = _re.sub(r'<[^>]+>', '', html)
    plain_text = _re.sub(r'\n{3,}', '\n\n', plain_text).strip()

    for attempt in range(retries):
        resp = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
            json={
                "from": f"Halal Tech Daily <{FROM_EMAIL}>",
                "to": [to],
                "subject": subject,
                "html": html,
                "text": plain_text,
                "headers": {
                    "List-Unsubscribe": "<https://halaltechdaily.xyz/unsubscribe>",
                    "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
                    "Precedence": "bulk",
                    "X-Entity-Ref-ID": f"htd-{datetime.now(IST).strftime('%Y%m%d')}",
                },
            },
        )
        if resp.ok:
            print(f"  ✓ Sent to {to}")
            return True
        if resp.status_code == 429:
            wait = 2 ** attempt
            print(f"  ⏳ Rate limited for {to}, retrying in {wait}s... (attempt {attempt+1}/{retries})")
            time.sleep(wait)
            continue
        print(f"  ✗ Failed to {to}: {resp.status_code} {resp.text}")
        return False
    print(f"  ✗ Failed to {to}: exhausted retries ({retries})")
    return False


def deliver_newsletter(subscriber_id, region, date_key, to, subject, html, unsub_url):
    """Persist a per-recipient attempt before provider submission."""
    attempt_id = claim_newsletter_send(subscriber_id, region, date_key, NEWSLETTER_EMAIL_PROVIDER)
    if attempt_id is None:
        print(f"    Skipping subscriber #{subscriber_id} - edition accepted or submission needs review.")
        return False
    delivery = send_newsletter(
        to, subject, html, resend_sender=send_resend_email,
        headers={
            "List-Unsubscribe": f"<{unsub_url}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            "Precedence": "bulk",
            "X-Entity-Ref-ID": f"htd-{date_key.replace('-', '')}",
        })
    finish_newsletter_send(attempt_id, delivery)
    if delivery["outcome"] != "accepted":
        print(f"    Newsletter send failed: {delivery['code']} - {delivery['message']}")
    if delivery["stop"]:
        raise RuntimeError(f"Newsletter run stopped: {delivery['message']}")
    return delivery["outcome"] == "accepted"


def run_pipeline(region_filter=None):
    now = datetime.now(IST)
    date_str = now.strftime("%A, %B %d, %Y")
    date_key = now.strftime("%Y-%m-%d")
    print(f"\n{'='*60}\nHalal Tech Daily — {date_str}\n{'='*60}")

    # Initialize send tracking table
    init_newsletter_sends_table()

    # Per-issue article bounds (config page)
    def _int_setting(key, default):
        try:
            return int(get_setting(key) or default)
        except ValueError:
            return default

    min_articles = _int_setting("min_articles", 20)
    max_articles = _int_setting("max_articles", 30)

    # ── Fetch articles from all active sources (DB-driven) ─────────────────
    all_articles = []
    db_sources = get_all_active_sources()
    source_key_map = get_source_key_map()
    # Preference keys for subscriber-submitted sources — off for a subscriber
    # until they explicitly enable them (see build_sections_structure).
    user_added_keys = {
        source_name_to_key(s["name"])
        for s in db_sources
        if s.get("added_by_subscriber_id")
    }

    if not db_sources:
        print("No active sources found in DB. Skipping.")
        return

    for src in db_sources:
        name = src["name"]
        stype = src["source_type"]
        limit = src["fetch_limit"]
        print(f"  → {name}...")
        try:
            if stype == "hn":
                articles = fetch_hn(limit=limit)
            else:
                articles = fetch_rss(src["url"], name, limit)
            all_articles.extend(articles)
            print(f"    Got {len(articles)} articles")
        except Exception as e:
            print(f"    ✗ Error: {e}")

    seen = set()
    unique = []
    for a in all_articles:
        url = a["url"].rstrip("/")
        if url not in seen:
            seen.add(url)
            unique.append(a)

    source_queues = defaultdict(deque)
    for a in unique:
        source_queues[a.get("source", "Unknown")].append(a)

    ordered = []
    src_names = [s["name"] for s in db_sources]
    per_source = {name: 0 for name in src_names}
    while len(ordered) < 40:
        added = False
        for src in src_names:
            if per_source[src] >= 6:
                continue
            if source_queues[src] and len(ordered) < 40:
                ordered.append(source_queues[src].popleft())
                per_source[src] += 1
                added = True
        if not added:
            break

    top_articles = ordered[:40]
    print(f"\n📊 Selected {len(top_articles)} articles from {len(unique)} unique")

    # Filter out articles from flagged sources and with flagged topic keywords
    approved_flags = get_approved_flags()
    blocked_sources = [s.lower() for s in approved_flags["source"]]
    blocked_keywords = approved_flags["topic"]  # already lowercase from db

    if blocked_sources or blocked_keywords:
        filtered = []
        for a in top_articles:
            src = a.get("source", "").lower()
            # Check source blocklist
            if any(bs in src or src in bs for bs in blocked_sources):
                print(f"    🚫 Blocked source: {a['source']} — {a['title'][:60]}")
                continue
            # Check topic keyword blocklist
            title_summary = (a["title"] + " " + a.get("summary", "")).lower()
            if any(kw in title_summary for kw in blocked_keywords):
                print(f"    🚫 Blocked keyword: {a['title'][:60]}")
                continue
            filtered.append(a)
        top_articles = filtered
        print(f"📊 After flag filter: {len(top_articles)} articles remain")

    if not top_articles:
        print("No articles found. Skipping.")
        return

    # Build email sections
    hadith = get_daily_hadith()
    categories = defaultdict(list)
    muslim_tech_articles = []
    for article in top_articles:
        src = article.get("source", "")
        if src in ("Muslim Tech Wire",):
            muslim_tech_articles.append(article)
        cat_label, cat_key = categorize(article["title"])
        article["_cat_label"] = cat_label
        article["_cat_key"] = cat_key
        categories[cat_label].append(article)

    # Order categories for consistent output
    cat_order = CATEGORY_ORDER

    # Build per-subscriber emails
    from db import get_preferences

    # Check if there are any confirmed subscribers
    conn = get_db()
    sub_count = conn.execute("SELECT COUNT(*) FROM subscribers WHERE confirmed = 1").fetchone()[0]
    conn.close()

    # Generic (non-personalized) content for previews and the archive edition
    _sections, _hero = build_sections_structure(categories, cat_order)
    _archive_article_count = sum(len(sec["articles"]) for sec in _sections) + (1 if _hero else 0)

    # Always refresh the on-disk preview so /preview never serves stale content.
    # preview_mode=True opens every link in a new tab and keeps the edition neutral.
    try:
        _preview_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "preview.html")
        preview_html = build_email(_sections, date_str, get_daily_hadith(), preview_mode=True,
                                   hero=_hero, spotlight=None,
                                   whats_new=get_whats_new(), friday=None)
        with open(_preview_path, "w") as f:
            f.write(preview_html)
        print("Preview saved.")
    except Exception as e:
        print(f"⚠️ Preview save failed: {e}")

    if sub_count == 0:
        print("No subscribers. Preview saved.")
        return

    print(f"\n📬 Preparing newsletter for {sub_count} confirmed subscriber(s)...")
    sent = 0
    subject = f"Halal Tech Daily — {date_str}"

    # ── Region-aware sending ──────────────────────────────────────────────
    # Check which regions are currently in their 8:30 AM send window
    if region_filter:
        # Cron job targeted a specific region — only send to that region
        force_send = "--force" in sys.argv
        if force_send or region_filter in get_regions_for_current_hour():
            active_regions = [region_filter]
        else:
            active_regions = []
        if not active_regions:
            print(f"\n⏰ {region_filter} is not in the 8:30 AM window right now. Skipping.")
            return
    else:
        active_regions = get_regions_for_current_hour()

    # Filter out regions already sent today (prevents duplicate sends)
    import json as _json
    sent_today_path = "/home/ec2-user/newsletter/.sent_today.json"
    try:
        with open(sent_today_path) as f:
            sent_today = _json.load(f)
    except (FileNotFoundError, _json.JSONDecodeError):
        sent_today = {}

    today_key = now.strftime("%Y-%m-%d")
    already_sent = set(sent_today.get(today_key, []))
    regions_to_send = [r for r in active_regions if r not in already_sent]

    if not regions_to_send:
        if region_filter:
            print(f"\n⏰ {region_filter} already sent today. Skipping.")
        elif not active_regions:
            print("\n⏰ No regions in 8:30 AM window right now. Skipping send.")
        else:
            print(f"\n⏰ Regions {', '.join(active_regions)} already sent today. Skipping.")
        return

    print(f"\n🌍 Regions in 8:30 AM window: {', '.join(active_regions)}")
    if already_sent:
        print(f"   Already sent today: {', '.join(already_sent)}")
    print(f"   Sending to: {', '.join(regions_to_send)}")

    # Get subscribers only in active regions
    sent = 0
    skipped_freq = 0
    total_targeted = 0
    subject = f"Halal Tech Daily — {date_str}"

    for region in regions_to_send:
        region_subs = get_subscribers_by_region(region)
        if not region_subs:
            print(f"   📍 {region}: 0 subscribers")
            continue

        total_targeted += len(region_subs)
        print(f"   📍 {region}: {len(region_subs)} subscriber(s)")

        for sub in region_subs:
            # Frequency gate: skip before doing any work unless the subscriber
            # is due for their cadence (default daily = always).
            frequency = sub.get("frequency") or "daily"
            if not _should_send(frequency, get_last_send(sub["id"])):
                skipped_freq += 1
                print(f"    ⏭ Skipping {sub['email']} ({frequency}) — not due yet.")
                continue
            eff_min, eff_max = _frequency_bounds(frequency, min_articles, max_articles)

            prefs = get_preferences(sub["id"])
            topic_prefs = prefs.get("topic", {})
            source_prefs = prefs.get("source", {})

            # Build the personalized structure filtered by this subscriber's
            # preferences, bounded by the configured min/max article counts.
            sections, hero, _email_count = build_subscriber_edition(
                categories, cat_order, topic_prefs=topic_prefs,
                source_prefs=source_prefs, source_key_map=source_key_map,
                user_added_keys=user_added_keys,
                min_articles=eff_min, max_articles=eff_max,
            )
            if _email_count == 0:
                print(f"    ⏭ Skipping {sub['email']} — no articles left after preferences.")
                continue
            spotlight = build_spotlight_structure(muslim_tech_articles) \
                if (muslim_tech_articles and topic_prefs.get("spotlight") is not False) else None

            # Hadith
            email_hadith = hadith if topic_prefs.get("hadith") is not False else None

            # Friday Jumu'ah box (per-subscriber preference)
            sub_friday = get_friday(friday_enabled=topic_prefs.get("friday") is not False)

            # Build personalized email
            # Personal link token; self-heals if ever missing so the email's
            # preferences/footer links are always personalized. If it cannot be
            # issued, skip this subscriber rather than mailing a link that can
            # never validate — the rest of the send must still go out.
            sub_token = _ensure_subscriber_token(sub["id"])
            if not sub_token:
                print(f"    ⏭ Skipping {sub['email']} — no usable preferences token.")
                continue
            prefs_url = f"https://halaltechdaily.xyz/preferences?token={sub_token}"
            unsub_url = f"https://halaltechdaily.xyz/unsubscribe?token={sub_token}"
            # Per-subscriber What's New with their personal preferences link
            sub_whats_new = get_whats_new(prefs_url=prefs_url)
            # User Notification reminder — only for subscribers still on
            # default preferences (preferences_updated_at IS NULL).
            sub_user_notification = get_user_notification(
                prefs_url=prefs_url,
                is_default=not sub.get("preferences_updated_at"),
            )
            html = build_email(sections, date_str, email_hadith, prefs_url=prefs_url,
                               unsub_url=unsub_url, hero=hero, spotlight=spotlight,
                               whats_new=sub_whats_new, friday=sub_friday,
                               user_notification=sub_user_notification)

            if deliver_newsletter(sub["id"], region, date_key, sub["email"], subject, html, unsub_url):
                sent += 1
            time.sleep(1.0 if NEWSLETTER_EMAIL_PROVIDER == "ses" else 0.6)

    _summary = f"✅ Done! Sent to {sent}/{total_targeted} subscribers across {len(regions_to_send)} region(s)."
    if skipped_freq:
        _summary += f" Skipped {skipped_freq} (not due for their frequency yet)."
    print(f"\n{_summary}")

    # Record which regions were sent today (prevents duplicate sends)
    if sent > 0:
        sent_today[today_key] = list(already_sent | set(regions_to_send))
        with open(sent_today_path, "w") as f:
            _json.dump(sent_today, f)
        print(f"📝 Recorded sent regions for {today_key}: {', '.join(regions_to_send)}")

    # Save to archive (use a generic version without personal links or time-sensitive announcements)
    try:
        archive_html = build_email(_sections, date_str, None, preview_mode=True,
                                   hero=_hero, spotlight=None,
                                   whats_new=None, friday=None)
        # Store only the <body> inner content so the embedded edition never leaks
        # the email's own <body> attributes (background/color) onto the site page.
        _body_match = re.search(r"<body[^>]*>(.*?)</body>", archive_html, re.DOTALL)
        if _body_match:
            archive_html = _body_match.group(1).strip()
        archive_date_str = now.strftime("%B %d, %Y")
        save_newsletter_to_archive(archive_date_str, archive_html, article_count=_archive_article_count)
        print(f"📦 Archived edition for {archive_date_str}")
    except Exception as e:
        print(f"⚠️ Archive save failed: {e}")


if __name__ == "__main__":
    import sys
    region_filter = None
    for i, arg in enumerate(sys.argv):
        if arg == "--region" and i + 1 < len(sys.argv):
            region_filter = sys.argv[i + 1]
    run_pipeline(region_filter=region_filter)
