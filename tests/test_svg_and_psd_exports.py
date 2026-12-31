"""Tests for layered SVG, split SVGs, pure-Python RGBA PSD, PNG renderer, profiles, occlusion, and perf."""
import time
import xml.etree.ElementTree as ET
import numpy as np
from psd_tools import PSDImage
import pytest

from loomcast.core import GUIDE_LAYERS, VIEW_PROFILES, compile_projection, load_builtin_dna, make_scene
from loomcast.render import (
    SPLIT_FILENAMES,
    build_layered_svg,
    export_layered_svg,
    export_psd,
    export_split_svgs,
    packbits_encode,
    render_png,
)
from loomcast.services import project_guides, render_guide_preview
from loomcast.workspace import Workspace

SVG_NS = "{http://www.w3.org/2000/svg}"
INK_NS = "{http://www.inkscape.org/namespaces/inkscape}"


def _packbits_decode(encoded: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(encoded):
        n = encoded[i]
        i += 1
        if n < 128:
            count = n + 1
            out.extend(encoded[i:i + count])
            i += count
        elif n > 128:
            count = 257 - n
            out.append(encoded[i])
            i += 1
            if count > 1:
                out.extend([out[-1]] * (count - 1))
    return bytes(out)


def _portrait_ir(width=1200, height=1500, occlusion_mode="full"):
    dna = load_builtin_dna("base_female")
    scene = make_scene("portrait", "two_point", width, height)
    scene["detail_marks"] = ["Eyelids", "Lips", "NoseAndEar"]
    scene["gaze"] = {}
    return compile_projection(width, height, scene, dna, occlusion_mode=occlusion_mode)


def test_packbits_roundtrip():
    samples = [
        b"",
        b"A",
        b"AAAAAAA",
        b"ABCDEFG",
        b"ABCCCCCCDEFGGGGGGGGGGHI",
        bytes([i % 256 for i in range(300)]),
        b"\x00" * 500 + b"\xff" * 130 + b"\x12\x34\x56",
    ]
    for s in samples:
        assert _packbits_decode(packbits_encode(s)) == s


def test_layered_and_split_svg_structure(tmp_path):
    ir, _ = _portrait_ir()
    layered_path = export_layered_svg(
        ir,
        tmp_path / "guides.svg",
        layer_visibility={"Perspective": True, "Structure": True, "Planes": False},
        layer_opacity={"Perspective": 0.5, "Structure": 1.0, "Planes": 0.8},
    )
    root = ET.fromstring(layered_path.read_text(encoding="utf-8"))
    assert root.attrib["width"] == "1200"
    assert root.attrib["height"] == "1500"
    assert root.attrib["viewBox"] == "0 0 1200 1500"
    groups = root.findall(f"{SVG_NS}g")
    assert GUIDE_LAYERS == ("Perspective", "Structure", "Planes")
    assert len(groups) == 3
    assert [g.attrib["id"] for g in groups] == list(GUIDE_LAYERS)
    assert [g.attrib[f"{INK_NS}label"] for g in groups] == list(GUIDE_LAYERS)
    assert all(g.attrib[f"{INK_NS}groupmode"] == "layer" for g in groups)
    assert groups[0].attrib["opacity"] == "0.5"
    assert "display:none" in groups[2].attrib.get("style", "")
    assert len(groups[2].findall(f"{SVG_NS}polyline")) == 0
    for pl in groups[1].findall(f"{SVG_NS}polyline"):
        assert "data-part" in pl.attrib and "data-pen" in pl.attrib

    split_paths = export_split_svgs(ir, tmp_path / "layers")
    assert [p.name for p in split_paths] == [SPLIT_FILENAMES[k] for k in GUIDE_LAYERS]
    for path, layer in zip(split_paths, GUIDE_LAYERS):
        sroot = ET.fromstring(path.read_text(encoding="utf-8"))
        assert sroot.attrib["viewBox"] == "0 0 1200 1500"
        sg = sroot.findall(f"{SVG_NS}g")
        assert len(sg) == 1 and sg[0].attrib["id"] == layer


def test_psd_export_verified_by_psd_tools(tmp_path):
    ir, _ = _portrait_ir()
    psd_path = export_psd(
        ir,
        tmp_path / "guides.psd",
        layer_visibility={"Perspective": True, "Structure": True, "Planes": False},
        layer_opacity={"Perspective": 0.5, "Structure": 1.0, "Planes": 0.75},
    )
    psd = PSDImage.open(str(psd_path))
    assert psd.width == 1200
    assert psd.height == 1500
    assert [layer.name for layer in psd] == list(GUIDE_LAYERS)
    assert [layer.visible for layer in psd] == [True, True, False]
    assert psd[0].opacity == 128
    assert psd[1].opacity == 255
    assert psd[2].opacity == 191
    for layer in psd:
        arr = layer.numpy()
        assert arr.shape[2] == 4
        assert np.any(arr[:, :, 3] > 0), f"Layer {layer.name} should contain artwork"
        if layer.visible:
            comp = np.asarray(layer.composite())
            assert np.any(comp[:, :, 3] > 0)
    merged = np.asarray(psd.composite())
    assert merged.shape == (1500, 1200, 4)
    assert np.any(merged[:, :, 3] > 0)
    # Corners should remain transparent when include_paper_bg=False
    assert merged[0, 0, 3] == 0

    # Paper background mode should add an editable bottom Paper layer and produce opaque paper corners
    psd_paper_path = export_psd(ir, tmp_path / "guides_paper.psd", include_paper_bg=True)
    psd_paper = PSDImage.open(str(psd_paper_path))
    assert [layer.name for layer in psd_paper] == ["Paper", *GUIDE_LAYERS]
    paper_layer_arr = np.asarray(psd_paper[0].composite())
    assert tuple(int(v) for v in paper_layer_arr[0, 0]) == (250, 248, 244, 255)
    paper_merged = np.asarray(psd_paper.composite())
    assert paper_merged.shape == (1500, 1200, 4)
    assert tuple(int(v) for v in paper_merged[0, 0]) == (250, 248, 244, 255)

    # Split SVGs in paper mode should include paper-bg only on the bottom-most layer (01-Perspective.svg)
    split_paper = export_split_svgs(ir, tmp_path / "layers_paper", transparent=False)
    for idx, sp in enumerate(split_paper):
        text = sp.read_text(encoding="utf-8")
        if idx == 0:
            assert 'id="paper-bg"' in text
        else:
            assert 'id="paper-bg"' not in text


def test_view_profiles_and_occlusion_modes(tmp_path):
    ir_full, _ = _portrait_ir(occlusion_mode="full")
    for profile, expected_pens in VIEW_PROFILES.items():
        svg_text = build_layered_svg(ir_full, view_profile=profile)
        root = ET.fromstring(svg_text)
        used_pens = {pl.attrib["data-pen"] for pl in root.findall(f".//{SVG_NS}polyline")}
        assert used_pens <= set(expected_pens), f"{profile}: unexpected pens {used_pens - set(expected_pens)}"
        assert used_pens, f"{profile}: produced no strokes"

    ir_dim, _ = _portrait_ir(occlusion_mode="dim_occluded")
    ir_vis, _ = _portrait_ir(occlusion_mode="visible_only")
    occluded_strokes = [s for s in ir_dim["strokes"] if s["occluded"]]
    visible_eye_strokes = [
        s for s in ir_dim["strokes"]
        if s["pen"] in {"EyeGrid", "IrisCap", "EyeOpening"} and not s["occluded"]
    ]
    assert len(occluded_strokes) > 0, "Expected some occluded strokes on rear cranium"
    assert len(visible_eye_strokes) > 0, "Expected visible eye strokes not falsely occluded by skull loft"
    assert len(ir_vis["strokes"]) < len(ir_dim["strokes"])


def test_png_renderer_and_preview_service(tmp_path):
    ws = Workspace(tmp_path / "ws")
    scene = make_scene("portrait", "two_point", 1200, 1500)
    scene["detail_marks"] = ["Eyelids", "Lips", "NoseAndEar"]
    scene["gaze"] = {}
    res = project_guides(ws, "base_female", scene, [1200, 1500], "demo", formats=["ir", "png"])
    assert res["counts"]["strokes"] > 0

    prev = render_guide_preview(
        ws,
        "demo",
        box=[400, 400, 400, 400],
        zoom=2,
        transparent=False,
        show_labels=True,
        show_legend=True,
        inline_image=True,
        out_name="eye_zoom",
    )
    assert prev["bytes"] > 0 and prev["_png_bytes"].startswith(b"\x89PNG")

    ir, snap = _portrait_ir(600, 750)
    img_t = render_png(ir, transparent=True, anchors=snap["projection"]["anchors"], show_labels=True)
    assert np.asarray(img_t)[0, 0, 3] == 0
    assert img_t.size == (600, 750)


def test_preview_of_legacy_projection_skips_only_retired_layer(tmp_path):
    import json
    from pathlib import Path

    ws = Workspace(tmp_path)
    scene = make_scene("portrait", "orthographic", 320, 400)
    result = project_guides(ws, "base_female", scene, [320, 400], "legacy", formats=["ir"],
                            layer_opacity={"Planes": .4}, pen_visibility={"BackLines": False})
    path = Path(result["out_dir"])
    reference = Path(render_guide_preview(ws, "legacy")["path"]).read_bytes()
    pos, guide = path / "positions.json", path / "guides_ir.json"
    metadata, ir = json.loads(pos.read_bytes()), json.loads(guide.read_bytes())
    filters = metadata["display_filters"]
    filters["layer_visibility"]["Markers"] = True
    filters["layer_opacity"]["Markers"] = 1.
    filters["pen_visibility"].update(Markers=True, EyeCorners=True, DetailMarkers=True)
    ir["layers"].append("Markers")
    ir["strokes"].append(dict(ir["strokes"][0], layer="Markers", pen="Markers", points=[[0, 0], [319, 399]]))
    pos.write_text(json.dumps(metadata), encoding="utf-8")
    guide.write_text(json.dumps(ir), encoding="utf-8")
    before = pos.read_bytes(), guide.read_bytes()
    assert Path(render_guide_preview(ws, "legacy", out_name="new")["path"]).read_bytes() == reference
    assert before == (pos.read_bytes(), guide.read_bytes())


def test_export_performance_budgets(tmp_path):
    ir, _ = _portrait_ir(1200, 1500)
    # Warm-up
    export_layered_svg(ir, tmp_path / "warm.svg")

    t0 = time.perf_counter()
    export_layered_svg(ir, tmp_path / "guides.svg")
    svg_ms = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    export_split_svgs(ir, tmp_path / "layers")
    split_ms = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    export_psd(ir, tmp_path / "guides.psd")
    psd_ms = (time.perf_counter() - t0) * 1000

    print(f"\n[Perf 1200x1500] layered_svg={svg_ms:.1f}ms, split_svg={split_ms:.1f}ms, psd={psd_ms:.1f}ms")
    assert svg_ms < 50.0, f"layered SVG too slow: {svg_ms:.1f}ms"
    assert split_ms < 80.0, f"split SVG too slow: {split_ms:.1f}ms"
    assert psd_ms < 350.0, f"3-layer RGBA PSD too slow: {psd_ms:.1f}ms"


def test_preview_protection_filters_snapshot_and_atomic_export(tmp_path):
    from loomcast.errors import CONFLICT_OR_EXISTS, VALIDATION_ERROR, LoomCastError
    from loomcast.services import dna_copy, dna_get, dna_patch

    ws = Workspace(tmp_path / "proj_ws")
    scene = make_scene("portrait", "two_point", 384, 480)

    # LC-05: reserved preview name 'guides' cannot overwrite guides.png
    res = project_guides(ws, "base_female", scene, [384, 480], "keep_png", formats=["ir", "png"])
    png_path = res["artifacts"]["png"]["path"]
    from pathlib import Path
    saved_bytes = Path(png_path).read_bytes()
    with pytest.raises(LoomCastError) as exc:
        render_guide_preview(ws, "keep_png", out_name="guides", box=[5, 6, 50, 60], zoom=2)
    assert exc.value.code == CONFLICT_OR_EXISTS
    assert Path(png_path).read_bytes() == saved_bytes

    # LC-12: default preview inherits layer_visibility, layer_opacity, and stroke_scale
    hidden_res = project_guides(
        ws, "base_female", scene, [320, 400], "all_hidden", formats=["ir", "png"],
        layer_visibility={ly: False for ly in GUIDE_LAYERS},
    )
    assert Path(hidden_res["artifacts"]["png"]["path"]).is_file()
    hidden_prev = render_guide_preview(ws, "all_hidden", out_name="chk_hidden")
    import PIL.Image as _PIL_Img
    assert np.asarray(_PIL_Img.open(hidden_prev["path"]))[:, :, 3].max() == 0

    zero_op_res = project_guides(
        ws, "base_female", scene, [320, 400], "zero_op", formats=["ir", "png"],
        layer_opacity={ly: 0.0 for ly in GUIDE_LAYERS},
    )
    assert Path(zero_op_res["artifacts"]["png"]["path"]).is_file()
    zero_prev = render_guide_preview(ws, "zero_op", out_name="chk_zero")
    assert np.asarray(_PIL_Img.open(zero_prev["path"]))[:, :, 3].max() == 0

    thick_res = project_guides(
        ws, "base_female", scene, [320, 400], "thick", formats=["ir", "png"],
        stroke_scale=2.0,
    )
    thick_prev = render_guide_preview(ws, "thick", out_name="chk_thick")
    assert np.array_equal(
        np.asarray(_PIL_Img.open(thick_res["artifacts"]["png"]["path"])),
        np.asarray(_PIL_Img.open(thick_prev["path"])),
    )

    # LC-20: preview without guides_ir.json stays isolated when workspace DNA changes
    dna_copy(ws, "base_female", "mutable_char")
    no_ir_res = project_guides(ws, "mutable_char", scene, [320, 400], "no_ir", formats=["png"])
    assert "ir" not in no_ir_res["artifacts"]
    prev_before = render_guide_preview(ws, "no_ir", out_name="before")
    bytes_before = Path(prev_before["path"]).read_bytes()
    old_semi = dna_get(ws, "mutable_char")["nodes"]["Head.SemiAxes"]
    dna_patch(ws, "mutable_char", [{"key": "Head.SemiAxes", "expected_before": old_semi, "after": [old_semi[0] * 1.1, old_semi[1], old_semi[2]]}])
    prev_after = render_guide_preview(ws, "no_ir", out_name="after")
    assert Path(prev_after["path"]).read_bytes() == bytes_before

    # LC-21: invalid scale/camera/pose leaves no partial dir and returns VALIDATION_ERROR; retry with same name succeeds
    with pytest.raises(LoomCastError) as bad_scale:
        project_guides(ws, "base_female", scene, [320, 400], "retry_me", scale=5)
    assert bad_scale.value.code == VALIDATION_ERROR
    assert not (ws.projections_dir / "retry_me").exists()

    with pytest.raises(LoomCastError) as bad_cam:
        project_guides(ws, "base_female", {"version": 1, "model": "portrait", "pose": {}}, [320, 400], "retry_cam")
    assert bad_cam.value.code == VALIDATION_ERROR
    assert not (ws.projections_dir / "retry_cam").exists()

    with pytest.raises(LoomCastError) as bad_pose:
        project_guides(ws, "base_female", {"version": 1, "model": "portrait", "pose": None, "camera": scene["camera"]}, [320, 400], "retry_pose")
    assert bad_pose.value.code == VALIDATION_ERROR
    assert not (ws.projections_dir / "retry_pose").exists()

    ok_retry = project_guides(ws, "base_female", scene, [320, 400], "retry_me", formats=["svg_layered"], scale=1)
    assert Path(ok_retry["out_dir"]).is_dir()
