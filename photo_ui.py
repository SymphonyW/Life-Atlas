from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, QSaveFile, QSize, QStandardPaths, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QIcon, QImage, QKeySequence, QPainter, QPalette, QPen,
    QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QColorDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from artwork import symbol
from movie_wall import (
    MAX_SOURCE_BYTES, decode_cover, wall_png_filename,
)
from photo_render import (
    COLLAGE_LAYOUTS, COLLAGE_LAYOUT_ORDER, PHOTO_BACKGROUNDS, PHOTO_BACKGROUND_ORDER,
    PHOTO_FONT_LABELS, PHOTO_FONT_ORDER, PHOTO_RATIO_OPTIONS, PHOTO_WIDTHS, CanvasPhoto,
    CanvasText, PhotoStyle, canvas_size, collage_cells, custom_export_rect,
    custom_item_bounds, render_custom, render_photo,
)
from wall_ui import (
    IMAGE_EXTENSIONS, IMAGE_FILTER, MAX_FOLDER_IMAGES, LibraryPanel, NumberBox,
    SelectBox, button, label,
)


PHOTO_ID = Qt.ItemDataRole.UserRole
PHOTO_MAX_EDGE = 2200
MAX_PHOTO_COUNT = 24


@dataclass
class PhotoItem:
    id: int
    filename: str
    image: QImage


def photo_thumbnail_icon(image: QImage) -> QIcon:
    width, height = 58, 44
    pixel_width, pixel_height = width * 2, height * 2
    target = QImage(pixel_width, pixel_height, QImage.Format.Format_ARGB32_Premultiplied)
    target.fill(QColor('#e9ebe5'))
    if not image.isNull():
        scaled = image.scaled(
            pixel_width, pixel_height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        left = max(0, (scaled.width() - pixel_width) // 2)
        top = max(0, (scaled.height() - pixel_height) // 2)
        with QPainter(target) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(-left, -top, scaled)
    pixmap = QPixmap.fromImage(target)
    pixmap.setDevicePixelRatio(2.0)
    return QIcon(pixmap)


class PhotoSidebar(LibraryPanel):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName('PhotoSidebar')


class PhotoPreview(QWidget):
    itemClicked = Signal(int)
    backgroundClicked = Signal()
    swapRequested = Signal(int, int)
    moveRequested = Signal(int, float, float)
    resizeRequested = Signal(int, float)
    canvasResizeRequested = Signal(int, int)

    def __init__(self):
        super().__init__()
        self.setAccessibleName('照片作品预览，可选择和拖动对象')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.image = QImage()
        self._items: list[tuple[int, QRectF]] = []
        self._selected_id: int | None = None
        self._interaction_mode = 'none'
        self._accent = QColor('#4f775e')
        self._pressed = False
        self._press_pos = QPointF()
        self._active_id: int | None = None
        self._interaction: str | None = None
        self._drop_id: int | None = None
        self._ghost_delta = QPointF()
        self._ghost_resize = 0.0
        self._canvas_design_size: tuple[int, int] | None = None
        self._canvas_handle: str | None = None
        self._canvas_start_size: tuple[int, int] | None = None
        self._canvas_preview_size: tuple[int, int] | None = None

    def set_image(self, image: QImage, items: list[tuple[int, QRectF]] | None = None,
                  selected_id: int | None = None, interaction_mode: str = 'none',
                  accent: str = '#4f775e',
                  canvas_size: tuple[int, int] | None = None) -> None:
        self.image = image
        self._items = list(items or [])
        self._selected_id = selected_id
        self._interaction_mode = interaction_mode
        self._accent = QColor(accent)
        self._canvas_design_size = canvas_size
        self._reset_interaction()
        if interaction_mode == 'swap':
            self.setToolTip('点击选中照片；拖到另一格可交换位置；Delete 可移除')
        elif interaction_mode == 'free':
            self.setToolTip(
                '拖动对象可移动；拖照片或文字框右下角可缩放；'
                '拖画布右边、下边或右下角可调整画布宽高；Delete 可移除',
            )
        else:
            self.setToolTip('照片卡片预览')
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def set_selected(self, selected_id: int | None) -> None:
        if selected_id == self._selected_id:
            return
        self._selected_id = selected_id
        self.update()

    def _reset_interaction(self) -> None:
        self._pressed = False
        self._press_pos = QPointF()
        self._active_id = None
        self._interaction = None
        self._drop_id = None
        self._ghost_delta = QPointF()
        self._ghost_resize = 0.0
        self._canvas_handle = None
        self._canvas_start_size = None
        self._canvas_preview_size = None

    def _display_geometry(self) -> tuple[QRectF, float] | None:
        if self.image.isNull():
            return None
        scale = min(
            (self.width() - 64) / self.image.width(),
            (self.height() - 56) / self.image.height(),
        )
        if scale <= 0:
            return None
        width = self.image.width() * scale
        height = self.image.height() * scale
        bounds = QRectF(
            (self.width() - width) / 2, (self.height() - height) / 2,
            width, height,
        )
        return bounds, scale

    def _widget_item(self, rect: QRectF, bounds: QRectF, scale: float) -> QRectF:
        return QRectF(
            bounds.left() + rect.x() * scale, bounds.top() + rect.y() * scale,
            rect.width() * scale, rect.height() * scale,
        )

    def item_rect(self, item_id: int) -> QRectF | None:
        geometry = self._display_geometry()
        if geometry is None:
            return None
        bounds, scale = geometry
        for current_id, rect in self._items:
            if current_id == item_id:
                return self._widget_item(rect, bounds, scale)
        return None

    def _item_id_at(self, pos: QPointF) -> int | None:
        geometry = self._display_geometry()
        if geometry is None:
            return None
        bounds, scale = geometry
        for item_id, rect in reversed(self._items):
            if self._widget_item(rect, bounds, scale).contains(pos):
                return item_id
        return None

    def _handle_rect(self, item_rect: QRectF, size: float = 14.0) -> QRectF:
        corner = item_rect.bottomRight()
        return QRectF(corner.x() - size / 2, corner.y() - size / 2, size, size)

    def _canvas_handle_rects(self, bounds: QRectF) -> dict[str, QRectF]:
        return {
            'right': QRectF(bounds.right() - 5, bounds.center().y() - 13, 10, 26),
            'bottom': QRectF(bounds.center().x() - 13, bounds.bottom() - 5, 26, 10),
            'corner': QRectF(bounds.right() - 8, bounds.bottom() - 8, 16, 16),
        }

    def canvas_handle_rect(self, kind: str) -> QRectF | None:
        geometry = self._display_geometry()
        if geometry is None or self._interaction_mode != 'free':
            return None
        return self._canvas_handle_rects(geometry[0]).get(kind)

    def _canvas_handle_at(self, pos: QPointF, bounds: QRectF) -> str | None:
        if self._interaction_mode != 'free' or self._canvas_design_size is None:
            return None
        handles = self._canvas_handle_rects(bounds)
        for kind in ('corner', 'right', 'bottom'):
            if handles[kind].adjusted(-3, -3, 3, 3).contains(pos):
                return kind
        return None

    def _item_handle_at(self, pos: QPointF, bounds: QRectF, scale: float) -> int | None:
        if self._interaction_mode != 'free':
            return None
        for item_id, rect in reversed(self._items):
            widget_rect = self._widget_item(rect, bounds, scale)
            if self._handle_rect(widget_rect).adjusted(-4, -4, 4, 4).contains(pos):
                return item_id
        return None

    @staticmethod
    def _canvas_cursor(kind: str | None):
        return {
            'right': Qt.CursorShape.SizeHorCursor,
            'bottom': Qt.CursorShape.SizeVerCursor,
            'corner': Qt.CursorShape.SizeFDiagCursor,
        }.get(kind, Qt.CursorShape.ArrowCursor)

    def _update_hover_cursor(self, pos: QPointF) -> None:
        shape = Qt.CursorShape.ArrowCursor
        item_id = self._item_id_at(pos)
        geometry = self._display_geometry()
        if self._interaction_mode == 'free':
            bounds = geometry[0] if geometry is not None else None
            scale = geometry[1] if geometry is not None else 1.0
            if bounds is not None and self._item_handle_at(pos, bounds, scale) is not None:
                shape = Qt.CursorShape.SizeFDiagCursor
            elif bounds is not None:
                canvas_handle = self._canvas_handle_at(pos, bounds)
                if canvas_handle is not None:
                    shape = self._canvas_cursor(canvas_handle)
                elif item_id is not None:
                    shape = Qt.CursorShape.OpenHandCursor
        elif self._interaction_mode == 'swap' and item_id is not None:
            shape = Qt.CursorShape.OpenHandCursor
        if self.cursor().shape() != shape:
            self.setCursor(shape)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        pos = event.position()
        geometry = self._display_geometry()
        if geometry is None:
            return
        bounds, scale = geometry
        if self._interaction_mode == 'free':
            handle_item = self._item_handle_at(pos, bounds, scale)
            if handle_item is not None:
                self._pressed = True
                self._press_pos = QPointF(pos)
                self._active_id = handle_item
                self._interaction = 'resize'
                self._drop_id = None
                self._ghost_delta = QPointF()
                self._ghost_resize = 0.0
                if handle_item != self._selected_id:
                    self.itemClicked.emit(handle_item)
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
                return
            canvas_handle = self._canvas_handle_at(pos, bounds)
            if canvas_handle is not None and self._canvas_design_size is not None:
                self._pressed = True
                self._press_pos = QPointF(pos)
                self._active_id = None
                self._interaction = 'canvas_resize'
                self._canvas_handle = canvas_handle
                self._canvas_start_size = self._canvas_design_size
                self._canvas_preview_size = self._canvas_design_size
                self._drop_id = None
                self._ghost_delta = QPointF()
                self._ghost_resize = 0.0
                self.setCursor(self._canvas_cursor(canvas_handle))
                return
        item_id = self._item_id_at(pos)
        if item_id is None:
            if self._interaction_mode in ('free', 'swap'):
                self.backgroundClicked.emit()
            return
        self._pressed = True
        self._press_pos = QPointF(pos)
        self._active_id = item_id
        self._interaction = 'pending'
        self._drop_id = None
        self._ghost_delta = QPointF()
        self._ghost_resize = 0.0
        self.itemClicked.emit(item_id)

    def mouseMoveEvent(self, event):
        pos = event.position()
        if not self._pressed or (self._active_id is None and self._interaction != 'canvas_resize'):
            self._update_hover_cursor(pos)
            return
        geometry = self._display_geometry()
        if geometry is None:
            return
        bounds, scale = geometry
        if self._interaction == 'pending':
            if (pos - self._press_pos).manhattanLength() < QApplication.startDragDistance():
                return
            if self._interaction_mode == 'free':
                self._interaction = 'move'
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            elif self._interaction_mode == 'swap':
                self._interaction = 'swap'
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            else:
                return
        dx = pos.x() - self._press_pos.x()
        dy = pos.y() - self._press_pos.y()
        if self._interaction == 'move':
            self._ghost_delta = QPointF(dx, pos.y() - self._press_pos.y())
            self.update()
        elif self._interaction == 'resize':
            self._ghost_resize = dx
            self.update()
        elif self._interaction == 'swap':
            hit = self._item_id_at(pos)
            self._drop_id = hit if hit is not None and hit != self._active_id else None
            self.update()
        elif self._interaction == 'canvas_resize':
            start = self._canvas_start_size or self._canvas_design_size
            if start is None:
                return
            new_width, new_height = start
            if self._canvas_handle in ('right', 'corner') and bounds.width() > 0:
                new_width = round(start[0] + dx / bounds.width() * start[0])
                new_width = min(max(new_width, 200), 100_000_000)
            if self._canvas_handle in ('bottom', 'corner') and bounds.height() > 0:
                new_height = round(start[1] + dy / bounds.height() * start[1])
                new_height = min(max(new_height, 200), 100_000_000)
            self._canvas_preview_size = (new_width, new_height)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        interaction = self._interaction
        active_id = self._active_id
        drop_id = self._drop_id
        canvas_start = self._canvas_start_size
        canvas_size = self._canvas_preview_size
        geometry = self._display_geometry()
        bounds = geometry[0] if geometry is not None else None
        dx = event.position().x() - self._press_pos.x()
        dy = event.position().y() - self._press_pos.y()
        self._reset_interaction()
        if interaction == 'canvas_resize':
            if (canvas_start is not None and canvas_size is not None
                    and canvas_size != canvas_start):
                self.canvasResizeRequested.emit(canvas_size[0], canvas_size[1])
        elif bounds is not None and active_id is not None:
            if interaction == 'swap' and drop_id is not None:
                self.swapRequested.emit(active_id, drop_id)
            elif interaction == 'move' and (abs(dx) >= 1 or abs(dy) >= 1):
                self.moveRequested.emit(active_id, dx / bounds.width(), dy / bounds.height())
            elif interaction == 'resize' and abs(dx) >= 1:
                self.resizeRequested.emit(active_id, dx / bounds.width())
        self.update()
        self._update_hover_cursor(event.position())

    def leaveEvent(self, event):
        if not self._pressed:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().leaveEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            geometry = self._display_geometry()
            if geometry is None:
                return
            bounds, scale = geometry
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(bounds, self.image)
            painter.setPen(QPen(QColor('#c8c9c2'), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(bounds)

            selected_rect = (self.item_rect(self._selected_id)
                             if self._selected_id is not None else None)
            item_ids = {item_id for item_id, _ in self._items}
            if selected_rect is not None and self._selected_id in item_ids:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(self._accent, 2.5))
                painter.drawRoundedRect(selected_rect.adjusted(-2, -2, 2, 2), 2, 2)
                if self._interaction in ('move', 'resize'):
                    ghost = QRectF(selected_rect)
                    if self._interaction == 'move':
                        ghost.translate(self._ghost_delta)
                    else:
                        ghost.setWidth(max(8.0, ghost.width() + self._ghost_resize))
                    tint = QColor(self._accent)
                    tint.setAlpha(32)
                    painter.setBrush(tint)
                    pen = QPen(self._accent, 2)
                    pen.setStyle(Qt.PenStyle.DashLine)
                    painter.setPen(pen)
                    painter.drawRoundedRect(ghost, 2, 2)

            if self._interaction_mode == 'free':
                for item_id, rect in self._items:
                    widget_rect = self._widget_item(rect, bounds, scale)
                    selected = item_id == self._selected_id
                    handle = self._handle_rect(widget_rect, 14.0 if selected else 9.0)
                    painter.setPen(QPen(self._accent, 1.6 if selected else 1.1))
                    painter.setBrush(QColor(255, 255, 255, 236 if selected else 212))
                    painter.drawRoundedRect(handle, 2, 2)

            if self._interaction == 'swap' and self._drop_id is not None:
                target = self.item_rect(self._drop_id)
                if target is not None:
                    tint = QColor(self._accent)
                    tint.setAlpha(46)
                    painter.setBrush(tint)
                    painter.setPen(QPen(self._accent, 3))
                    painter.drawRoundedRect(target.adjusted(-2, -2, 2, 2), 3, 3)

            if self._interaction_mode == 'free' and self._canvas_design_size is not None:
                handles = self._canvas_handle_rects(bounds)
                for kind in ('right', 'bottom', 'corner'):
                    rect = handles[kind]
                    painter.setPen(QPen(self._accent, 1.4))
                    painter.setBrush(QColor(255, 255, 255, 236))
                    painter.drawRoundedRect(rect, 3, 3)
                    if kind != 'corner':
                        painter.setPen(QPen(self._accent, 1.1))
                        center = rect.center()
                        if kind == 'right':
                            painter.drawLine(QPointF(center.x(), center.y() - 4),
                                             QPointF(center.x(), center.y() + 4))
                        else:
                            painter.drawLine(QPointF(center.x() - 4, center.y()),
                                             QPointF(center.x() + 4, center.y()))

            if (self._interaction == 'canvas_resize'
                    and self._canvas_start_size is not None
                    and self._canvas_preview_size is not None):
                start_width, start_height = self._canvas_start_size
                preview_width, preview_height = self._canvas_preview_size
                ghost = QRectF(
                    bounds.left(), bounds.top(),
                    bounds.width() * preview_width / max(1, start_width),
                    bounds.height() * preview_height / max(1, start_height),
                )
                tint = QColor(self._accent)
                tint.setAlpha(28)
                painter.setBrush(tint)
                pen = QPen(self._accent, 2)
                pen.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.drawRect(ghost)
                label = f'画布 {preview_width} × {preview_height}'
                font = QFont('Microsoft YaHei UI')
                font.setPixelSize(12)
                font.setWeight(QFont.Weight.DemiBold)
                painter.setFont(font)
                metrics = QFontMetrics(font)
                label_width = metrics.horizontalAdvance(label) + 18
                label_height = metrics.height() + 10
                badge = QRectF(bounds.left() + 10, bounds.top() + 10,
                               label_width, label_height)
                badge_color = QColor(self._accent)
                badge_color.setAlpha(235)
                painter.setBrush(badge_color)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(badge, 4, 4)
                painter.setPen(QColor('#ffffff'))
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, label)


class PhotoStudio(QWidget):
    def __init__(self, show_error: Callable[[str, str], None]):
        super().__init__()
        self.setObjectName('PhotoStudio')
        self.show_error = show_error
        self.photos: list[PhotoItem] = []
        self.current_photo_id: int | None = None
        self._next_photo_id = 1
        self.canvas_items: list[CanvasPhoto | CanvasText] = []
        self.selected_canvas_id: int | None = None
        self._next_canvas_item_id = 1
        self._mode_ratios = {'collage': '4:3', 'card': 'auto', 'custom': '4:3'}
        self.style = PhotoStyle()
        self._active = False
        self._loading = True
        self._preview_error_shown = False
        pictures = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.PicturesLocation,
        ) or str(Path.home())
        self.image_dir = pictures
        self.export_dir = pictures

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_sidebar())
        root.addWidget(self._build_stage(), 1)
        root.addWidget(self._build_inspector())

        self._loading = False
        self._apply_style_to_controls()
        self.export_shortcut = QShortcut(QKeySequence('Ctrl+E'), self, activated=self.export_photo)
        self.export_shortcut.setEnabled(False)
        self._reload_photo_list()
        self._refresh_preview()

    # ---- Building -------------------------------------------------------

    def _build_sidebar(self) -> QWidget:
        sidebar = PhotoSidebar(self)
        sidebar.setFixedWidth(252)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(20, 22, 20, 16)
        layout.setSpacing(0)

        heading = QHBoxLayout()
        heading.addWidget(label('我的照片', 'SectionHeading'))
        heading.addStretch(1)
        self.count = label('0 张', 'Muted')
        heading.addWidget(self.count)
        layout.addLayout(heading)
        layout.addSpacing(14)

        self.add_button = button('添加照片', 'NewButton', 'plus', '#5d6d61')
        self.add_button.setToolTip('选择一张或多张图片')
        self.add_button.setAccessibleName('添加照片')
        self.add_button.clicked.connect(self.choose_photos)
        layout.addWidget(self.add_button)
        layout.addSpacing(9)
        layout.addWidget(label('支持拖入图片或文件夹', 'Muted'))
        layout.addSpacing(10)

        self.library_stack = QStackedWidget()
        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(4, 0, 4, 0)
        empty_layout.setSpacing(8)
        empty_layout.addSpacing(40)
        empty_icon = QLabel()
        empty_icon.setPixmap(symbol('image', 34, '#9a9e96'))
        empty_layout.addWidget(empty_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(label('还没有照片', 'EmptyTitle'), 0,
                               Qt.AlignmentFlag.AlignHCenter)
        empty_hint = label('从上方添加，或直接拖入。', 'Muted')
        empty_hint.setWordWrap(True)
        empty_hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(empty_hint)
        empty_layout.addStretch(1)
        self.library_stack.addWidget(empty)

        self.records = QListWidget(objectName='PhotoRecords')
        self.records.setAccessibleName('照片列表')
        self.records.setSpacing(2)
        self.records.setIconSize(QSize(58, 44))
        self.records.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.records.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.records.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.records.setUniformItemSizes(True)
        self.records.setAcceptDrops(False)
        palette = self.records.palette()
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor('#22251f'))
        self.records.setPalette(palette)
        self.records.currentItemChanged.connect(self._on_photo_selected)
        self.library_stack.addWidget(self.records)
        layout.addWidget(self.library_stack, 1)
        layout.addSpacing(8)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.up_button = QPushButton('上移')
        self.up_button.setObjectName('PhotoActionButton')
        self.up_button.setAccessibleName('照片上移')
        self.up_button.clicked.connect(lambda: self._move_photo(-1))
        actions.addWidget(self.up_button)
        self.down_button = QPushButton('下移')
        self.down_button.setObjectName('PhotoActionButton')
        self.down_button.setAccessibleName('照片下移')
        self.down_button.clicked.connect(lambda: self._move_photo(1))
        actions.addWidget(self.down_button)
        self.remove_button = QPushButton('移除')
        self.remove_button.setObjectName('PhotoActionButton')
        self.remove_button.setAccessibleName('移除照片')
        self.remove_button.setToolTip('从当前作品移除，不会删除原文件')
        self.remove_button.clicked.connect(self.remove_photo)
        actions.addWidget(self.remove_button)
        layout.addLayout(actions)

        sidebar.filesDropped.connect(self.import_paths)
        return sidebar

    def _build_stage(self) -> QWidget:
        stage = QFrame(objectName='PhotoWorkspace')
        layout = QVBoxLayout(stage)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        caption = QHBoxLayout()
        caption.setContentsMargins(24, 16, 24, 8)
        caption.addWidget(label('预览', 'WorkspaceHeading'))
        caption.addStretch(1)
        self.preview_remove_button = button(
            '移除照片', 'PreviewRemoveButton', 'trash', '#9b4e46',
        )
        self.preview_remove_button.setIconSize(QSize(14, 14))
        self.preview_remove_button.setToolTip('移除当前选中的对象或照片 (Delete)')
        self.preview_remove_button.setAccessibleName('移除当前对象')
        self.preview_remove_button.clicked.connect(self._remove_from_preview)
        self.preview_remove_button.hide()
        caption.addWidget(self.preview_remove_button)
        caption.addSpacing(8)
        self.preview_mode = label('等待添加', 'PreviewMode')
        caption.addWidget(self.preview_mode)
        caption.addSpacing(8)
        self.clear_all_button = button('全部清空', 'ClearPhotosButton', 'trash', '#9b4e46')
        self.clear_all_button.setIconSize(QSize(14, 14))
        self.clear_all_button.setToolTip('一键清空当前作品中的全部照片和画布对象')
        self.clear_all_button.setAccessibleName('全部清空')
        self.clear_all_button.clicked.connect(self._clear_all)
        self.clear_all_button.hide()
        caption.addWidget(self.clear_all_button)
        layout.addLayout(caption)

        self.preview = PhotoPreview()
        self.preview.itemClicked.connect(self._on_preview_item_clicked)
        self.preview.backgroundClicked.connect(self._on_preview_background_clicked)
        self.preview.swapRequested.connect(self._on_preview_swap)
        self.preview.moveRequested.connect(self._on_canvas_move)
        self.preview.resizeRequested.connect(self._on_canvas_resize)
        self.preview.canvasResizeRequested.connect(self._on_preview_canvas_resize)
        self.preview_remove_shortcut = QShortcut(QKeySequence('Delete'), self.preview)
        self.preview_remove_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.preview_remove_shortcut.activated.connect(self._remove_from_preview)
        layout.addWidget(self.preview, 1)

        footer = QFrame(objectName='PreviewFooter')
        footer.setFixedHeight(38)
        row = QHBoxLayout(footer)
        row.setContentsMargins(24, 0, 24, 0)
        row.setSpacing(12)
        self.dimensions = label('等待添加照片', 'Muted')
        row.addWidget(self.dimensions)
        self.export_note = label('', 'SavedNote')
        row.addWidget(self.export_note)
        row.addStretch(1)
        self.photo_summary = label('0 张', 'Muted')
        row.addWidget(self.photo_summary)
        layout.addWidget(footer)
        return stage

    def _add_grid_row(self, grid: QGridLayout, row: int, text: str,
                      widget: QWidget) -> None:
        field = label(text, 'MiniLabel')
        field.setBuddy(widget)
        grid.addWidget(field, row, 0, Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(widget, row, 1)

    def _build_inspector(self) -> QWidget:
        panel = QFrame(objectName='PhotoInspector')
        panel.setFixedWidth(306)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(objectName='PhotoInspectorScroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setAccessibleName('照片工坊设置')
        content = QWidget(objectName='PhotoInspectorContent')
        layout = QVBoxLayout(content)
        layout.setContentsMargins(22, 22, 22, 14)
        layout.setSpacing(0)

        layout.addWidget(label('照片工坊', 'SectionHeading'))
        layout.addSpacing(18)
        layout.addWidget(label('效果', 'FieldLabel'))
        layout.addSpacing(9)

        top_grid = QGridLayout()
        top_grid.setHorizontalSpacing(10)
        top_grid.setVerticalSpacing(8)
        top_grid.setColumnStretch(1, 1)
        top_grid.setColumnMinimumWidth(0, 58)

        self.mode_combo = SelectBox()
        self.mode_combo.setObjectName('SelectInput')
        self.mode_combo.setAccessibleName('处理模式')
        self.mode_combo.addItem('照片拼贴', 'collage')
        self.mode_combo.addItem('照片画框卡片', 'card')
        self.mode_combo.addItem('自由画布', 'custom')
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)

        self.ratio_combo = SelectBox()
        self.ratio_combo.setObjectName('SelectInput')
        self.ratio_combo.setAccessibleName('画布比例')
        for value, text in PHOTO_RATIO_OPTIONS:
            self.ratio_combo.addItem(text, value)
        self.ratio_combo.currentIndexChanged.connect(self._on_control_changed)

        self.width_combo = SelectBox()
        self.width_combo.setObjectName('SelectInput')
        self.width_combo.setAccessibleName('导出宽度')
        for width, caption in zip(PHOTO_WIDTHS, ('标准', '高清', '超清')):
            self.width_combo.addItem(f'{width} px · {caption}', width)
        self.width_combo.currentIndexChanged.connect(self._on_control_changed)

        self._add_grid_row(top_grid, 0, '模式', self.mode_combo)
        self.ratio_field_label = label('画布比例', 'MiniLabel')
        self.ratio_field_label.setBuddy(self.ratio_combo)
        top_grid.addWidget(self.ratio_field_label, 1, 0, Qt.AlignmentFlag.AlignVCenter)
        top_grid.addWidget(self.ratio_combo, 1, 1)
        self._add_grid_row(top_grid, 2, '导出宽度', self.width_combo)
        layout.addLayout(top_grid)
        layout.addSpacing(16)

        self.collage_box = QWidget()
        collage_layout = QVBoxLayout(self.collage_box)
        collage_layout.setContentsMargins(0, 0, 0, 0)
        collage_layout.setSpacing(0)
        collage_layout.addWidget(label('拼贴布局', 'FieldLabel'))
        collage_layout.addSpacing(9)
        self.layout_combo = SelectBox()
        self.layout_combo.setObjectName('SelectInput')
        self.layout_combo.setAccessibleName('拼贴布局')
        for key in COLLAGE_LAYOUT_ORDER:
            self.layout_combo.addItem(COLLAGE_LAYOUTS[key].label, key)
        self.layout_combo.currentIndexChanged.connect(self._on_control_changed)
        collage_layout.addWidget(self.layout_combo)
        collage_layout.addSpacing(12)

        collage_grid = QGridLayout()
        collage_grid.setHorizontalSpacing(10)
        collage_grid.setVerticalSpacing(8)
        collage_grid.setColumnStretch(1, 1)
        collage_grid.setColumnMinimumWidth(0, 58)

        self.collage_gap_spin = NumberBox()
        self.collage_gap_spin.setRange(0, 48)
        self.collage_gap_spin.setSingleStep(2)
        self.collage_gap_spin.setSuffix(' px')
        self.collage_gap_spin.setAccessibleName('拼贴间距')
        self.collage_gap_spin.valueChanged.connect(self._on_control_changed)

        self.collage_margin_spin = NumberBox()
        self.collage_margin_spin.setRange(24, 160)
        self.collage_margin_spin.setSingleStep(4)
        self.collage_margin_spin.setSuffix(' px')
        self.collage_margin_spin.setAccessibleName('画布外边距')
        self.collage_margin_spin.valueChanged.connect(self._on_control_changed)

        self.collage_radius_spin = NumberBox()
        self.collage_radius_spin.setRange(0, 80)
        self.collage_radius_spin.setSingleStep(2)
        self.collage_radius_spin.setSuffix(' px')
        self.collage_radius_spin.setAccessibleName('格子圆角')
        self.collage_radius_spin.valueChanged.connect(self._on_control_changed)

        self.background_combo = SelectBox()
        self.background_combo.setObjectName('SelectInput')
        self.background_combo.setAccessibleName('背景颜色')
        for key in PHOTO_BACKGROUND_ORDER:
            self.background_combo.addItem(PHOTO_BACKGROUNDS[key][0], key)
        self.background_combo.currentIndexChanged.connect(self._on_control_changed)

        self._add_grid_row(collage_grid, 0, '间距', self.collage_gap_spin)
        self._add_grid_row(collage_grid, 1, '外边距', self.collage_margin_spin)
        self._add_grid_row(collage_grid, 2, '圆角', self.collage_radius_spin)
        self._add_grid_row(collage_grid, 3, '背景', self.background_combo)
        collage_layout.addLayout(collage_grid)
        collage_layout.addSpacing(8)
        hint = label('按左侧照片顺序填入格子，多出的照片不会出现在拼贴里。', 'Muted')
        hint.setWordWrap(True)
        collage_layout.addWidget(hint)
        layout.addWidget(self.collage_box)
        layout.addSpacing(16)

        self.card_box = QWidget()
        card_layout = QVBoxLayout(self.card_box)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)
        card_layout.addWidget(label('照片卡片', 'FieldLabel'))
        card_layout.addSpacing(9)
        card_grid = QGridLayout()
        card_grid.setHorizontalSpacing(10)
        card_grid.setVerticalSpacing(8)
        card_grid.setColumnStretch(1, 1)
        card_grid.setColumnMinimumWidth(0, 58)

        self.card_pad_left_spin = NumberBox()
        self.card_pad_left_spin.setRange(0, 300)
        self.card_pad_left_spin.setSingleStep(4)
        self.card_pad_left_spin.setSuffix(' px')
        self.card_pad_left_spin.setAccessibleName('左留白')
        self.card_pad_left_spin.valueChanged.connect(self._on_control_changed)

        self.card_pad_right_spin = NumberBox()
        self.card_pad_right_spin.setRange(0, 300)
        self.card_pad_right_spin.setSingleStep(4)
        self.card_pad_right_spin.setSuffix(' px')
        self.card_pad_right_spin.setAccessibleName('右留白')
        self.card_pad_right_spin.valueChanged.connect(self._on_control_changed)

        self.card_pad_top_spin = NumberBox()
        self.card_pad_top_spin.setRange(0, 300)
        self.card_pad_top_spin.setSingleStep(4)
        self.card_pad_top_spin.setSuffix(' px')
        self.card_pad_top_spin.setAccessibleName('上留白')
        self.card_pad_top_spin.valueChanged.connect(self._on_control_changed)

        self.card_pad_bottom_spin = NumberBox()
        self.card_pad_bottom_spin.setRange(0, 300)
        self.card_pad_bottom_spin.setSingleStep(4)
        self.card_pad_bottom_spin.setSuffix(' px')
        self.card_pad_bottom_spin.setAccessibleName('下留白')
        self.card_pad_bottom_spin.valueChanged.connect(self._on_control_changed)

        self.card_radius_spin = NumberBox()
        self.card_radius_spin.setRange(0, 80)
        self.card_radius_spin.setSingleStep(2)
        self.card_radius_spin.setSuffix(' px')
        self.card_radius_spin.setAccessibleName('照片圆角')
        self.card_radius_spin.valueChanged.connect(self._on_control_changed)

        self.blur_spin = NumberBox()
        self.blur_spin.setRange(0, 40)
        self.blur_spin.setSingleStep(2)
        self.blur_spin.setSuffix(' 级')
        self.blur_spin.setAccessibleName('背景模糊')
        self.blur_spin.valueChanged.connect(self._on_control_changed)

        self._add_grid_row(card_grid, 0, '左留白', self.card_pad_left_spin)
        self._add_grid_row(card_grid, 1, '右留白', self.card_pad_right_spin)
        self._add_grid_row(card_grid, 2, '上留白', self.card_pad_top_spin)
        self._add_grid_row(card_grid, 3, '下留白', self.card_pad_bottom_spin)
        self._add_grid_row(card_grid, 4, '圆角', self.card_radius_spin)
        self._add_grid_row(card_grid, 5, '背景模糊', self.blur_spin)
        card_layout.addLayout(card_grid)
        card_layout.addSpacing(14)
        card_layout.addWidget(label('卡片文字', 'FieldLabel'))
        card_layout.addSpacing(6)
        self.title_edit = QLineEdit(objectName='TitleInput')
        self.title_edit.setAccessibleName('卡片标题')
        self.title_edit.setMaxLength(40)
        self.title_edit.setPlaceholderText('标题（可选）')
        self.title_edit.textChanged.connect(self._on_control_changed)
        card_layout.addWidget(self.title_edit)
        card_layout.addSpacing(7)
        self.subtitle_edit = QLineEdit(objectName='TitleInput')
        self.subtitle_edit.setAccessibleName('卡片副标题')
        self.subtitle_edit.setMaxLength(60)
        self.subtitle_edit.setPlaceholderText('副标题（可选）')
        self.subtitle_edit.textChanged.connect(self._on_control_changed)
        card_layout.addWidget(self.subtitle_edit)
        card_layout.addSpacing(6)
        hint = label('“自适应”会按照片比例和四边留白决定画布尺寸；文字显示在照片下方。卡片使用左侧选中的照片。', 'Muted')
        hint.setWordWrap(True)
        card_layout.addWidget(hint)
        layout.addWidget(self.card_box)
        layout.addSpacing(16)

        self.custom_box = QWidget()
        custom_layout = QVBoxLayout(self.custom_box)
        custom_layout.setContentsMargins(0, 0, 0, 0)
        custom_layout.setSpacing(0)
        custom_layout.addWidget(label('自由画布', 'FieldLabel'))
        custom_layout.addSpacing(9)

        custom_size_grid = QGridLayout()
        custom_size_grid.setHorizontalSpacing(10)
        custom_size_grid.setVerticalSpacing(8)
        custom_size_grid.setColumnStretch(1, 1)
        custom_size_grid.setColumnMinimumWidth(0, 58)
        self.custom_width_spin = NumberBox()
        self.custom_width_spin.setRange(200, 100_000_000)
        self.custom_width_spin.setSingleStep(50)
        self.custom_width_spin.setSuffix(' px')
        self.custom_width_spin.setAccessibleName('自由画布宽度')
        self.custom_width_spin.valueChanged.connect(self._on_custom_canvas_size_changed)
        self.custom_height_spin = NumberBox()
        self.custom_height_spin.setRange(200, 100_000_000)
        self.custom_height_spin.setSingleStep(50)
        self.custom_height_spin.setSuffix(' px')
        self.custom_height_spin.setAccessibleName('自由画布高度')
        self.custom_height_spin.valueChanged.connect(self._on_custom_canvas_size_changed)
        self.export_padding_spin = NumberBox()
        self.export_padding_spin.setRange(0, 400)
        self.export_padding_spin.setSingleStep(4)
        self.export_padding_spin.setSuffix(' px')
        self.export_padding_spin.setAccessibleName('导出裁剪留白')
        self.export_padding_spin.valueChanged.connect(self._on_control_changed)
        self._add_grid_row(custom_size_grid, 0, '画布宽', self.custom_width_spin)
        self._add_grid_row(custom_size_grid, 1, '画布高', self.custom_height_spin)
        self._add_grid_row(custom_size_grid, 2, '导出留白', self.export_padding_spin)
        custom_layout.addLayout(custom_size_grid)
        custom_layout.addSpacing(10)
        self.reset_canvas_button = QPushButton('恢复默认排版')
        self.reset_canvas_button.setObjectName('PhotoActionButton')
        self.reset_canvas_button.setToolTip(
            '把画布尺寸、背景、圆角、导出留白，以及照片和文字框的位置与大小恢复为默认；'
            '保留文字内容、字体和颜色',
        )
        self.reset_canvas_button.setAccessibleName('恢复默认排版')
        self.reset_canvas_button.clicked.connect(self.reset_canvas_defaults)
        custom_layout.addWidget(self.reset_canvas_button)
        custom_layout.addSpacing(10)

        background_row = QHBoxLayout()
        background_row.setSpacing(8)
        background_row.addWidget(label('背景色', 'MiniLabel'))
        self.bg_swatch = QLabel()
        self.bg_swatch.setFixedSize(30, 28)
        background_row.addWidget(self.bg_swatch)
        self.background_color_button = QPushButton('选择颜色…')
        self.background_color_button.setObjectName('SmallButton')
        self.background_color_button.setAccessibleName('选择背景纯色')
        self.background_color_button.clicked.connect(self._pick_background_color)
        background_row.addWidget(self.background_color_button)
        background_row.addStretch(1)
        custom_layout.addLayout(background_row)
        custom_layout.addSpacing(10)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self.add_canvas_photo_button = QPushButton('加入选中照片')
        self.add_canvas_photo_button.setObjectName('PhotoActionButton')
        self.add_canvas_photo_button.clicked.connect(self._add_selected_photo_to_canvas)
        add_row.addWidget(self.add_canvas_photo_button)
        self.add_all_photos_button = QPushButton('加入全部照片')
        self.add_all_photos_button.setObjectName('PhotoActionButton')
        self.add_all_photos_button.clicked.connect(self._add_all_photos_to_canvas)
        add_row.addWidget(self.add_all_photos_button)
        custom_layout.addLayout(add_row)
        custom_layout.addSpacing(6)
        self.add_text_button = QPushButton('添加文字框')
        self.add_text_button.setObjectName('PhotoActionButton')
        self.add_text_button.clicked.connect(self._add_canvas_text)
        custom_layout.addWidget(self.add_text_button)
        custom_layout.addSpacing(9)
        custom_layout.addWidget(label('照片圆角', 'MiniLabel'))
        custom_layout.addSpacing(4)
        self.custom_radius_spin = NumberBox()
        self.custom_radius_spin.setRange(0, 120)
        self.custom_radius_spin.setSingleStep(4)
        self.custom_radius_spin.setSuffix(' px')
        self.custom_radius_spin.setAccessibleName('自由画布照片圆角')
        self.custom_radius_spin.valueChanged.connect(self._on_control_changed)
        custom_layout.addWidget(self.custom_radius_spin)
        custom_layout.addSpacing(12)

        self.custom_hint = label(
            '画布宽高可自由调大，也可拖预览中画布的右边、下边或右下角方块；'
            '拖照片/文字框右下角小方块可缩放，拖动对象可移动。'
            '导出会自动裁剪到有效内容并加上留白。', 'Muted',
        )
        self.custom_hint.setWordWrap(True)
        custom_layout.addWidget(self.custom_hint)
        custom_layout.addSpacing(9)
        self.object_editor = QWidget()
        object_layout = QVBoxLayout(self.object_editor)
        object_layout.setContentsMargins(0, 0, 0, 0)
        object_layout.setSpacing(0)
        self.object_label = label('未选择对象', 'FieldLabel')
        object_layout.addWidget(self.object_label)
        object_layout.addSpacing(7)
        self.object_editor_box = QWidget()
        object_editor_layout = QVBoxLayout(self.object_editor_box)
        object_editor_layout.setContentsMargins(0, 0, 0, 0)
        object_editor_layout.setSpacing(0)
        self.text_editor_box = QWidget()
        text_editor_layout = QVBoxLayout(self.text_editor_box)
        text_editor_layout.setContentsMargins(0, 0, 0, 0)
        text_editor_layout.setSpacing(0)
        self.text_content_edit = QPlainTextEdit()
        self.text_content_edit.setPlaceholderText('输入文字…')
        self.text_content_edit.setFixedHeight(68)
        self.text_content_edit.setAccessibleName('文字框内容')
        self.text_content_edit.textChanged.connect(self._on_selected_text_changed)
        text_editor_layout.addWidget(self.text_content_edit)
        text_editor_layout.addSpacing(8)
        self.font_combo = SelectBox()
        self.font_combo.setObjectName('SelectInput')
        self.font_combo.setAccessibleName('文字框字体')
        for key in PHOTO_FONT_ORDER:
            self.font_combo.addItem(PHOTO_FONT_LABELS[key], key)
        self.font_combo.currentIndexChanged.connect(self._on_selected_text_style_changed)
        text_editor_layout.addWidget(self.font_combo)
        text_editor_layout.addSpacing(7)
        self.text_size_spin = NumberBox()
        self.text_size_spin.setRange(12, 5000)
        self.text_size_spin.setSingleStep(2)
        self.text_size_spin.setSuffix(' px')
        self.text_size_spin.setAccessibleName('文字框字号')
        self.text_size_spin.valueChanged.connect(self._on_selected_text_style_changed)
        text_editor_layout.addWidget(self.text_size_spin)
        text_editor_layout.addSpacing(7)
        text_color_row = QHBoxLayout()
        text_color_row.setSpacing(8)
        text_color_row.addWidget(label('文字颜色', 'MiniLabel'))
        self.text_color_swatch = QLabel()
        self.text_color_swatch.setFixedSize(30, 26)
        text_color_row.addWidget(self.text_color_swatch)
        self.text_color_button = QPushButton('选择颜色…')
        self.text_color_button.setObjectName('SmallButton')
        self.text_color_button.clicked.connect(self._pick_text_color)
        text_color_row.addWidget(self.text_color_button)
        text_color_row.addStretch(1)
        text_editor_layout.addLayout(text_color_row)
        object_editor_layout.addWidget(self.text_editor_box)
        object_editor_layout.addSpacing(8)
        layer_row = QHBoxLayout()
        layer_row.setSpacing(6)
        self.raise_button = QPushButton('上移一层')
        self.raise_button.setObjectName('PhotoActionButton')
        self.raise_button.clicked.connect(lambda: self._move_selected_layer(1))
        layer_row.addWidget(self.raise_button)
        self.lower_button = QPushButton('下移一层')
        self.lower_button.setObjectName('PhotoActionButton')
        self.lower_button.clicked.connect(lambda: self._move_selected_layer(-1))
        layer_row.addWidget(self.lower_button)
        object_editor_layout.addLayout(layer_row)
        object_editor_layout.addSpacing(6)
        self.remove_object_button = QPushButton('移除对象')
        self.remove_object_button.setObjectName('RemoveMovieButton')
        self.remove_object_button.clicked.connect(self._remove_selected_canvas_object)
        object_editor_layout.addWidget(self.remove_object_button)
        object_layout.addWidget(self.object_editor_box)
        custom_layout.addWidget(self.object_editor)
        self.object_editor.hide()
        layout.addWidget(self.custom_box)
        layout.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        footer = QWidget(objectName='PhotoInspectorFooter')
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(22, 12, 22, 14)
        footer_layout.setSpacing(0)
        self.export_button = button('导出照片 PNG', 'ExportButton', 'download', '#f8f8f3')
        self.export_button.setIconSize(QSize(16, 16))
        self.export_button.setToolTip('导出照片 PNG (Ctrl+E)')
        self.export_button.setAccessibleName('导出照片 PNG')
        self.export_button.clicked.connect(self.export_photo)
        footer_layout.addWidget(self.export_button)
        outer.addWidget(footer)
        return panel

    # ---- Style controls -------------------------------------------------

    def _style_from_controls(self) -> PhotoStyle:
        mode = str(self.mode_combo.currentData())
        if mode == 'collage':
            radius = self.collage_radius_spin.value()
        elif mode == 'card':
            radius = self.card_radius_spin.value()
        else:
            radius = self.custom_radius_spin.value()
        return PhotoStyle(
            mode=mode,
            ratio=str(self.ratio_combo.currentData()),
            background=str(self.background_combo.currentData()),
            layout=str(self.layout_combo.currentData()),
            margin=self.collage_margin_spin.value(),
            gap=self.collage_gap_spin.value(),
            radius=radius,
            blur=self.blur_spin.value(),
            width=int(self.width_combo.currentData()),
            title=self.title_edit.text(),
            subtitle=self.subtitle_edit.text(),
            pad_left=self.card_pad_left_spin.value(),
            pad_right=self.card_pad_right_spin.value(),
            pad_top=self.card_pad_top_spin.value(),
            pad_bottom=self.card_pad_bottom_spin.value(),
            background_color=self.style.background_color,
            custom_width=self.custom_width_spin.value(),
            custom_height=self.custom_height_spin.value(),
            export_padding=self.export_padding_spin.value(),
        ).normalized()

    def _populate_ratio_options(self, mode: str, selected: str | None) -> None:
        self.ratio_combo.blockSignals(True)
        try:
            self.ratio_combo.clear()
            if mode == 'card':
                self.ratio_combo.addItem('自适应（按原图）', 'auto')
            for value, text in PHOTO_RATIO_OPTIONS:
                self.ratio_combo.addItem(text, value)
            index = self.ratio_combo.findData(selected)
            self.ratio_combo.setCurrentIndex(index if index >= 0 else 0)
        finally:
            self.ratio_combo.blockSignals(False)

    def _update_background_swatch(self) -> None:
        self.bg_swatch.setStyleSheet(
            f'background-color: {self.style.background_color}; '
            'border: 1px solid #c8c8c0; border-radius: 3px;',
        )

    @staticmethod
    def _set_swatch(widget: QLabel, color: str) -> None:
        widget.setStyleSheet(
            f'background-color: {color}; border: 1px solid #c8c8c0; border-radius: 3px;',
        )

    def _apply_style_to_controls(self) -> None:
        was_loading = self._loading
        self._loading = True
        try:
            self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(self.style.mode)))
            self._populate_ratio_options(self.style.mode, self.style.ratio)
            self.width_combo.setCurrentIndex(max(0, self.width_combo.findData(self.style.width)))
            self.layout_combo.setCurrentIndex(max(0, self.layout_combo.findData(self.style.layout)))
            self.collage_gap_spin.setValue(self.style.gap)
            self.collage_margin_spin.setValue(self.style.margin)
            self.card_pad_left_spin.setValue(self.style.pad_left)
            self.card_pad_right_spin.setValue(self.style.pad_right)
            self.card_pad_top_spin.setValue(self.style.pad_top)
            self.card_pad_bottom_spin.setValue(self.style.pad_bottom)
            self.collage_radius_spin.setValue(self.style.radius)
            self.card_radius_spin.setValue(self.style.radius)
            self.custom_radius_spin.setValue(self.style.radius)
            self.blur_spin.setValue(self.style.blur)
            self.background_combo.setCurrentIndex(max(0, self.background_combo.findData(self.style.background)))
            self.custom_width_spin.setValue(self.style.custom_width)
            self.custom_height_spin.setValue(self.style.custom_height)
            self.export_padding_spin.setValue(self.style.export_padding)
            self.title_edit.setText(self.style.title)
            self.subtitle_edit.setText(self.style.subtitle)
            self._update_background_swatch()
            self._mode_ratios[self.style.mode] = self.style.ratio
        finally:
            self._loading = was_loading
        self._apply_mode_visibility()
        self._update_custom_object_editor()

    def _apply_mode_visibility(self) -> None:
        mode = self.mode_combo.currentData()
        self.collage_box.setVisible(mode == 'collage')
        self.card_box.setVisible(mode == 'card')
        self.custom_box.setVisible(mode == 'custom')
        self.ratio_field_label.setVisible(mode != 'custom')
        self.ratio_combo.setVisible(mode != 'custom')

    def _on_mode_changed(self, index: int) -> None:
        if self._loading:
            return
        old_mode = self.style.mode
        new_mode = str(self.mode_combo.currentData())
        if new_mode == old_mode:
            return
        self._mode_ratios[old_mode] = self.style.ratio
        if new_mode == 'card':
            desired = self._mode_ratios.get('card', 'auto')
        elif new_mode == 'custom':
            desired = self._mode_ratios.get('custom', '1:1')
            if desired == 'auto':
                desired = '1:1'
        else:
            desired = self._mode_ratios.get('collage', '4:3')
            if desired == 'auto':
                desired = '4:3'
        self._populate_ratio_options(new_mode, desired)
        new_style = self._style_from_controls()
        self._mode_ratios[new_mode] = new_style.ratio
        self.style = new_style
        self._apply_mode_visibility()
        self._update_custom_object_editor()
        self._refresh_preview()

    def _on_custom_canvas_size_changed(self, *args) -> None:
        if self._loading:
            return
        new_style = self._style_from_controls()
        if new_style == self.style:
            return
        self.style = new_style
        self._clamp_canvas_items()
        self._refresh_preview()

    def _clamp_canvas_items(self) -> None:
        width, height = self.style.custom_width, self.style.custom_height
        photos = {photo.id: photo.image for photo in self.photos}
        changed = False
        for index, item in enumerate(self.canvas_items):
            updated = item
            if updated.width > width:
                updated = replace(updated, x=0.0, width=float(width))
            bounds = custom_item_bounds(self.style, photos, [updated], scale=1.0)[updated.uid]
            new_x = min(max(0.0, updated.x), max(0.0, width - bounds.width()))
            new_y = min(max(0.0, updated.y), max(0.0, height - bounds.height()))
            if abs(new_x - updated.x) > 0.01 or abs(new_y - updated.y) > 0.01:
                updated = replace(updated, x=round(new_x, 2), y=round(new_y, 2))
            if updated != item:
                self.canvas_items[index] = updated
                changed = True
        if changed:
            self._update_custom_object_editor()

    def _on_control_changed(self, *args) -> None:
        if self._loading:
            return
        new_style = self._style_from_controls()
        if new_style == self.style:
            return
        self._mode_ratios[new_style.mode] = new_style.ratio
        self.style = new_style
        self._refresh_preview()

    # ---- Free canvas objects -------------------------------------------

    def _canvas_item_by_uid(self, uid: int | None) -> CanvasPhoto | CanvasText | None:
        if uid is None:
            return None
        return next((item for item in self.canvas_items if item.uid == uid), None)

    def _selected_canvas_item(self) -> CanvasPhoto | CanvasText | None:
        return self._canvas_item_by_uid(self.selected_canvas_id)

    def _replace_canvas_item(self, updated: CanvasPhoto | CanvasText) -> None:
        for index, item in enumerate(self.canvas_items):
            if item.uid == updated.uid:
                self.canvas_items[index] = updated
                return

    def _update_custom_object_editor(self) -> None:
        item = self._selected_canvas_item()
        if item is None or self.style.mode != 'custom':
            self.object_editor.hide()
            return
        self.object_editor.show()
        was_loading = self._loading
        self._loading = True
        try:
            if isinstance(item, CanvasText):
                self.object_label.setText('已选：文字框')
                self.text_editor_box.show()
                if self.text_content_edit.toPlainText() != item.text:
                    self.text_content_edit.setPlainText(item.text)
                self.font_combo.setCurrentIndex(max(0, self.font_combo.findData(item.font)))
                self.text_size_spin.setValue(item.size)
                self._set_swatch(self.text_color_swatch, item.color)
            else:
                self.object_label.setText('已选：照片')
                self.text_editor_box.hide()
        finally:
            self._loading = was_loading

    def _pick_background_color(self) -> None:
        color = QColorDialog.getColor(
            QColor(self.style.background_color), self, '选择背景纯色',
        )
        if not color.isValid():
            return
        self.style = replace(self.style, background_color=color.name())
        self._update_background_swatch()
        self._refresh_preview()

    def _pick_text_color(self) -> None:
        item = self._selected_canvas_item()
        if not isinstance(item, CanvasText):
            return
        color = QColorDialog.getColor(QColor(item.color), self, '选择文字颜色')
        if not color.isValid():
            return
        self._replace_canvas_item(replace(item, color=color.name()))
        self._set_swatch(self.text_color_swatch, color.name())
        self._refresh_preview()

    @staticmethod
    def _default_photo_geometry(photo: PhotoItem, index: int,
                                width: int, height: int) -> tuple[float, float, float]:
        aspect = photo.image.width() / max(1, photo.image.height())
        photo_width = width * 0.46
        photo_height = photo_width / max(0.05, aspect)
        if photo_height > height * 0.72:
            photo_width *= (height * 0.72) / photo_height
            photo_height = height * 0.72
        offset = (index % 6) * 0.035 * min(width, height)
        x = min(max(0.0, width - photo_width), width * 0.08 + offset)
        y = min(max(0.0, height - photo_height), height * 0.08 + offset)
        return round(x, 2), round(y, 2), round(photo_width, 2)

    @staticmethod
    def _default_text_geometry(index: int, width: int, height: int,
                               ) -> tuple[float, float, float, int]:
        offset = (index % 5) * 0.04 * min(width, height)
        text_width = width * 0.46
        font_size = max(18, min(5000, round(56 * width / 1600)))
        x = min(max(0.0, width - text_width), width * 0.12 + offset)
        y = min(height * 0.16 + offset, max(0.0, height - font_size * 1.5))
        return round(x, 2), round(y, 2), round(text_width, 2), font_size

    def _add_canvas_photo(self, photo: PhotoItem) -> CanvasPhoto:
        width, height = self.style.custom_width, self.style.custom_height
        x, y, photo_width = self._default_photo_geometry(
            photo, len(self.canvas_items), width, height,
        )
        item = CanvasPhoto(
            self._next_canvas_item_id, photo.id,
            x, y, photo_width,
        )
        self._next_canvas_item_id += 1
        self.canvas_items.append(item)
        return item

    def _add_selected_photo_to_canvas(self) -> None:
        photo = self._photo_by_id(self.current_photo_id) or (self.photos[0] if self.photos else None)
        if photo is None:
            self.show_error('请先选择照片', '请先在左侧「我的照片」中添加并选择一张照片。')
            return
        item = self._add_canvas_photo(photo)
        self.selected_canvas_id = item.uid
        self._refresh_preview()
        self._update_custom_object_editor()

    def _add_all_photos_to_canvas(self) -> None:
        if not self.photos:
            self.show_error('请先添加照片', '请先在左侧添加至少一张照片。')
            return
        added: list[CanvasPhoto] = []
        for photo in self.photos:
            added.append(self._add_canvas_photo(photo))
        self.selected_canvas_id = added[-1].uid
        self._refresh_preview()
        self._update_custom_object_editor()

    def _add_canvas_text(self) -> None:
        background = QColor(self.style.background_color)
        color = '#f8f2e7' if background.lightness() < 118 else '#3b342d'
        width, height = self.style.custom_width, self.style.custom_height
        x, y, text_width, font_size = self._default_text_geometry(
            len(self.canvas_items), width, height,
        )
        item = CanvasText(
            uid=self._next_canvas_item_id,
            text='写下这一刻',
            x=x,
            y=y,
            width=text_width,
            font='hand',
            size=font_size,
            color=color,
        )
        self._next_canvas_item_id += 1
        self.canvas_items.append(item)
        self.selected_canvas_id = item.uid
        self._refresh_preview()
        self._update_custom_object_editor()

    def reset_canvas_defaults(self) -> None:
        if self.style.mode != 'custom':
            return
        defaults = PhotoStyle()
        width, height = defaults.custom_width, defaults.custom_height
        photo_map = {photo.id: photo for photo in self.photos}
        reset_items: list[CanvasPhoto | CanvasText] = []
        for index, item in enumerate(self.canvas_items):
            if isinstance(item, CanvasPhoto):
                photo = photo_map.get(item.photo_id)
                if photo is None:
                    continue
                x, y, item_width = self._default_photo_geometry(photo, index, width, height)
                reset_items.append(replace(item, x=x, y=y, width=item_width))
            else:
                x, y, text_width, font_size = self._default_text_geometry(index, width, height)
                reset_items.append(replace(
                    item, x=x, y=y, width=text_width, size=font_size,
                ))
        self.canvas_items = reset_items
        if self._selected_canvas_item() is None:
            self.selected_canvas_id = None
        self.style = replace(
            self.style,
            custom_width=width,
            custom_height=height,
            background_color=defaults.background_color,
            radius=defaults.radius,
            export_padding=defaults.export_padding,
        ).normalized()
        self._apply_style_to_controls()
        self._clamp_canvas_items()
        self._refresh_preview()
        self._update_custom_object_editor()
        self.export_note.setText('已恢复默认排版')

    def _on_selected_text_changed(self) -> None:
        if self._loading:
            return
        item = self._selected_canvas_item()
        if not isinstance(item, CanvasText):
            return
        updated = replace(item, text=self.text_content_edit.toPlainText())
        if updated != item:
            self._replace_canvas_item(updated)
            self._refresh_preview()

    def _on_selected_text_style_changed(self, *args) -> None:
        if self._loading:
            return
        item = self._selected_canvas_item()
        if not isinstance(item, CanvasText):
            return
        updated = replace(
            item,
            font=str(self.font_combo.currentData()),
            size=self.text_size_spin.value(),
        )
        if updated != item:
            self._replace_canvas_item(updated)
            self._refresh_preview()

    def _move_selected_layer(self, direction: int) -> None:
        item = self._selected_canvas_item()
        if item is None:
            return
        index = next(i for i, current in enumerate(self.canvas_items) if current.uid == item.uid)
        target = index + direction
        if target < 0 or target >= len(self.canvas_items):
            return
        self.canvas_items[index], self.canvas_items[target] = (
            self.canvas_items[target], self.canvas_items[index],
        )
        self._refresh_preview()

    def _remove_selected_canvas_object(self) -> None:
        item = self._selected_canvas_item()
        if item is None:
            return
        self.canvas_items = [current for current in self.canvas_items if current.uid != item.uid]
        self.selected_canvas_id = None
        self._update_custom_object_editor()
        self._refresh_preview()

    def _on_preview_item_clicked(self, item_id: int) -> None:
        if self.style.mode == 'custom':
            if self._canvas_item_by_uid(item_id) is None:
                return
            self.selected_canvas_id = item_id
            self.preview.set_selected(item_id)
            self._update_custom_object_editor()
            self._update_preview_remove_button()
        elif self.style.mode == 'collage':
            self._select_photo(item_id)

    def _on_preview_background_clicked(self) -> None:
        if self.style.mode == 'custom' and self.selected_canvas_id is not None:
            self.selected_canvas_id = None
            self.preview.set_selected(None)
            self._update_custom_object_editor()
            self._update_preview_remove_button()

    def _on_preview_swap(self, first_photo_id: int, second_photo_id: int) -> None:
        if self.style.mode != 'collage' or first_photo_id == second_photo_id:
            return
        first = next((i for i, photo in enumerate(self.photos) if photo.id == first_photo_id), None)
        second = next((i for i, photo in enumerate(self.photos) if photo.id == second_photo_id), None)
        if first is None or second is None:
            return
        self.photos[first], self.photos[second] = self.photos[second], self.photos[first]
        self._reload_photo_list(select_id=first_photo_id)
        self._refresh_preview()

    def _on_canvas_move(self, uid: int, dx: float, dy: float) -> None:
        if self.style.mode != 'custom':
            return
        item = self._canvas_item_by_uid(uid)
        if item is None:
            return
        width, height = self.style.custom_width, self.style.custom_height
        photos = {photo.id: photo.image for photo in self.photos}
        bounds = custom_item_bounds(self.style, photos, [item], scale=1.0)[item.uid]
        new_x = min(max(0.0, item.x + dx * width), max(0.0, width - item.width))
        new_y = min(max(0.0, item.y + dy * height), max(0.0, height - bounds.height()))
        updated = replace(item, x=round(new_x, 2), y=round(new_y, 2))
        if updated != item:
            self._replace_canvas_item(updated)
            self._refresh_preview()

    def _on_canvas_resize(self, uid: int, width_delta: float) -> None:
        if self.style.mode != 'custom':
            return
        item = self._canvas_item_by_uid(uid)
        if item is None:
            return
        width = self.style.custom_width
        new_width = min(
            max(item.width + width_delta * width, 32.0),
            max(32.0, width - item.x),
        )
        updated = replace(item, width=round(new_width, 2))
        if updated != item:
            self._replace_canvas_item(updated)
            self._refresh_preview()

    def _on_preview_canvas_resize(self, width: int, height: int) -> None:
        if self.style.mode != 'custom':
            return
        width = min(max(int(width), 200), 100_000_000)
        height = min(max(int(height), 200), 100_000_000)
        if (width, height) == (self.style.custom_width, self.style.custom_height):
            return
        for spin, value in ((self.custom_width_spin, width),
                            (self.custom_height_spin, height)):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
        self.style = replace(
            self.style, custom_width=width, custom_height=height,
        ).normalized()
        self._clamp_canvas_items()
        self._refresh_preview()
        self._update_custom_object_editor()

    def _remove_from_preview(self) -> None:
        if self.style.mode == 'custom' and self._selected_canvas_item() is not None:
            self._remove_selected_canvas_object()
            return
        self.remove_photo()

    # ---- Photo library --------------------------------------------------

    def _photo_by_id(self, photo_id: int | None) -> PhotoItem | None:
        if photo_id is None:
            return None
        return next((photo for photo in self.photos if photo.id == photo_id), None)

    def _reload_photo_list(self, select_id: int | None = None) -> None:
        target_id = select_id
        if self._photo_by_id(target_id) is None:
            target_id = (self.current_photo_id
                         if self._photo_by_id(self.current_photo_id) is not None
                         else self.photos[0].id if self.photos else None)
        blocked = self.records.blockSignals(True)
        try:
            self.records.clear()
            for photo in self.photos:
                item = QListWidgetItem(photo_thumbnail_icon(photo.image), photo.filename)
                item.setData(PHOTO_ID, photo.id)
                item.setSizeHint(QSize(0, 56))
                item.setToolTip(photo.filename)
                self.records.addItem(item)
            if target_id is not None:
                index = next(i for i, photo in enumerate(self.photos) if photo.id == target_id)
                self.records.setCurrentRow(index)
        finally:
            self.records.blockSignals(blocked)
        self.current_photo_id = target_id
        self._update_photo_controls()

    def _update_photo_controls(self) -> None:
        self.count.setText(f'{len(self.photos)} 张')
        self.library_stack.setCurrentIndex(1 if self.photos else 0)
        index = next((i for i, photo in enumerate(self.photos)
                      if photo.id == self.current_photo_id), -1)
        self.up_button.setEnabled(index > 0)
        self.down_button.setEnabled(0 <= index < len(self.photos) - 1)
        self.remove_button.setEnabled(index >= 0)
        if self.style.mode == 'collage':
            self.preview.set_selected(self.current_photo_id)
        elif self.style.mode == 'custom':
            self.preview.set_selected(self.selected_canvas_id)
        self._update_preview_remove_button()

    def _update_preview_remove_button(self) -> None:
        if self.style.mode == 'custom':
            self.preview_remove_button.setText('移除对象')
            self.preview_remove_button.setVisible(self._selected_canvas_item() is not None)
        else:
            self.preview_remove_button.setText('移除照片')
            self.preview_remove_button.setVisible(self._photo_by_id(self.current_photo_id) is not None)

    def _on_photo_selected(self, item: QListWidgetItem | None,
                           previous: QListWidgetItem | None) -> None:
        if self._loading:
            return
        self.current_photo_id = item.data(PHOTO_ID) if item is not None else None
        self._update_photo_controls()
        if self.style.mode == 'card':
            self._refresh_preview()

    def _select_photo(self, photo_id: int) -> None:
        if self._photo_by_id(photo_id) is None:
            return
        self.current_photo_id = photo_id
        blocked = self.records.blockSignals(True)
        try:
            index = next(i for i, photo in enumerate(self.photos) if photo.id == photo_id)
            self.records.setCurrentRow(index)
        finally:
            self.records.blockSignals(blocked)
        self._update_photo_controls()
        if self.style.mode == 'card':
            self._refresh_preview()

    def _move_photo(self, direction: int) -> None:
        if self.current_photo_id is None:
            return
        index = next((i for i, photo in enumerate(self.photos)
                      if photo.id == self.current_photo_id), None)
        if index is None:
            return
        target = index + direction
        if target < 0 or target >= len(self.photos):
            return
        self.photos[index], self.photos[target] = self.photos[target], self.photos[index]
        self._reload_photo_list(select_id=self.current_photo_id)
        self._refresh_preview()

    def remove_photo(self) -> None:
        photo = self._photo_by_id(self.current_photo_id)
        if photo is None:
            return
        if not self._confirm(
            '移除照片',
            f'要从当前作品移除《{photo.filename}》吗？\n原文件不会被删除。',
            '移除',
            destructive=True,
        ):
            return
        index = next(i for i, item in enumerate(self.photos) if item.id == photo.id)
        self.photos.pop(index)
        removed_uids = {
            item.uid for item in self.canvas_items
            if isinstance(item, CanvasPhoto) and item.photo_id == photo.id
        }
        if removed_uids:
            self.canvas_items = [item for item in self.canvas_items if item.uid not in removed_uids]
            if self.selected_canvas_id in removed_uids:
                self.selected_canvas_id = None
        next_photo = self.photos[min(index, len(self.photos) - 1)] if self.photos else None
        self.current_photo_id = next_photo.id if next_photo else None
        self._reload_photo_list(select_id=self.current_photo_id)
        self._refresh_preview()
        self._update_custom_object_editor()

    def _clear_all(self) -> None:
        """Clear every photo and canvas object from the current work."""
        if not self.photos and not self.canvas_items:
            return
        photo_count = len(self.photos)
        object_count = len(self.canvas_items)
        if photo_count and object_count:
            detail = f'全部 {photo_count} 张照片和 {object_count} 个画布对象'
        elif photo_count:
            detail = f'全部 {photo_count} 张照片'
        else:
            detail = f'全部 {object_count} 个画布对象'
        if not self._confirm(
            '全部清空',
            f'要清空照片工坊吗？\n确认后会移除当前作品中的{detail}，原文件不会被删除，且无法撤销。',
            '全部清空',
            destructive=True,
        ):
            return
        self.photos.clear()
        self.current_photo_id = None
        self.canvas_items.clear()
        self.selected_canvas_id = None
        self._reload_photo_list()
        self._refresh_preview()
        self._update_custom_object_editor()

    def choose_photos(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, '添加照片', self.image_dir, IMAGE_FILTER,
        )
        if paths:
            self.import_paths([Path(path) for path in paths])

    def _expand_paths(self, paths: list[Path]) -> tuple[list[Path], bool]:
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

    def import_paths(self, paths: list[Path] | list[str]) -> None:
        expanded, folder_truncated = self._expand_paths([Path(path) for path in paths])
        if not expanded:
            self.show_error('没有找到图片', '请选择或拖入 JPG、PNG、WebP、BMP、GIF 或 TIFF 图片。')
            return
        errors: list[str] = []
        added: list[PhotoItem] = []
        skipped_extra = 0
        last_parent: Path | None = None
        room = max(0, MAX_PHOTO_COUNT - len(self.photos))
        for path in expanded:
            if not path.is_file():
                errors.append(f'{path.name}：不是可读取的图片文件')
                continue
            if path.suffix.lower() not in IMAGE_EXTENSIONS:
                errors.append(f'{path.name}：不支持的图片格式')
                continue
            if len(added) >= room:
                skipped_extra += 1
                continue
            try:
                size = path.stat().st_size
                if size == 0:
                    raise ValueError('图片文件为空')
                if size > MAX_SOURCE_BYTES:
                    raise ValueError(f'图片超过 {MAX_SOURCE_BYTES // 1024 // 1024} MB')
                image = decode_cover(path.read_bytes(), PHOTO_MAX_EDGE)
            except (OSError, ValueError) as error:
                errors.append(f'{path.name}：{str(error) or "无法读取图片"}')
                continue
            item = PhotoItem(self._next_photo_id, path.name, image)
            self._next_photo_id += 1
            self.photos.append(item)
            added.append(item)
            last_parent = path.parent

        if added:
            if last_parent is not None:
                self.image_dir = str(last_parent)
            self._reload_photo_list(select_id=added[0].id)
            self._refresh_preview()

        if errors or folder_truncated or skipped_extra:
            lines = errors[:6]
            if len(errors) > 6:
                lines.append(f'…以及另外 {len(errors) - 6} 个文件')
            if folder_truncated:
                lines.append(f'每个文件夹一次最多添加 {MAX_FOLDER_IMAGES} 张图片，其余已忽略。')
            if skipped_extra:
                lines.append(f'最多放入 {MAX_PHOTO_COUNT} 张照片，其余 {skipped_extra} 张已忽略。')
            self.show_error(
                '部分照片未添加' if added else '无法添加照片', '\n'.join(lines),
            )

    # ---- Preview and export --------------------------------------------

    def _card_photo(self) -> PhotoItem | None:
        return self._photo_by_id(self.current_photo_id) or (self.photos[0] if self.photos else None)

    def _has_content(self) -> bool:
        if self.style.mode == 'custom':
            return bool(self.canvas_items)
        if self.style.mode == 'card':
            return self._card_photo() is not None
        return bool(self.photos)

    @staticmethod
    def _accent_for_color(color: str) -> str:
        return '#a6cfb2' if QColor(color).lightness() < 120 else '#4f775e'

    def _render_image(self, style: PhotoStyle) -> QImage:
        if style.mode == 'custom':
            photos = {photo.id: photo.image for photo in self.photos}
            return render_custom(style, photos, self.canvas_items, crop=True)
        if style.mode == 'card':
            photo = self._card_photo()
            images = [photo.image] if photo is not None else []
        else:
            images = [photo.image for photo in self.photos]
        return render_photo(style, images)

    def _refresh_preview(self) -> None:
        preview_style = replace(self.style, width=min(self.style.width, 1000))
        try:
            if self.style.mode == 'custom':
                photos = {photo.id: photo.image for photo in self.photos}
                fit = min(
                    1000 / self.style.custom_width,
                    750 / self.style.custom_height,
                )
                view_width = max(1, round(self.style.custom_width * fit))
                image = render_custom(
                    preview_style, photos, self.canvas_items, width=view_width, crop=False,
                )
            else:
                image = self._render_image(preview_style)
        except (OSError, ValueError) as error:
            if not self._preview_error_shown:
                self._preview_error_shown = True
                self.show_error('无法生成预览', str(error))
            image = QImage()
        items: list[tuple[int, QRectF]] = []
        interaction_mode = 'none'
        selected_id: int | None = None
        accent = '#4f775e'
        if not image.isNull():
            if self.style.mode == 'collage':
                cells = collage_cells(preview_style, image.width(), image.height())
                used = min(len(self.photos), len(cells))
                items = [(self.photos[i].id, cells[i]) for i in range(used)]
                interaction_mode = 'swap'
                selected_id = self.current_photo_id
                accent = self._accent_for_color(PHOTO_BACKGROUNDS[self.style.background][1])
            elif self.style.mode == 'custom':
                photos = {photo.id: photo.image for photo in self.photos}
                bounds = custom_item_bounds(
                    preview_style, photos, self.canvas_items,
                    scale=image.width() / max(1, self.style.custom_width),
                )
                items = [(item.uid, bounds[item.uid]) for item in self.canvas_items
                         if item.uid in bounds]
                interaction_mode = 'free'
                selected_id = self.selected_canvas_id
                accent = self._accent_for_color(self.style.background_color)
        self.preview.set_image(
            image, items, selected_id, interaction_mode, accent,
            canvas_size=((self.style.custom_width, self.style.custom_height)
                         if self.style.mode == 'custom' else None),
        )
        self._update_summary()
        self._update_preview_remove_button()
        self.export_note.clear()

    def _update_summary(self) -> None:
        card_photo = self._card_photo()
        has_content = self._has_content()
        if self.style.mode == 'custom':
            if has_content:
                photos = {photo.id: photo.image for photo in self.photos}
                export_rect = custom_export_rect(self.style, photos, self.canvas_items)
                width = self.style.width
                height = max(1, round(width * export_rect.height() / export_rect.width()))
            else:
                width, height = self.style.custom_width, self.style.custom_height
        elif self.style.mode == 'card':
            width, height = canvas_size(self.style, card_photo.image if card_photo else None)
        else:
            width, height = canvas_size(self.style, None)
        self.dimensions.setText(f'{width} × {height} px' if has_content else '等待添加照片')
        self.preview_mode.setText('实时预览' if has_content else '等待添加')
        has_items = bool(self.photos or self.canvas_items)
        self.clear_all_button.setVisible(has_items)
        self.clear_all_button.setEnabled(has_items)
        if self.style.mode == 'collage':
            cells = len(COLLAGE_LAYOUTS[self.style.layout].cells)
            used = min(len(self.photos), cells)
            self.photo_summary.setText(f'{used}/{cells} 张 · {COLLAGE_LAYOUTS[self.style.layout].label}')
        elif self.style.mode == 'card':
            suffix = '自适应' if self.style.ratio == 'auto' else '照片卡片'
            self.photo_summary.setText(f'1 张 · 照片卡片 · {suffix}' if has_content else '照片卡片')
        else:
            self.photo_summary.setText(f'{len(self.canvas_items)} 个对象 · 按内容裁剪')
        self.export_button.setEnabled(has_content)
        self.export_shortcut.setEnabled(self._active and has_content)

    def _default_export_name(self) -> str:
        names = {'collage': '照片拼贴', 'card': '照片卡片', 'custom': '自由画布'}
        return wall_png_filename(names.get(self.style.mode, '照片作品'))

    def export_photo(self) -> None:
        if not self._has_content():
            return
        default = str(Path(self.export_dir) / self._default_export_name())
        dialog = QFileDialog(self, '导出照片', default, 'PNG 图片 (*.png)')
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
        if not self._has_content():
            return False
        try:
            image = self._render_image(self.style)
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

    # ---- Lifecycle ------------------------------------------------------

    def set_active(self, active: bool) -> None:
        self._active = active
        self.export_shortcut.setEnabled(active and self._has_content())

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
