"""User preset persistence service supporting camera_only, camera_and_pose, and full scopes."""
from datetime import datetime, timezone
from pathlib import Path

from ..core import identifiers
from ..core.validation import read_json, slug, write_bytes_atomic, write_json
from ..errors import CONFLICT_OR_EXISTS, VALIDATION_ERROR, LoomCastError
from ..workspace import Workspace

PRESET_SCOPES = ("camera_only", "camera_and_pose", "full")


def _preset_paths(workspace: Workspace, name: str) -> tuple[str, Path, Path]:
    try:
        safe = slug(name)
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc), details={"name": name}) from exc
    return (
        safe,
        workspace.safe_under(workspace.presets_dir, safe + ".json"),
        workspace.safe_under(workspace.presets_dir, safe + ".png"),
    )


def _validate_preset_data(scope: str, data: dict) -> None:
    if scope not in PRESET_SCOPES:
        raise LoomCastError(
            VALIDATION_ERROR,
            f"Choose a scope from {PRESET_SCOPES}. Got {scope!r}",
        )
    if not isinstance(data, dict):
        raise LoomCastError(VALIDATION_ERROR, "Preset data must be a JSON object")
    if scope == "camera_only":
        if "camera" not in data:
            raise LoomCastError(VALIDATION_ERROR, "A camera_only preset requires camera")
    elif scope == "camera_and_pose":
        if "camera" not in data and "scene" not in data:
            raise LoomCastError(VALIDATION_ERROR, "A camera_and_pose preset requires camera or scene")
    else:  # full
        if "scene" not in data:
            raise LoomCastError(VALIDATION_ERROR, "A full preset requires scene")


def _summarize(record: dict, json_path: Path, workspace: Workspace) -> dict:
    thumb_name = record.get("thumbnail")
    thumb_path = str(workspace.safe_under(workspace.presets_dir, thumb_name)) if thumb_name else None
    data = record.get("data", {})
    scene = data.get("scene") if isinstance(data.get("scene"), dict) else {}
    camera = data.get("camera") if isinstance(data.get("camera"), dict) else scene.get("camera", {})
    return {
        "name": record["name"],
        "scope": record["scope"],
        "description": record.get("description", ""),
        "pinned": bool(record.get("pinned", False)),
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "path": str(json_path),
        "thumbnail_path": thumb_path if thumb_path and Path(thumb_path).is_file() else None,
        "summary": {
            "dna": data.get("dna"),
            "model": scene.get("model") or data.get("model"),
            "lens": camera.get("lens") if isinstance(camera, dict) else None,
            "yaw": camera.get("yaw") if isinstance(camera, dict) else None,
            "pitch": camera.get("pitch") if isinstance(camera, dict) else None,
            "fov": camera.get("fov") if isinstance(camera, dict) else None,
        },
    }


def preset_list(
    workspace: Workspace,
    *,
    scope: str = "all",
    pinned_only: bool = False,
) -> list[dict]:
    if scope not in ("all", *PRESET_SCOPES):
        raise LoomCastError(VALIDATION_ERROR, f"Use all or one of {PRESET_SCOPES} for scope")
    if not workspace.presets_dir.is_dir():
        return []
    rows: list[dict] = []
    corrupted: list[dict] = []
    for path in sorted(workspace.presets_dir.glob("*.json")):
        if not path.is_file():
            continue
        try:
            record = identifiers.preset(read_json(path))
            if not isinstance(record, dict) or "name" not in record or "scope" not in record:
                raise ValueError("Preset is missing name or scope")
            summary = _summarize(record, path, workspace)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            if scope == "all" and not pinned_only:
                corrupted.append({
                    "name": path.stem,
                    "scope": "invalid",
                    "description": f"Invalid preset file. {exc}",
                    "pinned": False,
                    "corrupted": True,
                    "error": str(exc),
                    "created_at": None,
                    "updated_at": None,
                    "path": str(path),
                    "thumbnail_path": None,
                    "summary": {},
                })
            continue
        if scope != "all" and record.get("scope") != scope:
            continue
        if pinned_only and not record.get("pinned", False):
            continue
        rows.append(summary)
    rows.sort(key=lambda r: (not r["pinned"], r["name"]))
    rows.extend(corrupted)
    return rows


def preset_get(workspace: Workspace, name: str) -> dict:
    _, json_path, _ = _preset_paths(workspace, name)
    if not json_path.is_file():
        raise LoomCastError(
            VALIDATION_ERROR,
            f"Preset {name} was not found",
            hint="Call preset_list to see saved presets.",
        )
    return identifiers.preset(read_json(json_path))


def preset_save(
    workspace: Workspace,
    name: str,
    scope: str,
    data: dict,
    *,
    overwrite: bool = False,
    description: str | None = None,
    pinned: bool | None = None,
    thumbnail_bytes: bytes | None = None,
) -> dict:
    data = identifiers.settings(data)
    _validate_preset_data(scope, data)
    safe, json_path, thumb_path = _preset_paths(workspace, name)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    created_at = now
    eff_description = "" if description is None else str(description)
    eff_pinned = False if pinned is None else bool(pinned)
    if json_path.exists():
        if not overwrite:
            raise LoomCastError(
                CONFLICT_OR_EXISTS,
                f"Preset {safe} already exists",
                hint="Choose another name or set overwrite=true to replace it.",
            )
        prev = read_json(json_path)
        created_at = prev.get("created_at", now)
        if description is None:
            eff_description = str(prev.get("description", ""))
        if pinned is None:
            eff_pinned = bool(prev.get("pinned", False))
    thumb_name: str | None = None
    if thumbnail_bytes is not None:
        write_bytes_atomic(thumb_path, thumbnail_bytes)
        thumb_name = thumb_path.name
    elif overwrite and thumb_path.is_file():
        thumb_name = thumb_path.name

    record = {
        "version": 1,
        "name": safe,
        "scope": scope,
        "description": eff_description,
        "pinned": eff_pinned,
        "created_at": created_at,
        "updated_at": now,
        "thumbnail": thumb_name,
        "data": data,
    }
    write_json(json_path, record)
    return _summarize(record, json_path, workspace)


def preset_update(
    workspace: Workspace,
    name: str,
    *,
    new_name: str | None = None,
    description: str | None = None,
    pinned: bool | None = None,
) -> dict:
    """Update preset metadata (rename, description, pin state) while keeping thumbnail in sync."""
    safe, json_path, thumb_path = _preset_paths(workspace, name)
    if not json_path.is_file():
        raise LoomCastError(
            VALIDATION_ERROR,
            f"Preset {safe} was not found",
            hint="Call preset_list to check the name.",
        )
    record = identifiers.preset(read_json(json_path))
    target_safe, target_json, target_thumb = safe, json_path, thumb_path
    if new_name is not None and new_name != safe:
        target_safe, target_json, target_thumb = _preset_paths(workspace, new_name)
        if target_json.exists():
            raise LoomCastError(
                CONFLICT_OR_EXISTS,
                f"Preset {target_safe} already exists",
                hint="Choose a different name for this preset.",
            )
    if description is not None:
        record["description"] = str(description)
    if pinned is not None:
        record["pinned"] = bool(pinned)
    record["name"] = target_safe
    record["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    old_thumb_name = record.get("thumbnail")
    if target_safe != safe and old_thumb_name and thumb_path.is_file():
        thumb_bytes = thumb_path.read_bytes()
        write_bytes_atomic(target_thumb, thumb_bytes)
        record["thumbnail"] = target_thumb.name
        thumb_path.unlink(missing_ok=True)

    write_json(target_json, record)
    if target_safe != safe:
        json_path.unlink(missing_ok=True)
    return _summarize(record, target_json, workspace)


def preset_delete(workspace: Workspace, name: str) -> dict:
    safe, json_path, thumb_path = _preset_paths(workspace, name)
    if not json_path.is_file():
        raise LoomCastError(
            VALIDATION_ERROR,
            f"Preset {safe} was not found",
            hint="Call preset_list to check the name.",
        )
    json_path.unlink()
    thumb_deleted = False
    if thumb_path.is_file():
        thumb_path.unlink()
        thumb_deleted = True
    return {"name": safe, "deleted": True, "thumbnail_deleted": thumb_deleted}
