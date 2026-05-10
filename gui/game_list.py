"""
GameList – Lobby widget for server-based multiplayer.

Contains:
- Connection bar (IP, username, connect/disconnect)
- Game list table (name, host, players N/M, format, status, lock icon)
- Server chat
- User list with status icons
- CreateTableDialog (modal for room creation)
- DeckSelectDialog (modal for deck selection before joining)
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal, Slot, QObject
from PySide6.QtGui import QFont, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

logger = logging.getLogger(__name__)

_DECKS_DIR = Path("UserDecks")

# ── Formats with default life ──
_FORMATS = [
    "Standard", "Pioneer", "Modern", "Legacy", "Vintage",
    "Commander", "Oathbreaker", "Brawl", "Historic",
    "Pauper", "Penny", "Freeform",
]
_FORMAT_LIFE = {"Commander": 40, "Oathbreaker": 20, "Brawl": 25}
_FORMAT_MIN_CARDS = {"Commander": 100, "Oathbreaker": 60, "Brawl": 60}

# ── Stylesheet snippets ──

_DIALOG_STYLE = """
    QDialog { background: #1e1e2e; color: #e0e0e0; }
    QLabel { color: #c0c0c0; font-size: 12px; }
    QLineEdit, QSpinBox, QComboBox {
        background: #252538; color: #e0e0e0;
        border: 1px solid #555; border-radius: 4px;
        padding: 5px 8px; font-size: 12px;
    }
    QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #7c7cf0; }
    QComboBox::drop-down { border: none; }
    QComboBox QAbstractItemView {
        background: #252538; color: #e0e0e0;
        selection-background-color: #4a4a6a;
    }
    QCheckBox { color: #c0c0c0; font-size: 12px; spacing: 6px; }
    QCheckBox::indicator { width: 16px; height: 16px; }
    QDialogButtonBox QPushButton {
        background: #4a4a8c; color: white; border: none;
        border-radius: 4px; padding: 6px 18px; font-size: 12px;
    }
    QDialogButtonBox QPushButton:hover { background: #5a5aac; }
    QListWidget {
        background: #252538; color: #e0e0e0;
        border: 1px solid #555; font-size: 12px;
    }
    QListWidget::item { padding: 6px 8px; }
    QListWidget::item:selected { background: #4a4a6a; }
"""

_INPUT_STYLE = """
    QLineEdit {
        background: #252538; color: #e0e0e0;
        border: 1px solid #555; border-radius: 4px;
        padding: 6px 10px; font-size: 12px;
    }
    QLineEdit:focus { border-color: #7c7cf0; }
"""

_TABLE_STYLE = """
    QTableWidget {
        background: #1e1e2e; color: #e0e0e0;
        gridline-color: #333; border: 1px solid #444;
        alternate-background-color: #252538;
        selection-background-color: #4a4a6a;
        font-size: 12px;
    }
    QHeaderView::section {
        background: #2a2a3e; color: #c0c0c0;
        padding: 5px; border: 1px solid #444;
        font-weight: bold; font-size: 11px;
    }
"""

_LIST_STYLE = """
    QListWidget {
        background: #1e1e2e; color: #e0e0e0;
        border: 1px solid #444; font-size: 12px;
    }
    QListWidget::item { padding: 4px 8px; border-bottom: 1px solid #2a2a3e; }
    QListWidget::item:selected { background: #4a4a6a; }
"""

_CHAT_STYLE = """
    QTextEdit {
        background: #1a1a2a; color: #d0d0d0;
        border: 1px solid #444; font-size: 12px;
        font-family: 'Consolas', 'Courier New', monospace;
    }
"""

_BTN_CONNECT = """
    QPushButton {
        background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #27ae60, stop:1 #2ecc71);
        color: white; border: none; border-radius: 6px;
        padding: 8px 20px; font-weight: bold; font-size: 12px;
    }
    QPushButton:hover {
        background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #2ecc71, stop:1 #27ae60);
    }
    QPushButton:disabled { background: #555; color: #888; }
"""

_BTN_DISCONNECT = """
    QPushButton {
        background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #c0392b, stop:1 #e74c3c);
        color: white; border: none; border-radius: 6px;
        padding: 8px 20px; font-weight: bold; font-size: 12px;
    }
    QPushButton:hover {
        background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #e74c3c, stop:1 #c0392b);
    }
"""

_SMALL_BTN = """
    QPushButton {{
        background: {bg}; color: white; border: none;
        border-radius: 4px; padding: 6px 14px; font-size: 11px;
    }}
    QPushButton:hover {{ background: {hover}; }}
    QPushButton:disabled {{ background: #333; color: #666; }}
"""


# ======================================================================
# Dialogs
# ======================================================================


class CreateTableDialog(QDialog):
    """Modal dialog for creating a new game table with settings."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Create Game Table")
        self.setFixedSize(420, 440)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        title = QLabel("🎮  New Game")
        title.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        title.setStyleSheet("color: #e0e0e0;")
        layout.addWidget(title)

        form = QFormLayout()
        form.setSpacing(10)

        self._name_input = QLineEdit()
        self._name_input.setPlaceholderText("My Game Room")
        form.addRow("Game Name:", self._name_input)

        self._format_combo = QComboBox()
        self._format_combo.addItems(_FORMATS)
        self._format_combo.setCurrentText("Commander")
        self._format_combo.currentTextChanged.connect(self._on_format_changed)
        form.addRow("Format:", self._format_combo)

        self._life_spin = QSpinBox()
        self._life_spin.setRange(1, 999)
        self._life_spin.setValue(40)
        form.addRow("Starting Life:", self._life_spin)

        self._max_players_spin = QSpinBox()
        self._max_players_spin.setRange(2, 8)
        self._max_players_spin.setValue(4)
        form.addRow("Max Players:", self._max_players_spin)

        self._password_input = QLineEdit()
        self._password_input.setPlaceholderText("(optional)")
        self._password_input.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Password:", self._password_input)

        self._private_check = QCheckBox("Private (hidden from list)")
        form.addRow("", self._private_check)

        self._spectators_check = QCheckBox("Allow spectators")
        self._spectators_check.setChecked(True)
        form.addRow("", self._spectators_check)

        self._timer_spin = QSpinBox()
        self._timer_spin.setRange(0, 3600)
        self._timer_spin.setValue(0)
        self._timer_spin.setSuffix(" sec")
        self._timer_spin.setSpecialValueText("No limit")
        form.addRow("Turn Timer:", self._timer_spin)

        layout.addLayout(form)
        layout.addStretch()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_format_changed(self, fmt: str) -> None:
        self._life_spin.setValue(_FORMAT_LIFE.get(fmt, 20))

    def get_settings(self) -> dict:
        return {
            "room_name": self._name_input.text().strip() or "Untitled Game",
            "format": self._format_combo.currentText(),
            "starting_life": self._life_spin.value(),
            "max_players": self._max_players_spin.value(),
            "password": self._password_input.text(),
            "private": self._private_check.isChecked(),
            "spectators": self._spectators_check.isChecked(),
            "turn_timer": self._timer_spin.value(),
        }


class DeckSelectDialog(QDialog):
    """Modal dialog for selecting a deck before joining a game."""

    def __init__(
        self,
        parent: QWidget | None = None,
        format_name: str = "Commander",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Select Your Deck")
        self.setFixedSize(450, 500)
        self.setStyleSheet(_DIALOG_STYLE)
        self._selected_path: str | None = None
        self._format = format_name

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        title = QLabel(f"📋  Select Deck ({format_name})")
        title.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        title.setStyleSheet("color: #e0e0e0;")
        layout.addWidget(title)

        hint = QLabel("Choose a deck from your library to use in this game.")
        hint.setStyleSheet("color: #888; font-size: 11px;")
        layout.addWidget(hint)

        self._deck_list = QListWidget()
        self._deck_list.setStyleSheet(_LIST_STYLE)
        self._deck_list.itemDoubleClicked.connect(self.accept)
        layout.addWidget(self._deck_list, 1)

        self._info_label = QLabel("")
        self._info_label.setStyleSheet("color: #aaa; font-size: 11px;")
        layout.addWidget(self._info_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._load_decks()

    def _load_decks(self) -> None:
        if not _DECKS_DIR.exists():
            return
        min_cards = _FORMAT_MIN_CARDS.get(self._format, 60)
        for path in sorted(_DECKS_DIR.glob("*.json")):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                meta = data.get("meta", {})
                deck = data.get("deck", [])
                sideboard = data.get("sideboard", [])
                name = meta.get("name", "") or path.stem
                card_count = len(deck) + len(sideboard)

                valid = card_count >= min_cards
                icon = "✅" if valid else "⚠️"
                text = f"{icon}  {name}  —  {card_count} cards"

                item = QListWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, str(path))
                item.setData(Qt.ItemDataRole.UserRole + 1, name)
                item.setData(Qt.ItemDataRole.UserRole + 2, card_count)
                if not valid:
                    item.setForeground(QColor("#e74c3c"))
                self._deck_list.addItem(item)
            except Exception:
                continue

        self._info_label.setText(
            f"{self._deck_list.count()} deck(s) found  |  "
            f"Min {min_cards} cards for {self._format}"
        )

    def get_selection(self) -> dict | None:
        item = self._deck_list.currentItem()
        if not item:
            return None
        return {
            "path": item.data(Qt.ItemDataRole.UserRole),
            "name": item.data(Qt.ItemDataRole.UserRole + 1),
            "card_count": item.data(Qt.ItemDataRole.UserRole + 2),
        }


# ======================================================================
# WebSocket client worker (runs in a background thread)
# ======================================================================


class _WsWorker(QObject):
    """Background WebSocket client that emits Qt signals for UI updates."""

    connected = Signal()
    disconnected = Signal(str)
    chat_received = Signal(str, str)       # sender, text
    users_received = Signal(list)          # list of {username, status}
    rooms_received = Signal(list)          # list of room dicts
    room_created = Signal(str, str)        # room_id, room_name
    room_update = Signal(dict)             # full room state
    game_started = Signal(str)             # room_id

    def __init__(self) -> None:
        super().__init__()
        self._ws = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._running = False

    def start(self, url: str, username: str) -> None:
        self._url = url
        self._username = username
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._connect())
        except Exception as e:
            self.disconnected.emit(str(e))

    async def _connect(self) -> None:
        try:
            import websockets
        except ImportError:
            self.disconnected.emit("websockets library not installed")
            return

        try:
            async with websockets.connect(self._url) as ws:
                self._ws = ws
                await ws.send(json.dumps({
                    "type": "lobby_connect",
                    "username": self._username,
                }))
                self.connected.emit()

                while self._running:
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=0.5)
                    except asyncio.TimeoutError:
                        continue
                    except Exception:
                        break
                    try:
                        msg = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    self._handle_message(msg)

        except Exception as e:
            self.disconnected.emit(str(e))
        finally:
            self._ws = None
            self._running = False
            self.disconnected.emit("Connection closed")

    def _handle_message(self, msg: dict) -> None:
        t = msg.get("type", "")
        if t == "lobby_chat":
            self.chat_received.emit(msg.get("username", "?"), msg.get("text", ""))
        elif t == "lobby_users":
            self.users_received.emit(msg.get("users", []))
        elif t == "room_list":
            self.rooms_received.emit(msg.get("rooms", []))
        elif t == "room_created":
            self.room_created.emit(msg.get("room_id", ""), msg.get("room_name", ""))
        elif t == "room_update":
            self.room_update.emit(msg.get("room", {}))
        elif t == "game_started":
            self.game_started.emit(msg.get("room", ""))
        elif t == "host_changed":
            self.chat_received.emit("Server", f"New host: {msg.get('new_host', '?')}")
        elif t == "player_joined":
            self.chat_received.emit("Server", f"{msg.get('player_name', '?')} joined the room.")
        elif t == "player_left":
            self.chat_received.emit("Server", f"{msg.get('player_name', '?')} left the room.")
        elif t == "error":
            self.chat_received.emit("Server", f"⚠ {msg.get('message', 'Error')}")

    # ── Send helpers (thread-safe) ──

    def _send(self, data: dict) -> None:
        if self._ws and self._loop and self._running:
            asyncio.run_coroutine_threadsafe(
                self._ws.send(json.dumps(data)), self._loop
            )

    def send_chat(self, username: str, text: str) -> None:
        self._send({"type": "lobby_chat", "username": username, "text": text})

    def send_create_room(self, settings: dict) -> None:
        self._send({"type": "create_room", **settings})

    def send_list_rooms(self) -> None:
        self._send({"type": "list_rooms"})

    def send_join(self, room_id: str, player_name: str,
                  password: str = "", deck_name: str = "",
                  deck_card_count: int = 0) -> None:
        self._send({
            "type": "join", "room": room_id,
            "player_name": player_name, "password": password,
            "deck_name": deck_name, "deck_card_count": deck_card_count,
        })

    def send_leave(self, room_id: str) -> None:
        self._send({"type": "leave", "room": room_id})

    def send_ready(self, room_id: str, ready: bool) -> None:
        self._send({"type": "player_ready", "room": room_id, "ready": ready})

    def send_update_settings(self, room_id: str, settings: dict) -> None:
        self._send({"type": "update_settings", "room": room_id, "settings": settings})

    def send_start_game(self, room_id: str) -> None:
        self._send({"type": "start_game", "room": room_id})

    def send_room_chat(self, room_id: str, text: str, username: str = "") -> None:
        self._send({"type": "chat", "room": room_id, "text": text, "username": username})

    def stop(self) -> None:
        self._running = False
        if self._ws and self._loop:
            async def _close():
                try:
                    await self._ws.close()
                except Exception:
                    pass
            asyncio.run_coroutine_threadsafe(_close(), self._loop)


# ======================================================================
# GameList widget
# ======================================================================


class GameList(QWidget):
    """Multiplayer lobby: connect to server, browse games, chat."""

    # Emitted when user creates or joins a room; carries room info + worker ref
    join_game = Signal(dict)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._connected = False
        self._username = ""
        self._worker: _WsWorker | None = None
        self._rooms_cache: list[dict] = []
        self._setup_ui()

    @property
    def worker(self) -> _WsWorker | None:
        return self._worker

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        header = QLabel("⚔  Game Lobby")
        header.setFont(QFont("Segoe UI", 18, QFont.Weight.Bold))
        header.setStyleSheet("color: #e0e0e0;")
        root.addWidget(header)

        # ── Connection bar ──
        conn_bar = QHBoxLayout()
        conn_bar.setSpacing(8)

        conn_bar.addWidget(self._lbl("Server:"))
        self._ip_input = QLineEdit()
        self._ip_input.setPlaceholderText("127.0.0.1:5001")
        self._ip_input.setText("127.0.0.1:5001")
        self._ip_input.setFixedWidth(200)
        self._ip_input.setStyleSheet(_INPUT_STYLE)
        conn_bar.addWidget(self._ip_input)

        conn_bar.addWidget(self._lbl("Username:"))
        self._name_input = QLineEdit()
        self._name_input.setPlaceholderText("Player1")
        self._name_input.setFixedWidth(160)
        self._name_input.setStyleSheet(_INPUT_STYLE)
        conn_bar.addWidget(self._name_input)

        self._connect_btn = QPushButton("🔌  Connect")
        self._connect_btn.setStyleSheet(_BTN_CONNECT)
        self._connect_btn.clicked.connect(self._on_connect)
        conn_bar.addWidget(self._connect_btn)

        self._status_label = QLabel("⬤ Disconnected")
        self._status_label.setStyleSheet("color: #e74c3c; font-size: 12px; font-weight: bold;")
        conn_bar.addWidget(self._status_label)
        conn_bar.addStretch()
        root.addLayout(conn_bar)

        # ── Main splitter ──
        main_splitter = QSplitter(Qt.Orientation.Horizontal)
        main_splitter.setStyleSheet("QSplitter::handle { background: #333; width: 3px; }")

        left_splitter = QSplitter(Qt.Orientation.Vertical)
        left_splitter.setStyleSheet("QSplitter::handle { background: #333; height: 3px; }")

        # ── Games table ──
        games_w = QWidget()
        gl = QVBoxLayout(games_w)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(4)

        gh = QHBoxLayout()
        gh.addWidget(self._header_lbl("🎮  Games"))
        gh.addStretch()

        self._refresh_btn = self._action_btn("🔄 Refresh", "#3a3a5c", "#4a4a7c")
        self._refresh_btn.clicked.connect(self._on_refresh_rooms)
        gh.addWidget(self._refresh_btn)

        self._create_btn = self._action_btn("+ Create Table", "#4a4a8c", "#5a5aac")
        self._create_btn.clicked.connect(self._on_create_game)
        gh.addWidget(self._create_btn)

        self._join_btn = self._action_btn("▶ Join Game", "#2a7a4a", "#3a9a5a")
        self._join_btn.clicked.connect(self._on_join_game)
        gh.addWidget(self._join_btn)

        gl.addLayout(gh)

        self._games_table = QTableWidget()
        self._games_table.setColumnCount(6)
        self._games_table.setHorizontalHeaderLabels(
            ["Game Name", "Host", "Players", "Format", "Status", "🔒"]
        )
        h = self._games_table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3, 4):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self._games_table.setColumnWidth(5, 30)
        self._games_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._games_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._games_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._games_table.setAlternatingRowColors(True)
        self._games_table.verticalHeader().setVisible(False)
        self._games_table.setStyleSheet(_TABLE_STYLE)
        self._games_table.setRowCount(0)
        self._games_table.doubleClicked.connect(self._on_join_game)
        gl.addWidget(self._games_table, 1)

        left_splitter.addWidget(games_w)

        # ── Chat ──
        chat_w = QWidget()
        cl = QVBoxLayout(chat_w)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(4)
        cl.addWidget(self._header_lbl("💬  Server Chat"))

        self._chat_display = QTextEdit()
        self._chat_display.setReadOnly(True)
        self._chat_display.setStyleSheet(_CHAT_STYLE)
        self._chat_display.setPlaceholderText("Connect to a server to start chatting…")
        cl.addWidget(self._chat_display, 1)

        ci = QHBoxLayout()
        self._chat_input = QLineEdit()
        self._chat_input.setPlaceholderText("Type a message…")
        self._chat_input.setEnabled(False)
        self._chat_input.setStyleSheet(_INPUT_STYLE)
        self._chat_input.returnPressed.connect(self._on_send_chat)
        ci.addWidget(self._chat_input, 1)

        self._send_btn = self._action_btn("Send", "#4a4a8c", "#5a5aac")
        self._send_btn.clicked.connect(self._on_send_chat)
        ci.addWidget(self._send_btn)
        cl.addLayout(ci)

        left_splitter.addWidget(chat_w)
        left_splitter.setSizes([400, 250])
        main_splitter.addWidget(left_splitter)

        # ── Users ──
        users_w = QWidget()
        ul = QVBoxLayout(users_w)
        ul.setContentsMargins(0, 0, 0, 0)
        ul.setSpacing(4)
        ul.addWidget(self._header_lbl("👥  Online Players"))

        self._users_list = QListWidget()
        self._users_list.setStyleSheet(_LIST_STYLE)
        ul.addWidget(self._users_list, 1)

        self._users_count = QLabel("0 players online")
        self._users_count.setStyleSheet("color: #888; font-size: 11px;")
        self._users_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ul.addWidget(self._users_count)

        main_splitter.addWidget(users_w)
        main_splitter.setSizes([700, 220])
        root.addWidget(main_splitter, 1)

        # Disable interactive buttons initially
        for btn in (self._refresh_btn, self._create_btn, self._join_btn, self._send_btn):
            btn.setEnabled(False)

    # ── Widget helpers ──

    @staticmethod
    def _lbl(text: str) -> QLabel:
        l = QLabel(text)
        l.setStyleSheet("color: #aaa; font-size: 12px;")
        return l

    @staticmethod
    def _header_lbl(text: str) -> QLabel:
        l = QLabel(text)
        l.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        l.setStyleSheet("color: #c0c0c0;")
        return l

    @staticmethod
    def _action_btn(text: str, bg: str, hover: str) -> QPushButton:
        b = QPushButton(text)
        b.setStyleSheet(_SMALL_BTN.format(bg=bg, hover=hover))
        return b

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    @Slot()
    def _on_connect(self) -> None:
        if self._connected:
            self._disconnect()
        else:
            self._connect_to_server()

    def _connect_to_server(self) -> None:
        addr = self._ip_input.text().strip()
        username = self._name_input.text().strip()
        if not addr:
            self._chat("System", "Enter a server address.", "#e74c3c")
            return
        if not username:
            self._chat("System", "Enter a username.", "#e74c3c")
            return

        self._username = username
        url = f"ws://{addr}/ws"
        self._chat("System", f"Connecting to {url}…", "#aaa")

        self._worker = _WsWorker()
        self._worker.connected.connect(self._on_ws_connected)
        self._worker.disconnected.connect(self._on_ws_disconnected)
        self._worker.chat_received.connect(self._on_ws_chat)
        self._worker.users_received.connect(self._on_ws_users)
        self._worker.rooms_received.connect(self._on_ws_rooms)
        self._worker.room_created.connect(self._on_ws_room_created)
        self._worker.room_update.connect(self._on_ws_room_update)
        self._worker.game_started.connect(self._on_ws_game_started)
        self._worker.start(url, username)

    def _disconnect(self) -> None:
        if self._worker:
            self._worker.stop()
            self._worker = None
        self._set_disconnected_ui("Disconnected by user.")

    # ------------------------------------------------------------------
    # Worker signal handlers
    # ------------------------------------------------------------------

    @Slot()
    def _on_ws_connected(self) -> None:
        self._connected = True
        self._ip_input.setEnabled(False)
        self._name_input.setEnabled(False)
        self._connect_btn.setText("🔌  Disconnect")
        self._connect_btn.setStyleSheet(_BTN_DISCONNECT)
        self._status_label.setText("⬤ Connected")
        self._status_label.setStyleSheet("color: #2ecc71; font-size: 12px; font-weight: bold;")
        for btn in (self._refresh_btn, self._create_btn, self._join_btn,
                     self._send_btn, self._chat_input):
            btn.setEnabled(True)
        self._chat("System", f"Connected as {self._username}", "#2ecc71")

    @Slot(str)
    def _on_ws_disconnected(self, reason: str) -> None:
        if self._connected:
            self._set_disconnected_ui(reason)

    def _set_disconnected_ui(self, reason: str) -> None:
        self._connected = False
        self._ip_input.setEnabled(True)
        self._name_input.setEnabled(True)
        self._connect_btn.setText("🔌  Connect")
        self._connect_btn.setStyleSheet(_BTN_CONNECT)
        self._status_label.setText("⬤ Disconnected")
        self._status_label.setStyleSheet("color: #e74c3c; font-size: 12px; font-weight: bold;")
        for btn in (self._refresh_btn, self._create_btn, self._join_btn,
                     self._send_btn, self._chat_input):
            btn.setEnabled(False)
        self._users_list.clear()
        self._users_count.setText("0 players online")
        self._games_table.setRowCount(0)
        self._chat("System", reason, "#e74c3c")

    @Slot(str, str)
    def _on_ws_chat(self, sender: str, text: str) -> None:
        color = "#7c7cf0" if sender == self._username else "#c0c0c0"
        if sender == "Server":
            color = "#f0c040"
        self._chat(sender, text, color)

    @Slot(list)
    def _on_ws_users(self, users: list) -> None:
        self._users_list.clear()
        _STATUS_ICONS = {"idle": "🟢", "in_lobby": "🟡", "playing": "🔴"}
        for u in users:
            if isinstance(u, dict):
                name = u.get("username", "?")
                status = u.get("status", "idle")
            else:
                name = str(u)
                status = "idle"
            icon = _STATUS_ICONS.get(status, "⚪")
            suffix = " (you)" if name == self._username else ""
            item = QListWidgetItem(f"{icon}  {name}{suffix}")
            item.setFont(QFont("Segoe UI", 11))
            self._users_list.addItem(item)
        self._users_count.setText(f"{len(users)} player(s) online")

    @Slot(list)
    def _on_ws_rooms(self, rooms: list[dict]) -> None:
        self._rooms_cache = rooms
        self._games_table.setRowCount(len(rooms))
        for row, room in enumerate(rooms):
            name_item = QTableWidgetItem(room.get("room_name", ""))
            name_item.setData(Qt.ItemDataRole.UserRole, room.get("room_id", ""))
            self._games_table.setItem(row, 0, name_item)
            self._games_table.setItem(row, 1, QTableWidgetItem(room.get("host", "")))

            pc = room.get("player_count", 0)
            mx = room.get("max_players", 4)
            self._games_table.setItem(row, 2, QTableWidgetItem(f"{pc}/{mx}"))
            self._games_table.setItem(row, 3, QTableWidgetItem(room.get("format", "")))
            self._games_table.setItem(row, 4, QTableWidgetItem(room.get("status", "")))

            lock = "🔒" if room.get("locked") else ""
            self._games_table.setItem(row, 5, QTableWidgetItem(lock))

    @Slot(str, str)
    def _on_ws_room_created(self, room_id: str, room_name: str) -> None:
        """Host created a room — emit join_game to open RoomLobby tab."""
        self._chat("System", f"Created room: {room_name}", "#2ecc71")
        self.join_game.emit({
            "room_id": room_id,
            "room_name": room_name,
            "username": self._username,
            "is_host": True,
        })

    @Slot(dict)
    def _on_ws_room_update(self, room_state: dict) -> None:
        """Forward room updates to the active RoomLobby tab via join_game."""
        # This will be handled by RoomLobby directly via worker signals
        pass

    @Slot(str)
    def _on_ws_game_started(self, room_id: str) -> None:
        """Forward game start to the active RoomLobby tab via worker signals."""
        pass

    # ------------------------------------------------------------------
    # User actions
    # ------------------------------------------------------------------

    @Slot()
    def _on_send_chat(self) -> None:
        text = self._chat_input.text().strip()
        if not text or not self._worker:
            return
        self._worker.send_chat(self._username, text)
        self._chat_input.clear()

    @Slot()
    def _on_create_game(self) -> None:
        if not self._worker:
            return
        dlg = CreateTableDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            settings = dlg.get_settings()
            self._worker.send_create_room(settings)

    @Slot()
    def _on_join_game(self) -> None:
        row = self._games_table.currentRow()
        if row < 0:
            self._chat("System", "Select a game to join.", "#e74c3c")
            return
        name_item = self._games_table.item(row, 0)
        if not name_item:
            return
        room_id = name_item.data(Qt.ItemDataRole.UserRole)

        # Find room info
        room_info = {}
        for r in self._rooms_cache:
            if r.get("room_id") == room_id:
                room_info = r
                break

        fmt = room_info.get("format", "Commander")

        # Password prompt if locked
        password = ""
        if room_info.get("locked"):
            from PySide6.QtWidgets import QInputDialog
            pwd, ok = QInputDialog.getText(
                self, "Password Required", "Enter room password:",
                QLineEdit.EchoMode.Password,
            )
            if not ok:
                return
            password = pwd

        # Deck selection
        dlg = DeckSelectDialog(self, format_name=fmt)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        deck = dlg.get_selection()
        if not deck:
            self._chat("System", "No deck selected.", "#e74c3c")
            return

        # Send join
        self._worker.send_join(
            room_id=room_id,
            player_name=self._username,
            password=password,
            deck_name=deck["name"],
            deck_card_count=deck["card_count"],
        )

        # Emit signal to open RoomLobby tab
        self._chat("System", f"Joining: {room_info.get('room_name', '')}…", "#2ecc71")
        self.join_game.emit({
            "room_id": room_id,
            "room_name": room_info.get("room_name", "Game"),
            "username": self._username,
            "is_host": False,
            "format": fmt,
        })

    @Slot()
    def _on_refresh_rooms(self) -> None:
        if self._worker:
            self._worker.send_list_rooms()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _chat(self, sender: str, message: str, color: str = "#c0c0c0") -> None:
        now = datetime.now().strftime("%H:%M:%S")
        html = (
            f'<span style="color:#666">[{now}]</span> '
            f'<span style="color:{color};font-weight:bold">{sender}:</span> '
            f'<span style="color:#d0d0d0">{message}</span>'
        )
        self._chat_display.append(html)
