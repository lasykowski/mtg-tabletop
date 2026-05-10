"""
RoomLobby – Pre-game room widget (opened as a tab when creating/joining a room).

Layout:
  ┌──────────────────────────────────┬─────────────────────────┐
  │  Players List                    │  Settings Panel          │
  │  (name, deck, ready ✅/⏳, 👑)  │  (host editable)         │
  ├──────────────────────────────────┤                          │
  │  Room Chat                       │  Ready / Start / Leave   │
  │  [message input]                 │                          │
  └──────────────────────────────────┴─────────────────────────┘
"""

from __future__ import annotations

import logging
from datetime import datetime

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QAbstractItemView,
    QHeaderView,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

logger = logging.getLogger(__name__)

_FORMATS = [
    "Standard", "Pioneer", "Modern", "Legacy", "Vintage",
    "Commander", "Oathbreaker", "Brawl", "Historic",
    "Pauper", "Penny", "Freeform",
]

_STYLE = """
    QWidget { color: #e0e0e0; }
    QLabel { color: #c0c0c0; }
    QTableWidget {
        background: #1e1e2e; color: #e0e0e0;
        gridline-color: #333; border: 1px solid #444;
        alternate-background-color: #252538;
        font-size: 12px;
    }
    QHeaderView::section {
        background: #2a2a3e; color: #c0c0c0;
        padding: 5px; border: 1px solid #444;
        font-weight: bold; font-size: 11px;
    }
    QTextEdit {
        background: #1a1a2a; color: #d0d0d0;
        border: 1px solid #444; font-size: 12px;
        font-family: 'Consolas', monospace;
    }
    QLineEdit, QSpinBox, QComboBox {
        background: #252538; color: #e0e0e0;
        border: 1px solid #555; border-radius: 4px;
        padding: 4px 8px; font-size: 11px;
    }
    QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #7c7cf0; }
    QComboBox::drop-down { border: none; }
    QComboBox QAbstractItemView {
        background: #252538; color: #e0e0e0;
        selection-background-color: #4a4a6a;
    }
    QCheckBox { color: #c0c0c0; font-size: 11px; }
"""


class RoomLobby(QWidget):
    """Pre-game lobby for a specific room."""

    # Emitted when the game starts (MainWindow opens GameTable)
    game_started = Signal(dict)  # room state
    # Emitted when player leaves
    left_room = Signal()

    def __init__(
        self,
        room_id: str,
        room_name: str,
        username: str,
        is_host: bool = False,
        worker=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._room_id = room_id
        self._room_name = room_name
        self._username = username
        self._is_host = is_host
        self._worker = worker  # shared _WsWorker from GameList
        self._ready = False
        self._room_state: dict = {}

        self.setStyleSheet(_STYLE)
        self._setup_ui()
        self._connect_worker()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Header
        self._header = QLabel(f"🏠  {self._room_name}")
        self._header.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        self._header.setStyleSheet("color: #e0e0e0;")
        root.addWidget(self._header)

        main_split = QSplitter(Qt.Orientation.Horizontal)
        main_split.setStyleSheet("QSplitter::handle { background: #333; width: 3px; }")

        # ── Left: players + chat ──
        left_split = QSplitter(Qt.Orientation.Vertical)
        left_split.setStyleSheet("QSplitter::handle { background: #333; height: 3px; }")

        # Players table
        players_w = QWidget()
        pl = QVBoxLayout(players_w)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(4)

        pl_label = QLabel("👥  Players")
        pl_label.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        pl.addWidget(pl_label)

        self._players_table = QTableWidget()
        self._players_table.setColumnCount(4)
        self._players_table.setHorizontalHeaderLabels(["Player", "Deck", "Cards", "Ready"])
        h = self._players_table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._players_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._players_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._players_table.verticalHeader().setVisible(False)
        self._players_table.setAlternatingRowColors(True)
        pl.addWidget(self._players_table, 1)
        left_split.addWidget(players_w)

        # Room chat
        chat_w = QWidget()
        cl = QVBoxLayout(chat_w)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(4)

        cl_label = QLabel("💬  Room Chat")
        cl_label.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        cl.addWidget(cl_label)

        self._chat_display = QTextEdit()
        self._chat_display.setReadOnly(True)
        cl.addWidget(self._chat_display, 1)

        ci = QHBoxLayout()
        self._chat_input = QLineEdit()
        self._chat_input.setPlaceholderText("Message…")
        self._chat_input.returnPressed.connect(self._on_send_chat)
        ci.addWidget(self._chat_input, 1)

        send_btn = QPushButton("Send")
        send_btn.setStyleSheet("""
            QPushButton { background: #4a4a8c; color: white; border: none;
                border-radius: 4px; padding: 5px 14px; font-size: 11px; }
            QPushButton:hover { background: #5a5aac; }
        """)
        send_btn.clicked.connect(self._on_send_chat)
        ci.addWidget(send_btn)
        cl.addLayout(ci)
        left_split.addWidget(chat_w)

        left_split.setSizes([300, 200])
        main_split.addWidget(left_split)

        # ── Right: settings + buttons ──
        right_w = QWidget()
        rl = QVBoxLayout(right_w)
        rl.setContentsMargins(8, 0, 0, 0)
        rl.setSpacing(6)

        rl_label = QLabel("⚙  Room Settings")
        rl_label.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        rl.addWidget(rl_label)

        # Format
        rl.addWidget(QLabel("Format:"))
        self._fmt_combo = QComboBox()
        self._fmt_combo.addItems(_FORMATS)
        self._fmt_combo.setEnabled(self._is_host)
        self._fmt_combo.currentTextChanged.connect(self._on_setting_changed)
        rl.addWidget(self._fmt_combo)

        # Starting life
        rl.addWidget(QLabel("Starting Life:"))
        self._life_spin = QSpinBox()
        self._life_spin.setRange(1, 999)
        self._life_spin.setValue(40)
        self._life_spin.setEnabled(self._is_host)
        self._life_spin.valueChanged.connect(self._on_setting_changed)
        rl.addWidget(self._life_spin)

        # Max players
        rl.addWidget(QLabel("Max Players:"))
        self._max_spin = QSpinBox()
        self._max_spin.setRange(2, 8)
        self._max_spin.setValue(4)
        self._max_spin.setEnabled(self._is_host)
        self._max_spin.valueChanged.connect(self._on_setting_changed)
        rl.addWidget(self._max_spin)

        # Turn timer
        rl.addWidget(QLabel("Turn Timer:"))
        self._timer_spin = QSpinBox()
        self._timer_spin.setRange(0, 3600)
        self._timer_spin.setSuffix(" sec")
        self._timer_spin.setSpecialValueText("No limit")
        self._timer_spin.setEnabled(self._is_host)
        self._timer_spin.valueChanged.connect(self._on_setting_changed)
        rl.addWidget(self._timer_spin)

        # Spectators
        self._spec_check = QCheckBox("Allow Spectators")
        self._spec_check.setChecked(True)
        self._spec_check.setEnabled(self._is_host)
        self._spec_check.toggled.connect(self._on_setting_changed)
        rl.addWidget(self._spec_check)

        rl.addStretch()

        # ── Action buttons ──
        self._ready_btn = QPushButton("⏳  Ready Up")
        self._ready_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #27ae60, stop:1 #2ecc71);
                color: white; border: none; border-radius: 6px;
                padding: 10px 0; font-weight: bold; font-size: 13px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #2ecc71, stop:1 #27ae60);
            }
        """)
        self._ready_btn.clicked.connect(self._on_ready)
        rl.addWidget(self._ready_btn)

        self._start_btn = QPushButton("🚀  Start Game")
        self._start_btn.setEnabled(False)
        self._start_btn.setVisible(self._is_host)
        self._start_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #e67e22, stop:1 #e74c3c);
                color: white; border: none; border-radius: 6px;
                padding: 10px 0; font-weight: bold; font-size: 13px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #f39c12, stop:1 #e74c3c);
            }
            QPushButton:disabled { background: #555; color: #888; }
        """)
        self._start_btn.clicked.connect(self._on_start_game)
        rl.addWidget(self._start_btn)

        self._leave_btn = QPushButton("🚪  Leave Room")
        self._leave_btn.setStyleSheet("""
            QPushButton {
                background: #555; color: #ccc; border: none;
                border-radius: 6px; padding: 8px 0; font-size: 12px;
            }
            QPushButton:hover { background: #c0392b; color: white; }
        """)
        self._leave_btn.clicked.connect(self._on_leave)
        rl.addWidget(self._leave_btn)

        main_split.addWidget(right_w)
        main_split.setSizes([550, 250])
        root.addWidget(main_split, 1)

    # ------------------------------------------------------------------
    # Worker integration
    # ------------------------------------------------------------------

    def _connect_worker(self) -> None:
        if not self._worker:
            return
        self._worker.room_update.connect(self._on_room_update)
        self._worker.game_started.connect(self._on_game_started)
        self._worker.chat_received.connect(self._on_chat_msg)

    @Slot(dict)
    def _on_room_update(self, state: dict) -> None:
        """Server sent updated room state."""
        if state.get("room_id") != self._room_id:
            return
        self._room_state = state
        self._update_ui_from_state(state)

    def _update_ui_from_state(self, state: dict) -> None:
        self._header.setText(f"🏠  {state.get('room_name', self._room_name)}")

        # Check if we became host
        host_name = state.get("host", "")
        if host_name == self._username and not self._is_host:
            self._is_host = True
            self._start_btn.setVisible(True)
            for w in (self._fmt_combo, self._life_spin, self._max_spin,
                      self._timer_spin, self._spec_check):
                w.setEnabled(True)
            self._chat_sys("You are now the host! 👑")

        # Update settings (block signals to avoid re-sending)
        self._fmt_combo.blockSignals(True)
        self._fmt_combo.setCurrentText(state.get("format", "Commander"))
        self._fmt_combo.blockSignals(False)

        self._life_spin.blockSignals(True)
        self._life_spin.setValue(state.get("starting_life", 40))
        self._life_spin.blockSignals(False)

        self._max_spin.blockSignals(True)
        self._max_spin.setValue(state.get("max_players", 4))
        self._max_spin.blockSignals(False)

        self._timer_spin.blockSignals(True)
        self._timer_spin.setValue(state.get("turn_timer", 0))
        self._timer_spin.blockSignals(False)

        self._spec_check.blockSignals(True)
        self._spec_check.setChecked(state.get("spectators", True))
        self._spec_check.blockSignals(False)

        # Players table
        players = state.get("players", [])
        self._players_table.setRowCount(len(players))
        for row, p in enumerate(players):
            name = p.get("username", "?")
            crown = " 👑" if p.get("is_host") else ""
            self._players_table.setItem(row, 0, QTableWidgetItem(f"{name}{crown}"))
            self._players_table.setItem(row, 1, QTableWidgetItem(p.get("deck_name", "")))
            self._players_table.setItem(row, 2, QTableWidgetItem(str(p.get("deck_card_count", 0))))
            ready_icon = "✅" if p.get("ready") else "⏳"
            self._players_table.setItem(row, 3, QTableWidgetItem(ready_icon))

        # Start button enabled only when all ready
        self._start_btn.setEnabled(state.get("all_ready", False))

    @Slot(str)
    def _on_game_started(self, room_id: str) -> None:
        if room_id != self._room_id:
            return
        self._chat_sys("🎮 Game started!")
        self.game_started.emit(self._room_state)

    @Slot(str, str)
    def _on_chat_msg(self, sender: str, text: str) -> None:
        """Forward worker chat messages that are room-level."""
        # Room-level messages come via player_joined, player_left, host_changed
        pass  # We get them as lobby chat redirects from the worker

    # ------------------------------------------------------------------
    # User actions
    # ------------------------------------------------------------------

    @Slot()
    def _on_ready(self) -> None:
        self._ready = not self._ready
        if self._ready:
            self._ready_btn.setText("✅  Ready!")
            self._ready_btn.setStyleSheet("""
                QPushButton {
                    background: #27ae60; color: white; border: 2px solid #2ecc71;
                    border-radius: 6px; padding: 10px 0; font-weight: bold; font-size: 13px;
                }
            """)
        else:
            self._ready_btn.setText("⏳  Ready Up")
            self._ready_btn.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                        stop:0 #27ae60, stop:1 #2ecc71);
                    color: white; border: none; border-radius: 6px;
                    padding: 10px 0; font-weight: bold; font-size: 13px;
                }
                QPushButton:hover {
                    background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                        stop:0 #2ecc71, stop:1 #27ae60);
                }
            """)
        if self._worker:
            self._worker.send_ready(self._room_id, self._ready)

    @Slot()
    def _on_start_game(self) -> None:
        if self._worker:
            self._worker.send_start_game(self._room_id)

    @Slot()
    def _on_leave(self) -> None:
        if self._worker:
            self._worker.send_leave(self._room_id)
        self.left_room.emit()

    @Slot()
    def _on_send_chat(self) -> None:
        text = self._chat_input.text().strip()
        if not text or not self._worker:
            return
        self._worker.send_room_chat(self._room_id, text, self._username)
        self._chat_msg(self._username, text, "#7c7cf0")
        self._chat_input.clear()

    @Slot()
    def _on_setting_changed(self) -> None:
        if not self._is_host or not self._worker:
            return
        settings = {
            "format": self._fmt_combo.currentText(),
            "starting_life": self._life_spin.value(),
            "max_players": self._max_spin.value(),
            "turn_timer": self._timer_spin.value(),
            "spectators": self._spec_check.isChecked(),
        }
        self._worker.send_update_settings(self._room_id, settings)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _chat_msg(self, sender: str, msg: str, color: str = "#c0c0c0") -> None:
        now = datetime.now().strftime("%H:%M:%S")
        html = (
            f'<span style="color:#666">[{now}]</span> '
            f'<span style="color:{color};font-weight:bold">{sender}:</span> '
            f'<span style="color:#d0d0d0">{msg}</span>'
        )
        self._chat_display.append(html)

    def _chat_sys(self, msg: str) -> None:
        self._chat_msg("System", msg, "#f0c040")
