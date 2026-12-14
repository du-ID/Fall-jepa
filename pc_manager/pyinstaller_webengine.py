"""Make bundled DLLs available beside Chromium's helper on Windows."""

import os
from pathlib import Path
import shutil
import sys


bundle = Path(sys._MEIPASS)
qt_directory = bundle / "PySide6"
for library in bundle.glob("*.dll"):
    adjacent = qt_directory / library.name
    if adjacent.exists():
        continue
    try:
        os.link(library, adjacent)
    except OSError:
        shutil.copy2(library, adjacent)

os.environ["QTWEBENGINEPROCESS_PATH"] = str(qt_directory / "QtWebEngineProcess.exe")
os.environ["QTWEBENGINE_RESOURCES_PATH"] = str(qt_directory / "resources")
os.environ["QTWEBENGINE_LOCALES_PATH"] = str(qt_directory / "translations" / "qtwebengine_locales")
