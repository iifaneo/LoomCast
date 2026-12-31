"""Service wrapper for generating standalone offline HTML landmark atlases."""
from ..core import identifiers
from ..core.validation import slug
from ..errors import VALIDATION_ERROR, LoomCastError
from ..workspace import Workspace
from .dna_service import resolve_dna


def generate_atlas(
    workspace: Workspace,
    *,
    dna_primary: str | None = None,
    dna_compare: str | None = None,
    out_name: str = "head_neck_atlas",
) -> dict:
    """Generate a single-file offline HTML landmark atlas into <workspace>/atlas/<out_name>.html."""
    if not isinstance(out_name, str) or not out_name.strip():
        raise LoomCastError(VALIDATION_ERROR, "out_name cannot be empty")
    stem = out_name.strip()
    if stem.lower().endswith(".html"):
        stem = stem[:-5]
    try:
        safe_name = slug(stem)
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc), details={"out_name": out_name}) from exc

    dna_primary = identifiers.character(dna_primary)
    dna_compare = identifiers.character(dna_compare)
    if dna_primary is None and dna_compare is None:
        names = ["base_female", "base_male"]
    elif dna_primary is not None and dna_compare is None:
        names = [dna_primary]
    elif dna_primary is None and dna_compare is not None:
        names = ["base_female"] if dna_compare == "base_female" else ["base_female", dna_compare]
    else:
        names = [dna_primary] if dna_compare == dna_primary else [dna_primary, dna_compare]

    dnas = [resolve_dna(workspace, name)[0] for name in names]
    out_path = workspace.safe_under(workspace.atlas_dir, safe_name + ".html")
    from ..render.atlas_exporter import export_atlas_html
    result = export_atlas_html(dnas, out_path)
    return {"name": safe_name, **result}
