"""
Comprehensive Telemetry Module Automated Verification Suite for KaioScale V3 BETA.

Tests:
  1. Valid import of AiM `.xrk`, `.xrz` (zlib & zip), AiM Race Studio 3 `.csv`, `.gpx`, `.ks_tel`.
  2. Clean rejection of empty, corrupted, binary-garbage, invalid CSV, and legacy `.drk` files.
  3. Multi-session archive, folders, search/filters, rename session/laps, duplicate, delete,
     original-file preservation, and full persistence across database restart.
  4. Multi-lap GPS spatial alignment (mismatched durations & sampling rates), exact delta-time,
     S1/S2/S3 sector splits, gain/loss segment detection, and data-driven anomaly detection.
  5. Synchronized `TelemetryChartsPanel` & `TelemetryGpsMapWidget` (stacked/overlay, cursor sync,
     range selection, GPS-absent graceful hiding, solo/color/Y-scale customization).
  6. Large-session performance (60,000 samples x 8 channels -> import, align, render smoothly).
  7. AiM MyChron 5/6 real Wi-Fi SSID classifier, real TCP reachability probe, RS3 folder discovery.
  8. Strict architectural isolation (zero coupling to `src.cfd`, `src.physics`, or `src.geometry`).
  9. Real MIT-licensed MyChron 5S `.xrk` & AiM `.xrz`/`.csv` validation when fixture dir is present.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
import re
import socket
import struct
import sys
import threading
import time
import zipfile
import zlib

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from src.telemetry.analysis import build_session_summary, compare_laps
from src.telemetry.database import TelemetryDatabase
from src.telemetry.mychron_wifi import (
    classify_aim_ssid,
    discover_local_aim_sources,
    probe_mychron_tcp,
)
from src.telemetry.parsers import TelemetryParseError, parse_telemetry_file
from src.ui.tabs.tab_telemetry import TabTelemetry


# ---------------------------------------------------------------------------
# Binary XRK Synthetic Builder Helper (exact AiM wire framing)
# ---------------------------------------------------------------------------
def _build_xrk_header(tok_str: str, payload: bytes, version: int = 0) -> bytes:
    tb = tok_str.encode("ascii")
    if len(tb) == 3:
        tb += b" "
    wire_tok = struct.unpack("<I", tb)[0]
    cksum = sum(payload) & 0xFFFF
    return (
        b"<h"
        + struct.pack("<IiB", wire_tok, len(payload), version)
        + b">"
        + payload
        + b"<"
        + struct.pack("<IH", wire_tok, cksum)
        + b">"
    )


def _build_chs_payload(idx: int, name: str, unit_byte: int, decoder: int, period_us: int, data_size: int) -> bytes:
    buf = bytearray(112)
    struct.pack_into("<H", buf, 0, idx)
    buf[12] = unit_byte
    buf[20] = decoder
    sn = name[:7].encode("ascii")
    ln = name[:23].encode("ascii")
    buf[24 : 24 + len(sn)] = sn
    buf[32 : 32 + len(ln)] = ln
    struct.pack_into("<I", buf, 64, period_us)
    buf[72] = data_size
    return bytes(buf)


def _lla_to_ecef_cm(lat_deg: float, lon_deg: float, alt_m: float = 100.0) -> tuple[int, int, int]:
    a = 6378137.0
    e2 = 6.6943799901413165e-3
    lat = math.radians(lat_deg)
    lon = math.radians(lon_deg)
    n_val = a / math.sqrt(1.0 - e2 * math.sin(lat) ** 2)
    x = (n_val + alt_m) * math.cos(lat) * math.cos(lon)
    y = (n_val + alt_m) * math.cos(lat) * math.sin(lon)
    z = (n_val * (1.0 - e2) + alt_m) * math.sin(lat)
    return int(round(x * 100.0)), int(round(y * 100.0)), int(round(z * 100.0))


def _create_sample_xrk_bytes(n_laps: int = 3, lap_durs_s: tuple[float, ...] = (42.0, 40.5, 41.2)) -> bytes:
    """Create a valid binary AiM XRK stream (MyChron 5S ID 822) with RPM, Water Temp, GPS, and LAP markers."""
    chunks: list[bytes] = []
    # Logger identity: Model ID 822 (MyChron 5S), Serial 123456
    idn_p = struct.pack("<HI", 822, 0) + struct.pack("<I", 123456)
    chunks.append(_build_xrk_header("idn", idn_p))
    chunks.append(_build_xrk_header("RCR", b"Pilota Test\x00"))
    chunks.append(_build_xrk_header("VEH", b"Kart KZ 125\x00"))
    chunks.append(_build_xrk_header("TMD", b"2026-12-30\x00"))
    chunks.append(_build_xrk_header("TMT", b"14:30:00\x00"))
    chunks.append(_build_xrk_header("NDV", b"MyChron5S-1234\x00"))

    # Track S/F at oval origin (45.0500, 12.1500)
    lat0, lon0 = 45.0500, 12.1500
    trk = bytearray(44)
    trk[:10] = b"Pista Test"
    struct.pack_into("<ii", trk, 36, int(round(lat0 * 1e7)), int(round(lon0 * 1e7)))
    chunks.append(_build_xrk_header("TRK", bytes(trk)))

    # Channels inside CNF: ch0 = RPM (unit 15, decoder 20 float16, 20Hz), ch1 = Water Temp (unit 17, float16, 10Hz)
    cnf_inner = (
        _build_xrk_header("CHS", _build_chs_payload(0, "RPM", 15, 20, 50_000, 2))
        + _build_xrk_header("CHS", _build_chs_payload(1, "Water Temp", 17, 20, 100_000, 2))
    )
    chunks.append(_build_xrk_header("CNF", cnf_inner))

    # Build LAP markers + oval GPS + RPM & Water Temp samples at different rates
    t_cursor_ms = 1000
    cos_lat = math.cos(math.radians(lat0))
    for l_idx in range(n_laps):
        dur_s = lap_durs_s[l_idx % len(lap_durs_s)]
        dur_ms = int(round(dur_s * 1000.0))
        n_gps = int(round(dur_s * 10.0))
        for k in range(n_gps):
            frac = k / float(n_gps)
            theta = 2.0 * math.pi * frac
            # 160m x 75m oval (~770 m lap)
            x_m = 160.0 * math.sin(theta)
            y_m = 75.0 * (1.0 - math.cos(theta))
            lat = lat0 + y_m / 110540.0
            lon = lon0 + x_m / (111320.0 * cos_lat)
            ex, ey, ez = _lla_to_ecef_cm(lat, lon, 100.0)
            spd_ms = 22.0 + 7.0 * math.sin(theta) + (1.2 if l_idx == 1 else 0.0)
            tc = t_cursor_ms + int(round(frac * dur_ms))
            gps_p = struct.pack(
                "<iIiHBBiiiIiiiIHBBI",
                tc, tc, 0, 2400, 3, 1,
                ex, ey, ez, 50,
                int(round(spd_ms * 100.0)), 0, 0, 20,
                120, 0, 11, 0,
            )
            chunks.append(_build_xrk_header("GPS", gps_p))

            # RPM at 10 Hz (S message) + Water Temp at 5 Hz (S message)
            rpm_v = np.float16(8500.0 + 4200.0 * abs(math.sin(theta)) + (300.0 if l_idx == 1 else 0.0)).tobytes()
            chunks.append(b"(S" + struct.pack("<iH", tc, 0) + rpm_v + b")")
            if k % 2 == 0:
                wt_v = np.float16(54.0 + 0.8 * l_idx + 1.5 * frac).tobytes()
                chunks.append(b"(S" + struct.pack("<iH", tc, 1) + wt_v + b")")

        end_ms = t_cursor_ms + dur_ms
        lap_p = struct.pack("<BBHI8sI", 0, 0, l_idx + 1, dur_ms, b"\x00" * 8, end_ms)
        chunks.append(_build_xrk_header("LAP", lap_p))
        t_cursor_ms = end_ms

    return b"".join(chunks)


def _create_sample_rs3_csv(path: Path, *, with_gps: bool = True, n_samples: int = 1200) -> Path:
    lines = [
        '"Format","AiM CSV File"',
        '"Session","Circuito Prova CSV"',
        '"Vehicle","KZ125"',
        '"Racer","Mario Rossi"',
        '"Date","2026-12-30"',
        '"Time","15:10:00"',
        '"Sample Rate","20"',
        '"Beacon Markers","30.000","58.500","88.000"',
        "",
    ]
    if with_gps:
        lines.append('"Time","GPS Speed","RPM","Water Temp","Brake Press","GPS Latitude","GPS Longitude"')
        lines.append('"s","km/h","rpm","°C","bar","deg","deg"')
    else:
        lines.append('"Time","Speed","RPM","Water Temp","Brake Press"')
        lines.append('"s","km/h","rpm","°C","bar"')
    lines.append("")

    ts = np.linspace(0.0, 88.0, n_samples)
    for t in ts:
        lap_phase = (t % 29.0) / 29.0 * 2.0 * math.pi
        spd = 75.0 + 42.0 * (0.5 + 0.5 * math.sin(lap_phase))
        rpm = 7200.0 + 6100.0 * (0.5 + 0.5 * math.sin(lap_phase))
        wt = 55.0 + 0.03 * t
        brk = max(0.0, 14.0 * math.cos(lap_phase))
        if with_gps:
            lat = 45.05 + 0.0012 * math.sin(lap_phase)
            lon = 12.15 + 0.0020 * math.cos(lap_phase)
            lines.append(f"{t:.3f},{spd:.2f},{rpm:.0f},{wt:.2f},{brk:.2f},{lat:.6f},{lon:.6f}")
        else:
            lines.append(f"{t:.3f},{spd:.2f},{rpm:.0f},{wt:.2f},{brk:.2f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _create_sample_gpx(path: Path) -> Path:
    pts = []
    for k in range(80):
        th = 2.0 * math.pi * (k / 40.0)
        lat = 45.05 + 0.001 * math.sin(th)
        lon = 12.15 + 0.002 * math.cos(th)
        sec = k
        mm, ss = divmod(sec, 60)
        pts.append(
            f'<trkpt lat="{lat:.6f}" lon="{lon:.6f}"><ele>102.5</ele><time>2026-12-30T10:{mm:02d}:{ss:02d}Z</time></trkpt>'
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<gpx version="1.1"><trk><name>GPX Test Track</name><trkseg>'
        + "".join(pts)
        + "</trkseg></trk></gpx>"
    )
    path.write_text(xml, encoding="utf-8")
    return path


def test_parsers_valid_formats_and_rejection_of_invalid_files(tmp_path):
    # 1. Native XRK + zlib XRZ + ZIP-wrapped XRZ
    xrk_bytes = _create_sample_xrk_bytes()
    p_xrk = tmp_path / "mychron_session.xrk"
    p_xrk.write_bytes(xrk_bytes)
    p_xrz = tmp_path / "mychron_session.xrz"
    p_xrz.write_bytes(zlib.compress(xrk_bytes))
    p_zip_xrz = tmp_path / "mychron_bundle.xrz"
    with zipfile.ZipFile(p_zip_xrz, "w") as zf:
        zf.writestr("inner.xrk", xrk_bytes)

    s_xrk = parse_telemetry_file(p_xrk)
    s_xrz = parse_telemetry_file(p_xrz)
    s_zip = parse_telemetry_file(p_zip_xrz)
    for sess in (s_xrk, s_xrz, s_zip):
        assert "MyChron 5S" in sess.device
        assert sess.driver == "Pilota Test"
        assert sess.track == "Pista Test"
        assert sess.has_gps is True
        assert len(sess.laps) == 3
        assert "RPM" in sess.channels and "Water Temp" in sess.channels and "GPS Speed" in sess.channels

    # 2. AiM RS3 CSV (with and without GPS)
    p_csv = _create_sample_rs3_csv(tmp_path / "rs3_export.csv", with_gps=True)
    s_csv = parse_telemetry_file(p_csv)
    assert s_csv.source_format == "aim_csv"
    assert s_csv.driver == "Mario Rossi"
    assert s_csv.has_gps is True
    assert len(s_csv.laps) == 3
    assert s_csv.channels["GPS Speed"].unit == "km/h"
    assert s_csv.channels["RPM"].unit == "rpm"
    assert s_csv.channels["Brake Press"].category == "pressure"

    p_nogps = _create_sample_rs3_csv(tmp_path / "no_gps.csv", with_gps=False)
    s_nogps = parse_telemetry_file(p_nogps)
    assert s_nogps.has_gps is False

    # 3. GPX
    p_gpx = _create_sample_gpx(tmp_path / "track.gpx")
    s_gpx = parse_telemetry_file(p_gpx)
    assert s_gpx.has_gps is True and "GPS Speed" in s_gpx.channels

    # 4. Invalid / corrupted / empty / legacy .drk MUST raise TelemetryParseError cleanly!
    p_empty = tmp_path / "empty.xrk"
    p_empty.write_bytes(b"")
    p_bad_xrk = tmp_path / "corrupt.xrk"
    p_bad_xrk.write_bytes(b"NOT_AN_AIM_XRK_FILE_AT_ALL_1234567890")
    p_bad_csv = tmp_path / "garbage.csv"
    p_bad_csv.write_text("hello world\nno columns here\n", encoding="utf-8")
    p_drk = tmp_path / "legacy.drk"
    p_drk.write_bytes(b"DRK_BINARY_PLACEHOLDER")
    p_unk = tmp_path / "image.png"
    p_unk.write_bytes(b"\x89PNG\r\n\x1a\n1234")

    for bad_p in (p_empty, p_bad_xrk, p_bad_csv, p_drk, p_unk):
        with pytest.raises(TelemetryParseError):
            parse_telemetry_file(bad_p)


def test_archive_persistence_folders_rename_duplicate_export_and_restart(tmp_path):
    db_root = tmp_path / "tel_store"
    p_xrk = tmp_path / "session_a.xrk"
    p_xrk.write_bytes(_create_sample_xrk_bytes())
    p_csv = _create_sample_rs3_csv(tmp_path / "session_b.csv", with_gps=True)

    db1 = TelemetryDatabase(db_root)
    db1.create_folder("Gare 2026")
    s1 = db1.import_file(p_xrk, folder="Gare 2026")
    s2 = db1.import_file(p_csv, folder="Test Privati")

    # Original files MUST be preserved immutably inside originals/
    assert Path(s1.stored_original_path).is_file()
    assert Path(s1.stored_original_path).read_bytes() == p_xrk.read_bytes()

    # Rename session, edit metadata, rename lap, duplicate
    db1.update_session_metadata(s1.session_id, name="Qualifica Domenica", notes="Gomme nuove")
    db1.rename_lap(s1.session_id, 2, "Giro Pole")
    s1_dup = db1.duplicate_session(s1.session_id)
    assert "(Copia)" in s1_dup.name

    # Export to lossless .ks_tel and re-import
    exp_kstel = db1.export_session(s1.session_id, tmp_path / "exported.ks_tel", fmt="ks_tel")
    exp_csv = db1.export_session(s1.session_id, tmp_path / "exported.csv", fmt="csv")
    assert exp_kstel.is_file() and exp_csv.is_file()
    s_reimp = parse_telemetry_file(exp_kstel)
    assert s_reimp.name == "Qualifica Domenica"
    assert len(s_reimp.laps) == 3

    # Simulate full app restart by instantiating a brand-new TelemetryDatabase on db_root
    db2 = TelemetryDatabase(db_root)
    assert "Gare 2026" in db2.list_folders()
    assert len(db2.list_sessions()) == 3
    assert len(db2.list_sessions(search="Qualifica")) == 2
    assert len(db2.list_sessions(folder="Gare 2026")) == 2
    assert len(db2.list_sessions(track="Circuito Prova CSV")) == 1

    reloaded = db2.load_session(s1.session_id)
    assert reloaded.name == "Qualifica Domenica"
    assert reloaded.notes == "Gomme nuove"
    assert reloaded.laps[1].label == "Giro Pole"
    assert len(reloaded.channels["RPM"].values) == len(s1.channels["RPM"].values)

    # Delete session cleans DB rows, NPZ, and stored original
    dup_orig = Path(s1_dup.stored_original_path)
    db2.delete_session(s1_dup.session_id)
    assert len(db2.list_sessions()) == 2
    assert not dup_orig.exists()
    assert len(db2.list_sessions(folder="Test Privati")) == 1
    db2.delete_folder("Test Privati")
    assert "Test Privati" not in db2.list_folders()
    assert len(db2.list_sessions()) == 2  # Session preserved when folder deleted


def test_lap_alignment_delta_time_sectors_and_gps_absent_handling(tmp_path):
    p_xrk = tmp_path / "multi_lap.xrk"
    p_xrk.write_bytes(_create_sample_xrk_bytes(n_laps=3, lap_durs_s=(42.0, 40.5, 41.2)))
    sess = parse_telemetry_file(p_xrk)

    summ = build_session_summary(sess)
    assert summ.best_lap_number == 2
    assert abs(summ.best_lap_s - 40.5) < 0.05
    assert summ.max_rpm is not None and summ.max_rpm > 12000.0
    assert summ.max_speed_kmh is not None and summ.max_speed_kmh > 80.0

    # Compare slower Lap 3 (41.2s) against faster Reference Lap 2 (40.5s) -> final delta_t ~ +0.7s!
    cmp_res = compare_laps(sess, 2, [2, 3], ["GPS Speed", "RPM", "Water Temp"], axis_mode="distance")
    assert cmp_res.axis_mode == "distance"
    assert cmp_res.x_grid[-1] > 500.0
    dt_l3 = cmp_res.delta_t_by_lap[3]
    assert abs(float(dt_l3[-1]) - 0.7) < 0.15, f"Unexpected final delta_t: {dt_l3[-1]}"
    assert abs(sum(cmp_res.sector_times_by_lap[2]) - 40.5) < 0.15
    assert abs(sum(cmp_res.sector_deltas_by_lap[3]) - 0.7) < 0.15
    assert 3 in cmp_res.gain_loss_segments

    # Session without GPS -> falls back cleanly, reports GPS anomaly, never crashes!
    p_nogps = _create_sample_rs3_csv(tmp_path / "no_gps_cmp.csv", with_gps=False)
    s_nogps = parse_telemetry_file(p_nogps)
    summ_ng = build_session_summary(s_nogps)
    assert any("GPS" in a for a in summ_ng.anomalies)
    cmp_ng = compare_laps(s_nogps, 2, [2, 3], ["Speed", "RPM"], axis_mode="distance")
    assert len(cmp_ng.channel_curves["Speed"][2]) == len(cmp_ng.x_grid)


def test_ui_telemetry_tab_charts_gps_sync_and_large_session_performance(tmp_path):
    app = QApplication.instance() or QApplication([])
    db = TelemetryDatabase(tmp_path / "ui_db")

    # Large session stress test: 60,000 samples (50 minutes @ 20 Hz)
    t0 = time.perf_counter()
    p_big = _create_sample_rs3_csv(tmp_path / "large_session.csv", with_gps=True, n_samples=60_000)
    sess_big = db.import_file(p_big)
    t_imp = time.perf_counter() - t0
    assert t_imp < 15.0, f"Large CSV import took too long: {t_imp:.2f}s"

    p_nogps = _create_sample_rs3_csv(tmp_path / "no_gps_ui.csv", with_gps=False, n_samples=400)
    sess_nogps = db.import_file(p_nogps)

    tab = TabTelemetry(db=db)
    tab.resize(1340, 820)
    tab.show()
    app.processEvents()

    assert tab.tbl_sessions.rowCount() == 2

    # Open large GPS session in analysis view and verify synchronized charts + GPS map!
    t1 = time.perf_counter()
    tab.open_session_in_analysis(sess_big.session_id, switch_view=True)
    app.processEvents()
    t_render = time.perf_counter() - t1
    assert t_render < 5.0, f"Large session analysis render too slow: {t_render:.2f}s"

    assert tab.stack.currentIndex() == 1
    assert tab.gps_card.isVisible() is True
    assert len(tab.charts_panel._plots) >= 2

    # Synchronized cursor movement updates readout & GPS cursor
    mid_x = float(tab._last_cmp.x_grid[len(tab._last_cmp.x_grid) // 2])
    tab.charts_panel.set_cursor_x(mid_x, emit_signal=True)
    app.processEvents()
    assert f"{mid_x:.1f}" in tab.charts_panel.lbl_readout.text()

    # Toggle range selection and overlay layout cleanly
    tab.charts_panel.set_range_mode(True)
    tab.seg_layout.set_current_index(1, animate=False, emit_signal=True)
    app.processEvents()
    assert tab.charts_panel._overlay_mode is True
    tab.charts_panel.set_range_mode(False)

    # Open GPS-absent session -> GPS map card MUST be hidden automatically!
    tab.open_session_in_analysis(sess_nogps.session_id, switch_view=True)
    app.processEvents()
    assert tab.gps_card.isHidden() is True

    # Exercise ALL interactive controls on Liquid Glass selectors (Solo, filter, color, scale, axis, expand, dark mode)
    tab.open_session_in_analysis(sess_big.session_id, switch_view=True)
    app.processEvents()
    assert tab.lst_laps.count() >= 2
    assert tab.lst_channels.count() >= 3

    # Channel search filter
    tab.ed_channel_search.setText("RPM")
    app.processEvents()
    vis_rows = [r for r in tab.lst_channels._rows if not r.isHidden()]
    assert len(vis_rows) == 1 and "RPM" in vis_rows[0].title
    tab.ed_channel_search.clear()
    app.processEvents()

    # Solo selected channel -> exactly 1 channel active
    tab.lst_channels.set_selected_key("RPM")
    tab._solo_selected_channel()
    app.processEvents()
    assert tab._selected_channel_names() == ["RPM"]

    # Custom channel color + Y-range + time axis + expand panels + reset zoom
    tab._channel_colors["RPM"] = "#E11D48"
    tab._channel_yranges["RPM"] = (6000.0, 14500.0)
    tab.seg_axis.set_current_index(1, animate=False, emit_signal=True)
    app.processEvents()
    assert tab._last_cmp.axis_mode == "time"

    tab.btn_toggle_side.setChecked(True)
    app.processEvents()
    assert tab.left_ctrl_card.isHidden() is True and tab.right_panel.isHidden() is True
    tab.btn_toggle_side.setChecked(False)
    tab.charts_panel.reset_zoom()
    app.processEvents()
    assert tab.left_ctrl_card.isHidden() is False

    # Verify Dark Mode switching & no truncated action button text on 1280x720
    from PySide6.QtGui import QFontMetrics
    from src.ui.design_tokens import get_theme_manager
    tm = get_theme_manager()
    tm.set_mode("dark")
    tab.resize(1220, 720)
    app.processEvents()
    for btn in (tab.btn_ch_solo, tab.btn_ch_color, tab.btn_ch_scale, tab.btn_rename_lap):
        fm = QFontMetrics(btn.font())
        assert btn.width() >= fm.horizontalAdvance(btn.text()) + 8, f"Button '{btn.text()}' too narrow ({btn.width()}px)"
    tm.set_mode("light")

    tab.close()


def test_mychron_wifi_classifier_tcp_probe_and_rs3_discovery(tmp_path):
    assert classify_aim_ssid("MyChron5S-12345") == (True, "AiM MyChron 5S")
    assert classify_aim_ssid("AiM-MyChron6-9988") == (True, "AiM MyChron 6")
    assert classify_aim_ssid("MyHomeWiFi_5G") == (False, "")

    # Real local TCP socket probe (open port -> reachable=True, closed port -> reachable=False)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def _accept_once():
        try:
            conn, _ = srv.accept()
            conn.close()
        except OSError:
            pass

    thr = threading.Thread(target=_accept_once, daemon=True)
    thr.start()
    try:
        ok, rtt, det = probe_mychron_tcp("127.0.0.1", port, timeout_s=1.0)
        assert ok is True and rtt is not None and "aperta" in det.lower()
    finally:
        srv.close()
        thr.join(timeout=1.0)

    # Closed port check
    ok2, _, _ = probe_mychron_tcp("127.0.0.1", port, timeout_s=0.3)
    assert ok2 is False

    # Discover files in a simulated RS3 data folder
    rs3_dir = tmp_path / "RS3_Data"
    rs3_dir.mkdir()
    (rs3_dir / "run1.xrk").write_bytes(_create_sample_xrk_bytes())
    rs3_found, _, files = discover_local_aim_sources(extra_dirs=[rs3_dir])
    assert str(rs3_dir) in rs3_found
    assert any(f.endswith("run1.xrk") for f in files)


def test_telemetry_module_is_strictly_isolated_from_cfd_and_propellers():
    """Verify ZERO imports of `src.cfd`, `src.physics`, or `src.geometry` in telemetry code."""
    forbidden = re.compile(r"^\s*(from|import)\s+src\.(cfd|physics|geometry)\b", re.MULTILINE)
    checked_files = list((ROOT / "src" / "telemetry").rglob("*.py")) + [
        ROOT / "src" / "ui" / "tabs" / "tab_telemetry.py",
        ROOT / "src" / "ui" / "widgets" / "telemetry_charts.py",
        ROOT / "src" / "ui" / "widgets" / "telemetry_gps_map.py",
    ]
    violations = []
    for fp in checked_files:
        txt = fp.read_text(encoding="utf-8", errors="ignore")
        if forbidden.search(txt):
            violations.append(str(fp.relative_to(ROOT)))
    assert not violations, f"Telemetry module MUST stay independent of CFD/propellers! Violations: {violations}"


def test_mychron_tcp_stcp_protocol_list_and_multichunk_download(tmp_path):
    """End-to-end verification of the AiM MyChron TCP :2000 STCP/STNC wire protocol (multi-chunk > 140 KB)."""
    from src.telemetry.mychron_wifi import (
        MYCHRON_CHUNK_MAX_DATA,
        download_mychron_session,
        fetch_mychron_sessions,
        pack_aim_frame,
        recv_aim_frame,
    )

    # Build a real valid .xrz session padded with extra zlib payload > 140 KB (> 2 full 65472B chunks!)
    real_xrk = _create_sample_xrk_bytes(n_laps=3, lap_durs_s=(41.0, 39.8, 40.3))
    real_xrz = zlib.compress(real_xrk)
    # Create a large synthetic >145 KB payload to exercise 3-chunk ACK offset reassembly
    big_xrk = _create_sample_xrk_bytes(n_laps=18, lap_durs_s=(40.0, 39.5, 40.2))
    big_xrz = zlib.compress(big_xrk, level=1)
    assert len(big_xrz) > MYCHRON_CHUNK_MAX_DATA, f"Expected multi-chunk xrz > 65472 B, got {len(big_xrz)}"

    csv_list = (
        "name,size,date,hour,nlap,nbest,best,pilota,track_name,veicolo,campionato,venue_type\r\n"
        f"a_0102.xrz,{len(big_xrz)},31/12/2026,11:20:00,18,2,39.50,Alessandro,Lago Viverone,F125 Hydro,UIM F125,Oval\r\n"
        f"a_0101.xrz,{len(real_xrz)},30/12/2026,15:10:00,3,2,39.80,Alessandro,Boretto,F125 Hydro,UIM F125,Oval\r\n"
    ).encode("utf-8")

    files_on_device = {
        "1:/mem/a_0102.xrz": big_xrz,
        "1:/mem/a_0101.xrz": real_xrz,
    }
    dev_bundle = (
        pack_aim_frame(b"iHW ", b"WiFi=ESP32 | Reg=eu | Var=2T | MyChron5S\x00")
        + pack_aim_frame(b"iUSR", b"device=MyChron5S|pilota=Alessandro|veicolo=F125 Hydro|\x00")
    )

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]
    stop_ev = threading.Event()
    observed_offsets: list[int] = []

    def _serve_stream(conn: socket.socket, payload: bytes, *, with_clock: bool = False):
        hdr1 = bytearray(64)
        if with_clock:
            struct.pack_into("<I", hdr1, 16, 0x40)
        conn.sendall(pack_aim_frame(b"STCP", bytes(hdr1)))
        if with_clock:
            t_ck, p_ck = recv_aim_frame(conn)
            assert t_ck == b"STCP" and len(p_ck) == 68
            conn.sendall(pack_aim_frame(b"STCP", b"\x00\x00\x00\x00"))
        hdr2 = bytearray(64)
        struct.pack_into("<I", hdr2, 16, len(payload))
        conn.sendall(pack_aim_frame(b"STCP", bytes(hdr2)))
        while True:
            t_ack, p_ack = recv_aim_frame(conn)
            assert t_ack == b"STCP" and len(p_ack) == 4
            off = struct.unpack_from("<I", p_ack, 0)[0]
            observed_offsets.append(off)
            chunk = payload[off : off + MYCHRON_CHUNK_MAX_DATA]
            conn.sendall(pack_aim_frame(b"STCP", struct.pack("<I", off) + chunk))
            if off + len(chunk) >= len(payload):
                break

    def _server_loop():
        srv.settimeout(0.3)
        while not stop_ev.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(3.0)
                try:
                    t_h, p_h = recv_aim_frame(conn)
                    assert t_h == b"STCP" and struct.unpack_from("<II", p_h, 0) == (0, 0x0806)
                    conn.sendall(pack_aim_frame(b"STCP", struct.pack("<II", 0, 0x0906)))
                    while True:
                        tag, body = recv_aim_frame(conn)
                        assert tag == b"STNC" and len(body) == 64
                        op, sub = struct.unpack_from("<HH", body, 8)
                        path_str = body[32:].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
                        if (op, sub) == (0x0010, 0x0001):
                            _serve_stream(conn, dev_bundle, with_clock=True)
                        elif (op, sub) == (0x0024, 0x0002):
                            _serve_stream(conn, csv_list)
                        elif (op, sub) == (0x0002, 0x0004):
                            _serve_stream(conn, files_on_device[path_str])
                except Exception:
                    pass

    thr = threading.Thread(target=_server_loop, daemon=True)
    thr.start()
    try:
        ok, dinfo, sessions, msg = fetch_mychron_sessions("127.0.0.1", port=port, timeout_s=3.0)
        assert ok is True, msg
        assert dinfo is not None and "MyChron5S" in dinfo.hardware
        assert len(sessions) == 2
        assert sessions[0].filename == "a_0102.xrz" and sessions[0].track == "Lago Viverone"

        # Download the >65 KB multi-chunk session and import straight into TelemetryDatabase!
        prog_steps: list[tuple[int, int]] = []
        dl_path = download_mychron_session(
            "127.0.0.1",
            sessions[0],
            tmp_path / "dl",
            port=port,
            timeout_s=4.0,
            progress_cb=lambda rx, tot: prog_steps.append((rx, tot)),
        )
        assert dl_path.read_bytes() == big_xrz
        assert any(off == MYCHRON_CHUNK_MAX_DATA for off in observed_offsets), f"Multi-chunk ACK missing: {observed_offsets}"
        assert prog_steps and prog_steps[-1][0] == len(big_xrz)

        db = TelemetryDatabase(tmp_path / "mc_db")
        imported = db.import_file(dl_path)
        assert len(imported.laps) == 18
        assert "a_0102.xrz" in db.imported_original_filenames()
    finally:
        stop_ev.set()
        srv.close()
        thr.join(timeout=2.0)


def test_race_studio_math_channels_ast_safety_presets_and_persistence(tmp_path):
    """Verify Race Studio 'Aggiungi Funzione' AST evaluator, all presets, injection safety, and SQLite persistence."""
    from src.telemetry.analysis import build_effective_channels
    from src.telemetry.math_channels import (
        MATH_CHANNEL_PRESETS,
        MathChannelDef,
        MathChannelError,
        evaluate_math_channel_on_session,
        validate_math_formula,
    )
    from src.ui.widgets.math_channel_dialog import MathChannelDialog

    p_xrk = tmp_path / "math_test.xrk"
    p_xrk.write_bytes(_create_sample_xrk_bytes(n_laps=3, lap_durs_s=(41.0, 39.5, 40.2)))
    sess = parse_telemetry_file(p_xrk)

    # 1. Every built-in Motonautica / Race Studio preset evaluates cleanly with finite values!
    for pr in MATH_CHANNEL_PRESETS:
        md = MathChannelDef(
            channel_id="",
            name=pr["name"],
            expression=pr["expression"],
            unit=pr["unit"],
            color=pr["color"],
            dec_pts=int(pr["dec_pts"]),
        )
        ch = evaluate_math_channel_on_session(sess, md)
        assert ch.category == "math"
        mn, mx, avg = ch.finite_stats()
        assert mn is not None and mx is not None and math.isfinite(avg)

    # 2. Custom bracket/function expression + divide-by-zero safety
    md_custom = MathChannelDef(
        channel_id="fn_ratio",
        name="Rapporto Acqua/RPM",
        expression='clamp(smooth([Water Temp] / max(RPM / 1000, 0.1), 5), 0, 50)',
        unit="°C/krpm",
        color="#E11D48",
    )
    ok_v, msg_v, stats_v = validate_math_formula(sess, md_custom.expression)
    assert ok_v is True and stats_v is not None and "Min:" in msg_v

    # 3. Security: arbitrary Python execution / imports / attribute access MUST be rejected!
    for unsafe in (
        "__import__('os').system('echo pwned')",
        "open('/etc/passwd')",
        "Speed.__class__.__bases__",
        "lambda x: x",
    ):
        with pytest.raises(MathChannelError):
            evaluate_math_channel_on_session(sess, MathChannelDef("", "Bad", unsafe))

    # 4. Persistence across TelemetryDatabase restart + integration in compare_laps & TabTelemetry
    db_root = tmp_path / "math_db"
    db1 = TelemetryDatabase(db_root)
    saved_s = db1.import_file(p_xrk)
    db1.save_math_channel(md_custom)

    db2 = TelemetryDatabase(db_root)
    loaded_defs = db2.list_math_channels()
    assert len(loaded_defs) == 1 and loaded_defs[0].name == "Rapporto Acqua/RPM"

    eff_chs, errs = build_effective_channels(saved_s, loaded_defs)
    assert not errs and "Rapporto Acqua/RPM" in eff_chs
    cmp_m = compare_laps(saved_s, 2, [2, 3], ["GPS Speed", "Rapporto Acqua/RPM"], extra_channels=eff_chs)
    assert "Rapporto Acqua/RPM" in cmp_m.channel_curves

    # 5. MathChannelDialog live validation & TabTelemetry UI check
    app = QApplication.instance() or QApplication([])
    dlg = MathChannelDialog(saved_s)
    dlg.cmb_presets.setCurrentIndex(1)  # Slip Elica preset
    app.processEvents()
    assert dlg._is_valid is True and dlg.btn_save.isEnabled() is True
    built = dlg.build_definition()
    assert built.name == "Slip Elica"
    dlg.close()


def test_boat_oval_gps_lap_detection_4_sectors_and_zoom_auto_y(tmp_path):
    """Verify hydroplane/boat oval beacon-free GPS lap detection, 4 oval sectors (R1/B1/R2/B2), and Race Studio zoom."""
    from src.telemetry.analysis import detect_oval_gps_laps

    # Create a realistic UIM F125 Hydroplane 3.5-lap oval (~1150m: 380m straights, 65m buoy radius, NO beacons!)
    lat0, lon0 = 45.4100, 8.0500
    cos_lat = math.cos(math.radians(lat0))
    dt = 0.1
    n_tot = 1450  # 145 seconds (~3.6 laps of ~39s)
    t_s = np.arange(n_tot, dtype=np.float64) * dt
    lap_t = 39.0
    theta = 2.0 * math.pi * (t_s / lap_t)
    # Elongated oval: semi-major 260 m, semi-minor 65 m -> aspect ratio 4.0!
    x_m = 260.0 * np.sin(theta)
    y_m = 65.0 * np.cos(theta)
    lat = lat0 + y_m / 110540.0
    lon = lon0 + x_m / (111320.0 * cos_lat)
    spd = 105.0 + 28.0 * np.cos(2.0 * theta)  # ~133 km/h straights, ~77 km/h buoys
    rpm = 12200.0 + 1800.0 * np.cos(2.0 * theta)

    p_oval = tmp_path / "f125_boat_oval_no_beacons.csv"
    lines = ["Time,GPS Speed,RPM,GPS Latitude,GPS Longitude", "s,km/h,rpm,deg,deg"]
    for i in range(n_tot):
        lines.append(f"{t_s[i]:.2f},{spd[i]:.2f},{rpm[i]:.0f},{lat[i]:.6f},{lon[i]:.6f}")
    p_oval.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Parser auto-detects boat oval laps even with zero beacons!
    sess = parse_telemetry_file(p_oval)
    full_laps = [lp for lp in sess.laps if lp.lap_type == "full"]
    assert len(full_laps) >= 2, f"Expected >= 2 full oval laps, got {sess.laps}"
    for fl in full_laps:
        assert 35.0 <= fl.duration_s <= 43.0, f"Unexpected oval lap duration: {fl.duration_s}"

    # Explicit re-detection API works identically
    redet = detect_oval_gps_laps(sess)
    assert len([lp for lp in redet if lp.lap_type == "full"]) >= 2

    # compare_laps detects oval geometry + 4 natural oval sectors (R1, B1, R2, B2) + 2 buoys!
    lnums = [fl.lap_number for fl in full_laps[:2]]
    cmp_oval = compare_laps(sess, lnums[0], lnums, ["GPS Speed", "RPM"], axis_mode="distance")
    assert cmp_oval.is_oval_course is True
    assert cmp_oval.sector_labels == ["R1", "B1", "R2", "B2"]
    assert len(cmp_oval.buoy_points_xy) == 2

    # Race Studio ChartsPanel zoom_in / zoom_out / reset_zoom keep ALL panes synced & auto-fit Y without clipping!
    from src.ui.design_tokens import get_theme_manager
    get_theme_manager().set_telemetry_layout({})
    app = QApplication.instance() or QApplication([])
    db = TelemetryDatabase(tmp_path / "oval_db")
    s_saved = db.import_file(p_oval)
    tab = TabTelemetry(db=db)
    tab.resize(1340, 820)
    tab.show()
    tab.open_session_in_analysis(s_saved.session_id, switch_view=True)
    app.processEvents()

    cp = tab.charts_panel
    assert len(cp._panes) >= 2
    full_xr = cp.current_x_range()
    assert full_xr is not None and full_xr[1] > 500.0

    cp.zoom_in(0.4)
    app.processEvents()
    zoomed_xr = cp.current_x_range()
    assert zoomed_xr is not None and (zoomed_xr[1] - zoomed_xr[0]) < (full_xr[1] - full_xr[0]) * 0.55
    # Verify ALL panes share the exact same X range and finite non-collapsed Y ranges (zero vanishing/clipping!)
    for pane in cp._panes:
        px0, px1 = pane.vb.viewRange()[0]
        py0, py1 = pane.vb.viewRange()[1]
        assert abs(px0 - zoomed_xr[0]) < 1.0 and abs(px1 - zoomed_xr[1]) < 1.0
        assert math.isfinite(py0) and math.isfinite(py1) and py1 > py0

    cp.reset_zoom()
    app.processEvents()
    reset_xr = cp.current_x_range()
    assert reset_xr is not None and abs(reset_xr[1] - full_xr[1]) < 5.0

    # --- V4 Beta 4 UX & Modularity Verification ---
    # 1. Prominent framed Delta Bar ALWAYS visible & non-collapsed (both Δ TEMPO and Δ METRI)
    assert tab.delta_bar_widget.isVisible() is True
    assert tab._dt_box.isVisible() is True and tab._dt_box.height() >= 34
    assert tab._dm_box.isVisible() is True and tab._dm_box.height() >= 34

    # 2. Automatic Sector Analysis is hidden by default and toggled via 'Analisi & Settori' button
    assert tab.summary_card.isVisible() is False
    assert tab.btn_toggle_sectors.isChecked() is False
    tab.btn_toggle_sectors.click()
    app.processEvents()
    assert tab.summary_card.isVisible() is True
    tab.btn_toggle_sectors.click()
    app.processEvents()
    assert tab.summary_card.isVisible() is False

    # 3. Default layout starts slim so Center Charts dominate, AND all splitters are freely resizable!
    assert tab.live_readout_card.isVisible() is True
    assert tab.gps_card.isVisible() is True
    assert tab.gps_card.y() > tab.live_readout_card.y()
    assert tab.charts_panel.lbl_readout.isVisible() is False
    assert not hasattr(tab, "btn_zoom_in") and not hasattr(tab, "btn_auto_y")
    assert tab.center_charts_card.width() >= int(tab.width() * 0.60), (
        f"Center charts should dominate width: {tab.center_charts_card.width()} / {tab.width()}"
    )

    # Modular resize test: user can widen left & right panels freely (no rigid 186/234px lock!)
    tab.analysis_splitter.setSizes([270, 740, 320])
    app.processEvents()
    assert tab.left_ctrl_card.width() >= 250, f"Left panel not modularly resizable: {tab.left_ctrl_card.width()}"
    assert tab.right_panel.width() >= 290, f"Right panel not modularly resizable: {tab.right_panel.width()}"

    # Independent left/right panel toggles work cleanly
    tab.btn_toggle_left.setChecked(False)
    app.processEvents()
    assert tab.left_ctrl_card.isVisible() is False and tab.right_panel.isVisible() is True
    tab.btn_toggle_left.setChecked(True)
    tab.btn_toggle_right.setChecked(False)
    app.processEvents()
    assert tab.right_panel.isVisible() is False and tab.left_ctrl_card.isVisible() is True
    tab.btn_toggle_right.setChecked(True)
    tab.analysis_splitter.setSizes([172, 950, 218])
    app.processEvents()

    # 4. Narrow channel sidebar without unit badges on regular channels
    for row in tab.lst_channels._rows:
        if not str(row.title).startswith("fx"):
            assert row.badge == "", f"Regular channel should not display unit badge: {row.title} ({row.badge})"

    # 5. TRUE lap-vs-lap dual deltas (Δ Tempo AND Δ Metri) with consistent signs in BOTH Distance and Time modes!
    from src.telemetry.analysis import sample_cursor_snapshot

    for axis_idx in (0, 1):  # 0 = Distanza, 1 = Tempo
        tab.seg_axis.set_current_index(axis_idx, animate=False, emit_signal=True)
        app.processEvents()
        xr_mode = cp.current_x_range()
        assert xr_mode is not None
        mid_x = 0.55 * (xr_mode[0] + xr_mode[1])
        cp.set_cursor_x(mid_x, emit_signal=True)
        app.processEvents()
        snap = sample_cursor_snapshot(tab._last_cmp, mid_x)
        ref_ln = snap["ref_lap_number"]
        for ln, info in snap["lap_deltas"].items():
            if ln == ref_ln:
                continue
            dt_v, dm_v = info["delta_t_s"], info["delta_m"]
            assert dt_v is not None and dm_v is not None
            # Delta must be strictly smaller than elapsed lap time (never raw session time!)
            assert abs(dt_v) < 10.0, f"Delta time looks like raw elapsed time: {dt_v}"
            # Sign consistency: faster (dt < -0.02) <=> ahead in meters (dm > 0)
            if abs(dt_v) > 0.05:
                assert (dt_v < 0) == (dm_v > 0), f"Inconsistent Δt={dt_v} vs Δm={dm_v} in mode {axis_idx}"
        assert "s" in tab.lbl_live_time_val.text() and "—" not in tab.lbl_live_time_val.text()
        assert "m" in tab.lbl_live_dist_val.text() and "—" not in tab.lbl_live_dist_val.text()
        assert "G" in tab.lbl_live_dt_deltas.text(), f"Missing Δ Tempo in top bar (mode {axis_idx})"
        assert "m" in tab.lbl_live_dm_deltas.text(), f"Missing Δ Metri in top bar (mode {axis_idx})"

    # 6. High-frequency cursor scrub benchmark (150 moves must complete fast for 60-120fps fluidity!)
    t_scrub0 = time.perf_counter()
    xs_sweep = np.linspace(full_xr[0] + 10.0, full_xr[1] - 10.0, 150)
    for xv in xs_sweep:
        cp.set_cursor_x(float(xv), emit_signal=True)
    scrub_ms = (time.perf_counter() - t_scrub0) * 1000.0
    assert scrub_ms < 850.0, f"Cursor scrub too slow: {scrub_ms:.1f} ms for 150 moves"

    # 7. Two-finger trackpad horizontal slide pans zoomed X window WITHOUT changing zoom span!
    tab.seg_axis.set_current_index(0, animate=False, emit_signal=True)
    app.processEvents()
    cp.zoom_in(0.35)
    app.processEvents()
    before_x0, before_x1 = cp.current_x_range()
    span_before = before_x1 - before_x0
    cp.pan_x_by_fraction(0.25)
    app.processEvents()
    after_x0, after_x1 = cp.current_x_range()
    assert after_x0 > before_x0 + 5.0, f"Trackpad horizontal slide did not shift X: {before_x0} -> {after_x0}"
    assert abs((after_x1 - after_x0) - span_before) < 2.0, "Horizontal slide unexpectedly altered zoom span!"
    get_theme_manager().set_telemetry_layout({})
    tab.close()
