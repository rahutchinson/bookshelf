"""Genre detection and symbol mapping for book spines."""

# Genre → (symbol, short label)
# Symbols are simple unicode characters that render well in most fonts
GENRE_MAP: dict[str, tuple[str, str]] = {
    "sci-fi":      ("\u2726", "SCI-FI"),       # ✦
    "fantasy":     ("\u2605", "FANTASY"),       # ★
    "mystery":     ("\u25C8", "MYSTERY"),       # ◈
    "thriller":    ("\u26A0", "THRILLER"),      # ⚠
    "romance":     ("\u2665", "ROMANCE"),       # ♥
    "horror":      ("\u2620", "HORROR"),        # ☠
    "non-fiction": ("\u25A0", "NON-FICTION"),    # ■
    "self-help":   ("\u2B50", "SELF-HELP"),     # ⭐
    "history":     ("\u231B", "HISTORY"),       # ⌛
    "biography":   ("\u270E", "BIOGRAPHY"),     # ✎
    "literary":    ("\u2043", "LITERARY"),      # ⁃
    "adventure":   ("\u2694", "ADVENTURE"),     # ⚔
    "tech":        ("\u2699", "TECH"),          # ⚙
    "philosophy":  ("\u03A6", "PHILOSOPHY"),    # Φ
    "science":     ("\u2697", "SCIENCE"),       # ⚗
}

# Keywords in tags or titles that map to genres
TAG_KEYWORDS: dict[str, list[str]] = {
    "sci-fi": [
        "science fiction", "sci-fi", "scifi", "space opera", "cyberpunk",
        "dystopia", "dystopian", "post-apocalyptic", "alien", "robot",
    ],
    "fantasy": [
        "fantasy", "magic", "dragon", "sword", "sorcery", "wizard",
        "mytholog", "fae", "fairy",
    ],
    "mystery": [
        "mystery", "detective", "whodunit", "crime fiction",
    ],
    "thriller": [
        "thriller", "suspense", "espionage", "spy",
    ],
    "romance": [
        "romance", "love story", "romantic",
    ],
    "horror": [
        "horror", "gothic", "supernatural", "paranormal",
    ],
    "self-help": [
        "self-help", "self help", "personal development", "productivity",
        "habit", "mindset", "motivation", "discipline", "psychology",
        "stuck", "inertia", "self-control",
    ],
    "history": [
        "history", "historical", "ancient", "medieval", "civil war",
        "world war", "empire",
    ],
    "biography": [
        "biography", "memoir", "autobiography", "life of",
    ],
    "adventure": [
        "adventure", "quest", "expedition", "survival",
    ],
    "philosophy": [
        "philosophy", "stoic", "stoicism", "ethics", "existential",
    ],
    "science": [
        "science", "physics", "biology", "chemistry", "quantum",
        "lightning", "mathematical",
    ],
    "tech": [
        "programming", "software", "computer", "hacking", "code",
        "daemon", "algorithm", "cyber", "network",
    ],
}

# Well-known titles/authors for direct mapping
KNOWN_BOOKS: dict[str, str] = {
    "dune": "sci-fi",
    "neuromancer": "sci-fi",
    "foundation": "sci-fi",
    "snow crash": "sci-fi",
    "the martian": "sci-fi",
    "project hail mary": "sci-fi",
    "artemis": "sci-fi",
    "three-body problem": "sci-fi",
    "dark forest": "sci-fi",
    "death's end": "sci-fi",
    "ball lightning": "sci-fi",
    "murderbot": "sci-fi",
    "we are legion": "sci-fi",
    "we are bob": "sci-fi",
    "i, robot": "sci-fi",
    "blackcollar": "sci-fi",
    "wakers": "sci-fi",
    "day zero": "sci-fi",
    "daemon": "tech",
    "discipline is destiny": "philosophy",
    "science of stuck": "self-help",
    "empire of things": "history",
}

KNOWN_AUTHORS: dict[str, str] = {
    "isaac asimov": "sci-fi",
    "frank herbert": "sci-fi",
    "william gibson": "sci-fi",
    "neal stephenson": "sci-fi",
    "andy weir": "sci-fi",
    "cixin liu": "sci-fi",
    "martha wells": "sci-fi",
    "orson scott card": "sci-fi",
    "timothy zahn": "sci-fi",
    "arthur c. clarke": "sci-fi",
    "philip k. dick": "sci-fi",
    "daniel suarez": "tech",
    "ryan holiday": "philosophy",
}


def detect_genre(
    title: str,
    authors: list[str],
    tags: list[str] | None = None,
) -> tuple[str, str] | None:
    """Detect genre and return (symbol, label) or None.

    Priority: explicit tags > known books > known authors > keyword matching.
    """
    title_lower = title.lower()
    tags_lower = [t.lower() for t in (tags or [])]
    all_text = " ".join(tags_lower + [title_lower])

    # 1. Check explicit tags from library
    if tags_lower:
        for genre, keywords in TAG_KEYWORDS.items():
            for kw in keywords:
                if any(kw in tag for tag in tags_lower):
                    return GENRE_MAP[genre]

    # 2. Check known book titles
    for known_title, genre in KNOWN_BOOKS.items():
        if known_title in title_lower:
            return GENRE_MAP[genre]

    # 3. Check known authors
    for author in authors:
        author_lower = author.lower()
        for known_author, genre in KNOWN_AUTHORS.items():
            if known_author in author_lower:
                return GENRE_MAP[genre]

    # 4. Keyword matching on title
    for genre, keywords in TAG_KEYWORDS.items():
        for kw in keywords:
            if kw in title_lower:
                return GENRE_MAP[genre]

    return None
