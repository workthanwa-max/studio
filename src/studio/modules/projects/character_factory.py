"""Isolated story-character provisioning from immutable bare base VRM templates."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from ...domain.errors import ContractError

CHAR_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,60}$")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def list_base_vrms(defaults_root: Path) -> list[dict[str, Any]]:
    manifest_path = defaults_root / "manifest.json"
    if not manifest_path.is_file():
        return []
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    items: list[dict[str, Any]] = []
    for base_id, meta in (manifest.get("characters") or {}).items():
        rel_path = str(meta.get("path", ""))
        vrm_path = (defaults_root / rel_path).resolve()
        exists = vrm_path.is_relative_to(defaults_root.resolve()) and vrm_path.is_file()
        expected_sha = str(meta.get("sha256", ""))
        actual_sha = _sha256_file(vrm_path) if exists else ""
        integrity_ok = bool(exists and expected_sha and actual_sha == expected_sha)
        items.append({
            "base_id": base_id,
            "label": meta.get("label", base_id),
            "path": f"defaults://{rel_path}",
            "relative_path": rel_path,
            "format": meta.get("format", "vrm"),
            "immutable": bool(meta.get("immutable", True)),
            "file_available": exists,
            "integrity_ok": integrity_ok,
            "sha256": expected_sha,
            "description": meta.get("description", ""),
        })
    return items


def create_story_character(
    series_dir: Path,
    character_id: str,
    defaults_root: Path,
    base_id: str = "realistic-asian-female",
    name: str = "",
    role: str = "",
    appearance_preset: str = "thai-modern-casual",
    voice_profile: str = "",
    accessories: list[str] | None = None,
) -> dict[str, Any]:
    """Clone an immutable bare base VRM into an isolated story character folder."""
    if not CHAR_ID_PATTERN.fullmatch(character_id):
        raise ContractError(f"Invalid character_id '{character_id}': use lowercase letters, digits, '-' or '_'.")
    series_root = series_dir.resolve()
    if not (series_root / "series.json").is_file():
        raise ContractError(f"Missing series.json in {series_root}")

    bases = {item["base_id"]: item for item in list_base_vrms(defaults_root)}
    if base_id not in bases:
        raise ContractError(f"Unknown base VRM '{base_id}'. Available: {', '.join(sorted(bases))}")
    base = bases[base_id]
    if not base["file_available"] or not base["integrity_ok"]:
        raise ContractError(f"Base VRM '{base_id}' failed integrity check; refusing to clone.")

    src_vrm = (defaults_root / base["relative_path"]).resolve()
    char_dir = (series_root / "assets" / "characters" / character_id).resolve()
    if not char_dir.is_relative_to(series_root):
        raise ContractError("Character path escapes series directory")
    char_dir.mkdir(parents=True, exist_ok=True)

    dst_vrm = char_dir / f"{character_id}.vrm"
    if not dst_vrm.exists():
        shutil.copy2(src_vrm, dst_vrm)

    appearance_file = defaults_root / "appearance" / "thai-presets.json"
    appearance_meta: dict[str, Any] = {}
    if appearance_file.is_file():
        presets = json.loads(appearance_file.read_text(encoding="utf-8")).get("presets", {})
        appearance_meta = presets.get(appearance_preset, {})

    profile_path = char_dir / "character_profile.json"
    profile = {
        "schema_version": 1,
        "character_id": character_id,
        "name": name or character_id,
        "role": role or "supporting",
        "cloned_from_base": base_id,
        "base_sha256": base["sha256"],
        "isolated_vrm_path": f"assets/characters/{character_id}/{character_id}.vrm",
        "appearance_preset": appearance_preset,
        "outfit_tint": appearance_meta.get("outfit_tint", "#e8dfd2"),
        "accent_color": appearance_meta.get("accent_color", "#23395b"),
        "voice_profile": voice_profile or ("thai-male-authority" if "male" in base_id and "female" not in base_id else "thai-female-lead"),
        "accessories": accessories if accessories is not None else list(appearance_meta.get("accessories", [])),
    }
    profile_path.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    manifest_path = series_root / "assets" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {"schema_version": 1, "assets": []}
    asset_id = f"char-{character_id}" if not character_id.startswith("char-") else character_id
    existing_ids = {item.get("asset_id") for item in manifest.get("assets", [])}
    if asset_id not in existing_ids:
        manifest.setdefault("assets", []).append({
            "asset_id": asset_id,
            "kind": "character",
            "path": f"assets/characters/{character_id}/{character_id}.vrm",
            "version": 1,
            "format": "vrm",
            "animations": {
                "idle": "defaults://animations/idle.fbx",
                "walk": "defaults://animations/walk.fbx",
                "look_at_object": "defaults://animations/look_at_object.fbx",
            },
            "license": f"Cloned from immutable {base_id} (sha256:{base['sha256']})",
        })
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "character_id": character_id,
        "asset_id": asset_id,
        "base_id": base_id,
        "vrm_path": str(dst_vrm),
        "profile_path": str(profile_path),
        "manifest_updated": asset_id not in existing_ids,
    }
