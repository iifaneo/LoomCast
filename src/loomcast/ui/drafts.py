"""Transient controls that must outlive a portable editor attachment.

The canvas carries the JSON text verbatim, preserving the order of user pins.
Only restore a panel when the user actually opens it. In particular, neither
the underlay nor any widget or thumbnail is retained by the resident window.
"""
from __future__ import annotations

from ..stage.calculation import format_summary
from .i18n import select, selection


def collect(window) -> dict:
    drafts = dict(window._drafts)
    hud = window._hud
    if hud is not None:
        presets = hud.presets_panel
        drafts["hud"] = dict(
            tab=hud.tabs.currentIndex(), pens=hud.pen_toggle_btn.isChecked(),
            linked=hud.link_eyes_chk.isChecked(), solo=hud._solo_layer,
            visibility=hud._pre_solo_visibility, name=presets.name_edit.text(),
            description=presets.desc_edit.text(), scope=presets.scope_combo.currentIndex(),
            filter=presets.filter_combo.currentIndex(), pinned=presets.pinned_chk.isChecked(),
        )
    bar = window._export_bar
    if bar is not None:
        drafts["export"] = dict(
            formats=[k for k, v in bar.fmt_checks.items() if v.isChecked()],
            scale=bar.scale_combo.currentIndex(), transparent=bar.transparent_chk.isChecked(),
        )
    panel = window._calibration_panel
    if panel is not None:
        drafts["calibration"] = dict(
            views=panel._views, index=panel._current_idx, last_result=panel._last_result,
            signature=panel._last_fit_sig, candidate=panel._candidate_dna,
            visible=panel.ref_vis_chk.isChecked(), opacity=panel.ref_op_slider.value(),
            landmark=selection(panel.pin_name_combo), group=panel.pin_group_combo.currentIndex(),
            sigma=panel.sigma_spin.value(), row=panel.pins_list.currentRow(),
            preset=panel.adjust_preset_combo.currentIndex(), adjust=panel.adjust_edit.toPlainText(),
            preview=panel.preview_chk.isChecked(), summary=(format_summary(panel._last_result) if panel._last_result else panel.result_box.toPlainText()),
            dest=panel.dest_edit.text(), suggestion=panel._suggestion,
        )
    return drafts


def restore_hud(hud, data):
    hud.tabs.setCurrentIndex(data["tab"])
    hud.pen_toggle_btn.setChecked(data["pens"])
    hud.link_eyes_chk.setChecked(data["linked"])
    hud._solo_layer = data["solo"]
    hud._pre_solo_visibility = data["visibility"]
    presets = hud.presets_panel
    presets.name_edit.setText(data["name"])
    presets.desc_edit.setText(data["description"])
    presets.scope_combo.setCurrentIndex(data["scope"])
    presets.filter_combo.setCurrentIndex(data["filter"])
    presets.pinned_chk.setChecked(data["pinned"])


def restore_export(bar, data):
    for key, check in bar.fmt_checks.items():
        check.setChecked(key in data["formats"])
    bar.scale_combo.setCurrentIndex(data["scale"])
    bar.transparent_chk.setChecked(data["transparent"])


def restore_calibration(panel, data):
    panel._views = data["views"]
    panel._current_idx = data["index"]
    panel._refresh_view_combo()
    panel._refresh_pins_list()
    panel.ref_vis_chk.setChecked(data["visible"])
    panel.ref_op_slider.setValue(data["opacity"])
    select(panel.pin_name_combo, data["landmark"])
    panel.pin_group_combo.setCurrentIndex(data["group"])
    panel.sigma_spin.setValue(data["sigma"])
    panel.pins_list.setCurrentRow(data["row"])
    # Set controls before the fit, as changing the input normally invalidates it.
    panel.adjust_preset_combo.setCurrentIndex(data["preset"])
    panel.adjust_edit.setPlainText(data["adjust"])
    panel.preview_chk.setChecked(data["preview"])
    panel.result_box.setPlainText(data["summary"])
    panel.dest_edit.setText(data["dest"])
    panel._suggestion = data["suggestion"]
    panel._last_result = data["last_result"]
    panel._candidate_dna = data["candidate"]
    panel._last_fit_sig = tuple(data["signature"]) if data["signature"] else None
