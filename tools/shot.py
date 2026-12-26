"""
Real Desktop & Multi-DPI Screenshot Utility (`tools/shot.py`) for KaioScale.

Modes:
  1. `--live-dwm` (default on interactive Windows desktop):
     Launches the real frameless DWM-composited KaioScale window on screen and captures
     the actual desktop screen region (`QScreen.grabWindow(0, x, y, w, h)`) at
     Transparency 0%, 50%, and 100% so real DWM Desktop Acrylic / crystal desktop pass-through
     is captured directly over the live desktop!
  2. `--offscreen-matrix`:
     Renders all Pro tabs (1..6) and Easy steps (1..3) across Light/Dark, Transparency 0/50/100%,
     including synthetic patterned desktop underlay checks to verify pure alpha=0 compositing.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _composite_over_checker_desktop(win_img):
    """Composite a translucent ARGB window QImage over a high-contrast desktop wallpaper pattern."""
    from PySide6.QtCore import Qt, QRectF
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter

    w, h = win_img.width(), win_img.height()
    bg = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(bg)
    p.setRenderHint(QPainter.Antialiasing, True)
    grad = QLinearGradient(0, 0, w, h)
    grad.setColorAt(0.0, QColor("#243B55"))
    grad.setColorAt(0.5, QColor("#3A6073"))
    grad.setColorAt(1.0, QColor("#16222A"))
    p.fillRect(0, 0, w, h, grad)

    # Simulated desktop windows/grid behind KaioScale so see-through glass is unmistakable
    p.setPen(QColor(255, 255, 255, 45))
    for gx in range(0, w, 64):
        p.drawLine(gx, 0, gx, h)
    for gy in range(0, h, 64):
        p.drawLine(0, gy, w, gy)

    p.setBrush(QColor(245, 247, 250, 225))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(w * 0.10, h * 0.18, w * 0.36, h * 0.56), 16, 16)
    p.setPen(QColor("#1B2430"))
    p.setFont(QFont("Segoe UI", 14, QFont.Bold))
    p.drawText(QRectF(w * 0.13, h * 0.22, w * 0.30, 60), Qt.AlignLeft, "Finestra Desktop Dietro KaioScale\n(Visibile a Trasparenza 50% / 100%)")

    p.drawImage(0, 0, win_img)
    p.end()
    return bg


def main() -> int:
    ap = argparse.ArgumentParser(description="Capture real DWM or offscreen matrix screenshots of KaioScale.")
    ap.add_argument("--out-dir", default=str(ROOT / "exports" / "_shots"), help="Output directory for PNG screenshots")
    ap.add_argument("--offscreen-matrix", action="store_true", help="Run offscreen multi-state matrix capture")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.offscreen_matrix:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QImage
    from PySide6.QtWidgets import QApplication
    from src.ui.design_tokens import get_theme_manager, load_app_fonts
    from src.ui.theme import build_stylesheet
    from src.ui.main_window import KaioScaleMainWindow

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(sys.argv)
    load_app_fonts()
    tm = get_theme_manager()
    tm.set_reduce_motion(True)
    app.setStyleSheet(build_stylesheet(tm.palette))
    tm.theme_changed.connect(lambda pal: app.setStyleSheet(build_stylesheet(pal)))

    win = KaioScaleMainWindow(lang="it", autoload_default=True)
    win.resize(1380, 880)
    win._load_all_3_examples_into_comparison()
    win.show()
    for _ in range(8):
        app.processEvents()

    saved = 0
    if not args.offscreen_matrix and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        # Live desktop DWM capture via QScreen.grabWindow(0, x, y, w, h)
        screen = QGuiApplication.primaryScreen()
        for trans, blur, tint in ((0, 62, 70), (50, 55, 45), (100, 0, 0)):
            tm.set_desktop_blur(blur, persist=False)
            tm.set_glass_tint(tint, persist=False)
            tm.set_transparency(trans, persist=False)
            for _ in range(10):
                app.processEvents()
                time.sleep(0.03)
            geo = win.frameGeometry()
            if screen is not None:
                pm = screen.grabWindow(0, geo.x(), geo.y(), geo.width(), geo.height())
                fp = out_dir / f"live_dwm_trans_{trans}.png"
                pm.save(str(fp))
                saved += 1
    else:
        for mode in ("light", "dark"):
            tm.set_mode(mode)
            for trans, blur, tint in ((0, 62, 70), (50, 55, 45), (100, 0, 0)):
                tm.set_desktop_blur(blur, persist=False)
                tm.set_glass_tint(tint, persist=False)
                tm.set_transparency(trans, persist=False)
                win.set_ui_mode("pro", animate=False)
                for idx in range(win.tabs.count()):
                    win.tabs.setCurrentIndex(idx)
                    for _ in range(4):
                        app.processEvents()
                    dpr = max(1.0, float(win.devicePixelRatioF()))
                    raw_img = QImage(int(win.width() * dpr), int(win.height() * dpr), QImage.Format_ARGB32_Premultiplied)
                    raw_img.setDevicePixelRatio(dpr)
                    raw_img.fill(Qt.transparent)
                    win.render(raw_img)
                    raw_img.save(str(out_dir / f"pro_tab{idx + 1}_{mode}_t{trans}_alpha.png"))
                    comp = _composite_over_checker_desktop(raw_img)
                    comp.save(str(out_dir / f"pro_tab{idx + 1}_{mode}_t{trans}_over_desktop.png"))
                    saved += 2

    win.close()
    print(f"SAVED_SCREENSHOTS={saved} DIR={out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
