"""
High-Craft GPU OpenGL (with Automatic Software Fallback) 3D Propeller Viewport.
Bug A1 Architecture Fix:
  - ZERO QPainter(self) inside paintGL() -> eliminates Qt6 OpenGL2 shader state pollution!
  - Dedicated WA_TransparentForMouseEvents HUD overlay widget for crisp 2D badges & axis triad.
  - Smooth per-vertex normals for satin metallic blades, semi-transparent glass water plane.
  - Complete camera controls:
      * Left drag: Orbit with 60fps inertia
      * Right or Middle drag: Screen-aligned Pan
      * Mouse wheel / Touchpad pinch: Cursor-centered Zoom
      * Double-click: Animated camera reset (OutCubic)
      * Native touchpad Pan / Zoom / Rotate gesture support
  - Safe context re-init on resize/tab switch (camera & mesh never reset unexpectedly).
"""
from __future__ import annotations

import ctypes
import math
import os
import sys
import numpy as np

from PySide6.QtCore import (
    Qt,
    QEvent,
    Signal,
    QPointF,
    QRectF,
    QTimer,
    QEasingCurve,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPen,
    QPolygonF,
    QBrush,
    QFont,
    QSurfaceFormat,
)
from PySide6.QtWidgets import QWidget

from src.ui.design_tokens import get_theme_manager, make_tabular_font, parse_color


class _NativeWinGL:
    """Zero-dependency Windows opengl32.dll ctypes wrapper (clean isolated OpenGL 1.1 state)."""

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
    GL_ONE = 1
    GL_SRC_ALPHA = 0x0302
    GL_ONE_MINUS_SRC_ALPHA = 0x0303
    GL_CULL_FACE = 0x0B44
    GL_SCISSOR_TEST = 0x0C11
    GL_TEXTURE_2D = 0x0DE1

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
        lib.glTranslatef.argtypes = [c_f, c_f, c_f]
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
    def glTranslatef(self, x, y, z): self._lib.glTranslatef(float(x), float(y), float(z))
    def glRotatef(self, ang, x, y, z): self._lib.glRotatef(float(ang), float(x), float(y), float(z))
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
    def glColor4f(self, r, g, b, a): self._lib.glColor4f(float(r), float(g), float(b), float(a))
    def glLineWidth(self, w): self._lib.glLineWidth(float(w))
    def glBegin(self, mode): self._lib.glBegin(mode)
    def glEnd(self): self._lib.glEnd()
    def glVertex3f(self, x, y, z): self._lib.glVertex3f(float(x), float(y), float(z))


try:
    from PySide6.QtGui import QOffscreenSurface, QOpenGLContext
    from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat
    if sys.platform == "win32" and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        gl = _NativeWinGL()
        _HAS_GL = True
    else:
        gl = None
        _HAS_GL = False
except Exception:
    QOffscreenSurface = None  # type: ignore[assignment]
    QOpenGLContext = None  # type: ignore[assignment]
    QOpenGLFramebufferObject = None  # type: ignore[assignment]
    QOpenGLFramebufferObjectFormat = None  # type: ignore[assignment]
    gl = None
    _HAS_GL = False


def _cluster_decimate_tris(tris: np.ndarray, target_max: int = 2400) -> np.ndarray:
    """Smooth watertight vertex-clustering decimation (pure NumPy, ~8ms)."""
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


def _compute_smooth_vertex_normals(t: np.ndarray) -> np.ndarray:
    """Compute area-weighted smooth per-vertex normals for silky machined-metal shading."""
    v0, v1, v2 = t[:, 0], t[:, 1], t[:, 2]
    face_n = np.cross(v1 - v0, v2 - v0)  # length = 2 * area
    pts = t.reshape(-1, 3)
    fn_rep = np.repeat(face_n, 3, axis=0)
    # Weld vertices within 0.05 mm to share smooth normals across curved blade surfaces
    q = np.ascontiguousarray(np.round(pts * 20.0).astype(np.int32))
    dt = np.dtype((np.void, q.dtype.itemsize * 3))
    _, inv = np.unique(q.view(dt), return_inverse=True)
    inv = inv.ravel()
    n_u = int(inv.max()) + 1
    acc = np.column_stack([
        np.bincount(inv, weights=fn_rep[:, 0], minlength=n_u),
        np.bincount(inv, weights=fn_rep[:, 1], minlength=n_u),
        np.bincount(inv, weights=fn_rep[:, 2], minlength=n_u),
    ]).astype(np.float32)
    norm_u = acc / np.maximum(np.linalg.norm(acc, axis=1, keepdims=True), 1e-6)
    return np.ascontiguousarray(norm_u[inv], dtype=np.float32)


def _compute_blade_ids(centers: np.ndarray, n_blades: int = 3, tris: np.ndarray | None = None) -> np.ndarray:
    """
    Assign physical blade index 0..n_blades-1 (and -1 for hub region) using 3D topological
    connected components on the outer blade mesh (r >= r_core), then nearest-blade assignment
    for the root fillet band (r_hub <= r < r_core).
    Handles arbitrary blade skew, rake, helical wrap, and angular phase without ever splitting a blade!
    """
    n = len(centers)
    if n == 0:
        return np.empty(0, dtype=np.int32)

    r = np.hypot(centers[:, 0], centers[:, 1])
    r_max = float(np.max(r)) if n else 80.0
    r_hub = max(15.2, r_max * 0.195)
    r_core = max(r_hub + 3.2, r_max * 0.255)
    blade_ids = np.full(n, -1, dtype=np.int32)

    core_idx = np.flatnonzero(r >= r_core)
    if tris is not None and len(tris) == n and len(core_idx) >= n_blades:
        core_tris = tris[core_idx]
        pts = core_tris.reshape(-1, 3)
        cell = max(0.35, r_max * 0.008)
        q = np.ascontiguousarray(np.round(pts / cell).astype(np.int32))
        dt = np.dtype((np.void, q.dtype.itemsize * 3))
        _, inv = np.unique(q.view(dt), return_inverse=True)
        tri_v = inv.reshape(-1, 3)
        n_v = int(inv.max()) + 1

        parent = list(range(n_v))

        def _find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for a, b, c in tri_v.tolist():
            ra, rb = _find(a), _find(b)
            if ra != rb:
                parent[rb] = ra
                ra = _find(a)
            rc = _find(c)
            if ra != rc:
                parent[rc] = ra

        roots = np.fromiter((_find(int(v)) for v in tri_v[:, 0]), dtype=np.int32, count=len(tri_v))
        uniq_r, counts = np.unique(roots, return_counts=True)
        min_blade_tris = max(4, len(core_idx) // (n_blades * 12))
        valid_mask = counts >= min_blade_tris
        if int(np.sum(valid_mask)) >= n_blades:
            cand_r = uniq_r[valid_mask]
            cand_c = counts[valid_mask]
            top_roots = cand_r[np.argsort(-cand_c)[:n_blades]]
            root_angles: list[tuple[float, int]] = []
            for ur in top_roots:
                m = (roots == ur)
                cx = float(np.mean(centers[core_idx[m], 0]))
                cy = float(np.mean(centers[core_idx[m], 1]))
                ang = (math.atan2(cy, cx) + 2.0 * math.pi) % (2.0 * math.pi)
                root_angles.append((ang, int(ur)))
            root_angles.sort(key=lambda item: item[0])
            for bid, (_, ur) in enumerate(root_angles):
                blade_ids[core_idx[roots == ur]] = bid

            # Assign root fillet strip (r_hub <= r < r_core) and any tiny detached core fragments
            # to their nearest labeled blade surface point in 3D space.
            unassigned = np.flatnonzero((r >= r_hub) & (blade_ids < 0))
            labeled_core = core_idx[blade_ids[core_idx] >= 0]
            if len(unassigned) > 0 and len(labeled_core) > 0:
                near_core = labeled_core[r[labeled_core] < r_core * 1.55]
                if len(near_core) < 30:
                    near_core = labeled_core
                step = max(1, len(near_core) // 600)
                ref_pts = centers[near_core[::step]]
                ref_bids = blade_ids[near_core[::step]]
                u_pts = centers[unassigned]
                for s in range(0, len(unassigned), 1024):
                    e = min(len(unassigned), s + 1024)
                    d2 = np.sum((u_pts[s:e, None, :] - ref_pts[None, :, :]) ** 2, axis=2)
                    blade_ids[unassigned[s:e]] = ref_bids[np.argmin(d2, axis=1)]
            return blade_ids

    # Fallback: angular-valley aligned sector split (for degenerate/synthetic meshes)
    ang = (np.arctan2(centers[:, 1], centers[:, 0]) + 2.0 * np.pi) % (2.0 * np.pi)
    outer = r >= r_hub
    offset = 0.0
    if np.any(outer):
        nbins = 180
        hist, _ = np.histogram(ang[outer], bins=nbins, range=(0.0, 2.0 * np.pi))
        step_b = nbins // max(1, n_blades)
        folded = sum(hist[k * step_b:(k + 1) * step_b] for k in range(max(1, n_blades)))
        min_bin = int(np.argmin(folded))
        offset = (min_bin + 0.5) * (2.0 * np.pi / nbins)
    sector = np.floor(((ang - offset) % (2.0 * np.pi)) / (2.0 * np.pi / max(1, n_blades))).astype(np.int32)
    sector[r < r_hub] = -1
    return sector


class _PropHudOverlay(QWidget):
    """
    Lightweight transparent 2D HUD overlay sitting ABOVE the 3D canvas.
    WA_TransparentForMouseEvents=True ensures ZERO mouse interception AND ZERO OpenGL state pollution!
    """

    def __init__(self, canvas_getter, parent=None):
        super().__init__(parent)
        self._canvas_getter = canvas_getter
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)

    def paintEvent(self, event):
        c = self._canvas_getter()
        if c is None:
            return
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()

        if c._tris is None or len(c._tris) == 0:
            p.setPen(QColor(pal.text_muted))
            p.setFont(make_tabular_font(12, QFont.Medium))
            p.drawText(self.rect(), Qt.AlignCenter, c._hint_text)
            p.end()
            return

        # Top-left model badge pill
        if c._prop_label:
            f_title = make_tabular_font(11, QFont.DemiBold)
            p.setFont(f_title)
            tw = p.fontMetrics().horizontalAdvance(c._prop_label) + 26
            badge = QRectF(14, 14, tw, 30)
            p.setPen(QPen(parse_color(pal.border_card), 1.0))
            p.setBrush(parse_color(pal.bg_toast))
            p.drawRoundedRect(badge, 15, 15)
            p.setPen(QColor(pal.text_primary))
            p.drawText(badge, Qt.AlignCenter, c._prop_label)

        # Top-right hover blade badge
        if c._hovered_blade >= 0:
            pill = QRectF(w - 114, 14, 100, 28)
            p.setPen(QPen(QColor(pal.accent), 1.2))
            p.setBrush(parse_color(pal.bg_toast))
            p.drawRoundedRect(pill, 14, 14)
            p.setPen(QColor(pal.accent))
            p.setFont(make_tabular_font(9, QFont.DemiBold))
            p.drawText(pill, Qt.AlignCenter, f"Pala {c._hovered_blade + 1} / 3")

        # Bottom controls hint
        p.setPen(QColor(pal.text_muted))
        p.setFont(make_tabular_font(9, QFont.Normal))
        wl_note = f"  •  Acqua Y = {c._waterline_mm:+.0f} mm" if c._show_waterline else ""
        p.drawText(
            16, h - 14,
            f"SX: Ruota  •  DX/Centrale: Pan  •  Rotella: Zoom  •  Doppio clic: Centra{wl_note}",
        )

        # Minimal RGB axis triad in bottom-right
        rot = c._rot_matrix()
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
        p.end()


class _CameraMixin:
    """Shared 60fps Orbit/Pan/Cursor-Zoom/Touchpad/Inertia camera controller for GL & Software canvases."""

    def _init_camera_state(self):
        self._tris: np.ndarray | None = None
        self._centers: np.ndarray | None = None
        self._normals: np.ndarray | None = None
        self._blade_ids: np.ndarray | None = None
        self._scale_r = 85.0
        self._waterline_mm = 0.0
        self._show_waterline = True
        self._prop_label = ""
        self._hint_text = "Trascina qui un file .stp / .step / .stl\noppure scegli un'elica dalla barra in basso"

        self._yaw_deg = 36.0
        self._pitch_deg = 22.0
        self._zoom = 1.0
        self._pan_x_mm = 0.0
        self._pan_y_mm = 0.0

        self._vel_yaw = 0.0
        self._vel_pitch = 0.0
        self._last_pos: QPointF | None = None
        self._drag_mode: str | None = None  # "orbit" | "pan"
        self._hovered_blade = -1
        self._intro_spin_ticks = 0
        self._hud_update_cb = None
        self._light_mx = 0.0  # mouse-reactive ambient light shift (-1..+1)
        self._light_my = 0.0

        self._inertia_timer = QTimer(self)
        self._inertia_timer.setInterval(16)
        self._inertia_timer.timeout.connect(self._tick_motion)

        self._reset_anim = QVariantAnimation(self)
        self._reset_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._reset_anim.valueChanged.connect(self._on_reset_tick)
        self._reset_start = (36.0, 22.0, 1.0, 0.0, 0.0)

        self._fade_alpha = 1.0
        self._fade_anim = QVariantAnimation(self)
        self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._fade_anim.valueChanged.connect(self._on_fade_tick)

        get_theme_manager().theme_changed.connect(self._on_theme_redraw)

    def _on_theme_redraw(self, _p=None):
        self._request_redraw()

    def _request_redraw(self):
        self.update()
        if self._hud_update_cb:
            self._hud_update_cb()

    def _on_fade_tick(self, v):
        self._fade_alpha = float(v)
        self._request_redraw()

    def camera_state(self) -> dict:
        return {
            "yaw": round(float(self._yaw_deg), 3),
            "pitch": round(float(self._pitch_deg), 3),
            "zoom": round(float(self._zoom), 4),
            "pan_x": round(float(self._pan_x_mm), 3),
            "pan_y": round(float(self._pan_y_mm), 3),
        }

    def set_hint_text(self, text: str):
        self._hint_text = text
        self._request_redraw()

    def reset_view(self, animated: bool = True):
        self._vel_yaw = 0.0
        self._vel_pitch = 0.0
        self._intro_spin_ticks = 0
        dur = get_theme_manager().duration(360) if animated else 0
        if dur <= 0:
            self._yaw_deg, self._pitch_deg, self._zoom = 36.0, 22.0, 1.0
            self._pan_x_mm, self._pan_y_mm = 0.0, 0.0
            self._request_redraw()
            return
        self._reset_start = (self._yaw_deg, self._pitch_deg, self._zoom, self._pan_x_mm, self._pan_y_mm)
        self._reset_anim.stop()
        self._reset_anim.setDuration(dur)
        self._reset_anim.setStartValue(0.0)
        self._reset_anim.setEndValue(1.0)
        self._reset_anim.start()

    def _on_reset_tick(self, v):
        t = float(v)
        sy, sp, sz, spx, spy = self._reset_start
        dy = ((36.0 - sy + 180.0) % 360.0) - 180.0
        self._yaw_deg = (sy + dy * t) % 360.0
        self._pitch_deg = sp + (22.0 - sp) * t
        self._zoom = sz + (1.0 - sz) * t
        self._pan_x_mm = spx * (1.0 - t)
        self._pan_y_mm = spy * (1.0 - t)
        self._request_redraw()

    def _start_intro_motion(self):
        tm = get_theme_manager()
        if tm.duration(100) > 0:
            self._intro_spin_ticks = 72
            if not self._inertia_timer.isActive():
                self._inertia_timer.start()
            self._fade_anim.stop()
            self._fade_anim.setDuration(tm.duration(280))
            self._fade_anim.setStartValue(0.25)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.start()
        else:
            self._fade_alpha = 1.0

    def _tick_motion(self):
        moved = False
        if self._drag_mode is None:
            if self._intro_spin_ticks > 0:
                self._yaw_deg = (self._yaw_deg + 0.36) % 360.0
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
            self._request_redraw()

    def _rot_matrix(self) -> np.ndarray:
        cy = math.cos(math.radians(self._yaw_deg))
        sy = math.sin(math.radians(self._yaw_deg))
        cp = math.cos(math.radians(self._pitch_deg))
        sp = math.sin(math.radians(self._pitch_deg))
        ry = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]], dtype=np.float32)
        rx = np.array([[1.0, 0.0, 0.0], [0.0, cp, -sp], [0.0, sp, cp]], dtype=np.float32)
        return rx @ ry

    def _mm_per_pixel(self) -> float:
        w, h = max(1, self.width()), max(1, self.height())
        span = (self._scale_r * 1.28) / max(0.25, self._zoom)
        return (2.0 * span) / float(min(w, h))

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
            event.accept()

    def mousePressEvent(self, event):
        self.setFocus(Qt.MouseFocusReason)
        self._reset_anim.stop()
        self._intro_spin_ticks = 0
        self._vel_yaw = 0.0
        self._vel_pitch = 0.0
        self._last_pos = event.position()
        if event.button() == Qt.LeftButton:
            self._drag_mode = "orbit"
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
        elif event.button() in (Qt.RightButton, Qt.MiddleButton):
            self._drag_mode = "pan"
            self.setCursor(Qt.SizeAllCursor)
            event.accept()
        else:
            event.ignore()

    def mouseMoveEvent(self, event):
        if self._drag_mode == "orbit" and self._last_pos is not None:
            dx = float(event.position().x() - self._last_pos.x())
            dy = float(event.position().y() - self._last_pos.y())
            self._vel_yaw = dx * 0.52
            self._vel_pitch = dy * 0.52
            self._yaw_deg = (self._yaw_deg + self._vel_yaw) % 360.0
            self._pitch_deg = max(-88.0, min(88.0, self._pitch_deg + self._vel_pitch))
            self._last_pos = event.position()
            self._request_redraw()
            event.accept()
            return

        if self._drag_mode == "pan" and self._last_pos is not None:
            dx = float(event.position().x() - self._last_pos.x())
            dy = float(event.position().y() - self._last_pos.y())
            mpp = self._mm_per_pixel()
            lim = self._scale_r * 1.8
            self._pan_x_mm = max(-lim, min(lim, self._pan_x_mm + dx * mpp))
            self._pan_y_mm = max(-lim, min(lim, self._pan_y_mm - dy * mpp))
            self._last_pos = event.position()
            self._request_redraw()
            event.accept()
            return

        if self._centers is not None and self._drag_mode is None:
            w, h = max(1, self.width()), max(1, self.height())
            if not get_theme_manager().reduce_motion and get_theme_manager().effective_quality != "low":
                self._light_mx = max(-1.0, min(1.0, (float(event.position().x()) / w - 0.5) * 2.0))
                self._light_my = max(-1.0, min(1.0, (float(event.position().y()) / h - 0.5) * 2.0))
            mpp = self._mm_per_pixel()
            cx = w * 0.5 + self._pan_x_mm / mpp
            cy = h * 0.5 - self._pan_y_mm / mpp
            scale = 1.0 / mpp
            rot = self._rot_matrix()
            step = max(1, len(self._centers) // 1800)
            c_rot = self._centers[::step] @ rot.T
            b_ids = self._blade_ids[::step]
            px = cx + c_rot[:, 0] * scale
            py = cy - c_rot[:, 1] * scale
            d2 = (px - float(event.position().x())) ** 2 + (py - float(event.position().y())) ** 2
            hit_mask = d2 < 480.0
            if np.any(hit_mask):
                hit_indices = np.flatnonzero(hit_mask)
                front_i = hit_indices[int(np.argmax(c_rot[hit_indices, 2]))]
                new_b = int(b_ids[front_i])
            else:
                new_b = -1
            if new_b != self._hovered_blade:
                self._hovered_blade = new_b
                if hasattr(self, "_dirty_colors"):
                    self._dirty_colors = True
                self._request_redraw()

    def mouseReleaseEvent(self, event):
        was_orbit = (self._drag_mode == "orbit")
        self._last_pos = None
        self._drag_mode = None
        self.setCursor(Qt.OpenHandCursor)
        if was_orbit and get_theme_manager().duration(100) > 0:
            if abs(self._vel_yaw) > 0.15 or abs(self._vel_pitch) > 0.15:
                if not self._inertia_timer.isActive():
                    self._inertia_timer.start()
        self._request_redraw()
        event.accept()

    def leaveEvent(self, event):
        if self._hovered_blade != -1:
            self._hovered_blade = -1
            if hasattr(self, "_dirty_colors"):
                self._dirty_colors = True
            self._request_redraw()
        QWidget.leaveEvent(self, event)

    def _apply_zoom_at(self, factor: float, pos: QPointF):
        old_zoom = self._zoom
        new_zoom = max(0.38, min(4.2, old_zoom * factor))
        if abs(new_zoom - old_zoom) < 1e-6:
            return
        # Zoom smoothly toward cursor position so point under mouse stays anchored!
        w, h = max(1, self.width()), max(1, self.height())
        dx_px = float(pos.x()) - w * 0.5
        dy_px = -(float(pos.y()) - h * 0.5)
        mpp_old = (2.0 * (self._scale_r * 1.28) / old_zoom) / float(min(w, h))
        mpp_new = (2.0 * (self._scale_r * 1.28) / new_zoom) / float(min(w, h))
        wx_before = dx_px * mpp_old - self._pan_x_mm
        wy_before = dy_px * mpp_old - self._pan_y_mm
        self._zoom = new_zoom
        lim = self._scale_r * 1.8
        self._pan_x_mm = max(-lim, min(lim, dx_px * mpp_new - wx_before))
        self._pan_y_mm = max(-lim, min(lim, dy_px * mpp_new - wy_before))
        self._request_redraw()

    def wheelEvent(self, event):
        self._reset_anim.stop()
        self._intro_spin_ticks = 0
        pd = event.pixelDelta()
        ad = event.angleDelta()
        if not pd.isNull() and abs(pd.y()) > 0:
            factor = 1.0 + max(-0.25, min(0.25, pd.y() * 0.004))
        else:
            dy = ad.y() if ad.y() != 0 else ad.x()
            if dy == 0:
                event.accept()
                return
            factor = 1.12 ** (dy / 120.0)
        self._apply_zoom_at(factor, event.position())
        event.accept()

    def event(self, ev):
        if ev.type() == QEvent.NativeGesture:
            gt = ev.gestureType()
            if gt == Qt.ZoomNativeGesture:
                self._apply_zoom_at(1.0 + float(ev.value()), ev.position())
                ev.accept()
                return True
            if gt == Qt.RotateNativeGesture:
                self._yaw_deg = (self._yaw_deg + float(ev.value())) % 360.0
                self._request_redraw()
                ev.accept()
                return True
            if gt == Qt.PanNativeGesture:
                d = ev.delta()
                mpp = self._mm_per_pixel()
                lim = self._scale_r * 1.8
                self._pan_x_mm = max(-lim, min(lim, self._pan_x_mm + d.x() * mpp))
                self._pan_y_mm = max(-lim, min(lim, self._pan_y_mm - d.y() * mpp))
                self._request_redraw()
                ev.accept()
                return True
        return QWidget.event(self, ev)


class _SoftwarePropCanvas(_CameraMixin, QWidget):
    """Smooth 60fps shaded mesh renderer with state-keyed premultiplied QImage cache (fallback / headless)."""

    file_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.OpenHandCursor)
        self._mesh_gen = 0
        self._cached_img: QImage | None = None
        self._cached_key: tuple | None = None
        self._init_camera_state()

    def set_waterline(self, wl_mm: float, show: bool = True):
        self._waterline_mm = float(wl_mm)
        self._show_waterline = bool(show)
        self._cached_key = None
        self._request_redraw()

    def set_mesh(self, tris_mm: np.ndarray | None, label: str = ""):
        self._prop_label = label
        self._hovered_blade = -1
        self._mesh_gen += 1
        self._cached_key = None
        if tris_mm is None or len(tris_mm) == 0:
            self._tris = None
            self._centers = None
            self._normals = None
            self._blade_ids = None
            self._request_redraw()
            return

        t = _cluster_decimate_tris(tris_mm, target_max=2200)
        self._tris = t
        self._centers = t.mean(axis=1)
        v0, v1, v2 = t[:, 0], t[:, 1], t[:, 2]
        nrm = np.cross(v1 - v0, v2 - v0)
        nl = np.linalg.norm(nrm, axis=1, keepdims=True)
        self._normals = nrm / np.maximum(nl, 1e-6)
        self._blade_ids = _compute_blade_ids(self._centers, 3, tris=t)
        self._scale_r = max(45.0, float(np.max(np.linalg.norm(t.reshape((-1, 3)), axis=1))))
        self._start_intro_motion()
        self._request_redraw()

    def _render_software_image(self, w: int, h: int, dpr: float) -> QImage:
        pal = get_theme_manager().palette
        img = QImage(
            max(1, int(round(w * dpr))),
            max(1, int(round(h * dpr))),
            QImage.Format_ARGB32_Premultiplied,
        )
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.transparent)

        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing, True)

        rot = self._rot_matrix()
        mpp = self._mm_per_pixel()
        scale = 1.0 / mpp
        cx = w * 0.5 + self._pan_x_mm * scale
        cy = h * 0.5 - self._pan_y_mm * scale

        tris_d = self._tris
        nrm_d = self._normals
        ctr_d = self._centers
        bid_d = self._blade_ids

        verts_rot = tris_d @ rot.T
        nrm_rot = nrm_d @ rot.T

        light1 = np.array([0.42 + 0.22 * self._light_mx, 0.62 - 0.18 * self._light_my, 0.66], dtype=np.float32)
        light1 /= np.linalg.norm(light1)
        light2 = np.array([-0.60, -0.35, 0.72], dtype=np.float32)
        light2 /= np.linalg.norm(light2)

        ndotl1 = np.abs(nrm_rot @ light1)
        ndotl2 = np.maximum(0.0, np.abs(nrm_rot @ light2))
        spec = np.power(np.maximum(0.0, np.abs(nrm_rot[:, 2])), 14.0)
        lum = np.clip(0.24 + 0.56 * ndotl1 + 0.20 * ndotl2 + 0.28 * spec, 0.18, 1.0)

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
            wc = parse_color(pal.cyan)
            p.setPen(QPen(QColor(wc.red(), wc.green(), wc.blue(), 155), 1.3))
            p.setBrush(QBrush(QColor(wc.red(), wc.green(), wc.blue(), 38)))
            p.drawPolygon(poly_wl)

        p.setPen(Qt.NoPen)
        wl_y = self._waterline_mm
        hb = self._hovered_blade
        acc_c = parse_color(pal.accent)
        wat_c = parse_color(pal.cyan)
        for i in range(len(order)):
            ll = float(lum_ord[i])
            if hb >= 0 and int(b_ord[i]) == hb:
                r_c = int(acc_c.red() * (0.55 + 0.55 * ll))
                g_c = int(acc_c.green() * (0.55 + 0.55 * ll))
                b_c = int(acc_c.blue() * (0.55 + 0.55 * ll))
            elif self._show_waterline and y_ord[i] <= wl_y:
                r_c = int(42 + wat_c.red() * 0.72 * ll + 36 * ll)
                g_c = int(52 + wat_c.green() * 0.72 * ll + 44 * ll)
                b_c = int(58 + wat_c.blue() * 0.72 * ll + 48 * ll)
            else:
                r_c, g_c, b_c = int(112 + 124 * ll), int(116 + 122 * ll), int(120 + 120 * ll)
            p.setBrush(QColor(min(255, r_c), min(255, g_c), min(255, b_c)))
            p.drawPolygon([
                QPointF(float(sx[i, 0]), float(sy[i, 0])),
                QPointF(float(sx[i, 1]), float(sy[i, 1])),
                QPointF(float(sx[i, 2]), float(sy[i, 2])),
            ])
        p.end()
        return img

    def paintEvent(self, event):
        if self._tris is None or len(self._tris) == 0:
            return
        w, h = max(1, self.width()), max(1, self.height())
        dpr = max(1.0, float(self.devicePixelRatioF()))
        pal = get_theme_manager().palette
        state_key = (
            w,
            h,
            round(dpr, 2),
            self._mesh_gen,
            round(self._yaw_deg, 2),
            round(self._pitch_deg, 2),
            round(self._zoom, 4),
            round(self._pan_x_mm, 2),
            round(self._pan_y_mm, 2),
            round(self._waterline_mm, 2),
            self._show_waterline,
            self._hovered_blade,
            round(self._light_mx, 2),
            round(self._light_my, 2),
            pal.theme_id,
            pal.name,
        )
        if self._cached_img is None or self._cached_key != state_key:
            self._cached_img = self._render_software_image(w, h, dpr)
            self._cached_key = state_key
        p = QPainter(self)
        p.setOpacity(self._fade_alpha)
        p.drawImage(0, 0, self._cached_img)
        p.end()


if _HAS_GL and QOpenGLContext is not None and QOpenGLFramebufferObject is not None:
    class _OpenGLPropCanvas(_CameraMixin, QWidget):
        """
        Hardware-accelerated GPU OpenGL Offscreen-FBO 3D propeller viewport.
        Why FBO -> Premultiplied QImage instead of direct QOpenGLWidget:
          - QOpenGLWidget draws before regular
            QWidgets in a WA_TranslucentBackground window, either hiding FrostedGlassCard underneath
            or breaking HUD/popover Z-stacking with WA_AlwaysStackOnTop.
          - Rendering into a 4x MSAA QOpenGLFramebufferObject cleared to `glClearColor(0, 0, 0, 0)`
            and blitting the resolved premultiplied QImage via QPainter preserves 100% GPU speed
            (>60 fps, cached when idle), pure alpha=0 transparency over the real desktop, and zero DWM artifacts!
        """

        file_dropped = Signal(str)

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setAutoFillBackground(False)
            self.setAcceptDrops(True)
            self.setMouseTracking(True)
            self.setFocusPolicy(Qt.StrongFocus)
            self.setCursor(Qt.OpenHandCursor)

            self._gl_ctx: QOpenGLContext | None = None
            self._gl_surf: QOffscreenSurface | None = None
            self._gl_failed = False
            self._msaa_fbo: QOpenGLFramebufferObject | None = None
            self._resolve_fbo: QOpenGLFramebufferObject | None = None
            self._fbo_size: tuple[int, int] = (0, 0)

            self._cached_img: QImage | None = None
            self._cached_key: tuple | None = None
            self._mesh_gen = 0

            self._v_flat: np.ndarray | None = None
            self._n_flat: np.ndarray | None = None
            self._c_flat: np.ndarray | None = None
            self._dirty_colors = True
            self._sw_fallback: _SoftwarePropCanvas | None = None
            self._init_camera_state()
            self.destroyed.connect(lambda _obj=None: self.cleanup_gl())

        def _release_fbos(self):
            self._msaa_fbo = None
            self._resolve_fbo = None
            self._fbo_size = (0, 0)

        def cleanup_gl(self):
            try:
                if self._gl_ctx is not None and self._gl_surf is not None and self._gl_surf.isValid():
                    if self._gl_ctx.makeCurrent(self._gl_surf):
                        self._release_fbos()
                        self._gl_ctx.doneCurrent()
                else:
                    self._release_fbos()
                if self._gl_surf is not None:
                    self._gl_surf.destroy()
                    self._gl_surf = None
                self._gl_ctx = None
            except Exception:
                pass

        def _ensure_gl_context(self) -> bool:
            if self._gl_failed:
                return False
            if self._gl_ctx is not None and self._gl_surf is not None:
                return True
            try:
                fmt = QSurfaceFormat()
                fmt.setAlphaBufferSize(8)
                fmt.setDepthBufferSize(24)
                fmt.setProfile(QSurfaceFormat.CompatibilityProfile)

                ctx = QOpenGLContext()
                ctx.setFormat(fmt)
                if not ctx.create():
                    self._gl_failed = True
                    return False

                surf = QOffscreenSurface()
                surf.setFormat(ctx.format())
                surf.create()
                if not surf.isValid() or not ctx.makeCurrent(surf):
                    self._gl_failed = True
                    return False
                ctx.doneCurrent()
                self._gl_ctx = ctx
                self._gl_surf = surf
                return True
            except Exception:
                self._gl_failed = True
                return False

        def set_waterline(self, wl_mm: float, show: bool = True):
            self._waterline_mm = float(wl_mm)
            self._show_waterline = bool(show)
            self._dirty_colors = True
            self._cached_key = None
            self._request_redraw()

        def set_mesh(self, tris_mm: np.ndarray | None, label: str = ""):
            self._prop_label = label
            self._hovered_blade = -1
            self._mesh_gen += 1
            self._cached_key = None
            if tris_mm is None or len(tris_mm) == 0:
                self._tris = None
                self._centers = None
                self._normals = None
                self._blade_ids = None
                self._v_flat = None
                self._n_flat = None
                self._c_flat = None
                self._request_redraw()
                return

            t = np.asarray(tris_mm, dtype=np.float32)
            if len(t) > 220000:
                t = _cluster_decimate_tris(t, target_max=120000)
            self._tris = t
            self._centers = t.mean(axis=1)
            self._blade_ids = _compute_blade_ids(self._centers, 3, tris=t)
            self._scale_r = max(45.0, float(np.max(np.linalg.norm(t.reshape((-1, 3)), axis=1))))

            self._v_flat = np.ascontiguousarray(t.reshape(-1, 3), dtype=np.float32)
            self._n_flat = _compute_smooth_vertex_normals(t)
            self._dirty_colors = True
            self._start_intro_motion()
            self._request_redraw()

        def _rebuild_vertex_colors(self):
            if self._centers is None or self._blade_ids is None:
                return
            pal = get_theme_manager().palette
            acc = parse_color(pal.accent)
            wat = parse_color(pal.cyan)
            n = len(self._centers)
            cols = np.empty((n, 3), dtype=np.float32)
            cols[:] = (0.79, 0.81, 0.83)
            if self._show_waterline:
                sub = self._centers[:, 1] <= self._waterline_mm
                cols[sub] = (0.28 + 0.35 * wat.redF(), 0.36 + 0.38 * wat.greenF(), 0.40 + 0.40 * wat.blueF())
            if self._hovered_blade >= 0:
                hb = (self._blade_ids == self._hovered_blade)
                cols[hb] = (min(1.0, acc.redF() * 1.15), min(1.0, acc.greenF() * 1.15), min(1.0, acc.blueF() * 1.15))
            self._c_flat = np.ascontiguousarray(np.repeat(cols, 3, axis=0), dtype=np.float32)
            self._dirty_colors = False

        def _apply_gl_lighting_state(self):
            gl.glDisable(gl.GL_CULL_FACE)
            gl.glDisable(gl.GL_SCISSOR_TEST)
            gl.glDisable(gl.GL_TEXTURE_2D)
            gl.glEnable(gl.GL_DEPTH_TEST)
            gl.glDepthMask(True)
            gl.glEnable(gl.GL_MULTISAMPLE)
            gl.glEnable(gl.GL_NORMALIZE)
            gl.glEnable(gl.GL_LIGHTING)
            gl.glEnable(gl.GL_LIGHT0)
            gl.glEnable(gl.GL_LIGHT1)
            gl.glEnable(gl.GL_COLOR_MATERIAL)
            gl.glLightModeli(gl.GL_LIGHT_MODEL_TWO_SIDE, gl.GL_TRUE)
            gl.glShadeModel(gl.GL_SMOOTH)

            gl.glLightfv(gl.GL_LIGHT0, gl.GL_AMBIENT, [0.30, 0.32, 0.36, 1.0])
            gl.glLightfv(gl.GL_LIGHT0, gl.GL_DIFFUSE, [0.88, 0.90, 0.94, 1.0])
            gl.glLightfv(gl.GL_LIGHT0, gl.GL_SPECULAR, [0.95, 0.97, 1.0, 1.0])

            gl.glLightfv(gl.GL_LIGHT1, gl.GL_DIFFUSE, [0.34, 0.44, 0.58, 1.0])
            gl.glLightfv(gl.GL_LIGHT1, gl.GL_SPECULAR, [0.40, 0.52, 0.68, 1.0])

            gl.glMaterialfv(gl.GL_FRONT_AND_BACK, gl.GL_SPECULAR, [0.58, 0.62, 0.68, 1.0])
            gl.glMaterialf(gl.GL_FRONT_AND_BACK, gl.GL_SHININESS, 52.0)

        def _render_fbo_image(self, w_px: int, h_px: int) -> QImage | None:
            if not self._ensure_gl_context():
                return None
            assert self._gl_ctx is not None and self._gl_surf is not None
            if not self._gl_ctx.makeCurrent(self._gl_surf):
                return None
            try:
                if self._msaa_fbo is None or self._resolve_fbo is None or self._fbo_size != (w_px, h_px):
                    self._release_fbos()
                    msaa_fmt = QOpenGLFramebufferObjectFormat()
                    msaa_fmt.setSamples(4)
                    msaa_fmt.setAttachment(QOpenGLFramebufferObject.CombinedDepthStencil)
                    self._msaa_fbo = QOpenGLFramebufferObject(w_px, h_px, msaa_fmt)

                    res_fmt = QOpenGLFramebufferObjectFormat()
                    res_fmt.setSamples(0)
                    self._resolve_fbo = QOpenGLFramebufferObject(w_px, h_px, res_fmt)
                    self._fbo_size = (w_px, h_px)
                    if not self._msaa_fbo.isValid() or not self._resolve_fbo.isValid():
                        self._release_fbos()
                        self._gl_failed = True
                        return None

                self._msaa_fbo.bind()
                self._apply_gl_lighting_state()
                gl.glClearColor(0.0, 0.0, 0.0, 0.0)
                gl.glClear(gl.GL_COLOR_BUFFER_BIT | gl.GL_DEPTH_BUFFER_BIT)
                gl.glViewport(0, 0, w_px, h_px)

                if self._dirty_colors or self._c_flat is None:
                    self._rebuild_vertex_colors()

                aspect = w_px / float(max(1, h_px))
                span = (self._scale_r * 1.28) / max(0.25, self._zoom)

                gl.glMatrixMode(gl.GL_PROJECTION)
                gl.glLoadIdentity()
                if aspect >= 1.0:
                    gl.glOrtho(-span * aspect, span * aspect, -span, span, -span * 12.0, span * 12.0)
                else:
                    gl.glOrtho(-span, span, -span / aspect, span / aspect, -span * 12.0, span * 12.0)

                gl.glMatrixMode(gl.GL_MODELVIEW)
                gl.glLoadIdentity()
                lx = 0.45 + 0.35 * self._light_mx
                ly = 0.72 - 0.25 * self._light_my
                gl.glLightfv(gl.GL_LIGHT0, gl.GL_POSITION, [lx, ly, 0.82, 0.0])
                gl.glLightfv(gl.GL_LIGHT1, gl.GL_POSITION, [-0.65 - 0.20 * self._light_mx, -0.35, 0.65, 0.0])

                gl.glTranslatef(self._pan_x_mm, self._pan_y_mm, 0.0)
                gl.glRotatef(self._pitch_deg, 1.0, 0.0, 0.0)
                gl.glRotatef(self._yaw_deg, 0.0, 1.0, 0.0)

                if self._v_flat is not None and len(self._v_flat) > 0:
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

                if self._show_waterline:
                    pal = get_theme_manager().palette
                    wc = parse_color(pal.cyan)
                    gl.glDisable(gl.GL_LIGHTING)
                    gl.glEnable(gl.GL_BLEND)
                    gl.glBlendFunc(gl.GL_ONE, gl.GL_ONE_MINUS_SRC_ALPHA)
                    gl.glDepthMask(False)
                    rb = self._scale_r * 1.18
                    wl = self._waterline_mm
                    wa = 0.20
                    gl.glColor4f(wc.redF() * wa, wc.greenF() * wa, wc.blueF() * wa, wa)
                    gl.glBegin(gl.GL_QUADS)
                    gl.glVertex3f(-rb, wl, -rb)
                    gl.glVertex3f(rb, wl, -rb)
                    gl.glVertex3f(rb, wl, rb)
                    gl.glVertex3f(-rb, wl, rb)
                    gl.glEnd()
                    la = 0.65
                    gl.glColor4f(wc.redF() * la, wc.greenF() * la, wc.blueF() * la, la)
                    gl.glLineWidth(1.5)
                    gl.glBegin(gl.GL_LINE_LOOP)
                    gl.glVertex3f(-rb, wl, -rb)
                    gl.glVertex3f(rb, wl, -rb)
                    gl.glVertex3f(rb, wl, rb)
                    gl.glVertex3f(-rb, wl, rb)
                    gl.glEnd()
                    gl.glDepthMask(True)
                    gl.glDisable(gl.GL_BLEND)

                self._msaa_fbo.release()
                QOpenGLFramebufferObject.blitFramebuffer(self._resolve_fbo, self._msaa_fbo)
                return self._resolve_fbo.toImage()
            except Exception:
                self._gl_failed = True
                return None
            finally:
                self._gl_ctx.doneCurrent()

        def paintEvent(self, event):
            if self._v_flat is None or len(self._v_flat) == 0:
                return
            dpr = max(1.0, float(self.devicePixelRatioF()))
            w_px = max(16, int(round(self.width() * dpr)))
            h_px = max(16, int(round(self.height() * dpr)))
            pal = get_theme_manager().palette
            state_key = (
                w_px,
                h_px,
                self._mesh_gen,
                round(self._yaw_deg, 2),
                round(self._pitch_deg, 2),
                round(self._zoom, 4),
                round(self._pan_x_mm, 2),
                round(self._pan_y_mm, 2),
                round(self._waterline_mm, 2),
                self._show_waterline,
                self._hovered_blade,
                round(self._light_mx, 2),
                round(self._light_my, 2),
                pal.theme_id,
                pal.name,
            )
            if self._cached_img is None or self._cached_key != state_key:
                img = self._render_fbo_image(w_px, h_px)
                if img is not None:
                    img.setDevicePixelRatio(dpr)
                    self._cached_img = img
                    self._cached_key = state_key

            if self._cached_img is not None:
                p = QPainter(self)
                p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                p.setOpacity(self._fade_alpha)
                p.drawImage(0, 0, self._cached_img)
                p.end()
                return

            if self._sw_fallback is None:
                self._sw_fallback = _SoftwarePropCanvas()
            sw = self._sw_fallback
            if sw._tris is None and self._tris is not None:
                sw.set_mesh(self._tris, self._prop_label)
            sw._yaw_deg, sw._pitch_deg, sw._zoom = self._yaw_deg, self._pitch_deg, self._zoom
            sw._pan_x_mm, sw._pan_y_mm = self._pan_x_mm, self._pan_y_mm
            sw._waterline_mm, sw._show_waterline = self._waterline_mm, self._show_waterline
            sw._hovered_blade = self._hovered_blade
            sw._light_mx, sw._light_my = self._light_mx, self._light_my
            sw.resize(self.size())
            sw_img = sw._render_software_image(max(1, self.width()), max(1, self.height()), dpr)
            p = QPainter(self)
            p.setOpacity(self._fade_alpha)
            p.drawImage(0, 0, sw_img)
            p.end()


class Propeller3DWidget(QWidget):
    """Public 3D Propeller Viewport pairing GPU OpenGL FBO canvas with non-interfering 2D HUD overlay."""

    file_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setMinimumHeight(360)
        if _HAS_GL and QOpenGLContext is not None and QOpenGLFramebufferObject is not None:
            self._canvas = _OpenGLPropCanvas(self)
        else:
            self._canvas = _SoftwarePropCanvas(self)
        self._canvas.file_dropped.connect(self.file_dropped.emit)
        self._hud = _PropHudOverlay(lambda: self._canvas, parent=self)
        self._canvas._hud_update_cb = self._hud.update
        self._hud.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        r = self.rect()
        self._canvas.setGeometry(r)
        self._hud.setGeometry(r)
        self._hud.raise_()

    def camera_state(self) -> dict:
        return self._canvas.camera_state()

    def set_hint_text(self, text: str):
        self._canvas.set_hint_text(text)

    def set_waterline(self, wl_mm: float, show: bool = True):
        self._canvas.set_waterline(wl_mm, show)

    def reset_view(self):
        self._canvas.reset_view(animated=True)

    def set_mesh(self, tris_mm: np.ndarray | None, label: str = ""):
        self._canvas.set_mesh(tris_mm, label)
