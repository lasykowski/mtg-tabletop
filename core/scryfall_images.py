"""
ScryfallImageFetcher – Downloads card images on-the-fly from Scryfall API
and caches them locally on disk.

Scryfall API image URL format:
    https://api.scryfall.com/cards/{scryfallId}?format=image&version={size}

Rate limit: Scryfall requests max ~10 requests/second.
We enforce a 100 ms delay between successive downloads.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Literal

import httpx

logger = logging.getLogger(__name__)

ImageSize = Literal["small", "normal", "large", "png", "art_crop", "border_crop"]

# Default cache directory
_DEFAULT_CACHE_DIR = Path.home() / ".mtg-tabletop" / "cache" / "images"

# Scryfall rate-limit: minimum interval between requests (in seconds)
_MIN_REQUEST_INTERVAL = 0.1  # 100 ms


class ScryfallImageFetcher:
    """Fetches and caches card images from the Scryfall API."""

    def __init__(
        self,
        cache_dir: str | Path | None = None,
        default_size: ImageSize = "normal",
    ) -> None:
        """
        Args:
            cache_dir: Directory to store cached image files.
                       Defaults to ~/.mtg-tabletop/cache/images/
            default_size: Default Scryfall image version. Options:
                          small (146×204), normal (488×680), large (672×936),
                          png (745×1040), art_crop, border_crop.
        """
        self.cache_dir = Path(cache_dir) if cache_dir else _DEFAULT_CACHE_DIR
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.default_size = default_size
        self._last_request_time: float = 0.0
        self._client = httpx.Client(
            timeout=30.0,
            headers={"User-Agent": "MTGTabletop/1.0 (open-source VTT client)"},
        )

    def close(self) -> None:
        """Close the HTTP client."""
        self._client.close()

    def __enter__(self) -> ScryfallImageFetcher:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_image_path(
        self,
        scryfall_id: str,
        size: ImageSize | None = None,
    ) -> Path | None:
        """
        Get the local path to a card image, downloading if not cached.

        Args:
            scryfall_id: The Scryfall UUID of the card printing.
            size: Image size variant. Defaults to self.default_size.

        Returns:
            Path to the cached image file, or None if download failed.
        """
        if not scryfall_id:
            return None

        size = size or self.default_size
        cached = self._cache_path(scryfall_id, size)

        if cached.exists():
            return cached

        return self._download_image(scryfall_id, size, cached)

    def get_image_url(
        self,
        scryfall_id: str,
        size: ImageSize | None = None,
    ) -> str:
        """
        Build the Scryfall image URL without downloading.

        Useful for embedding in a web view or lazy-loading.
        """
        size = size or self.default_size
        return (
            f"https://api.scryfall.com/cards/{scryfall_id}"
            f"?format=image&version={size}"
        )

    def is_cached(self, scryfall_id: str, size: ImageSize | None = None) -> bool:
        """Check if an image is already cached locally."""
        size = size or self.default_size
        return self._cache_path(scryfall_id, size).exists()

    def clear_cache(self) -> int:
        """Delete all cached images. Returns number of files removed."""
        count = 0
        for f in self.cache_dir.iterdir():
            if f.is_file():
                f.unlink()
                count += 1
        logger.info("Cleared %d cached images.", count)
        return count

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _cache_path(self, scryfall_id: str, size: ImageSize) -> Path:
        """Build the filesystem path for a cached image."""
        # Subdirectory per size variant to avoid collisions
        size_dir = self.cache_dir / size
        size_dir.mkdir(parents=True, exist_ok=True)
        extension = "png" if size == "png" else "jpg"
        return size_dir / f"{scryfall_id}.{extension}"

    def _download_image(
        self,
        scryfall_id: str,
        size: ImageSize,
        dest: Path,
    ) -> Path | None:
        """Download an image from Scryfall, respecting rate limits."""
        url = self.get_image_url(scryfall_id, size)

        # Rate-limit enforcement
        self._rate_limit_wait()

        try:
            logger.debug("Downloading image: %s", url)
            response = self._client.get(url, follow_redirects=True)
            response.raise_for_status()

            dest.write_bytes(response.content)
            logger.debug("Cached image: %s", dest)
            return dest

        except httpx.HTTPError as e:
            logger.warning("Failed to download image for %s: %s", scryfall_id, e)
            return None

    def _rate_limit_wait(self) -> None:
        """Enforce minimum interval between Scryfall API requests."""
        now = time.monotonic()
        elapsed = now - self._last_request_time
        if elapsed < _MIN_REQUEST_INTERVAL:
            time.sleep(_MIN_REQUEST_INTERVAL - elapsed)
        self._last_request_time = time.monotonic()
