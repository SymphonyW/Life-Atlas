from __future__ import annotations

from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from typing import Callable

from PySide6.QtCore import (
    QPointF, QRectF, QSaveFile, QSize, QStandardPaths, Qt, Signal,
)
from PySide6.QtGui import (
    QColor, QFontMetrics, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPixmap,
    QPolygonF, QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractSpinBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from artwork import GOLD, icon, symbol
from movie_wall import (
    COVER_MAX_EDGE, DEFAULT_STYLE, DEFAULT_WALL_SUBTITLE, DEFAULT_WALL_TITLE,
    MAX_SOURCE_BYTES, PREVIEW_MAX_EDGE, PREVIEW_WIDTH, PRESET_LABELS, PRESET_ORDER,
    PRESETS, RATIO_OPTIONS, SavedStyle, THEME_ORDER, THEMES, WALL_WIDTHS, WallStyle,
    decode_cover, encode_cover, export_problem, guess_title_year, layout_wall,
    render_wall, wall_png_filename,
)
from storage import Archive, Movie


WALL_SETTINGS_KEY = 'movie_wall_v1'
MOVIE_ID = Qt.ItemDataRole.UserRole
IMAGE_EXTENSIONS = frozenset({
    '.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif', '.tif', '.tiff',
})
IMAGE_FILTER = '图片 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff);;所有文件 (*)'
MAX_FOLDER_IMAGES = 300


def label(text: str, name: str = '') -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(name)
    return widget


def button(text: str, name: str, mark: str, color: str) -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(name)
    widget.setIcon(icon(mark, color))
    widget.setIconSize(QSize(16, 16))
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


class SelectBox(QComboBox):
    """A combo box with a light custom chevron that stays visible on dark panels."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            color = QColor('#aeb8c7') if self.isEnabled() else QColor('#596270')
            pen = QPen(color, 1.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            cx = self.width() - 15.0
            cy = self.height() / 2.0 + 0.5
            painter.drawPolyline(QPolygonF([
                QPointF(cx - 3.8, cy - 2.0),
                QPointF(cx, cy + 1.8),
                QPointF(cx + 3.8, cy - 2.0),
            ]))


class NumberBox(QSpinBox):
    """A compact spin box with custom-drawn increment / decrement chevrons."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setKeyboardTracking(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            color = QColor('#aeb8c7') if self.isEnabled() else QColor('#596270')
            pen = QPen(color, 1.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            cx = self.width() - 13.0
            mid = self.height() / 2.0
            for center, direction in ((mid - 6.5, -1.0), (mid + 6.5, 1.0)):
                painter.drawPolyline(QPolygonF([
                    QPointF(cx - 3.3, center - direction * 1.6),
                    QPointF(cx, center + direction * 1.7),
                    QPointF(cx + 3.3, center - direction * 1.6),
                ]))

    def mousePressEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and event.position().x() >= self.width() - 24):
            if event.position().y() < self.height() / 2:
                self.stepUp()
            else:
                self.stepDown()
            event.accept()
            return
        super().mousePressEvent(event)


class YearBox(NumberBox):
    def stepBy(self, steps: int) -> None:
        if self.value() == 0 and steps > 0:
            self.setValue(min(self.maximum(), datetime.now().year))
            return
        super().stepBy(steps)


class LibraryPanel(QFrame):
    filesDropped = Signal(list)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName('MovieSidebar')
        self.setAcceptDrops(True)

    def _set_dragging(self, active: bool) -> None:
        if bool(self.property('dragging')) == active:
            return
        self.setProperty('dragging', active)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    @staticmethod
    def _local_paths(event) -> list[Path]:
        if not event.mimeData().hasUrls():
            return []
        return [
            Path(url.toLocalFile()) for url in event.mimeData().urls()
            if url.isLocalFile() and url.toLocalFile()
        ]

    def dragEnterEvent(self, event):
        if self._local_paths(event):
            self._set_dragging(True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._local_paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_dragging(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._set_dragging(False)
        paths = self._local_paths(event)
        if paths:
            self.filesDropped.emit(paths)
            event.acceptProposedAction()
        else:
            event.ignore()


def _row_pixmap(image: QImage) -> QPixmap:
    width, height = 46, 64
    pixel_width, pixel_height = width * 2, height * 2
    result = QImage(pixel_width, pixel_height, QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(Qt.GlobalColor.transparent)
    with QPainter(result) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, pixel_width, pixel_height), 10, 10)
        painter.setClipPath(clip)
        painter.fillRect(QRectF(0, 0, pixel_width, pixel_height), QColor('#242b35'))
        if not image.isNull():
            scaled = image.scaled(
                pixel_width, pixel_height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            painter.drawImage(
                QPointF((pixel_width - scaled.width()) / 2,
                        (pixel_height - scaled.height()) / 2),
                scaled,
            )
    pixmap = QPixmap.fromImage(result)
    pixmap.setDevicePixelRatio(2.0)
    return pixmap


class MovieRow(QWidget):
    TITLE_WIDTH = 148

    def __init__(self, title: str, year: int | None, pixmap: QPixmap):
        super().__init__()
        self.setObjectName('MovieRow')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(11)

        self.thumb = QLabel()
        self.thumb.setFixedSize(46, 64)
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setPixmap(pixmap)
        layout.addWidget(self.thumb)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(3)
        text_layout.addStretch(1)
        self.title_label = label('', 'MovieRowTitle')
        self.title_label.setFixedWidth(self.TITLE_WIDTH)
        self.year_label = label('', 'MovieRowMeta')
        self.year_label.setFixedWidth(self.TITLE_WIDTH)
        text_layout.addWidget(self.title_label)
        text_layout.addWidget(self.year_label)
        text_layout.addStretch(1)
        layout.addLayout(text_layout, 1)

        self._title = ''
        self._year: int | None = None
        self.set_title(title)
        self.set_year(year)

    def set_title(self, title: str) -> None:
        self._title = (title or '未命名电影').strip() or '未命名电影'
        self.title_label.ensurePolished()
        metrics = QFontMetrics(self.title_label.font())
        self.title_label.setText(
            metrics.elidedText(self._title, Qt.TextElideMode.ElideRight, self.TITLE_WIDTH),
        )
        self.title_label.setToolTip(self._title)

    def set_year(self, year: int | None) -> None:
        self._year = year if isinstance(year, int) and year > 0 else None
        self.year_label.setText(str(self._year) if self._year is not None else '未填年份')


class MovieListWidget(QListWidget):
    """Keep item-widget widths in sync when the window is first shown or resized."""

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.doItemsLayout()


class WallPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.setAccessibleName('电影墙预览')
        self.image = QImage()

    def show_wall(self, image: QImage) -> None:
        self.image = image
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setPen(QPen(QColor('#242b35'), 1))
            for y in range(8, self.height(), 18):
                painter.drawPoints([
                    QPointF(x, y) for x in range(8, self.width(), 18)
                ])
            if self.image.isNull():
                return
            scale = min(
                (self.width() - 64) / self.image.width(),
                (self.height() - 48) / self.image.height(),
            )
            if scale <= 0:
                return
            width = self.image.width() * scale
            height = self.image.height() * scale
            bounds = QRectF(
                (self.width() - width) / 2, (self.height() - height) / 2,
                width, height,
            )
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 70))
            painter.drawRoundedRect(bounds.translated(0, 7), 6, 6)
            outline = QPainterPath()
            outline.addRoundedRect(bounds, 5, 5)
            painter.save()
            painter.setClipPath(outline)
            painter.drawImage(bounds, self.image)
            painter.restore()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor('#40454e'), 1))
            painter.drawPath(outline)


class MovieWallStudio(QWidget):
    def __init__(self, archive: Archive, show_error: Callable[[str, str], None]):
        super().__init__()
        self.setObjectName('MovieStudio')
        self.archive = archive
        self.show_error = show_error
        self.movies: list[Movie] = []
        self.images: dict[int, QImage] = {}
        self._rows: dict[int, MovieRow] = {}
        self.current_id: int | None = None
        self.style = DEFAULT_STYLE
        self.custom_styles: list[SavedStyle] = []
        self.wall_title = DEFAULT_WALL_TITLE
        self.wall_subtitle = DEFAULT_WALL_SUBTITLE
        self._initial_selection = ''
        self._active = False
        self._loading = True
        self._settings_error_shown = False
        self._decode_error_shown = False
        self._preview_error_shown = False
        pictures = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.PicturesLocation,
        ) or str(Path.home())
        self.image_dir = pictures
        self.export_dir = pictures
        self._load_state()

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_library())
        root.addWidget(self._build_stage(), 1)
        root.addWidget(self._build_inspector())

        self._loading = False
        self._apply_style_to_controls()
        self._refresh_style_choices(
            prefer_selection=self._initial_selection or None,
        )
        self.export_shortcut = QShortcut(QKeySequence('Ctrl+E'), self,
                                         activated=self.export_wall)
        self.export_shortcut.setEnabled(False)
        self._load_movies()
        self._reload_list_widgets()
        self._refresh_preview()

    # ---- Persistence ----------------------------------------------------

    def _load_state(self) -> None:
        raw = self.archive.get_setting(WALL_SETTINGS_KEY)
        if not raw:
            return
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return
        if not isinstance(data, dict):
            return
        self.style = WallStyle.from_dict(data.get('style'))
        title = data.get('title')
        if isinstance(title, str):
            self.wall_title = title[:30]
        subtitle = data.get('subtitle')
        if isinstance(subtitle, str):
            self.wall_subtitle = subtitle[:50]
        selection = data.get('selection')
        if isinstance(selection, str):
            self._initial_selection = selection
        saved = data.get('custom_styles')
        if isinstance(saved, list):
            for entry in saved:
                if not isinstance(entry, dict):
                    continue
                name = entry.get('name')
                if not isinstance(name, str):
                    continue
                name = name.strip()
                if (not name or len(name) > 24 or name in PRESET_LABELS.values()
                        or any(existing.name == name for existing in self.custom_styles)):
                    continue
                self.custom_styles.append(SavedStyle(name, WallStyle.from_dict(entry.get('style'))))

    def _state_payload(self) -> dict:
        return {
            'version': 1,
            'style': self.style.to_dict(),
            'title': self.wall_title_edit.text(),
            'subtitle': self.wall_subtitle_edit.text(),
            'selection': self.style_combo.currentData() or 'custom',
            'custom_styles': [
                {'name': saved.name, 'style': saved.style.to_dict()}
                for saved in self.custom_styles
            ],
        }

    def _save_settings(self) -> None:
        try:
            self.archive.set_setting(
                WALL_SETTINGS_KEY, json.dumps(self._state_payload(), ensure_ascii=False),
            )
        except sqlite3.Error as error:
            if not self._settings_error_shown:
                self._settings_error_shown = True
                self.show_error('无法保存排版设置', str(error))

    # ---- Building blocks ------------------------------------------------

    def _build_library(self) -> QWidget:
        sidebar = LibraryPanel(self)
        sidebar.setFixedWidth(264)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(18, 26, 18, 16)
        layout.setSpacing(0)

        heading = QHBoxLayout()
        heading.addWidget(label('我的片单', 'SectionHeading'))
        heading.addStretch(1)
        self.count = label('0 部', 'Muted')
        heading.addWidget(self.count)
        layout.addLayout(heading)
        layout.addSpacing(16)

        self.add_button = button('添加电影封面', 'NewButton', 'plus', GOLD)
        self.add_button.setToolTip('选择一张或多张封面图片')
        self.add_button.setAccessibleName('添加电影封面')
        self.add_button.clicked.connect(self.choose_images)
        layout.addWidget(self.add_button)
        layout.addSpacing(9)
        hint = label('可一次选择多张，也可把封面或整个文件夹拖到这里', 'Muted')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addSpacing(12)

        self.library_stack = QStackedWidget()
        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(4, 0, 4, 0)
        empty_layout.setSpacing(8)
        empty_layout.addSpacing(46)
        empty_icon = QLabel()
        empty_icon.setPixmap(symbol('film', 43, '#8a95a7', '#222933'))
        empty_layout.addWidget(empty_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(label('片单还是空的', 'EmptyTitle'), 0,
                               Qt.AlignmentFlag.AlignHCenter)
        empty_hint = label('添加封面后，就能开始拼贴你的电影墙。', 'Muted')
        empty_hint.setWordWrap(True)
        empty_hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(empty_hint)
        empty_layout.addStretch(1)
        self.library_stack.addWidget(empty)

        self.records = MovieListWidget(objectName='MovieRecords')
        self.records.setAccessibleName('电影片单')
        self.records.setSpacing(3)
        self.records.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.records.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.records.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.records.setUniformItemSizes(True)
        self.records.setAcceptDrops(False)
        self.records.currentItemChanged.connect(self._on_movie_selected)
        self.library_stack.addWidget(self.records)
        layout.addWidget(self.library_stack, 1)

        layout.addSpacing(8)
        privacy = label('封面与排版仅保存在本机', 'Muted')
        privacy.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(privacy)
        sidebar.filesDropped.connect(self.import_paths)
        return sidebar

    def _build_stage(self) -> QWidget:
        stage = QFrame(objectName='WallWorkspace')
        layout = QVBoxLayout(stage)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        caption = QHBoxLayout()
        caption.setContentsMargins(25, 18, 25, 12)
        caption.addWidget(label('电影墙预览', 'WorkspaceHeading'))
        caption.addStretch(1)
        self.preview_mode = label('等待封面', 'PreviewMode')
        caption.addWidget(self.preview_mode)
        layout.addLayout(caption)

        self.preview = WallPreview()
        layout.addWidget(self.preview, 1)

        footer = QFrame(objectName='PreviewFooter')
        footer.setFixedHeight(44)
        row = QHBoxLayout(footer)
        row.setContentsMargins(25, 0, 25, 0)
        row.setSpacing(12)
        self.dimensions = label('等待添加封面', 'Muted')
        row.addWidget(self.dimensions)
        self.export_note = label('', 'SavedNote')
        row.addWidget(self.export_note)
        row.addStretch(1)
        self.wall_summary = label('0 部 · 4 列', 'Muted')
        row.addWidget(self.wall_summary)
        layout.addWidget(footer)
        return stage

    def _add_grid_row(self, grid: QGridLayout, row: int, text: str,
                      widget: QWidget) -> None:
        field = label(text, 'MiniLabel')
        field.setBuddy(widget)
        grid.addWidget(field, row, 0, Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(widget, row, 1)

    def _build_inspector(self) -> QWidget:
        panel = QFrame(objectName='WallInspector')
        panel.setFixedWidth(326)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(objectName='InspectorScroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setAccessibleName('电影墙设置')
        content = QWidget(objectName='InspectorContent')
        layout = QVBoxLayout(content)
        layout.setContentsMargins(21, 24, 21, 16)
        layout.setSpacing(0)

        layout.addWidget(label('电影墙设置', 'SectionHeading'))
        layout.addSpacing(20)

        self.no_movie_hint = label('在左侧选择一部影片，就能在这里修改片名和年份。', 'Muted')
        self.no_movie_hint.setWordWrap(True)
        layout.addWidget(self.no_movie_hint)
        layout.addSpacing(22)

        self.film_box = QWidget()
        film_layout = QVBoxLayout(self.film_box)
        film_layout.setContentsMargins(0, 0, 0, 0)
        film_layout.setSpacing(0)
        film_layout.addWidget(label('当前影片', 'FieldLabel'))
        film_layout.addSpacing(10)
        film_layout.addWidget(label('片名', 'MiniLabel'))
        film_layout.addSpacing(5)
        self.movie_title_edit = QLineEdit(objectName='TitleInput')
        self.movie_title_edit.setAccessibleName('影片片名')
        self.movie_title_edit.setMaxLength(80)
        self.movie_title_edit.setPlaceholderText('输入影片名称')
        self.movie_title_edit.textEdited.connect(self._on_movie_text_changed)
        self.movie_title_edit.editingFinished.connect(self._commit_current_movie)
        film_layout.addWidget(self.movie_title_edit)
        film_layout.addSpacing(9)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        meta_row.addWidget(label('年份', 'MiniLabel'))
        self.movie_year_spin = YearBox()
        self.movie_year_spin.setAccessibleName('影片年份')
        self.movie_year_spin.setRange(0, datetime.now().year + 2)
        self.movie_year_spin.setSpecialValueText('未填写')
        self.movie_year_spin.setFixedWidth(94)
        self.movie_year_spin.setToolTip('可留空；输入上映年份，例如 1999')
        self.movie_year_spin.valueChanged.connect(self._on_movie_year_changed)
        self.movie_year_spin.editingFinished.connect(self._commit_current_movie)
        meta_row.addWidget(self.movie_year_spin)
        meta_row.addStretch(1)
        self.up_button = button('', 'IconButton', 'up', '#bcc5d2')
        self.up_button.setFixedSize(34, 34)
        self.up_button.setIconSize(QSize(16, 16))
        self.up_button.setToolTip('上移')
        self.up_button.setAccessibleName('影片上移')
        self.up_button.clicked.connect(lambda: self._move_selected(-1))
        meta_row.addWidget(self.up_button)
        self.down_button = button('', 'IconButton', 'down', '#bcc5d2')
        self.down_button.setFixedSize(34, 34)
        self.down_button.setIconSize(QSize(16, 16))
        self.down_button.setToolTip('下移')
        self.down_button.setAccessibleName('影片下移')
        self.down_button.clicked.connect(lambda: self._move_selected(1))
        meta_row.addWidget(self.down_button)
        self.remove_button = button('', 'IconButton', 'trash', '#c59083')
        self.remove_button.setFixedSize(34, 34)
        self.remove_button.setIconSize(QSize(16, 16))
        self.remove_button.setToolTip('从片单移除')
        self.remove_button.setAccessibleName('移除影片')
        self.remove_button.clicked.connect(self._remove_selected)
        meta_row.addWidget(self.remove_button)
        film_layout.addLayout(meta_row)
        layout.addWidget(self.film_box)
        layout.addSpacing(22)

        layout.addWidget(label('排版样式', 'FieldLabel'))
        layout.addSpacing(9)
        self.style_combo = SelectBox()
        self.style_combo.setObjectName('SelectInput')
        self.style_combo.setAccessibleName('排版预设')
        self.style_combo.setPlaceholderText('自定义排版')
        self.style_combo.setMaxVisibleItems(14)
        self.style_combo.currentIndexChanged.connect(self._on_style_combo_changed)
        layout.addWidget(self.style_combo)
        layout.addSpacing(8)

        name_row = QHBoxLayout()
        name_row.setSpacing(7)
        self.style_name_edit = QLineEdit(objectName='TitleInput')
        self.style_name_edit.setAccessibleName('自定义样式名称')
        self.style_name_edit.setPlaceholderText('给这套样式起个名字…')
        self.style_name_edit.setMaxLength(24)
        name_row.addWidget(self.style_name_edit, 1)
        self.save_style_button = button('保存样式', 'SmallButton', 'save', GOLD)
        self.save_style_button.setToolTip('把当前排版保存为「我的样式」')
        self.save_style_button.setAccessibleName('保存为我的样式')
        self.save_style_button.clicked.connect(self._save_custom_style)
        name_row.addWidget(self.save_style_button)
        layout.addLayout(name_row)
        layout.addSpacing(3)
        self.delete_style_button = button('删除这个样式', 'DataButton', 'trash', '#8e98a7')
        self.delete_style_button.setAccessibleName('删除自定义样式')
        self.delete_style_button.clicked.connect(self._delete_custom_style)
        self.delete_style_button.hide()
        layout.addWidget(self.delete_style_button)
        layout.addSpacing(16)

        layout.addWidget(label('版式微调', 'FieldLabel'))
        layout.addSpacing(9)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        grid.setColumnMinimumWidth(0, 58)

        self.columns_spin = NumberBox()
        self.columns_spin.setRange(2, 8)
        self.columns_spin.setSuffix(' 列')
        self.columns_spin.setAccessibleName('海报列数')
        self.columns_spin.valueChanged.connect(self._on_style_control_changed)

        self.ratio_combo = SelectBox()
        self.ratio_combo.setObjectName('SelectInput')
        self.ratio_combo.setAccessibleName('封面比例')
        for value, text in RATIO_OPTIONS:
            self.ratio_combo.addItem(text, value)
        self.ratio_combo.currentIndexChanged.connect(self._on_style_control_changed)

        self.fit_combo = SelectBox()
        self.fit_combo.setObjectName('SelectInput')
        self.fit_combo.setAccessibleName('封面适配方式')
        self.fit_combo.addItem('裁剪填充', 'crop')
        self.fit_combo.addItem('完整显示', 'contain')
        self.fit_combo.setToolTip('裁剪填充会居中铺满海报框；完整显示会保留整张图片')
        self.fit_combo.currentIndexChanged.connect(self._on_style_control_changed)

        self.gap_spin = NumberBox()
        self.gap_spin.setRange(4, 64)
        self.gap_spin.setSingleStep(2)
        self.gap_spin.setSuffix(' px')
        self.gap_spin.setAccessibleName('海报间距')
        self.gap_spin.valueChanged.connect(self._on_style_control_changed)

        self.margin_spin = NumberBox()
        self.margin_spin.setRange(20, 160)
        self.margin_spin.setSingleStep(4)
        self.margin_spin.setSuffix(' px')
        self.margin_spin.setAccessibleName('画布页边距')
        self.margin_spin.valueChanged.connect(self._on_style_control_changed)

        self.radius_spin = NumberBox()
        self.radius_spin.setRange(0, 36)
        self.radius_spin.setSuffix(' px')
        self.radius_spin.setAccessibleName('海报圆角')
        self.radius_spin.valueChanged.connect(self._on_style_control_changed)

        self.theme_combo = SelectBox()
        self.theme_combo.setObjectName('SelectInput')
        self.theme_combo.setAccessibleName('配色主题')
        for key in THEME_ORDER:
            self.theme_combo.addItem(THEMES[key].label, key)
        self.theme_combo.currentIndexChanged.connect(self._on_style_control_changed)

        self.align_combo = SelectBox()
        self.align_combo.setObjectName('SelectInput')
        self.align_combo.setAccessibleName('标题对齐方式')
        self.align_combo.addItem('左对齐', 'left')
        self.align_combo.addItem('居中', 'center')
        self.align_combo.currentIndexChanged.connect(self._on_style_control_changed)

        self.width_combo = SelectBox()
        self.width_combo.setObjectName('SelectInput')
        self.width_combo.setAccessibleName('导出宽度')
        for width, caption in zip(WALL_WIDTHS, ('标准', '高清', '超清')):
            self.width_combo.addItem(f'{width} px · {caption}', width)
        self.width_combo.currentIndexChanged.connect(self._on_style_control_changed)

        self._add_grid_row(grid, 0, '列数', self.columns_spin)
        self._add_grid_row(grid, 1, '封面比例', self.ratio_combo)
        self._add_grid_row(grid, 2, '封面适配', self.fit_combo)
        self._add_grid_row(grid, 3, '间距', self.gap_spin)
        self._add_grid_row(grid, 4, '页边距', self.margin_spin)
        self._add_grid_row(grid, 5, '圆角', self.radius_spin)
        self._add_grid_row(grid, 6, '配色', self.theme_combo)
        self._add_grid_row(grid, 7, '标题对齐', self.align_combo)
        self._add_grid_row(grid, 8, '导出宽度', self.width_combo)
        layout.addLayout(grid)
        layout.addSpacing(11)

        toggles = QHBoxLayout()
        toggles.setSpacing(8)
        self.show_titles_toggle = QPushButton('显示片名')
        self.show_titles_toggle.setObjectName('ToggleButton')
        self.show_titles_toggle.setCheckable(True)
        self.show_titles_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.show_titles_toggle.setAccessibleName('显示片名')
        self.show_titles_toggle.clicked.connect(self._on_style_control_changed)
        toggles.addWidget(self.show_titles_toggle)
        self.show_years_toggle = QPushButton('显示年份')
        self.show_years_toggle.setObjectName('ToggleButton')
        self.show_years_toggle.setCheckable(True)
        self.show_years_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.show_years_toggle.setAccessibleName('显示年份')
        self.show_years_toggle.clicked.connect(self._on_style_control_changed)
        toggles.addWidget(self.show_years_toggle)
        toggles.addStretch(1)
        layout.addLayout(toggles)
        layout.addSpacing(8)
        scale_hint = label('间距、页边距与圆角会随导出宽度等比缩放。', 'Muted')
        scale_hint.setWordWrap(True)
        layout.addWidget(scale_hint)
        layout.addSpacing(18)

        layout.addWidget(label('墙面文字', 'FieldLabel'))
        layout.addSpacing(9)
        layout.addWidget(label('主标题', 'MiniLabel'))
        layout.addSpacing(4)
        self.wall_title_edit = QLineEdit(self.wall_title, objectName='TitleInput')
        self.wall_title_edit.setAccessibleName('电影墙主标题')
        self.wall_title_edit.setMaxLength(30)
        self.wall_title_edit.setPlaceholderText(DEFAULT_WALL_TITLE)
        self.wall_title_edit.textChanged.connect(self._on_wall_text_changed)
        layout.addWidget(self.wall_title_edit)
        layout.addSpacing(8)
        layout.addWidget(label('副标题', 'MiniLabel'))
        layout.addSpacing(4)
        self.wall_subtitle_edit = QLineEdit(self.wall_subtitle, objectName='TitleInput')
        self.wall_subtitle_edit.setAccessibleName('电影墙副标题')
        self.wall_subtitle_edit.setMaxLength(50)
        self.wall_subtitle_edit.setPlaceholderText('例如：看过的电影，都在这里')
        self.wall_subtitle_edit.textChanged.connect(self._on_wall_text_changed)
        layout.addWidget(self.wall_subtitle_edit)
        layout.addSpacing(6)
        subtitle_hint = label('导出时会在副标题后自动加上「共 N 部电影」。', 'Muted')
        subtitle_hint.setWordWrap(True)
        layout.addWidget(subtitle_hint)
        layout.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        footer = QWidget(objectName='InspectorFooter')
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(21, 12, 21, 16)
        footer_layout.setSpacing(8)
        footer_layout.addWidget(label('改动会自动保存到本地', 'Muted'))
        self.export_button = button('导出电影墙 PNG', 'ExportButton', 'download', '#262019')
        self.export_button.setIconSize(QSize(18, 18))
        self.export_button.setToolTip('导出电影墙 PNG (Ctrl+E)')
        self.export_button.setAccessibleName('导出电影墙 PNG')
        self.export_button.clicked.connect(self.export_wall)
        footer_layout.addWidget(self.export_button)
        outer.addWidget(footer)
        return panel

    # ---- Style controls -------------------------------------------------

    def _style_from_controls(self) -> WallStyle:
        return WallStyle(
            columns=self.columns_spin.value(),
            ratio=str(self.ratio_combo.currentData()),
            gap=self.gap_spin.value(),
            margin=self.margin_spin.value(),
            radius=self.radius_spin.value(),
            width=int(self.width_combo.currentData()),
            theme=str(self.theme_combo.currentData()),
            align=str(self.align_combo.currentData()),
            show_titles=self.show_titles_toggle.isChecked(),
            show_years=self.show_years_toggle.isChecked(),
            fit=str(self.fit_combo.currentData()),
        ).normalized()

    def _apply_style_to_controls(self) -> None:
        was_loading = self._loading
        self._loading = True
        try:
            self.columns_spin.setValue(self.style.columns)
            self.ratio_combo.setCurrentIndex(max(0, self.ratio_combo.findData(self.style.ratio)))
            self.fit_combo.setCurrentIndex(max(0, self.fit_combo.findData(self.style.fit)))
            self.gap_spin.setValue(self.style.gap)
            self.margin_spin.setValue(self.style.margin)
            self.radius_spin.setValue(self.style.radius)
            self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(self.style.theme)))
            self.align_combo.setCurrentIndex(max(0, self.align_combo.findData(self.style.align)))
            self.width_combo.setCurrentIndex(max(0, self.width_combo.findData(self.style.width)))
            self.show_titles_toggle.setChecked(self.style.show_titles)
            self.show_years_toggle.setChecked(self.style.show_years)
        finally:
            self._loading = was_loading

    def _saved_by_name(self, name: str) -> SavedStyle | None:
        return next((saved for saved in self.custom_styles if saved.name == name), None)

    def _update_style_identity(self, adopt_name: bool) -> None:
        data = self.style_combo.currentData()
        if isinstance(data, str) and data.startswith('saved:'):
            self.delete_style_button.setVisible(True)
            if adopt_name:
                self.style_name_edit.setText(data[len('saved:'):])
        else:
            self.delete_style_button.setVisible(False)
            if adopt_name:
                self.style_name_edit.clear()

    def _sync_combo_to_style(self, prefer_saved: str | None = None,
                             adopt_name: bool = True,
                             prefer_selection: str | None = None) -> None:
        target = -1
        if isinstance(prefer_selection, str):
            if prefer_selection.startswith('builtin:'):
                key = prefer_selection[len('builtin:'):]
                if PRESETS.get(key) == self.style:
                    target = self.style_combo.findData(prefer_selection)
            elif prefer_selection.startswith('saved:'):
                saved = self._saved_by_name(prefer_selection[len('saved:'):])
                if saved and saved.style == self.style:
                    target = self.style_combo.findData(prefer_selection)
        if prefer_saved:
            preferred = self._saved_by_name(prefer_saved)
            if target < 0 and preferred and preferred.style == self.style:
                target = self.style_combo.findData(f'saved:{preferred.name}')
        if target < 0:
            for key in PRESET_ORDER:
                if PRESETS[key] == self.style:
                    target = self.style_combo.findData(f'builtin:{key}')
                    break
        if target < 0:
            for saved in self.custom_styles:
                if saved.style == self.style:
                    target = self.style_combo.findData(f'saved:{saved.name}')
                    break
        blocked = self.style_combo.blockSignals(True)
        try:
            self.style_combo.setCurrentIndex(target)
        finally:
            self.style_combo.blockSignals(blocked)
        self._update_style_identity(adopt_name)

    def _refresh_style_choices(self, prefer_saved: str | None = None,
                               prefer_selection: str | None = None) -> None:
        was_loading = self._loading
        self._loading = True
        try:
            self.style_combo.clear()
            for key in PRESET_ORDER:
                self.style_combo.addItem(f'预设 · {PRESET_LABELS[key]}', f'builtin:{key}')
            for saved in self.custom_styles:
                self.style_combo.addItem(f'我的 · {saved.name}', f'saved:{saved.name}')
            self._sync_combo_to_style(
                prefer_saved, adopt_name=True, prefer_selection=prefer_selection,
            )
        finally:
            self._loading = was_loading

    def _on_style_combo_changed(self, index: int) -> None:
        if self._loading or index < 0:
            return
        data = self.style_combo.itemData(index)
        if not isinstance(data, str):
            return
        if data.startswith('builtin:'):
            new_style = PRESETS.get(data[len('builtin:'):])
        else:
            saved = self._saved_by_name(data[len('saved:'):])
            new_style = saved.style if saved else None
        if new_style is None:
            return
        if new_style != self.style:
            self.style = new_style
            self._apply_style_to_controls()
            self._refresh_preview()
        self._update_style_identity(adopt_name=True)
        self._save_settings()

    def _on_style_control_changed(self, *args) -> None:
        if self._loading:
            return
        new_style = self._style_from_controls()
        if new_style == self.style:
            return
        self.style = new_style
        self._sync_combo_to_style(adopt_name=False)
        self._refresh_preview()
        self._save_settings()

    def _on_wall_text_changed(self, *args) -> None:
        if self._loading:
            return
        self._refresh_preview()
        self._save_settings()

    def _save_custom_style(self) -> None:
        name = self.style_name_edit.text().strip()
        if not name:
            self.show_error('无法保存样式', '请先给这套排版起个名字。')
            self.style_name_edit.setFocus()
            return
        if name in PRESET_LABELS.values():
            self.show_error('无法保存样式', '这个名称已被内置预设使用，请换一个名称。')
            return
        existing_index = next(
            (index for index, saved in enumerate(self.custom_styles) if saved.name == name),
            None,
        )
        if existing_index is not None and self.custom_styles[existing_index].style != self.style:
            if not self._confirm(
                '覆盖自定义样式',
                f'已经有一个名为「{name}」的样式，要用当前排版覆盖它吗？',
                '覆盖',
            ):
                return
        if existing_index is not None:
            self.custom_styles[existing_index] = SavedStyle(name, self.style)
        else:
            self.custom_styles.append(SavedStyle(name, self.style))
        self._refresh_style_choices(prefer_saved=name)
        self.style_name_edit.setText(name)
        self._save_settings()

    def _delete_custom_style(self) -> None:
        data = self.style_combo.currentData()
        if not isinstance(data, str) or not data.startswith('saved:'):
            return
        name = data[len('saved:'):]
        if not self._confirm(
            '删除自定义样式',
            f'要删除自定义样式「{name}」吗？\n当前排版和片单不会受影响。',
            '删除',
            destructive=True,
        ):
            return
        self.custom_styles = [saved for saved in self.custom_styles if saved.name != name]
        self._refresh_style_choices()
        self._save_settings()

    # ---- Movie library --------------------------------------------------

    def _movie_by_id(self, movie_id: int | None) -> Movie | None:
        if movie_id is None:
            return None
        return next((movie for movie in self.movies if movie.id == movie_id), None)

    def _load_movies(self) -> bool:
        try:
            movies = self.archive.list_movies()
        except sqlite3.Error as error:
            self.show_error('无法读取电影片单', str(error))
            return False
        next_images: dict[int, QImage] = {}
        failed = 0
        for movie in movies:
            cached = self.images.get(movie.id)
            if cached is not None:
                next_images[movie.id] = cached
                continue
            try:
                next_images[movie.id] = decode_cover(movie.image, PREVIEW_MAX_EDGE)
            except ValueError:
                next_images[movie.id] = QImage()
                failed += 1
        self.movies = movies
        self.images = next_images
        if failed and not self._decode_error_shown:
            self._decode_error_shown = True
            self.show_error('部分封面无法显示', f'{failed} 张封面的数据无法解码，会暂时显示为空白。')
        return True

    def _reload_list_widgets(self, select_id: int | None = None) -> None:
        blocked = self.records.blockSignals(True)
        try:
            self.records.clear()
            self._rows = {}
            for movie in self.movies:
                item = QListWidgetItem()
                item.setData(MOVIE_ID, movie.id)
                item.setSizeHint(QSize(0, 78))
                tip = movie.title
                if movie.year:
                    tip += f' · {movie.year}'
                item.setToolTip(tip)
                self.records.addItem(item)
                row = MovieRow(movie.title, movie.year,
                               _row_pixmap(self.images.get(movie.id, QImage())))
                self.records.setItemWidget(item, row)
                self._rows[movie.id] = row
            target_id = None
            if self.movies:
                target_id = select_id if any(m.id == select_id for m in self.movies) else self.movies[0].id
                target_index = next(i for i, m in enumerate(self.movies) if m.id == target_id)
                self.records.setCurrentRow(target_index)
        finally:
            self.records.blockSignals(blocked)
        self.records.doItemsLayout()
        self.current_id = target_id
        self._load_movie_editor(target_id)
        self.count.setText(f'{len(self.movies)} 部')
        self.library_stack.setCurrentIndex(1 if self.movies else 0)

    def _load_movie_editor(self, movie_id: int | None) -> None:
        was_loading = self._loading
        self._loading = True
        try:
            movie = self._movie_by_id(movie_id)
            if movie is None:
                self.movie_title_edit.clear()
                self.movie_title_edit.setToolTip('')
                self.movie_year_spin.setValue(0)
                self.film_box.setVisible(False)
                self.no_movie_hint.setVisible(True)
                self.up_button.setEnabled(False)
                self.down_button.setEnabled(False)
                self.remove_button.setEnabled(False)
                return
            self.movie_title_edit.setText(movie.title)
            self.movie_title_edit.setCursorPosition(0)
            max_year = self.movie_year_spin.maximum()
            self.movie_year_spin.setValue(min(movie.year or 0, max_year))
            self.movie_title_edit.setToolTip(movie.filename)
            self.film_box.setVisible(True)
            self.no_movie_hint.setVisible(False)
            index = next(i for i, m in enumerate(self.movies) if m.id == movie_id)
            self.up_button.setEnabled(index > 0)
            self.down_button.setEnabled(index < len(self.movies) - 1)
            self.remove_button.setEnabled(True)
        finally:
            self._loading = was_loading

    def _on_movie_selected(self, item: QListWidgetItem | None,
                           previous: QListWidgetItem | None) -> None:
        if self._loading:
            return
        previous_id = previous.data(MOVIE_ID) if previous is not None else None
        if previous_id is not None:
            self._commit_movie_edits(previous_id)
        new_id = item.data(MOVIE_ID) if item is not None else None
        self.current_id = new_id
        self._load_movie_editor(new_id)

    def _on_movie_text_changed(self, text: str) -> None:
        if self._loading or self.current_id is None:
            return
        row = self._rows.get(self.current_id)
        if row is not None:
            row.set_title(text.strip() or '未命名电影')
        self._refresh_preview()

    def _on_movie_year_changed(self, value: int) -> None:
        if self._loading or self.current_id is None:
            return
        row = self._rows.get(self.current_id)
        if row is not None:
            row.set_year(value or None)
        self._refresh_preview()

    def _commit_current_movie(self) -> None:
        self._commit_movie_edits(self.current_id)

    def _commit_movie_edits(self, movie_id: int | None) -> bool:
        if movie_id is None or movie_id != self.current_id:
            return False
        index = next((i for i, movie in enumerate(self.movies) if movie.id == movie_id), None)
        if index is None:
            return False
        movie = self.movies[index]
        title = self.movie_title_edit.text().strip() or '未命名电影'
        year = self.movie_year_spin.value() or None
        if title != self.movie_title_edit.text():
            self.movie_title_edit.setText(title)
            self.movie_title_edit.setCursorPosition(0)
        if title == movie.title and year == movie.year:
            row = self._rows.get(movie_id)
            if row is not None:
                row.set_title(title)
                row.set_year(year)
            return False
        try:
            self.archive.update_movie(movie_id, title, year)
        except sqlite3.Error as error:
            self.show_error('无法保存影片信息', str(error))
            return False
        self.movies[index] = replace(movie, title=title, year=year)
        row = self._rows.get(movie_id)
        if row is not None:
            row.set_title(title)
            row.set_year(year)
            item = self.records.item(index)
            if item is not None:
                tip = title + (f' · {year}' if year else '')
                item.setToolTip(tip)
        self._refresh_preview()
        return True

    def _display_movies(self) -> list[Movie]:
        if self.current_id is None:
            return list(self.movies)
        title = self.movie_title_edit.text().strip() or '未命名电影'
        year = self.movie_year_spin.value() or None
        return [
            replace(movie, title=title, year=year) if movie.id == self.current_id else movie
            for movie in self.movies
        ]

    def _expand_import_paths(self, paths: list[Path]) -> tuple[list[Path], bool]:
        expanded: list[Path] = []
        truncated = False
        for path in paths:
            if not path.is_dir():
                expanded.append(path)
                continue
            try:
                files = [
                    candidate for candidate in path.rglob('*')
                    if candidate.is_file() and candidate.suffix.lower() in IMAGE_EXTENSIONS
                ]
            except OSError:
                files = []
            files.sort(key=lambda candidate: str(candidate).lower())
            if len(files) > MAX_FOLDER_IMAGES:
                truncated = True
                files = files[:MAX_FOLDER_IMAGES]
            expanded.extend(files)
        return expanded, truncated

    def choose_images(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, '添加电影封面', self.image_dir, IMAGE_FILTER,
        )
        if paths:
            self.import_paths([Path(path) for path in paths])

    def import_paths(self, paths: list[Path] | list[str]) -> None:
        self._commit_movie_edits(self.current_id)
        expanded, truncated = self._expand_import_paths([Path(path) for path in paths])
        if not expanded:
            self.show_error('没有找到封面', '请选择或拖入 JPG、PNG、WebP、BMP、GIF 或 TIFF 图片。')
            return
        additions: list[tuple[str, int | None, str, bytes]] = []
        errors: list[str] = []
        last_parent: Path | None = None
        for path in expanded:
            if not path.is_file():
                errors.append(f'{path.name}：不是可读取的图片文件')
                continue
            if path.suffix.lower() not in IMAGE_EXTENSIONS:
                errors.append(f'{path.name}：不支持的图片格式')
                continue
            try:
                size = path.stat().st_size
                if size == 0:
                    raise ValueError('图片文件为空')
                if size > MAX_SOURCE_BYTES:
                    raise ValueError(f'图片超过 {MAX_SOURCE_BYTES // 1024 // 1024} MB')
                data = path.read_bytes()
                cover = encode_cover(data, COVER_MAX_EDGE)
            except (OSError, ValueError) as error:
                errors.append(f'{path.name}：{str(error) or "无法读取图片"}')
                continue
            title, year = guess_title_year(path.name)
            additions.append((title, year, path.name, cover))
            last_parent = path.parent

        added: list[Movie] = []
        if additions:
            try:
                added = self.archive.add_movies(additions)
            except sqlite3.Error as error:
                self.show_error('无法添加电影封面', str(error))
                return
            if last_parent is not None:
                self.image_dir = str(last_parent)
            if not self._load_movies():
                return
            self._reload_list_widgets(select_id=added[0].id)
            self._refresh_preview()

        if errors or truncated:
            lines = errors[:6]
            if len(errors) > 6:
                lines.append(f'…以及另外 {len(errors) - 6} 个文件')
            if truncated:
                lines.append(f'每个文件夹一次最多添加 {MAX_FOLDER_IMAGES} 张图片，其余已忽略。')
            self.show_error(
                '部分封面未添加' if additions else '无法添加封面', '\n'.join(lines),
            )

    def _move_selected(self, direction: int) -> None:
        if self.current_id is None:
            return
        self._commit_movie_edits(self.current_id)
        movie_id = self.current_id
        try:
            moved = self.archive.move_movie(movie_id, direction)
        except sqlite3.Error as error:
            self.show_error('无法调整影片顺序', str(error))
            return
        if moved and self._load_movies():
            self._reload_list_widgets(select_id=movie_id)
            self._refresh_preview()

    def _remove_selected(self) -> None:
        if self.current_id is None:
            return
        self._commit_movie_edits(self.current_id)
        movie = self._movie_by_id(self.current_id)
        if movie is None:
            return
        if not self._confirm(
            '移除影片',
            f'要从电影墙移除《{movie.title}》吗？\n这部影片的片名和封面会从本地片单删除。',
            '移除',
            destructive=True,
        ):
            return
        index = next(i for i, item in enumerate(self.movies) if item.id == movie.id)
        try:
            self.archive.delete_movie(movie.id)
        except sqlite3.Error as error:
            self.show_error('无法移除影片', str(error))
            return
        if not self._load_movies():
            return
        next_id = None
        if self.movies:
            next_id = self.movies[min(index, len(self.movies) - 1)].id
        self._reload_list_widgets(select_id=next_id)
        self._refresh_preview()

    # ---- Preview and export --------------------------------------------

    def _current_wall_title(self) -> str:
        return self.wall_title_edit.text().strip() or DEFAULT_WALL_TITLE

    def _current_wall_subtitle(self) -> str:
        return self.wall_subtitle_edit.text().strip()

    def _refresh_preview(self) -> None:
        preview_style = replace(self.style, width=min(self.style.width, PREVIEW_WIDTH))
        try:
            image = render_wall(
                preview_style, self._current_wall_title(), self._current_wall_subtitle(),
                self._display_movies(), self.images,
            )
        except (OSError, ValueError) as error:
            if not self._preview_error_shown:
                self._preview_error_shown = True
                self.show_error('无法生成预览', str(error))
            image = QImage()
        self.preview.show_wall(image)
        self._update_summary()
        self.export_note.clear()

    def _update_summary(self) -> None:
        layout = layout_wall(self.style, len(self.movies))
        has_movies = bool(self.movies)
        self.dimensions.setText(
            f'{layout.width} × {layout.height} px' if has_movies else '等待添加封面',
        )
        self.wall_summary.setText(f'{len(self.movies)} 部 · {self.style.columns} 列')
        self.preview_mode.setText('实时预览' if has_movies else '等待封面')
        self.export_button.setEnabled(has_movies)
        self.export_shortcut.setEnabled(self._active and has_movies)

    def export_wall(self) -> None:
        if not self.movies:
            return
        self._commit_movie_edits(self.current_id)
        self._save_settings()
        problem = export_problem(self.style, len(self.movies))
        if problem:
            self.show_error('无法导出过大画布', problem)
            return
        default = str(Path(self.export_dir) / wall_png_filename(self._current_wall_title()))
        dialog = QFileDialog(self, '导出电影墙', default, 'PNG 图片 (*.png)')
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix('png')
        if not dialog.exec():
            return
        self.export_to(Path(dialog.selectedFiles()[0]))

    def export_to(self, destination: Path) -> bool:
        destination = Path(destination)
        if destination.suffix.lower() != '.png':
            self.show_error('无法导出图片', '请使用 .png 文件扩展名。')
            return False
        if not self.movies:
            return False
        self._commit_movie_edits(self.current_id)
        problem = export_problem(self.style, len(self.movies))
        if problem:
            self.show_error('无法导出过大画布', problem)
            return False
        try:
            full_images = {
                movie.id: decode_cover(movie.image) for movie in self.movies
            }
            image = render_wall(
                self.style, self._current_wall_title(), self._current_wall_subtitle(),
                self.movies, full_images,
            )
        except (OSError, ValueError) as error:
            self.show_error('无法导出图片', str(error))
            return False
        file = QSaveFile(str(destination))
        try:
            if not file.open(QSaveFile.OpenModeFlag.WriteOnly):
                raise OSError(file.errorString())
            if not image.save(file, 'PNG'):
                file.cancelWriting()
                raise OSError('PNG 写入失败。')
            if not file.commit():
                raise OSError(file.errorString())
        except OSError as error:
            self.show_error('无法导出图片', str(error))
            return False
        self.export_dir = str(destination.parent)
        self.export_note.setText(f'PNG 已导出 · {image.width()} × {image.height()}')
        return True

    # ---- Lifecycle helpers ---------------------------------------------

    def set_active(self, active: bool) -> None:
        self._active = active
        self.export_shortcut.setEnabled(active and bool(self.movies))

    def flush_pending(self) -> None:
        self._commit_movie_edits(self.current_id)
        self._save_settings()

    def _confirm(self, title: str, text: str, accept_text: str,
                 destructive: bool = False) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        role = (QMessageBox.ButtonRole.DestructiveRole if destructive
                else QMessageBox.ButtonRole.AcceptRole)
        accept = box.addButton(accept_text, role)
        cancel = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is accept
