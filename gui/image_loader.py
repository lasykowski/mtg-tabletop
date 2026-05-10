"""
ImageLoader – Threaded image loader for Scryfall card images.

Uses QThread workers to download images without blocking the GUI.
Maintains an in-memory LRU cache of QPixmap objects.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from PySide6.QtGui import QPixmap

from core.scryfall_images import ScryfallImageFetcher

logger = logging.getLogger(__name__)


class ImageLoadedSignals(QObject):
    """Signals for the image loader worker."""

    finished = Signal(str, QPixmap)  # (scryfall_id, pixmap)
    error = Signal(str, str)  # (scryfall_id, error_message)


class ImageLoadWorker(QRunnable):
    """Background worker that downloads a single card image."""

    def __init__(self, fetcher: ScryfallImageFetcher, scryfall_id: str) -> None:
        super().__init__()
        self.fetcher = fetcher
        self.scryfall_id = scryfall_id
        self.signals = ImageLoadedSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:
        try:
            path = self.fetcher.get_image_path(self.scryfall_id)
            if path and path.exists():
                pixmap = QPixmap(str(path))
                if not pixmap.isNull():
                    self.signals.finished.emit(self.scryfall_id, pixmap)
                    return

            self.signals.error.emit(self.scryfall_id, "Failed to load image")
        except Exception as e:
            self.signals.error.emit(self.scryfall_id, str(e))


class ImageLoader(QObject):
    """
    Manages async image loading with an in-memory QPixmap cache.

    Usage:
        loader = ImageLoader()
        loader.image_ready.connect(on_image_loaded)
        loader.request_image(scryfall_id)
    """

    image_ready = Signal(str, QPixmap)  # (scryfall_id, pixmap)

    # Cache size: max number of QPixmaps kept in memory
    MAX_CACHE_SIZE = 500

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._fetcher = ScryfallImageFetcher()
        self._cache: OrderedDict[str, QPixmap] = OrderedDict()
        self._pending: set[str] = set()
        self._thread_pool = QThreadPool.globalInstance()
        self._thread_pool.setMaxThreadCount(4)

    def request_image(self, scryfall_id: str) -> QPixmap | None:
        """
        Request a card image by Scryfall ID.

        Returns the QPixmap immediately if cached,
        otherwise queues a background download and returns None.
        The image_ready signal will fire when the download completes.
        """
        if not scryfall_id:
            return None

        # Check cache
        if scryfall_id in self._cache:
            self._cache.move_to_end(scryfall_id)
            return self._cache[scryfall_id]

        # Already downloading?
        if scryfall_id in self._pending:
            return None

        # Queue download
        self._pending.add(scryfall_id)
        worker = ImageLoadWorker(self._fetcher, scryfall_id)
        worker.signals.finished.connect(self._on_image_loaded)
        worker.signals.error.connect(self._on_image_error)
        self._thread_pool.start(worker)
        return None

    @Slot(str, QPixmap)
    def _on_image_loaded(self, scryfall_id: str, pixmap: QPixmap) -> None:
        self._pending.discard(scryfall_id)

        # Add to LRU cache
        self._cache[scryfall_id] = pixmap
        self._cache.move_to_end(scryfall_id)

        # Evict old entries
        while len(self._cache) > self.MAX_CACHE_SIZE:
            self._cache.popitem(last=False)

        self.image_ready.emit(scryfall_id, pixmap)

    @Slot(str, str)
    def _on_image_error(self, scryfall_id: str, error: str) -> None:
        self._pending.discard(scryfall_id)
        logger.warning("Image load error for %s: %s", scryfall_id, error)

    def get_cached(self, scryfall_id: str) -> QPixmap | None:
        """Get a pixmap from cache without triggering a download."""
        return self._cache.get(scryfall_id)

    def shutdown(self) -> None:
        """Clean up resources."""
        self._thread_pool.waitForDone(3000)
        self._fetcher.close()
