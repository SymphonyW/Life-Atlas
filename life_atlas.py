from datetime import datetime, timezone
from pathlib import Path
import os
import re
import sqlite3
import sys

from PySide6.QtCore import (
    QEasingCurve, Property, QPointF, QPropertyAnimation, QRectF, QSaveFile,
    QSize, QStandardPaths, Qt, QUrl,
)
from PySide6.QtGui import (
    QColor, QDesktopServices, QFontMetrics, QIcon, QImage, QKeySequence, QPainter,
    QPainterPath, QPen, QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QStackedWidget, QVBoxLayout,
    QWidget,
)

from artwork import (
    BANNER_HEIGHT, GOLD, WIDTH, icon, paint_composition, photo_height, read_image,
    render_png, symbol,
)
from storage import Achievement, Archive, RecordChanged
from wall_ui import MovieWallStudio


ROOT = Path(__file__).resolve().parent
IMAGE_FILTER = '图片 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff);;所有文件 (*)'
MAX_FILE_BYTES = 64 * 1024 * 1024
RECORD_ID = Qt.ItemDataRole.UserRole


def label(text: str, name: str = '') -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(name)
    return widget


def picture(pixmap) -> QLabel:
    widget = QLabel()
    widget.setPixmap(pixmap)
    return widget


def button(text: str, name: str, mark: str, color: str) -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(name)
    widget.setIcon(icon(mark, color))
    widget.setIconSize(QSize(18, 18))
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def filename_for(title: str) -> str:
    filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', title).strip(' .') or '成就'
    if re.fullmatch(r'CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]', filename.split('.')[0], re.I):
        filename = f'成就_{filename}'
    return filename + '.png'


class Preview(QWidget):
    def __init__(self):
        super().__init__()
        self.setAccessibleName('成就拼图预览')
        self.title = ''
        self.photo = QImage()
        self.opacity = 1.0
        self.animation = QPropertyAnimation(self, b'reveal', self)
        self.animation.setDuration(185)
        self.animation.setStartValue(.48)
        self.animation.setEndValue(1.0)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    @Property(float)
    def reveal(self):
        return self.opacity

    @reveal.setter
    def reveal(self, value):
        self.opacity = value
        self.update()

    def show_card(self, title: str, photo: QImage, animate: bool):
        self.title = title
        self.photo = photo
        if animate:
            self.animation.stop()
            self.animation.start()
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setPen(QPen(QColor('#242b35'), 1))
            for y in range(8, self.height(), 18):
                painter.drawPoints([QPointF(x, y) for x in range(8, self.width(), 18)])

            height = BANNER_HEIGHT + photo_height(self.photo)
            scale = min((self.width() - 62) / WIDTH, (self.height() - 58) / height, .66)
            if scale <= 0:
                return
            width, height = WIDTH * scale, height * scale
            bounds = QRectF((self.width() - width) / 2, (self.height() - height) / 2,
                            width, height)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setOpacity(self.opacity)
            outline = QPainterPath()
            outline.addRoundedRect(bounds, 5, 5)
            painter.save()
            painter.setClipPath(outline)
            painter.translate(bounds.topLeft())
            painter.scale(scale, scale)
            paint_composition(painter, self.title, self.photo)
            painter.restore()
            painter.setPen(QPen(QColor('#40454e'), 1))
            painter.drawPath(outline)


class ImageInput(QPushButton):
    def __init__(self, import_file):
        super().__init__()
        self.import_file = import_file
        self.setObjectName('ImageInput')
        self.setAccessibleName('选择图片，也可以将图片拖到这里')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 18, 12, 18)
        layout.setSpacing(7)
        self.thumbnail = picture(symbol('image', 42, GOLD, '#322c25'))
        self.caption = label('选择图片', 'DropCaption')
        self.details = label('也可以将图片拖到这里', 'Muted')
        for item in (self.thumbnail, self.caption, self.details):
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(item, 0, Qt.AlignmentFlag.AlignHCenter)

    def show_file(self, filename: str, photo: QImage):
        if photo.isNull():
            self.thumbnail.setPixmap(symbol('image', 42, GOLD, '#322c25'))
            self.caption.setText('选择图片')
            self.details.setText('也可以将图片拖到这里')
            self.setToolTip('')
            return
        self.thumbnail.setPixmap(QPixmap.fromImage(photo.scaled(
            52, 42, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
        )))
        self.caption.setText(QFontMetrics(self.caption.font()).elidedText(
            filename, Qt.TextElideMode.ElideMiddle, 213,
        ))
        self.details.setText('点击或拖入图片替换')
        self.setToolTip(filename)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            self.setProperty('dragging', True)
            self.style().polish(self)
            self.update()
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.setProperty('dragging', False)
        self.style().polish(self)
        self.update()

    def dropEvent(self, event):
        self.dragLeaveEvent(event)
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            self.import_file(Path(urls[0].toLocalFile()))
            event.acceptProposedAction()


class LifeAtlas(QMainWindow):
    def __init__(self, archive: Archive):
        super().__init__()
        self.archive = archive
        self.current: Achievement | None = None
        self.photo = QImage()
        self.data = b''
        self.filename = ''
        self.image_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        self.export_dir = self.image_dir
        self.example = QImage(str(ROOT / 'assets' / 'example.jpg'))

        self.setWindowTitle('Life Atlas · 个人图册')
        self.setWindowIcon(QIcon(symbol('trophy', 48, GOLD, '#393127')))
        self.setMinimumSize(900, 610)
        self.resize(1250, 790)

        shell = QWidget(objectName='Shell')
        window = QVBoxLayout(shell)
        window.setContentsMargins(0, 0, 0, 0)
        window.setSpacing(0)
        window.addWidget(self.build_masthead())

        self.pages = QStackedWidget()
        achievements_page = QWidget(objectName='AchievementPage')
        row = QHBoxLayout(achievements_page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self.build_archive())
        row.addWidget(self.build_preview(), 1)
        row.addWidget(self.build_editor())
        self.pages.addWidget(achievements_page)
        self.movie_studio = MovieWallStudio(archive, self.show_error)
        self.pages.addWidget(self.movie_studio)
        window.addWidget(self.pages, 1)
        self.setCentralWidget(shell)

        self.new_button.clicked.connect(self.new_record)
        self.records.currentItemChanged.connect(self.choose_record)
        self.title.textChanged.connect(lambda: self.update_editor())
        self.image_input.clicked.connect(self.choose_image)
        self.save_button.clicked.connect(self.save_record)
        self.export_button.clicked.connect(self.export_image)
        self.nav_achievements.clicked.connect(lambda: self.switch_page(0))
        self.nav_movies.clicked.connect(lambda: self.switch_page(1))
        self.achievement_shortcuts = []
        for key, action in [('Ctrl+N', self.new_record), ('Ctrl+O', self.choose_image),
                            ('Ctrl+S', self.save_button.click), ('Ctrl+E', self.export_button.click)]:
            shortcut = QShortcut(QKeySequence(key), self, activated=action)
            self.achievement_shortcuts.append(shortcut)
        self.switch_page(0)
        self.refresh_archive()
        self.update_editor()
        self.title.setFocus()

    def build_masthead(self) -> QWidget:
        bar = QFrame(objectName='Masthead')
        bar.setFixedHeight(70)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(23, 0, 24, 0)
        layout.setSpacing(12)
        layout.addWidget(picture(symbol('trophy', 37, GOLD, '#362c23')))
        layout.addWidget(label('Life Atlas', 'Brand'))
        layout.addSpacing(4)
        layout.addWidget(label('个人成就 · 一面墙', 'Descriptor'))
        layout.addStretch(1)
        self.nav_achievements = button('成就图册', 'NavButton', 'archive', '#b3bdcc')
        self.nav_achievements.setCheckable(True)
        self.nav_achievements.setAutoExclusive(True)
        self.nav_achievements.setAccessibleName('切换到成就图册')
        self.nav_achievements.setToolTip('成就图册')
        layout.addWidget(self.nav_achievements)
        layout.addSpacing(4)
        self.nav_movies = button('一面墙', 'NavButton', 'image', '#b3bdcc')
        self.nav_movies.setCheckable(True)
        self.nav_movies.setAutoExclusive(True)
        self.nav_movies.setAccessibleName('切换到一面墙')
        self.nav_movies.setToolTip('一面墙')
        layout.addWidget(self.nav_movies)
        return bar

    def switch_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        self.nav_achievements.setChecked(index == 0)
        self.nav_movies.setChecked(index == 1)
        for shortcut in self.achievement_shortcuts:
            shortcut.setEnabled(index == 0)
        self.movie_studio.set_active(index == 1)

    def build_archive(self) -> QWidget:
        sidebar = QFrame(objectName='Sidebar')
        sidebar.setFixedWidth(224)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(18, 26, 18, 16)
        layout.setSpacing(16)

        heading = QHBoxLayout()
        heading.addWidget(label('成就档案', 'SectionHeading'))
        heading.addStretch(1)
        self.count = label('', 'Muted')
        heading.addWidget(self.count)
        layout.addLayout(heading)

        self.new_button = button('新建成就', 'NewButton', 'plus', GOLD)
        self.new_button.setToolTip('新建成就 (Ctrl+N)')
        layout.addWidget(self.new_button)

        self.archive_content = QStackedWidget()
        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.setSpacing(8)
        empty_layout.addSpacing(53)
        empty_layout.addWidget(picture(symbol('archive', 40, '#8992a0', '#232933')), 0,
                               Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(label('暂无成就', 'EmptyTitle'), 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(label('保存后的成就会出现在这里。', 'Muted'), 0,
                               Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch(1)
        self.archive_content.addWidget(empty)
        self.records = QListWidget(objectName='Records')
        self.records.setAccessibleName('已保存的成就')
        self.records.setSpacing(3)
        self.records.setUniformItemSizes(True)
        self.records.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.archive_content.addWidget(self.records)
        layout.addWidget(self.archive_content, 1)

        data_dir = button('打开数据目录', 'DataButton', 'folder', '#8e98a7')
        data_dir.clicked.connect(self.open_data_dir)
        layout.addWidget(data_dir)
        return sidebar

    def build_preview(self) -> QWidget:
        middle = QFrame(objectName='Workspace')
        layout = QVBoxLayout(middle)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        caption = QHBoxLayout()
        caption.setContentsMargins(25, 18, 25, 12)
        caption.addWidget(label('拼图预览', 'WorkspaceHeading'))
        caption.addStretch(1)
        self.preview_mode = label('', 'PreviewMode')
        caption.addWidget(self.preview_mode)
        layout.addLayout(caption)

        self.preview = Preview()
        layout.addWidget(self.preview, 1)

        footer = QFrame(objectName='PreviewFooter')
        footer.setFixedHeight(44)
        row = QHBoxLayout(footer)
        row.setContentsMargins(25, 0, 25, 0)
        self.dimensions = label('', 'Muted')
        row.addWidget(self.dimensions)
        row.addStretch(1)
        row.addWidget(label('PNG', 'Muted'))
        layout.addWidget(footer)
        return middle

    def build_editor(self) -> QWidget:
        panel = QFrame(objectName='Inspector')
        panel.setFixedWidth(292)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(21, 25, 21, 18)
        layout.setSpacing(0)
        layout.addWidget(label('编辑成就', 'SectionHeading'))
        layout.addSpacing(30)

        name_row = QHBoxLayout()
        name_label = label('成就名称', 'FieldLabel')
        name_row.addWidget(name_label)
        name_row.addStretch(1)
        self.title = QLineEdit(objectName='TitleInput')
        self.title.setAccessibleName('成就名称')
        self.title.setMaxLength(80)
        self.title.setPlaceholderText('例如：第一次在山里等日出')
        name_label.setBuddy(self.title)
        self.title_length = label('', 'Muted')
        name_row.addWidget(self.title_length)
        layout.addLayout(name_row)
        layout.addSpacing(9)
        layout.addWidget(self.title)
        layout.addSpacing(27)
        layout.addWidget(label('内容图片', 'FieldLabel'))
        layout.addSpacing(9)
        self.image_input = ImageInput(self.import_image)
        layout.addWidget(self.image_input)
        layout.addSpacing(9)
        layout.addWidget(label('支持 JPG、PNG、WebP 等格式', 'Muted'))
        layout.addStretch(1)

        divider = QFrame(objectName='Rule')
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        layout.addSpacing(13)
        self.status = label('', 'Muted')
        self.status.setMinimumHeight(24)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addSpacing(10)
        self.save_button = button('保存成就', 'SaveButton', 'save', '#f2ede4')
        self.save_button.setToolTip('保存成就 (Ctrl+S)')
        layout.addWidget(self.save_button)
        layout.addSpacing(9)
        self.export_button = button('导出 PNG', 'ExportButton', 'download', '#262019')
        self.export_button.setToolTip('导出 PNG (Ctrl+E)')
        layout.addWidget(self.export_button)
        return panel

    def show_error(self, title: str, detail: str):
        message = QMessageBox(QMessageBox.Icon.Warning, title, detail, parent=self)
        message.setTextFormat(Qt.TextFormat.PlainText)
        message.addButton('关闭', QMessageBox.ButtonRole.AcceptRole)
        message.exec()

    def open_data_dir(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.archive.path.parent))):
            self.show_error('无法打开数据目录', str(self.archive.path.parent))

    def refresh_archive(self):
        rows = self.archive.list()
        blocked = self.records.blockSignals(True)
        try:
            self.records.clear()
            for record_id, title, updated_at in rows:
                date = datetime.fromisoformat(updated_at).replace(tzinfo=timezone.utc).astimezone()
                entry = QListWidgetItem(icon('trophy', GOLD), title)
                entry.setData(RECORD_ID, record_id)
                entry.setSizeHint(QSize(0, 45))
                entry.setToolTip(f'{title}\n更新于 {date:%Y-%m-%d %H:%M}')
                self.records.addItem(entry)
            self.restore_selection()
        finally:
            self.records.blockSignals(blocked)
        self.count.setText(str(len(rows)))
        self.archive_content.setCurrentIndex(1 if rows else 0)

    def restore_selection(self):
        blocked = self.records.blockSignals(True)
        try:
            row = -1
            if self.current:
                for index in range(self.records.count()):
                    if self.records.item(index).data(RECORD_ID) == self.current.id:
                        row = index
                        break
            self.records.setCurrentRow(row)
        finally:
            self.records.blockSignals(blocked)

    def choose_record(self, item: QListWidgetItem | None, previous: QListWidgetItem | None):
        if item is None:
            return
        record_id = item.data(RECORD_ID)
        if self.current and record_id == self.current.id:
            return
        if not self.allow_leave():
            self.restore_selection()
            return
        try:
            record = self.archive.load(record_id)
            photo = read_image(record.image)
        except (RecordChanged, sqlite3.Error, ValueError) as error:
            self.restore_selection()
            self.show_error('无法打开成就', str(error) or '找不到这条成就。')
            return
        self.load_editor(record, photo)

    def load_editor(self, record: Achievement | None, photo: QImage):
        self.current = record
        self.photo = photo
        self.data = record.image if record else b''
        self.filename = record.filename if record else ''
        self.title.setText(record.title if record else '')
        self.image_input.show_file(self.filename, photo)
        self.restore_selection()
        self.update_editor(animate=True)

    def new_record(self):
        if self.allow_leave():
            self.load_editor(None, QImage())
            self.title.setFocus()

    def is_dirty(self) -> bool:
        title = self.title.text().strip()
        if self.current is None:
            return bool(title or self.data)
        return (title, self.filename, self.data) != (
            self.current.title, self.current.filename, self.current.image,
        )

    def update_editor(self, *, animate=False):
        title = self.title.text().strip()
        dirty = self.is_dirty()
        complete = bool(title and self.data)
        self.save_button.setEnabled(complete and dirty)
        self.export_button.setEnabled(complete)
        name_length = len(self.title.text().encode('utf-16-le', errors='surrogatepass')) // 2
        self.title_length.setText(f'{name_length} / {self.title.maxLength()}')
        example = not title and self.photo.isNull() and not self.example.isNull()
        if example:
            self.preview_mode.setText('示例预览')
            self.preview.show_card('第一次在山里等日出', self.example, animate)
        else:
            self.preview_mode.setText('实时预览' if dirty or self.current is None else '已保存')
            self.preview.show_card(title or '未命名成就', self.photo, animate)
        height = BANNER_HEIGHT + photo_height(self.preview.photo)
        self.dimensions.setText(f'{WIDTH} × {height} px' if example or self.data else '等待导入图片')
        if not complete:
            self.status.setText('填写名称并导入图片后即可保存')
        elif dirty:
            self.status.setText('有未保存的修改')
        else:
            self.status.setText('已保存到本地档案')

    def choose_image(self):
        path, _ = QFileDialog.getOpenFileName(self, '导入图片', self.image_dir, IMAGE_FILTER)
        if path:
            self.import_image(Path(path))

    def import_image(self, path: Path):
        try:
            with path.open('rb') as file:
                data = file.read(MAX_FILE_BYTES + 1)
            if len(data) > MAX_FILE_BYTES:
                raise ValueError('请选择小于或等于 64 MB 的图片。')
            photo = read_image(data)
        except (OSError, ValueError) as error:
            self.show_error('无法导入图片', str(error))
            return
        self.photo, self.data, self.filename = photo, data, path.name
        self.image_dir = str(path.parent)
        self.image_input.show_file(self.filename, photo)
        self.update_editor(animate=True)

    def save_record(self) -> bool:
        title = self.title.text().strip()
        if not title or not self.data:
            return False
        try:
            self.current = self.archive.save(title, self.filename, self.data, self.current)
        except RecordChanged:
            self.show_error('保存冲突', '这条成就在另一个窗口中被修改。可以先导出当前预览，再重新打开应用。')
            return False
        except sqlite3.Error as error:
            self.show_error('无法保存成就', str(error))
            return False
        self.update_editor()
        try:
            self.refresh_archive()
        except sqlite3.Error as error:
            self.show_error('成就已保存，列表刷新失败', str(error))
        return True

    def export_image(self):
        title = self.title.text().strip()
        if not title or not self.data:
            return
        default = str(Path(self.export_dir) / filename_for(title))
        dialog = QFileDialog(self, '导出成就拼图', default, 'PNG 图片 (*.png)')
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix('png')
        if not dialog.exec():
            return
        destination = Path(dialog.selectedFiles()[0])
        if destination.suffix.lower() != '.png':
            self.show_error('无法导出图片', '请使用 .png 文件扩展名。')
            return
        file = QSaveFile(str(destination))
        try:
            image = render_png(title, self.photo)
            if not file.open(QSaveFile.OpenModeFlag.WriteOnly):
                raise OSError(file.errorString())
            if not image.save(file, 'PNG'):
                file.cancelWriting()
                raise OSError('PNG 写入失败。')
            if not file.commit():
                raise OSError(file.errorString())
        except OSError as error:
            self.show_error('无法导出图片', str(error))
            return
        self.export_dir = str(destination.parent)
        self.status.setText('PNG 已导出 · 修改未保存' if self.is_dirty() else 'PNG 已导出')

    def allow_leave(self) -> bool:
        if not self.is_dirty():
            return True
        dialog = QMessageBox(QMessageBox.Icon.Question, '未保存的修改',
                             '离开前要保存这条成就吗？' if self.save_button.isEnabled()
                             else '当前成就还缺少名称或图片。要放弃修改吗？', parent=self)
        discard = dialog.addButton('放弃修改', QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton('继续编辑', QMessageBox.ButtonRole.RejectRole)
        save = None
        if self.save_button.isEnabled():
            save = dialog.addButton('保存成就', QMessageBox.ButtonRole.AcceptRole)
            dialog.setDefaultButton(save)
        else:
            dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        clicked = dialog.clickedButton()
        return clicked is discard or (save is not None and clicked is save and self.save_record())

    def closeEvent(self, event):
        if self.allow_leave():
            self.movie_studio.flush_pending()
            event.accept()
        else:
            event.ignore()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName('Life Atlas')
    app.setStyle('Fusion')
    app.setStyleSheet((ROOT / 'theme.qss').read_text(encoding='utf-8'))
    data_dir = os.environ.get('LIFE_ATLAS_DATA_DIR', '').strip()
    if not data_dir:
        data_dir = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation,
        )
    try:
        window = LifeAtlas(Archive(Path(data_dir) / 'achievements.sqlite3'))
    except (OSError, sqlite3.Error) as error:
        QMessageBox.critical(None, '无法打开成就档案', str(error))
        return 1
    window.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
