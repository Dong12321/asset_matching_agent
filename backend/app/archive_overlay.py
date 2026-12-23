"""Provenance-aware local metadata. Never replace a platform ID with an Excel number."""
import json
from hashlib import sha256
from pathlib import Path


def read_enrichment(archive: Path, path: Path) -> dict:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != 1 or data.get("archive_sha256") != sha256(archive.read_bytes()).hexdigest():
        return {}
    return data["records"]


def enrich_archived(asset: dict, record: dict) -> dict:
    if not record:
        return asset
    # A secondary style inferred from the caption is only a suggestion.
    confirmed = record.get("styles", [])
    hints = record.get("suggestions", [])
    result = dict(asset, verified_styles=confirmed, style_suggestions=hints,
                  annotation_rows=record["rows"], archive_source="label_json")
    if confirmed or hints:
        result.update(styleList=confirmed or hints, style_inferred=not bool(confirmed))
    if record.get("size"):
        result["size"] = record["size"]
    return result
