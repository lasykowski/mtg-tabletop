-- ============================================================
-- MTG Tabletop – SQLite Database Schema
-- Source: MTGJSON AllPrintings.json (one row per card printing)
-- ============================================================

-- -----------------------------------------------------------
-- Core card table: one row per unique printing
-- -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS cards (
    uuid            TEXT PRIMARY KEY,       -- MTGJSON uuid (unique per printing)
    name            TEXT NOT NULL,          -- Card name ("Wear // Tear" for DFC)
    face_name       TEXT,                   -- Individual face name (if multi-face)
    mana_cost       TEXT,                   -- e.g. "{1}{W}{U}"
    mana_value      REAL NOT NULL DEFAULT 0,-- Converted mana cost / mana value
    type_line       TEXT NOT NULL,          -- Full type line, e.g. "Legendary Creature — Human Wizard"
    supertypes      TEXT,                   -- Comma-separated: "Legendary,Snow"
    types           TEXT,                   -- Comma-separated: "Creature,Enchantment"
    subtypes        TEXT,                   -- Comma-separated: "Human,Wizard"
    colors          TEXT,                   -- Comma-separated: "W,U"
    color_identity  TEXT,                   -- Comma-separated: "W,U,B"
    text            TEXT,                   -- Oracle rules text
    power           TEXT,                   -- e.g. "3", "*", "1+*"
    toughness       TEXT,                   -- e.g. "4", "*"
    loyalty         TEXT,                   -- Starting loyalty (Planeswalkers)
    defense         TEXT,                   -- Defense value (Battles)
    layout          TEXT NOT NULL,          -- "normal", "split", "flip", "transform", etc.
    side            TEXT,                   -- "a", "b", etc. for multi-face
    set_code        TEXT NOT NULL,          -- Set code, e.g. "MH2"
    rarity          TEXT,                   -- "common", "uncommon", "rare", "mythic"
    number          TEXT,                   -- Collector number within the set
    artist          TEXT,                   -- Artist name for this printing
    scryfall_id     TEXT,                   -- Scryfall UUID for image fetching
    keywords        TEXT,                   -- Comma-separated: "Flying,Trample"
    is_funny        INTEGER DEFAULT 0,     -- 1 if Un-set / joke card
    is_reserved     INTEGER DEFAULT 0      -- 1 if on the Reserved List
);

-- -----------------------------------------------------------
-- Card legalities: one row per (card, format) pair
-- -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS card_legalities (
    card_uuid   TEXT NOT NULL REFERENCES cards(uuid) ON DELETE CASCADE,
    format      TEXT NOT NULL,             -- e.g. "standard", "modern", "commander"
    status      TEXT NOT NULL,             -- "Legal", "Banned", "Restricted", "Not Legal"
    PRIMARY KEY (card_uuid, format)
);

-- -----------------------------------------------------------
-- Full-Text Search (FTS5) for fast card lookup
-- Searches across: name, type_line, text (Oracle), colors
-- -----------------------------------------------------------
CREATE VIRTUAL TABLE IF NOT EXISTS cards_fts USING fts5(
    name,
    type_line,
    text,
    colors,
    content='cards',
    content_rowid='rowid'
);

-- Triggers to keep FTS index synchronized with the cards table
CREATE TRIGGER IF NOT EXISTS cards_fts_insert AFTER INSERT ON cards BEGIN
    INSERT INTO cards_fts(rowid, name, type_line, text, colors)
    VALUES (new.rowid, new.name, new.type_line, new.text, new.colors);
END;

CREATE TRIGGER IF NOT EXISTS cards_fts_delete AFTER DELETE ON cards BEGIN
    INSERT INTO cards_fts(cards_fts, rowid, name, type_line, text, colors)
    VALUES ('delete', old.rowid, old.name, old.type_line, old.text, old.colors);
END;

CREATE TRIGGER IF NOT EXISTS cards_fts_update AFTER UPDATE ON cards BEGIN
    INSERT INTO cards_fts(cards_fts, rowid, name, type_line, text, colors)
    VALUES ('delete', old.rowid, old.name, old.type_line, old.text, old.colors);
    INSERT INTO cards_fts(rowid, name, type_line, text, colors)
    VALUES (new.rowid, new.name, new.type_line, new.text, new.colors);
END;

-- -----------------------------------------------------------
-- Performance indexes
-- -----------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_cards_name       ON cards(name);
CREATE INDEX IF NOT EXISTS idx_cards_set_code   ON cards(set_code);
CREATE INDEX IF NOT EXISTS idx_cards_type_line  ON cards(type_line);
CREATE INDEX IF NOT EXISTS idx_cards_colors     ON cards(colors);
CREATE INDEX IF NOT EXISTS idx_cards_mana_value ON cards(mana_value);
CREATE INDEX IF NOT EXISTS idx_cards_rarity     ON cards(rarity);
CREATE INDEX IF NOT EXISTS idx_cards_scryfall   ON cards(scryfall_id);

-- -----------------------------------------------------------
-- Meta table: stores DB version, last update timestamp, etc.
-- -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
