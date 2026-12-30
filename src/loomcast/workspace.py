"""Workspace directory sandbox with symlink/junction rejection and allowlisted reference dirs."""
from collections.abc import Sequence
from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .core.validation import child, slug
from .errors import CONFLICT_OR_EXISTS, SANDBOX_VIOLATION, VALIDATION_ERROR, LoomCastError


def default_workspace() -> str:
    """Return the canonical user workspace shared by desktop canvas, CLI, and MCP."""
    env = os.environ.get("LOOMCAST_WORKSPACE")
    if env:
        return env
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return str(base / "LoomCast" / "workspace")
    return str(Path.home() / ".loomcast" / "workspace")


class Workspace:
    """Confines all writable outputs to a single root directory."""

    def __init__(self, root: Path | str, allow_ref_dirs: Sequence[Path | str] = ()):
        self.root = Path(root).resolve()
        self.allow_ref_dirs = tuple(Path(d).resolve() for d in allow_ref_dirs)

    @property
    def dna_dir(self) -> Path:
        return self.safe_path("dna")

    @property
    def presets_dir(self) -> Path:
        return self.safe_path("presets")

    @property
    def projections_dir(self) -> Path:
        return self.safe_path("projections")

    @property
    def reports_dir(self) -> Path:
        return self.safe_path("reports")

    @property
    def atlas_dir(self) -> Path:
        return self.safe_path("atlas")

    def safe_path(self, *parts: str) -> Path:
        try:
            return child(self.root, *parts)
        except ValueError as exc:
            raise LoomCastError(
                SANDBOX_VIOLATION,
                f"路径越界或包含链接: {'/'.join(parts)}",
                hint="请仅访问 --workspace 目录内的文件，避免 .. 穿越或符号链接。",
                details={"parts": list(parts)},
            ) from exc

    def safe_under(self, base: Path, *parts: str) -> Path:
        try:
            base_resolved = base.resolve()
            if not base_resolved.is_relative_to(self.root):
                raise ValueError("base outside workspace")
            return child(base_resolved, *parts)
        except ValueError as exc:
            raise LoomCastError(
                SANDBOX_VIOLATION,
                f"路径越界或包含链接: {'/'.join(parts)}",
                hint="请仅访问 --workspace 目录内的文件。",
                details={"parts": list(parts)},
            ) from exc

    def _new_path(self, base_dir: Path, name: str) -> Path:
        try:
            safe_name = slug(name)
        except ValueError as exc:
            raise LoomCastError(
                VALIDATION_ERROR,
                str(exc),
                hint="目录名仅使用中英文、数字、空格、下划线或短横线，最长 60 字符。",
                details={"name": name},
            ) from exc
        target = self.safe_under(base_dir, safe_name)
        if target.exists():
            raise LoomCastError(
                CONFLICT_OR_EXISTS,
                f"目标目录已存在: {safe_name}",
                hint="请换一个输出名称，避免覆盖历史投影快照。",
                details={"path": str(target)},
            )
        return target

    def ensure_new_dir(self, base_dir: Path, name: str) -> Path:
        target = self._new_path(base_dir, name)
        target.mkdir(parents=True, exist_ok=False)
        return target

    @contextmanager
    def stage_output(self, base_dir: Path, name: str):
        """Only expose a new directory after all of its files are complete."""
        target = self._new_path(base_dir, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent, prefix=".staging-") as tmp:
            staged = Path(tmp) / "output"
            staged.mkdir()
            yield staged, target
            self._new_path(base_dir, name)
            try:
                staged.rename(target)
            except OSError as exc:
                if target.exists():
                    raise LoomCastError(CONFLICT_OR_EXISTS, f"目标目录已存在: {name}") from exc
                raise

    def resolve_projection_dir(self, projection_dir: str) -> Path:
        raw = Path(projection_dir)
        if raw.is_absolute():
            resolved = raw.resolve()
            if not resolved.is_relative_to(self.root):
                raise LoomCastError(
                    SANDBOX_VIOLATION,
                    f"投影目录不在工作区内: {projection_dir}",
                    hint="请传入工作区 projections/ 下的名称或工作区内的路径。",
                )
            target = resolved
        else:
            # First check direct relative path under workspace, then under projections/
            cand_direct = self.safe_path(*raw.parts)
            if cand_direct.is_dir():
                target = cand_direct
            else:
                target = self.safe_under(self.projections_dir, *raw.parts)
        if not target.is_dir():
            raise LoomCastError(
                VALIDATION_ERROR,
                f"找不到投影目录: {projection_dir}",
                hint="请先调用 project_guides 生成投影，或检查名称拼写。",
            )
        return target

    def resolve_ref_file(self, path_str: str) -> Path:
        raw = Path(path_str)
        if not raw.is_absolute():
            raw = self.root / raw
        try:
            resolved = raw.resolve(strict=False)
        except OSError as exc:
            raise LoomCastError(SANDBOX_VIOLATION, f"无法解析路径: {path_str}") from exc
        allowed_roots = (self.root, *self.allow_ref_dirs)
        for root in allowed_roots:
            if resolved.is_relative_to(root):
                rel = resolved.relative_to(root)
                try:
                    checked = child(root, *rel.parts)
                except ValueError as exc:
                    raise LoomCastError(
                        SANDBOX_VIOLATION,
                        f"参考路径包含符号链接或越界: {path_str}",
                        hint="请将参考图直接放在 --workspace 或 --allow-ref-dir 内。",
                    ) from exc
                if not checked.is_file():
                    raise LoomCastError(
                        VALIDATION_ERROR,
                        f"参考文件不存在: {checked}",
                        hint="请确认文件路径拼写正确。",
                    )
                return checked
        raise LoomCastError(
            SANDBOX_VIOLATION,
            f"无权访问工作区与参考白名单之外的文件: {path_str}",
            hint="请将文件移入 --workspace，或通过 --allow-ref-dir 授权该目录。",
            details={"path": path_str},
        )
