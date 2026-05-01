import json
import os
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QEvent, QUrl, QRect, QSize, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QGuiApplication,
    QImageReader,
    QKeySequence,
    QPainter,
    QPixmap,
    QTextCharFormat,
    QTextCursor,
    QDesktopServices,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QCheckBox,
)


def _state_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    d = Path(base) / "BianLiTieQt"
    d.mkdir(parents=True, exist_ok=True)
    return d / "state.json"


@dataclass
class AppState:
    html: str = ""
    topmost: bool = True
    geometry_hex: str | None = None
    theme: str = "清爽"
    background_image: str | None = None
    assets_auto_background: bool = True
    edge_hide: bool = False


def _load_state() -> AppState:
    p = _state_path()
    try:
        if not p.exists():
            return AppState()
        data = json.loads(p.read_text(encoding="utf-8"))
        return AppState(
            html=str(data.get("html", "")),
            topmost=bool(data.get("topmost", True)),
            geometry_hex=data.get("geometry_hex") if isinstance(data.get("geometry_hex"), str) else None,
            theme=str(data.get("theme", "清爽")),
            background_image=data.get("background_image") if isinstance(data.get("background_image"), str) else None,
            assets_auto_background=bool(data.get("assets_auto_background", True)),
            edge_hide=bool(data.get("edge_hide", False)),
        )
    except Exception:
        return AppState()


def _atomic_write(path: Path, content: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    if path.exists():
        try:
            path.unlink()
        except Exception:
            pass
    tmp.replace(path)


class BackgroundWidget(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._pixmap: QPixmap | None = None
        self._pixmap_path: str | None = None
        self._veil_alpha = 0.18
        self._dim = 0.86
        self._contrast = 1.0
        self._cached_size: QSize | None = None
        self._cached_scaled: QPixmap | None = None
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(90)
        self._resize_timer.timeout.connect(self._rebuild_cache)

    def set_theme_params(self, veil_alpha: float, dim: float, contrast: float) -> None:
        self._veil_alpha = float(veil_alpha)
        self._dim = float(dim)
        self._contrast = float(contrast)
        self._cached_size = None
        self._cached_scaled = None
        self.update()

    def set_background_image(self, path: str | None) -> None:
        self._pixmap = None
        self._pixmap_path = None
        self._cached_size = None
        self._cached_scaled = None

        if not path:
            self.update()
            return

        if not os.path.exists(path):
            self.update()
            return

        reader = QImageReader(path)
        reader.setAutoTransform(True)
        img = reader.read()
        if img.isNull():
            self.update()
            return
        pm = QPixmap.fromImage(img)
        self._pixmap = pm
        self._pixmap_path = path
        self._schedule_cache_rebuild()

    def background_path(self) -> str | None:
        return self._pixmap_path

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._schedule_cache_rebuild()

    def _schedule_cache_rebuild(self) -> None:
        if self._pixmap is None:
            return
        self._resize_timer.start()

    def _rebuild_cache(self) -> None:
        if self._pixmap is None:
            self._cached_scaled = None
            self._cached_size = None
            self.update()
            return

        target = self.size()
        if target.width() <= 0 or target.height() <= 0:
            return
        if self._cached_size == target and self._cached_scaled is not None:
            return

        src = self._pixmap
        # Keep aspect ratio by expanding (cover) then crop.
        scaled = src.scaled(target, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        # Center crop to target
        x = max(0, (scaled.width() - target.width()) // 2)
        y = max(0, (scaled.height() - target.height()) // 2)
        cropped = scaled.copy(QRect(x, y, target.width(), target.height()))

        self._cached_scaled = cropped
        self._cached_size = target
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        # Base fill (theme background)
        painter.fillRect(self.rect(), self.palette().window())

        if self._cached_scaled is None:
            return

        painter.drawPixmap(0, 0, self._cached_scaled)

        # White veil for readability
        if self._veil_alpha > 0:
            alpha = int(max(0, min(1, self._veil_alpha)) * 255)
            painter.fillRect(self.rect(), QColor(255, 255, 255, alpha))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("便利贴")
        self.setMinimumSize(320, 260)

        self._assets_dir = (Path(__file__).resolve().parent / "assets")
        self._assets_dir.mkdir(parents=True, exist_ok=True)

        self.state_path = _state_path()
        self.state = _load_state()

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(450)
        self._save_timer.timeout.connect(self._save_now)

        self._assets_rescan_timer = QTimer(self)
        self._assets_rescan_timer.setSingleShot(True)
        self._assets_rescan_timer.setInterval(250)
        self._assets_rescan_timer.timeout.connect(self._apply_assets_background)

        self._assets_watcher = QFileSystemWatcher(self)
        path_str = str(self._assets_dir)
        if path_str:
            self._assets_watcher.addPath(path_str)
            self._assets_watcher.directoryChanged.connect(self._on_assets_dir_changed)

        self._themes = self._build_themes()

        self._edge_hide_enabled = bool(self.state.edge_hide)
        self._edge_hidden = False
        self._edge_hide_side: str | None = None  # "left" | "right"
        self._edge_hide_reveal_px = 12
        self._edge_hide_threshold_px = 18

        self._edge_hide_move_timer = QTimer(self)
        self._edge_hide_move_timer.setSingleShot(True)
        self._edge_hide_move_timer.setInterval(180)
        self._edge_hide_move_timer.timeout.connect(self._maybe_hide_to_edge)

        self._bg = BackgroundWidget()
        self._bg.setAutoFillBackground(True)
        self.setCentralWidget(self._bg)

        self._content = QWidget()
        self._content.setAttribute(Qt.WA_TranslucentBackground, True)

        root_layout = QVBoxLayout(self._bg)
        root_layout.setContentsMargins(14, 14, 14, 14)
        root_layout.setSpacing(10)
        root_layout.addWidget(self._content)

        self._build_ui()
        self._apply_state()
        self._apply_theme(self.state.theme, save=False)

        # Track mouse enter/leave for edge hide behavior
        self.installEventFilter(self)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self._content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # Top bar (row 1)
        top = QHBoxLayout()
        top.setSpacing(8)

        title = QLabel("便利贴")
        title.setFont(QFont("Segoe UI", 12, QFont.Weight.DemiBold))
        title.setStyleSheet("color: #111827;")
        top.addWidget(title)

        top.addStretch(1)

        self.theme_box = QComboBox()
        self.theme_box.addItems(list(self._themes.keys()))
        self.theme_box.setFixedWidth(110)
        self.theme_box.currentTextChanged.connect(lambda t: self._apply_theme(t, save=True))
        top.addWidget(self.theme_box)

        self.topmost_btn = QToolButton()
        self.topmost_btn.setText("置顶")
        self.topmost_btn.setCheckable(True)
        self.topmost_btn.toggled.connect(self._set_topmost)
        top.addWidget(self.topmost_btn)

        self.edge_hide_btn = QToolButton()
        self.edge_hide_btn.setText("贴边收起")
        self.edge_hide_btn.setCheckable(True)
        self.edge_hide_btn.toggled.connect(self._set_edge_hide)
        top.addWidget(self.edge_hide_btn)

        self.bg_btn = QPushButton("背景图…")
        self.bg_btn.clicked.connect(self._pick_background)
        top.addWidget(self.bg_btn)

        self.open_assets_btn = QPushButton("打开图片文件夹")
        self.open_assets_btn.clicked.connect(self._open_assets_folder)
        top.addWidget(self.open_assets_btn)

        layout.addLayout(top)

        # Top bar (row 2) - keep lengths visually balanced
        top2 = QHBoxLayout()
        top2.setSpacing(8)

        self.assets_auto_cb = QCheckBox("文件夹自动（读取 assets）")
        self.assets_auto_cb.setChecked(True)
        self.assets_auto_cb.toggled.connect(self._set_assets_auto)
        top2.addWidget(self.assets_auto_cb)

        top2.addStretch(1)

        self.clear_bg_btn = QPushButton("清除背景")
        self.clear_bg_btn.clicked.connect(self._clear_background)
        self.clear_bg_btn.setMinimumWidth(110)
        top2.addWidget(self.clear_bg_btn)

        layout.addLayout(top2)

        # Formatting bar
        fmt = QHBoxLayout()
        fmt.setSpacing(8)

        fmt.addWidget(QLabel("底色"))

        def mk_color_btn(name: str, color: str) -> QPushButton:
            b = QPushButton(name)
            b.setFixedWidth(36)
            b.setStyleSheet(
                f"QPushButton{{background:{color}; border:1px solid rgba(0,0,0,0.12); border-radius:6px;}}"
                "QPushButton:pressed{border:1px solid rgba(0,0,0,0.28);}"
            )
            b.clicked.connect(lambda: self._apply_highlight(QColor(color)))
            return b

        fmt.addWidget(mk_color_btn("黄", "#FFF59D"))
        fmt.addWidget(mk_color_btn("绿", "#C8E6C9"))
        fmt.addWidget(mk_color_btn("粉", "#F8BBD0"))
        fmt.addWidget(mk_color_btn("蓝", "#BBDEFB"))

        self.clear_hl_btn = QPushButton("清除底色")
        self.clear_hl_btn.clicked.connect(self._clear_highlight)
        fmt.addWidget(self.clear_hl_btn)

        self.underline_btn = QPushButton("下划线")
        self.underline_btn.clicked.connect(self._toggle_underline)
        fmt.addWidget(self.underline_btn)

        fmt.addStretch(1)
        layout.addLayout(fmt)

        # Editor "card"
        card = QFrame()
        card.setObjectName("card")
        card.setFrameShape(QFrame.NoFrame)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(12, 12, 12, 12)

        self.editor = QTextEdit()
        self.editor.setAcceptRichText(True)
        self.editor.setFont(QFont("Segoe UI", 11))
        self.editor.textChanged.connect(self._schedule_save)
        card_layout.addWidget(self.editor)

        layout.addWidget(card, 1)

        # Status
        self.status = QLabel("自动保存已开启")
        self.status.setStyleSheet("color: rgba(17,24,39,0.55);")
        layout.addWidget(self.status)

        self._apply_styles()

        # Shortcuts
        underline_action = QAction(self)
        underline_action.setShortcut(QKeySequence("Ctrl+U"))
        underline_action.triggered.connect(self._toggle_underline)
        self.addAction(underline_action)

    def _apply_styles(self) -> None:
        # Card and controls styling
        self._content.setStyleSheet(
            """
            QWidget {
              color: #111827;
            }
            QComboBox, QToolButton, QPushButton {
              padding: 6px 10px;
              border-radius: 8px;
              border: 1px solid rgba(17,24,39,0.12);
              background: rgba(255,255,255,0.78);
            }
            QToolButton:checked {
              background: rgba(37, 99, 235, 0.16);
              border: 1px solid rgba(37, 99, 235, 0.35);
            }
            QPushButton:hover, QToolButton:hover, QComboBox:hover {
              border: 1px solid rgba(17,24,39,0.22);
            }
            QFrame#card {
              background: rgba(255,255,255,0.86);
              border: 1px solid rgba(17,24,39,0.10);
              border-radius: 14px;
            }
            QTextEdit {
              background: transparent;
              border: none;
              selection-background-color: rgba(37,99,235,0.22);
            }
            """
        )

    def _build_themes(self) -> dict[str, dict]:
        return {
            "清爽": {"veil": 0.18, "dim": 0.86, "contrast": 1.00},
            "暖黄便签": {"veil": 0.10, "dim": 0.92, "contrast": 1.00},
            "夜间": {"veil": 0.06, "dim": 0.72, "contrast": 1.05},
            "动漫橙": {"veil": 0.14, "dim": 0.86, "contrast": 1.00},
        }

    def _apply_theme(self, name: str, save: bool) -> None:
        if name not in self._themes:
            name = "清爽"
        self.theme_box.blockSignals(True)
        self.theme_box.setCurrentText(name)
        self.theme_box.blockSignals(False)

        p = self._themes[name]
        self._bg.set_theme_params(veil_alpha=p["veil"], dim=p["dim"], contrast=p["contrast"])

        # Night theme: tune text/icon colors via stylesheet swap
        if name == "夜间":
            self._content.setStyleSheet(
                """
                QWidget { color: #E5E7EB; }
                QComboBox, QToolButton, QPushButton {
                  padding: 6px 10px;
                  border-radius: 8px;
                  border: 1px solid rgba(229,231,235,0.18);
                  background: rgba(17,24,39,0.78);
                  color: #E5E7EB;
                }
                QToolButton:checked {
                  background: rgba(96, 165, 250, 0.20);
                  border: 1px solid rgba(96, 165, 250, 0.35);
                }
                QFrame#card {
                  background: rgba(17,24,39,0.86);
                  border: 1px solid rgba(229,231,235,0.14);
                  border-radius: 14px;
                }
                QTextEdit { background: transparent; border: none; color: #E5E7EB; }
                """
            )
            self.status.setStyleSheet("color: rgba(229,231,235,0.60);")
        else:
            self._apply_styles()
            self.status.setStyleSheet("color: rgba(17,24,39,0.55);")

        self.status.setText(f"已切换主题：{name}")
        if save:
            self._schedule_save()

    def _set_topmost(self, on: bool) -> None:
        flags = self.windowFlags()
        if on:
            flags |= Qt.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()  # required to apply new flags
        self._schedule_save()

    def _set_edge_hide(self, on: bool) -> None:
        self._edge_hide_enabled = bool(on)
        self.state.edge_hide = bool(on)
        if not on and self._edge_hidden:
            self._edge_hidden = False
            self._edge_hide_side = None
        self.status.setText("贴边收起已开启" if on else "贴边收起已关闭")
        self._schedule_save()

    def _schedule_edge_hide_check(self) -> None:
        if not self._edge_hide_enabled:
            return
        if self.isMaximized() or self.isFullScreen():
            return
        self._edge_hide_move_timer.start()

    def moveEvent(self, event) -> None:  # type: ignore[override]
        super().moveEvent(event)
        # While the user drags the window, keep it visible; hide after they stop.
        if self._edge_hidden:
            self._edge_hidden = False
            self._edge_hide_side = None
        self._schedule_edge_hide_check()

    def _maybe_hide_to_edge(self) -> None:
        if not self._edge_hide_enabled:
            return
        if self.isMaximized() or self.isFullScreen():
            return
        # Only auto-hide when not focused to reduce annoyance while typing.
        if self.isActiveWindow():
            return

        screen = self.screen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        geo = self.frameGeometry()

        left_gap = abs(geo.left() - avail.left())
        right_gap = abs(geo.right() - avail.right())

        if left_gap <= self._edge_hide_threshold_px:
            new_x = avail.left() - (geo.width() - self._edge_hide_reveal_px)
            self.move(new_x, geo.top())
            self._edge_hidden = True
            self._edge_hide_side = "left"
            self.status.setText("已贴边收起（左侧）")
            self._schedule_save()
            return

        if right_gap <= self._edge_hide_threshold_px:
            new_x = avail.right() - self._edge_hide_reveal_px - geo.width() + 1
            self.move(new_x, geo.top())
            self._edge_hidden = True
            self._edge_hide_side = "right"
            self.status.setText("已贴边收起（右侧）")
            self._schedule_save()
            return

    def _show_from_edge(self) -> None:
        if not self._edge_hidden:
            return
        screen = self.screen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        geo = self.frameGeometry()

        if self._edge_hide_side == "left":
            self.move(avail.left(), geo.top())
        elif self._edge_hide_side == "right":
            self.move(avail.right() - geo.width() + 1, geo.top())
        self._edge_hidden = False
        self._edge_hide_side = None
        self.status.setText("已展开")
        self._schedule_save()

    def eventFilter(self, obj, event) -> bool:  # type: ignore[override]
        if obj is self:
            if event.type() == QEvent.Enter:
                if self._edge_hide_enabled:
                    self._show_from_edge()
            elif event.type() == QEvent.Leave:
                # When mouse leaves, allow hiding after a short pause if near edge.
                self._schedule_edge_hide_check()
            elif event.type() == QEvent.WindowDeactivate:
                self._schedule_edge_hide_check()
        return super().eventFilter(obj, event)

    def _pick_background(self) -> None:
        # Make sure dialog appears in front even if topmost is enabled
        was_top = self.topmost_btn.isChecked()
        if was_top:
            self.topmost_btn.setChecked(False)
            QGuiApplication.processEvents()

        self.status.setText("正在选择背景图…")
        QGuiApplication.processEvents()

        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择背景图片",
            "",
            "Images (*.png *.jpg *.jpeg *.bmp *.gif);;All Files (*.*)",
        )

        if not path:
            self.status.setText("已取消选择背景图")
            if was_top:
                self.topmost_btn.setChecked(True)
            return

        self.assets_auto_cb.blockSignals(True)
        self.assets_auto_cb.setChecked(False)
        self.assets_auto_cb.blockSignals(False)
        self.state.assets_auto_background = False

        self._bg.set_background_image(path)
        if self._bg.background_path() == path:
            self.status.setText("背景图已更换（手动）")
            self.state.background_image = path
            self._schedule_save()
        else:
            QMessageBox.warning(self, "加载失败", "背景图加载失败，可能是文件损坏或格式不支持。")
            self.status.setText("背景图加载失败")

        if was_top:
            self.topmost_btn.setChecked(True)

    def _clear_background(self) -> None:
        self.assets_auto_cb.blockSignals(True)
        self.assets_auto_cb.setChecked(False)
        self.assets_auto_cb.blockSignals(False)
        self.state.assets_auto_background = False
        self._bg.set_background_image(None)
        self.state.background_image = None
        self.status.setText("背景已清除（如需自动读取 assets，请勾选「文件夹自动」）")
        self._schedule_save()

    def _open_assets_folder(self) -> None:
        try:
            self._assets_dir.mkdir(parents=True, exist_ok=True)
            ok = QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._assets_dir.resolve())))
            if ok:
                self.status.setText(f"已打开：{self._assets_dir}")
            else:
                self.status.setText("无法打开文件夹（系统不支持）")
        except Exception as e:
            self.status.setText(f"打开文件夹失败：{type(e).__name__}")

    def _set_assets_auto(self, on: bool) -> None:
        self.state.assets_auto_background = bool(on)
        if on:
            self._apply_assets_background()
            self.status.setText(f"已从文件夹自动选择背景：{self._assets_dir.name}")
        else:
            self.status.setText("已关闭文件夹自动背景")
        self._schedule_save()

    def _on_assets_dir_changed(self, _: str = "") -> None:
        if not self.assets_auto_cb.isChecked():
            return
        self._assets_rescan_timer.start()

    def _list_asset_images(self) -> list[Path]:
        exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
        skip_suffixes = {".txt", ".ini"}
        imgs: list[Path] = []
        for p in self._assets_dir.iterdir():
            if not p.is_file():
                continue
            suf = p.suffix.lower()
            if suf in skip_suffixes or p.name.lower() == "desktop.ini":
                continue
            if suf in exts:
                imgs.append(p)
        # Deterministic: sort by filename (case-insensitive)
        imgs.sort(key=lambda x: x.name.casefold())
        return imgs

    def _pick_assets_background_path(self) -> Path | None:
        imgs = self._list_asset_images()
        if not imgs:
            return None

        def find_by_stem(stem: str) -> Path | None:
            for ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
                for p in imgs:
                    if p.stem.casefold() == stem.casefold() and p.suffix.lower() == ext:
                        return p
            return None

        for stem in ("cover", "wallpaper", "bg", "background"):
            hit = find_by_stem(stem)
            if hit is not None:
                return hit

        return imgs[0]

    def _apply_assets_background(self) -> None:
        if not self.assets_auto_cb.isChecked():
            return
        pick = self._pick_assets_background_path()
        if pick is None:
            self._bg.set_background_image(None)
            self.state.background_image = None
            self.status.setText(f"assets 中没有图片：{self._assets_dir}")
            self._schedule_save()
            return
        path_str = str(pick)
        self._bg.set_background_image(path_str)
        if self._bg.background_path() == path_str:
            self.state.background_image = path_str
            self.status.setText(f"自动背景：{pick.name}")
            self._schedule_save()
        else:
            self.status.setText(f"自动背景加载失败：{pick.name}")

    def _merge_char_format(self, fmt: QTextCharFormat) -> None:
        cursor = self.editor.textCursor()
        if not cursor.hasSelection():
            self.status.setText("请先选中要修改的文字")
            return
        cursor.mergeCharFormat(fmt)
        self.editor.mergeCurrentCharFormat(fmt)
        self._schedule_save()

    def _apply_highlight(self, color: QColor) -> None:
        fmt = QTextCharFormat()
        fmt.setBackground(color)
        self._merge_char_format(fmt)
        self.status.setText("已修改底色")

    def _clear_highlight(self) -> None:
        fmt = QTextCharFormat()
        fmt.setBackground(Qt.transparent)
        self._merge_char_format(fmt)
        self.status.setText("已清除底色")

    def _toggle_underline(self) -> None:
        cursor = self.editor.textCursor()
        if not cursor.hasSelection():
            self.status.setText("请先选中要划线的文字")
            return

        # Check whether selection is mostly underlined
        cur = QTextCursor(cursor)
        cur.setPosition(cursor.selectionStart())
        any_underlined = False
        while cur.position() < cursor.selectionEnd():
            f = cur.charFormat()
            if f.fontUnderline():
                any_underlined = True
                break
            cur.movePosition(QTextCursor.NextCharacter)

        fmt = QTextCharFormat()
        fmt.setFontUnderline(not any_underlined)
        self._merge_char_format(fmt)
        self.status.setText("已切换下划线")

    def _apply_state(self) -> None:
        # editor content
        if self.state.html:
            self.editor.setHtml(self.state.html)
        else:
            self.editor.setPlainText("")

        # theme + topmost
        self.topmost_btn.setChecked(bool(self.state.topmost))
        self.edge_hide_btn.setChecked(bool(self.state.edge_hide))

        # window geometry
        if self.state.geometry_hex:
            try:
                self.restoreGeometry(bytes.fromhex(self.state.geometry_hex))
            except Exception:
                pass

        # background / assets auto
        self.assets_auto_cb.blockSignals(True)
        self.assets_auto_cb.setChecked(bool(self.state.assets_auto_background))
        self.assets_auto_cb.blockSignals(False)

        if bool(self.state.assets_auto_background):
            self._apply_assets_background()
        elif self.state.background_image:
            self._bg.set_background_image(self.state.background_image)

        # watcher path (handles folder recreated)
        if path_str := str(self._assets_dir):
            if path_str not in self._assets_watcher.directories():
                self._assets_watcher.addPath(path_str)

    def _schedule_save(self) -> None:
        self._save_timer.start()

    def _save_now(self) -> None:
        st = AppState(
            html=self.editor.toHtml(),
            topmost=self.topmost_btn.isChecked(),
            geometry_hex=self.saveGeometry().toHex().data().decode("ascii"),
            theme=self.theme_box.currentText() or "清爽",
            background_image=self._bg.background_path(),
            assets_auto_background=self.assets_auto_cb.isChecked(),
            edge_hide=self.edge_hide_btn.isChecked(),
        )
        payload = json.dumps(asdict(st), ensure_ascii=False, indent=2)
        try:
            _atomic_write(self.state_path, payload)
            self.state = st
            self.status.setText(f"已保存 {time.strftime('%H:%M:%S')}")
        except Exception:
            self.status.setText("保存失败（请检查权限）")

    def closeEvent(self, event) -> None:  # type: ignore[override]
        try:
            self._save_now()
        finally:
            super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

