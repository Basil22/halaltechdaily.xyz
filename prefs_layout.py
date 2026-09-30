"""Preferences page card layout configuration.

The preferences page is built from a registry of preset cards. Each card maps
to one behavioral "kind" (topics, islamic, sources, region, frequency,
custom_source, flag) whose rendering/binding is implemented in the template.

Admins can reorder, hide, and rename cards via the config page; those overrides
are stored as JSON in site_settings under "prefs_card_layout". This module owns
the registry, the default order, the merge, and the strict validation of admin
submissions. The card registry is deliberately data-driven so a future generic
"form builder" (per-card field schemas) can plug in as a natural extension.
"""
import json

from db import get_setting, set_setting

CARD_ID = "id"
CARD_KIND = "kind"
CARD_TITLE = "title"
CARD_DESCRIPTION = "description"
CARD_HIDDEN = "hidden"

# Default (max) length for admin-provided titles/descriptions.
_TITLE_MAX = 120
_DESC_MAX = 500

# card id -> card definition. `kind` is the behavioral class the template
# branches on; title/description are the defaults before any admin override.
CARD_DEFS = {
    "topics": {
        CARD_KIND: "topics",
        CARD_TITLE: "Topics",
        CARD_DESCRIPTION: "",
    },
    "islamic": {
        CARD_KIND: "islamic",
        CARD_TITLE: "Islamic Content",
        CARD_DESCRIPTION: "Only for subscribers who want faith-based content — off by default.",
    },
    "region": {
        CARD_KIND: "region",
        CARD_TITLE: "Delivery Region",
        CARD_DESCRIPTION: "Choose your region so the newsletter arrives at 8:30 AM in your part of the world.",
    },
    "frequency": {
        CARD_KIND: "frequency",
        CARD_TITLE: "Email Frequency",
        CARD_DESCRIPTION: "How often should we email you? Weekly and Monthly editions are fuller so you never miss the week or month's stories.",
    },
    "sources": {
        CARD_KIND: "sources",
        CARD_TITLE: "Sources",
        CARD_DESCRIPTION: "Choose which sources feed your newsletter. Sources added by subscribers appear here once approved — they're off by default until you enable them.",
    },
    "custom_source": {
        CARD_KIND: "custom_source",
        CARD_TITLE: "Add Custom Source",
        CARD_DESCRIPTION: "Enter a website URL. Hermes will check if it has a valid RSS/Atom feed and add it to your sources.",
    },
    "flag": {
        CARD_KIND: "flag",
        CARD_TITLE: "Flag Inappropriate Content",
        CARD_DESCRIPTION: "See a source or topic that doesn't belong? Flag it and it'll be reviewed by the admin.",
    },
}

# Default order of cards on the preferences page.
DEFAULT_ORDER = ["topics", "islamic", "region", "frequency", "sources", "custom_source", "flag"]

SAVED_KEYS = ("order", "hidden", "titles", "descriptions")


def _load_stored():
    """Parse the stored layout overrides; never raise."""
    raw = get_setting("prefs_card_layout") or "{}"
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    return data


def _clean_overrides(stored, fallback_order):
    """Defensively resolve stored overrides into a valid layout structure."""
    if not isinstance(stored, dict):
        stored = {}
    order = stored.get("order")
    if not _is_valid_order(order):
        order = fallback_order
    hidden = stored.get("hidden")
    if isinstance(hidden, list):
        hidden = {k: True for k in hidden if k in CARD_DEFS}
    elif isinstance(hidden, dict):
        hidden = {k: bool(v) for k, v in hidden.items() if k in CARD_DEFS}
    else:
        hidden = {}
    titles = _cap_strings(stored.get("titles"), _TITLE_MAX)
    descriptions = _cap_strings(stored.get("descriptions"), _DESC_MAX)
    return {
        "order": list(order),
        "hidden": hidden,
        "titles": titles,
        "descriptions": descriptions,
    }


def _cap_strings(mapping, limit):
    if not isinstance(mapping, dict):
        return {}
    out = {}
    for k, v in mapping.items():
        if k in CARD_DEFS and isinstance(v, str):
            out[k] = v.strip()[:limit]
    return out


def _is_valid_order(order):
    """order must be a permutation of the known card ids."""
    return (
        isinstance(order, list)
        and len(order) == len(CARD_DEFS)
        and set(order) == set(CARD_DEFS)
    )


def get_layout():
    """Resolve the full (all-card) preferences layout in display order.

    Returns a list of dicts: {id, kind, title, description, hidden}. Always
    returns every card so the admin page can show/hide each one; the
    preferences page filters `hidden`.
    """
    data = _clean_overrides(_load_stored(), DEFAULT_ORDER)
    out = []
    for card_id in data["order"]:
        if card_id not in CARD_DEFS:
            continue
        defn = CARD_DEFS[card_id]
        out.append({
            CARD_ID: card_id,
            CARD_KIND: defn[CARD_KIND],
            CARD_TITLE: data["titles"].get(card_id, defn[CARD_TITLE]),
            CARD_DESCRIPTION: data["descriptions"].get(card_id, defn[CARD_DESCRIPTION]),
            CARD_HIDDEN: bool(data["hidden"].get(card_id, False)),
        })
    return out


def get_visible_layout():
    """Visible cards only, for the preferences page."""
    return [c for c in get_layout() if not c[CARD_HIDDEN]]


def validate_layout(payload):
    """Strictly validate an admin-submitted layout.

    Returns (True, cleaned_dict) on success or (False, error_message). Cleans
    unknown keys, coerces types, and caps string lengths before storage.
    """
    if not isinstance(payload, dict):
        return False, "Payload is not a JSON object."
    for key in payload:
        if key not in SAVED_KEYS:
            return False, f"Unknown field: {key}."
    order = payload.get("order")
    if not _is_valid_order(order):
        return False, "Order must include every card exactly once."
    cleaned = {
        "order": list(order),
        "hidden": {},
        "titles": {},
        "descriptions": {},
    }
    hidden_in = payload.get("hidden")
    if isinstance(hidden_in, list):
        for k in hidden_in:
            if k in CARD_DEFS:
                cleaned["hidden"][k] = True
    elif isinstance(hidden_in, dict):
        for k, v in hidden_in.items():
            if k in CARD_DEFS:
                cleaned["hidden"][k] = bool(v)
    elif hidden_in is not None:
        return False, "hidden must be a list of card ids or an object."
    for field in ("titles", "descriptions"):
        mapping = payload.get(field)
        if mapping is None:
            continue
        if not isinstance(mapping, dict):
            return False, f"{field} must be an object."
        for k, v in mapping.items():
            if k in CARD_DEFS and isinstance(v, str):
                value = v.strip()
                if field == "titles":
                    value = value[:_TITLE_MAX]
                else:
                    value = value[:_DESC_MAX]
                if value:
                    cleaned[field][k] = value
    return True, cleaned


def save_layout(payload):
    """Validate + persist a layout. Returns (True, cleaned) or (False, error)."""
    ok, result = validate_layout(payload)
    if not ok:
        return False, result
    set_setting("prefs_card_layout", json.dumps(result))
    return True, result