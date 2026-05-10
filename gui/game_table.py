"""
GameTable – PySide6 widget for the MTG game board (Virtual Tabletop).

Features:
- QGraphicsScene-based battlefield with drag-and-drop cards
- Zone panels: Hand, Library, Graveyard, Exile, Command
- Life/poison counter display
- Toolbar with game actions (draw, shuffle, untap all, roll dice)
- Scryfall image loading for cards
"""

from __future__ import annotations

import random
import logging
import time
from typing import Any

from PySide6.QtCore import Qt, Signal, Slot, QRectF, QPointF
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPen,
    QPixmap,
    QLinearGradient,
    QAction,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGraphicsScene,
    QGraphicsView,
    QGraphicsRectItem,
    QGraphicsTextItem,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from game.game_state import CardInstance, GameState, PlayerState, Zone
from gui.card_item import CardItem, CARD_WIDTH, CARD_HEIGHT
from gui.image_loader import ImageLoader

logger = logging.getLogger(__name__)


class GameTable(QWidget):
    """The main game table widget – battlefield + zone panels."""

    def __init__(
        self,
        image_loader: ImageLoader,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.image_loader = image_loader
        self.game_state: GameState | None = None
        self.player_id = "local_player"
        self._card_items: dict[str, CardItem] = {}  # instance_id → CardItem

        self._setup_ui()
        self._connect_signals()

    # ------------------------------------------------------------------
    # UI Setup
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ── Toolbar ──
        self._toolbar = QToolBar()
        self._toolbar.setStyleSheet("""
            QToolBar {
                background: #1a1a2e;
                border-bottom: 2px solid #333;
                padding: 4px;
                spacing: 6px;
            }
        """)

        btn_style = """
            QPushButton {
                background: #3a3a5c;
                color: #e0e0e0;
                border: 1px solid #555;
                border-radius: 4px;
                padding: 6px 14px;
                font-size: 11px;
            }
            QPushButton:hover { background: #4a4a6c; }
            QPushButton:pressed { background: #2a2a4c; }
        """

        self._draw_btn = QPushButton("🂡 Draw")
        self._draw_btn.setStyleSheet(btn_style)
        self._toolbar.addWidget(self._draw_btn)

        self._shuffle_btn = QPushButton("🔀 Shuffle")
        self._shuffle_btn.setStyleSheet(btn_style)
        self._toolbar.addWidget(self._shuffle_btn)

        self._untap_all_btn = QPushButton("↶ Untap All")
        self._untap_all_btn.setStyleSheet(btn_style)
        self._toolbar.addWidget(self._untap_all_btn)

        self._roll_btn = QPushButton("🎲 Roll D6")
        self._roll_btn.setStyleSheet(btn_style)
        self._toolbar.addWidget(self._roll_btn)

        self._roll20_btn = QPushButton("🎲 Roll D20")
        self._roll20_btn.setStyleSheet(btn_style)
        self._toolbar.addWidget(self._roll20_btn)

        self._token_btn = QPushButton("⊕ Token")
        self._token_btn.setStyleSheet(btn_style)
        self._toolbar.addWidget(self._token_btn)

        # Spacer
        spacer = QWidget()
        spacer.setFixedWidth(20)
        self._toolbar.addWidget(spacer)

        # Life counter
        self._life_label = QLabel("❤ Life: 20")
        self._life_label.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        self._life_label.setStyleSheet("color: #ff6b6b; padding: 0 8px;")
        self._toolbar.addWidget(self._life_label)

        self._life_minus = QPushButton("-")
        self._life_minus.setFixedSize(30, 30)
        self._life_minus.setStyleSheet("""
            QPushButton { background: #8f2d2d; color: white; border-radius: 15px; font-weight: bold; font-size: 14px; }
            QPushButton:hover { background: #a03737; }
        """)
        self._toolbar.addWidget(self._life_minus)

        self._life_plus = QPushButton("+")
        self._life_plus.setFixedSize(30, 30)
        self._life_plus.setStyleSheet("""
            QPushButton { background: #2d8f4e; color: white; border-radius: 15px; font-weight: bold; font-size: 14px; }
            QPushButton:hover { background: #37a05c; }
        """)
        self._toolbar.addWidget(self._life_plus)

        # Poison counter
        spacer2 = QWidget()
        spacer2.setFixedWidth(12)
        self._toolbar.addWidget(spacer2)

        self._poison_label = QLabel("☠ Poison: 0")
        self._poison_label.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self._poison_label.setStyleSheet("color: #44cc44; padding: 0 8px;")
        self._toolbar.addWidget(self._poison_label)

        main_layout.addWidget(self._toolbar)

        # ── Main area: battlefield + preview + zones ──
        splitter = QSplitter(Qt.Orientation.Vertical)

        # Top row: battlefield + right panel (horizontal splitter)
        self._h_splitter = QSplitter(Qt.Orientation.Horizontal)

        # Battlefield (QGraphicsView)
        self._scene = QGraphicsScene()
        self._scene.setBackgroundBrush(self._battlefield_gradient())
        self._scene.setSceneRect(0, 0, 1400, 700)

        self._view = QGraphicsView(self._scene)
        self._view.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        self._view.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self._view.setStyleSheet("border: none;")
        self._view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        # Add zone labels to battlefield
        self._add_zone_labels()

        self._h_splitter.addWidget(self._view)

        # ── Right panel: card preview (top) + game log (bottom) ──
        self._right_splitter = QSplitter(Qt.Orientation.Vertical)
        self._right_splitter.setMinimumWidth(200)
        self._right_splitter.setStyleSheet("""
            QSplitter {
                background: #16162a;
            }
            QSplitter::handle {
                background: #444;
                height: 4px;
            }
        """)

        # -- Card preview section --
        preview_widget = QWidget()
        preview_widget.setStyleSheet("background: #16162a;")
        preview_layout = QVBoxLayout(preview_widget)
        preview_layout.setContentsMargins(6, 6, 6, 2)
        preview_layout.setSpacing(4)

        preview_title = QLabel("Card Preview")
        preview_title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        preview_title.setStyleSheet("color: #888;")
        preview_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_layout.addWidget(preview_title)

        self._hover_preview = QLabel()
        self._hover_preview.setMinimumSize(150, 210)
        self._hover_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hover_preview.setStyleSheet("""
            QLabel {
                background: #1e1e2e;
                border: 2px solid #444;
                border-radius: 10px;
            }
        """)
        self._hover_preview.setText("Hover over a card\nto preview")
        self._hover_preview.setFont(QFont("Segoe UI", 9))
        self._hover_preview.setScaledContents(False)
        preview_layout.addWidget(self._hover_preview, 1)

        self._hover_card_name = QLabel()
        self._hover_card_name.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self._hover_card_name.setStyleSheet("color: #e0e0e0;")
        self._hover_card_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hover_card_name.setWordWrap(True)
        self._hover_card_name.setMaximumHeight(40)
        preview_layout.addWidget(self._hover_card_name)

        self._right_splitter.addWidget(preview_widget)

        # -- Game log section --
        log_widget = QWidget()
        log_widget.setStyleSheet("background: #16162a;")
        log_layout = QVBoxLayout(log_widget)
        log_layout.setContentsMargins(6, 2, 6, 6)
        log_layout.setSpacing(4)

        log_title = QLabel("Game Log")
        log_title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        log_title.setStyleSheet("color: #888;")
        log_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        log_layout.addWidget(log_title)

        self._game_log = QTextEdit()
        self._game_log.setReadOnly(True)
        self._game_log.setFont(QFont("Consolas", 9))
        self._game_log.setStyleSheet("""
            QTextEdit {
                background: #12122a;
                color: #c0c0c0;
                border: 1px solid #444;
                border-radius: 6px;
                padding: 4px;
            }
        """)
        log_layout.addWidget(self._game_log, 1)

        self._right_splitter.addWidget(log_widget)
        self._right_splitter.setSizes([350, 250])

        self._h_splitter.addWidget(self._right_splitter)
        self._h_splitter.setSizes([900, 300])
        self._h_splitter.setStyleSheet("""
            QSplitter::handle {
                background: #444;
                width: 4px;
            }
        """)

        # Connect splitter moves to rescale preview
        self._h_splitter.splitterMoved.connect(lambda: self._rescale_preview())
        self._right_splitter.splitterMoved.connect(lambda: self._rescale_preview())

        splitter.addWidget(self._h_splitter)

        # Keep reference to current preview pixmap for rescaling
        self._current_preview_pixmap: QPixmap | None = None

        # ── Bottom zone panels ──
        bottom_panel = QWidget()
        bottom_layout = QHBoxLayout(bottom_panel)
        bottom_layout.setContentsMargins(4, 4, 4, 4)
        bottom_layout.setSpacing(6)

        # Hand
        hand_frame = self._make_zone_frame("Hand", "#2a3550")
        hand_layout = QVBoxLayout(hand_frame)
        hand_layout.setContentsMargins(4, 24, 4, 4)
        self._hand_list = QListWidget()
        self._hand_list.setStyleSheet(self._list_style())
        self._hand_list.setDragEnabled(True)
        self._hand_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._hand_list.customContextMenuRequested.connect(self._on_hand_context_menu)
        self._hand_list.itemDoubleClicked.connect(self._on_hand_double_click)
        hand_layout.addWidget(self._hand_list)
        bottom_layout.addWidget(hand_frame, 3)

        # Library
        lib_frame = self._make_zone_frame("Library", "#2a3a2a")
        lib_layout = QVBoxLayout(lib_frame)
        lib_layout.setContentsMargins(4, 24, 4, 4)
        self._lib_label = QLabel("Cards: 0")
        self._lib_label.setFont(QFont("Segoe UI", 10))
        self._lib_label.setStyleSheet("color: #aaa; padding: 4px;")
        self._lib_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lib_layout.addWidget(self._lib_label)
        bottom_layout.addWidget(lib_frame, 1)

        # Graveyard
        grave_frame = self._make_zone_frame("Graveyard", "#3a2a2a")
        grave_layout = QVBoxLayout(grave_frame)
        grave_layout.setContentsMargins(4, 24, 4, 4)
        self._grave_list = QListWidget()
        self._grave_list.setStyleSheet(self._list_style())
        self._grave_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._grave_list.customContextMenuRequested.connect(self._on_grave_context_menu)
        grave_layout.addWidget(self._grave_list)
        bottom_layout.addWidget(grave_frame, 2)

        # Exile
        exile_frame = self._make_zone_frame("Exile", "#3a2a3a")
        exile_layout = QVBoxLayout(exile_frame)
        exile_layout.setContentsMargins(4, 24, 4, 4)
        self._exile_list = QListWidget()
        self._exile_list.setStyleSheet(self._list_style())
        exile_layout.addWidget(self._exile_list)
        bottom_layout.addWidget(exile_frame, 1)

        # Command
        cmd_frame = self._make_zone_frame("Command", "#3a3a20")
        cmd_layout = QVBoxLayout(cmd_frame)
        cmd_layout.setContentsMargins(4, 24, 4, 4)
        self._cmd_list = QListWidget()
        self._cmd_list.setStyleSheet(self._list_style())
        cmd_layout.addWidget(self._cmd_list)
        bottom_layout.addWidget(cmd_frame, 1)

        splitter.addWidget(bottom_panel)
        splitter.setSizes([500, 180])

        main_layout.addWidget(splitter)

        # ── Status bar ──
        self._status = QLabel("Ready – Start a game from the Deck Editor")
        self._status.setFont(QFont("Segoe UI", 9))
        self._status.setStyleSheet("""
            QLabel {
                background: #16162a;
                color: #888;
                padding: 4px 8px;
                border-top: 1px solid #333;
            }
        """)
        main_layout.addWidget(self._status)

    def _connect_signals(self) -> None:
        self._draw_btn.clicked.connect(self._on_draw)
        self._shuffle_btn.clicked.connect(self._on_shuffle)
        self._untap_all_btn.clicked.connect(self._on_untap_all)
        self._roll_btn.clicked.connect(lambda: self._on_roll(6))
        self._roll20_btn.clicked.connect(lambda: self._on_roll(20))
        self._token_btn.clicked.connect(self._on_create_token)
        self._life_minus.clicked.connect(lambda: self._change_life(-1))
        self._life_plus.clicked.connect(lambda: self._change_life(1))
        self.image_loader.image_ready.connect(self._on_image_ready)

        # List hover signals for card preview
        self._hand_list.currentItemChanged.connect(
            lambda curr, prev: self._on_list_hover(curr)
        )
        self._hand_list.itemEntered.connect(self._on_list_hover)
        self._hand_list.setMouseTracking(True)
        self._grave_list.currentItemChanged.connect(
            lambda curr, prev: self._on_list_hover(curr)
        )
        self._grave_list.itemEntered.connect(self._on_list_hover)
        self._grave_list.setMouseTracking(True)
        self._exile_list.itemEntered.connect(self._on_list_hover)
        self._exile_list.setMouseTracking(True)
        self._cmd_list.itemEntered.connect(self._on_list_hover)
        self._cmd_list.setMouseTracking(True)

    # ------------------------------------------------------------------
    # Game initialization
    # ------------------------------------------------------------------

    def start_game(self, deck_data: list[dict[str, Any]]) -> None:
        """Initialize a new game with the given deck."""
        player = PlayerState(player_id=self.player_id, name="Player 1")
        self.game_state = GameState([player])
        self.game_state.load_deck(self.player_id, deck_data)
        self.game_state.shuffle_library(self.player_id)

        # Draw opening hand (7 cards)
        self.game_state.draw_cards(self.player_id, 7)

        self._card_items.clear()
        self._scene.clear()
        self._add_zone_labels()
        self._game_log.clear()
        self._refresh_all_zones()
        self._log("⚔ Game started", f"{len(deck_data)} cards loaded, 7 drawn")

    # ------------------------------------------------------------------
    # Zone refresh
    # ------------------------------------------------------------------

    def _refresh_all_zones(self) -> None:
        if not self.game_state:
            return

        self._refresh_hand()
        self._refresh_library()
        self._refresh_graveyard()
        self._refresh_exile()
        self._refresh_command()
        self._refresh_battlefield()
        self._refresh_counters()

    def _refresh_hand(self) -> None:
        self._hand_list.clear()
        if not self.game_state:
            return
        for card in self.game_state.get_zone_cards(self.player_id, Zone.HAND):
            item = QListWidgetItem(card.card_name)
            item.setData(Qt.ItemDataRole.UserRole, card.instance_id)
            self._hand_list.addItem(item)

    def _refresh_library(self) -> None:
        if not self.game_state:
            return
        count = len(self.game_state.get_zone_cards(self.player_id, Zone.LIBRARY))
        self._lib_label.setText(f"Cards: {count}")

    def _refresh_graveyard(self) -> None:
        self._grave_list.clear()
        if not self.game_state:
            return
        for card in self.game_state.get_zone_cards(self.player_id, Zone.GRAVEYARD):
            item = QListWidgetItem(card.card_name)
            item.setData(Qt.ItemDataRole.UserRole, card.instance_id)
            self._grave_list.addItem(item)

    def _refresh_exile(self) -> None:
        self._exile_list.clear()
        if not self.game_state:
            return
        for card in self.game_state.get_zone_cards(self.player_id, Zone.EXILE):
            item = QListWidgetItem(card.card_name)
            item.setData(Qt.ItemDataRole.UserRole, card.instance_id)
            self._exile_list.addItem(item)

    def _refresh_command(self) -> None:
        self._cmd_list.clear()
        if not self.game_state:
            return
        for card in self.game_state.get_zone_cards(self.player_id, Zone.COMMAND):
            item = QListWidgetItem(card.card_name)
            item.setData(Qt.ItemDataRole.UserRole, card.instance_id)
            self._cmd_list.addItem(item)

    def _refresh_battlefield(self) -> None:
        """Sync battlefield QGraphicsScene with game state."""
        if not self.game_state:
            return

        bf_cards = self.game_state.get_zone_cards(self.player_id, Zone.BATTLEFIELD)
        bf_ids = {c.instance_id for c in bf_cards}

        # Remove items no longer on battlefield
        for iid in list(self._card_items.keys()):
            if iid not in bf_ids:
                item = self._card_items.pop(iid)
                self._scene.removeItem(item)

        # Add/update items on battlefield
        for card in bf_cards:
            if card.instance_id not in self._card_items:
                card_item = CardItem(card)

                # Position
                if card.position:
                    card_item.setPos(card.position[0], card.position[1])
                else:
                    # Auto-position new cards
                    x = 50 + len(self._card_items) * (CARD_WIDTH + 10) % 1200
                    y = 250
                    card_item.setPos(x, y)

                self._scene.addItem(card_item)
                self._card_items[card.instance_id] = card_item

                # Set hover callback for preview
                card_item.on_hover_callback = self._show_card_preview
                # Set zone move callback
                card_item.on_zone_move_callback = self._on_card_zone_move

                # Request image
                if card.scryfall_id:
                    pixmap = self.image_loader.request_image(card.scryfall_id)
                    if pixmap:
                        card_item.set_pixmap(pixmap)

    def _refresh_counters(self) -> None:
        if not self.game_state:
            return
        player = self.game_state.get_player(self.player_id)
        if player:
            self._life_label.setText(f"❤ Life: {player.life}")
            self._poison_label.setText(f"☠ Poison: {player.poison_counters}")

    # ------------------------------------------------------------------
    # Toolbar actions
    # ------------------------------------------------------------------

    @Slot()
    def _on_draw(self) -> None:
        if not self.game_state:
            return
        action = self.game_state.draw_cards(self.player_id, 1)
        drawn = action.payload.get("card_ids", [])
        if drawn:
            card = self.game_state.get_card(drawn[0])
            self._log("🂡 Draw", card.card_name if card else "?")
        else:
            self._log("⚠ Library", "Library is empty!")
        self._refresh_hand()
        self._refresh_library()

    @Slot()
    def _on_shuffle(self) -> None:
        if not self.game_state:
            return
        self.game_state.shuffle_library(self.player_id)
        self._log("🔀 Shuffle", "Library shuffled")

    @Slot()
    def _on_untap_all(self) -> None:
        if not self.game_state:
            return
        bf_cards = self.game_state.get_zone_cards(self.player_id, Zone.BATTLEFIELD)
        count = 0
        for card in bf_cards:
            if card.is_tapped:
                self.game_state.untap_card(self.player_id, card.instance_id)
                item = self._card_items.get(card.instance_id)
                if item:
                    item.set_tapped(False)
                count += 1
        self._log("↶ Untap All", f"Untapped {count} cards")

    def _on_roll(self, sides: int) -> None:
        if not self.game_state:
            return
        action = self.game_state.roll_dice(self.player_id, sides)
        result = action.payload["result"]
        self._log("🎲 Dice", f"Rolled D{sides}: {result}")

    @Slot()
    def _on_create_token(self) -> None:
        if not self.game_state:
            return
        name, ok = QInputDialog.getText(self, "Create Token", "Token name:")
        if ok and name:
            action = self.game_state.create_token(
                self.player_id, name, position=(400.0, 300.0)
            )
            self._refresh_battlefield()
            self._log("⊕ Token", f"Created token: {name}")

    def _change_life(self, delta: int) -> None:
        if not self.game_state:
            return
        player = self.game_state.get_player(self.player_id)
        if player:
            self.game_state.set_life(self.player_id, player.life + delta)
            self._refresh_counters()
            self._log("❤ Life", f"Life: {player.life + delta} ({'+' if delta > 0 else ''}{delta})")

    def _on_card_zone_move(self, instance_id: str, zone_name: str) -> None:
        """Handle zone move from CardItem context menu."""
        if not self.game_state:
            return

        zone_map = {
            "Hand": Zone.HAND,
            "Graveyard": Zone.GRAVEYARD,
            "Exile": Zone.EXILE,
            "Library": Zone.LIBRARY,
            "Library_Bottom": Zone.LIBRARY,
            "Command": Zone.COMMAND,
        }

        target_zone = zone_map.get(zone_name)
        if not target_zone:
            return

        self.game_state.move_card(self.player_id, instance_id, target_zone)
        self._log_card_move(instance_id, zone_name.replace("_", " "))
        self._refresh_all_zones()

    # ------------------------------------------------------------------
    # Hand interactions
    # ------------------------------------------------------------------

    @Slot(QListWidgetItem)
    def _on_hand_double_click(self, item: QListWidgetItem) -> None:
        """Double-click a card in hand to play it to the battlefield."""
        if not self.game_state:
            return
        instance_id = item.data(Qt.ItemDataRole.UserRole)
        x = 50 + len(self._card_items) * (CARD_WIDTH + 10) % 1200
        self.game_state.move_card(self.player_id, instance_id, Zone.BATTLEFIELD, (x, 250.0))
        card = self.game_state.get_card(instance_id)
        self._log("▶ Play", f"{card.card_name if card else '?'} → Battlefield")
        self._refresh_hand()
        self._refresh_battlefield()

    def _on_hand_context_menu(self, pos) -> None:
        item = self._hand_list.itemAt(pos)
        if not item or not self.game_state:
            return

        instance_id = item.data(Qt.ItemDataRole.UserRole)
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu { background: #2b2b3d; color: #e0e0e0; border: 1px solid #555; }
            QMenu::item:selected { background: #4a4a6a; }
        """)

        play_action = menu.addAction("Play to Battlefield")
        grave_action = menu.addAction("Discard (Graveyard)")
        exile_action = menu.addAction("Exile")
        lib_action = menu.addAction("Put on Library (Top)")

        chosen = menu.exec(self._hand_list.mapToGlobal(pos))

        if chosen == play_action:
            x = 50 + len(self._card_items) * (CARD_WIDTH + 10) % 1200
            self.game_state.move_card(self.player_id, instance_id, Zone.BATTLEFIELD, (x, 250.0))
            self._log_card_move(instance_id, "Battlefield")
        elif chosen == grave_action:
            self.game_state.move_card(self.player_id, instance_id, Zone.GRAVEYARD)
            self._log_card_move(instance_id, "Graveyard")
        elif chosen == exile_action:
            self.game_state.move_card(self.player_id, instance_id, Zone.EXILE)
            self._log_card_move(instance_id, "Exile")
        elif chosen == lib_action:
            self.game_state.move_card(self.player_id, instance_id, Zone.LIBRARY)
            self._log_card_move(instance_id, "Library")

        self._refresh_all_zones()

    def _on_grave_context_menu(self, pos) -> None:
        item = self._grave_list.itemAt(pos)
        if not item or not self.game_state:
            return

        instance_id = item.data(Qt.ItemDataRole.UserRole)
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu { background: #2b2b3d; color: #e0e0e0; border: 1px solid #555; }
            QMenu::item:selected { background: #4a4a6a; }
        """)

        hand_action = menu.addAction("Return to Hand")
        bf_action = menu.addAction("Return to Battlefield")
        exile_action = menu.addAction("Exile")

        chosen = menu.exec(self._grave_list.mapToGlobal(pos))

        if chosen == hand_action:
            self.game_state.move_card(self.player_id, instance_id, Zone.HAND)
            self._log_card_move(instance_id, "Hand")
        elif chosen == bf_action:
            x = 50 + len(self._card_items) * (CARD_WIDTH + 10) % 1200
            self.game_state.move_card(self.player_id, instance_id, Zone.BATTLEFIELD, (x, 250.0))
            self._log_card_move(instance_id, "Battlefield")
        elif chosen == exile_action:
            self.game_state.move_card(self.player_id, instance_id, Zone.EXILE)
            self._log_card_move(instance_id, "Exile")

        self._refresh_all_zones()

    # ------------------------------------------------------------------
    # Image loading callback
    # ------------------------------------------------------------------

    @Slot(str, QPixmap)
    def _on_image_ready(self, scryfall_id: str, pixmap: QPixmap) -> None:
        """Update card items when their image finishes downloading."""
        for card_item in self._card_items.values():
            if card_item.card.scryfall_id == scryfall_id:
                card_item.set_pixmap(pixmap)

        # Also update preview panel if it's showing this card
        if hasattr(self, "_hover_preview_scryfall_id") and scryfall_id == self._hover_preview_scryfall_id:
            self._set_preview_pixmap(pixmap)

    # ------------------------------------------------------------------
    # Card preview (hover)
    # ------------------------------------------------------------------

    def _show_card_preview(self, card: CardInstance) -> None:
        """Show enlarged card preview in the right panel (called on hover)."""
        self._hover_card_name.setText(card.card_name)

        if card.is_face_down:
            self._hover_preview.setText("(Face Down)")
            self._hover_preview.setPixmap(QPixmap())  # clear
            return

        scryfall_id = card.scryfall_id
        if scryfall_id:
            self._hover_preview_scryfall_id = scryfall_id
            pixmap = self.image_loader.request_image(scryfall_id)
            if pixmap:
                self._set_preview_pixmap(pixmap)
            else:
                self._hover_preview.setText("Loading…")
        else:
            self._hover_preview.setText(card.card_name)

    def _set_preview_pixmap(self, pixmap: QPixmap) -> None:
        """Scale and display a pixmap in the preview panel (auto-fits to label size)."""
        self._current_preview_pixmap = pixmap
        self._rescale_preview()

    def _rescale_preview(self) -> None:
        """Rescale the stored preview pixmap to fit the current label size."""
        if self._current_preview_pixmap and not self._current_preview_pixmap.isNull():
            scaled = self._current_preview_pixmap.scaled(
                self._hover_preview.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._hover_preview.setPixmap(scaled)

    def resizeEvent(self, event) -> None:
        """Rescale preview image when window is resized."""
        super().resizeEvent(event)
        self._rescale_preview()

    def _on_list_hover(self, item: QListWidgetItem | None) -> None:
        """Show preview when hovering over a card in a list widget (hand, graveyard, etc.)."""
        if not item or not self.game_state:
            return
        instance_id = item.data(Qt.ItemDataRole.UserRole)
        if not instance_id:
            return
        card = self.game_state.get_card(instance_id)
        if card:
            self._show_card_preview(card)

    # ------------------------------------------------------------------
    # Game log
    # ------------------------------------------------------------------

    def _log(self, category: str, message: str) -> None:
        """Append a timestamped entry to the game log."""
        ts = time.strftime("%H:%M:%S")
        color = self._log_color(category)
        html = (
            f'<span style="color:#666">[{ts}]</span> '
            f'<span style="color:{color};font-weight:bold">{category}</span> '
            f'<span style="color:#ccc">{message}</span>'
        )
        self._game_log.append(html)
        # Auto-scroll to bottom
        scrollbar = self._game_log.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _log_card_move(self, instance_id: str, target_zone: str) -> None:
        """Log a card zone move."""
        if not self.game_state:
            return
        card = self.game_state.get_card(instance_id)
        name = card.card_name if card else "?"
        self._log("→ Move", f"{name} → {target_zone}")

    @staticmethod
    def _log_color(category: str) -> str:
        """Pick a color for a log category."""
        colors = {
            "🂡 Draw": "#5dade2",
            "🔀 Shuffle": "#a29bfe",
            "↶ Untap All": "#74b9ff",
            "🎲 Dice": "#ffeaa7",
            "⊕ Token": "#55efc4",
            "❤ Life": "#ff6b6b",
            "▶ Play": "#00cec9",
            "→ Move": "#fdcb6e",
            "⚔ Game started": "#e17055",
            "⚠ Library": "#d63031",
        }
        return colors.get(category, "#b2bec3")

    # ------------------------------------------------------------------
    # Visual helpers
    # ------------------------------------------------------------------

    def _add_zone_labels(self) -> None:
        """Add zone area labels to the battlefield scene."""
        font = QFont("Segoe UI", 14, QFont.Weight.Bold)

        label = self._scene.addText("⚔  BATTLEFIELD", font)
        label.setDefaultTextColor(QColor(100, 100, 140, 80))
        label.setPos(20, 10)

        # Grid guidelines (subtle)
        pen = QPen(QColor(60, 60, 80, 40))
        pen.setStyle(Qt.PenStyle.DotLine)
        for y in range(0, 700, CARD_HEIGHT + 20):
            self._scene.addLine(0, y, 1400, y, pen)

    @staticmethod
    def _battlefield_gradient() -> QBrush:
        gradient = QLinearGradient(0, 0, 0, 700)
        gradient.setColorAt(0.0, QColor(22, 22, 42))
        gradient.setColorAt(0.5, QColor(28, 32, 48))
        gradient.setColorAt(1.0, QColor(20, 26, 36))
        return QBrush(gradient)

    @staticmethod
    def _make_zone_frame(title: str, color: str) -> QFrame:
        frame = QFrame()
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        frame.setStyleSheet(f"""
            QFrame {{
                background: {color};
                border: 1px solid #555;
                border-radius: 6px;
            }}
        """)
        label = QLabel(title, frame)
        label.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        label.setStyleSheet("color: #bbb; padding: 4px 6px; border: none; background: transparent;")
        return frame

    @staticmethod
    def _list_style() -> str:
        return """
            QListWidget {
                background: transparent;
                color: #ddd;
                border: none;
                font-size: 11px;
            }
            QListWidget::item {
                padding: 3px 6px;
                border-bottom: 1px solid #333;
            }
            QListWidget::item:selected {
                background: #4a4a6a;
            }
            QListWidget::item:hover {
                background: rgba(80, 80, 120, 80);
            }
        """
