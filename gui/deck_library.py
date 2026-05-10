"""
DeckLibrary – PySide6 widget showing a grid of saved decks.

Each deck card shows: thumbnail image, name, tags, description.
Decks are stored as JSON files in the UserDecks folder.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal, Slot, QSize, QRect, QPoint
from PySide6.QtGui import QFont, QPixmap, QColor, QPainter, QPen, QBrush, QLinearGradient
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.card_database import CardDatabaseManager
from gui.image_loader import ImageLoader
from gui.flow_layout import FlowLayout

logger = logging.getLogger(__name__)

_DECKS_DIR = Path("UserDecks")


class _FlowLayout(QGridLayout):
    """Simple flow layout: places widgets left-to-right, wrapping to next row.

    Uses a QGridLayout internally but recalculates columns on resize.
    For simplicity, we just use a flat widget list + manual positioning.
    """
    pass


class DeckLibrary(QWidget):
    """Deck library page showing saved decks as cards in a grid."""

    # Emitted when user wants to edit a deck; carries the file path
    open_deck = Signal(str)
    # Emitted when user clicks Create Deck
    create_deck = Signal()
    # Emitted when user clicks Import Deck; carries the parsed deck dict
    import_deck = Signal(dict)

    def __init__(
        self,
        db_manager: CardDatabaseManager,
        image_loader: ImageLoader,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db_manager
        self.image_loader = image_loader
        self._view_mode = "large"  # "large", "small", "list"
        _DECKS_DIR.mkdir(exist_ok=True)
        self._deck_cards: list[DeckCard] = []
        self._setup_ui()
        self.refresh()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)

        # Header
        header = QHBoxLayout()
        title = QLabel("My Decks")
        title.setFont(QFont("Segoe UI", 18, QFont.Weight.Bold))
        title.setStyleSheet("color: #e0e0e0;")
        header.addWidget(title)
        header.addStretch()

        new_btn = QPushButton("+ New Deck")
        new_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #5a5adc, stop:1 #7c5af0);
                color: white; border: none; border-radius: 6px;
                padding: 8px 20px; font-weight: bold; font-size: 12px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #6a6aec, stop:1 #8c6af0);
            }
            QPushButton::menu-indicator { image: none; }
        """)

        menu = QMenu(new_btn)
        menu.setStyleSheet("""
            QMenu {
                background-color: #2a2a3e; color: #fff; border: 1px solid #444; border-radius: 4px;
            }
            QMenu::item {
                padding: 6px 20px;
            }
            QMenu::item:selected {
                background-color: #5a5adc;
            }
        """)

        action_create = menu.addAction("✨ Create Deck")
        action_create.triggered.connect(lambda: self.create_deck.emit())

        action_import = menu.addAction("📋 Import Deck (Text)")
        action_import.triggered.connect(self._on_import_plaintext)

        new_btn.setMenu(menu)
        header.addWidget(new_btn)

        refresh_btn = QPushButton("⟳ Refresh")
        refresh_btn.setStyleSheet("""
            QPushButton {
                background: #2a2a3e; color: #ccc; border: 1px solid #555;
                border-radius: 6px; padding: 8px 16px; font-size: 11px;
            }
            QPushButton:hover { background: #353550; }
        """)
        refresh_btn.clicked.connect(self.refresh)
        header.addWidget(refresh_btn)

        layout.addLayout(header)

        # Search box
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("🔍  Search decks by name or tag…")
        self._search_input.setStyleSheet("""
            QLineEdit {
                background: #2a2a3e; color: #e0e0e0;
                border: 1px solid #555; border-radius: 6px;
                padding: 8px 12px; font-size: 12px;
            }
            QLineEdit:focus { border-color: #7c7cf0; }
        """)
        self._search_input.textChanged.connect(self._on_filter_changed)
        layout.addWidget(self._search_input)

        # Scroll area for deck cards
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollArea > QWidget > QWidget { background: transparent; }
        """)

        self._flow_container = QWidget()
        self._flow_container.setStyleSheet("background: transparent;")
        self._flow_box = QVBoxLayout(self._flow_container)
        self._flow_box.setContentsMargins(0, 8, 0, 8)
        self._flow_box.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Use custom FlowLayout for wrapping cards naturally without stretch
        self._cards_container = QWidget()
        self._cards_container.setStyleSheet("background: transparent;")
        self._flow_layout = FlowLayout(self._cards_container, margin=0, h_spacing=16, v_spacing=16)
        
        self._flow_box.addWidget(self._cards_container)
        self._flow_box.addStretch()

        self._scroll.setWidget(self._flow_container)
        layout.addWidget(self._scroll, 1)

    @Slot(str)
    def _on_filter_changed(self, text: str) -> None:
        """Filter visible deck cards by name or tag."""
        query = text.strip().lower()
        for card in self._deck_cards:
            meta = card._data.get("meta", {})
            name = meta.get("name", "").lower()
            tags = meta.get("tags", "").lower()
            card.setVisible(not query or query in name or query in tags)

    def refresh(self) -> None:
        """Reload all decks from the UserDecks directory."""
        # Clear existing cards
        for card in self._deck_cards:
            card.deleteLater()
        self._deck_cards.clear()

        # Clear grid
        while self._flow_layout.count():
            item = self._flow_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # Scan directory
        if not _DECKS_DIR.exists():
            _DECKS_DIR.mkdir(exist_ok=True)
            return

        deck_files = sorted(_DECKS_DIR.glob("*.json"))

        if not deck_files:
            empty_lbl = QLabel("No decks yet. Click '+ New Deck' to create one!")
            empty_lbl.setStyleSheet("color: #666; font-size: 13px;")
            empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._flow_layout.addWidget(empty_lbl)
            return

        for path in deck_files:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue

            card = DeckCard(path, data, self.db, self.image_loader,
                            mode=self._view_mode)
            card.edit_clicked.connect(self._on_edit_deck)
            card.delete_clicked.connect(self._on_delete_deck)
            card.meta_clicked.connect(self._on_edit_meta)
            self._deck_cards.append(card)
            self._flow_layout.addWidget(card)

    def set_view_mode(self, mode: str) -> None:
        """Switch view mode: 'large', 'small', or 'list'."""
        self._view_mode = mode
        self.refresh()

        pass

    @Slot()
    def _on_import_plaintext(self) -> None:
        """Import a deck from clipboard text (format: '1 Card Name' per line).
        Cards after a blank line are treated as sideboard.
        """
        from PySide6.QtWidgets import QApplication
        import re

        clipboard = QApplication.clipboard()
        text = clipboard.text().strip() if clipboard else ""

        if not text:
            QMessageBox.warning(
                self, "Empty Clipboard",
                "Clipboard is empty.\n\n"
                "Copy your deck list first (format: '1 Card Name' per line), "
                "then click this button.",
            )
            return

        # Split into main deck and sideboard sections on blank line
        sections = re.split(r'\n\s*\n', text, maxsplit=1)
        main_text = sections[0]
        sb_text = sections[1] if len(sections) > 1 else ""

        deck_dict = {}
        sb_dict = {}
        not_found: list[str] = []
        total_added = 0
        total_sb = 0

        # Pattern: optional quantity (default 1) followed by card name
        line_pattern = re.compile(r"^\s*(\d+)?\s*[xX]?\s*(.+?)\s*$")

        def _parse_cards(lines_text: str, target: dict) -> int:
            nonlocal not_found
            added = 0
            for raw_line in lines_text.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or line.startswith("//"):
                    continue

                match = line_pattern.match(line)
                if not match:
                    continue

                qty_str, card_name = match.groups()
                qty = int(qty_str) if qty_str else 1
                card_name = card_name.strip()

                if not card_name:
                    continue

                cards = self.db.get_cards_by_name(card_name)
                if not cards:
                    try:
                        search_results = self.db.search_cards(card_name, max_results=1)
                        if search_results and search_results[0].get("name", "").lower() == card_name.lower():
                            cards = [search_results[0]]
                    except Exception:
                        pass

                if cards:
                    card = cards[0]
                    uuid = card["uuid"]
                    if uuid in target:
                        target[uuid]["qty"] += qty
                    else:
                        target[uuid] = {"data": card, "qty": qty}
                    added += qty
                else:
                    not_found.append(f"{qty} {card_name}")
            return added

        total_added = _parse_cards(main_text, deck_dict)
        if sb_text:
            total_sb = _parse_cards(sb_text, sb_dict)

        if not deck_dict and not sb_dict:
            QMessageBox.warning(self, "Import Failed", "Could not find any matching cards to import.")
            return
        
        msg_parts = [f"Imported {total_added} cards ({len(deck_dict)} unique)!"]
        if total_sb:
            msg_parts.append(f"Sideboard: {total_sb} cards ({len(sb_dict)} unique)")
        if not_found:
            msg_parts.append(f"\n{len(not_found)} card(s) not found in database:")
            for entry in not_found[:20]:
                msg_parts.append(f"  • {entry}")
            if len(not_found) > 20:
                msg_parts.append(f"  … and {len(not_found) - 20} more.")

        QMessageBox.information(self, "Import Result", "\n".join(msg_parts))
        
        # Pass the imported cards up to MainWindow to open an editor
        self.import_deck.emit({"deck": deck_dict, "sideboard": sb_dict})

    @Slot(str)
    def _on_edit_deck(self, path: str) -> None:
        self.open_deck.emit(path)

    @Slot(str)
    def _on_delete_deck(self, path: str) -> None:
        reply = QMessageBox.question(
            self, "Delete Deck",
            f"Delete '{Path(path).stem}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                os.remove(path)
                logger.info("Deleted deck: %s", path)
            except Exception as e:
                QMessageBox.warning(self, "Error", f"Could not delete: {e}")
            self.refresh()

    @Slot(str)
    def _on_edit_meta(self, path: str) -> None:
        """Edit deck metadata (name, tags, description, thumbnail)."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return

        meta = data.get("meta", {})
        deck_cards = data.get("deck", [])

        # Build unique card entries: {name -> scryfall_id}
        card_entries: list[dict[str, str]] = []
        seen: set[str] = set()
        for c in deck_cards:
            name = c.get("card_name", "")
            if name and name not in seen:
                seen.add(name)
                card_entries.append({
                    "card_name": name,
                    "scryfall_id": c.get("scryfall_id", ""),
                })
        card_entries.sort(key=lambda x: x["card_name"])

        dlg = DeckMetaDialog(self, title="Edit Deck Info", meta=meta, card_entries=card_entries)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        data["meta"] = dlg.get_meta()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        self.refresh()

    @staticmethod
    def _safe_filename(name: str) -> str:
        return "".join(c if c.isalnum() or c in " _-" else "_" for c in name).strip() or "deck"


class DeckCard(QWidget):
    """A single deck card widget for the library grid."""

    edit_clicked = Signal(str)
    delete_clicked = Signal(str)
    meta_clicked = Signal(str)

    # Dimensions per view mode
    _MODE_SIZES = {
        "large": (280, 0, 380, 14, 11),   # w, h (0=auto), thumb_h, name_size, info_size
        "small": (180, 0, 180, 11, 9),
        "list":  (None, 70, 50, 11, 9),      # None width = expanding
    }

    def __init__(
        self,
        path: Path,
        data: dict,
        db: CardDatabaseManager,
        image_loader: ImageLoader,
        mode: str = "large",
    ) -> None:
        super().__init__()
        self._path = str(path)
        self._data = data
        self.db = db
        self.image_loader = image_loader
        self._mode = mode
        w, h, _, _, _ = self._MODE_SIZES.get(mode, self._MODE_SIZES["large"])
        if mode == "list":
            self.setFixedHeight(h)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        else:
            self.setFixedWidth(w)
            self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._setup_ui()

    def _setup_ui(self) -> None:
        meta = self._data.get("meta", {})
        deck = self._data.get("deck", [])
        sideboard = self._data.get("sideboard", [])

        name = meta.get("name", Path(self._path).stem)
        tags = meta.get("tags", "")
        desc = meta.get("description", "")
        thumb_scryfall = meta.get("thumbnail_scryfall_id", "")

        card_count = len(deck)
        sb_count = len(sideboard)
        _, _, thumb_h, name_sz, info_sz = self._MODE_SIZES.get(
            self._mode, self._MODE_SIZES["large"]
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        container = QWidget()
        container.setStyleSheet("""
            QWidget {
                background: #1e1e30;
                border: 1px solid #3a3a5a;
                border-radius: 10px;
            }
            QWidget:hover {
                border-color: #7c7cf0;
            }
        """)

        if self._mode == "list":
            # Horizontal layout for list mode
            inner = QHBoxLayout(container)
            inner.setContentsMargins(6, 4, 6, 4)
            inner.setSpacing(8)

            # Small thumbnail
            self._thumb_label = QLabel()
            self._thumb_label.setFixedSize(thumb_h, thumb_h)
            self._thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._thumb_label.setStyleSheet("""
                QLabel { background: #151525; border-radius: 4px;
                         border: 1px solid #2a2a44; }
            """)
            self._load_thumb(thumb_scryfall)
            inner.addWidget(self._thumb_label)

            # Info column
            info_col = QVBoxLayout()
            info_col.setSpacing(1)
            name_lbl = QLabel(name)
            name_lbl.setFont(QFont("Segoe UI", name_sz, QFont.Weight.Bold))
            name_lbl.setStyleSheet("color: #e0e0e0; border: none; background: transparent;")
            info_col.addWidget(name_lbl)

            count_text = f"{card_count} cards"
            if sb_count:
                count_text += f" + {sb_count} SB"
            if tags:
                count_text += f"  |  {tags}"
            sub_lbl = QLabel(count_text)
            sub_lbl.setStyleSheet(f"color: #888; font-size: {info_sz}px; border: none; background: transparent;")
            info_col.addWidget(sub_lbl)
            inner.addLayout(info_col, 1)
        else:
            # Vertical layout for tile modes
            inner = QVBoxLayout(container)
            inner.setContentsMargins(6, 6, 6, 6)
            inner.setSpacing(2)

            # Name
            name_lbl = QLabel(name)
            name_lbl.setFont(QFont("Segoe UI", name_sz, QFont.Weight.Bold))
            name_lbl.setStyleSheet("color: #e0e0e0; border: none; background: transparent;")
            name_lbl.setWordWrap(True)
            inner.addWidget(name_lbl)

            # Card count
            count_text = f"{card_count} cards"
            if sb_count:
                count_text += f" + {sb_count} SB"
            count_lbl = QLabel(count_text)
            count_lbl.setStyleSheet(f"color: #888; font-size: {info_sz}px; border: none; background: transparent;")
            inner.addWidget(count_lbl)

            # Thumbnail
            self._thumb_label = QLabel()
            self._thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._thumb_label.setStyleSheet("""
                QLabel {
                    background: transparent;
                    border: none;
                    padding: 0;
                    margin: 0;
                }
            """)
            self._load_thumb(thumb_scryfall)
            inner.addWidget(self._thumb_label, 1)

            # Tags
            if tags and self._mode == "large":
                tags_lbl = QLabel(tags)
                tags_lbl.setStyleSheet(f"color: #7c7cf0; font-size: {info_sz}px; border: none; background: transparent;")
                tags_lbl.setWordWrap(True)
                inner.addWidget(tags_lbl)

            # Description
            if desc and self._mode == "large":
                desc_lbl = QLabel(desc[:80] + ("…" if len(desc) > 80 else ""))
                desc_lbl.setStyleSheet(f"color: #999; font-size: {info_sz}px; border: none; background: transparent;")
                desc_lbl.setWordWrap(True)
                inner.addWidget(desc_lbl)

        outer.addWidget(container)

    def _load_thumb(self, scryfall_id: str) -> None:
        if scryfall_id:
            pixmap = self.image_loader.request_image(scryfall_id)
            if pixmap:
                self._set_thumb(pixmap)
            else:
                self._thumb_label.setText("Loading…")
                self._pending_id = scryfall_id
                self.image_loader.image_ready.connect(self._on_thumb_ready)
        else:
            self._thumb_label.setText("🃏")
            self._thumb_label.setStyleSheet(self._thumb_label.styleSheet() +
                "font-size: 36px; color: #555;")

    def mouseDoubleClickEvent(self, event) -> None:
        """Double-click opens the deck for editing."""
        self.edit_clicked.emit(self._path)

    def _show_context_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu, QApplication
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background: #2a2a3e; color: #e0e0e0;
                border: 1px solid #555; border-radius: 4px;
                padding: 4px;
            }
            QMenu::item { padding: 6px 20px; }
            QMenu::item:selected { background: #4a4a6a; }
        """)
        edit_action = menu.addAction("📋  Edit Deck")
        export_action = menu.addAction("📤  Export as PlainText")
        menu.addSeparator()
        delete_action = menu.addAction("🗑  Delete Deck")

        chosen = menu.exec(self.mapToGlobal(pos))
        if chosen == edit_action:
            self.edit_clicked.emit(self._path)
        elif chosen == delete_action:
            self.delete_clicked.emit(self._path)
        elif chosen == export_action:
            self._export_plaintext()

    def _export_plaintext(self) -> None:
        """Export the deck as plaintext to clipboard."""
        from PySide6.QtWidgets import QApplication, QMessageBox
        from collections import Counter

        deck_list = self._data.get("deck", [])
        sideboard_list = self._data.get("sideboard", [])

        # Count card names for main deck
        main_counts = Counter()
        for entry in deck_list:
            name = entry.get("card_name", "")
            if name:
                main_counts[name] += 1

        # Count card names for sideboard
        sb_counts = Counter()
        for entry in sideboard_list:
            name = entry.get("card_name", "")
            if name:
                sb_counts[name] += 1

        # Build plaintext
        lines = []
        for name, qty in main_counts.items():
            lines.append(f"{qty} {name}")

        if sb_counts:
            lines.append("")  # blank line separator
            for name, qty in sb_counts.items():
                lines.append(f"{qty} {name}")

        text = "\n".join(lines)
        clipboard = QApplication.clipboard()
        if clipboard:
            clipboard.setText(text)

        deck_name = self._data.get("meta", {}).get("name", Path(self._path).stem)
        QMessageBox.information(
            self, "Exported",
            f"Deck \"{deck_name}\" copied to clipboard!\n\n"
            f"{len(main_counts)} main deck cards, {len(sb_counts)} sideboard cards.",
        )

    def _set_thumb(self, pixmap: QPixmap) -> None:
        w, _, thumb_h, _, _ = self._MODE_SIZES.get(self._mode, self._MODE_SIZES["large"])
        target_w = (w or 260) - 22  # container border + margins
        # Scale to fill the full width; let height follow aspect ratio
        scaled = pixmap.scaledToWidth(
            target_w,
            Qt.TransformationMode.SmoothTransformation,
        )
        # If taller than thumb area, scale to height instead
        if scaled.height() > thumb_h:
            scaled = pixmap.scaledToHeight(
                thumb_h,
                Qt.TransformationMode.SmoothTransformation,
            )
        self._thumb_label.setPixmap(scaled)

    @Slot(str, QPixmap)
    def _on_thumb_ready(self, scryfall_id: str, pixmap: QPixmap) -> None:
        if hasattr(self, "_pending_id") and scryfall_id == self._pending_id:
            self._set_thumb(pixmap)
            try:
                self.image_loader.image_ready.disconnect(self._on_thumb_ready)
            except RuntimeError:
                pass

    @staticmethod
    def _btn_style(bg: str) -> str:
        return f"""
            QPushButton {{
                background: {bg}; color: #ddd; border: none;
                border-radius: 4px; padding: 4px 10px; font-size: 10px;
            }}
            QPushButton:hover {{ background: {bg}dd; }}
        """


class DeckMetaDialog(QDialog):
    """Dialog for editing deck name, tags, description, and thumbnail card."""

    def __init__(
        self,
        parent: QWidget | None = None,
        title: str = "Deck Info",
        meta: dict | None = None,
        card_entries: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(400)
        self.setStyleSheet("""
            QDialog {
                background: #1e1e2e;
            }
            QLabel {
                color: #ccc;
                font-size: 11px;
            }
            QLineEdit, QTextEdit, QComboBox {
                background: #2a2a3e;
                color: #e0e0e0;
                border: 1px solid #555;
                border-radius: 4px;
                padding: 6px;
                font-size: 11px;
            }
            QLineEdit:focus, QTextEdit:focus, QComboBox:focus {
                border-color: #7c7cf0;
            }
            QComboBox::drop-down {
                border: none;
                width: 20px;
            }
            QComboBox QAbstractItemView {
                background: #2a2a3e;
                color: #e0e0e0;
                selection-background-color: #4a4a6a;
                border: 1px solid #555;
            }
        """)

        meta = meta or {}
        self._card_entries = card_entries or []
        layout = QVBoxLayout(self)

        # Name
        layout.addWidget(QLabel("Deck Name:"))
        self._name_input = QLineEdit(meta.get("name", ""))
        self._name_input.setPlaceholderText("My Deck")
        layout.addWidget(self._name_input)

        # Tags
        layout.addWidget(QLabel("Tags (comma-separated):"))
        self._tags_input = QLineEdit(meta.get("tags", ""))
        self._tags_input.setPlaceholderText("aggro, modern, budget")
        layout.addWidget(self._tags_input)

        # Description
        layout.addWidget(QLabel("Description:"))
        self._desc_input = QTextEdit()
        self._desc_input.setPlainText(meta.get("description", ""))
        self._desc_input.setPlaceholderText("Describe your deck strategy...")
        self._desc_input.setMaximumHeight(80)
        layout.addWidget(self._desc_input)

        # Thumbnail card — combo box with cards from the deck
        layout.addWidget(QLabel("Thumbnail Card:"))
        self._thumb_combo = QComboBox()
        self._thumb_combo.addItem("(none)", "")
        current_thumb = meta.get("thumbnail_card", "")
        selected_idx = 0
        for i, entry in enumerate(self._card_entries):
            self._thumb_combo.addItem(entry["card_name"], entry["scryfall_id"])
            if entry["card_name"] == current_thumb:
                selected_idx = i + 1  # +1 because of "(none)"
        self._thumb_combo.setCurrentIndex(selected_idx)

        if not self._card_entries:
            self._thumb_combo.setEnabled(False)
            self._thumb_combo.setToolTip("Add cards to the deck first, then set thumbnail")

        layout.addWidget(self._thumb_combo)

        # Buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.setStyleSheet("""
            QPushButton {
                background: #4a4a8c; color: white; border: none;
                border-radius: 4px; padding: 6px 16px;
            }
            QPushButton:hover { background: #5a5a9c; }
        """)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_meta(self) -> dict:
        idx = self._thumb_combo.currentIndex()
        thumb_name = self._thumb_combo.currentText() if idx > 0 else ""
        thumb_scryfall = self._thumb_combo.currentData() or ""
        return {
            "name": self._name_input.text().strip() or "Untitled Deck",
            "tags": self._tags_input.text().strip(),
            "description": self._desc_input.toPlainText().strip(),
            "thumbnail_card": thumb_name,
            "thumbnail_scryfall_id": thumb_scryfall,
        }
