import os
from pathlib import Path
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(scope='session')
def app():
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    application = QApplication.instance() or QApplication([])
    # Qt's offscreen platform starts without fonts on Windows. Load the same UI
    # font used by the real app so screenshots and text metrics are representative.
    font = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts' / 'msyh.ttc'
    if font.exists() and not QFontDatabase.families():
        QFontDatabase.addApplicationFont(str(font))
    application.setStyle('Fusion')
    application.setStyleSheet((ROOT / 'theme.qss').read_text(encoding='utf-8'))
    yield application
    application.processEvents()
