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
                f"Path outside workspace or containing a link · {'/'.join(parts)}",
                hint="Use files inside --workspace and avoid parent traversal and symbolic links.",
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
                f"Path outside workspace or containing a link · {'/'.join(parts)}",
                hint="Use files inside --workspace.",
                details={"parts": list(parts)},
            ) from exc

    def _new_path(self, base_dir: Path, name: str) -> Path:
        try:
            safe_name = slug(name)
        except ValueError as exc:
            raise LoomCastError(
                VALIDATION_ERROR,
                str(exc),
                hint="Use up to 60 English letters, Chinese characters, digits, spaces, underscores or hyphens for directory names.",
                details={"name": name},
            ) from exc
        target = self.safe_under(base_dir, safe_name)
        if target.exists():
            raise LoomCastError(
                CONFLICT_OR_EXISTS,
                f"Output directory {safe_name} already exists",
                hint="Choose another output name to keep the existing projection.",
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
                    raise LoomCastError(CONFLICT_OR_EXISTS, f"Output directory {name} already exists") from exc
                raise

    def resolve_projection_dir(self, projection_dir: str) -> Path:
        raw = Path(projection_dir)
        if raw.is_absolute():
            resolved = raw.resolve()
            if not resolved.is_relative_to(self.root):
                raise LoomCastError(
                    SANDBOX_VIOLATION,
                    f"Projection directory is outside the workspace at {projection_dir}",
                    hint="Supply a name under projections/ or a path within the workspace.",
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
                f"Projection directory {projection_dir} was not found",
                hint="Call project_guides first or check the projection name.",
            )
        return target

    def resolve_ref_file(self, path_str: str) -> Path:
        raw = Path(path_str)
        if not raw.is_absolute():
            raw = self.root / raw
        try:
            resolved = raw.resolve(strict=False)
        except OSError as exc:
            raise LoomCastError(SANDBOX_VIOLATION, f"Cannot resolve path {path_str}") from exc
        allowed_roots = (self.root, *self.allow_ref_dirs)
        for root in allowed_roots:
            if resolved.is_relative_to(root):
                rel = resolved.relative_to(root)
                try:
                    checked = child(root, *rel.parts)
                except ValueError as exc:
                    raise LoomCastError(
                        SANDBOX_VIOLATION,
                        f"Reference path contains a link or leaves the allowed directory · {path_str}",
                        hint="Place the reference directly under --workspace or --allow-ref-dir.",
                    ) from exc
                if not checked.is_file():
                    raise LoomCastError(
                        VALIDATION_ERROR,
                        f"Reference file {checked} was not found",
                        hint="Check the file path.",
                    )
                return checked
        raise LoomCastError(
            SANDBOX_VIOLATION,
            f"File outside workspace and allowed reference directories · {path_str}",
            hint="Move the file into --workspace or allow its directory with --allow-ref-dir.",
            details={"path": path_str},
        )
