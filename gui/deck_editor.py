"""
DeckEditor – PySide6 widget for building and editing MTG decks.

Features:
- Card search with FTS5 (name/type/text/color filters)
- Card preview with Scryfall image
- Deck list management (add/remove cards, quantity tracking)
- Export deck as JSON for use in game table
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import re

from PySide6.QtCore import Qt, Signal, Slot, QSize
from PySide6.QtGui import QFont, QPixmap, QColor, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.card_database import CardDatabaseManager
from gui.image_loader import ImageLoader

logger = logging.getLogger(__name__)


class DeckEditor(QWidget):
    """Deck editor widget with card search and deck list management."""


    deck_saved = Signal(str)   # Emits deck name after saving

    def __init__(
        self,
        db_manager: CardDatabaseManager,
        image_loader: ImageLoader,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db_manager
        self.image_loader = image_loader
        self._deck: dict[str, dict[str, Any]] = {}  # uuid → {card_data, qty}
        self._sideboard: dict[str, dict[str, Any]] = {}
        self._current_path: str | None = None
        self._deck_meta: dict = {}

        # Card type categories (order matters for display)
        self._type_categories = [
            "Creature", "Instant", "Sorcery", "Artifact",
            "Enchantment", "Planeswalker", "Land", "Other",
        ]

        self._setup_ui()
        self._connect_signals()
        self._load_all_cards()

    # ------------------------------------------------------------------
    # UI Setup
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Main splitter: search panel (left) | preview + deck (right)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # ── Left panel: search + results ──
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(4)

        # Search bar
        search_row = QHBoxLayout()
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Search cards… (name, type, or text)")
        self._search_input.setFont(QFont("Segoe UI", 11))
        self._search_input.setStyleSheet("""
            QLineEdit {
                background: #2a2a3e;
                color: #e0e0e0;
                border: 1px solid #555;
                border-radius: 6px;
                padding: 8px 12px;
            }
            QLineEdit:focus {
                border-color: #7c7cf0;
            }
        """)
        search_row.addWidget(self._search_input)

        self._search_btn = QPushButton("Search")
        self._search_btn.setStyleSheet("""
            QPushButton {
                background: #5a5aac;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 8px 16px;
                font-weight: bold;
            }
            QPushButton:hover { background: #6b6bbd; }
            QPushButton:pressed { background: #4a4a9c; }
        """)
        search_row.addWidget(self._search_btn)
        left_layout.addLayout(search_row)

        # Syntax hint
        syntax_hint = QLabel(
            '<span style="color:#666;font-size:9px;">'
            'Syntax: c:u t:creature mv>=3 r:rare f:modern ci:boros otag:tutor '
            '<a href="#" style="color:#7c7cf0;">(?)</a></span>'
        )
        syntax_hint.setToolTip(
            "Scryfall-like search syntax:\n\n"
            "c: / color:     — Card color (W, U, B, R, G)\n"
            "ci: / identity: — Color identity (W, boros, simic, jund…)\n"
            "t: / type:      — Card type / subtype (creature, goblin…)\n"
            "o: / oracle:    — Oracle text\n"
            "kw: / keyword:  — Keyword (flying, trample, etc.)\n"
            "mv: / cmc:      — Mana value (mv=3, mv>=4, mv<2)\n"
            "pow: / power:   — Power (pow>=5, pow=3)\n"
            "tou: / toughness: — Toughness\n"
            "r: / rarity:    — Rarity (c, u, r, m)\n"
            "s: / set: / e:  — Set code (MH2, DMU)\n"
            "f: / format:    — Format (modern, commander, etc.)\n"
            "a: / artist:    — Artist name\n"
            "otag:           — Oracle tag (tutor, removal, draw, ramp…)\n"
            "is:funny / is:reserved — Flags\n\n"
            "Negation: prefix with - (e.g. -t:creature)\n"
            "Quotes: o:\"enters tapped\"\n"
            "Example: dragon c:r t:creature mv>=4 f:modern"
        )
        syntax_hint.setWordWrap(True)
        left_layout.addWidget(syntax_hint)

        # Results table
        self._results_table = QTableWidget()
        self._results_table.setColumnCount(5)
        self._results_table.setHorizontalHeaderLabels(["Name", "Mana", "Type", "Set", "Prints"])
        self._results_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._results_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._results_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._results_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._results_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._results_table.verticalHeader().setVisible(False)
        self._results_table.setAlternatingRowColors(True)
        self._results_table.setStyleSheet(self._table_style())
        self._results_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._results_table.customContextMenuRequested.connect(self._on_results_context_menu)
        self._results_table.setSortingEnabled(True)
        self._results_table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        left_layout.addWidget(self._results_table, 1)

        # Add to deck button
        add_row = QHBoxLayout()
        self._add_btn = QPushButton("Add to Deck")
        self._add_btn.setStyleSheet("""
            QPushButton {
                background: #2d8f4e;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 8px 20px;
                font-weight: bold;
                font-size: 12px;
            }
            QPushButton:hover { background: #37a05c; }
            QPushButton:pressed { background: #247a40; }
        """)
        add_row.addStretch()
        add_row.addWidget(self._add_btn)
        left_layout.addLayout(add_row)

        splitter.addWidget(left_panel)

        # ── Middle panel: deck list + action buttons ──
        deck_widget = QWidget()
        deck_layout = QVBoxLayout(deck_widget)
        deck_layout.setContentsMargins(0, 0, 0, 0)
        deck_layout.setSpacing(4)

        # Deck list header
        deck_header = QHBoxLayout()
        self._deck_label = QLabel("Deck (0 cards)")
        self._deck_label.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        deck_header.addWidget(self._deck_label)
        deck_header.addStretch()

        self._remove_btn = QPushButton("Remove")
        self._remove_btn.setStyleSheet("""
            QPushButton {
                background: #8f2d2d;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 4px 12px;
            }
            QPushButton:hover { background: #a03737; }
        """)
        deck_header.addWidget(self._remove_btn)
        deck_layout.addLayout(deck_header)

        # Deck filter
        self._deck_filter = QLineEdit()
        self._deck_filter.setPlaceholderText("🔍 Filter deck cards… (name, type, set)")
        self._deck_filter.setStyleSheet("""
            QLineEdit {
                background: #252538; color: #ccc;
                border: 1px solid #444; border-radius: 4px;
                padding: 4px 8px; font-size: 10px;
            }
            QLineEdit:focus { border-color: #7c7cf0; }
        """)
        self._deck_filter.textChanged.connect(self._on_deck_filter)
        deck_layout.addWidget(self._deck_filter)

        # Deck tree
        self._deck_tree = QTreeWidget()
        self._deck_tree.setHeaderLabels(["Name", "Qty", "Mana", "Set"])
        self._deck_tree.setColumnWidth(0, 200)
        self._deck_tree.setColumnWidth(1, 40)
        self._deck_tree.setColumnWidth(2, 80)
        self._deck_tree.setAlternatingRowColors(True)
        self._deck_tree.setStyleSheet(self._tree_style())
        self._deck_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._deck_tree.customContextMenuRequested.connect(self._on_deck_context_menu)
        self._deck_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._deck_tree.setRootIsDecorated(True)
        self._deck_tree.setAnimated(True)
        self._deck_tree.setSortingEnabled(True)
        deck_layout.addWidget(self._deck_tree, 1)

        # Deck actions
        action_row = QHBoxLayout()

        self._save_btn = QPushButton("Save Deck")
        self._save_btn.setStyleSheet(self._action_btn_style("#4a4a8c"))
        action_row.addWidget(self._save_btn)



        action_row.addStretch()
        deck_layout.addLayout(action_row)

        splitter.addWidget(deck_widget)

        # ── Right panel: card preview + mana curve (vertical splitter) ──
        self._right_splitter = QSplitter(Qt.Orientation.Vertical)
        self._right_splitter.setStyleSheet("""
            QSplitter { background: transparent; }
            QSplitter::handle { background: #444; height: 4px; }
        """)

        # -- Top: card preview + info --
        preview_widget = QWidget()
        preview_layout = QVBoxLayout(preview_widget)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(4)

        self._preview_label = QLabel()
        self._preview_label.setMinimumSize(150, 210)
        self._preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview_label.setStyleSheet("""
            QLabel {
                background: #1e1e2e;
                border: 2px solid #444;
                border-radius: 10px;
            }
        """)
        self._preview_label.setText("Select a card\nto preview")
        self._preview_label.setFont(QFont("Segoe UI", 10))
        preview_layout.addWidget(self._preview_label, 1)

        self._card_info = QLabel()
        self._card_info.setWordWrap(True)
        self._card_info.setFont(QFont("Segoe UI", 9))
        self._card_info.setStyleSheet("color: #c0c0c0; padding: 4px;")
        self._card_info.setMaximumHeight(60)
        preview_layout.addWidget(self._card_info)

        self._right_splitter.addWidget(preview_widget)

        # -- Bottom: mana curve chart --
        from gui.mana_curve import ManaCurveWidget

        self._mana_curve = ManaCurveWidget()
        self._mana_curve.setMinimumHeight(100)
        self._right_splitter.addWidget(self._mana_curve)

        self._right_splitter.setSizes([350, 200])
        self._right_splitter.splitterMoved.connect(lambda: self._rescale_preview())

        # Store current preview pixmap for rescaling
        self._current_preview_pixmap: QPixmap | None = None

        # -- Deck Info panel (below mana curve) --
        from core.deck_tags import DECK_TAGS
        info_widget = QWidget()
        info_layout = QVBoxLayout(info_widget)
        info_layout.setContentsMargins(4, 4, 4, 4)
        info_layout.setSpacing(4)

        info_header = QLabel("Deck Info")
        info_header.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        info_header.setStyleSheet("color: #c0c0c0;")
        info_layout.addWidget(info_header)

        # Deck name
        self._info_name = QLineEdit()
        self._info_name.setPlaceholderText("Deck name…")
        self._info_name.setStyleSheet("""
            QLineEdit {
                background: #2a2a3e; color: #e0e0e0;
                border: 1px solid #555; border-radius: 4px;
                padding: 4px 6px; font-size: 11px;
            }
            QLineEdit:focus { border-color: #7c7cf0; }
        """)
        self._info_name.textChanged.connect(self._on_meta_changed)
        info_layout.addWidget(self._info_name)

        # Description
        self._info_desc = QTextEdit()
        self._info_desc.setPlaceholderText("Description…")
        self._info_desc.setMaximumHeight(50)
        self._info_desc.setStyleSheet("""
            QTextEdit {
                background: #2a2a3e; color: #e0e0e0;
                border: 1px solid #555; border-radius: 4px;
                padding: 4px; font-size: 10px;
            }
            QTextEdit:focus { border-color: #7c7cf0; }
        """)
        self._info_desc.textChanged.connect(self._on_meta_changed)
        info_layout.addWidget(self._info_desc)

        # Thumbnail picker
        thumb_row = QHBoxLayout()
        thumb_lbl = QLabel("Thumbnail:")
        thumb_lbl.setStyleSheet("color: #aaa; font-size: 10px;")
        thumb_row.addWidget(thumb_lbl)
        self._thumb_combo = QComboBox()
        self._thumb_combo.setMaxVisibleItems(15)
        self._thumb_combo.setStyleSheet("""
            QComboBox {
                background: #2a2a3e; color: #e0e0e0;
                border: 1px solid #555; border-radius: 4px;
                padding: 3px 6px; font-size: 10px;
            }
            QComboBox::drop-down { border: none; width: 18px; }
            QComboBox QAbstractItemView {
                background: #2a2a3e; color: #e0e0e0;
                selection-background-color: #4a4a6a;
                border: 1px solid #555;
            }
        """)
        self._thumb_combo.addItem("(none)", "")
        self._thumb_combo.currentIndexChanged.connect(self._on_meta_changed)
        thumb_row.addWidget(self._thumb_combo, 1)
        info_layout.addLayout(thumb_row)

        # Tags label
        tags_lbl = QLabel("Tags:")
        tags_lbl.setStyleSheet("color: #aaa; font-size: 10px;")
        info_layout.addWidget(tags_lbl)

        # Tag filter
        self._tag_filter = QLineEdit()
        self._tag_filter.setPlaceholderText("🔍 Filter tags…")
        self._tag_filter.setStyleSheet("""
            QLineEdit {
                background: #252538; color: #ccc;
                border: 1px solid #444; border-radius: 3px;
                padding: 3px 5px; font-size: 10px;
            }
        """)
        self._tag_filter.textChanged.connect(self._on_tag_filter)
        info_layout.addWidget(self._tag_filter)

        # Custom tag input
        custom_tag_row = QHBoxLayout()
        self._custom_tag_input = QLineEdit()
        self._custom_tag_input.setPlaceholderText("+ Add custom tag…")
        self._custom_tag_input.setStyleSheet("""
            QLineEdit {
                background: #252538; color: #ccc;
                border: 1px solid #444; border-radius: 3px;
                padding: 3px 5px; font-size: 10px;
            }
            QLineEdit:focus { border-color: #7c7cf0; }
        """)
        custom_tag_row.addWidget(self._custom_tag_input, 1)
        add_tag_btn = QPushButton("Add")
        add_tag_btn.setStyleSheet("""
            QPushButton {
                background: #3a3a6a; color: #e0e0ff;
                border: 1px solid #555; border-radius: 3px;
                padding: 3px 10px; font-size: 10px;
            }
            QPushButton:hover { background: #4a4a8a; }
        """)
        add_tag_btn.clicked.connect(self._on_add_custom_tag)
        self._custom_tag_input.returnPressed.connect(self._on_add_custom_tag)
        custom_tag_row.addWidget(add_tag_btn)
        info_layout.addLayout(custom_tag_row)

        # Tags scroll area with chip buttons
        tag_scroll = QScrollArea()
        tag_scroll.setWidgetResizable(True)
        tag_scroll.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollArea > QWidget > QWidget { background: transparent; }
        """)
        self._tag_container = QWidget()
        self._tag_container.setStyleSheet("background: transparent;")
        self._tag_grid = QGridLayout(self._tag_container)
        self._tag_grid.setSpacing(4)
        self._tag_grid.setContentsMargins(0, 0, 0, 0)

        self._tag_buttons: dict[str, QPushButton] = {}
        cols = 2
        for idx, (emoji, tag_name) in enumerate(DECK_TAGS):
            btn = QPushButton(f"{emoji} {tag_name}")
            btn.setCheckable(True)
            btn.setStyleSheet("""
                QPushButton {
                    background: #252538; color: #aaa;
                    border: 1px solid #3a3a50; border-radius: 3px;
                    padding: 2px 5px; font-size: 11px;
                    text-align: left;
                }
                QPushButton:checked {
                    background: #3a3a6a; color: #e0e0ff;
                    border-color: #7c7cf0;
                }
                QPushButton:hover { background: #303048; }
            """)
            btn.clicked.connect(self._on_meta_changed)
            self._tag_buttons[tag_name] = btn
            self._tag_grid.addWidget(btn, idx // cols, idx % cols)

        tag_scroll.setWidget(self._tag_container)
        info_layout.addWidget(tag_scroll, 1)

        self._right_splitter.addWidget(info_widget)
        self._right_splitter.setSizes([300, 160, 250])

        splitter.addWidget(self._right_splitter)
        splitter.setSizes([400, 350, 300])

        layout.addWidget(splitter)

    def _connect_signals(self) -> None:
        self._search_btn.clicked.connect(self._on_search)
        self._search_input.returnPressed.connect(self._on_search)
        self._add_btn.clicked.connect(self._on_add_card)
        self._remove_btn.clicked.connect(self._on_remove_card)
        self._results_table.currentCellChanged.connect(self._on_result_selected)
        self._deck_tree.currentItemChanged.connect(self._on_deck_item_selected)
        self._save_btn.clicked.connect(self._on_save_deck)

        self.image_loader.image_ready.connect(self._on_image_ready)
        self._results_table.doubleClicked.connect(self._on_add_card)

    # ------------------------------------------------------------------
    # Deck Info panel helpers
    # ------------------------------------------------------------------

    @Slot()
    def _on_add_custom_tag(self) -> None:
        """Create a custom tag button from the input field."""
        tag_name = self._custom_tag_input.text().strip()
        if not tag_name:
            return
        if tag_name in self._tag_buttons:
            # Already exists — just check it
            self._tag_buttons[tag_name].setChecked(True)
            self._custom_tag_input.clear()
            self._on_meta_changed()
            return
        self._add_tag_button("🏷️", tag_name, checked=True)
        self._custom_tag_input.clear()
        self._on_meta_changed()

    def _add_tag_button(self, emoji: str, tag_name: str, checked: bool = False) -> None:
        """Add a single tag button to the tag grid."""
        btn = QPushButton(f"{emoji} {tag_name}")
        btn.setCheckable(True)
        btn.setChecked(checked)
        btn.setStyleSheet("""
            QPushButton {
                background: #252538; color: #aaa;
                border: 1px solid #3a3a50; border-radius: 3px;
                padding: 2px 5px; font-size: 11px;
                text-align: left;
            }
            QPushButton:checked {
                background: #3a3a6a; color: #e0e0ff;
                border-color: #7c7cf0;
            }
            QPushButton:hover { background: #303048; }
        """)
        btn.clicked.connect(self._on_meta_changed)
        self._tag_buttons[tag_name] = btn
        count = len(self._tag_buttons)
        cols = 2
        self._tag_grid.addWidget(btn, (count - 1) // cols, (count - 1) % cols)

    def _on_meta_changed(self) -> None:
        """Collect current info panel values into _deck_meta."""
        selected_tags = [
            name for name, btn in self._tag_buttons.items() if btn.isChecked()
        ]
        idx = self._thumb_combo.currentIndex()
        self._deck_meta["name"] = self._info_name.text().strip()
        self._deck_meta["description"] = self._info_desc.toPlainText().strip()
        self._deck_meta["tags"] = ", ".join(selected_tags)
        self._deck_meta["thumbnail_card"] = (
            self._thumb_combo.currentText() if idx > 0 else ""
        )
        self._deck_meta["thumbnail_scryfall_id"] = (
            self._thumb_combo.currentData() or ""
        )

    @Slot(str)
    def _on_deck_filter(self, text: str) -> None:
        """Filter deck tree items by name, type, mana, or set."""
        query = text.strip().lower()
        root = self._deck_tree.invisibleRootItem()
        for section_i in range(root.childCount()):
            section = root.child(section_i)  # Maindeck / Sideboard
            any_section_visible = False
            for cat_i in range(section.childCount()):
                child = section.child(cat_i)
                # Check if it's a category node (has children) or a card node
                if child.childCount() > 0:
                    # Category node — show/hide based on children
                    any_cat_visible = False
                    for card_i in range(child.childCount()):
                        card_item = child.child(card_i)
                        if not query:
                            card_item.setHidden(False)
                            any_cat_visible = True
                        else:
                            name = card_item.text(0).lower()
                            mana = card_item.text(2).lower()
                            set_code = card_item.text(3).lower()
                            # Also check type from card data
                            uuid = card_item.data(0, Qt.ItemDataRole.UserRole)
                            type_line = ""
                            for store in (self._deck, self._sideboard):
                                if uuid in store:
                                    type_line = store[uuid]["data"].get("type_line", "").lower()
                                    break
                            visible = (query in name or query in mana
                                       or query in set_code or query in type_line)
                            card_item.setHidden(not visible)
                            if visible:
                                any_cat_visible = True
                    child.setHidden(not any_cat_visible)
                    if any_cat_visible:
                        any_section_visible = True
                else:
                    # Direct card under section (sideboard cards)
                    if not query:
                        child.setHidden(False)
                        any_section_visible = True
                    else:
                        name = child.text(0).lower()
                        mana = child.text(2).lower()
                        set_code = child.text(3).lower()
                        uuid = child.data(0, Qt.ItemDataRole.UserRole)
                        type_line = ""
                        for store in (self._deck, self._sideboard):
                            if uuid in store:
                                type_line = store[uuid]["data"].get("type_line", "").lower()
                                break
                        visible = (query in name or query in mana
                                   or query in set_code or query in type_line)
                        child.setHidden(not visible)
                        if visible:
                            any_section_visible = True
            section.setHidden(not any_section_visible)

    @Slot(str)
    def _on_tag_filter(self, text: str) -> None:
        """Show/hide tag buttons based on filter text."""
        query = text.strip().lower()
        for name, btn in self._tag_buttons.items():
            btn.setVisible(not query or query in name.lower())

    def _sync_info_panel(self) -> None:
        """Populate info panel widgets from _deck_meta and current deck."""
        # Block signals to avoid feedback loop
        self._info_name.blockSignals(True)
        self._info_desc.blockSignals(True)
        self._thumb_combo.blockSignals(True)

        self._info_name.setText(self._deck_meta.get("name", ""))
        self._info_desc.setPlainText(self._deck_meta.get("description", ""))

        # Tags: check matching buttons, also create buttons for custom tags
        active_tags = {
            t.strip() for t in self._deck_meta.get("tags", "").split(",") if t.strip()
        }
        for tag_name in active_tags:
            if tag_name not in self._tag_buttons:
                self._add_tag_button("🏷️", tag_name, checked=True)
        for name, btn in self._tag_buttons.items():
            btn.setChecked(name in active_tags)

        # Thumbnail combo: rebuild from deck + sideboard cards
        self._thumb_combo.clear()
        self._thumb_combo.addItem("(none)", "")
        current_thumb = self._deck_meta.get("thumbnail_card", "")
        selected_idx = 0
        seen: set[str] = set()

        # Main deck cards
        for uuid, entry in self._deck.items():
            card_name = entry["data"].get("name", "")
            if card_name and card_name not in seen:
                seen.add(card_name)
                scryfall_id = entry["data"].get("scryfall_id", "")
                self._thumb_combo.addItem(card_name, scryfall_id)
                if card_name == current_thumb:
                    selected_idx = self._thumb_combo.count() - 1

        # Sideboard cards (highlighted differently)
        sb_start_idx = self._thumb_combo.count()
        for uuid, entry in self._sideboard.items():
            card_name = entry["data"].get("name", "")
            if card_name and card_name not in seen:
                seen.add(card_name)
                scryfall_id = entry["data"].get("scryfall_id", "")
                self._thumb_combo.addItem(f"{card_name}  [SB]", scryfall_id)
                if card_name == current_thumb:
                    selected_idx = self._thumb_combo.count() - 1

        # Highlight sideboard items with a different background
        from PySide6.QtGui import QColor
        for i in range(sb_start_idx, self._thumb_combo.count()):
            self._thumb_combo.setItemData(i, QColor("#3a2a2a"), Qt.ItemDataRole.BackgroundRole)
            self._thumb_combo.setItemData(i, QColor("#ffaa77"), Qt.ItemDataRole.ForegroundRole)

        self._thumb_combo.setCurrentIndex(selected_idx)

        self._info_name.blockSignals(False)
        self._info_desc.blockSignals(False)
        self._thumb_combo.blockSignals(False)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    def _load_all_cards(self) -> None:
        """Pre-load all cards from DB sorted A-Z into the results table."""
        try:
            results = self.db.search_cards("", max_results=5000)
        except Exception as e:
            logger.warning("Failed to load all cards: %s", e)
            results = []
        self._populate_results(results)

    @Slot()
    def _on_search(self) -> None:
        raw_query = self._search_input.text().strip()
        if not raw_query:
            self._load_all_cards()
            return

        # Parse Scryfall-like syntax
        from core.query_parser import parse_query

        parsed = parse_query(raw_query)
        name_query = parsed.name_query
        search_kwargs = parsed.to_search_kwargs()

        # Check if we have any real filters (beyond just exclude_funny)
        has_filters = bool(search_kwargs.keys() - {"exclude_funny"})

        if not name_query and not has_filters:
            return

        try:
            results = self.db.search_cards(
                name_query,
                **search_kwargs,
                max_results=200,
            )
        except Exception as e:
            logger.warning("Search error: %s", e)
            results = []

        self._populate_results(results)

    def _populate_results(self, results: list[dict]) -> None:
        """Populate the results table from a list of card dicts."""
        # Group results by card name — one row per unique card
        self._results_grouped: dict[str, list[dict]] = {}  # name → [printings]
        self._results_data = []  # first printing per name (for display)

        for card in results:
            name = card.get("name", "")
            if name not in self._results_grouped:
                self._results_grouped[name] = []
                self._results_data.append(card)  # representative printing
            self._results_grouped[name].append(card)

        self._results_table.setSortingEnabled(False)
        self._results_table.setRowCount(len(self._results_data))

        for i, card in enumerate(self._results_data):
            name = card.get("name", "")
            num_prints = len(self._results_grouped.get(name, []))
            name_item = QTableWidgetItem(name)
            name_item.setData(Qt.ItemDataRole.UserRole, i)  # store index for lookups
            self._results_table.setItem(i, 0, name_item)
            self._results_table.setItem(i, 1, QTableWidgetItem(card.get("mana_cost", "")))
            self._results_table.setItem(i, 2, QTableWidgetItem(card.get("type_line", "")))
            self._results_table.setItem(i, 3, QTableWidgetItem(card.get("set_code", "").upper()))
            prints_text = str(num_prints) if num_prints > 1 else ""
            self._results_table.setItem(i, 4, QTableWidgetItem(prints_text))

        self._results_table.setSortingEnabled(True)

    def _get_card_for_row(self, row: int) -> dict | None:
        """Get card data for a visual row, handling sort order."""
        item = self._results_table.item(row, 0)
        if not item:
            return None
        idx = item.data(Qt.ItemDataRole.UserRole)
        if idx is None or idx >= len(getattr(self, "_results_data", [])):
            return None
        return self._results_data[idx]

    @Slot(int, int, int, int)
    def _on_result_selected(self, row: int, col: int, prev_row: int, prev_col: int) -> None:
        card = self._get_card_for_row(row)
        if not card:
            return

        scryfall_id = card.get("scryfall_id")

        # Update card info
        info_parts = [
            f"<b>{card.get('name', '')}</b>",
            f"<i>{card.get('type_line', '')}</i>",
        ]
        if card.get("text"):
            info_parts.append(card["text"][:150])
        if card.get("power") and card.get("toughness"):
            info_parts.append(f"<b>{card['power']}/{card['toughness']}</b>")
        self._card_info.setText("<br>".join(info_parts))

        # Load image
        if scryfall_id:
            pixmap = self.image_loader.request_image(scryfall_id)
            if pixmap:
                self._show_preview(scryfall_id, pixmap)
            else:
                self._preview_label.setText("Loading…")
                self._current_preview_id = scryfall_id

    @Slot(str, QPixmap)
    def _on_image_ready(self, scryfall_id: str, pixmap: QPixmap) -> None:
        if hasattr(self, "_current_preview_id") and scryfall_id == self._current_preview_id:
            self._show_preview(scryfall_id, pixmap)

    def _show_preview(self, scryfall_id: str, pixmap: QPixmap) -> None:
        self._current_preview_pixmap = pixmap
        self._rescale_preview()

    def _rescale_preview(self) -> None:
        """Rescale the stored preview pixmap to fit the current label size."""
        if self._current_preview_pixmap and not self._current_preview_pixmap.isNull():
            scaled = self._current_preview_pixmap.scaled(
                self._preview_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._preview_label.setPixmap(scaled)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._rescale_preview()

    @Slot(QTreeWidgetItem, QTreeWidgetItem)
    def _on_deck_item_selected(self, current: QTreeWidgetItem | None, previous: QTreeWidgetItem | None) -> None:
        """Show preview when clicking a card in the deck tree."""
        if not current:
            return
        uuid = current.data(0, Qt.ItemDataRole.UserRole)
        if not uuid:
            return  # category header clicked

        # Look up in both deck and sideboard
        entry = self._deck.get(uuid) or self._sideboard.get(uuid)
        if not entry:
            return
        card = entry["data"]
        scryfall_id = card.get("scryfall_id")

        # Update card info
        info_parts = [
            f"<b>{card.get('name', '')}</b>",
            f"<i>{card.get('type_line', '')}</i>",
        ]
        if card.get("text"):
            info_parts.append(card["text"][:150])
        self._card_info.setText("<br>".join(info_parts))

        # Load image
        if scryfall_id:
            pixmap = self.image_loader.request_image(scryfall_id)
            if pixmap:
                self._show_preview(scryfall_id, pixmap)
            else:
                self._preview_label.setText("Loading…")
                self._current_preview_id = scryfall_id

    @Slot()
    def _on_add_card(self) -> None:
        row = self._results_table.currentRow()
        card = self._get_card_for_row(row)
        if not card:
            return

        uuid = card["uuid"]

        if uuid in self._deck:
            self._deck[uuid]["qty"] += 1
        else:
            self._deck[uuid] = {"data": card, "qty": 1}

        self._refresh_deck_table()

    @Slot()
    def _on_remove_card(self) -> None:
        item = self._deck_tree.currentItem()
        if not item:
            return
        uuid = item.data(0, Qt.ItemDataRole.UserRole)
        if not uuid:
            return  # category header

        # Check deck first, then sideboard
        for store in (self._deck, self._sideboard):
            if uuid in store:
                store[uuid]["qty"] -= 1
                if store[uuid]["qty"] <= 0:
                    del store[uuid]
                self._refresh_deck_table()
                return

    def _on_results_context_menu(self, pos) -> None:
        """Right-click on search results: Add to Deck/Sideboard, Change Printing."""
        from PySide6.QtWidgets import QMenu

        row = self._results_table.rowAt(pos.y())
        card = self._get_card_for_row(row)
        if not card:
            return

        name = card.get("name", "")
        uuid = card.get("uuid", "")

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #2a2a3e; color: #fff; border: 1px solid #444;
            }
            QMenu::item { padding: 6px 20px; }
            QMenu::item:selected { background-color: #5a5adc; }
        """)

        # Add to Main Deck
        add_main = menu.addAction("➕ Add to Main Deck")
        add_main.triggered.connect(lambda: self._add_card_to_store(card, self._deck))

        # Add to Sideboard
        add_sb = menu.addAction("📋 Add to Sideboard")
        add_sb.triggered.connect(lambda: self._add_card_to_store(card, self._sideboard))

        # Change Printing (only if multiple printings exist)
        all_printings = self.db.get_cards_by_name(name)
        if len(all_printings) > 1:
            menu.addSeparator()
            change_print = menu.addAction(f"🖨️ Change Printing ({len(all_printings)} available)")
            change_print.triggered.connect(lambda: self._pick_printing(name, card.get("uuid"), all_printings))

        menu.exec(self._results_table.viewport().mapToGlobal(pos))

    def _add_card_to_store(self, card: dict, store: dict) -> None:
        """Add a card to a given store (deck or sideboard)."""
        uuid = card["uuid"]
        if uuid in store:
            store[uuid]["qty"] += 1
        else:
            store[uuid] = {"data": card, "qty": 1}
        self._refresh_deck_table()

    def _pick_printing(self, name: str, current_uuid: str, all_printings: list) -> None:
        """Open the printing picker dialog."""
        from gui.printing_picker import PrintingPickerDialog

        dlg = PrintingPickerDialog(
            card_name=name,
            printings=all_printings,
            current_uuid=current_uuid,
            image_loader=self.image_loader,
            parent=self,
        )
        dlg.exec()
        chosen = dlg.get_selected()
        if chosen:
            self._update_search_printing(name, chosen)

    def _on_deck_context_menu(self, pos) -> None:
        """Right-click on deck tree: actions for one or many selected cards."""
        # Gather all selected card items (skip headers)
        selected_items = self._deck_tree.selectedItems()
        card_items = []
        for it in selected_items:
            uid = it.data(0, Qt.ItemDataRole.UserRole)
            if uid and (uid in self._deck or uid in self._sideboard):
                card_items.append(it)

        if not card_items:
            return

        multi = len(card_items) > 1

        from PySide6.QtWidgets import QMenu, QInputDialog

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu { background: #2b2b3d; color: #e0e0e0; border: 1px solid #555; }
            QMenu::item:selected { background: #4a4a6a; }
        """)

        label = f"{len(card_items)} cards" if multi else card_items[0].text(0)

        # Bulk actions
        add_one = menu.addAction(f"➕ Add 1 copy each ({label})" if multi else "➕ Add 1 copy")

        # Single-card-only actions
        set_qty_action = None
        change_print_action = None
        if not multi:
            uuid = card_items[0].data(0, Qt.ItemDataRole.UserRole)
            store = self._sideboard if uuid in self._sideboard else self._deck
            entry = store[uuid]
            set_qty_action = menu.addAction(f"🔢 Set quantity… (current: {entry['qty']})")
            menu.addSeparator()
            name = entry["data"].get("name", "")
            all_printings = self.db.get_cards_by_name(name)
            if len(all_printings) > 1:
                change_print_action = menu.addAction(
                    f"🎨 Change Printing ({len(all_printings)} available)…"
                )
                menu.addSeparator()
        else:
            menu.addSeparator()

        move_to_sb = menu.addAction("⬇ Move to Sideboard")
        move_to_main = menu.addAction("⬆ Move to Maindeck")

        menu.addSeparator()
        remove_one = menu.addAction(f"➖ Remove 1 each ({label})" if multi else "➖ Remove 1")
        remove_all = menu.addAction(f"❌ Remove All ({label})" if multi else "❌ Remove All")

        chosen = menu.exec(self._deck_tree.viewport().mapToGlobal(pos))
        if not chosen:
            return

        # Collect uuid→store pairs for all selected items
        targets = []
        for it in card_items:
            uid = it.data(0, Qt.ItemDataRole.UserRole)
            st = self._sideboard if uid in self._sideboard else self._deck
            if uid in st:
                targets.append((uid, st))

        if chosen == add_one:
            for uid, st in targets:
                st[uid]["qty"] += 1
            self._refresh_deck_table()

        elif chosen == set_qty_action and not multi:
            uid, st = targets[0]
            entry = st[uid]
            qty, ok = QInputDialog.getInt(
                self, "Set Quantity",
                f"How many copies of {entry['data'].get('name', '')}?",
                entry["qty"], 1, 99,
            )
            if ok:
                entry["qty"] = qty
                self._refresh_deck_table()

        elif chosen == remove_one:
            for uid, st in targets:
                st[uid]["qty"] -= 1
                if st[uid]["qty"] <= 0:
                    del st[uid]
            self._refresh_deck_table()

        elif chosen == remove_all:
            for uid, st in targets:
                del st[uid]
            self._refresh_deck_table()

        elif chosen == move_to_sb:
            for uid, st in targets:
                if st is self._deck:
                    entry = st[uid]
                    card = entry["data"]
                    qty = entry["qty"]
                    del st[uid]
                    if uid in self._sideboard:
                        self._sideboard[uid]["qty"] += qty
                    else:
                        self._sideboard[uid] = {"data": card, "qty": qty}
            self._refresh_deck_table()

        elif chosen == move_to_main:
            for uid, st in targets:
                if st is self._sideboard:
                    entry = st[uid]
                    card = entry["data"]
                    qty = entry["qty"]
                    del st[uid]
                    if uid in self._deck:
                        self._deck[uid]["qty"] += qty
                    else:
                        self._deck[uid] = {"data": card, "qty": qty}
            self._refresh_deck_table()

        elif chosen == change_print_action and not multi:
            uid = card_items[0].data(0, Qt.ItemDataRole.UserRole)
            st = self._sideboard if uid in self._sideboard else self._deck
            name = st[uid]["data"].get("name", "")
            all_printings = self.db.get_cards_by_name(name)
            self._open_printing_picker(uid, name, all_printings)

    def _open_printing_picker(
        self, current_uuid: str, card_name: str, all_printings: list
    ) -> None:
        """Open the printing picker dialog and swap the card if a new printing is chosen."""
        from gui.printing_picker import PrintingPickerDialog

        dlg = PrintingPickerDialog(
            card_name=card_name,
            printings=all_printings,
            current_uuid=current_uuid,
            image_loader=self.image_loader,
            parent=self,
        )
        dlg.exec()
        chosen = dlg.get_selected()
        if not chosen or chosen["uuid"] == current_uuid:
            return

        # Swap: keep quantity, change printing
        new_uuid = chosen["uuid"]
        qty = self._deck[current_uuid]["qty"]
        del self._deck[current_uuid]

        if new_uuid in self._deck:
            self._deck[new_uuid]["qty"] += qty
        else:
            self._deck[new_uuid] = {"data": chosen, "qty": qty}

        self._refresh_deck_table()
        self._update_search_printing(card_name, chosen)

    def _update_search_printing(self, card_name: str, new_printing: dict) -> None:
        """Update the search results table to show the chosen printing as default."""
        if not hasattr(self, "_results_data"):
            return

        for i, card in enumerate(self._results_data):
            if card.get("name", "") == card_name:
                # Replace the representative printing
                self._results_data[i] = new_printing
                # Find the visual row for this data index
                for visual_row in range(self._results_table.rowCount()):
                    item = self._results_table.item(visual_row, 0)
                    if item and item.data(Qt.ItemDataRole.UserRole) == i:
                        self._results_table.setItem(
                            visual_row, 3, QTableWidgetItem(new_printing.get("set_code", "").upper())
                        )
                        break
                # Update card preview image
                scryfall_id = new_printing.get("scryfall_id")
                if scryfall_id:
                    self._current_preview_id = scryfall_id
                    pixmap = self.image_loader.request_image(scryfall_id)
                    if pixmap:
                        self._show_preview(scryfall_id, pixmap)
                    else:
                        self._preview_label.setText("Loading…")
                break

    @Slot()
    def _on_save_deck(self) -> None:
        if not self._deck:
            return

        # Collect latest info panel values
        self._on_meta_changed()

        # Default to UserDecks directory
        from pathlib import Path
        decks_dir = Path("UserDecks")
        decks_dir.mkdir(exist_ok=True)

        if self._current_path:
            path = self._current_path
        else:
            default_dir = str(decks_dir)
            path, _ = QFileDialog.getSaveFileName(
                self, "Save Deck", default_dir, "JSON Files (*.json);;All Files (*)"
            )
            if not path:
                return

        deck_data = []
        for uuid, entry in self._deck.items():
            for _ in range(entry["qty"]):
                deck_data.append({
                    "card_uuid": uuid,
                    "card_name": entry["data"].get("name", ""),
                    "scryfall_id": entry["data"].get("scryfall_id", ""),
                })

        sideboard_data = []
        for uuid, entry in self._sideboard.items():
            for _ in range(entry["qty"]):
                sideboard_data.append({
                    "card_uuid": uuid,
                    "card_name": entry["data"].get("name", ""),
                    "scryfall_id": entry["data"].get("scryfall_id", ""),
                })

        save_data = {"deck": deck_data, "sideboard": sideboard_data}

        # Preserve existing metadata
        if self._deck_meta:
            save_data["meta"] = self._deck_meta

        with open(path, "w", encoding="utf-8") as f:
            json.dump(save_data, f, indent=2)

        self._current_path = path
        deck_name = self._deck_meta.get("name", "") or Path(path).stem
        logger.info("Deck saved to %s (%d cards)", path, len(deck_data))
        self.deck_saved.emit(deck_name)

    def load_deck_from_path(self, path: str) -> None:
        """Load a deck from a JSON file path."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)

            deck_list = data.get("deck", [])
            sideboard_list = data.get("sideboard", [])
            self._deck.clear()
            self._sideboard.clear()
            self._current_path = path
            self._deck_meta = data.get("meta", {})

            for card_entry in deck_list:
                uuid = card_entry["card_uuid"]
                if uuid in self._deck:
                    self._deck[uuid]["qty"] += 1
                else:
                    card_data = self.db.get_card_by_uuid(uuid) or card_entry
                    self._deck[uuid] = {"data": card_data, "qty": 1}

            for card_entry in sideboard_list:
                uuid = card_entry["card_uuid"]
                if uuid in self._sideboard:
                    self._sideboard[uuid]["qty"] += 1
                else:
                    card_data = self.db.get_card_by_uuid(uuid) or card_entry
                    self._sideboard[uuid] = {"data": card_data, "qty": 1}

            self._refresh_deck_table()
            self._sync_info_panel()
            logger.info("Deck loaded from %s (%d unique, %d cards total)",
                        path, len(self._deck), sum(e["qty"] for e in self._deck.values()))
        except Exception as e:
            logger.warning("Failed to load deck from %s: %s", path, e)
            QMessageBox.warning(self, "Load Error", f"Failed to load deck:\n{e}")


    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _refresh_deck_table(self) -> None:
        self._deck_tree.setSortingEnabled(False)
        main_total = sum(e["qty"] for e in self._deck.values())
        sb_total = sum(e["qty"] for e in self._sideboard.values())
        label_parts = [f"Deck ({main_total} cards)"]
        if sb_total:
            label_parts.append(f" + {sb_total} SB")
        self._deck_label.setText("".join(label_parts))

        self._deck_tree.clear()

        # -- Maindeck categories --
        main_node = QTreeWidgetItem(self._deck_tree, [f"Maindeck ({main_total})"])
        main_node.setFont(0, QFont("Segoe UI", 11, QFont.Weight.Bold))
        main_node.setExpanded(True)

        # Group cards by type
        categorized: dict[str, list[tuple[str, dict]]] = {cat: [] for cat in self._type_categories}
        for uuid, entry in self._deck.items():
            cat = self._categorize_card(entry["data"])
            categorized[cat].append((uuid, entry))

        for cat_name in self._type_categories:
            cards_in_cat = categorized[cat_name]
            if not cards_in_cat:
                continue
            cat_total = sum(e["qty"] for _, e in cards_in_cat)
            cat_node = QTreeWidgetItem(main_node, [f"{cat_name} ({cat_total})"])
            cat_node.setFont(0, QFont("Segoe UI", 10, QFont.Weight.Bold))
            cat_node.setForeground(0, QColor("#aaa"))
            cat_node.setExpanded(True)

            for uuid, entry in cards_in_cat:
                card = entry["data"]
                item = QTreeWidgetItem(cat_node, [
                    card.get("name", ""),
                    str(entry["qty"]),
                    card.get("mana_cost", ""),
                    card.get("set_code", "").upper(),
                ])
                item.setData(0, Qt.ItemDataRole.UserRole, uuid)

        # -- Sideboard --
        sb_node = QTreeWidgetItem(self._deck_tree, [f"Sideboard ({sb_total})"])
        sb_node.setFont(0, QFont("Segoe UI", 11, QFont.Weight.Bold))
        sb_node.setExpanded(True)

        for uuid, entry in self._sideboard.items():
            card = entry["data"]
            item = QTreeWidgetItem(sb_node, [
                card.get("name", ""),
                str(entry["qty"]),
                card.get("mana_cost", ""),
                card.get("set_code", "").upper(),
            ])
            item.setData(0, Qt.ItemDataRole.UserRole, uuid)

        # Update mana curve chart
        self._mana_curve.update_data(self._deck)

        # Update thumbnail combo with current deck + sideboard cards
        current_thumb = self._deck_meta.get("thumbnail_card", "")
        self._thumb_combo.blockSignals(True)
        self._thumb_combo.clear()
        self._thumb_combo.addItem("(none)", "")
        selected_idx = 0
        seen: set[str] = set()

        # Main deck cards
        for uuid, entry in self._deck.items():
            card_name = entry["data"].get("name", "")
            if card_name and card_name not in seen:
                seen.add(card_name)
                scryfall_id = entry["data"].get("scryfall_id", "")
                self._thumb_combo.addItem(card_name, scryfall_id)
                if card_name == current_thumb:
                    selected_idx = self._thumb_combo.count() - 1

        # Sideboard cards (highlighted differently)
        sb_start_idx = self._thumb_combo.count()
        for uuid, entry in self._sideboard.items():
            card_name = entry["data"].get("name", "")
            if card_name and card_name not in seen:
                seen.add(card_name)
                scryfall_id = entry["data"].get("scryfall_id", "")
                self._thumb_combo.addItem(f"{card_name}  [SB]", scryfall_id)
                if card_name == current_thumb:
                    selected_idx = self._thumb_combo.count() - 1

        # Highlight sideboard items with a different color
        from PySide6.QtGui import QColor as _QColor
        for i in range(sb_start_idx, self._thumb_combo.count()):
            self._thumb_combo.setItemData(i, _QColor("#3a2a2a"), Qt.ItemDataRole.BackgroundRole)
            self._thumb_combo.setItemData(i, _QColor("#ffaa77"), Qt.ItemDataRole.ForegroundRole)

        self._thumb_combo.setCurrentIndex(selected_idx)
        self._thumb_combo.blockSignals(False)
        self._deck_tree.setSortingEnabled(True)

        # Re-apply filter if active
        if hasattr(self, '_deck_filter') and self._deck_filter.text().strip():
            self._on_deck_filter(self._deck_filter.text())

    def _categorize_card(self, card: dict) -> str:
        """Determine the type category for a card based on its type_line."""
        type_line = card.get("type_line", "").lower()
        for cat in self._type_categories:
            if cat.lower() in type_line:
                return cat
        return "Other"

    @staticmethod
    def _combo_style() -> str:
        return """
            QComboBox {
                background: #2a2a3e;
                color: #e0e0e0;
                border: 1px solid #555;
                border-radius: 4px;
                padding: 4px 8px;
                min-width: 80px;
            }
            QComboBox::drop-down {
                border: none;
            }
            QComboBox QAbstractItemView {
                background: #2a2a3e;
                color: #e0e0e0;
                selection-background-color: #4a4a6a;
            }
        """

    @staticmethod
    def _table_style() -> str:
        return """
            QTableWidget {
                background: #1e1e2e;
                alternate-background-color: #252538;
                color: #e0e0e0;
                border: 1px solid #444;
                gridline-color: #333;
                selection-background-color: #4a4a6a;
            }
            QHeaderView::section {
                background: #2a2a3e;
                color: #c0c0c0;
                border: 1px solid #444;
                padding: 4px;
                font-weight: bold;
            }
        """

    @staticmethod
    def _tree_style() -> str:
        return """
            QTreeWidget {
                background: #1e1e2e;
                alternate-background-color: #252538;
                color: #e0e0e0;
                border: 1px solid #444;
                selection-background-color: #4a4a6a;
                outline: none;
            }
            QTreeWidget::item {
                padding: 3px 4px;
            }
            QTreeWidget::item:selected {
                background: #4a4a6a;
            }
            QTreeWidget::branch {
                background: #1e1e2e;
            }
            QHeaderView::section {
                background: #2a2a3e;
                color: #c0c0c0;
                border: 1px solid #444;
                padding: 4px;
                font-weight: bold;
            }
        """

    @staticmethod
    def _action_btn_style(color: str) -> str:
        return f"""
            QPushButton {{
                background: {color};
                color: white;
                border: none;
                border-radius: 6px;
                padding: 8px 16px;
                font-weight: bold;
            }}
            QPushButton:hover {{ background: {color}cc; }}
        """
