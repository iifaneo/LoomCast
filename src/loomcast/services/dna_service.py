"""DNA catalog, retrieval, validation, copy, and optimistic-lock patch service."""
from copy import deepcopy
from pathlib import Path

from ..core.dna import (
    NODE_NAMES,
    OPTIONAL_NODES,
    builtin_catalog,
    import_nodes,
    load_builtin_dna,
    load_dna_file,
    validate_dna,
)
from ..core.validation import file_lock, fingerprint, slug, write_json
from ..errors import CONFLICT_OR_EXISTS, READONLY_BUILTIN, VALIDATION_ERROR, LoomCastError
from ..workspace import Workspace


def _dna_lock_path(workspace: Workspace, safe_name: str) -> Path:
    return workspace.safe_path(".locks", f"dna_{fingerprint(safe_name)[:16]}.lock")


def _workspace_dna_path(workspace: Workspace, name: str) -> Path:
    try:
        safe_name = slug(name)
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc), details={"name": name}) from exc
    return workspace.safe_under(workspace.dna_dir, safe_name + ".json")


def _values_equal(a, b) -> bool:
    """Compare JSON-like values treating int/float numeric equality properly while keeping bool/None distinct."""
    if a is None or b is None:
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) == float(b)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_values_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_values_equal(a[k], b[k]) for k in a)
    return a == b


def resolve_dna(workspace: Workspace, name: str) -> tuple[dict, str]:
    """Return (dna_dict, source) where source is 'builtin' or 'workspace'."""
    try:
        safe_name = slug(name)
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc), details={"name": name}) from exc
    if safe_name in builtin_catalog():
        return load_builtin_dna(safe_name), "builtin"
    ws_path = _workspace_dna_path(workspace, safe_name)
    if ws_path.is_file():
        return load_dna_file(ws_path, safe_name), "workspace"
    raise LoomCastError(
        VALIDATION_ERROR,
        f"找不到人物 DNA: {name}",
        hint="请先调用 dna_list 查看内置与工作区可用档案。",
        details={"name": name},
    )


def dna_list(workspace: Workspace, source: str = "all") -> list[dict]:
    if source not in ("all", "builtin", "workspace"):
        raise LoomCastError(VALIDATION_ERROR, f"source 应为 all/builtin/workspace，收到 {source!r}")
    rows: list[dict] = []
    if source in ("all", "builtin"):
        for name in builtin_catalog():
            data = load_builtin_dna(name)
            rows.append({
                "name": name,
                "source": "builtin",
                "calibration": data["calibration"],
                "field_count": len(data["nodes"]),
                "description": data.get("description", ""),
            })
    if source in ("all", "workspace") and workspace.dna_dir.is_dir():
        builtins = set(builtin_catalog())
        for path in sorted(workspace.dna_dir.glob("*.json")):
            if not path.is_file() or path.stem in builtins:
                continue
            try:
                data = load_dna_file(path, path.stem)
                rows.append({
                    "name": path.stem,
                    "source": "workspace",
                    "calibration": data["calibration"],
                    "field_count": len(data["nodes"]),
                    "description": data.get("description", ""),
                })
            except ValueError as exc:
                rows.append({
                    "name": path.stem,
                    "source": "workspace",
                    "calibration": "无效",
                    "field_count": 0,
                    "description": f"校验失败: {exc}",
                })
    return rows


def dna_get(
    workspace: Workspace,
    name: str,
    *,
    prefix: str | None = None,
    keys: list[str] | None = None,
) -> dict:
    data, source = resolve_dna(workspace, name)
    nodes = data["nodes"]
    if keys is not None:
        filtered = {k: nodes[k] for k in keys if k in nodes}
        missing = [k for k in keys if k not in nodes]
    elif prefix is not None:
        filtered = {k: v for k, v in nodes.items() if k.startswith(prefix)}
        missing = []
    else:
        filtered = nodes
        missing = []
    return {
        "format": data["format"],
        "version": data["version"],
        "detail_version": data["detail_version"],
        "character": data["character"],
        "source": source,
        "calibration": data["calibration"],
        "description": data.get("description", ""),
        "references": data.get("references", []),
        "total_fields": len(nodes),
        "returned_fields": len(filtered),
        "missing_keys": missing,
        "nodes": filtered,
    }


def dna_validate(
    workspace: Workspace,
    *,
    name: str | None = None,
    data: dict | None = None,
) -> dict:
    if (name is None) == (data is None):
        raise LoomCastError(
            VALIDATION_ERROR,
            "请提供且仅提供 name 或 data 之一。",
            hint="校验已有档案请传 name；校验内联 JSON 请传 data。",
        )
    source = "inline"
    target_name = None
    if name is not None:
        try:
            safe_name = slug(name)
        except ValueError as exc:
            raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
        target_name = safe_name
        if safe_name in builtin_catalog():
            raw = deepcopy(load_builtin_dna(safe_name))
            source = "builtin"
        else:
            ws_path = _workspace_dna_path(workspace, safe_name)
            if not ws_path.is_file():
                raise LoomCastError(VALIDATION_ERROR, f"找不到人物 DNA: {name}")
            from ..core.validation import read_json
            raw = read_json(ws_path)
            source = "workspace"
    else:
        raw = deepcopy(data)
        target_name = raw.get("character") if isinstance(raw, dict) else None

    migrated: list[str] = []
    errors: list[str] = []
    warnings: list[str] = []
    try:
        if isinstance(raw, dict) and isinstance(raw.get("nodes"), dict):
            migrated = import_nodes(raw["nodes"])
            if migrated:
                warnings.append("检测到旧版字段，已在内存工作副本中完成兼容迁移。")
        validated = validate_dna(raw, target_name)
        nodes = validated["nodes"]
        return {
            "valid": True,
            "name": validated["character"],
            "source": source,
            "calibration": validated["calibration"],
            "field_count": len(nodes),
            "required_count": len(NODE_NAMES),
            "optional_count": len(set(nodes) & OPTIONAL_NODES),
            "migrated_keys": migrated,
            "warnings": warnings,
            "errors": [],
        }
    except ValueError as exc:
        errors.append(str(exc))
        return {
            "valid": False,
            "name": target_name,
            "source": source,
            "migrated_keys": migrated,
            "warnings": warnings,
            "errors": errors,
        }


def dna_copy(
    workspace: Workspace,
    source: str,
    dest: str,
    *,
    description: str | None = None,
) -> dict:
    try:
        safe_dest = slug(dest)
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc), details={"dest": dest}) from exc
    if safe_dest in builtin_catalog():
        raise LoomCastError(
            READONLY_BUILTIN,
            f"不能覆盖内置只读模板: {safe_dest}",
            hint="请为工作区副本选择其他名称。",
            details={"dest": safe_dest},
        )
    dest_path = _workspace_dna_path(workspace, safe_dest)
    with file_lock(_dna_lock_path(workspace, safe_dest)):
        if dest_path.exists():
            raise LoomCastError(
                CONFLICT_OR_EXISTS,
                f"工作区已存在同名 DNA: {safe_dest}",
                hint="请更换目标名称。",
                details={"dest": safe_dest, "path": str(dest_path)},
            )
        original, src_kind = resolve_dna(workspace, source)
        copied = deepcopy(original)
        copied["character"] = safe_dest
        copied["calibration"] = "未校准"
        copied["description"] = description if description is not None else f"从 {source} 复制，待按新参考调整"
        try:
            validate_dna(copied, safe_dest)
        except ValueError as exc:
            raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
        write_json(dest_path, copied)
    return {
        "name": safe_dest,
        "source": source,
        "source_kind": src_kind,
        "path": str(dest_path),
        "calibration": copied["calibration"],
        "field_count": len(copied["nodes"]),
    }


def dna_patch(
    workspace: Workspace,
    name: str,
    changes: list[dict],
    *,
    calibration: str | None = None,
    references: list[str] | None = None,
    description: str | None = None,
) -> dict:
    try:
        safe_name = slug(name)
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc), details={"name": name}) from exc
    if safe_name in builtin_catalog():
        raise LoomCastError(
            READONLY_BUILTIN,
            f"内置模板 {safe_name} 为永久只读，禁止修改。",
            hint="请先调用 dna_copy 创建工作区副本，再对副本执行 dna_patch。",
            details={"name": safe_name},
        )
    if not isinstance(changes, list) or not changes:
        raise LoomCastError(VALIDATION_ERROR, "changes 须为非空补丁列表")

    path = _workspace_dna_path(workspace, safe_name)
    with file_lock(_dna_lock_path(workspace, safe_name)):
        if not path.is_file():
            raise LoomCastError(
                VALIDATION_ERROR,
                f"工作区中找不到人物 DNA: {safe_name}",
                hint="请先调用 dna_copy 从内置模板创建工作区副本。",
            )

        current = load_dna_file(path, safe_name)
        updated = deepcopy(current)
        nodes = updated["nodes"]
        allowed_keys = NODE_NAMES | OPTIONAL_NODES

        for idx, item in enumerate(changes):
            if not isinstance(item, dict) or not {"key", "expected_before", "after"} <= item.keys():
                raise LoomCastError(
                    VALIDATION_ERROR,
                    f"changes[{idx}] 须包含 key、expected_before、after 三个字段",
                )
            key = item["key"]
            if key not in allowed_keys:
                raise LoomCastError(
                    VALIDATION_ERROR,
                    f"未知 DNA 节点字段: {key}",
                    hint="请查阅 loomcast://schema/node-fields。",
                    details={"key": key},
                )
            actual = nodes.get(key)
            expected = item["expected_before"]
            if not _values_equal(actual, expected):
                raise LoomCastError(
                    CONFLICT_OR_EXISTS,
                    f"乐观锁冲突: 字段 {key} 当前值与 expected_before 不一致",
                    hint="请先调用 dna_get 回读最新值后再提交补丁。",
                    details={"key": key, "expected_before": expected, "actual": actual},
                )
            after = item["after"]
            if after is None:
                if key not in OPTIONAL_NODES:
                    raise LoomCastError(
                        VALIDATION_ERROR,
                        f"必填字段 {key} 不允许删除 (after=null)",
                    )
                nodes.pop(key, None)
            else:
                nodes[key] = deepcopy(after)

        if calibration is not None:
            updated["calibration"] = calibration
        if references is not None:
            updated["references"] = list(references)
        if description is not None:
            updated["description"] = description

        try:
            validate_dna(updated, safe_name)
        except ValueError as exc:
            raise LoomCastError(
                VALIDATION_ERROR,
                f"补丁未通过约束校验，原文件未修改: {exc}",
                hint="检查修改后的数值范围、半轴正负、截面顺序及眼部约束。",
                details={"name": safe_name},
            ) from exc

        write_json(path, updated)
    return {
        "name": safe_name,
        "path": str(path),
        "applied_count": len(changes),
        "calibration": updated["calibration"],
        "field_count": len(updated["nodes"]),
    }
