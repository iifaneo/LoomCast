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

SCOPE_LABELS = {
    "camera_only": "仅镜头",
    "camera_and_pose": "镜头+姿态",
    "full": "完整方案",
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
        title = QLabel("保存当前预设")
        title.setObjectName("SectionTitle")
        s_lay.addWidget(title)

        row1 = QHBoxLayout()
        row1.setSpacing(4)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("预设名称（如：微仰3/4）")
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
        self.desc_edit.setPlaceholderText("备注（可选）")
        self.save_btn = QPushButton("保存")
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
        self.filter_combo.addItem("全部类型", "all")
        for key, label in SCOPE_LABELS.items():
            self.filter_combo.addItem(label, key)
        self.filter_combo.currentIndexChanged.connect(self.refresh)
        self.pinned_chk = QCheckBox("仅收藏")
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
            empty = QLabel("暂无预设，调整好角度后在上方保存。")
            empty.setObjectName("MutedText")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            self.cards_layout.insertWidget(0, empty)
            return
        for idx, meta in enumerate(items):
            self.cards_layout.insertWidget(idx, self._build_card(meta))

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
            err_lbl = QLabel(meta.get("description", "预设文件已损坏"))
            err_lbl.setObjectName("MutedText")
            err_lbl.setWordWrap(True)
            del_btn = QPushButton("删")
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
            thumb.setText("无图")
            thumb.setObjectName("MutedText")
        lay.addWidget(thumb)

        info = QVBoxLayout()
        info.setSpacing(2)
        name_lbl = QLabel(("★ " if meta.get("pinned") else "") + meta["name"])
        name_lbl.setStyleSheet("font-weight: 600;")
        scope_txt = SCOPE_LABELS.get(meta["scope"], meta["scope"])
        summ = meta.get("summary", {})
        parts = [scope_txt]
        if summ.get("lens"):
            parts.append(str(summ["lens"]))
        if summ.get("yaw") is not None:
            parts.append(f"Y{summ['yaw']:.0f}°")
        if summ.get("pitch") is not None:
            parts.append(f"P{summ['pitch']:.0f}°")
        sub_lbl = QLabel(" · ".join(parts))
        sub_lbl.setObjectName("MutedText")
        info.addWidget(name_lbl)
        info.addWidget(sub_lbl)

        btns = QHBoxLayout()
        btns.setSpacing(3)
        pname = meta["name"]
        pscope = meta["scope"]

        apply_btn = QPushButton("应用")
        apply_btn.setObjectName("PrimaryBtn")
        apply_btn.setFixedHeight(22)
        apply_btn.clicked.connect(lambda _, n=pname: self._apply_preset(n))

        pin_btn = QPushButton("取消星标" if meta.get("pinned") else "☆")
        pin_btn.setToolTip("置顶收藏")
        pin_btn.setFixedHeight(22)
        pin_btn.clicked.connect(lambda _, n=pname, cur=bool(meta.get("pinned")): self._toggle_pin(n, cur))

        upd_btn = QPushButton("覆盖")
        upd_btn.setToolTip("用当前状态覆盖此预设")
        upd_btn.setFixedHeight(22)
        upd_btn.clicked.connect(lambda _, n=pname, sc=pscope: self._overwrite_preset(n, sc))

        ren_btn = QPushButton("改名")
        ren_btn.setFixedHeight(22)
        ren_btn.clicked.connect(lambda _, n=pname: self._rename_preset(n))

        del_btn = QPushButton("删")
        del_btn.setObjectName("DangerBtn")
        del_btn.setFixedHeight(22)
        del_btn.clicked.connect(lambda _, n=pname: self._delete_preset(n))

        for b in (apply_btn, pin_btn, upd_btn, ren_btn, del_btn):
            btns.addWidget(b)
        btns.addStretch(1)
        info.addLayout(btns)
        lay.addLayout(info, 1)
        return card

    def _save_current(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            self.toastRequested.emit("请先输入预设名称")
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
            self.toastRequested.emit(f"已保存预设「{name}」")
        except Exception as exc:
            self.toastRequested.emit(f"保存失败: {exc}")

    def _apply_preset(self, name: str) -> None:
        try:
            rec = preset_get(self.workspace, name)
            self.manager.apply_preset(self.workspace, rec, source="preset")
            self.toastRequested.emit(f"已应用预设「{name}」")
        except Exception as exc:
            self.toastRequested.emit(f"应用失败: {exc}")

    def _toggle_pin(self, name: str, current: bool) -> None:
        try:
            preset_update(self.workspace, name, pinned=not current)
            self.refresh()
        except Exception as exc:
            self.toastRequested.emit(f"收藏更新失败: {exc}")

    def _overwrite_preset(self, name: str, scope: str) -> None:
        try:
            data = self.manager.extract_preset_data(scope)
            thumb = self.manager.render_thumbnail_bytes(self.workspace)
            preset_save(self.workspace, name, scope, data, overwrite=True, thumbnail_bytes=thumb)
            self.refresh()
            self.toastRequested.emit(f"已覆盖更新「{name}」")
        except Exception as exc:
            self.toastRequested.emit(f"覆盖更新失败: {exc}")

    def _rename_preset(self, name: str) -> None:
        new_name, ok = QInputDialog.getText(self, "重命名预设", "新名称：", text=name)
        if not ok or not new_name.strip() or new_name.strip() == name:
            return
        try:
            preset_update(self.workspace, name, new_name=new_name.strip())
            self.refresh()
            self.toastRequested.emit(f"已重命名为「{new_name.strip()}」")
        except Exception as exc:
            self.toastRequested.emit(f"重命名失败: {exc}")

    def _delete_preset(self, name: str) -> None:
        reply = QMessageBox.question(
            self,
            "删除预设",
            f"确定删除预设「{name}」吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            preset_delete(self.workspace, name)
            self.refresh()
            self.toastRequested.emit(f"已删除预设「{name}」")
        except Exception as exc:
            self.toastRequested.emit(f"删除失败: {exc}")
