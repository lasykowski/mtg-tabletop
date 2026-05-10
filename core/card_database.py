"""
CardDatabaseManager – Parses MTGJSON AllPrintings.json and populates a local
SQLite database for fast card searching.

Usage:
    manager = CardDatabaseManager("cards.db")
    manager.initialize_schema()
    manager.import_from_json("AllPrintings.json")
    results = manager.search_cards("lightning bolt")
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Path to the SQL schema file bundled with the package
_SCHEMA_PATH = Path(__file__).parent / "db_schema.sql"


class CardDatabaseManager:
    """Manages the local SQLite card database built from MTGJSON data."""

    def __init__(self, db_path: str = "cards.db") -> None:
        """
        Initialize the database manager.

        Args:
            db_path: Path to the SQLite database file. Use ":memory:" for tests.
        """
        self.db_path = db_path
        self._conn: sqlite3.Connection | None = None

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------

    @property
    def conn(self) -> sqlite3.Connection:
        """Lazy-open connection with WAL mode and foreign keys enabled."""
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
        return self._conn

    def close(self) -> None:
        """Close the database connection."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> CardDatabaseManager:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Schema initialization
    # ------------------------------------------------------------------

    def initialize_schema(self) -> None:
        """Create all tables, indexes, and triggers from db_schema.sql."""
        schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
        self.conn.executescript(schema_sql)
        logger.info("Database schema initialized.")

    # ------------------------------------------------------------------
    # Data import from MTGJSON
    # ------------------------------------------------------------------

    def import_from_json(self, json_path: str, *, batch_size: int = 5000) -> int:
        """
        Parse AllPrintings.json and bulk-insert all card printings into the DB.

        AllPrintings.json structure:
        {
            "meta": { "date": "...", "version": "..." },
            "data": {
                "SET_CODE": {
                    "cards": [ { ...card fields... }, ... ],
                    ...
                },
                ...
            }
        }

        Args:
            json_path: Path to AllPrintings.json (uncompressed).
            batch_size: Number of rows to insert per transaction batch.

        Returns:
            Total number of card rows inserted.
        """
        logger.info("Loading AllPrintings.json from %s …", json_path)

        with open(json_path, "r", encoding="utf-8") as f:
            raw = json.load(f)

        meta = raw.get("meta", {})
        data = raw.get("data", {})

        # Store MTGJSON version in meta table
        version = meta.get("version", "unknown")
        date = meta.get("date", "unknown")

        # Clear existing data for a clean re-import
        cur = self.conn.cursor()
        cur.execute("DELETE FROM card_legalities")
        cur.execute("DELETE FROM cards")
        self.conn.commit()

        total_inserted = 0
        card_batch: list[tuple[Any, ...]] = []
        legality_batch: list[tuple[str, str, str]] = []

        for set_code, set_data in data.items():
            cards_list = set_data.get("cards", [])

            for card in cards_list:
                row = self._extract_card_row(card, set_code)
                card_batch.append(row)

                # Legalities
                legalities = card.get("legalities", {})
                card_uuid = card.get("uuid", "")
                for fmt, status in legalities.items():
                    legality_batch.append((card_uuid, fmt, status))

                # Flush batch
                if len(card_batch) >= batch_size:
                    total_inserted += self._flush_cards(card_batch, legality_batch)
                    card_batch.clear()
                    legality_batch.clear()

        # Final flush
        if card_batch:
            total_inserted += self._flush_cards(card_batch, legality_batch)

        # Update meta
        self._set_meta("mtgjson_version", version)
        self._set_meta("mtgjson_date", date)
        self._set_meta("import_count", str(total_inserted))

        logger.info(
            "Import complete: %d card printings from %d sets (MTGJSON v%s).",
            total_inserted,
            len(data),
            version,
        )
        return total_inserted

    @staticmethod
    def _extract_card_row(card: dict[str, Any], set_code: str) -> tuple[Any, ...]:
        """Extract a flat tuple from a single MTGJSON card object."""
        identifiers = card.get("identifiers", {})

        return (
            card.get("uuid", ""),
            card.get("name", ""),
            card.get("faceName"),
            card.get("manaCost"),
            card.get("manaValue", 0.0),
            card.get("type", ""),
            _join_list(card.get("supertypes", [])),
            _join_list(card.get("types", [])),
            _join_list(card.get("subtypes", [])),
            _join_list(card.get("colors", [])),
            _join_list(card.get("colorIdentity", [])),
            card.get("text"),
            card.get("power"),
            card.get("toughness"),
            card.get("loyalty"),
            card.get("defense"),
            card.get("layout", "normal"),
            card.get("side"),
            set_code,
            card.get("rarity"),
            card.get("number"),
            card.get("artist"),
            identifiers.get("scryfallId"),
            _join_list(card.get("keywords", [])),
            1 if card.get("isFunny") else 0,
            1 if card.get("isReserved") else 0,
        )

    def _flush_cards(
        self,
        card_batch: list[tuple[Any, ...]],
        legality_batch: list[tuple[str, str, str]],
    ) -> int:
        """Insert a batch of cards + legalities in a single transaction."""
        cur = self.conn.cursor()
        cur.executemany(
            """
            INSERT OR REPLACE INTO cards (
                uuid, name, face_name, mana_cost, mana_value,
                type_line, supertypes, types, subtypes,
                colors, color_identity, text,
                power, toughness, loyalty, defense,
                layout, side, set_code, rarity, number, artist,
                scryfall_id, keywords, is_funny, is_reserved
            ) VALUES (
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?
            )
            """,
            card_batch,
        )

        if legality_batch:
            cur.executemany(
                """
                INSERT OR REPLACE INTO card_legalities (card_uuid, format, status)
                VALUES (?, ?, ?)
                """,
                legality_batch,
            )

        self.conn.commit()
        count = len(card_batch)
        logger.debug("Flushed %d cards.", count)
        return count

    # ------------------------------------------------------------------
    # Search & query methods
    # ------------------------------------------------------------------

    def search_cards(
        self,
        query: str,
        *,
        colors: str | None = None,
        card_type: str | None = None,
        set_code: str | None = None,
        color_identity: str | None = None,
        cmc_min: float | None = None,
        cmc_max: float | None = None,
        rarity: str | None = None,
        power_min: str | None = None,
        power_max: str | None = None,
        toughness_min: str | None = None,
        toughness_max: str | None = None,
        keywords: str | None = None,
        subtype: str | None = None,
        supertype: str | None = None,
        oracle_text: str | None = None,
        format_legal: str | None = None,
        layout: str | None = None,
        artist: str | None = None,
        exclude_funny: bool = False,
        max_results: int = 50,
    ) -> list[dict[str, Any]]:
        """
        Search cards using FTS5 full-text search with advanced filters.

        Args:
            query: Free-text query (matches name, type, Oracle text, colors).
            colors: Optional color filter, e.g. "W,U".
            card_type: Optional type filter, e.g. "Creature".
            set_code: Optional set code filter, e.g. "MH2".
            color_identity: Optional color identity filter, e.g. "W,U,B".
            cmc_min: Minimum mana value (inclusive).
            cmc_max: Maximum mana value (inclusive).
            rarity: Rarity filter, e.g. "rare", "mythic".
            power_min: Minimum power (numeric).
            power_max: Maximum power (numeric).
            toughness_min: Minimum toughness (numeric).
            toughness_max: Maximum toughness (numeric).
            keywords: Keyword filter, e.g. "Flying".
            subtype: Subtype filter, e.g. "Wizard".
            supertype: Supertype filter, e.g. "Legendary".
            oracle_text: Oracle text filter (partial match).
            format_legal: Format legality, e.g. "commander".
            layout: Card layout filter, e.g. "normal".
            artist: Artist name filter (partial match).
            exclude_funny: If True, exclude joke/Un-set cards.
            max_results: Maximum number of results to return.

        Returns:
            List of card dicts sorted by relevance.
        """
        # Build query – use FTS when there's text, direct SQL when only filters
        if query and query != "*":
            fts_query = _fts5_quote(query)
            sql = """
                SELECT c.*
                FROM cards c
                JOIN cards_fts ON cards_fts.rowid = c.rowid
                WHERE cards_fts MATCH ?
            """
            params: list[Any] = [fts_query]
            use_fts = True
        else:
            sql = "SELECT c.* FROM cards c WHERE 1=1"
            params = []
            use_fts = False

        if colors:
            sql += " AND c.colors LIKE ?"
            params.append(f"%{colors}%")

        if card_type:
            sql += " AND c.type_line LIKE ?"
            params.append(f"%{card_type}%")

        if set_code:
            sql += " AND c.set_code = ?"
            params.append(set_code.upper())

        if color_identity:
            sql += " AND c.color_identity LIKE ?"
            params.append(f"%{color_identity}%")

        if cmc_min is not None:
            sql += " AND c.mana_value >= ?"
            params.append(cmc_min)

        if cmc_max is not None:
            sql += " AND c.mana_value <= ?"
            params.append(cmc_max)

        if rarity:
            sql += " AND c.rarity = ?"
            params.append(rarity.lower())

        if power_min is not None:
            sql += " AND CAST(c.power AS REAL) >= ?"
            params.append(float(power_min))

        if power_max is not None:
            sql += " AND CAST(c.power AS REAL) <= ?"
            params.append(float(power_max))

        if toughness_min is not None:
            sql += " AND CAST(c.toughness AS REAL) >= ?"
            params.append(float(toughness_min))

        if toughness_max is not None:
            sql += " AND CAST(c.toughness AS REAL) <= ?"
            params.append(float(toughness_max))

        if keywords:
            sql += " AND c.keywords LIKE ?"
            params.append(f"%{keywords}%")

        if subtype:
            sql += " AND c.subtypes LIKE ?"
            params.append(f"%{subtype}%")

        if supertype:
            sql += " AND c.supertypes LIKE ?"
            params.append(f"%{supertype}%")

        if layout:
            sql += " AND c.layout = ?"
            params.append(layout.lower())

        if artist:
            sql += " AND c.artist LIKE ?"
            params.append(f"%{artist}%")

        if exclude_funny:
            sql += " AND c.is_funny = 0"

        if oracle_text:
            sql += " AND c.text LIKE ?"
            params.append(f"%{oracle_text}%")

        if format_legal:
            sql += """ AND EXISTS (
                SELECT 1 FROM card_legalities cl
                WHERE cl.card_uuid = c.uuid
                AND cl.format = ?
                AND cl.status = 'Legal'
            )"""
            params.append(format_legal.lower())

        if use_fts:
            sql += " ORDER BY rank LIMIT ?"
        else:
            sql += " ORDER BY c.name LIMIT ?"
        params.append(max_results)

        rows = self.conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def get_card_by_uuid(self, uuid: str) -> dict[str, Any] | None:
        """Fetch a single card printing by its MTGJSON UUID."""
        row = self.conn.execute(
            "SELECT * FROM cards WHERE uuid = ?", (uuid,)
        ).fetchone()
        return dict(row) if row else None

    def get_scryfall_id(self, uuid: str) -> str | None:
        """Get the Scryfall ID for a card printing (used for image fetching)."""
        row = self.conn.execute(
            "SELECT scryfall_id FROM cards WHERE uuid = ?", (uuid,)
        ).fetchone()
        return row["scryfall_id"] if row else None

    def get_cards_by_name(self, name: str) -> list[dict[str, Any]]:
        """Get all printings of a card by exact name (case-insensitive)."""
        rows = self.conn.execute(
            "SELECT * FROM cards WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchall()
        return [dict(row) for row in rows]

    def get_card_legalities(self, uuid: str) -> dict[str, str]:
        """Get legality status for all formats for a specific card printing."""
        rows = self.conn.execute(
            "SELECT format, status FROM card_legalities WHERE card_uuid = ?",
            (uuid,),
        ).fetchall()
        return {row["format"]: row["status"] for row in rows}

    def get_sets(self) -> list[str]:
        """Get a list of all set codes present in the database."""
        rows = self.conn.execute(
            "SELECT DISTINCT set_code FROM cards ORDER BY set_code"
        ).fetchall()
        return [row["set_code"] for row in rows]

    def count_cards(self) -> int:
        """Return the total number of card printings in the database."""
        row = self.conn.execute("SELECT COUNT(*) AS cnt FROM cards").fetchone()
        return row["cnt"]

    # ------------------------------------------------------------------
    # Meta table helpers
    # ------------------------------------------------------------------

    def get_db_version(self) -> str | None:
        """Get the MTGJSON version stored in the meta table."""
        return self._get_meta("mtgjson_version")

    def set_db_version(self, version: str) -> None:
        """Set the MTGJSON version in the meta table."""
        self._set_meta("mtgjson_version", version)

    def _get_meta(self, key: str) -> str | None:
        row = self.conn.execute(
            "SELECT value FROM meta WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else None

    def _set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            (key, value),
        )
        self.conn.commit()


# ======================================================================
# Helper functions
# ======================================================================


def _join_list(items: list[str]) -> str:
    """Join a list of strings with commas, return empty string for empty lists."""
    return ",".join(items) if items else ""


def _fts5_quote(query: str) -> str:
    """
    Prepare a user query for FTS5 MATCH.

    Wraps each term in double quotes to escape special FTS5 characters,
    and joins them with implicit AND.
    """
    terms = query.strip().split()
    if not terms:
        return '""'
    return " ".join(f'"{term}"' for term in terms)
