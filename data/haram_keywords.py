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
    # Health / medical (not tech)
    "vaccine",
    "vaccination",
    "covid",
    "coronavirus",
    "pandemic",
    "clinical trial",
    "fda approval",
    "drug trial",
    "pharmaceutical",
    "health study",
    "medical study",
    "patient",
    "hospital",
    "treatment for",
    "therapy for",
    "disease",
    "infection",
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
]


def is_halal_friendly(title, summary=""):
    text = (title + " " + summary).lower()
    for kw in HARAM_TITLE_KEYWORDS:
        if kw in text:
            return False
    for kw in FILTERED_TITLE_KEYWORDS:
        if kw in text:
            return False
    return True
