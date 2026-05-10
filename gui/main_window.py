"""
MainWindow – Top-level PySide6 window for the MTG Tabletop application.

Contains a tabbed interface:
1. Deck Editor – search cards, build a deck
2. Game List  – lobby for multiplayer games

On first launch, if no database exists, prompts to load card data.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QFont, QIcon, QAction
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.card_database import CardDatabaseManager
from gui.deck_editor import DeckEditor
from gui.deck_library import DeckLibrary
from gui.game_list import GameList
from gui.game_table import GameTable
from gui.room_lobby import RoomLobby
from gui.image_loader import ImageLoader

logger = logging.getLogger(__name__)

# Default paths
_DATA_DIR = Path.home() / ".mtg-tabletop"
_DB_PATH = _DATA_DIR / "cards.db"


class MainWindow(QMainWindow):
    """Main application window."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MTG Tabletop – Virtual Tabletop")
        self.setMinimumSize(1100, 700)
        self.resize(1400, 900)

        # ── Initialize data dir ──
        _DATA_DIR.mkdir(parents=True, exist_ok=True)

        # ── Initialize database ──
        self.db = CardDatabaseManager(str(_DB_PATH))
        self.db.initialize_schema()

        # ── Image loader ──
        self.image_loader = ImageLoader()

        # ── Central widget with dark background ──
        self.setStyleSheet("""
            QMainWindow {
                background: #16162a;
            }
            QLabel {
                color: #e0e0e0;
            }
        """)

        # ── Tab widget ──
        self._tabs = QTabWidget()
        self._tabs.setFont(QFont("Segoe UI", 11))
        self._tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid #444;
                background: #1e1e2e;
            }
            QTabBar::tab {
                background: #2a2a3e;
                color: #c0c0c0;
                padding: 5px 5px 5px 5px;
                border: 1px solid #444;
                border-bottom: none;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                margin-right: 2px;
                font-size: 12px;
            }
            QTabBar::tab:selected {
                background: #1e1e2e;
                color: #ffffff;
                border: 2px solid #7c7cf0;
            }
            QTabBar::tab:hover:!selected {
                background: #353550;
            }
            QTabBar::close-button {
                image: url("gui/tab_close.svg");
                subcontrol-position: right center;
                right: 8px;
                width: 16px;
                height: 16px;
                background: transparent;
                margin-right: 10px;
            }
            QTabBar::close-button:hover {
                image: url("gui/tab_close_hover.svg");
            }
        """)

        # ── Deck Library tab ──
        self._deck_library = DeckLibrary(self.db, self.image_loader)
        self._tabs.addTab(self._deck_library, "📚  My Decks")

        # ── Game List tab ──
        self._game_list = GameList()
        self._tabs.addTab(self._game_list, "⚔  Game Lobby")

        # Track permanent tab indices (non-closeable)
        self._permanent_tabs = {0, 1}  # My Decks=0, Game Table=1

        # Enable closeable tabs
        self._tabs.setTabsClosable(True)
        self._tabs.tabCloseRequested.connect(self._on_tab_close)
        # Hide close button on permanent tabs
        for idx in self._permanent_tabs:
            close_btn = self._tabs.tabBar().tabButton(idx, self._tabs.tabBar().ButtonPosition.RightSide)
            if close_btn:
                close_btn.hide()

        self.setCentralWidget(self._tabs)

        # ── Menu bar ──
        self._setup_menu()

        # ── Status bar ──
        card_count = self.db.count_cards()
        version = self.db.get_db_version() or "No data"
        self.statusBar().setStyleSheet("""
            QStatusBar {
                background: #16162a;
                color: #888;
                border-top: 1px solid #333;
            }
        """)
        self.statusBar().showMessage(
            f"Database: {card_count} cards | MTGJSON: {version} | DB: {_DB_PATH}"
        )

        # ── Connect signals ──
        self._deck_library.open_deck.connect(self._on_open_deck)
        self._deck_library.create_deck.connect(self._on_create_deck)
        self._deck_library.import_deck.connect(self._on_import_deck)
        self._game_list.join_game.connect(self._on_join_game)
        self._tabs.currentChanged.connect(self._on_tab_changed)

        # ── Check if DB is empty on startup ──
        if card_count == 0:
            self._show_no_data_hint()

    def _setup_menu(self) -> None:
        menu_bar = self.menuBar()
        menu_bar.setStyleSheet("""
            QMenuBar {
                background: #1a1a2e;
                color: #c0c0c0;
                border-bottom: 1px solid #333;
            }
            QMenuBar::item:selected {
                background: #3a3a5c;
            }
            QMenu {
                background: #2a2a3e;
                color: #e0e0e0;
                border: 1px solid #555;
            }
            QMenu::item:selected {
                background: #4a4a6a;
            }
        """)

        # File menu
        file_menu = menu_bar.addMenu("&File")

        import_action = QAction("Import AllPrintings.json…", self)
        import_action.triggered.connect(self._on_import_json)
        file_menu.addAction(import_action)

        file_menu.addSeparator()

        exit_action = QAction("Exit", self)
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        # Help menu
        help_menu = menu_bar.addMenu("&Help")

        about_action = QAction("About", self)
        about_action.triggered.connect(self._on_about)
        help_menu.addAction(about_action)

        # View menu (for deck library layout)
        view_menu = menu_bar.addMenu("&View")

        from PySide6.QtGui import QActionGroup
        view_group = QActionGroup(self)
        view_group.setExclusive(True)

        large_action = QAction("🖼  Large Tiles", self, checkable=True)
        large_action.setChecked(True)
        large_action.triggered.connect(lambda: self._deck_library.set_view_mode("large"))
        view_group.addAction(large_action)
        view_menu.addAction(large_action)

        small_action = QAction("🔲  Small Tiles", self, checkable=True)
        small_action.triggered.connect(lambda: self._deck_library.set_view_mode("small"))
        view_group.addAction(small_action)
        view_menu.addAction(small_action)

        list_action = QAction("📋  List", self, checkable=True)
        list_action.triggered.connect(lambda: self._deck_library.set_view_mode("list"))
        view_group.addAction(list_action)
        view_menu.addAction(list_action)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(int)
    def _on_tab_changed(self, index: int) -> None:
        """Auto-refresh deck library when switching to My Decks tab."""
        if self._tabs.widget(index) is self._deck_library:
            self._deck_library.refresh()

    @Slot(int)
    def _on_tab_close(self, index: int) -> None:
        """Close a dynamic editor tab."""
        if index in self._permanent_tabs:
            return
        widget = self._tabs.widget(index)
        self._tabs.removeTab(index)
        if widget:
            widget.deleteLater()
        # Recalculate permanent tab indices (they don't change since they're always first)

    @Slot()
    def _on_create_deck(self) -> None:
        """Open a new empty deck editor tab."""
        self._open_deck_editor()

    @Slot(dict)
    def _on_import_deck(self, deck_dict: dict) -> None:
        """Open a new deck editor tab populated with imported cards."""
        self._open_deck_editor(imported_deck=deck_dict)

    @Slot(dict)
    def _on_join_game(self, room_info: dict) -> None:
        """Open a RoomLobby tab for the joined/created game."""
        room_id = room_info.get("room_id", "")
        room_name = room_info.get("room_name", "Game")

        # Check if already open
        for i in range(self._tabs.count()):
            widget = self._tabs.widget(i)
            if isinstance(widget, RoomLobby) and widget._room_id == room_id:
                self._tabs.setCurrentIndex(i)
                return

        lobby = RoomLobby(
            room_id=room_id,
            room_name=room_name,
            username=room_info.get("username", "Player"),
            is_host=room_info.get("is_host", False),
            worker=self._game_list.worker,
        )
        lobby.game_started.connect(lambda state: self._on_game_started(state, lobby))
        lobby.left_room.connect(lambda: self._on_leave_room(lobby))

        idx = self._tabs.addTab(lobby, f"🏠 {room_name}")
        self._tabs.setCurrentIndex(idx)

    def _on_game_started(self, room_state: dict, lobby: RoomLobby) -> None:
        """Replace RoomLobby tab with GameTable when game starts."""
        room_id = room_state.get("room_id", "")
        room_name = room_state.get("room_name", "Game")

        # Find and close the lobby tab
        for i in range(self._tabs.count()):
            if self._tabs.widget(i) is lobby:
                self._tabs.removeTab(i)
                lobby.deleteLater()
                break

        table = GameTable(self.image_loader)
        table._room_id = room_id
        table._room_info = room_state
        table.player_id = lobby._username

        idx = self._tabs.addTab(table, f"⚔ {room_name}")
        self._tabs.setCurrentIndex(idx)

    def _on_leave_room(self, lobby: RoomLobby) -> None:
        """Close the RoomLobby tab when player leaves."""
        for i in range(self._tabs.count()):
            if self._tabs.widget(i) is lobby:
                self._tabs.removeTab(i)
                lobby.deleteLater()
                break


    @Slot(str)
    def _on_open_deck(self, path: str) -> None:
        """Open a deck from the library in a new editor tab."""
        # Check if this deck is already open in a tab
        for i in range(self._tabs.count()):
            widget = self._tabs.widget(i)
            if isinstance(widget, DeckEditor) and getattr(widget, '_current_path', None) == path:
                self._tabs.setCurrentIndex(i)
                return
        self._open_deck_editor(path)

    def _open_deck_editor(self, path: str | None = None, imported_deck: dict | None = None) -> None:
        """Create a new DeckEditor tab, optionally loading a deck or imported dict."""
        editor = DeckEditor(self.db, self.image_loader)

        if path:
            editor.load_deck_from_path(path)
            # Get deck name from meta or filename
            deck_name = editor._deck_meta.get("name", "") or Path(path).stem
            tab_title = f"📋 {deck_name}"
        elif imported_deck:
            editor._deck = imported_deck.get("deck", imported_deck) if isinstance(imported_deck, dict) and "deck" in imported_deck else imported_deck
            if isinstance(imported_deck, dict) and "sideboard" in imported_deck:
                editor._sideboard = imported_deck["sideboard"]
            editor._deck_meta = {"name": "Imported Deck"}
            editor._refresh_deck_table()
            editor._sync_info_panel()
            tab_title = "📋 Imported Deck"
        else:
            tab_title = "📋 New Deck"

        idx = self._tabs.addTab(editor, tab_title)
        self._tabs.setCurrentIndex(idx)

        # When deck is saved, update tab title
        editor.deck_saved.connect(
            lambda name, e=editor: self._on_editor_saved(e, name)
        )

    def _on_editor_saved(self, editor: DeckEditor, name: str) -> None:
        """Update tab title when a deck is saved."""
        idx = self._tabs.indexOf(editor)
        if idx >= 0:
            self._tabs.setTabText(idx, f"📋 {name}")

    @Slot()
    def _on_import_json(self) -> None:
        """Import card data from a local AllPrintings.json file."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import AllPrintings.json",
            "",
            "JSON Files (*.json);;All Files (*)",
        )
        if not path:
            return

        progress = QProgressDialog("Importing cards…", "Cancel", 0, 0, self)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setStyleSheet("""
            QProgressDialog {
                background: #2a2a3e;
                color: #e0e0e0;
            }
        """)
        progress.show()
        QApplication.processEvents()

        try:
            count = self.db.import_from_json(path)
            progress.close()

            version = self.db.get_db_version() or "?"
            self.statusBar().showMessage(
                f"Database: {count} cards | MTGJSON: {version} | DB: {_DB_PATH}"
            )
            QMessageBox.information(
                self,
                "Import Complete",
                f"Successfully imported {count} card printings.\n\n"
                f"MTGJSON version: {version}",
            )
        except Exception as e:
            progress.close()
            QMessageBox.critical(
                self, "Import Error", f"Failed to import cards:\n\n{e}"
            )

    @Slot()
    def _on_about(self) -> None:
        QMessageBox.about(
            self,
            "About MTG Tabletop",
            "<h2>MTG Tabletop</h2>"
            "<p>Open-source Virtual Tabletop for Magic: The Gathering</p>"
            "<p>Inspired by Cockatrice. Logic-less — you manage all actions manually.</p>"
            "<p><b>Tech:</b> Python + PySide6 + SQLite + Scryfall</p>"
            "<hr>"
            "<p>Card data: <a href='https://mtgjson.com'>MTGJSON</a></p>"
            "<p>Card images: <a href='https://scryfall.com'>Scryfall</a></p>",
        )

    def _show_no_data_hint(self) -> None:
        """Show a hint if the database has no cards."""
        msg = QMessageBox(self)
        msg.setWindowTitle("No Card Data")
        msg.setText(
            "The card database is empty.\n\n"
            "To get started:\n"
            "1. Download AllPrintings.json from mtgjson.com/downloads/all-files/\n"
            "2. Go to File → Import AllPrintings.json…\n\n"
            "This will import ~80,000+ card printings into the local database."
        )
        msg.setStyleSheet("QMessageBox { background: #2a2a3e; color: #e0e0e0; }")
        msg.setIcon(QMessageBox.Icon.Information)
        msg.exec()

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def closeEvent(self, event) -> None:
        self.image_loader.shutdown()
        self.db.close()
        super().closeEvent(event)
