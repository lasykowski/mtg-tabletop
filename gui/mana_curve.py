"""
ManaCurveWidget – Deck statistics panel with mana curve and color distribution.

Top section: Bar chart of mana value distribution (0–7+) with average CMC.
Bottom section: Color distribution with MTG mana symbol icons, counts, and percentages.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QLinearGradient, QBrush
from PySide6.QtWidgets import QWidget

# MTG color styling (background, text, border)
_MANA_COLORS = {
    "W": {"bg": QColor("#F9FAF4"), "fg": QColor("#333"), "name": "White"},
    "U": {"bg": QColor("#0E68AB"), "fg": QColor("#FFF"), "name": "Blue"},
    "B": {"bg": QColor("#150B00"), "fg": QColor("#CCC"), "name": "Black"},
    "R": {"bg": QColor("#D3202A"), "fg": QColor("#FFF"), "name": "Red"},
    "G": {"bg": QColor("#00733E"), "fg": QColor("#FFF"), "name": "Green"},
    "C": {"bg": QColor("#CAC5C0"), "fg": QColor("#333"), "name": "Colorless"},
}

_BAR_COLOR = QColor("#5a7adc")
_BAR_HIGHLIGHT = QColor("#7a9afc")


class ManaCurveWidget(QWidget):
    """Custom-painted mana curve + color distribution panel."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(140)
        self._mv_data: dict[int, int] = {}          # mana_value → count
        self._color_data: dict[str, int] = {}        # color → count
        self._avg_cmc: float = 0.0
        self._total_nonland: int = 0
        self._total_cards: int = 0

    def update_data(self, deck: dict[str, dict[str, Any]]) -> None:
        """Recalculate stats from deck data."""
        self._mv_data.clear()
        self._color_data.clear()
        total_cmc = 0.0
        self._total_nonland = 0
        self._total_cards = sum(e["qty"] for e in deck.values())

        for entry in deck.values():
            card = entry["data"]
            qty = entry["qty"]
            type_line = card.get("type_line", "").lower()

            # Color distribution (ALL cards including land)
            colors = card.get("colors", []) or card.get("color_identity", [])
            if not colors:
                self._color_data["C"] = self._color_data.get("C", 0) + qty
            else:
                for c in colors:
                    self._color_data[c] = self._color_data.get(c, 0) + qty

            # Skip lands from mana curve
            if "land" in type_line:
                continue

            self._total_nonland += qty
            mv = int(card.get("cmc", card.get("mana_value", 0)) or 0)
            if mv > 7:
                mv = 7
            total_cmc += mv * qty
            self._mv_data[mv] = self._mv_data.get(mv, 0) + qty

        self._avg_cmc = total_cmc / self._total_nonland if self._total_nonland > 0 else 0.0
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()
        painter.fillRect(0, 0, w, h, QColor("#1a1a2e"))

        # Split vertically: top = mana curve, bottom = color distribution
        curve_h = int(h * 0.6)
        color_h = h - curve_h

        self._draw_mana_curve(painter, 0, 0, w, curve_h)
        self._draw_color_distribution(painter, 0, curve_h, w, color_h)

        painter.end()

    def _draw_mana_curve(self, p: QPainter, x0: int, y0: int, w: int, h: int) -> None:
        """Draw the mana value bar chart with average CMC."""
        margin_left = 25
        margin_right = 10
        margin_top = 20
        margin_bottom = 22
        chart_w = w - margin_left - margin_right
        chart_h = h - margin_top - margin_bottom

        # Title + average CMC
        p.setPen(QPen(QColor("#e0e0e0"), 1))
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        p.drawText(x0 + 4, y0 + 2, w - 8, 16,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "Mana Curve")

        # Average CMC badge
        avg_text = f"Avg: {self._avg_cmc:.2f}"
        p.setFont(QFont("Segoe UI", 8))
        p.setPen(QPen(QColor("#aaa"), 1))
        p.drawText(x0 + 4, y0 + 2, w - 8, 16,
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   avg_text)

        if chart_w < 20 or chart_h < 20:
            return

        max_count = max(self._mv_data.values(), default=1) or 1
        num_bars = 8
        bar_gap = max(3, chart_w // 50)
        bar_w = max(8, (chart_w - bar_gap * (num_bars + 1)) // num_bars)

        # Grid lines
        p.setPen(QPen(QColor("#2a2a44"), 1))
        for i in range(1, 4):
            gy = y0 + margin_top + chart_h - int((i / 3) * chart_h)
            p.drawLine(x0 + margin_left, gy, x0 + w - margin_right, gy)

        # Bars
        for mv in range(num_bars):
            bx = x0 + margin_left + bar_gap + mv * (bar_w + bar_gap)
            count = self._mv_data.get(mv, 0)

            if count > 0:
                bar_h = int((count / max_count) * chart_h)
                by = y0 + margin_top + chart_h - bar_h

                # Gradient bar
                grad = QLinearGradient(bx, by, bx, by + bar_h)
                grad.setColorAt(0.0, _BAR_HIGHLIGHT)
                grad.setColorAt(1.0, _BAR_COLOR)
                p.setBrush(QBrush(grad))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(QRectF(bx, by, bar_w, bar_h), 3, 3)

                # Count label above bar
                p.setPen(QPen(QColor("#e0e0e0"), 1))
                p.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                p.drawText(int(bx), int(by - 12), bar_w, 12,
                           Qt.AlignmentFlag.AlignCenter, str(count))

            # X-axis label
            p.setPen(QPen(QColor("#999"), 1))
            p.setFont(QFont("Segoe UI", 7))
            label = f"{mv}+" if mv == 7 else str(mv)
            p.drawText(int(bx), y0 + margin_top + chart_h + 3,
                       bar_w, 16, Qt.AlignmentFlag.AlignCenter, label)

    def _draw_color_distribution(self, p: QPainter, x0: int, y0: int, w: int, h: int) -> None:
        """Draw color distribution with mana symbols, counts and percentages."""
        # Separator line
        p.setPen(QPen(QColor("#333"), 1))
        p.drawLine(x0 + 8, y0, x0 + w - 8, y0)

        # Title
        p.setPen(QPen(QColor("#e0e0e0"), 1))
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        p.drawText(x0 + 4, y0 + 4, w - 8, 14,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "Color Distribution")

        if not self._color_data:
            p.setFont(QFont("Segoe UI", 8))
            p.setPen(QPen(QColor("#666"), 1))
            p.drawText(x0, y0 + 20, w, h - 20,
                       Qt.AlignmentFlag.AlignCenter, "No cards in deck")
            return

        # Calculate total for percentages
        color_total = sum(self._color_data.values())
        if color_total == 0:
            return

        # Layout: show each color as a row with mana symbol + bar + count + %
        color_order = ["W", "U", "B", "R", "G", "C"]
        active_colors = [(c, self._color_data.get(c, 0)) for c in color_order if self._color_data.get(c, 0) > 0]

        if not active_colors:
            return

        start_y = y0 + 22
        available_h = h - 26
        row_h = min(22, max(14, available_h // max(len(active_colors), 1)))
        symbol_size = min(18, row_h - 2)

        for i, (color_key, count) in enumerate(active_colors):
            ry = start_y + i * row_h
            if ry + row_h > y0 + h:
                break

            color_info = _MANA_COLORS.get(color_key, _MANA_COLORS["C"])
            pct = (count / color_total * 100) if color_total > 0 else 0

            # Draw mana symbol circle
            sx = x0 + 8
            sy = ry + (row_h - symbol_size) // 2
            self._draw_mana_symbol(p, sx, sy, symbol_size, color_key, color_info)

            # Color name + count
            p.setPen(QPen(QColor("#e0e0e0"), 1))
            p.setFont(QFont("Segoe UI", 8))
            text_x = sx + symbol_size + 6
            p.drawText(text_x, ry, 100, row_h,
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       f"{color_info['name']}")

            # Percentage bar
            bar_x = text_x + 65
            bar_max_w = w - bar_x - 55
            if bar_max_w > 10:
                bar_h = max(6, row_h - 10)
                bar_y = ry + (row_h - bar_h) // 2
                # Background
                p.setBrush(QColor("#252538"))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(QRectF(bar_x, bar_y, bar_max_w, bar_h), 3, 3)
                # Fill
                fill_w = max(0, (pct / 100.0) * bar_max_w)
                if fill_w > 0:
                    p.setBrush(color_info["bg"])
                    p.drawRoundedRect(QRectF(bar_x, bar_y, fill_w, bar_h), 3, 3)

            # Count + percentage text
            p.setPen(QPen(QColor("#ccc"), 1))
            p.setFont(QFont("Segoe UI", 7))
            stat_text = f"{count}  ({pct:.0f}%)"
            p.drawText(x0 + w - 55, ry, 50, row_h,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       stat_text)

    @staticmethod
    def _draw_mana_symbol(p: QPainter, x: int, y: int, size: int,
                          letter: str, color_info: dict) -> None:
        """Draw a single MTG mana symbol (circle with letter)."""
        # Outer ring
        p.setPen(QPen(QColor("#333"), 1))
        p.setBrush(color_info["bg"])
        p.drawEllipse(x, y, size, size)

        # Inner gradient for 3D effect
        center_x = x + size / 2
        center_y = y + size / 2
        grad = QLinearGradient(x, y, x + size, y + size)
        bg = color_info["bg"]
        grad.setColorAt(0.0, bg.lighter(130))
        grad.setColorAt(1.0, bg.darker(120))
        p.setBrush(QBrush(grad))
        p.setPen(QPen(QColor(0, 0, 0, 60), 1))
        p.drawEllipse(x, y, size, size)

        # Letter
        p.setPen(QPen(color_info["fg"], 1))
        font_size = max(7, size // 2)
        p.setFont(QFont("Segoe UI", font_size, QFont.Weight.Bold))
        p.drawText(x, y, size, size, Qt.AlignmentFlag.AlignCenter, letter)
