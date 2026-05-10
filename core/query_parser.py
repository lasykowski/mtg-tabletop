"""
Scryfall-like search syntax parser for local card database queries.

Supports operators:
    c: / color:          — Card color (W, U, B, R, G, colorless, multicolor)
    id: / identity:      — Color identity
    t: / type:           — Type line (partial match)
    o: / oracle:         — Oracle text (partial match)
    kw: / keyword:       — Keyword ability
    mv: / manavalue: / cmc: — Mana value with comparison (=, <, >, <=, >=)
    pow: / power:        — Power with comparison
    tou: / toughness:    — Toughness with comparison
    r: / rarity:         — Rarity (common, uncommon, rare, mythic)
    s: / set: / e:       — Set code
    f: / format:         — Format legality
    a: / artist:         — Artist name (partial match)
    is:                  — Flags: funny, reserved
    -keyword:value       — Negation (prefix -)

Remaining text after extracting operators is used as the FTS name/text query.

Example:
    "dragon c:r t:creature mv>=4 f:modern"
    →  name_query="dragon", filters={colors="R", card_type="creature",
        cmc_min=4.0, format_legal="modern"}
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ParsedQuery:
    """Result of parsing a Scryfall-like search string."""

    name_query: str = ""
    colors: str | None = None
    color_identity: str | None = None
    card_type: str | None = None
    oracle_text: str | None = None
    keywords: str | None = None
    cmc_min: float | None = None
    cmc_max: float | None = None
    cmc_exact: float | None = None
    power_min: str | None = None
    power_max: str | None = None
    toughness_min: str | None = None
    toughness_max: str | None = None
    rarity: str | None = None
    set_code: str | None = None
    format_legal: str | None = None
    artist: str | None = None
    supertype: str | None = None
    subtype: str | None = None
    exclude_funny: bool = True
    is_reserved: bool | None = None
    layout: str | None = None

    def to_search_kwargs(self) -> dict[str, Any]:
        """Convert to keyword arguments for CardDatabaseManager.search_cards()."""
        kwargs: dict[str, Any] = {}

        if self.colors is not None:
            kwargs["colors"] = self.colors
        if self.color_identity is not None:
            kwargs["color_identity"] = self.color_identity
        if self.card_type is not None:
            kwargs["card_type"] = self.card_type
        if self.oracle_text is not None:
            kwargs["oracle_text"] = self.oracle_text
        if self.keywords is not None:
            kwargs["keywords"] = self.keywords
        if self.rarity is not None:
            kwargs["rarity"] = self.rarity
        if self.set_code is not None:
            kwargs["set_code"] = self.set_code
        if self.format_legal is not None:
            kwargs["format_legal"] = self.format_legal
        if self.artist is not None:
            kwargs["artist"] = self.artist
        if self.supertype is not None:
            kwargs["supertype"] = self.supertype
        if self.subtype is not None:
            kwargs["subtype"] = self.subtype
        if self.layout is not None:
            kwargs["layout"] = self.layout
        if self.exclude_funny:
            kwargs["exclude_funny"] = True

        # CMC handling
        if self.cmc_exact is not None:
            kwargs["cmc_min"] = self.cmc_exact
            kwargs["cmc_max"] = self.cmc_exact
        else:
            if self.cmc_min is not None:
                kwargs["cmc_min"] = self.cmc_min
            if self.cmc_max is not None:
                kwargs["cmc_max"] = self.cmc_max

        if self.power_min is not None:
            kwargs["power_min"] = self.power_min
        if self.power_max is not None:
            kwargs["power_max"] = self.power_max
        if self.toughness_min is not None:
            kwargs["toughness_min"] = self.toughness_min
        if self.toughness_max is not None:
            kwargs["toughness_max"] = self.toughness_max

        return kwargs


# Token pattern: matches  keyword<op>value  or  keyword:value
# Supports: c:u, mv>=3, pow<5, -t:creature, r:rare, etc.
# Also supports quoted values: o:"enters tapped"
_TOKEN_RE = re.compile(
    r"""
    (-?)                          # optional negation prefix
    (                             # keyword group
        c|color|ci|identity|
        t|type|
        o|oracle|
        kw|keyword|
        mv|manavalue|cmc|
        pow|power|
        tou|toughness|
        loy|loyalty|
        r|rarity|
        s|set|e|
        f|format|
        a|artist|
        is|not|
        st|supertype|
        sub|subtype|
        otag|
        layout
    )
    (?:([><=!]{1,2})|:)           # comparison operator OR colon separator
    ("(?:[^"\\]|\\.)*"|[^\s]+)    # value (quoted or unquoted)
    """,
    re.VERBOSE | re.IGNORECASE,
)

# Rarity abbreviation mapping
_RARITY_MAP = {
    "c": "common",
    "u": "uncommon",
    "r": "rare",
    "m": "mythic",
    "common": "common",
    "uncommon": "uncommon",
    "rare": "rare",
    "mythic": "mythic",
    "special": "special",
    "bonus": "bonus",
}

# Guild / shard / wedge / clan name → color identity mapping
_COLOR_NAMES: dict[str, str] = {
    # Guilds (2-color)
    "azorius": "W,U", "dimir": "U,B", "rakdos": "B,R",
    "gruul": "R,G", "selesnya": "G,W", "orzhov": "W,B",
    "izzet": "U,R", "golgari": "B,G", "boros": "R,W",
    "simic": "G,U",
    # Shards (3-color)
    "bant": "G,W,U", "esper": "W,U,B", "grixis": "U,B,R",
    "jund": "B,R,G", "naya": "R,G,W",
    # Wedges / clans (3-color)
    "abzan": "W,B,G", "jeskai": "U,R,W", "sultai": "B,G,U",
    "mardu": "R,W,B", "temur": "G,U,R",
    # Colleges (Strixhaven)
    "silverquill": "W,B", "prismari": "U,R", "witherbloom": "B,G",
    "lorehold": "R,W", "quandrix": "G,U",
    # 4-color
    "chaos": "U,B,R,G", "aggression": "W,B,R,G",
    "altruism": "W,U,R,G", "growth": "W,U,B,G",
    "artifice": "W,U,B,R",
    # 5-color
    "wubrg": "W,U,B,R,G", "fivecolor": "W,U,B,R,G",
    # Mono shortcuts
    "white": "W", "blue": "U", "black": "B", "red": "R", "green": "G",
    "colorless": "",
}

# otag: oracle text tag mappings (approximate Scryfall tags via oracle text)
_OTAG_MAP: dict[str, str] = {
    "tutor": "search your library",
    "removal": "destroy target",
    "exile": "exile target",
    "draw": "draw a card",
    "ramp": "add {",
    "counterspell": "counter target",
    "counter": "counter target",
    "wrath": "destroy all",
    "boardwipe": "destroy all",
    "bounce": "return target",
    "burn": "deals damage",
    "lifegain": "gain life",
    "lifeloss": "lose life",
    "sacrifice": "sacrifice a",
    "discard": "discard a card",
    "mill": "into their graveyard",
    "token": "create a",
    "tokens": "create a",
    "pump": "gets +",
    "protection": "protection from",
    "untap": "untap target",
    "flicker": "exile target",
    "reanimation": "from a graveyard",
    "reanimate": "from a graveyard",
    "copy": "copy of",
    "proliferate": "proliferate",
    "scry": "scry",
    "surveil": "surveil",
    "fight": "fights target",
    "tap": "tap target",
    "landfall": "a land enters",
}


def parse_query(raw: str) -> ParsedQuery:
    """Parse a Scryfall-like search string into structured filters."""
    result = ParsedQuery()
    remaining_parts: list[str] = []

    # Track position so we can extract name parts
    last_end = 0

    for match in _TOKEN_RE.finditer(raw):
        # Collect text between matches as name query parts
        before = raw[last_end : match.start()].strip()
        if before:
            remaining_parts.append(before)
        last_end = match.end()

        negated = bool(match.group(1))
        keyword = match.group(2).lower()
        operator = match.group(3) or ""
        value = match.group(4).strip('"')

        _apply_filter(result, keyword, operator, value, negated)

    # Collect any trailing text
    tail = raw[last_end:].strip()
    if tail:
        remaining_parts.append(tail)

    result.name_query = " ".join(remaining_parts)
    return result


def _apply_filter(
    q: ParsedQuery,
    keyword: str,
    op: str,
    value: str,
    negated: bool,
) -> None:
    """Apply a single parsed filter token to the query."""

    # ── Color ──
    if keyword in ("c", "color"):
        val = value.upper()
        if val in ("COLORLESS", "C") and not negated:
            q.colors = ""  # empty string = colorless
        elif val in ("MULTICOLOR", "M"):
            pass  # not directly supported as simple filter
        elif not negated:
            q.colors = val

    # ── Color Identity ──
    elif keyword in ("ci", "identity"):
        resolved = _COLOR_NAMES.get(value.lower())
        if not negated:
            q.color_identity = resolved if resolved is not None else value.upper()

    # ── Type ──
    elif keyword in ("t", "type"):
        if not negated:
            q.card_type = value

    # ── Oracle text ──
    elif keyword in ("o", "oracle"):
        if not negated:
            q.oracle_text = value

    # ── Keywords ──
    elif keyword in ("kw", "keyword"):
        if not negated:
            q.keywords = value

    # ── Mana value / CMC ──
    elif keyword in ("mv", "manavalue", "cmc"):
        _apply_numeric(q, "cmc", op, value)

    # ── Power ──
    elif keyword in ("pow", "power"):
        _apply_numeric(q, "power", op, value)

    # ── Toughness ──
    elif keyword in ("tou", "toughness"):
        _apply_numeric(q, "toughness", op, value)

    # ── Loyalty ──
    elif keyword in ("loy", "loyalty"):
        pass  # could add loyalty filter later

    # ── Rarity ──
    elif keyword in ("r", "rarity"):
        mapped = _RARITY_MAP.get(value.lower(), value.lower())
        if not negated:
            q.rarity = mapped

    # ── Set code ──
    elif keyword in ("s", "set", "e"):
        if not negated:
            q.set_code = value.upper()

    # ── Format legality ──
    elif keyword in ("f", "format"):
        if not negated:
            q.format_legal = value.lower()

    # ── Artist ──
    elif keyword in ("a", "artist"):
        if not negated:
            q.artist = value

    # ── Supertype ──
    elif keyword in ("st", "supertype"):
        if not negated:
            q.supertype = value

    # ── Subtype ──
    elif keyword in ("sub", "subtype"):
        if not negated:
            q.subtype = value

    # ── Layout ──
    elif keyword == "layout":
        if not negated:
            q.layout = value.lower()

    # ── otag: (oracle tag → oracle text pattern) ──
    elif keyword == "otag":
        tag = value.lower()
        pattern = _OTAG_MAP.get(tag, tag)
        if not negated:
            q.oracle_text = pattern

    # ── is: / not: flags ──
    elif keyword in ("is", "not"):
        flag = value.lower()
        is_positive = (keyword == "is") != negated  # XOR

        if flag == "funny":
            q.exclude_funny = not is_positive
        elif flag == "reserved":
            q.is_reserved = is_positive
        elif flag in ("split", "flip", "transform", "meld", "dfc", "mdfc", "leveler"):
            if is_positive:
                q.layout = flag


def _apply_numeric(
    q: ParsedQuery,
    field: str,
    op: str,
    value: str,
) -> None:
    """Apply a numeric comparison filter."""
    try:
        num = float(value)
    except ValueError:
        return

    if field == "cmc":
        if op in ("", "=", "=="):
            q.cmc_exact = num
        elif op == ">":
            q.cmc_min = num + 1
        elif op == ">=":
            q.cmc_min = num
        elif op == "<":
            q.cmc_max = num - 1
        elif op == "<=":
            q.cmc_max = num

    elif field == "power":
        if op in ("", "=", "=="):
            q.power_min = str(int(num))
            q.power_max = str(int(num))
        elif op == ">":
            q.power_min = str(int(num) + 1)
        elif op == ">=":
            q.power_min = str(int(num))
        elif op == "<":
            q.power_max = str(int(num) - 1)
        elif op == "<=":
            q.power_max = str(int(num))

    elif field == "toughness":
        if op in ("", "=", "=="):
            q.toughness_min = str(int(num))
            q.toughness_max = str(int(num))
        elif op == ">":
            q.toughness_min = str(int(num) + 1)
        elif op == ">=":
            q.toughness_min = str(int(num))
        elif op == "<":
            q.toughness_max = str(int(num) - 1)
        elif op == "<=":
            q.toughness_max = str(int(num))
