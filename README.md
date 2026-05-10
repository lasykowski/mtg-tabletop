# MTG Tabletop – Open-Source Virtual Tabletop for Magic: The Gathering

A lightweight, cross-platform client for playing MTG online, inspired by [Cockatrice](https://cockatrice.github.io/). The project is **logic-less** — players manage all game actions manually, just like at a physical table.

## Architecture

```
core/           – Card database, Scryfall images, MTGJSON updater
game/           – Game state engine, zone management, WebSocket protocol
server/         – FastAPI WebSocket multiplayer server
gui/            – PySide6 desktop UI (future)
tests/          – Unit tests
```

## Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.11+ |
| Desktop GUI | PySide6 (Qt 6) |
| Card Database | SQLite 3 with FTS5 |
| Data Source | MTGJSON (AllPrintings.json) |
| Card Images | Scryfall API (on-demand + cache) |
| Multiplayer | FastAPI WebSockets |
| HTTP Client | httpx |

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Run tests
python -m pytest tests/ -v

# Start the multiplayer server
uvicorn server.ws_server:app --host 0.0.0.0 --port 8765
```

## Card Database

The card database is built from [MTGJSON](https://mtgjson.com/)'s `AllPrintings.json`:

```python
from core.card_database import CardDatabaseManager

db = CardDatabaseManager("cards.db")
db.initialize_schema()
db.import_from_json("AllPrintings.json")

# Search cards
results = db.search_cards("lightning bolt")
```

Auto-update on startup:

```python
from core.mtgjson_updater import MtgjsonUpdater

updater = MtgjsonUpdater(db)
updater.update()  # Downloads only if a new version is available
```

## Game Zones

`Battlefield` · `Library` · `Hand` · `Graveyard` · `Exile` · `Command Zone`

## License

MIT
