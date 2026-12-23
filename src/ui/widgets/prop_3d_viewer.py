"""
Hardware-Independent Interactive 3D Propeller Viewport (Vectorized NumPy + QPainter).
Supports mouse drag rotation, wheel zoom, waterline immersion plane preview,
specular marine bronze/nickel-aluminum-bronze shading, and direct STEP/STL Drag & Drop.
"""
import math
import numpy as np
from PySide6.QtCore import Qt, Signal, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QBrush, QFont
from PySide6.QtWidgets import QWidget


class Propeller3DWidget(QWidget):
    file_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setMinimumHeight(340)
        self.setMouseTracking(False)

        self._tris = None        # (N, 3, 3) float32
        self._centers = None     # (N, 3)
        self._normals = None     # (N, 3)
        self._scale_r = 85.0
        self._waterline_mm = 0.0
        self._show_waterline = True
        self._prop_label = ""
        self._hint_text = "Trascina qui un file .stp / .step / .stl\noppure scegli un'elica di esempio"

        # Camera spherical angles (deg)
        self._yaw_deg = 36.0
        self._pitch_deg = 22.0
        self._zoom = 1.0
        self._last_pos = None
        self._dragging = False

    def set_hint_text(self, text: str):
        self._hint_text = text
        self.update()

    def set_waterline(self, wl_mm: float, show: bool = True):
        self._waterline_mm = float(wl_mm)
        self._show_waterline = bool(show)
        self.update()

    def reset_view(self):
        self._yaw_deg = 36.0
        self._pitch_deg = 22.0
        self._zoom = 1.0
        self.update()

    def set_mesh(self, tris_mm: np.ndarray | None, label: str = ""):
        self._prop_label = label
        if tris_mm is None or len(tris_mm) == 0:
            self._tris = None
            self._centers = None
            self._normals = None
            self.update()
            return

        # Keep interactive viewport silky fast (<= 7500 decimated triangles)
        t = np.asarray(tris_mm, dtype=np.float32)
        if len(t) > 7500:
            step = max(1, len(t) // 7500)
            t = t[::step]

        # Shift Z center near mid-hub for visual orbit balance, keep radial XY exact at 0,0
        self._tris = t
        self._centers = t.mean(axis=1)
        v0, v1, v2 = t[:, 0], t[:, 1], t[:, 2]
        nrm = np.cross(v1 - v0, v2 - v0)
        nl = np.linalg.norm(nrm, axis=1, keepdims=True)
        self._normals = nrm / np.maximum(nl, 1e-6)
        self._scale_r = max(45.0, float(np.max(np.linalg.norm(t.reshape((-1, 3)), axis=1))))
        self.update()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                lf = u.toLocalFile().lower()
                if lf.endswith((".stp", ".step", ".stl")):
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

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._last_pos = event.position()
            self._dragging = True
        elif event.button() == Qt.RightButton:
            self.reset_view()

    def mouseMoveEvent(self, event):
        if self._last_pos is not None:
            dx = event.position().x() - self._last_pos.x()
            dy = event.position().y() - self._last_pos.y()
            self._yaw_deg = (self._yaw_deg + dx * 0.55) % 360.0
            self._pitch_deg = max(-88.0, min(88.0, self._pitch_deg + dy * 0.55))
            self._last_pos = event.position()
            self.update()

    def mouseReleaseEvent(self, event):
        self._last_pos = None
        self._dragging = False
        self.update()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        factor = 1.12 if delta > 0 else (1.0 / 1.12)
        self._zoom = max(0.35, min(3.8, self._zoom * factor))
        self.update()

    def _rot_matrix(self) -> np.ndarray:
        cy = math.cos(math.radians(self._yaw_deg))
        sy = math.sin(math.radians(self._yaw_deg))
        cp = math.cos(math.radians(self._pitch_deg))
        sp = math.sin(math.radians(self._pitch_deg))
        ry = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]], dtype=np.float32)
        rx = np.array([[1.0, 0.0, 0.0], [0.0, cp, -sp], [0.0, sp, cp]], dtype=np.float32)
        return rx @ ry

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, not self._dragging)
        w, h = self.width(), self.height()

        # Subtle marine dark viewport backdrop
        p.fillRect(0, 0, w, h, QColor("#06101B"))
        p.setPen(QPen(QColor("#1A304A"), 1))
        p.drawRoundedRect(1, 1, w - 2, h - 2, 10, 10)

        if self._tris is None or len(self._tris) == 0:
            p.setPen(QColor("#64748B"))
            p.setFont(QFont("Segoe UI", 11))
            p.drawText(self.rect(), Qt.AlignCenter, self._hint_text)
            p.end()
            return

        rot = self._rot_matrix()
        cx, cy = w * 0.5, h * 0.52
        scale = (min(w, h) * 0.40 / self._scale_r) * self._zoom

        step = 2 if (self._dragging and len(self._tris) > 3500) else 1
        tris_d = self._tris[::step]
        nrm_d = self._normals[::step]
        ctr_d = self._centers[::step]

        # Rotate mesh vertices and normals cleanly in NumPy
        verts_rot = tris_d @ rot.T  # (N, 3, 3)
        nrm_rot = nrm_d @ rot.T

        # Backface illumination in right-handed view space (+Z out toward viewer)
        # Keep double-sided bright key + cyan rim fill for crisp hydro cleaver relief
        light1 = np.array([0.42, 0.58, 0.70], dtype=np.float32)
        light1 /= np.linalg.norm(light1)
        light2 = np.array([-0.65, -0.35, 0.67], dtype=np.float32)
        light2 /= np.linalg.norm(light2)

        ndotl1 = np.abs(nrm_rot @ light1)
        ndotl2 = np.maximum(0.0, np.abs(nrm_rot @ light2))
        spec = np.power(np.maximum(0.0, np.abs(nrm_rot[:, 2])), 10.0)
        lum = np.clip(0.18 + 0.64 * ndotl1 + 0.18 * ndotl2 + 0.25 * spec, 0.12, 1.0)

        # Painter's algorithm depth sort (back-to-front on rotated Z)
        depths = verts_rot[:, :, 2].mean(axis=1)
        order = np.argsort(depths)

        # Project XY to screen pixels (screen Y inverted relative to +Y up)
        sx = cx + verts_rot[order, :, 0] * scale
        sy = cy - verts_rot[order, :, 1] * scale
        lum_ord = lum[order]
        y_world_ord = ctr_d[order, 1]

        # Optional waterline plane outline drawn behind/across model
        if self._show_waterline:
            r_box = self._scale_r * 1.15
            wl = self._waterline_mm
            plane = np.array(
                [[-r_box, wl, -r_box], [r_box, wl, -r_box], [r_box, wl, r_box], [-r_box, wl, r_box]],
                dtype=np.float32,
            ) @ rot.T
            poly_wl = QPolygonF([QPointF(cx + pt[0] * scale, cy - pt[1] * scale) for pt in plane])
            p.setPen(QPen(QColor(34, 211, 238, 175), 1.4, Qt.DashLine))
            p.setBrush(QBrush(QColor(6, 182, 212, 26)))
            p.drawPolygon(poly_wl)

        # Draw triangles batched into fast QPolygonF calls (nibbled cleanly for smooth 60fps drag)
        p.setPen(Qt.NoPen)
        wl_y = self._waterline_mm
        for idx_tri in range(len(order)):
            ll = float(lum_ord[idx_tri])
            # Color submerged half slightly cyan-steel, upper emerged half warm stainless/titanium tint
            if self._show_waterline and y_world_ord[idx_tri] <= wl_y:
                r_col = int(38 + 130 * ll)
                g_col = int(105 + 135 * ll)
                b_col = int(145 + 108 * ll)
            else:
                r_col = int(75 + 165 * ll)
                g_col = int(90 + 152 * ll)
                b_col = int(108 + 138 * ll)
            p.setBrush(QColor(min(255, r_col), min(255, g_col), min(255, b_col)))
            p.drawPolygon(
                [
                    QPointF(float(sx[idx_tri, 0]), float(sy[idx_tri, 0])),
                    QPointF(float(sx[idx_tri, 1]), float(sy[idx_tri, 1])),
                    QPointF(float(sx[idx_tri, 2]), float(sy[idx_tri, 2])),
                ]
            )

        # Overlay label + navigation hint + coordinate triad
        p.setPen(QColor("#E2E8F0"))
        p.setFont(QFont("Segoe UI", 10, QFont.Bold))
        p.drawText(14, 24, self._prop_label)

        p.setPen(QColor("#7DD3FC"))
        p.setFont(QFont("Segoe UI", 8))
        wl_note = f" | Linea acqua Y={wl_y:.0f} mm" if self._show_waterline else ""
        p.drawText(14, h - 12, f"Trascina: Ruota  |  Rotella: Zoom  |  Tasto DX: Reset{wl_note}")

        # Small axis triad in bottom-right
        ox, oy = w - 42, h - 42
        axes = [
            (np.array([22.0, 0.0, 0.0], dtype=np.float32), QColor("#EF4444"), "X"),
            (np.array([0.0, 22.0, 0.0], dtype=np.float32), QColor("#10B981"), "Y"),
            (np.array([0.0, 0.0, 22.0], dtype=np.float32), QColor("#38BDF8"), "+Z"),
        ]
        for vec, col, txt in axes:
            vr = vec @ rot.T
            p.setPen(QPen(col, 2))
            ex, ey = ox + float(vr[0]), oy - float(vr[1])
            p.drawLine(QPointF(ox, oy), QPointF(ex, ey))
            p.setFont(QFont("Segoe UI", 8, QFont.Bold))
            p.drawText(QPointF(ex + 3, ey + 3), txt)

        p.end()
