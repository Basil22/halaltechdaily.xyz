"""
email_design.py - Design system + HTML builders for the Halal Tech Daily newsletter.

Single source of truth for the email look: typography, colors, layout structure.
All builders return email-client-safe inline-styled HTML (tables, no reliance on
CSS class support except the single @media block for mobile stacking).

Design direction (agreed):
  - Light theme, paper surface, editorial serif headlines + sans body
  - Pure typography: no emojis anywhere in the rendered mail
  - Full-bleed paper (fills the pane edge to edge), two-column article grid on
    desktop, stacks on mobile; hairlines are background cells, not borders
  - Emerald accent; plum for What's New announcements; gold reserved for
    Muslim-specific blocks (when enabled)
"""

import html as _html
import re as _re
from config import DOMAIN

# ── Design tokens ────────────────────────────────────────────────────
PAGE_BG = "#eceeea"
SURFACE = "#fdfdfb"
SURFACE_ALT = "#f5f6f2"
INK = "#1a1d21"
MUTED = "#5b656f"
FAINT = "#9aa1a9"
LINE = "#e3e4de"
ACCENT = "#0d7a54"
GOLD = "#a4740c"
GOLD_DEEP = "#7d5a08"
PLUM = "#6d4a7a"
PLUM_DEEP = "#55365f"
RUST = "#b3261e"
RUST_DEEP = "#8f1d18"
BLUE = "#1d4ed8"
BLUE_DEEP = "#1a3fa8"

# What's New accent colours selected from the admin config page.
# (accent for the left border + kicker, deep for the CTA link text.)
WHATS_NEW_PALETTE = {
    "plum": (PLUM, PLUM_DEEP),
    "green": (ACCENT, "#0a5f41"),
    "gold": (GOLD, GOLD_DEEP),
    "rust": (RUST, RUST_DEEP),
    "blue": (BLUE, BLUE_DEEP),
}

SERIF = "Georgia, 'Times New Roman', serif"
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"


def _abs_url(url):
    """Resolve a URL to an absolute address for use inside email clients.

    Relative paths (e.g. '/support') are meaningless in most mail clients and
    resolve to the mail provider's host. Prepend the site domain so links always
    point at the newsletter website."""
    if not url:
        return url
    if url.startswith(("http://", "https://", "//")):
        return url
    path = url if url.startswith("/") else f"/{url}"
    return f"https://{DOMAIN}{path}"

# ── Type scale (mirror of static/style.css) ── exactly 2 families, no web fonts; ──
#    DISPLAY : SERIF, weight 700  → wordmark, hero, section numeral/label, titles.
#    TEXT    : SANS,   weight 400  → body, summaries, lede, asides, footer.
#    LABEL   : SANS,   weight 600-700 + letter-spacing → kicker, source, eyebrow,
#              date, footnote heads (the small tracked semibold voice).
#    No monospace in the newsletter (site pages reserve mono for <code> only).

# Fullscreen paper (no container border/max-width; the mail fills the pane).
# Side padding inside the container is 28px desktop, 18px via the media query.

_EMOJI_RE = _re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\u2600-\u27BF"
    "\uFE0F"
    "\u2122"
    "\u2705\u2714\u2716\u274C\u2757\u2753"
    "\u26A0\u26A1\u26FD"
    "\u2B05-\u2B07\u2191\u2193\u2192\u2190"
    "\u2B50\u2728\u2764"
    "]",
    _re.UNICODE,
)


def strip_emoji(text):
    """Remove emoji characters (defensive - content/data layer may still carry them)."""
    if not text:
        return text
    return _EMOJI_RE.sub("", text).strip()


def _esc(text):
    """HTML-escape and trim."""
    return _html.escape(str(text or ""), quote=True)


_MONTH_ABBR = {
    "January": "Jan", "February": "Feb", "March": "Mar", "April": "Apr",
    "May": "May", "June": "Jun", "July": "Jul", "August": "Aug",
    "September": "Sept", "October": "Oct", "November": "Nov", "December": "Dec",
}


def _esc_date_stacked(date_str):
    """Escape the date, split on commas so Sunday / month-day / year
    each land on their own right-aligned line, and shorten long month
    names (September -> Sept) so a line never wraps mid-word."""
    raw = _esc(date_str).replace(", ", ",").replace(",", "<br>")
    for full, short in _MONTH_ABBR.items():
        if full in raw:
            raw = raw.replace(full, short)
    return raw


# ── Media query (single <style> block for the template <head>) ──────
MEDIA_QUERY = """<style>
    @media only screen and (max-width: 480px) {
        .container { width: 100% !important; max-width: 480px !important; border-radius: 0 !important; }
        .half { display: block !important; width: 100% !important; padding: 0 0 18px 0 !important; border-right: none !important; }
        .half.grid-card-left { border-bottom: 1px solid #e3e4de !important; }
        .half.grid-card-right { padding: 16px 0 18px 0 !important; }
        .gutter { padding-left: 18px !important; padding-right: 18px !important; }
        .masthead { padding: 20px 18px 12px 18px !important; }
        .wordmark { font-size: 24px !important; }
        .hero-title { font-size: 19px !important; }
        .footer { padding: 18px !important; }
        .support-text { display: block !important; width: auto !important; padding: 10px 14px 2px !important; }
        .support-cta { display: block !important; width: auto !important; padding: 6px 14px 12px !important; text-align: left !important; }
    }
</style>"""


# ── Small building blocks ────────────────────────────────────────────
def kicker(text, color=ACCENT):
    """Title-case label - the editorial signal."""
    return (
        f'<p style="margin:0; font-family:{SANS}; font-size:10px; font-weight:700; '
        f'letter-spacing:1.2px; color:{color};">{_esc(text)}</p>'
    )


def source_label(source):
    return (
        f'<p style="margin:7px 0 0; font-family:{SANS}; font-size:10.5px; font-weight:600; '
        f'letter-spacing:0.7px; color:{FAINT};">{_esc(source)}</p>'
    )


# ── Article card ─────────────────────────────────────────────────────
def _card_content(title, url, summary, source):
    """Inner stack of one article card (no side padding - caller positions it)."""
    title_html = (
        f'<a href="{_esc(url)}" style="color:{INK}; text-decoration:none;">{_esc(title)}</a>'
    )
    summary_html = (
        f'<p style="margin:6px 0 0; font-family:{SANS}; font-size:13px; line-height:1.55; '
        f'color:{MUTED};">{_esc(summary)}</p>'
    ) if summary else ""
    return (
        f'<p style="margin:0; font-family:{SERIF}; font-size:16px; font-weight:700; '
        f'line-height:1.4; color:{INK};">{title_html}</p>'
        f'{summary_html}'
        f'{source_label(source)}'
    )


def _card_cell(card_html, is_right):
    side = "right" if is_right else "left"
    pad = (
        "padding:0 0 0 12px;"
        if is_right
        else f"padding:0 12px 0 0; border-right:1px solid {LINE};"
    )
    return (
        f'<td class="half grid-card-{side}" valign="top" width="50%" '
        f'style="width:50%; {pad} padding-bottom:36px;">{card_html}</td>'
    )


def _grid_row(cells):
    """One two-column row; the card gutters provide the visual separation."""
    return '<tr>' + _card_cell(cells[0], False) + _card_cell(cells[1], True) + '</tr>'


def _divider_row():
    """Full-width row carrying an inset dividing rule between blocks."""
    return (
        '<tr><td class="gutter" style="padding:18px 28px 0 28px;">'
        f'<div style="height:1px; background:{LINE}; font-size:0; line-height:0;">&nbsp;</div>'
        '</td></tr>'
    )


def _odd_full_row(card_html):
    return f'<tr><td style="padding-bottom:36px;">{card_html}</td></tr>'


def _cards_for(articles):
    """Build the inner card stack for every article dict in a list."""
    return [
        _card_content(
            a.get("title", ""),
            a.get("url", "#"),
            a.get("summary", ""),
            a.get("source", ""),
        )
        for a in articles
    ]


def _card_body(cards, pad_top=16):
    """The two-column/grid body wrapper shared by every section/spotlight."""
    return (
        f'<tr><td class="gutter" style="padding:{pad_top}px 28px 0 28px;">'
        '<table width="100%" cellpadding="0" cellspacing="0" role="presentation">'
        f'{_grid(cards)}'
        '</table>'
        '</td></tr>'
    )


def _feature_card(accent, kicker_text, inner_html, outer_pad, inner_pad):
    """Tinted edge-bordered feature block (hero / whats-new / hadith / friday)."""
    return (
        f'<tr><td class="gutter" style="padding:{outer_pad};">'
        '<table width="100%" cellpadding="0" cellspacing="0" role="presentation">'
        '<tr>'
        f'<td style="background:{SURFACE_ALT}; border-left:3px solid {accent}; '
        f'padding:{inner_pad};">'
        f'{kicker(kicker_text, accent)}'
        f'{inner_html}'
        '</td>'
        '</tr>'
        '</table>'
        '</td></tr>'
    )


def _grid(items):
    """Render article cards as a two-column grid; stack on mobile via media query."""
    out = []
    i = 0
    while i < len(items):
        if i + 1 < len(items):
            out.append(_grid_row([items[i], items[i + 1]]))
            i += 2
        else:
            out.append(_odd_full_row(items[i]))
            i += 1
        if i < len(items):
            out.append(
                '<tr><td colspan="2" style="padding-bottom:16px; border-top:1px solid '
                + LINE + '; font-size:0; line-height:0; height:0; overflow:hidden;">&nbsp;</td></tr>'
            )
    return "\n".join(out)


# ── Section header ───────────────────────────────────────────────────
def _section_header(label, numeral, accent):
    label_html = _esc(strip_emoji(label))
    return (
        f'<tr><td class="gutter" style="padding:22px 28px 0 28px;">'
        '<table width="100%" cellpadding="0" cellspacing="0" role="presentation">'
        '<tr>'
        f'<td valign="middle" width="30" style="padding:0 10px 0 0; font-family:{SERIF}; '
        f'font-style:italic; font-weight:700; font-size:19px; color:{accent}; '
        f'line-height:1.1;">{numeral}</td>'
        f'<td valign="middle" style="padding:0 14px 0 0; font-family:{SERIF}; '
        f'font-size:18px; font-weight:700; color:{INK}; line-height:1.1; '
        f'white-space:nowrap;">{label_html}</td>'
        f'<td valign="middle">&nbsp;</td>'
        '</tr>'
        '</table>'
        f'<div style="margin-top:12px; height:1px; background:{LINE}; font-size:0; line-height:0;">&nbsp;</div>'
        '</td></tr>'
    )


# ── Top-level builders (all return <tr> blocks for the email body) ───
def render_hero(article):
    """Full-width featured top story."""
    if not article:
        return ""
    title = article.get("title", "")
    url = article.get("url", "#")
    summary = article.get("summary", "")
    source = article.get("source", "")
    inner = (
        f'<h2 class="hero-title" style="margin:7px 0 0; font-family:{SERIF}; font-size:21px; '
        f'font-weight:700; line-height:1.35; color:{INK};">'
        f'<a href="{_esc(url)}" style="color:{INK}; text-decoration:none;">{_esc(title)}</a>'
        '</h2>'
        f'<p style="margin:8px 0 0; font-family:{SANS}; font-size:13px; line-height:1.6; '
        f'color:{MUTED};">{_esc(summary)}</p>'
        f'{source_label(source)}'
    )
    return _feature_card(
        ACCENT, "Top Story", inner,
        outer_pad="16px 28px 0 28px",
        inner_pad="20px 22px 18px 22px",
    )


def render_section(label, numeral, articles, accent=ACCENT):
    """One category section: numbered header + two-column article grid."""
    if not articles:
        return ""
    return _section_header(label, numeral, accent) + _card_body(_cards_for(articles))


def render_sections(sections, hero=None):
    """Render all category sections (+ optional hero) as body <tr> rows,
    separated by a single dividing rule."""
    blocks = []
    if hero:
        blocks.append(render_hero(hero))
    for idx, sec in enumerate(sections, 1):
        blocks.append(render_section(sec["label"], f"{idx:02d}", sec["articles"]))
    if not blocks:
        return ""
    out = blocks[0]
    for block in blocks[1:]:
        out = out + "\n" + _divider_row() + "\n" + block
    return out


def render_spotlight(articles):
    """Muslim Tech Spotlight - gold-accented feature block."""
    if not articles:
        return ""
    header = (
        f'<tr><td class="gutter" style="padding:22px 28px 0 28px;">'
        f'{kicker("Spotlight", GOLD)}'
        '<h2 style="margin:5px 0 0; font-family:'
        f'{SERIF}; font-size:20px; font-weight:700; color:{INK}; line-height:1.2;">'
        '<span style="border-bottom:2px solid '
        f'{GOLD};">Muslim Tech Spotlight</span></h2>'
        '</td></tr>'
    )
    return header + _card_body(_cards_for(articles), pad_top=10)


def render_hadith(hadith):
    """Gold editorial block for the daily hadith (opt-in content)."""
    if not hadith:
        return ""
    text = _esc(hadith.get("text", ""))
    source = _esc(hadith.get("source", ""))
    ref = _esc(hadith.get("ref", ""))
    attrib = f"{source}{(' (' + ref + ')') if ref else ''}"
    inner = (
        f'<p style="margin:7px 0 0; font-family:{SERIF}; font-style:italic; font-size:15px; '
        f'line-height:1.6; color:{INK};">&ldquo;{text}&rdquo; &mdash; {attrib}</p>'
        f'<p style="margin:10px 0 0; font-family:{SANS}; font-size:10.5px; font-weight:600; '
        f'letter-spacing:0.7px; color:{FAINT};">'
        'Curated through an ethical lens &middot; No gambling &middot; No crypto shilling &middot; '
        'No clickbait</p>'
    )
    return _feature_card(
        GOLD, "Hadith of the Day", inner,
        outer_pad="4px 28px 18px 28px",
        inner_pad="16px 20px 14px 20px",
    )


def render_user_notification(description, link, link_text, preview_mode=False, color="plum",
                             title="Update your preferences"):
    """Reminder band for subscribers still on default preferences.

    Rendered directly under the masthead, above the What's New banner. Same
    accent-colour palette and card shape as What's New so it reads as part of
    the newsletter. In preview_mode the CTA is plain text (no personal token).
    """
    if not description:
        return ""
    accent, accent_deep = WHATS_NEW_PALETTE.get(color, WHATS_NEW_PALETTE["plum"])
    cta_style = (f'margin:8px 0 0; font-family:{SANS}; font-size:12px; '
                 f'font-weight:700; color:{accent_deep};')
    if link and link_text:
        if not preview_mode:
            cta = (
                f'<p style="{cta_style}">'
                f'<a href="{_esc(_abs_url(link))}" style="color:{accent_deep}; text-decoration:underline;">'
                f'{_esc(link_text)}</a></p>'
            )
        else:
            cta = f'<p style="{cta_style}">{_esc(link_text)}</p>'
    else:
        cta = ""
    inner = (
        f'<p style="margin:6px 0 0; font-family:{SANS}; font-size:13px; line-height:1.6; '
        f'color:{MUTED};">{_esc(description)}</p>'
        + cta
    )
    return _feature_card(
        accent, title, inner,
        outer_pad="16px 28px 0 28px",
        inner_pad="14px 18px 13px 18px",
    )


def render_whats_new(description, link, link_text, preview_mode=False, color="plum",
                     title="What's New", support=None):
    """Announcement card (What's New), matching the Top Story shape.

    The accent colour is chosen from the admin config page (plum/green/gold/
    rust/blue) and applies only to this What's New box. In preview_mode the
    call-to-action is rendered as plain, non-clickable text (the preview's link
    is generic, so clicking it would navigate reviewers away to the preferences
    page); the real email keeps the personalized link. Title and the trailing
    support line come from the config page (support=None hides the line).
    """
    if not description:
        return ""
    accent, accent_deep = WHATS_NEW_PALETTE.get(color, WHATS_NEW_PALETTE["plum"])
    cta_style = (f'margin:8px 0 0; font-family:{SANS}; font-size:12px; '
                 f'font-weight:700; color:{accent_deep};')
    if link and link_text:
        if not preview_mode:
            cta = (
                f'<p style="{cta_style}">'
                f'<a href="{_esc(_abs_url(link))}" style="color:{accent_deep}; text-decoration:underline;">'
                f'{_esc(link_text)}</a></p>'
            )
        else:
            cta = f'<p style="{cta_style}">{_esc(link_text)}</p>'
    else:
        cta = ""
    support_line = ""
    if support and support.get("url"):
        support_line = (
            f'<p style="margin:8px 0 0; font-family:{SANS}; font-size:12px; line-height:1.4; '
            f'color:{MUTED};">Halal Tech Daily is reader-supported. '
            f'<a href="{_esc(_abs_url(support["url"]))}" style="color:{ACCENT}; text-decoration:underline;">'
            f'{_esc(support.get("button_text") or "Support us")} here</a>.</p>'
        )
    inner = (
        f'<p style="margin:6px 0 0; font-family:{SANS}; font-size:13px; line-height:1.6; '
        f'color:{MUTED};">{_esc(description)}</p>'
        + cta
        + support_line
    )
    return _feature_card(
        accent, title, inner,
        outer_pad="16px 28px 0 28px",
        inner_pad="14px 18px 13px 18px",
    )


def render_support(support, preview_mode=False):
    """Compact, muted support card with a subtle outline CTA button.

    `support` is the config-page dict {url, heading, text, button_text} (see
    pipeline.get_support_config). A single quiet row (surface-alt background,
    thin emerald edge) so it fits the design without shouting. The CTA is a
    proper pill button vertically centered against the copy. In preview_mode
    the CTA renders as plain non-clickable text, matching the footer's
    read-only convention. The URL is resolved to absolute form so mail clients
    never resolve '/support' against their own host.
    """
    if not support or not support.get("url"):
        return ""
    url = _abs_url(support["url"])
    if not url:
        return ""
    heading = support.get("heading") or "Keep it free"
    text = support.get("text") or ""
    button_text = support.get("button_text") or "Support us"
    btn_style = (f'display:inline-block; border:1px solid {ACCENT}; '
                 f'border-radius:99px; padding:7px 16px; font-family:{SANS}; '
                 f'font-size:11px; font-weight:700; letter-spacing:0.5px; '
                 f'color:{ACCENT}; text-decoration:none; white-space:nowrap; '
                 f'line-height:1.2; vertical-align:middle;')
    if preview_mode:
        cta = f'<span style="{btn_style}">{_esc(button_text)}</span>'
    else:
        cta = f'<a href="{_esc(url)}" style="{btn_style}">{_esc(button_text)}</a>'
    return (
        f'<tr><td class="gutter" style="padding:0 28px 12px 28px;">'
        '<table width="100%" cellpadding="0" cellspacing="0" role="presentation" '
        f'style="background:{SURFACE_ALT}; border-left:3px solid {ACCENT};">'
        '<tr>'
        f'<td class="support-text" valign="middle" width="72%" '
        f'style="padding:12px 14px 12px 16px;">'
        f'{kicker("Support", ACCENT)}'
        f'<p style="margin:3px 0 0; font-family:{SERIF}; font-size:14px; font-weight:700; '
        f'color:{INK}; line-height:1.25;">{_esc(heading)}</p>'
        f'<p style="margin:3px 0 0; font-family:{SANS}; font-size:11px; line-height:1.45; '
        f'color:{MUTED};">{_esc(text)}</p>'
        '</td>'
        f'<td class="support-cta" valign="middle" width="28%" align="right" '
        f'style="padding:10px 16px 10px 8px;">{cta}</td>'
        '</tr>'
        '</table>'
        '</td></tr>'
    )


def render_friday(hadith_text, hadith_source, quran_text, quran_attrib,
                  sunnah_items, blessing_text, blessing_source):
    """Friday Jumu'ah block - gold card, typographic sunnah list (no icons)."""
    if not hadith_text:
        return ""
    sunnah_rows = ""
    for idx, act in enumerate(sunnah_items, 1):
        action = act.get("action", "")
        ref_txt = act.get("reference", "")
        sunnah_rows += (
            f'<tr>'
            f'<td valign="top" width="18" style="padding:0 8px 0 0; font-family:{SERIF}; '
            f'font-style:italic; font-weight:700; font-size:13px; color:{GOLD};">'
            f'{idx:02d}</td>'
            f'<td valign="top" style="padding:0 0 6px 0; font-family:{SANS}; font-size:13px; '
            f'line-height:1.5; color:{INK};">{_esc(action)}</td>'
            f'<td valign="top" width="1" style="padding:0 0 6px 0; font-family:{SANS}; '
            f'font-size:9px; font-weight:600; letter-spacing:0.8px; '
            f'color:{FAINT}; white-space:nowrap;">{_esc(ref_txt)}</td>'
            '</tr>'
        )
    inner = (
        f'<p style="margin:7px 0 0; font-family:{SERIF}; font-style:italic; font-size:14px; '
        f'line-height:1.6; color:{INK};">&ldquo;{_esc(hadith_text)}&rdquo; &mdash; {_esc(hadith_source)}</p>'
        f'<p style="margin:8px 0 0; font-family:{SERIF}; font-size:13px; line-height:1.6; '
        f'color:{MUTED};">{_esc(quran_text)} &mdash; <em>{_esc(quran_attrib)}</em></p>'
        f'<p style="margin:14px 0 6px 0; font-family:{SANS}; font-size:9.5px; font-weight:700; '
        f'letter-spacing:1.2px; color:{GOLD_DEEP};">Easy Sunnah, Great Reward</p>'
        f'<table width="100%" cellpadding="0" cellspacing="0" role="presentation">'
        f'<tr><td><table width="100%" cellpadding="0" cellspacing="0" role="presentation">{sunnah_rows}</table>'
        '</td></tr></table>'
        f'<p style="margin:10px 0 0; font-family:{SERIF}; font-style:italic; font-size:12.5px; '
        f'line-height:1.6; color:{MUTED};">&ldquo;{_esc(blessing_text)}&rdquo; &mdash; '
        f'<em>{_esc(blessing_source)}</em></p>'
    )
    return _feature_card(
        GOLD, "Friday", inner,
        outer_pad="16px 28px 0 28px",
        inner_pad="16px 20px 14px 20px",
    )


# ── Full-newsletter shell ────────────────────────────────────────────
def _masthead(date_str):
    """Wordmark + tagline + date. Pure serif/sans typography, no glyphs."""
    return (
        f'<tr><td class="masthead" style="padding:28px 28px 0 28px;">'
        '<table width="100%" cellpadding="0" cellspacing="0" role="presentation">'
        '<tr>'
        '<td valign="bottom" style="padding:0 12px 0 0; text-align:left;">'
        f'<p style="margin:0; font-family:{SANS}; font-size:10px; font-weight:700; '
        f'letter-spacing:1.2px; color:{FAINT};">'
        'The Ethical Tech Briefing</p>'
        f'<h1 class="wordmark" style="margin:4px 0 0; font-family:{SERIF}; font-size:30px; '
        f'font-weight:700; letter-spacing:-0.5px; color:{INK}; line-height:1.1;">'
        f'Halal Tech <em style="color:{ACCENT}; font-style:italic;">Daily</em>'
        '</h1>'
        f'<p style="margin:6px 0 0; font-family:{SANS}; font-size:10.5px; color:{MUTED};">'
        'Independent tech, curated with restraint.</p>'
        '</td>'
        f'<td width="1%" valign="bottom" align="right" style="white-space:nowrap; '
        f'padding:0 0 3px 0; font-family:{SANS}; font-size:13px; font-weight:600; '
        f'color:{FAINT};">'
        f'<p style="margin:0; line-height:1.45;">{_esc_date_stacked(date_str)}</p>'
        '</td>'
        '</tr>'
        '</table>'
        f'<div style="margin-top:16px; height:2px; background:{ACCENT}; font-size:0; line-height:0;">&nbsp;</div>'
        '</td></tr>'
    )


def _footer(prefs_url, unsub_url, preview_mode=False):
    """Preferences / Flag Content / Report Issue / Unsubscribe / Visit links + imprint line.

    In preview_mode every item is rendered as plain non-clickable text so the
    footer matches a real send without letting reviewers navigate away.
    """
    parts = []

    def _item(label, url, show):
        if not show:
            return None
        if preview_mode:
            return f'<span style="color:{MUTED};">{label}</span>'
        return f'<a href="{_esc(url)}" style="color:{MUTED}; text-decoration:none;">{label}</a>'

    # Preferences / Flag Content only exist for real sends (personalized links);
    # in preview mode they always render so the footer looks complete.
    parts.append(_item("Preferences", prefs_url or "https://halaltechdaily.xyz/preferences",
                       bool(prefs_url) or preview_mode))
    parts.append(_item("Flag Content", (prefs_url or "https://halaltechdaily.xyz/preferences") + "#flag",
                       bool(prefs_url) or preview_mode))
    parts.append(_item("Report Issue", "https://halaltechdaily.xyz/feedback", True))
    parts.append(_item("Unsubscribe", unsub_url or "https://halaltechdaily.xyz/unsubscribe", True))
    parts.append(_item("Visit Site", "https://halaltechdaily.xyz", True))
    parts = [p for p in parts if p]

    link_html = f'<span style="color:{FAINT};"> &middot; </span>'.join(parts)
    return (
        f'<tr><td class="gutter footer" style="padding:20px 28px 26px 28px; '
        f'border-top:1px solid {LINE};">'
        '<table width="100%" cellpadding="0" cellspacing="0" role="presentation">'
        '<tr><td align="center">'
        f'<p style="margin:0 0 10px 0; font-family:{SANS}; font-size:11px; line-height:2;">'
        f'{link_html}</p>'
        f'<p style="margin:0; font-family:{SANS}; font-size:10px; color:{FAINT};">'
        f'halaltechdaily.xyz &middot; Independent tech briefing</p>'
        '</td></tr>'
        '</table>'
        '</td></tr>'
    )


_SHELL_TOP = (
    '<!DOCTYPE html>'
    '<html lang="en">'
    '<head>'
    '<meta charset="UTF-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
    '<meta http-equiv="Content-Type" content="text/html; charset=UTF-8">'
    '<!--[if mso]>'
    '<style type="text/css">'
    '.container { width: 600px !important; }'
    '</style>'
    '<![endif]-->'
    + MEDIA_QUERY +
    '</head>'
    f'<body style="margin:0; padding:0; background:{PAGE_BG}; font-family:{SANS}; '
    f'-webkit-font-smoothing:antialiased; color:{INK};">'
    f'<table width="100%" cellpadding="0" cellspacing="0" role="presentation" '
    f'style="background:{PAGE_BG};">'
    '<tr><td align="center" style="padding:0;">'
    '<!--[if mso]>'
    '<table width="600" cellpadding="0" cellspacing="0" align="center"><tr><td>'
    '<![endif]-->'
    f'<table width="100%" cellpadding="0" cellspacing="0" role="presentation" '
    f'class="container" style="background:{SURFACE}; width:100%; max-width:none; '
    f'mso-table-lspace:0pt; mso-table-rspace:0pt; border-collapse:separate; '
    'border-spacing:0;">'
)

_SHELL_BOTTOM = (
    '</table>'
    '<!--[if mso]>'
    '</td></tr></table>'
    '<![endif]-->'
    '</td></tr>'
    '</table>'
    '</body>'
    '</html>'
)


def render_newsletter(structure, preview_mode=False):
    """Render the complete standalone newsletter HTML.

    structure keys:
        date_str    str
        sections    [{"label", "articles":[{title, url, summary, source}]}]
        hero        article dict or None (shown as the full-width Top Story)
        spotlight   [article dicts] or None
        hadith      {"text", "source", "ref"} or None
        whats_new   {"title","description","link","link_text","color"} or None
        user_notification  same shape as whats_new or None (rendered above
                     whats_new; audience is default-preferences subscribers)
        friday      {"hadith_text","hadith_source","quran_text","quran_attrib",
                     "sunnah":[{action,reference}], "blessing_text","blessing_source"} or None
        support     {"url","heading","text","button_text"} or None (CTA card; omit/None hides it)
        prefs_url   str or None      (personalized preferences link)
        unsub_url   str or None
    """
    if not structure:
        structure = {}
    body_rows = []
    support = structure.get("support")
    user_notification = structure.get("user_notification")
    if user_notification:
        body_rows.append(render_user_notification(
            user_notification.get("description", ""),
            user_notification.get("link", ""),
            user_notification.get("link_text", ""),
            preview_mode=preview_mode,
            color=user_notification.get("color", "plum"),
            title=user_notification.get("title", "Update your preferences"),
        ))
    whats_new = structure.get("whats_new")
    if whats_new:
        body_rows.append(render_whats_new(
            whats_new.get("description", ""),
            whats_new.get("link", ""),
            whats_new.get("link_text", ""),
            preview_mode=preview_mode,
            color=whats_new.get("color", "plum"),
            title=whats_new.get("title", "What's New"),
            support=support,
        ))
    friday = structure.get("friday")
    if friday:
        body_rows.append(render_friday(
            friday.get("hadith_text"),
            friday.get("hadith_source"),
            friday.get("quran_text"),
            friday.get("quran_attrib"),
            friday.get("sunnah", []),
            friday.get("blessing_text"),
            friday.get("blessing_source"),
        ))
    body_rows.append(render_sections(structure.get("sections", []), structure.get("hero")))
    spotlight = structure.get("spotlight")
    if spotlight:
        body_rows.append(render_spotlight(spotlight))
    hadith = structure.get("hadith")
    if hadith:
        body_rows.append(render_hadith(hadith))
    support = structure.get("support")
    if support:
        body_rows.append(render_support(support, preview_mode=preview_mode))

    content = "\n".join(row for row in body_rows if row)
    inner = _masthead(structure.get("date_str", "")) + content
    inner += _footer(structure.get("prefs_url"), structure.get("unsub_url"),
                     preview_mode=preview_mode)

    out = _SHELL_TOP + inner + _SHELL_BOTTOM
    if preview_mode:
        # Preview: keep links but open in new tab; strip non-article links by removing href behavior
        # For simplicity, inject target="_blank" into all <a> tags and keep them functional
        out = _re.sub(r'<a\b([^>]*)>', r'<a target="_blank" \1>', out)
    return out