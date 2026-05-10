"""
Tests for CardDatabaseManager – verifies JSON import, FTS search, and queries.
"""

import json
import tempfile
from pathlib import Path

import pytest

from core.card_database import CardDatabaseManager

# ──────────────────────────────────────────────────────────────
# Fixture: minimal AllPrintings.json structure
# ──────────────────────────────────────────────────────────────

SAMPLE_ALLPRINTINGS = {
    "meta": {"date": "2025-01-01", "version": "5.3.0+20250101"},
    "data": {
        "LEA": {
            "cards": [
                {
                    "uuid": "uuid-lightning-bolt-lea",
                    "name": "Lightning Bolt",
                    "manaCost": "{R}",
                    "manaValue": 1.0,
                    "type": "Instant",
                    "supertypes": [],
                    "types": ["Instant"],
                    "subtypes": [],
                    "colors": ["R"],
                    "colorIdentity": ["R"],
                    "text": "Lightning Bolt deals 3 damage to any target.",
                    "power": None,
                    "toughness": None,
                    "loyalty": None,
                    "defense": None,
                    "layout": "normal",
                    "side": None,
                    "rarity": "common",
                    "number": "161",
                    "artist": "Christopher Rush",
                    "identifiers": {
                        "scryfallId": "scryfall-bolt-lea",
                    },
                    "keywords": [],
                    "isFunny": False,
                    "isReserved": False,
                    "legalities": {
                        "commander": "Legal",
                        "modern": "Legal",
                        "legacy": "Legal",
                        "standard": "Not Legal",
                    },
                },
                {
                    "uuid": "uuid-black-lotus-lea",
                    "name": "Black Lotus",
                    "manaCost": "{0}",
                    "manaValue": 0.0,
                    "type": "Artifact",
                    "supertypes": [],
                    "types": ["Artifact"],
                    "subtypes": [],
                    "colors": [],
                    "colorIdentity": [],
                    "text": "{T}, Sacrifice Black Lotus: Add three mana of any one color.",
                    "power": None,
                    "toughness": None,
                    "loyalty": None,
                    "defense": None,
                    "layout": "normal",
                    "side": None,
                    "rarity": "rare",
                    "number": "232",
                    "artist": "Christopher Rush",
                    "identifiers": {
                        "scryfallId": "scryfall-lotus-lea",
                    },
                    "keywords": [],
                    "isFunny": False,
                    "isReserved": True,
                    "legalities": {
                        "commander": "Banned",
                        "vintage": "Restricted",
                        "standard": "Not Legal",
                    },
                },
            ]
        },
        "MH2": {
            "cards": [
                {
                    "uuid": "uuid-ragavan-mh2",
                    "name": "Ragavan, Nimble Pilferer",
                    "faceName": None,
                    "manaCost": "{R}",
                    "manaValue": 1.0,
                    "type": "Legendary Creature — Monkey Pirate",
                    "supertypes": ["Legendary"],
                    "types": ["Creature"],
                    "subtypes": ["Monkey", "Pirate"],
                    "colors": ["R"],
                    "colorIdentity": ["R"],
                    "text": "Whenever Ragavan, Nimble Pilferer deals combat damage to a player, create a Treasure token and exile the top card of that player's library.",
                    "power": "2",
                    "toughness": "1",
                    "loyalty": None,
                    "defense": None,
                    "layout": "normal",
                    "side": None,
                    "rarity": "mythic",
                    "number": "138",
                    "artist": "Simon Dominic",
                    "identifiers": {
                        "scryfallId": "scryfall-ragavan-mh2",
                    },
                    "keywords": ["Dash"],
                    "isFunny": False,
                    "isReserved": False,
                    "legalities": {
                        "commander": "Legal",
                        "modern": "Legal",
                        "legacy": "Legal",
                    },
                },
            ]
        },
    },
}


@pytest.fixture
def sample_json(tmp_path: Path) -> Path:
    """Write sample AllPrintings JSON to a temp file."""
    json_path = tmp_path / "AllPrintings.json"
    json_path.write_text(json.dumps(SAMPLE_ALLPRINTINGS), encoding="utf-8")
    return json_path


@pytest.fixture
def db_manager() -> CardDatabaseManager:
    """Create an in-memory CardDatabaseManager with schema initialized."""
    manager = CardDatabaseManager(":memory:")
    manager.initialize_schema()
    return manager


@pytest.fixture
def populated_db(db_manager: CardDatabaseManager, sample_json: Path) -> CardDatabaseManager:
    """DB manager with sample data imported."""
    db_manager.import_from_json(str(sample_json))
    return db_manager


# ──────────────────────────────────────────────────────────────
# Tests
# ──────────────────────────────────────────────────────────────


class TestSchemaInitialization:
    def test_schema_creates_tables(self, db_manager: CardDatabaseManager) -> None:
        """Verify all expected tables exist after schema init."""
        tables = db_manager.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        table_names = {row["name"] for row in tables}

        assert "cards" in table_names
        assert "card_legalities" in table_names
        assert "meta" in table_names

    def test_schema_idempotent(self, db_manager: CardDatabaseManager) -> None:
        """Schema initialization is safe to run multiple times."""
        db_manager.initialize_schema()  # Second call
        assert db_manager.count_cards() == 0


class TestImport:
    def test_import_count(self, populated_db: CardDatabaseManager) -> None:
        """All card printings are imported."""
        assert populated_db.count_cards() == 3

    def test_import_sets_version(self, populated_db: CardDatabaseManager) -> None:
        """MTGJSON version is stored in the meta table."""
        assert populated_db.get_db_version() == "5.3.0+20250101"

    def test_import_card_fields(self, populated_db: CardDatabaseManager) -> None:
        """Card fields are correctly extracted from JSON."""
        card = populated_db.get_card_by_uuid("uuid-lightning-bolt-lea")
        assert card is not None
        assert card["name"] == "Lightning Bolt"
        assert card["mana_cost"] == "{R}"
        assert card["mana_value"] == 1.0
        assert card["type_line"] == "Instant"
        assert card["set_code"] == "LEA"
        assert card["rarity"] == "common"
        assert card["scryfall_id"] == "scryfall-bolt-lea"
        assert card["is_reserved"] == 0

    def test_import_reserved_flag(self, populated_db: CardDatabaseManager) -> None:
        """Reserved List flag is correctly set."""
        lotus = populated_db.get_card_by_uuid("uuid-black-lotus-lea")
        assert lotus is not None
        assert lotus["is_reserved"] == 1

    def test_import_creature_stats(self, populated_db: CardDatabaseManager) -> None:
        """Power, toughness, and subtypes are imported for creatures."""
        ragavan = populated_db.get_card_by_uuid("uuid-ragavan-mh2")
        assert ragavan is not None
        assert ragavan["power"] == "2"
        assert ragavan["toughness"] == "1"
        assert "Monkey" in ragavan["subtypes"]
        assert "Pirate" in ragavan["subtypes"]

    def test_import_legalities(self, populated_db: CardDatabaseManager) -> None:
        """Legalities are stored correctly."""
        legalities = populated_db.get_card_legalities("uuid-lightning-bolt-lea")
        assert legalities["commander"] == "Legal"
        assert legalities["modern"] == "Legal"
        assert legalities["standard"] == "Not Legal"

    def test_reimport_is_clean(
        self, populated_db: CardDatabaseManager, sample_json: Path
    ) -> None:
        """Re-importing clears old data and inserts fresh."""
        count1 = populated_db.count_cards()
        populated_db.import_from_json(str(sample_json))
        count2 = populated_db.count_cards()
        assert count1 == count2  # Same data, no duplicates


class TestSearch:
    def test_fts_search_by_name(self, populated_db: CardDatabaseManager) -> None:
        """FTS search finds cards by name."""
        results = populated_db.search_cards("Lightning Bolt")
        assert len(results) >= 1
        assert results[0]["name"] == "Lightning Bolt"

    def test_fts_search_by_text(self, populated_db: CardDatabaseManager) -> None:
        """FTS search finds cards by Oracle text."""
        results = populated_db.search_cards("Treasure token")
        assert len(results) >= 1
        assert results[0]["name"] == "Ragavan, Nimble Pilferer"

    def test_fts_search_by_type(self, populated_db: CardDatabaseManager) -> None:
        """FTS search finds cards by type."""
        results = populated_db.search_cards("Artifact")
        assert any(r["name"] == "Black Lotus" for r in results)

    def test_search_with_color_filter(self, populated_db: CardDatabaseManager) -> None:
        """Search can be filtered by color."""
        results = populated_db.search_cards("damage", colors="R")
        assert len(results) >= 1

    def test_search_with_set_filter(self, populated_db: CardDatabaseManager) -> None:
        """Search can be filtered by set code."""
        results = populated_db.search_cards("Ragavan", set_code="MH2")
        assert len(results) == 1

    def test_search_max_results(self, populated_db: CardDatabaseManager) -> None:
        """Max results limit is respected."""
        results = populated_db.search_cards("a", max_results=2)
        assert len(results) <= 2


class TestQueries:
    def test_get_card_by_uuid(self, populated_db: CardDatabaseManager) -> None:
        card = populated_db.get_card_by_uuid("uuid-ragavan-mh2")
        assert card is not None
        assert card["name"] == "Ragavan, Nimble Pilferer"

    def test_get_card_by_uuid_not_found(self, populated_db: CardDatabaseManager) -> None:
        assert populated_db.get_card_by_uuid("nonexistent") is None

    def test_get_scryfall_id(self, populated_db: CardDatabaseManager) -> None:
        sid = populated_db.get_scryfall_id("uuid-lightning-bolt-lea")
        assert sid == "scryfall-bolt-lea"

    def test_get_cards_by_name(self, populated_db: CardDatabaseManager) -> None:
        cards = populated_db.get_cards_by_name("Lightning Bolt")
        assert len(cards) == 1
        assert cards[0]["set_code"] == "LEA"

    def test_get_sets(self, populated_db: CardDatabaseManager) -> None:
        sets = populated_db.get_sets()
        assert "LEA" in sets
        assert "MH2" in sets

    def test_count_cards(self, populated_db: CardDatabaseManager) -> None:
        assert populated_db.count_cards() == 3
