"""
MtgjsonUpdater – Checks for updates to the MTGJSON data and downloads
the latest AllPrintings.json when a new version is available.

Flow:
1. Fetch https://mtgjson.com/api/v5/Meta.json to get the current version.
2. Compare with version stored in our local SQLite meta table.
3. If newer, download AllPrintings.json.zip, extract, and re-import.
"""

from __future__ import annotations

import io
import json
import logging
import os
import tempfile
import zipfile
from pathlib import Path

import httpx

from core.card_database import CardDatabaseManager

logger = logging.getLogger(__name__)

MTGJSON_META_URL = "https://mtgjson.com/api/v5/Meta.json"
MTGJSON_ALLPRINTINGS_ZIP_URL = "https://mtgjson.com/api/v5/AllPrintings.json.zip"

# Default data directory
_DEFAULT_DATA_DIR = Path.home() / ".mtg-tabletop" / "data"


class MtgjsonUpdater:
    """Manages downloading and updating the MTGJSON card data."""

    def __init__(
        self,
        db_manager: CardDatabaseManager,
        data_dir: str | Path | None = None,
    ) -> None:
        """
        Args:
            db_manager: The card database manager instance.
            data_dir: Directory to store downloaded JSON files.
        """
        self.db = db_manager
        self.data_dir = Path(data_dir) if data_dir else _DEFAULT_DATA_DIR
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._client = httpx.Client(
            timeout=300.0,  # large file download can be slow
            headers={"User-Agent": "MTGTabletop/1.0 (open-source VTT client)"},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> MtgjsonUpdater:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def check_for_updates(self) -> tuple[bool, str | None, str | None]:
        """
        Check if a new MTGJSON version is available.

        Returns:
            Tuple of (needs_update, remote_version, local_version).
        """
        local_version = self.db.get_db_version()
        remote_version = self._fetch_remote_version()

        if remote_version is None:
            logger.warning("Could not fetch MTGJSON remote version.")
            return False, None, local_version

        needs_update = local_version != remote_version
        logger.info(
            "Version check: local=%s, remote=%s, needs_update=%s",
            local_version,
            remote_version,
            needs_update,
        )
        return needs_update, remote_version, local_version

    def update(self, *, force: bool = False) -> bool:
        """
        Download and import the latest AllPrintings.json if an update exists.

        Args:
            force: If True, re-download even if the version matches.

        Returns:
            True if an update was performed, False otherwise.
        """
        needs_update, remote_version, local_version = self.check_for_updates()

        if not needs_update and not force:
            logger.info("Database is already up to date (v%s).", local_version)
            return False

        logger.info("Updating MTGJSON data to v%s …", remote_version or "unknown")

        json_path = self._download_allprintings()
        if json_path is None:
            return False

        try:
            count = self.db.import_from_json(str(json_path))
            logger.info("Successfully imported %d card printings.", count)
            return True
        except Exception:
            logger.exception("Failed to import AllPrintings.json.")
            return False

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _fetch_remote_version(self) -> str | None:
        """Fetch the latest MTGJSON version from the Meta API."""
        try:
            response = self._client.get(MTGJSON_META_URL)
            response.raise_for_status()
            meta = response.json()
            return meta.get("data", {}).get("version") or meta.get("meta", {}).get(
                "version"
            )
        except httpx.HTTPError as e:
            logger.warning("Failed to fetch MTGJSON meta: %s", e)
            return None

    def _download_allprintings(self) -> Path | None:
        """
        Download AllPrintings.json.zip and extract to the data directory.

        Returns:
            Path to the extracted AllPrintings.json, or None on failure.
        """
        try:
            logger.info("Downloading AllPrintings.json.zip (~80 MB) …")
            response = self._client.get(
                MTGJSON_ALLPRINTINGS_ZIP_URL, follow_redirects=True
            )
            response.raise_for_status()

            # Extract the zip in memory
            zip_buffer = io.BytesIO(response.content)
            with zipfile.ZipFile(zip_buffer) as zf:
                # Find the JSON file inside the zip
                json_names = [
                    n for n in zf.namelist() if n.lower().endswith(".json")
                ]
                if not json_names:
                    logger.error("No JSON file found in the downloaded zip.")
                    return None

                json_filename = json_names[0]
                target_path = self.data_dir / "AllPrintings.json"

                logger.info("Extracting %s …", json_filename)
                with zf.open(json_filename) as src, open(target_path, "wb") as dst:
                    # Stream in chunks to avoid memory issues
                    while True:
                        chunk = src.read(1024 * 1024)  # 1 MB chunks
                        if not chunk:
                            break
                        dst.write(chunk)

            logger.info("AllPrintings.json saved to %s", target_path)
            return target_path

        except httpx.HTTPError as e:
            logger.error("Failed to download AllPrintings.json.zip: %s", e)
            return None
        except zipfile.BadZipFile:
            logger.error("Downloaded file is not a valid zip archive.")
            return None
