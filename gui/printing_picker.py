"""
PrintingPickerDialog – A dialog for selecting a specific card printing (art/set).

Shows a list of all available printings on the left with set code and rarity,
and a large card image preview on the right that updates on selection.
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QFont, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from gui.image_loader import ImageLoader

logger = logging.getLogger(__name__)


class PrintingPickerDialog(QDialog):
    """Dialog for picking a card printing from all available sets."""

    def __init__(
        self,
        card_name: str,
        printings: list[dict[str, Any]],
        current_uuid: str | None,
        image_loader: ImageLoader,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Select Printing — {card_name}")
        self.setMinimumSize(650, 450)
        self.resize(750, 500)
        self.setStyleSheet("""
            QDialog {
                background: #1e1e2e;
                color: #e0e0e0;
            }
        """)

        self._printings = printings
        self._current_uuid = current_uuid
        self._image_loader = image_loader
        self._selected_printing: dict[str, Any] | None = None
        self._preview_scryfall_id: str | None = None

        self._setup_ui(card_name)
        self._connect_signals()

        # Select the current printing if available
        for i, p in enumerate(self._printings):
            if p["uuid"] == current_uuid:
                self._list.setCurrentRow(i)
                break

    def _setup_ui(self, card_name: str) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        # Title
        title = QLabel(f"🎨  {card_name}")
        title.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        title.setStyleSheet("color: #e0e0e0; padding: 4px;")
        layout.addWidget(title)

        # Main content: list + preview
        content = QHBoxLayout()
        content.setSpacing(12)

        # Left: printing list
        left = QVBoxLayout()
        left.setSpacing(4)

        list_label = QLabel(f"{len(self._printings)} printings available:")
        list_label.setFont(QFont("Segoe UI", 10))
        list_label.setStyleSheet("color: #aaa;")
        left.addWidget(list_label)

        self._list = QListWidget()
        self._list.setFont(QFont("Segoe UI", 10))
        self._list.setStyleSheet("""
            QListWidget {
                background: #16162a;
                color: #e0e0e0;
                border: 1px solid #444;
                border-radius: 6px;
            }
            QListWidget::item {
                padding: 6px 10px;
                border-bottom: 1px solid #333;
            }
            QListWidget::item:selected {
                background: #4a4a6a;
            }
            QListWidget::item:hover {
                background: rgba(80, 80, 120, 60);
            }
        """)

        for p in self._printings:
            set_code = p.get("set_code", "?").upper()
            set_name = p.get("set_name", set_code)
            rarity = p.get("rarity", "?").capitalize()
            marker = "  ✓ current" if p["uuid"] == self._current_uuid else ""
            text = f"{set_code}  —  {set_name}  ({rarity}){marker}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, p["uuid"])
            self._list.addItem(item)

        left.addWidget(self._list, 1)
        content.addLayout(left, 1)

        # Right: image preview
        right = QVBoxLayout()
        right.setSpacing(6)

        self._preview = QLabel()
        self._preview.setMinimumSize(280, 390)
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setStyleSheet("""
            QLabel {
                background: #12122a;
                border: 2px solid #444;
                border-radius: 10px;
            }
        """)
        self._preview.setText("Select a printing\nto preview")
        self._preview.setFont(QFont("Segoe UI", 10))
        right.addWidget(self._preview, 1)

        self._set_info = QLabel()
        self._set_info.setFont(QFont("Segoe UI", 9))
        self._set_info.setStyleSheet("color: #aaa;")
        self._set_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._set_info.setWordWrap(True)
        right.addWidget(self._set_info)

        content.addLayout(right, 0)
        layout.addLayout(content, 1)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setStyleSheet("""
            QPushButton {
                background: #3a3a5c; color: #e0e0e0;
                border: 1px solid #555; border-radius: 6px;
                padding: 8px 20px; font-size: 11px;
            }
            QPushButton:hover { background: #4a4a6c; }
        """)
        btn_row.addWidget(self._cancel_btn)

        self._select_btn = QPushButton("✓  Select This Printing")
        self._select_btn.setStyleSheet("""
            QPushButton {
                background: #2d8f4e; color: white;
                border: none; border-radius: 6px;
                padding: 8px 24px; font-weight: bold; font-size: 12px;
            }
            QPushButton:hover { background: #37a05c; }
            QPushButton:disabled { background: #333; color: #666; }
        """)
        self._select_btn.setEnabled(False)
        btn_row.addWidget(self._select_btn)

        layout.addLayout(btn_row)

    def _connect_signals(self) -> None:
        self._list.currentRowChanged.connect(self._on_row_changed)
        self._cancel_btn.clicked.connect(self.reject)
        self._select_btn.clicked.connect(self._on_select)
        self._image_loader.image_ready.connect(self._on_image_ready)

    @Slot(int)
    def _on_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._printings):
            self._selected_printing = None
            self._select_btn.setEnabled(False)
            return

        p = self._printings[row]
        self._selected_printing = p
        self._select_btn.setEnabled(True)

        # Update info
        set_code = p.get("set_code", "?").upper()
        set_name = p.get("set_name", set_code)
        rarity = p.get("rarity", "?").capitalize()
        artist = p.get("artist", "Unknown")
        self._set_info.setText(f"{set_name} ({set_code}) • {rarity}\nArtist: {artist}")

        # Load image
        scryfall_id = p.get("scryfall_id")
        if scryfall_id:
            self._preview_scryfall_id = scryfall_id
            pixmap = self._image_loader.request_image(scryfall_id)
            if pixmap:
                self._show_preview(pixmap)
            else:
                self._preview.setText("Loading…")
        else:
            self._preview.setText("No image")

    @Slot(str, QPixmap)
    def _on_image_ready(self, scryfall_id: str, pixmap: QPixmap) -> None:
        if scryfall_id == self._preview_scryfall_id:
            self._show_preview(pixmap)

    def _show_preview(self, pixmap: QPixmap) -> None:
        scaled = pixmap.scaled(
            self._preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._preview.setPixmap(scaled)

    @Slot()
    def _on_select(self) -> None:
        if self._selected_printing:
            self.accept()

    def get_selected(self) -> dict[str, Any] | None:
        """Return the selected printing data, or None if cancelled."""
        if self.result() == QDialog.DialogCode.Accepted:
            return self._selected_printing
        return None
