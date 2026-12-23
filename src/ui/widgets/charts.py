"""
Dark-Ocean Matplotlib Chart Widgets for KaioScale Results, Comparison, and Live Residuals.
"""
import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PySide6.QtWidgets import QWidget, QVBoxLayout


class DarkChartWidget(QWidget):
    """Reusable dark-themed Matplotlib canvas wrapper."""

    def __init__(self, width=7.5, height=4.2, dpi=105, parent=None):
        super().__init__(parent)
        self.figure = Figure(figsize=(width, height), dpi=dpi, facecolor="#0D1827")
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setStyleSheet("background-color: #0D1827; border-radius: 8px;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.canvas)

    def clear_and_style_axes(self, nrows=1, ncols=1):
        self.figure.clear()
        axes = self.figure.subplots(nrows, ncols)
        ax_list = [axes] if (nrows == 1 and ncols == 1) else list(axes.flat)
        for ax in ax_list:
            ax.set_facecolor("#08121E")
            ax.tick_params(colors="#94A3B8", labelsize=8.5)
            ax.xaxis.label.set_color("#CBD5E1")
            ax.yaxis.label.set_color("#CBD5E1")
            ax.title.set_color("#38BDF8")
            ax.grid(True, color="#1B314C", linestyle="--", linewidth=0.6, alpha=0.8)
            for spine in ax.spines.values():
                spine.set_color("#1E3A5F")
        return axes

    def redraw(self):
        try:
            self.figure.tight_layout(pad=1.6)
        except Exception:
            pass
        self.canvas.draw_idle()

    def plot_cfd_summary(self, cfd_points: dict, lang: str = "it"):
        ax1, ax2 = self.clear_and_style_axes(1, 2)
        if not cfd_points:
            ax1.set_title("CFD" if lang == "it" else "CFD")
            self.redraw()
            return
        pids = list(cfd_points.keys())
        labels = [f"{k.split('_')[0]}\n{int(cfd_points[k].get('v_kmh', 0))}" for k in pids]
        fzs = [float(cfd_points[k].get("Fz_N", 0.0)) for k in pids]
        etas = [float(cfd_points[k].get("eta_pct", 0.0)) for k in pids]
        qs = [float(cfd_points[k].get("Q_Nm", 0.0)) for k in pids]

        cols = ["#00D4FF" if cfd_points[k].get("source") == "cfd_real" else "#F59E0B" for k in pids]
        ax1.bar(labels, fzs, color=cols, width=0.55)
        ax1.axhline(0.0, color="#64748B", lw=0.9)
        ax1.set_title("Spinta Fz (N) [Ciano=CFD, Ambra=Stima]" if lang == "it" else "Thrust Fz (N) [Cyan=CFD, Amber=Est]", fontsize=10, fontweight="bold")
        ax1.set_ylabel("Fz (N)")

        ax2.plot(labels, etas, marker="o", color="#10B981", lw=2.2, label="eta VOF (%)")
        ax2_b = ax2.twinx()
        ax2_b.plot(labels, qs, marker="s", color="#38BDF8", lw=1.8, ls="--", label="Coppia Q (Nm)")
        ax2_b.tick_params(colors="#7DD3FC", labelsize=8)
        ax2_b.set_ylabel("Q (Nm)", color="#7DD3FC")
        ax2.set_title("Rendimento VOF (%) e Coppia Q (Nm)" if lang == "it" else "VOF Efficiency (%) & Torque Q (Nm)", fontsize=10, fontweight="bold")
        ax2.set_ylabel("eta (%)")
        self.redraw()

    def plot_lap_and_launch(self, sim_results: dict, prop_name: str, lang: str = "it"):
        ax1, ax2 = self.clear_and_style_axes(1, 2)
        lap = sim_results.get("lap", {})
        pl = sim_results.get("pull_lift", {})
        pnl = sim_results.get("pull_nolift", {})

        if lap.get("s") and lap.get("v_kmh"):
            ax1.plot(lap["s"], lap["v_kmh"], color="#00D4FF", lw=2.1, label=f"{prop_name} ({lap.get('lap_time_s')}s)")
            if lap.get("aim_v_kmh") and len(lap["aim_v_kmh"]) == len(lap["s"]):
                ax1.plot(lap["s"], lap["aim_v_kmh"], color="#94A3B8", lw=1.2, ls="--", label="AiM Telemetria Ref")
        ax1.set_title("Velocità su Giro Completo (1171 m)" if lang == "it" else "Circuit Lap Speed Profile", fontsize=10, fontweight="bold")
        ax1.set_xlabel("Distanza s (m)" if lang == "it" else "Distance s (m)")
        ax1.set_ylabel("Velocità (km/h)" if lang == "it" else "Speed (km/h)")
        ax1.legend(facecolor="#0D1827", edgecolor="#1E3A5F", labelcolor="#E2E8F0", fontsize=8)

        if pl.get("t") and pl.get("v_kmh"):
            ax2.plot(pl["t"], pl["v_kmh"], color="#10B981", lw=2.2, label=f"Con Lift ({pl.get('t_0_120_s') or '-'}s)")
        if pnl.get("t") and pnl.get("v_kmh"):
            ax2.plot(pnl["t"], pnl["v_kmh"], color="#F59E0B", lw=1.7, ls="--", label=f"Lift Fisso ({pnl.get('t_0_120_s') or '-'}s)")
        ax2.axhline(120.0, color="#64748B", ls=":", lw=1.0)
        ax2.set_xlim(0, 24)
        ax2.set_title("Partenza 0-120 km/h & Pedale Lift" if lang == "it" else "0-120 km/h Launch & Lift", fontsize=10, fontweight="bold")
        ax2.set_xlabel("Tempo (s)" if lang == "it" else "Time (s)")
        ax2.set_ylabel("Velocità (km/h)" if lang == "it" else "Speed (km/h)")
        ax2.legend(facecolor="#0D1827", edgecolor="#1E3A5F", labelcolor="#E2E8F0", fontsize=8)
        self.redraw()

    def plot_residuals(self, res_history: list[dict], lang: str = "it"):
        ax = self.clear_and_style_axes(1, 1)
        if not res_history:
            ax.set_title("Residui OpenFOAM in Tempo Reale" if lang == "it" else "Live OpenFOAM Residuals", fontsize=10, fontweight="bold")
            self.redraw()
            return
        xs = [r.get("step", i) for i, r in enumerate(res_history)]
        for var, col in (("Ux", "#00D4FF"), ("Uy", "#38BDF8"), ("Uz", "#818CF8"), ("p_rgh", "#F59E0B"), ("alpha.water", "#10B981")):
            ys = [r[var] for r in res_history if var in r and r[var] > 0]
            tx = [x for x, r in zip(xs, res_history) if var in r and r[var] > 0]
            if ys:
                ax.semilogy(tx, ys, label=var, color=col, lw=1.6)
        ax.set_title("Convergenza Residui interFoam (Scala Log)" if lang == "it" else "interFoam Residual Convergence", fontsize=10, fontweight="bold")
        ax.set_xlabel("Aggiornamento" if lang == "it" else "Poll Step")
        ax.legend(facecolor="#0D1827", edgecolor="#1E3A5F", labelcolor="#E2E8F0", fontsize=8, ncol=3)
        self.redraw()

    def plot_comparison(self, items: list[dict], lang: str = "it"):
        ax1, ax2 = self.clear_and_style_axes(1, 2)
        if not items:
            self.redraw()
            return
        palette = ["#00D4FF", "#10B981", "#F59E0B", "#A78BFA", "#F87171"]
        for i, item in enumerate(items):
            col = palette[i % len(palette)]
            sim = item.get("sim", {})
            lap = sim.get("lap", {})
            pl = sim.get("pull_lift", {})
            nm = item.get("name", f"Prop {i+1}")
            if lap.get("s") and lap.get("v_kmh"):
                ax1.plot(lap["s"], lap["v_kmh"], lw=2.0, color=col, label=f"{nm} ({lap.get('lap_time_s')}s)")
            if pl.get("t") and pl.get("v_kmh"):
                ax2.plot(pl["t"], pl["v_kmh"], lw=2.0, color=col, label=f"{nm} ({pl.get('t_0_120_s') or '-'}s)")

        ax1.set_title("Confronto Giro (km/h vs m)" if lang == "it" else "Lap Comparison (km/h)", fontsize=10, fontweight="bold")
        ax1.set_xlabel("s (m)")
        ax1.set_ylabel("km/h")
        ax1.legend(facecolor="#0D1827", edgecolor="#1E3A5F", labelcolor="#E2E8F0", fontsize=8)

        ax2.axhline(120.0, color="#64748B", ls=":", lw=1.0)
        ax2.set_xlim(0, 22)
        ax2.set_title("Confronto 0-120 km/h (Con Lift)" if lang == "it" else "0-120 km/h Comparison", fontsize=10, fontweight="bold")
        ax2.set_xlabel("t (s)")
        ax2.set_ylabel("km/h")
        ax2.legend(facecolor="#0D1827", edgecolor="#1E3A5F", labelcolor="#E2E8F0", fontsize=8)
        self.redraw()
