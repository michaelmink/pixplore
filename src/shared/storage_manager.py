from deltalake import DeltaTable
import pyarrow as pa
import os
import hashlib
import json
from datetime import datetime, timezone
import gcsfs

import logging

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - \033[1;34m[StorageManager]\033[0m %(message)s",
)


DELTA_TABLE_URI = os.getenv("DELTA_TABLE_URI", "gs://pixplore-bucket/tables/images")
GCS_PROJECT = os.getenv("GCS_PROJECT", "pixplore-503406")
THUMBNAIL_GCS_PREFIX = os.getenv(
    "THUMBNAIL_GCS_PREFIX", "gs://pixplore-bucket/thumbnails"
)
# Schema der Katalog-Tabelle
CATALOG_SCHEMA = pa.schema(
    [
        ("image_id", pa.string()),
        ("content_hash", pa.string()),
        ("filepath_orig", pa.string()),
        ("metadata", pa.string()),
        ("embedding", pa.list_(pa.float32())),
        ("thumbnail_uri", pa.string()),
        ("processed_at", pa.timestamp("us", tz="UTC")),
    ]
)


class StorageManager:
    def __init__(self):
        DeltaTable.create(DELTA_TABLE_URI, schema=CATALOG_SCHEMA, mode="ignore")

    def _read(self, columns):
        # jedes Mal neu laden -> immer die neueste Version aus _delta_log
        # tmp = DeltaTable(DELTA_TABLE_URI).to_pandas()
        return DeltaTable(DELTA_TABLE_URI).to_pyarrow_table(columns=columns)

    def check_consistency(self):
        """Check the consistency between the GCS thumbnails and the Delta table."""
        arrow = self._read(["image_id", "thumbnail_uri"])

        # go through and check if thumbnail exists
        inconsistencies = []
        for row in arrow.to_pylist():
            if not row["thumbnail_uri"]:
                inconsistencies.append(row["image_id"])
                continue

            if not row["image_id"]:
                inconsistencies.append(row["image_id"])
                continue

            thumbnail_uri = row["thumbnail_uri"]
            if not gcsfs.GCSFileSystem().exists(thumbnail_uri):
                inconsistencies.append(row["image_id"])
                continue

        if inconsistencies:
            logger.warning("⚠️ Inconsistencies found for image_ids: %s", inconsistencies)
        else:
            logger.info("✅ All catalog entries are consistent with GCS thumbnails.")

    def get_catalog_image_ids(self):
        """Return the set of all image_ids already present in the Delta table."""
        arrow = self._read(["image_id"])
        return set(arrow.column("image_id").to_pylist())

    def get_catalog_all_rows(self):
        return self._read(
            ["image_id", "filepath_orig", "metadata", "embedding", "thumbnail_uri"]
        ).to_pylist()

    def write_catalog_batch(self, results):
        """Upload thumbnails to GCS, then upsert catalog rows (upload-before-commit)."""
        # ohne project=, sonst weicht gcsfs bei User-ADC auf den VM-Metadata-SA aus
        fs = gcsfs.GCSFileSystem()
        prefix = THUMBNAIL_GCS_PREFIX.rstrip("/")
        rows = []
        for result in results:
            image_path_local = result["image_path_local"]
            image_id = os.path.basename(image_path_local)

            with open(image_path_local, "rb") as image_file:
                content_hash = hashlib.sha256(image_file.read()).hexdigest()

            # Thumbnail VOR dem Upsert nach GCS -> eine Zeile referenziert nie eine fehlende Datei
            thumb_name = os.path.basename(result["thumbnail_path"])
            thumbnail_uri = f"{prefix}/{thumb_name}"
            fs.put(result["thumbnail_path"], thumbnail_uri)

            rows.append(
                {
                    "image_id": image_id,
                    "content_hash": content_hash,
                    "filepath_orig": result["image_path"],
                    "metadata": json.dumps(result["metadata"], sort_keys=True),
                    "embedding": result["embedding"],
                    "thumbnail_uri": thumbnail_uri,
                    "processed_at": datetime.now(timezone.utc),
                }
            )

        # Alle Thumbnails liegen jetzt auf GCS -> atomarer Upsert
        arrow_table = pa.Table.from_pylist(rows, schema=CATALOG_SCHEMA)
        # Dedup direkt beim Schreiben über content_hash
        (
            DeltaTable(DELTA_TABLE_URI)
            .merge(
                source=arrow_table,
                predicate="t.content_hash = s.content_hash",
                source_alias="s",
                target_alias="t",
            )
            .when_matched_update_all()
            .when_not_matched_insert_all()
            .execute()
        )
        logger.info("📚 %d Bild(er) in die Delta-Tabelle upserted.", len(rows))
