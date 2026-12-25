"""
High-Craft GPU OpenGL (with Automatic Software Fallback) 3D Propeller Viewport.
Features:
  - Satin metallic shaded triangle mesh (smooth vertex/face lighting, MSAA antialiasing)
  - Semi-transparent water plane synced with waterline immersion (mm)
  - 60 fps inertia orbit rotation after drag release
  - Double-click animated camera reset (OutCubic)
  - Gentle intro showcase rotation when a new STEP/STL loads (Reduce Motion aware)
  - Blade sector hover highlight (Pala 1 / 2 / 3)
  - Direct STEP/STL Drag & Drop and live Dark/Light theme adaptation
"""
from __future__ import annotations

import ctypes
import math
import os
import sys
import numpy as np

from PySide6.QtCore import Qt, Signal, QPointF, QRectF, QTimer, QEasingCurve, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QBrush, QFont, QLinearGradient, QSurfaceFormat
from PySide6.QtWidgets import QWidget, QVBoxLayout

from src.ui.design_tokens import get_theme_manager, make_tabular_font, parse_color


class _NativeWinGL:
    """Zero-dependency Windows opengl32.dll ctypes wrapper (avoids PyOpenGL/Nuitka plugin bugs)."""

    GL_DEPTH_TEST = 0x0B71
    GL_MULTISAMPLE = 0x809D
    GL_NORMALIZE = 0x0BA1
    GL_LIGHTING = 0x0B50
    GL_LIGHT0 = 0x4000
    GL_LIGHT1 = 0x4001
    GL_COLOR_MATERIAL = 0x0B57
    GL_LIGHT_MODEL_TWO_SIDE = 0x0B52
    GL_TRUE = 1
    GL_FALSE = 0
    GL_SMOOTH = 0x1D01
    GL_AMBIENT = 0x1200
    GL_DIFFUSE = 0x1201
    GL_SPECULAR = 0x1202
    GL_POSITION = 0x1203
    GL_FRONT_AND_BACK = 0x0408
    GL_SHININESS = 0x1601
    GL_COLOR_BUFFER_BIT = 0x00004000
    GL_DEPTH_BUFFER_BIT = 0x00000100
    GL_PROJECTION = 0x1701
    GL_MODELVIEW = 0x1700
    GL_VERTEX_ARRAY = 0x8074
    GL_NORMAL_ARRAY = 0x8075
    GL_COLOR_ARRAY = 0x8076
    GL_FLOAT = 0x1406
    GL_TRIANGLES = 0x0004
    GL_QUADS = 0x0007
    GL_LINE_LOOP = 0x0002
    GL_BLEND = 0x0BE2
    GL_SRC_ALPHA = 0x0302
    GL_ONE_MINUS_SRC_ALPHA = 0x0303

    def __init__(self):
        lib = ctypes.windll.opengl32
        self._lib = lib
        c_u, c_i, c_f, c_d, c_p, c_b = (
            ctypes.c_uint, ctypes.c_int, ctypes.c_float, ctypes.c_double, ctypes.c_void_p, ctypes.c_ubyte
        )
        lib.glEnable.argtypes = [c_u]
        lib.glDisable.argtypes = [c_u]
        lib.glClearColor.argtypes = [c_f, c_f, c_f, c_f]
        lib.glClear.argtypes = [c_u]
        lib.glViewport.argtypes = [c_i, c_i, c_i, c_i]
        lib.glLightModeli.argtypes = [c_u, c_i]
        lib.glShadeModel.argtypes = [c_u]
        lib.glLightfv.argtypes = [c_u, c_u, ctypes.POINTER(c_f)]
        lib.glMaterialfv.argtypes = [c_u, c_u, ctypes.POINTER(c_f)]
        lib.glMaterialf.argtypes = [c_u, c_u, c_f]
        lib.glMatrixMode.argtypes = [c_u]
        lib.glLoadIdentity.argtypes = []
        lib.glOrtho.argtypes = [c_d, c_d, c_d, c_d, c_d, c_d]
        lib.glRotatef.argtypes = [c_f, c_f, c_f, c_f]
        lib.glEnableClientState.argtypes = [c_u]
        lib.glDisableClientState.argtypes = [c_u]
        lib.glVertexPointer.argtypes = [c_i, c_u, c_i, c_p]
        lib.glNormalPointer.argtypes = [c_u, c_i, c_p]
        lib.glColorPointer.argtypes = [c_i, c_u, c_i, c_p]
        lib.glDrawArrays.argtypes = [c_u, c_i, c_i]
        lib.glBlendFunc.argtypes = [c_u, c_u]
        lib.glDepthMask.argtypes = [c_b]
        lib.glColor4f.argtypes = [c_f, c_f, c_f, c_f]
        lib.glLineWidth.argtypes = [c_f]
        lib.glBegin.argtypes = [c_u]
        lib.glEnd.argtypes = []
        lib.glVertex3f.argtypes = [c_f, c_f, c_f]

    def glEnable(self, cap): self._lib.glEnable(cap)
    def glDisable(self, cap): self._lib.glDisable(cap)
    def glClearColor(self, r, g, b, a): self._lib.glClearColor(r, g, b, a)
    def glClear(self, mask): self._lib.glClear(mask)
    def glViewport(self, x, y, w, h): self._lib.glViewport(x, y, w, h)
    def glLightModeli(self, pname, param): self._lib.glLightModeli(pname, param)
    def glShadeModel(self, mode): self._lib.glShadeModel(mode)
    def glLightfv(self, light, pname, vals):
        arr = (ctypes.c_float * len(vals))(*vals)
        self._lib.glLightfv(light, pname, arr)
    def glMaterialfv(self, face, pname, vals):
        arr = (ctypes.c_float * len(vals))(*vals)
        self._lib.glMaterialfv(face, pname, arr)
    def glMaterialf(self, face, pname, val): self._lib.glMaterialf(face, pname, float(val))
    def glMatrixMode(self, mode): self._lib.glMatrixMode(mode)
    def glLoadIdentity(self): self._lib.glLoadIdentity()
    def glOrtho(self, l, r, b, t, n, f): self._lib.glOrtho(l, r, b, t, n, f)
    def glRotatef(self, ang, x, y, z): self._lib.glRotatef(ang, x, y, z)
    def glEnableClientState(self, arr): self._lib.glEnableClientState(arr)
    def glDisableClientState(self, arr): self._lib.glDisableClientState(arr)
    def glVertexPointer(self, size, typ, stride, arr):
        self._lib.glVertexPointer(size, typ, stride, ctypes.c_void_p(arr.ctypes.data))
    def glNormalPointer(self, typ, stride, arr):
        self._lib.glNormalPointer(typ, stride, ctypes.c_void_p(arr.ctypes.data))
    def glColorPointer(self, size, typ, stride, arr):
        self._lib.glColorPointer(size, typ, stride, ctypes.c_void_p(arr.ctypes.data))
    def glDrawArrays(self, mode, first, count): self._lib.glDrawArrays(mode, first, count)
    def glBlendFunc(self, s, d): self._lib.glBlendFunc(s, d)
    def glDepthMask(self, flag): self._lib.glDepthMask(1 if flag else 0)
    def glColor4f(self, r, g, b, a): self._lib.glColor4f(r, g, b, a)
    def glLineWidth(self, w): self._lib.glLineWidth(w)
    def glBegin(self, mode): self._lib.glBegin(mode)
    def glEnd(self): self._lib.glEnd()
    def glVertex3f(self, x, y, z): self._lib.glVertex3f(x, y, z)


try:
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    if sys.platform == "win32" and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        gl = _NativeWinGL()
        _HAS_GL = True
    else:
        gl = None
        _HAS_GL = False
except Exception:
    QOpenGLWidget = None  # type: ignore[assignment]
    gl = None
    _HAS_GL = False


def _cluster_decimate_tris(tris: np.ndarray, target_max: int = 2400) -> np.ndarray:
    """
    Smooth watertight vertex-clustering decimation (pure NumPy, ~8ms).
    Replaces each spatial cell with the mean centroid of original vertices so curved
    cleaver blades remain silky smooth with zero holes or voxel stair-stepping.
    """
    t = np.asarray(tris, dtype=np.float32)
    if len(t) <= target_max:
        return t
    span = float(np.max(np.abs(t)))
    pts = t.reshape(-1, 3)
    for cell_frac in (0.015, 0.022, 0.030, 0.040, 0.052):
        cell = max(0.8, span * cell_frac)
        q_pts = np.ascontiguousarray(np.round(pts / cell).astype(np.int32))
        dt_p = np.dtype((np.void, q_pts.dtype.itemsize * 3))
        _, inv = np.unique(q_pts.view(dt_p), return_inverse=True)
        inv = inv.ravel()
        t_idx = inv.reshape(-1, 3)
        valid = (t_idx[:, 0] != t_idx[:, 1]) & (t_idx[:, 1] != t_idx[:, 2]) & (t_idx[:, 2] != t_idx[:, 0])
        tv = t_idx[valid]
        if len(tv) == 0:
            continue
        tv_sorted = np.ascontiguousarray(tv)
        dt_t = np.dtype((np.void, tv_sorted.dtype.itemsize * 3))
        _, uniq_tri = np.unique(tv_sorted.view(dt_t), return_index=True)
        if len(uniq_tri) <= target_max or cell_frac >= 0.052:
            n_uniq = int(inv.max()) + 1
            counts = np.bincount(inv, minlength=n_uniq).astype(np.float32)[:, None]
            centroids = np.column_stack([
                np.bincount(inv, weights=pts[:, 0], minlength=n_uniq),
                np.bincount(inv, weights=pts[:, 1], minlength=n_uniq),
                np.bincount(inv, weights=pts[:, 2], minlength=n_uniq),
            ]).astype(np.float32) / np.maximum(counts, 1.0)
            return centroids[tv[uniq_tri]]
    return t[:target_max]


def _compute_blade_ids(centers: np.ndarray, n_blades: int = 3) -> np.ndarray:
    """Assign blade sector index 0..n_blades-1 (and -1 for hub region r < 16 mm)."""
    r = np.hypot(centers[:, 0], centers[:, 1])
    ang = (np.arctan2(centers[:, 1], centers[:, 0]) + 2.0 * np.pi) % (2.0 * np.pi)
    sector = np.floor(ang / (2.0 * np.pi / max(1, n_blades))).astype(np.int32)
    sector[r < 16.5] = -1
    return sector


class _SoftwarePropCanvas(QWidget):
    """Smooth 60fps shaded mesh renderer (fallback when OpenGL unavailable / headless tests)."""

    file_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self._init_camera_state()

    def _init_camera_state(self):
        self._tris: np.ndarray | None = None
        self._centers: np.ndarray | None = None
        self._normals: np.ndarray | None = None
        self._blade_ids: np.ndarray | None = None
        self._scale_r = 85.0
        self._waterline_mm = 0.0
        self._show_waterline = True
        self._prop_label = ""
        self._hint_text = "Trascina qui un file .stp / .step / .stl\noppure scegli un'elica di riferimento"

        self._yaw_deg = 36.0
        self._pitch_deg = 22.0
        self._zoom = 1.0
        self._vel_yaw = 0.0
        self._vel_pitch = 0.0
        self._last_pos = None
        self._dragging = False
        self._hovered_blade = -1
        self._intro_spin_ticks = 0

        self._inertia_timer = QTimer(self)
        self._inertia_timer.setInterval(16)  # ~60 fps
        self._inertia_timer.timeout.connect(self._tick_motion)

        self._reset_anim = QVariantAnimation(self)
        self._reset_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._reset_anim.valueChanged.connect(self._on_reset_tick)
        self._reset_start = (36.0, 22.0, 1.0)

        get_theme_manager().theme_changed.connect(lambda _p: self.update())

    def set_hint_text(self, text: str):
        self._hint_text = text
        self.update()

    def set_waterline(self, wl_mm: float, show: bool = True):
        self._waterline_mm = float(wl_mm)
        self._show_waterline = bool(show)
        self.update()

    def reset_view(self, animated: bool = True):
        self._vel_yaw = 0.0
        self._vel_pitch = 0.0
        self._intro_spin_ticks = 0
        dur = get_theme_manager().duration(360) if animated else 0
        if dur <= 0:
            self._yaw_deg, self._pitch_deg, self._zoom = 36.0, 22.0, 1.0
            self.update()
            return
        self._reset_start = (self._yaw_deg, self._pitch_deg, self._zoom)
        self._reset_anim.stop()
        self._reset_anim.setDuration(dur)
        self._reset_anim.setStartValue(0.0)
        self._reset_anim.setEndValue(1.0)
        self._reset_anim.start()

    def _on_reset_tick(self, v):
        t = float(v)
        sy, sp, sz = self._reset_start
        # Shortest angular path for yaw
        dy = ((36.0 - sy + 180.0) % 360.0) - 180.0
        self._yaw_deg = (sy + dy * t) % 360.0
        self._pitch_deg = sp + (22.0 - sp) * t
        self._zoom = sz + (1.0 - sz) * t
        self.update()

    def set_mesh(self, tris_mm: np.ndarray | None, label: str = ""):
        self._prop_label = label
        self._hovered_blade = -1
        if tris_mm is None or len(tris_mm) == 0:
            self._tris = None
            self._centers = None
            self._normals = None
            self._blade_ids = None
            self.update()
            return

        t = _cluster_decimate_tris(tris_mm, target_max=2200)
        self._tris = t
        self._centers = t.mean(axis=1)
        v0, v1, v2 = t[:, 0], t[:, 1], t[:, 2]
        nrm = np.cross(v1 - v0, v2 - v0)
        nl = np.linalg.norm(nrm, axis=1, keepdims=True)
        self._normals = nrm / np.maximum(nl, 1e-6)
        self._blade_ids = _compute_blade_ids(self._centers, 3)
        self._scale_r = max(45.0, float(np.max(np.linalg.norm(t.reshape((-1, 3)), axis=1))))

        # Gentle 1.5s intro showcase spin on fresh load (respects Reduce Motion)
        if get_theme_manager().duration(100) > 0:
            self._intro_spin_ticks = 90
            if not self._inertia_timer.isActive():
                self._inertia_timer.start()
        self.update()

    def _tick_motion(self):
        moved = False
        if not self._dragging:
            if self._intro_spin_ticks > 0:
                self._yaw_deg = (self._yaw_deg + 0.42) % 360.0
                self._intro_spin_ticks -= 1
                moved = True
            elif abs(self._vel_yaw) > 0.03 or abs(self._vel_pitch) > 0.03:
                self._yaw_deg = (self._yaw_deg + self._vel_yaw) % 360.0
                self._pitch_deg = max(-88.0, min(88.0, self._pitch_deg + self._vel_pitch))
                self._vel_yaw *= 0.90
                self._vel_pitch *= 0.90
                moved = True
            else:
                self._vel_yaw = 0.0
                self._vel_pitch = 0.0
                self._inertia_timer.stop()
        if moved:
            self.update()

    def _rot_matrix(self) -> np.ndarray:
        cy = math.cos(math.radians(self._yaw_deg))
        sy = math.sin(math.radians(self._yaw_deg))
        cp = math.cos(math.radians(self._pitch_deg))
        sp = math.sin(math.radians(self._pitch_deg))
        ry = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]], dtype=np.float32)
        rx = np.array([[1.0, 0.0, 0.0], [0.0, cp, -sp], [0.0, sp, cp]], dtype=np.float32)
        return rx @ ry

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                if u.toLocalFile().lower().endswith((".stp", ".step", ".stl")):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event):
        for u in event.mimeData().urls():
            lf = u.toLocalFile()
            if lf.lower().endswith((".stp", ".step", ".stl")):
                self.file_dropped.emit(lf)
                event.acceptProposedAction()
                return

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.reset_view(animated=True)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._reset_anim.stop()
            self._intro_spin_ticks = 0
            self._vel_yaw = 0.0
            self._vel_pitch = 0.0
            self._last_pos = event.position()
            self._dragging = True
        elif event.button() == Qt.RightButton:
            self.reset_view(animated=True)

    def mouseMoveEvent(self, event):
        if self._dragging and self._last_pos is not None:
            dx = event.position().x() - self._last_pos.x()
            dy = event.position().y() - self._last_pos.y()
            self._vel_yaw = dx * 0.52
            self._vel_pitch = dy * 0.52
            self._yaw_deg = (self._yaw_deg + self._vel_yaw) % 360.0
            self._pitch_deg = max(-88.0, min(88.0, self._pitch_deg + self._vel_pitch))
            self._last_pos = event.position()
            self.update()
        elif self._centers is not None and not self._dragging:
            # Lightweight screen-space hover blade detection
            w, h = max(1, self.width()), max(1, self.height())
            cx, cy = w * 0.5, h * 0.52
            scale = (min(w, h) * 0.40 / self._scale_r) * self._zoom
            rot = self._rot_matrix()
            c_rot = self._centers[::6] @ rot.T
            b_ids = self._blade_ids[::6]
            px = cx + c_rot[:, 0] * scale
            py = cy - c_rot[:, 1] * scale
            d2 = (px - event.position().x()) ** 2 + (py - event.position().y()) ** 2
            idx = int(np.argmin(d2))
            new_b = int(b_ids[idx]) if d2[idx] < 480.0 else -1
            if new_b != self._hovered_blade:
                self._hovered_blade = new_b
                self.update()

    def mouseReleaseEvent(self, event):
        self._last_pos = None
        self._dragging = False
        if get_theme_manager().duration(100) > 0 and (abs(self._vel_yaw) > 0.15 or abs(self._vel_pitch) > 0.15):
            if not self._inertia_timer.isActive():
                self._inertia_timer.start()
        self.update()

    def leaveEvent(self, event):
        if self._hovered_blade != -1:
            self._hovered_blade = -1
            self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        factor = 1.11 if delta > 0 else (1.0 / 1.11)
        self._zoom = max(0.4, min(3.6, self._zoom * factor))
        self.update()

    def _draw_hud_overlay(self, p: QPainter, w: int, h: int, rot: np.ndarray):
        pal = get_theme_manager().palette
        # Top-left model badge
        if self._prop_label:
            p.setPen(QColor(pal.text_primary))
            p.setFont(make_tabular_font(11, QFont.DemiBold))
            p.drawText(16, 28, self._prop_label)

        # Hover blade badge
        if self._hovered_blade >= 0:
            pill = QRectF(w - 112, 12, 96, 26)
            p.setPen(QPen(QColor(pal.accent), 1.0))
            p.setBrush(parse_color(pal.bg_toast))
            p.drawRoundedRect(pill, 13, 13)
            p.setPen(QColor(pal.accent))
            p.setFont(make_tabular_font(9, QFont.DemiBold))
            p.drawText(pill, Qt.AlignCenter, f"Pala {self._hovered_blade + 1} / 3")

        # Bottom hint
        p.setPen(QColor(pal.text_muted))
        p.setFont(make_tabular_font(8, QFont.Normal))
        wl_note = f"  •  Acqua Y = {self._waterline_mm:+.0f} mm" if self._show_waterline else ""
        p.drawText(16, h - 14, f"Trascina: Ruota  •  Rotella: Zoom  •  Doppio clic: Centra{wl_note}")

        # Minimal axis triad in bottom-right
        ox, oy = w - 42, h - 42
        axes = [
            (np.array([22.0, 0.0, 0.0], dtype=np.float32), QColor(pal.error), "X"),
            (np.array([0.0, 22.0, 0.0], dtype=np.float32), QColor(pal.success), "Y"),
            (np.array([0.0, 0.0, 22.0], dtype=np.float32), QColor(pal.accent), "+Z"),
        ]
        for vec, col, txt in axes:
            vr = vec @ rot.T
            p.setPen(QPen(col, 2.0, Qt.SolidLine, Qt.RoundCap))
            ex, ey = ox + float(vr[0]), oy - float(vr[1])
            p.drawLine(QPointF(ox, oy), QPointF(ex, ey))
            p.setFont(make_tabular_font(8, QFont.Bold))
            p.drawText(QPointF(ex + 3, ey + 3), txt)

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()

        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, QColor(pal.viewport_bg_top))
        grad.setColorAt(1.0, QColor(pal.viewport_bg_bottom))
        p.setPen(QPen(QColor(pal.border_subtle), 1))
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 16.0, 16.0)

        if self._tris is None or len(self._tris) == 0:
            p.setPen(QColor(pal.text_muted))
            p.setFont(make_tabular_font(11))
            p.drawText(self.rect(), Qt.AlignCenter, self._hint_text)
            p.end()
            return

        rot = self._rot_matrix()
        cx, cy = w * 0.5, h * 0.52
        scale = (min(w, h) * 0.40 / self._scale_r) * self._zoom

        step = 2 if (self._dragging and len(self._tris) > 3000) else 1
        tris_d = self._tris[::step]
        nrm_d = self._normals[::step]
        ctr_d = self._centers[::step]
        bid_d = self._blade_ids[::step]

        verts_rot = tris_d @ rot.T
        nrm_rot = nrm_d @ rot.T

        light1 = np.array([0.42, 0.62, 0.66], dtype=np.float32)
        light1 /= np.linalg.norm(light1)
        light2 = np.array([-0.60, -0.35, 0.72], dtype=np.float32)
        light2 /= np.linalg.norm(light2)

        ndotl1 = np.abs(nrm_rot @ light1)
        ndotl2 = np.maximum(0.0, np.abs(nrm_rot @ light2))
        spec = np.power(np.maximum(0.0, np.abs(nrm_rot[:, 2])), 14.0)
        lum = np.clip(0.20 + 0.60 * ndotl1 + 0.20 * ndotl2 + 0.28 * spec, 0.14, 1.0)

        depths = verts_rot[:, :, 2].mean(axis=1)
        order = np.argsort(depths)
        sx = cx + verts_rot[order, :, 0] * scale
        sy = cy - verts_rot[order, :, 1] * scale
        lum_ord = lum[order]
        y_ord = ctr_d[order, 1]
        b_ord = bid_d[order]

        if self._show_waterline:
            r_box = self._scale_r * 1.15
            wl = self._waterline_mm
            plane = np.array(
                [[-r_box, wl, -r_box], [r_box, wl, -r_box], [r_box, wl, r_box], [-r_box, wl, r_box]],
                dtype=np.float32,
            ) @ rot.T
            poly_wl = QPolygonF([QPointF(cx + pt[0] * scale, cy - pt[1] * scale) for pt in plane])
            p.setPen(QPen(QColor(pal.accent), 1.2, Qt.DashLine))
            p.setBrush(QBrush(QColor(10, 132, 255, 28)))
            p.drawPolygon(poly_wl)

        p.setPen(Qt.NoPen)
        wl_y = self._waterline_mm
        hb = self._hovered_blade
        for i in range(len(order)):
            ll = float(lum_ord[i])
            if hb >= 0 and int(b_ord[i]) == hb:
                r_c, g_c, b_c = int(42 + 125 * ll), int(148 + 100 * ll), int(235 + 20 * ll)
            elif self._show_waterline and y_ord[i] <= wl_y:
                r_c, g_c, b_c = int(52 + 118 * ll), int(122 + 115 * ll), int(162 + 88 * ll)
            else:
                r_c, g_c, b_c = int(95 + 148 * ll), int(102 + 144 * ll), int(114 + 136 * ll)
            p.setBrush(QColor(min(255, r_c), min(255, g_c), min(255, b_c)))
            p.drawPolygon([
                QPointF(float(sx[i, 0]), float(sy[i, 0])),
                QPointF(float(sx[i, 1]), float(sy[i, 1])),
                QPointF(float(sx[i, 2]), float(sy[i, 2])),
            ])

        self._draw_hud_overlay(p, w, h, rot)
        p.end()


if _HAS_GL and QOpenGLWidget is not None:
    class _OpenGLPropCanvas(QOpenGLWidget):
        """Hardware-accelerated GPU OpenGL 3D propeller viewport (60+ fps, MSAA, satin metallic shader)."""

        file_dropped = Signal(str)

        def __init__(self, parent=None):
            super().__init__(parent)
            fmt = QSurfaceFormat()
            fmt.setSamples(4)
            fmt.setDepthBufferSize(24)
            self.setFormat(fmt)
            self.setAcceptDrops(True)
            self.setMouseTracking(True)
            self._v_flat: np.ndarray | None = None
            self._n_flat: np.ndarray | None = None
            self._c_flat: np.ndarray | None = None
            self._dirty_colors = True
            _SoftwarePropCanvas._init_camera_state(self)

        # Reuse all interaction / inertia / animation methods cleanly from _SoftwarePropCanvas
        set_hint_text = _SoftwarePropCanvas.set_hint_text
        reset_view = _SoftwarePropCanvas.reset_view
        _on_reset_tick = _SoftwarePropCanvas._on_reset_tick
        _tick_motion = _SoftwarePropCanvas._tick_motion
        _rot_matrix = _SoftwarePropCanvas._rot_matrix
        dragEnterEvent = _SoftwarePropCanvas.dragEnterEvent
        dropEvent = _SoftwarePropCanvas.dropEvent
        mouseDoubleClickEvent = _SoftwarePropCanvas.mouseDoubleClickEvent
        mousePressEvent = _SoftwarePropCanvas.mousePressEvent
        mouseMoveEvent = _SoftwarePropCanvas.mouseMoveEvent
        mouseReleaseEvent = _SoftwarePropCanvas.mouseReleaseEvent
        leaveEvent = _SoftwarePropCanvas.leaveEvent
        wheelEvent = _SoftwarePropCanvas.wheelEvent
        _draw_hud_overlay = _SoftwarePropCanvas._draw_hud_overlay

        def set_waterline(self, wl_mm: float, show: bool = True):
            self._waterline_mm = float(wl_mm)
            self._show_waterline = bool(show)
            self._dirty_colors = True
            self.update()

        def set_mesh(self, tris_mm: np.ndarray | None, label: str = ""):
            self._prop_label = label
            self._hovered_blade = -1
            if tris_mm is None or len(tris_mm) == 0:
                self._tris = None
                self._v_flat = None
                self._n_flat = None
                self._c_flat = None
                self.update()
                return

            # GPU OpenGL renders the full watertight high-res CAD mesh smoothly at 60+ fps!
            t = np.asarray(tris_mm, dtype=np.float32)
            if len(t) > 220000:
                t = _cluster_decimate_tris(t, target_max=120000)
            self._tris = t
            self._centers = t.mean(axis=1)
            v0, v1, v2 = t[:, 0], t[:, 1], t[:, 2]
            nrm = np.cross(v1 - v0, v2 - v0)
            nl = np.linalg.norm(nrm, axis=1, keepdims=True)
            self._normals = (nrm / np.maximum(nl, 1e-6)).astype(np.float32)
            self._blade_ids = _compute_blade_ids(self._centers, 3)
            self._scale_r = max(45.0, float(np.max(np.linalg.norm(t.reshape((-1, 3)), axis=1))))

            self._v_flat = np.ascontiguousarray(t.reshape(-1, 3), dtype=np.float32)
            self._n_flat = np.ascontiguousarray(np.repeat(self._normals, 3, axis=0), dtype=np.float32)
            self._dirty_colors = True

            if get_theme_manager().duration(100) > 0:
                self._intro_spin_ticks = 90
                if not self._inertia_timer.isActive():
                    self._inertia_timer.start()
            self.update()

        def _rebuild_vertex_colors(self):
            if self._centers is None or self._blade_ids is None:
                return
            n = len(self._centers)
            cols = np.empty((n, 3), dtype=np.float32)
            # Satin machined stainless/titanium for emerged portion
            cols[:] = (0.78, 0.81, 0.86)
            if self._show_waterline:
                sub = self._centers[:, 1] <= self._waterline_mm
                cols[sub] = (0.34, 0.68, 0.88)
            if self._hovered_blade >= 0:
                hb = (self._blade_ids == self._hovered_blade)
                cols[hb] = (0.20, 0.64, 1.0)
            self._c_flat = np.ascontiguousarray(np.repeat(cols, 3, axis=0), dtype=np.float32)
            self._dirty_colors = False

        def initializeGL(self):
            gl.glEnable(gl.GL_DEPTH_TEST)
            gl.glEnable(gl.GL_MULTISAMPLE)
            gl.glEnable(gl.GL_NORMALIZE)
            gl.glEnable(gl.GL_LIGHTING)
            gl.glEnable(gl.GL_LIGHT0)
            gl.glEnable(gl.GL_LIGHT1)
            gl.glEnable(gl.GL_COLOR_MATERIAL)
            gl.glLightModeli(gl.GL_LIGHT_MODEL_TWO_SIDE, gl.GL_TRUE)
            gl.glShadeModel(gl.GL_SMOOTH)

            gl.glLightfv(gl.GL_LIGHT0, gl.GL_AMBIENT, [0.24, 0.26, 0.30, 1.0])
            gl.glLightfv(gl.GL_LIGHT0, gl.GL_DIFFUSE, [0.88, 0.90, 0.94, 1.0])
            gl.glLightfv(gl.GL_LIGHT0, gl.GL_SPECULAR, [0.95, 0.97, 1.0, 1.0])

            gl.glLightfv(gl.GL_LIGHT1, gl.GL_DIFFUSE, [0.28, 0.42, 0.56, 1.0])
            gl.glLightfv(gl.GL_LIGHT1, gl.GL_SPECULAR, [0.35, 0.50, 0.65, 1.0])

            gl.glMaterialfv(gl.GL_FRONT_AND_BACK, gl.GL_SPECULAR, [0.62, 0.66, 0.72, 1.0])
            gl.glMaterialf(gl.GL_FRONT_AND_BACK, gl.GL_SHININESS, 56.0)

        def paintGL(self):
            pal = get_theme_manager().palette
            bg = QColor(pal.viewport_bg_bottom)
            gl.glClearColor(bg.redF(), bg.greenF(), bg.blueF(), 1.0)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT | gl.GL_DEPTH_BUFFER_BIT)

            w, h = max(1, self.width()), max(1, self.height())
            dpr = self.devicePixelRatioF()
            gl.glViewport(0, 0, int(w * dpr), int(h * dpr))

            if self._v_flat is not None and len(self._v_flat) > 0:
                if self._dirty_colors or self._c_flat is None:
                    self._rebuild_vertex_colors()
                aspect = w / float(h)
                span = (self._scale_r * 1.28) / self._zoom

                gl.glMatrixMode(gl.GL_PROJECTION)
                gl.glLoadIdentity()
                if aspect >= 1.0:
                    gl.glOrtho(-span * aspect, span * aspect, -span, span, -span * 10.0, span * 10.0)
                else:
                    gl.glOrtho(-span, span, -span / aspect, span / aspect, -span * 10.0, span * 10.0)

                gl.glMatrixMode(gl.GL_MODELVIEW)
                gl.glLoadIdentity()
                gl.glLightfv(gl.GL_LIGHT0, gl.GL_POSITION, [0.45, 0.70, 0.80, 0.0])
                gl.glLightfv(gl.GL_LIGHT1, gl.GL_POSITION, [-0.65, -0.35, 0.65, 0.0])

                gl.glRotatef(self._pitch_deg, 1.0, 0.0, 0.0)
                gl.glRotatef(self._yaw_deg, 0.0, 1.0, 0.0)

                gl.glEnable(gl.GL_LIGHTING)
                gl.glEnableClientState(gl.GL_VERTEX_ARRAY)
                gl.glEnableClientState(gl.GL_NORMAL_ARRAY)
                gl.glEnableClientState(gl.GL_COLOR_ARRAY)
                gl.glVertexPointer(3, gl.GL_FLOAT, 0, self._v_flat)
                gl.glNormalPointer(gl.GL_FLOAT, 0, self._n_flat)
                gl.glColorPointer(3, gl.GL_FLOAT, 0, self._c_flat)
                gl.glDrawArrays(gl.GL_TRIANGLES, 0, len(self._v_flat))
                gl.glDisableClientState(gl.GL_COLOR_ARRAY)
                gl.glDisableClientState(gl.GL_NORMAL_ARRAY)
                gl.glDisableClientState(gl.GL_VERTEX_ARRAY)

                # Semi-transparent water surface plane
                if self._show_waterline:
                    gl.glDisable(gl.GL_LIGHTING)
                    gl.glEnable(gl.GL_BLEND)
                    gl.glBlendFunc(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA)
                    gl.glDepthMask(gl.GL_FALSE)
                    rb = self._scale_r * 1.18
                    wl = self._waterline_mm
                    gl.glColor4f(0.04, 0.52, 1.0, 0.14)
                    gl.glBegin(gl.GL_QUADS)
                    gl.glVertex3f(-rb, wl, -rb)
                    gl.glVertex3f(rb, wl, -rb)
                    gl.glVertex3f(rb, wl, rb)
                    gl.glVertex3f(-rb, wl, rb)
                    gl.glEnd()
                    gl.glColor4f(0.20, 0.84, 0.94, 0.68)
                    gl.glLineWidth(1.4)
                    gl.glBegin(gl.GL_LINE_LOOP)
                    gl.glVertex3f(-rb, wl, -rb)
                    gl.glVertex3f(rb, wl, -rb)
                    gl.glVertex3f(rb, wl, rb)
                    gl.glVertex3f(-rb, wl, rb)
                    gl.glEnd()
                    gl.glDepthMask(gl.GL_TRUE)
                    gl.glDisable(gl.GL_BLEND)

            # Crisp 2D HUD overlay via QPainter over OpenGL
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            if self._v_flat is None:
                p.setPen(QColor(pal.text_muted))
                p.setFont(make_tabular_font(11))
                p.drawText(self.rect(), Qt.AlignCenter, self._hint_text)
            else:
                self._draw_hud_overlay(p, w, h, self._rot_matrix())
            p.end()

        def mouseMoveEvent(self, event):
            old_b = self._hovered_blade
            _SoftwarePropCanvas.mouseMoveEvent(self, event)
            if self._hovered_blade != old_b:
                self._dirty_colors = True
                self.update()


class Propeller3DWidget(QWidget):
    """Public 3D Propeller Viewport wrapper selecting GPU OpenGL when available or smooth fallback."""

    file_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(360)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        if _HAS_GL and QOpenGLWidget is not None:
            self._canvas = _OpenGLPropCanvas(self)
        else:
            self._canvas = _SoftwarePropCanvas(self)
        self._canvas.file_dropped.connect(self.file_dropped.emit)
        lay.addWidget(self._canvas)

    def set_hint_text(self, text: str):
        self._canvas.set_hint_text(text)

    def set_waterline(self, wl_mm: float, show: bool = True):
        self._canvas.set_waterline(wl_mm, show)

    def reset_view(self):
        self._canvas.reset_view(animated=True)

    def set_mesh(self, tris_mm: np.ndarray | None, label: str = ""):
        self._canvas.set_mesh(tris_mm, label)
