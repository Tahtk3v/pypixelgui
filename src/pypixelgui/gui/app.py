"""GUI entry point."""

from __future__ import annotations

import logging
import sys


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print("The GUI needs PySide6: pip install pypixelgui", file=sys.stderr)
        return 1

    from ..compat import ensure_ca_certificates
    from ..config import Settings
    from ..device_manager import DeviceManager
    from .main_window import MainWindow

    logging.getLogger(__name__).info("HTTPS certificates: %s", ensure_ca_certificates())
    app = QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("PyPixel GUI")
    from pathlib import Path
    from PySide6.QtGui import QIcon
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("icon.png"))))
    from .theme import apply as apply_theme
    settings = Settings.load()
    apply_theme(app, settings.theme)
    window = MainWindow(DeviceManager(), settings)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
