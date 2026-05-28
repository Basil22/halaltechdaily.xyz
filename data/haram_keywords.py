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


def is_halal_friendly(title, summary=""):
    text = (title + " " + summary).lower()
    for kw in HARAM_TITLE_KEYWORDS:
        if kw in text:
            return False
    return True
