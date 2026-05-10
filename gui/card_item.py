"""
CardItem – QGraphicsItem representing a single card on the game table.

Supports:
- Card image display (from Scryfall) with fallback
- Tap/untap (90° rotation)
- Face-down/face-up toggle
- Counter badges
- Drag and drop
- Right-click context menu
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPen,
    QPixmap,
    QTransform,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsSceneMouseEvent,
    QMenu,
    QStyleOptionGraphicsItem,
    QWidget,
)

from game.game_state import CardInstance

# Standard MTG card proportions (approximate)
CARD_WIDTH = 130
CARD_HEIGHT = 182


class CardItem(QGraphicsItem):
    """
    Visual representation of a CardInstance on the game table.
    """

    def __init__(
        self,
        card_instance: CardInstance,
        parent: QGraphicsItem | None = None,
    ) -> None:
        super().__init__(parent)
        self.card = card_instance
        self._pixmap: QPixmap | None = None
        self._tapped = card_instance.is_tapped
        self._face_down = card_instance.is_face_down

        # Interaction flags
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setAcceptHoverEvents(True)
        self.setAcceptDrops(True)
        self.setZValue(1)

        # Hover callback – set by parent (GameTable) to show preview
        self.on_hover_callback = None  # callable(CardInstance) | None
        # Zone move callback – set by parent (GameTable) to move card between zones
        self.on_zone_move_callback = None  # callable(str, str) | None  -> (instance_id, zone_name)

        # Tooltip
        self._update_tooltip()

    # ------------------------------------------------------------------
    # Geometry
    # ------------------------------------------------------------------

    def boundingRect(self) -> QRectF:
        return QRectF(0, 0, CARD_WIDTH, CARD_HEIGHT)

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        rect = self.boundingRect()

        if self._face_down:
            self._paint_face_down(painter, rect)
        elif self._pixmap and not self._pixmap.isNull():
            self._paint_image(painter, rect)
        else:
            self._paint_fallback(painter, rect)

        # Counter badges
        self._paint_counters(painter, rect)

        # Selection highlight
        if self.isSelected():
            painter.setPen(QPen(QColor(255, 215, 0), 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 8, 8)

    def _paint_image(self, painter: QPainter, rect: QRectF) -> None:
        """Paint the card with its Scryfall image."""
        scaled = self._pixmap.scaled(
            int(rect.width()),
            int(rect.height()),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = rect.x() + (rect.width() - scaled.width()) / 2
        y = rect.y() + (rect.height() - scaled.height()) / 2
        painter.drawPixmap(int(x), int(y), scaled)

        # Rounded corners clip
        painter.setPen(QPen(QColor(40, 40, 40), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 8, 8)

    def _paint_fallback(self, painter: QPainter, rect: QRectF) -> None:
        """Paint a text-based card when no image is available."""
        # Background
        gradient_top = QColor(50, 50, 70)
        gradient_bottom = QColor(30, 30, 45)
        painter.setBrush(QBrush(gradient_top))
        painter.setPen(QPen(QColor(100, 100, 130), 1.5))
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 8, 8)

        # Name
        name_font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        painter.setFont(name_font)
        painter.setPen(QColor(240, 240, 240))

        name_rect = rect.adjusted(6, 6, -6, -rect.height() + 30)
        painter.drawText(
            name_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            self.card.card_name,
        )

        # Mana cost placeholder
        info_font = QFont("Segoe UI", 7)
        painter.setFont(info_font)
        painter.setPen(QColor(180, 180, 200))

        # Type line
        type_rect = rect.adjusted(6, 35, -6, -rect.height() + 52)
        painter.drawText(
            type_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            "—",
        )

        # P/T at bottom
        if self.card.card_uuid != "token":
            pt_font = QFont("Segoe UI", 8, QFont.Weight.Bold)
            painter.setFont(pt_font)
            painter.setPen(QColor(220, 220, 220))
            pt_rect = rect.adjusted(6, 0, -6, -6)
            painter.drawText(
                pt_rect,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                self.card.card_name[:20],
            )

    def _paint_face_down(self, painter: QPainter, rect: QRectF) -> None:
        """Paint a face-down card (purple back pattern)."""
        painter.setBrush(QBrush(QColor(60, 30, 90)))
        painter.setPen(QPen(QColor(100, 60, 140), 2))
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 8, 8)

        # Diamond pattern
        painter.setPen(QPen(QColor(80, 50, 120), 1))
        center = rect.center()
        size = 20
        painter.drawLine(
            QPointF(center.x(), center.y() - size),
            QPointF(center.x() + size, center.y()),
        )
        painter.drawLine(
            QPointF(center.x() + size, center.y()),
            QPointF(center.x(), center.y() + size),
        )
        painter.drawLine(
            QPointF(center.x(), center.y() + size),
            QPointF(center.x() - size, center.y()),
        )
        painter.drawLine(
            QPointF(center.x() - size, center.y()),
            QPointF(center.x(), center.y() - size),
        )

        # "MTG" text
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        painter.setPen(QColor(120, 80, 180))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "MTG")

    def _paint_counters(self, painter: QPainter, rect: QRectF) -> None:
        """Paint counter badges on the card."""
        if not self.card.counters:
            return

        badge_font = QFont("Segoe UI", 7, QFont.Weight.Bold)
        painter.setFont(badge_font)

        x_offset = 4
        y_offset = rect.height() - 22

        colors = {
            "+1/+1": QColor(0, 180, 0),
            "-1/-1": QColor(180, 0, 0),
            "loyalty": QColor(80, 80, 220),
        }
        default_color = QColor(200, 160, 0)

        for counter_name, count in self.card.counters.items():
            color = colors.get(counter_name, default_color)
            badge_rect = QRectF(x_offset, y_offset, 40, 16)

            painter.setBrush(QBrush(color))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(badge_rect, 4, 4)

            painter.setPen(QColor(255, 255, 255))
            label = f"{counter_name}: {count}"
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, label[:8])

            x_offset += 44
            if x_offset + 40 > rect.width():
                x_offset = 4
                y_offset -= 20

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def set_pixmap(self, pixmap: QPixmap) -> None:
        """Set the card image."""
        self._pixmap = pixmap
        self.update()

    def set_tapped(self, tapped: bool) -> None:
        """Toggle tap state (rotates card 90°)."""
        self._tapped = tapped
        self.card.is_tapped = tapped
        self.setRotation(90.0 if tapped else 0.0)
        self._update_tooltip()

    def toggle_tap(self) -> None:
        """Toggle between tapped and untapped."""
        self.set_tapped(not self._tapped)

    def set_face_down(self, face_down: bool) -> None:
        """Toggle face-down state."""
        self._face_down = face_down
        self.card.is_face_down = face_down
        self.update()
        self._update_tooltip()

    def toggle_face(self) -> None:
        """Toggle face-down / face-up."""
        self.set_face_down(not self._face_down)

    def _update_tooltip(self) -> None:
        """Update the tooltip text."""
        parts = [self.card.card_name]
        if self._tapped:
            parts.append("(Tapped)")
        if self._face_down:
            parts.append("(Face Down)")
        if self.card.counters:
            for name, count in self.card.counters.items():
                parts.append(f"{name}: {count}")
        self.setToolTip("\n".join(parts))

    # ------------------------------------------------------------------
    # Context menu
    # ------------------------------------------------------------------

    def contextMenuEvent(self, event) -> None:
        """Right-click context menu for card actions."""
        menu = QMenu()
        menu.setStyleSheet("""
            QMenu {
                background-color: #2b2b3d;
                color: #e0e0e0;
                border: 1px solid #555;
                padding: 4px;
            }
            QMenu::item:selected {
                background-color: #4a4a6a;
            }
        """)

        # Tap/Untap
        tap_text = "Untap" if self._tapped else "Tap"
        tap_action = menu.addAction(tap_text)

        # Face down/up
        face_text = "Turn Face Up" if self._face_down else "Turn Face Down"
        face_action = menu.addAction(face_text)

        menu.addSeparator()

        # Zone moves
        zone_menu = menu.addMenu("Move to…")
        to_hand = zone_menu.addAction("Hand")
        to_grave = zone_menu.addAction("Graveyard")
        to_exile = zone_menu.addAction("Exile")
        to_library_top = zone_menu.addAction("Library (Top)")
        to_library_bottom = zone_menu.addAction("Library (Bottom)")
        to_command = zone_menu.addAction("Command Zone")

        menu.addSeparator()

        # Counters
        counter_menu = menu.addMenu("Counters")
        add_plus = counter_menu.addAction("Add +1/+1")
        remove_plus = counter_menu.addAction("Remove +1/+1")
        counter_menu.addSeparator()
        add_loyalty = counter_menu.addAction("Add Loyalty")
        remove_loyalty = counter_menu.addAction("Remove Loyalty")

        # Execute
        chosen = menu.exec(event.screenPos())

        if chosen == tap_action:
            self.toggle_tap()
        elif chosen == face_action:
            self.toggle_face()
        elif chosen == add_plus:
            self._modify_counter("+1/+1", 1)
        elif chosen == remove_plus:
            self._modify_counter("+1/+1", -1)
        elif chosen == add_loyalty:
            self._modify_counter("loyalty", 1)
        elif chosen == remove_loyalty:
            self._modify_counter("loyalty", -1)
        # Zone moves – delegate to parent GameTable via callback
        elif self.on_zone_move_callback:
            zone_map = {
                to_hand: "Hand",
                to_grave: "Graveyard",
                to_exile: "Exile",
                to_library_top: "Library",
                to_library_bottom: "Library_Bottom",
                to_command: "Command",
            }
            target = zone_map.get(chosen)
            if target:
                self.on_zone_move_callback(self.card.instance_id, target)

    def _modify_counter(self, name: str, delta: int) -> None:
        """Add or remove a counter."""
        current = self.card.counters.get(name, 0)
        new_val = max(0, current + delta)
        if new_val == 0:
            self.card.counters.pop(name, None)
        else:
            self.card.counters[name] = new_val
        self.update()
        self._update_tooltip()

    # ------------------------------------------------------------------
    # Double-click = tap
    # ------------------------------------------------------------------

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_tap()
        super().mouseDoubleClickEvent(event)

    def hoverEnterEvent(self, event) -> None:
        """Notify parent to show enlarged preview on hover."""
        if self.on_hover_callback:
            self.on_hover_callback(self.card)
        super().hoverEnterEvent(event)
