"""User preset thumbnail card panel for saving, filtering, pinning, renaming, and applying presets."""
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..services.presets_service import (
    preset_delete,
    preset_get,
    preset_list,
    preset_save,
    preset_update,
)
from ..stage.state import StageManager
from ..workspace import Workspace
from .i18n import caption, display, notice, placeholder, refresh_captions, refresh_choices, tooltip, tr

SCOPE_LABELS = {
    "camera_only": "Camera only",
    "camera_and_pose": "Camera + pose",
    "full": "Full scene",
}


class PresetsPanel(QWidget):
    """Scrollable preset manager synced with workspace/presets/ and StageManager."""

    toastRequested = Signal(str)

    def __init__(self, workspace: Workspace, manager: StageManager, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.manager = manager

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        # Save form
        save_box = QFrame()
        save_box.setObjectName("SectionCard")
        s_lay = QVBoxLayout(save_box)
        s_lay.setContentsMargins(8, 8, 8, 8)
        s_lay.setSpacing(5)
        title = caption(QLabel("Save a preset"))
        title.setObjectName("SectionTitle")
        s_lay.addWidget(title)

        row1 = QHBoxLayout()
        row1.setSpacing(4)
        self.name_edit = QLineEdit()
        placeholder(self.name_edit, "Preset name (e.g. Low 3/4)")
        self.scope_combo = QComboBox()
        for key, label in SCOPE_LABELS.items():
            self.scope_combo.addItem(label, key)
        self.scope_combo.setCurrentIndex(2)
        row1.addWidget(self.name_edit, 1)
        row1.addWidget(self.scope_combo)
        s_lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(4)
        self.desc_edit = QLineEdit()
        placeholder(self.desc_edit, "Note (optional)")
        self.save_btn = caption(QPushButton("Save"))
        self.save_btn.setObjectName("PrimaryBtn")
        self.save_btn.clicked.connect(self._save_current)
        row2.addWidget(self.desc_edit, 1)
        row2.addWidget(self.save_btn)
        s_lay.addLayout(row2)
        root.addWidget(save_box)

        # Filter bar
        f_row = QHBoxLayout()
        f_row.setSpacing(4)
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("All types", "all")
        for key, label in SCOPE_LABELS.items():
            self.filter_combo.addItem(label, key)
        self.filter_combo.currentIndexChanged.connect(self.refresh)
        self.pinned_chk = caption(QCheckBox("Favorites"))
        self.pinned_chk.toggled.connect(self.refresh)
        f_row.addWidget(self.filter_combo, 1)
        f_row.addWidget(self.pinned_chk)
        root.addLayout(f_row)

        # Card scroll list
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.cards_container = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 0, 2, 0)
        self.cards_layout.setSpacing(6)
        self.cards_layout.addStretch(1)
        self.scroll.setWidget(self.cards_container)
        root.addWidget(self.scroll, 1)

        self.refresh()

    def refresh_language(self) -> None:
        refresh_choices(self.scope_combo, SCOPE_LABELS)
        refresh_choices(self.filter_combo, {"all": "All types", **SCOPE_LABELS})
        self.refresh()

    def _clear_cards(self) -> None:
        while self.cards_layout.count() > 1:
            item = self.cards_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def refresh(self) -> None:
        self._clear_cards()
        scope = self.filter_combo.currentData() or "all"
        pinned_only = self.pinned_chk.isChecked()
        try:
            items = preset_list(self.workspace, scope=scope, pinned_only=pinned_only)
        except Exception:
            items = []
        if not items:
            empty = caption(QLabel("No presets yet. Set the camera and save a preset above."))
            empty.setObjectName("MutedText")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            self.cards_layout.insertWidget(0, empty)
            refresh_captions(empty)
            return
        for idx, meta in enumerate(items):
            card = self._build_card(meta)
            self.cards_layout.insertWidget(idx, card)
            refresh_captions(card)

    def _build_card(self, meta: dict) -> QFrame:
        card = QFrame()
        card.setObjectName("PresetCard")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(7)

        if meta.get("corrupted"):
            info = QVBoxLayout()
            info.setSpacing(2)
            name_lbl = QLabel(f"⚠ {meta['name']}")
            name_lbl.setStyleSheet("font-weight: 600; color: #F59E0B;")
            err_lbl = QLabel(meta.get("description", "Invalid preset file"))
            err_lbl.setObjectName("MutedText")
            err_lbl.setWordWrap(True)
            del_btn = caption(QPushButton("Delete"))
            del_btn.setObjectName("DangerBtn")
            del_btn.setFixedHeight(22)
            del_btn.clicked.connect(lambda _, n=meta["name"]: self._delete_preset(n))
            info.addWidget(name_lbl)
            info.addWidget(err_lbl)
            info.addWidget(del_btn, alignment=Qt.AlignmentFlag.AlignLeft)
            lay.addLayout(info, 1)
            return card

        thumb = QLabel()
        thumb.setFixedSize(46, 56)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb.setStyleSheet("background: rgba(12,14,18,180); border-radius: 4px;")
        tpath = meta.get("thumbnail_path")
        if tpath and Path(tpath).is_file():
            pix = QPixmap(tpath)
            if not pix.isNull():
                thumb.setPixmap(
                    pix.scaled(
                        thumb.size(),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
        else:
            thumb.setText(tr(self, "No image"))
            thumb.setObjectName("MutedText")
        lay.addWidget(thumb)

        info = QVBoxLayout()
        info.setSpacing(2)
        name_lbl = QLabel(("★ " if meta.get("pinned") else "") + meta["name"])
        name_lbl.setStyleSheet("font-weight: 600;")
        scope_txt = SCOPE_LABELS.get(meta["scope"], meta["scope"])
        summ = meta.get("summary", {})
        parts = [tr(self, scope_txt)]
        if summ.get("lens"):
            parts.append(display(self, str(summ["lens"])))
        if summ.get("yaw") is not None:
            parts.append(f"Y{summ['yaw']:.0f}°")
        if summ.get("pitch") is not None:
            parts.append(f"P{summ['pitch']:.0f}°")
        sub_lbl = QLabel(" · ".join(parts))
        sub_lbl.setObjectName("MutedText")
        info.addWidget(name_lbl)
        info.addWidget(sub_lbl)

        btns = QGridLayout()
        btns.setSpacing(3)
        pname = meta["name"]
        pscope = meta["scope"]

        apply_btn = caption(QPushButton("Apply"))
        apply_btn.setObjectName("PrimaryBtn")
        apply_btn.setFixedHeight(22)
        apply_btn.clicked.connect(lambda _, n=pname: self._apply_preset(n))

        pin_btn = QPushButton(tr(self, "Unpin") if meta.get("pinned") else "☆")
        tooltip(pin_btn, "Pin favorite")
        pin_btn.setFixedHeight(22)
        pin_btn.clicked.connect(lambda _, n=pname, cur=bool(meta.get("pinned")): self._toggle_pin(n, cur))

        upd_btn = caption(QPushButton("Replace"))
        tooltip(upd_btn, "Replace this preset with the current state")
        upd_btn.setFixedHeight(22)
        upd_btn.clicked.connect(lambda _, n=pname, sc=pscope: self._overwrite_preset(n, sc))

        ren_btn = caption(QPushButton("Rename"))
        ren_btn.setFixedHeight(22)
        ren_btn.clicked.connect(lambda _, n=pname: self._rename_preset(n))

        del_btn = caption(QPushButton("Delete"))
        del_btn.setObjectName("DangerBtn")
        del_btn.setFixedHeight(22)
        del_btn.clicked.connect(lambda _, n=pname: self._delete_preset(n))

        for i, b in enumerate((apply_btn, pin_btn, upd_btn, ren_btn, del_btn)):
            btns.addWidget(b, i // 3, i % 3)
        name_lbl.setWordWrap(True)
        sub_lbl.setWordWrap(True)
        info.addLayout(btns)
        lay.addLayout(info, 1)
        return card

    def _save_current(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            self.toastRequested.emit("Enter a preset name first")
            return
        scope = self.scope_combo.currentData()
        try:
            data = self.manager.extract_preset_data(scope)
            thumb = self.manager.render_thumbnail_bytes(self.workspace)
            preset_save(
                self.workspace,
                name,
                scope,
                data,
                overwrite=False,
                description=self.desc_edit.text().strip(),
                thumbnail_bytes=thumb,
            )
            self.name_edit.clear()
            self.desc_edit.clear()
            self.refresh()
            self.toastRequested.emit(f"Saved preset “{name}”")
        except Exception as exc:
            self.toastRequested.emit(f"Save failed. {exc}")

    def _apply_preset(self, name: str) -> None:
        try:
            rec = preset_get(self.workspace, name)
            self.manager.apply_preset(self.workspace, rec, source="preset")
            self.toastRequested.emit(f"Applied preset “{name}”")
        except Exception as exc:
            self.toastRequested.emit(f"Cannot apply preset. {exc}")

    def _toggle_pin(self, name: str, current: bool) -> None:
        try:
            preset_update(self.workspace, name, pinned=not current)
            self.refresh()
        except Exception as exc:
            self.toastRequested.emit(f"Cannot update favorite. {exc}")

    def _overwrite_preset(self, name: str, scope: str) -> None:
        try:
            data = self.manager.extract_preset_data(scope)
            thumb = self.manager.render_thumbnail_bytes(self.workspace)
            preset_save(self.workspace, name, scope, data, overwrite=True, thumbnail_bytes=thumb)
            self.refresh()
            self.toastRequested.emit(f"Replaced “{name}”")
        except Exception as exc:
            self.toastRequested.emit(f"Cannot replace preset. {exc}")

    def _rename_preset(self, name: str) -> None:
        dialog = QInputDialog(self)
        dialog.setWindowTitle(tr(self, "Rename preset"))
        dialog.setLabelText(tr(self, "New name"))
        dialog.setTextValue(name)
        dialog.setOkButtonText(tr(self, "OK"))
        dialog.setCancelButtonText(tr(self, "Cancel"))
        ok = dialog.exec()
        new_name = dialog.textValue()
        if not ok or not new_name.strip() or new_name.strip() == name:
            return
        try:
            preset_update(self.workspace, name, new_name=new_name.strip())
            self.refresh()
            self.toastRequested.emit(f"Renamed to “{new_name.strip()}”")
        except Exception as exc:
            self.toastRequested.emit(f"Rename failed. {exc}")

    def _delete_preset(self, name: str) -> None:
        dialog = QMessageBox(self)
        dialog.setWindowTitle(tr(self, "Delete preset"))
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(notice(self, f"Delete preset “{name}”?"))
        yes = dialog.addButton(tr(self, "Delete"), QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton(tr(self, "Cancel"), QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        if dialog.clickedButton() != yes:
            return
        try:
            preset_delete(self.workspace, name)
            self.refresh()
            self.toastRequested.emit(f"Deleted preset “{name}”")
        except Exception as exc:
            self.toastRequested.emit(f"Delete failed. {exc}")
