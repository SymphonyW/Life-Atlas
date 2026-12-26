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
    QAbstractSpinBox, QApplication, QComboBox, QDialog, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget,
    QVBoxLayout, QWidget,
)

from artwork import icon, symbol
from movie_wall import (
    ARRANGEMENT_HINTS, ARRANGEMENT_LABELS, ARRANGEMENT_ORDER, COVER_MAX_EDGE,
    DEFAULT_STYLE, MAX_SOURCE_BYTES, PREVIEW_MAX_EDGE, PREVIEW_WIDTH, PRESET_LABELS,
    PRESET_ORDER, PRESETS, RATIO_OPTIONS, SavedStyle, THEME_ORDER, THEMES, WALL_WIDTHS,
    WallStyle, decode_cover, encode_cover, export_problem, guess_title_year,
    layout_wall, render_wall, wall_png_filename,
)
from storage import Archive, Movie
from wall_inspiration import inspiration_styles


WALL_SETTINGS_KEY = 'movie_wall_v2'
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


def _inspiration_preview_pixmap(image: QImage, width: int, height: int) -> QPixmap:
    """Fit a rendered wall into a preview panel without cropping it."""
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.GlobalColor.transparent)
    if image.isNull():
        return pixmap
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        inset = 9
        scaled = image.scaled(
            max(1, width - 2 * inset), max(1, height - 2 * inset),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = (width - scaled.width()) // 2
        y = (height - scaled.height()) // 2
        painter.drawImage(x, y, scaled)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor('#cfd2c9'), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(x - 0.5, y - 0.5, scaled.width() + 1, scaled.height() + 1))
    return pixmap


class InspirationCard(QFrame):
    """One of the three side-by-side proposals in the inspiration dialog."""

    def __init__(self, apply_callback: Callable[[WallStyle], None],
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName('InspirationCard')
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._apply_callback = apply_callback
        self._style: WallStyle | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 13, 15, 15)
        layout.setSpacing(0)
        self.index_label = label('方案 01', 'InspirationIndex')
        layout.addWidget(self.index_label)
        layout.addSpacing(6)
        self.preview = QLabel()
        self.preview.setObjectName('InspirationPreview')
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(284, 274)
        layout.addWidget(self.preview)
        layout.addSpacing(12)
        self.title_label = label('', 'InspirationCardTitle')
        layout.addWidget(self.title_label)
        layout.addSpacing(5)
        self.meta_label = label('', 'InspirationMeta')
        layout.addWidget(self.meta_label)
        layout.addSpacing(3)
        self.detail_label = label('', 'InspirationDetails')
        layout.addWidget(self.detail_label)
        layout.addSpacing(12)
        self.apply_button = QPushButton('用这一版')
        self.apply_button.setObjectName('InspirationApplyButton')
        self.apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_button.setAccessibleName('用这一版灵感')
        self.apply_button.clicked.connect(self._apply)
        layout.addWidget(self.apply_button)
        self.apply_button.setEnabled(False)

    def set_proposal(self, position: int, style: WallStyle, preview: QImage) -> None:
        self._style = style
        self.index_label.setText(f'方案 {position:02d}')
        self.preview.setPixmap(
            _inspiration_preview_pixmap(preview, self.preview.width(), self.preview.height()),
        )
        self.title_label.setText(
            ARRANGEMENT_LABELS.get(style.arrangement, style.arrangement),
        )
        wall = '黑墙' if style.theme == 'black' else '白墙'
        self.meta_label.setText(f'{wall} · {style.ratio} · {style.frame} px 画框')
        details: list[str] = []
        if style.arrangement == 'grid':
            details.append(f'{style.columns} 列')
        details.extend((f'间距 {style.gap}', f'留白 {style.margin}'))
        if style.radius:
            details.append(f'圆角 {style.radius}')
        self.detail_label.setText(' · '.join(details))
        self.apply_button.setEnabled(True)
        self.apply_button.setAccessibleName(
            f'用方案 {position}：{self.title_label.text()}',
        )

    def _apply(self) -> None:
        if self._style is not None:
            self._apply_callback(self._style)


class InspirationDialog(QDialog):
    """Three real previews of fresh styles, each ready to apply in one click."""

    def __init__(
        self,
        parent: QWidget,
        current_style: WallStyle,
        render_preview: Callable[[WallStyle], QImage],
        on_apply: Callable[[WallStyle], None],
        *,
        keep_arrangement: bool = False,
        keep_ratio: bool = False,
        keep_theme: bool = False,
        seed: int | None = None,
    ):
        super().__init__(parent)
        self.setObjectName('InspirationDialog')
        self.setWindowTitle('灵感换墙')
        self.setModal(True)
        self.setMinimumWidth(1040)
        self.resize(1040, 640)
        self._current_style = current_style.normalized()
        self._render_preview = render_preview
        self._on_apply = on_apply
        self._locks = (keep_arrangement, keep_ratio, keep_theme)
        self._seed = seed
        self._round = 0
        self._history: set[WallStyle] = set()
        self._proposals: list[WallStyle] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 22, 26, 18)
        outer.setSpacing(0)
        outer.addWidget(label('灵感换墙', 'InspirationTitle'))
        outer.addSpacing(5)
        self.subtitle = label('', 'InspirationSubtitle')
        self.subtitle.setWordWrap(True)
        outer.addWidget(self.subtitle)
        outer.addSpacing(16)

        cards = QHBoxLayout()
        cards.setSpacing(16)
        self.cards: list[InspirationCard] = []
        for _ in range(3):
            card = InspirationCard(self._choose)
            cards.addWidget(card, 1)
            self.cards.append(card)
        outer.addLayout(cards)
        outer.addSpacing(16)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        footnote = label('不选就不会改动当前排版；套用后可以撤销一次。', 'InspirationFootnote')
        footer.addWidget(footnote, 1)
        self.refresh_button = button('再给我一版', 'SmallButton', 'sparkles', '#5b7563')
        self.refresh_button.setAccessibleName('再给我一版灵感')
        self.refresh_button.setToolTip('保留刚才的锁定条件，再换 3 套新搭配')
        self.refresh_button.clicked.connect(self.refresh_proposals)
        footer.addWidget(self.refresh_button)
        close_button = QPushButton('先不用')
        close_button.setObjectName('SmallButton')
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.reject)
        footer.addWidget(close_button)
        outer.addLayout(footer)

        lock_names = [
            name for name, locked in zip(('构图', '画幅', '黑白墙'), self._locks) if locked
        ]
        if lock_names:
            self.subtitle.setText(
                f'已锁定：{"、".join(lock_names)}。其余交给灵感来配。'
                '每次 3 套完整搭配，点「用这一版」才会生效。',
            )
        else:
            self.subtitle.setText(
                '构图、画幅、黑白墙都开放，每次挑 3 套完整的新搭配。'
                '点「用这一版」才会生效。',
            )
        self.refresh_proposals()

    def refresh_proposals(self, *args) -> None:
        seed = None if self._seed is None else self._seed + self._round
        options = {
            'limit': 3,
            'seed': seed,
            'keep_arrangement': self._locks[0],
            'keep_ratio': self._locks[1],
            'keep_theme': self._locks[2],
        }
        proposals = inspiration_styles(
            self._current_style, exclude=self._history, **options,
        )
        if any(style in self._history for style in proposals):
            # The pool was exhausted under very tight locks; start a fresh
            # cycle while still avoiding the three cards currently on screen.
            self._history = set(self._proposals)
            retry_seed = None if self._seed is None else self._seed + self._round + 101
            proposals = inspiration_styles(
                self._current_style, exclude=self._history,
                **{**options, 'seed': retry_seed},
            )
        self._round += 1
        self._proposals = proposals
        self._history.update(proposals)
        for index, card in enumerate(self.cards):
            if index < len(proposals):
                style = proposals[index]
                card.show()
                card.set_proposal(index + 1, style, self._render_preview(style))
            else:
                card.hide()

    def _choose(self, style: WallStyle) -> None:
        self._on_apply(style)
        self.accept()


class SelectBox(QComboBox):
    """A combo box with a simple custom chevron."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            color = QColor('#6d716a') if self.isEnabled() else QColor('#b1b4ac')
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
            color = QColor('#6d716a') if self.isEnabled() else QColor('#b1b4ac')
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
        painter.fillRect(QRectF(0, 0, pixel_width, pixel_height), QColor('#e5e7e1'))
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
    TITLE_WIDTH = 134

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
        self._title = (title or '未命名').strip() or '未命名'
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
    movieClicked = Signal(int, bool, bool)  # movie id, ctrl (toggle), shift (range)
    backgroundClicked = Signal()
    reorderRequested = Signal(int)  # insertion index in the current wall order

    def __init__(self):
        super().__init__()
        self.setAccessibleName('一面墙预览，可点击选择、按住 Ctrl 或 Shift 多选并拖动排序')
        self.setToolTip('点击选择；Ctrl / Shift 多选；拖动调整顺序；Delete 移除')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.image = QImage()
        self._items: list[tuple[int, QRectF]] = []
        self._selected_ids: set[int] = set()
        self._accent = QColor('#4f775e')
        self._pressed = False
        self._press_pos = QPointF()
        self._press_id: int | None = None
        self._pending_collapse_id: int | None = None
        self._dragging = False
        self._drop_index: int | None = None

    def show_wall(self, image: QImage, items: list[tuple[int, QRectF]] | None = None,
                  selected_ids: set[int] | None = None, accent: str = '#4f775e') -> None:
        self.image = image
        self._items = list(items or [])
        self._selected_ids = set(selected_ids or ())
        self._accent = QColor(accent)
        self._pressed = False
        self._press_pos = QPointF()
        self._press_id = None
        self._pending_collapse_id = None
        self._dragging = False
        self._drop_index = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def set_selected(self, selected_ids: set[int]) -> None:
        selected_ids = set(selected_ids)
        if selected_ids == self._selected_ids:
            return
        self._selected_ids = selected_ids
        self.update()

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

    def _widget_card(self, card: QRectF, bounds: QRectF, scale: float) -> QRectF:
        return QRectF(
            bounds.left() + card.x() * scale, bounds.top() + card.y() * scale,
            card.width() * scale, card.height() * scale,
        )

    def movie_rect(self, movie_id: int) -> QRectF | None:
        geometry = self._display_geometry()
        if geometry is None:
            return None
        bounds, scale = geometry
        for item_id, card in self._items:
            if item_id == movie_id:
                return self._widget_card(card, bounds, scale)
        return None

    def _movie_id_at(self, pos: QPointF) -> int | None:
        geometry = self._display_geometry()
        if geometry is None:
            return None
        bounds, scale = geometry
        for movie_id, card in reversed(self._items):
            if self._widget_card(card, bounds, scale).contains(pos):
                return movie_id
        return None

    @staticmethod
    def _distance_to_rect(pos: QPointF, rect: QRectF) -> float:
        dx = max(rect.left() - pos.x(), 0.0, pos.x() - rect.right())
        dy = max(rect.top() - pos.y(), 0.0, pos.y() - rect.bottom())
        return dx * dx + dy * dy

    def _insert_at(self, pos: QPointF) -> int | None:
        geometry = self._display_geometry()
        if geometry is None or not self._items:
            return None
        bounds, scale = geometry
        if not bounds.contains(pos):
            return None
        rects = [self._widget_card(card, bounds, scale) for _, card in self._items]
        nearest = min(range(len(rects)), key=lambda i: self._distance_to_rect(pos, rects[i]))
        return nearest if pos.x() < rects[nearest].center().x() else nearest + 1

    def _drop_line(self, bounds: QRectF, scale: float) -> tuple[QPointF, QPointF] | None:
        if self._drop_index is None or not self._items:
            return None
        count = len(self._items)
        index = max(0, min(self._drop_index, count))
        if index <= 0:
            target = self._widget_card(self._items[0][1], bounds, scale)
            x = target.left() - 4.0
            return QPointF(x, target.top()), QPointF(x, target.bottom())
        if index >= count:
            target = self._widget_card(self._items[-1][1], bounds, scale)
            x = target.right() + 4.0
            return QPointF(x, target.top()), QPointF(x, target.bottom())
        target = self._widget_card(self._items[index][1], bounds, scale)
        x = target.left() - 4.0
        return QPointF(x, target.top()), QPointF(x, target.bottom())

    def _update_hover_cursor(self, pos: QPointF) -> None:
        shape = (Qt.CursorShape.OpenHandCursor if self._movie_id_at(pos) is not None
                 else Qt.CursorShape.ArrowCursor)
        if self.cursor().shape() != shape:
            self.setCursor(shape)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        pos = event.position()
        modifiers = event.modifiers()
        toggle = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        extend = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        movie_id = self._movie_id_at(pos)
        self._pressed = True
        self._press_pos = QPointF(pos)
        self._press_id = movie_id
        self._pending_collapse_id = None
        self._dragging = False
        self._drop_index = None
        if movie_id is None:
            self._press_id = None
            if not toggle and not extend:
                self.backgroundClicked.emit()
            return
        if toggle or extend:
            self._press_id = None
            self.movieClicked.emit(movie_id, toggle, extend)
            return
        if movie_id in self._selected_ids:
            self._pending_collapse_id = movie_id
        else:
            self.movieClicked.emit(movie_id, False, False)

    def mouseMoveEvent(self, event):
        pos = event.position()
        if not self._pressed or self._press_id is None:
            self._update_hover_cursor(pos)
            return
        if not self._dragging:
            distance = (pos - self._press_pos).manhattanLength()
            if distance < QApplication.startDragDistance():
                return
            if self._press_id not in self._selected_ids:
                return
            self._dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self._drop_index = self._insert_at(pos)
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        was_dragging = self._dragging
        drop_index = self._drop_index
        pending = self._pending_collapse_id
        self._pressed = False
        self._press_pos = QPointF()
        self._press_id = None
        self._pending_collapse_id = None
        self._dragging = False
        self._drop_index = None
        self.update()
        if was_dragging:
            if drop_index is not None:
                self.reorderRequested.emit(drop_index)
        elif pending is not None:
            self.movieClicked.emit(pending, False, False)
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

            if self._selected_ids:
                pen = QPen(self._accent, 2.5)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for movie_id, card in self._items:
                    if movie_id in self._selected_ids:
                        rect = self._widget_card(card, bounds, scale).adjusted(-2, -2, 2, 2)
                        painter.drawRoundedRect(rect, 2, 2)

            if self._dragging:
                line = self._drop_line(bounds, scale)
                if line is not None:
                    pen = QPen(self._accent, 3.5)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(pen)
                    painter.drawLine(line[0], line[1])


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
        self.selected_ids: set[int] = set()
        self._anchor_id: int | None = None
        self.style = DEFAULT_STYLE
        self.custom_styles: list[SavedStyle] = []
        self._initial_selection = ''
        self._inspiration_undo: tuple[WallStyle, str] | None = None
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
            'version': 2,
            'style': self.style.to_dict(),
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
        sidebar.setFixedWidth(252)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(20, 22, 20, 16)
        layout.setSpacing(0)

        heading = QHBoxLayout()
        heading.addWidget(label('我的收藏', 'SectionHeading'))
        heading.addStretch(1)
        self.count = label('0 张', 'Muted')
        heading.addWidget(self.count)
        layout.addLayout(heading)
        layout.addSpacing(14)

        self.add_button = button('添加图片', 'NewButton', 'plus', '#5d6d61')
        self.add_button.setToolTip('选择一张或多张图片')
        self.add_button.setAccessibleName('添加图片')
        self.add_button.clicked.connect(self.choose_images)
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
        empty_layout.addWidget(label('还没有图片', 'EmptyTitle'), 0,
                               Qt.AlignmentFlag.AlignHCenter)
        empty_hint = label('从上方添加，或直接拖入。', 'Muted')
        empty_hint.setWordWrap(True)
        empty_hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(empty_hint)
        empty_layout.addStretch(1)
        self.library_stack.addWidget(empty)

        self.records = MovieListWidget(objectName='MovieRecords')
        self.records.setAccessibleName('我的收藏')
        self.records.setSpacing(3)
        self.records.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.records.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.records.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.records.setUniformItemSizes(True)
        self.records.setAcceptDrops(False)
        self.records.currentItemChanged.connect(self._on_movie_selected)
        self.records.itemClicked.connect(self._on_list_item_clicked)
        self.remove_shortcut = QShortcut(QKeySequence('Delete'), self.records)
        self.remove_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.remove_shortcut.activated.connect(self._remove_selected)
        self.library_stack.addWidget(self.records)
        layout.addWidget(self.library_stack, 1)
        sidebar.filesDropped.connect(self.import_paths)
        return sidebar

    def _build_stage(self) -> QWidget:
        stage = QFrame(objectName='WallWorkspace')
        layout = QVBoxLayout(stage)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        caption = QHBoxLayout()
        caption.setContentsMargins(24, 16, 24, 8)
        caption.addWidget(label('预览', 'WorkspaceHeading'))
        caption.addStretch(1)
        self.preview_remove_button = button(
            '移除所选', 'PreviewRemoveButton', 'trash', '#9b4e46',
        )
        self.preview_remove_button.setIconSize(QSize(14, 14))
        self.preview_remove_button.setToolTip('从一面墙移除已选图片 (Delete)')
        self.preview_remove_button.setAccessibleName('移除所选图片')
        self.preview_remove_button.clicked.connect(self._remove_selected)
        self.preview_remove_button.hide()
        caption.addWidget(self.preview_remove_button)
        caption.addSpacing(10)
        self.preview_mode = label('等待添加', 'PreviewMode')
        caption.addWidget(self.preview_mode)
        caption.addSpacing(10)
        self.clear_wall_button = button('清空一面墙', 'ClearWallButton', 'trash', '#9b4e46')
        self.clear_wall_button.setIconSize(QSize(14, 14))
        self.clear_wall_button.setToolTip('一键清除一面墙中的所有图片')
        self.clear_wall_button.setAccessibleName('清空一面墙')
        self.clear_wall_button.clicked.connect(self._clear_wall)
        self.clear_wall_button.hide()
        caption.addWidget(self.clear_wall_button)
        layout.addLayout(caption)

        self.preview = WallPreview()
        self.preview.movieClicked.connect(self._on_preview_movie_clicked)
        self.preview.backgroundClicked.connect(self._clear_selection)
        self.preview.reorderRequested.connect(self._on_preview_reorder)
        self.preview_remove_shortcut = QShortcut(QKeySequence('Delete'), self.preview)
        self.preview_remove_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.preview_remove_shortcut.activated.connect(self._remove_selected)
        layout.addWidget(self.preview, 1)

        footer = QFrame(objectName='PreviewFooter')
        footer.setFixedHeight(38)
        row = QHBoxLayout(footer)
        row.setContentsMargins(24, 0, 24, 0)
        row.setSpacing(12)
        self.dimensions = label('等待添加图片', 'Muted')
        row.addWidget(self.dimensions)
        self.export_note = label('', 'SavedNote')
        row.addWidget(self.export_note)
        row.addStretch(1)
        self.wall_summary = label('0 张 · 6 列', 'Muted')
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
        panel.setFixedWidth(306)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(objectName='InspectorScroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setAccessibleName('一面墙设置')
        content = QWidget(objectName='InspectorContent')
        layout = QVBoxLayout(content)
        layout.setContentsMargins(22, 22, 22, 14)
        layout.setSpacing(0)

        layout.addWidget(label('一面墙设置', 'SectionHeading'))
        layout.addSpacing(18)

        self.no_movie_hint = label('点击预览中的图片，可修改信息或选择多张。', 'Muted')
        self.no_movie_hint.setWordWrap(True)
        layout.addWidget(self.no_movie_hint)
        layout.addSpacing(18)

        self.film_box = QWidget()
        film_layout = QVBoxLayout(self.film_box)
        film_layout.setContentsMargins(0, 0, 0, 0)
        film_layout.setSpacing(0)
        film_layout.addWidget(label('当前收藏', 'FieldLabel'))
        film_layout.addSpacing(10)
        film_layout.addWidget(label('名称', 'MiniLabel'))
        film_layout.addSpacing(5)
        self.movie_title_edit = QLineEdit(objectName='TitleInput')
        self.movie_title_edit.setAccessibleName('名称')
        self.movie_title_edit.setMaxLength(80)
        self.movie_title_edit.setPlaceholderText('输入名称')
        self.movie_title_edit.textEdited.connect(self._on_movie_text_changed)
        self.movie_title_edit.editingFinished.connect(self._commit_current_movie)
        film_layout.addWidget(self.movie_title_edit)
        film_layout.addSpacing(9)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        meta_row.addWidget(label('年份', 'MiniLabel'))
        self.movie_year_spin = YearBox()
        self.movie_year_spin.setAccessibleName('年份')
        self.movie_year_spin.setRange(0, datetime.now().year + 2)
        self.movie_year_spin.setSpecialValueText('未填写')
        self.movie_year_spin.setFixedWidth(94)
        self.movie_year_spin.setToolTip('可留空；输入上映年份，例如 1999')
        self.movie_year_spin.valueChanged.connect(self._on_movie_year_changed)
        self.movie_year_spin.editingFinished.connect(self._commit_current_movie)
        meta_row.addWidget(self.movie_year_spin)
        meta_row.addStretch(1)
        self.up_button = button('', 'IconButton', 'up', '#666b64')
        self.up_button.setFixedSize(34, 34)
        self.up_button.setIconSize(QSize(16, 16))
        self.up_button.setToolTip('上移')
        self.up_button.setAccessibleName('上移')
        self.up_button.clicked.connect(lambda: self._move_selected(-1))
        meta_row.addWidget(self.up_button)
        self.down_button = button('', 'IconButton', 'down', '#666b64')
        self.down_button.setFixedSize(34, 34)
        self.down_button.setIconSize(QSize(16, 16))
        self.down_button.setToolTip('下移')
        self.down_button.setAccessibleName('下移')
        self.down_button.clicked.connect(lambda: self._move_selected(1))
        meta_row.addWidget(self.down_button)
        film_layout.addLayout(meta_row)
        film_layout.addSpacing(9)
        self.remove_button = button('移除图片', 'RemoveMovieButton', 'trash', '#9b4e46')
        self.remove_button.setIconSize(QSize(16, 16))
        self.remove_button.setToolTip('从一面墙移除当前图片 (Delete)')
        self.remove_button.setAccessibleName('移除图片')
        self.remove_button.clicked.connect(self._remove_selected)
        film_layout.addWidget(self.remove_button)
        layout.addWidget(self.film_box)

        self.multi_box = QWidget()
        multi_layout = QVBoxLayout(self.multi_box)
        multi_layout.setContentsMargins(0, 0, 0, 0)
        multi_layout.setSpacing(0)
        self.multi_label = label('已选择 0 张图片', 'FieldLabel')
        multi_layout.addWidget(self.multi_label)
        multi_layout.addSpacing(6)
        multi_hint = label('拖动预览中的任意一张，整组一起调整顺序。', 'Muted')
        multi_hint.setWordWrap(True)
        multi_layout.addWidget(multi_hint)
        multi_layout.addSpacing(10)
        self.bulk_remove_button = button(
            '移除所选', 'RemoveMovieButton', 'trash', '#9b4e46',
        )
        self.bulk_remove_button.setIconSize(QSize(16, 16))
        self.bulk_remove_button.setToolTip('从一面墙移除已选图片 (Delete)')
        self.bulk_remove_button.setAccessibleName('移除所选图片')
        self.bulk_remove_button.clicked.connect(self._remove_selected)
        multi_layout.addWidget(self.bulk_remove_button)
        self.multi_box.hide()
        layout.addWidget(self.multi_box)
        layout.addSpacing(18)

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
        self.save_style_button = button('保存样式', 'SmallButton', 'save', '#667b6c')
        self.save_style_button.setToolTip('把当前排版保存为「我的样式」')
        self.save_style_button.setAccessibleName('保存为我的样式')
        self.save_style_button.clicked.connect(self._save_custom_style)
        name_row.addWidget(self.save_style_button)
        layout.addLayout(name_row)
        layout.addSpacing(3)
        self.delete_style_button = button('删除这个样式', 'DataButton', 'trash', '#7e827b')
        self.delete_style_button.setAccessibleName('删除自定义样式')
        self.delete_style_button.clicked.connect(self._delete_custom_style)
        self.delete_style_button.hide()
        layout.addWidget(self.delete_style_button)
        layout.addSpacing(16)

        layout.addWidget(label('构图', 'FieldLabel'))
        layout.addSpacing(9)
        self.arrangement_combo = SelectBox()
        self.arrangement_combo.setObjectName('SelectInput')
        self.arrangement_combo.setAccessibleName('墙面构图')
        self.arrangement_combo.setToolTip('选择画框的排列节奏；列数只用于经典网格')
        for key in ARRANGEMENT_ORDER:
            self.arrangement_combo.addItem(ARRANGEMENT_LABELS[key], key)
        self.arrangement_combo.currentIndexChanged.connect(self._on_style_control_changed)
        layout.addWidget(self.arrangement_combo)
        layout.addSpacing(7)
        self.arrangement_hint = label(ARRANGEMENT_HINTS['grid'], 'Muted')
        self.arrangement_hint.setWordWrap(True)
        self.arrangement_hint.setMinimumHeight(36)
        layout.addWidget(self.arrangement_hint)
        layout.addSpacing(14)

        layout.addWidget(label('灵感换墙', 'FieldLabel'))
        layout.addSpacing(6)
        inspire_intro = label('留住在意的，其余交给灵感。每次跳出 3 套新搭配。', 'Muted')
        inspire_intro.setWordWrap(True)
        layout.addWidget(inspire_intro)
        layout.addSpacing(8)
        lock_row = QHBoxLayout()
        lock_row.setSpacing(5)
        self.lock_arrangement_button = QPushButton('锁定构图')
        self.lock_arrangement_button.setToolTip('保留当前构图；经典网格也会保留列数')
        self.lock_ratio_button = QPushButton('锁定画幅')
        self.lock_ratio_button.setToolTip('保留当前画面比例，例如 4:5 或 1:1')
        self.lock_theme_button = QPushButton('锁定黑白')
        self.lock_theme_button.setToolTip('保留当前黑墙或白墙')
        for lock_button in (
            self.lock_arrangement_button, self.lock_ratio_button, self.lock_theme_button,
        ):
            lock_button.setObjectName('LockChip')
            lock_button.setCheckable(True)
            lock_button.setCursor(Qt.CursorShape.PointingHandCursor)
            lock_button.setAccessibleName(lock_button.text())
            lock_row.addWidget(lock_button)
        lock_row.addStretch(1)
        layout.addLayout(lock_row)
        layout.addSpacing(8)
        self.inspire_button = button('灵感换墙', 'InspireButton', 'sparkles', '#41604e')
        self.inspire_button.setToolTip('保留已锁定的选项，生成 3 套可直接套用的新搭配')
        self.inspire_button.setAccessibleName('灵感换墙')
        self.inspire_button.setEnabled(False)
        self.inspire_button.clicked.connect(self._open_inspiration)
        layout.addWidget(self.inspire_button)
        layout.addSpacing(2)
        self.undo_inspiration_button = button(
            '撤销上一次灵感', 'DataButton', 'undo', '#7e827b',
        )
        self.undo_inspiration_button.setAccessibleName('撤销上一次灵感')
        self.undo_inspiration_button.clicked.connect(self._undo_inspiration)
        self.undo_inspiration_button.hide()
        layout.addWidget(self.undo_inspiration_button)
        layout.addSpacing(14)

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
        self.ratio_combo.setAccessibleName('画面比例')
        for value, text in RATIO_OPTIONS:
            self.ratio_combo.addItem(text, value)
        self.ratio_combo.currentIndexChanged.connect(self._on_style_control_changed)

        self.fit_combo = SelectBox()
        self.fit_combo.setObjectName('SelectInput')
        self.fit_combo.setAccessibleName('图片适配方式')
        self.fit_combo.addItem('裁剪填充', 'crop')
        self.fit_combo.addItem('完整显示', 'contain')
        self.fit_combo.setToolTip('裁剪填充会居中铺满画框；完整显示会保留整张图片')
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

        self.frame_spin = NumberBox()
        self.frame_spin.setRange(0, 24)
        self.frame_spin.setSuffix(' px')
        self.frame_spin.setAccessibleName('画框粗细')
        self.frame_spin.setToolTip('设为 0 可去掉画框；加粗后会自动缩小框内图片')
        self.frame_spin.valueChanged.connect(self._on_style_control_changed)

        self.radius_spin = NumberBox()
        self.radius_spin.setRange(0, 36)
        self.radius_spin.setSuffix(' px')
        self.radius_spin.setAccessibleName('画框圆角')
        self.radius_spin.valueChanged.connect(self._on_style_control_changed)

        self.theme_combo = SelectBox()
        self.theme_combo.setObjectName('SelectInput')
        self.theme_combo.setAccessibleName('背景颜色')
        for key in THEME_ORDER:
            self.theme_combo.addItem(THEMES[key].label, key)
        self.theme_combo.currentIndexChanged.connect(self._on_style_control_changed)

        self.width_combo = SelectBox()
        self.width_combo.setObjectName('SelectInput')
        self.width_combo.setAccessibleName('导出宽度')
        for width, caption in zip(WALL_WIDTHS, ('标准', '高清', '超清')):
            self.width_combo.addItem(f'{width} px · {caption}', width)
        self.width_combo.currentIndexChanged.connect(self._on_style_control_changed)

        self._add_grid_row(grid, 0, '列数', self.columns_spin)
        self._add_grid_row(grid, 1, '画面比例', self.ratio_combo)
        self._add_grid_row(grid, 2, '图片适配', self.fit_combo)
        self._add_grid_row(grid, 3, '间距', self.gap_spin)
        self._add_grid_row(grid, 4, '页边距', self.margin_spin)
        self._add_grid_row(grid, 5, '画框', self.frame_spin)
        self._add_grid_row(grid, 6, '圆角', self.radius_spin)
        self._add_grid_row(grid, 7, '背景', self.theme_combo)
        self._add_grid_row(grid, 8, '导出宽度', self.width_combo)
        layout.addLayout(grid)
        layout.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        footer = QWidget(objectName='InspectorFooter')
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(22, 12, 22, 14)
        footer_layout.setSpacing(0)
        self.export_button = button('导出一面墙 PNG', 'ExportButton', 'download', '#f8f8f3')
        self.export_button.setIconSize(QSize(16, 16))
        self.export_button.setToolTip('导出一面墙 PNG (Ctrl+E)')
        self.export_button.setAccessibleName('导出一面墙 PNG')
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
            frame=self.frame_spin.value(),
            radius=self.radius_spin.value(),
            width=int(self.width_combo.currentData()),
            theme=str(self.theme_combo.currentData()),
            fit=str(self.fit_combo.currentData()),
            arrangement=str(self.arrangement_combo.currentData()),
        ).normalized()

    def _update_arrangement_controls(self) -> None:
        arrangement = str(self.arrangement_combo.currentData() or 'grid')
        is_grid = arrangement == 'grid'
        self.columns_spin.setEnabled(is_grid)
        self.columns_spin.setToolTip(
            '经典网格的列数' if is_grid else '当前构图会自动安排画框大小与排列，无需设置列数',
        )
        self.arrangement_hint.setText(
            ARRANGEMENT_HINTS.get(arrangement, ARRANGEMENT_HINTS['grid']),
        )

    def _apply_style_to_controls(self) -> None:
        was_loading = self._loading
        self._loading = True
        try:
            self.arrangement_combo.setCurrentIndex(
                max(0, self.arrangement_combo.findData(self.style.arrangement)),
            )
            self.columns_spin.setValue(self.style.columns)
            self.ratio_combo.setCurrentIndex(max(0, self.ratio_combo.findData(self.style.ratio)))
            self.fit_combo.setCurrentIndex(max(0, self.fit_combo.findData(self.style.fit)))
            self.gap_spin.setValue(self.style.gap)
            self.margin_spin.setValue(self.style.margin)
            self.frame_spin.setValue(self.style.frame)
            self.radius_spin.setValue(self.style.radius)
            self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(self.style.theme)))
            self.width_combo.setCurrentIndex(max(0, self.width_combo.findData(self.style.width)))
            self._update_arrangement_controls()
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
            self._clear_inspiration_undo()
            self.style = new_style
            self._apply_style_to_controls()
            self._refresh_preview()
        self._update_style_identity(adopt_name=True)
        self._save_settings()

    def _on_style_control_changed(self, *args) -> None:
        if self._loading:
            return
        self._update_arrangement_controls()
        new_style = self._style_from_controls()
        if new_style == self.style:
            return
        self._clear_inspiration_undo()
        self.style = new_style
        self._sync_combo_to_style(adopt_name=False)
        self._refresh_preview()
        self._save_settings()

    # ---- Inspiration swap ------------------------------------------------

    def _clear_inspiration_undo(self) -> None:
        if self._inspiration_undo is not None:
            self._inspiration_undo = None
            self.undo_inspiration_button.hide()

    def _open_inspiration(self) -> None:
        if not self.movies:
            return
        self._commit_movie_edits(self.current_id)
        self._create_inspiration_dialog().exec()

    def _create_inspiration_dialog(self) -> InspirationDialog:
        return InspirationDialog(
            self,
            self.style,
            self._inspiration_preview,
            self._apply_inspiration,
            keep_arrangement=self.lock_arrangement_button.isChecked(),
            keep_ratio=self.lock_ratio_button.isChecked(),
            keep_theme=self.lock_theme_button.isChecked(),
        )

    def _inspiration_preview(self, style: WallStyle) -> QImage:
        """Render a compact preview for a proposal without touching studio state."""
        movies = self.movies
        if not movies:
            return QImage()
        width = min(style.width, 420)
        preview_style = replace(style, width=width)
        layout = layout_wall(preview_style, len(movies))
        if layout.height > 5600:
            width = max(160, int(width * 5600 / layout.height))
            preview_style = replace(style, width=width)
        try:
            return render_wall(preview_style, movies, self.images)
        except (OSError, ValueError):
            return QImage()

    def _apply_inspiration(self, style: WallStyle) -> None:
        style = style.normalized()
        if style == self.style:
            return
        previous_selection = self.style_combo.currentData() or 'custom'
        self._inspiration_undo = (self.style, str(previous_selection))
        self.style = style
        self._apply_style_to_controls()
        self._sync_combo_to_style(adopt_name=True)
        self._refresh_preview()
        self._save_settings()
        self.undo_inspiration_button.show()

    def _undo_inspiration(self) -> None:
        if self._inspiration_undo is None:
            return
        previous_style, previous_selection = self._inspiration_undo
        self._inspiration_undo = None
        self.undo_inspiration_button.hide()
        self.style = previous_style
        self._apply_style_to_controls()
        self._sync_combo_to_style(
            adopt_name=True, prefer_selection=previous_selection,
        )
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
            f'要删除自定义样式「{name}」吗？\n当前排版和收藏不会受影响。',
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
            self.show_error('无法读取收藏', str(error))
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
            self.show_error('部分图片无法显示', f'{failed} 张图片的数据无法解码，会暂时显示为空白。')
        return True

    def _reload_list_widgets(self, select_id: int | None = None,
                             selected_ids: set[int] | None = None) -> None:
        blocked = self.records.blockSignals(True)
        target_id: int | None = None
        target_selected: set[int] = set()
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
            if self.movies:
                valid_ids = {movie.id for movie in self.movies}
                wanted = set(selected_ids) & valid_ids if selected_ids is not None else set()
                if select_id not in valid_ids:
                    select_id = (next(m.id for m in self.movies if m.id in wanted)
                                 if wanted else self.movies[0].id)
                if not wanted:
                    wanted = {select_id}
                if select_id not in wanted:
                    select_id = next(m.id for m in self.movies if m.id in wanted)
                target_id = select_id
                target_selected = wanted
                target_index = next(i for i, m in enumerate(self.movies) if m.id == target_id)
                self.records.setCurrentRow(target_index)
        finally:
            self.records.blockSignals(blocked)
        self.records.doItemsLayout()
        self.current_id = target_id
        self.selected_ids = target_selected
        self._anchor_id = target_id
        self._load_movie_editor(target_id)
        self.count.setText(f'{len(self.movies)} 张')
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
                self.up_button.setEnabled(False)
                self.down_button.setEnabled(False)
                self.remove_button.setEnabled(False)
                self._sync_selection_panels()
                return
            self.movie_title_edit.setText(movie.title)
            self.movie_title_edit.setCursorPosition(0)
            max_year = self.movie_year_spin.maximum()
            self.movie_year_spin.setValue(min(movie.year or 0, max_year))
            self.movie_title_edit.setToolTip(movie.filename)
            index = next(i for i, m in enumerate(self.movies) if m.id == movie_id)
            self.up_button.setEnabled(index > 0)
            self.down_button.setEnabled(index < len(self.movies) - 1)
            self.remove_button.setEnabled(True)
            self._sync_selection_panels()
        finally:
            self._loading = was_loading

    def _sync_selection_panels(self) -> None:
        count = len(self.selected_ids)
        self.no_movie_hint.setVisible(count == 0)
        self.film_box.setVisible(count == 1)
        self.multi_box.setVisible(count > 1)
        self.preview_remove_button.setVisible(count > 1)
        if count > 1:
            self.multi_label.setText(f'已选择 {count} 张图片')
            self.bulk_remove_button.setText(f'移除所选（{count}）')
            self.preview_remove_button.setText(f'移除所选（{count}）')
            self.bulk_remove_button.setToolTip(
                f'从一面墙移除已选的 {count} 张图片 (Delete)',
            )

    def _apply_selection(self, ids: set[int], primary_id: int | None = None,
                         anchor_id: int | None = None) -> None:
        valid_ids = {movie.id for movie in self.movies}
        new_selected = {movie_id for movie_id in ids if movie_id in valid_ids}
        if primary_id not in new_selected:
            primary_id = next((m.id for m in self.movies if m.id in new_selected), None)
        self.selected_ids = new_selected
        self.current_id = primary_id
        self._anchor_id = anchor_id if anchor_id in new_selected else primary_id
        blocked = self.records.blockSignals(True)
        try:
            if primary_id is None:
                self.records.setCurrentRow(-1)
            else:
                index = next(i for i, m in enumerate(self.movies) if m.id == primary_id)
                self.records.setCurrentRow(index)
        finally:
            self.records.blockSignals(blocked)
        self._load_movie_editor(primary_id)
        self.preview.set_selected(self.selected_ids)
        self._update_summary()

    def _on_movie_selected(self, item: QListWidgetItem | None,
                           previous: QListWidgetItem | None) -> None:
        if self._loading:
            return
        previous_id = previous.data(MOVIE_ID) if previous is not None else None
        if previous_id is not None:
            self._commit_movie_edits(previous_id)
        new_id = item.data(MOVIE_ID) if item is not None else None
        self._apply_selection({new_id} if new_id is not None else set(), new_id, new_id)

    def _on_list_item_clicked(self, item: QListWidgetItem) -> None:
        if self._loading:
            return
        movie_id = item.data(MOVIE_ID)
        if self.selected_ids == {movie_id} and self.current_id == movie_id:
            return
        self._commit_movie_edits(self.current_id)
        self._apply_selection({movie_id}, movie_id, movie_id)

    def _on_preview_movie_clicked(self, movie_id: int, toggle: bool, extend: bool) -> None:
        if self._loading:
            return
        order = [movie.id for movie in self.movies]
        if movie_id not in order:
            return
        self._commit_movie_edits(self.current_id)
        if toggle:
            new_selected = set(self.selected_ids)
            if movie_id in new_selected:
                new_selected.remove(movie_id)
            else:
                new_selected.add(movie_id)
            if movie_id in new_selected:
                primary = movie_id
            elif self.current_id in new_selected:
                primary = self.current_id
            else:
                primary = None
            self._apply_selection(new_selected, primary, movie_id)
        elif extend:
            anchor = self._anchor_id if self._anchor_id in order else self.current_id
            if anchor not in order:
                anchor = movie_id
            start, end = sorted((order.index(anchor), order.index(movie_id)))
            self._apply_selection(set(order[start:end + 1]), movie_id, anchor)
        else:
            self._apply_selection({movie_id}, movie_id, movie_id)

    def _clear_selection(self) -> None:
        if self._loading or not self.selected_ids:
            return
        self._commit_movie_edits(self.current_id)
        self._apply_selection(set(), None, None)

    def _on_movie_text_changed(self, text: str) -> None:
        if self._loading or self.current_id is None:
            return
        row = self._rows.get(self.current_id)
        if row is not None:
            row.set_title(text.strip() or '未命名')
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
        title = self.movie_title_edit.text().strip() or '未命名'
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
            self.show_error('无法保存信息', str(error))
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
        title = self.movie_title_edit.text().strip() or '未命名'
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
            self, '添加封面或照片', self.image_dir, IMAGE_FILTER,
        )
        if paths:
            self.import_paths([Path(path) for path in paths])

    def import_paths(self, paths: list[Path] | list[str]) -> None:
        self._commit_movie_edits(self.current_id)
        expanded, truncated = self._expand_import_paths([Path(path) for path in paths])
        if not expanded:
            self.show_error('没有找到图片', '请选择或拖入 JPG、PNG、WebP、BMP、GIF 或 TIFF 图片。')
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
                self.show_error('无法添加图片', str(error))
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
                '部分图片未添加' if additions else '无法添加图片', '\n'.join(lines),
            )

    def _move_selected(self, direction: int) -> None:
        if self.current_id is None:
            return
        self._commit_movie_edits(self.current_id)
        movie_id = self.current_id
        try:
            moved = self.archive.move_movie(movie_id, direction)
        except sqlite3.Error as error:
            self.show_error('无法调整顺序', str(error))
            return
        if moved and self._load_movies():
            self._reload_list_widgets(select_id=movie_id)
            self._refresh_preview()

    def _on_preview_reorder(self, insert_at: int) -> None:
        if len(self.movies) < 2 or not self.selected_ids:
            return
        self._commit_movie_edits(self.current_id)
        order = [movie.id for movie in self.movies]
        selected = set(self.selected_ids)
        if not selected or selected == set(order):
            return
        dragged = [movie_id for movie_id in order if movie_id in selected]
        remaining = [movie_id for movie_id in order if movie_id not in selected]
        insert_at = max(0, min(int(insert_at), len(order)))
        before_count = sum(1 for movie_id in order[:insert_at] if movie_id not in selected)
        new_order = remaining[:before_count] + dragged + remaining[before_count:]
        if new_order == order:
            return
        try:
            self.archive.reorder_movies(new_order)
        except (sqlite3.Error, ValueError) as error:
            self.show_error('无法调整顺序', str(error))
            return
        if not self._load_movies():
            return
        primary = self.current_id if self.current_id in selected else dragged[0]
        self._reload_list_widgets(select_id=primary, selected_ids=selected)
        self._refresh_preview()

    def _remove_selected(self) -> None:
        if not self.selected_ids:
            return
        self._commit_movie_edits(self.current_id)
        selected_movies = [movie for movie in self.movies if movie.id in self.selected_ids]
        if not selected_movies:
            return
        count = len(selected_movies)
        if count == 1:
            title = '移除图片'
            message = (
                f'要移除《{selected_movies[0].title}》吗？\n'
                '确认后会从本地收藏中删除这张图片，无法撤销。'
            )
            accept_text = '移除图片'
        else:
            title = '移除所选图片'
            message = (
                f'要移除已选的 {count} 张图片吗？\n'
                '确认后会从本地收藏中删除这些图片，无法撤销。'
            )
            accept_text = f'移除所选（{count}）'
        if not self._confirm(
            title,
            message,
            accept_text,
            destructive=True,
        ):
            return
        first_index = min(i for i, movie in enumerate(self.movies)
                          if movie.id in self.selected_ids)
        try:
            self.archive.delete_movies([movie.id for movie in selected_movies])
        except sqlite3.Error as error:
            self.show_error('无法移除图片', str(error))
            return
        if not self._load_movies():
            return
        next_id = None
        if self.movies:
            next_id = self.movies[min(first_index, len(self.movies) - 1)].id
        self._reload_list_widgets(select_id=next_id)
        self._refresh_preview()

    def _clear_wall(self) -> None:
        """Remove every image from the wall after one explicit confirmation."""
        if not self.movies:
            return
        self._commit_movie_edits(self.current_id)
        count = len(self.movies)
        if not self._confirm(
            '清空一面墙',
            f'要清空一面墙吗？\n确认后会从本地收藏中删除全部 {count} 张图片，无法撤销。',
            f'清空全部（{count}）',
            destructive=True,
        ):
            return
        try:
            self.archive.delete_movies([movie.id for movie in self.movies])
        except sqlite3.Error as error:
            self.show_error('无法清空一面墙', str(error))
            return
        if not self._load_movies():
            return
        self._reload_list_widgets()
        self._refresh_preview()

    # ---- Preview and export --------------------------------------------

    def _refresh_preview(self) -> None:
        preview_style = replace(self.style, width=min(self.style.width, PREVIEW_WIDTH))
        movies = self._display_movies()
        preview_layout = layout_wall(preview_style, len(movies))
        try:
            image = render_wall(preview_style, movies, self.images)
        except (OSError, ValueError) as error:
            if not self._preview_error_shown:
                self._preview_error_shown = True
                self.show_error('无法生成预览', str(error))
            image = QImage()
        items = [
            (movie.id, slot.card)
            for movie, slot in zip(movies, preview_layout.slots)
        ]
        accent = '#a0c9ad' if self.style.theme == 'black' else '#4f775e'
        self.preview.show_wall(image, items, self.selected_ids, accent)
        self._update_summary()
        self.export_note.clear()

    def _update_summary(self) -> None:
        layout = layout_wall(self.style, len(self.movies))
        has_movies = bool(self.movies)
        self.dimensions.setText(
            f'{layout.width} × {layout.height} px' if has_movies else '等待添加图片',
        )
        if self.style.arrangement == 'grid':
            summary = f'{self.style.columns} 列'
        else:
            summary = ARRANGEMENT_LABELS.get(
                self.style.arrangement, ARRANGEMENT_LABELS['grid'],
            )
        self.wall_summary.setText(f'{len(self.movies)} 张 · {summary}')
        if not has_movies:
            mode = '等待添加'
        elif self.selected_ids:
            mode = f'已选 {len(self.selected_ids)} 张 · 拖动排序'
        else:
            mode = '点击图片选择 · Ctrl 多选'
        self.preview_mode.setText(mode)
        self.clear_wall_button.setVisible(has_movies)
        self.clear_wall_button.setEnabled(has_movies)
        self.export_button.setEnabled(has_movies)
        self.inspire_button.setEnabled(has_movies)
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
        default = str(Path(self.export_dir) / wall_png_filename())
        dialog = QFileDialog(self, '导出一面墙', default, 'PNG 图片 (*.png)')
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
            image = render_wall(self.style, self.movies, full_images)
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
