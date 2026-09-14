import re

HARAM_TITLE_KEYWORDS = [
    # Crypto & speculation
    "crypto",
    "bitcoin",
    "nft",
    "memecoin",
    "shitcoin",
    "airdrop",
    "token sale",
    "ico",
    "yield farming",
    # Gambling
    "gambling",
    "betting",
    "casino",
    "sportsbook",
    "bet365",
    "draftkings",
    "fanduel",
    "lottery",
    "slot machine",
    # Adult content
    "porn",
    "xxx",
    "onlyfans",
    # Movies & TV shows
    "movie review",
    "tv show",
    "netflix",
    "disney+",
    "hbo",
    "prime video",
    "streaming series",
    "season premier",
    "trailer",
    "box office",
]

# Not haram but not relevant for the newsletter
FILTERED_TITLE_KEYWORDS = [
    # Matrimonial / matchmaking
    "wanted groom",
    "wanted bride",
    "matrimonial",
    "matchmaking",
    "nikah",
    "rishta",
    "bride wanted",
    "groom wanted",
    "marriage proposal",
    "matrimony",
    # Health / medical — only filter clearly non-tech articles
    # (allow health-tech, med-tech, AI in healthcare, etc.)
    "vaccine",
    "vaccination",
    "covid",
    "coronavirus",
    "pandemic",
    "clinical trial",
    "drug trial",
    "fda approval",
    "pharmaceutical",
    "health study",
    "medical study",
    "outbreak",
    "who declares",
    # Non-tech manufacturing / energy
    "battery manufacturing",
    "battery plant",
    "oil",
    "gas pipeline",
    "crude",
    "opec",
    "fossil fuel",
    "coal",
    "refinery",
    # Music / entertainment (not tech)
    # Note: company names like "spotify" alone are NOT filtered — only
    # clearly non-tech music content is caught here
    "music streaming service",
    "album release",
    "new single",
    "concert tour",
    "music festival",
    "billboard hot",
    "grammy",
    "songwriter",
    "record label",
    "apple music",
    "tidal music",
    "pandora",
    "soundcloud",
    "bandcamp",
    "live nation",
    "ticketmaster",
]

# Whole-word patterns for FILTERED_TITLE_KEYWORDS — prevents single words like
# "oil"/"coal" from matching inside "toil"/"soil"/"coalition". Optional trailing
# "s" preserves plural forms ("vaccines", "album releases"). HARAM_TITLE_KEYWORDS
# intentionally stays substring-based — over-filtering haram content is safe.
FILTERED_PATTERNS = [
    re.compile(r"\b" + re.escape(kw) + r"s?\b")
    for kw in FILTERED_TITLE_KEYWORDS
]


def is_halal_friendly(title, summary=""):
    text = (title + " " + summary).lower()
    for kw in HARAM_TITLE_KEYWORDS:
        if kw in text:
            return False
    for pat in FILTERED_PATTERNS:
        if pat.search(text):
            return False
    return True
