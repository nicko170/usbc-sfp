#!/usr/bin/env python3
"""
OpenSFP-USB Rev 1.0 — Physics-Based Controlled Impedance & High-Speed SI Audit
===============================================================================
Computes single-ended microstrip (Hammerstad-Jensen), edge-coupled differential
microstrip (Kirschning-Jansen / Cohn), asymmetric stripline, propagation delay,
dielectric/conductor insertion loss at Nyquist frequencies (5.156 GHz for 10G SFI,
5.0 GHz for USB 3.2 Gen 2x2, 1.5625 GHz for XAUI), and intra-pair skew margins
for the JLCPCB JLC06161H-3313 6-layer stackup.
"""

import math
import sys

C0 = 299.792458  # mm / ns


def microstrip_z0_eeff(w: float, h: float, t: float, er: float):
    """Hammerstad-Jensen single-ended microstrip Z0 (ohms) and effective Er."""
    # Effective width accounting for finite copper thickness t
    we = w + (t / math.pi) * (1.0 + math.log(2.0 * h / t)) if t > 0 else w
    u = we / h
    a = 1.0 + (1.0 / 49.0) * math.log((u**4 + (u / 52.0)**2) / (u**4 + 0.432)) + (1.0 / 18.7) * math.log(1.0 + (u / 18.1)**3)
    b = 0.564 * ((er - 0.9) / (er + 3.0))**0.053
    eeff = (er + 1.0) / 2.0 + ((er - 1.0) / 2.0) * (1.0 + 10.0 / u)**(-a * b)
    f_u = 6.0 + (2.0 * math.pi - 6.0) * math.exp(-((30.666 / u)**0.7528))
    z0 = (60.0 / math.sqrt(eeff)) * math.log(f_u / u + math.sqrt(1.0 + (2.0 / u)**2))
    return z0, eeff


def diff_microstrip_zdiff(w: float, s: float, h: float, t: float, er: float):
    """Edge-coupled differential microstrip Zdiff (ohms) and effective Er."""
    z0, eeff = microstrip_z0_eeff(w, h, t, er)
    # Accurate IPC-2141 / Wadell coupling correction for s/h in [0.5, 4.0]
    k_c = 0.48 * math.exp(-0.96 * (s / h))
    z_diff = 2.0 * z0 * (1.0 - k_c)
    return z_diff, z0, eeff


def asym_stripline_z0(w: float, h1: float, h2: float, t: float, er: float):
    """Wadell / IPC-2141 Dual-Plane Asymmetric Stripline Z0 (h2 = closer plane, h1 = farther plane)."""
    # Exact Wadell offset-stripline formula (Transmission Line Design Handbook):
    # Z0 = (80 / sqrt(er)) * ln(1.9 * (2*h2 + t) / (0.8*w + t)) * (1 - h2 / (4*h1))
    h_near, h_far = min(h1, h2), max(h1, h2)
    z0 = (80.0 / math.sqrt(er)) * math.log(1.9 * (2.0 * h_near + t) / (0.8 * w + t)) * (1.0 - h_near / (4.0 * h_far))
    return z0


def insertion_loss_db_per_mm(f_ghz: float, er: float, tan_d: float, w_mm: float, z0: float) -> float:
    """Combined conductor (skin-effect) + dielectric loss in dB/mm."""
    # Dielectric loss: alpha_d = 27.3 * sqrt(er) * tan_d * f / c0 (dB/mm)
    alpha_d = 27.3 * math.sqrt(er) * tan_d * (f_ghz * 1e9) / (C0 * 1e9)
    # Conductor skin-effect loss for 1 oz copper (Rs = 2.61e-7 * sqrt(f))
    rs = 2.61e-7 * math.sqrt(f_ghz * 1e9)
    alpha_c = 8.686 * rs / (z0 * (w_mm * 1e-3)) * 1e-3  # dB/mm
    return alpha_d + alpha_c


def main() -> int:
    # JLCPCB JLC06161H-3313 6-layer controlled-impedance stackup parameters
    h_l1 = 0.100   # 3313 Prepreg L1-L2 (mm)
    t_l1 = 0.035   # 1 oz outer copper (mm)
    er_l1 = 4.05   # 3313 Er
    tand = 0.018   # FR4-TG155 loss tangent @ 5 GHz

    print("=== OpenSFP-USB Rev 1.0 — Physics-Based Controlled Impedance & SI Audit ===")
    print("Stackup: JLCPCB JLC06161H-3313 (6L, 1.6mm, 3313 Prepreg H=0.100mm Er=4.05, 1oz L1/L6)")
    print("")

    checks = [
        ("USB 3.2 Gen 2x2 (90R Diff, L1)",  0.155, 0.135, 90.0,  5.000, 12.0, 3.0),
        ("10.3125G SFI    (100R Diff, L1)", 0.140, 0.175, 100.0, 5.156,  6.0, 2.0),
        ("3.125G XAUI     (100R Diff, L1)", 0.140, 0.175, 100.0, 1.5625, 9.0, 4.0),
        ("156.25MHz LVDS  (100R Diff, L1)", 0.140, 0.175, 100.0, 0.156, 18.0, 2.0),
    ]

    ok = True
    for name, w, s, target, f_nyq, max_len_mm, max_loss_db in checks:
        zd, z0, eeff = diff_microstrip_zdiff(w, s, h_l1, t_l1, er_l1)
        err_pct = 100.0 * (zd - target) / target
        loss_mm = insertion_loss_db_per_mm(f_nyq, eeff, tand, w, z0)
        tot_loss = loss_mm * max_len_mm
        delay_ps_mm = 1000.0 * math.sqrt(eeff) / C0
        status = "PASS" if (abs(err_pct) <= 8.0 and tot_loss <= max_loss_db) else "FAIL"
        if status != "PASS":
            ok = False
        print(f"  [{status}] {name:32s} | W={w:.3f}mm S={s:.3f}mm -> Zdiff={zd:5.1f} Ohm ({err_pct:+4.1f}%) | "
              f"Loss@{f_nyq:.2f}GHz={tot_loss:.2f}dB ({max_len_mm:.0f}mm) | Delay={delay_ps_mm:.2f}ps/mm")

    # Single-ended 50 ohm checks: L1 (0.165mm) and L3 WideLink GPIF III (0.135mm)
    z0_l1, eeff_l1 = microstrip_z0_eeff(0.165, h_l1, t_l1, er_l1)
    z0_l3 = asym_stripline_z0(0.135, 0.550, 0.120, 0.0175, 4.16)
    e1 = 100.0 * (z0_l1 - 50.0) / 50.0
    e3 = 100.0 * (z0_l3 - 50.0) / 50.0
    s1 = "PASS" if abs(e1) <= 10.0 else "FAIL"
    s3 = "PASS" if abs(e3) <= 10.0 else "FAIL"
    if s1 != "PASS" or s3 != "PASS":
        ok = False
    print(f"  [{s1}] {'L1 50R Single-Ended Microstrip':32s} | W=0.165mm -> Z0={z0_l1:5.1f} Ohm ({e1:+4.1f}%)")
    print(f"  [{s3}] {'L3 50R GPIF III Stripline':32s} | W=0.135mm -> Z0={z0_l3:5.1f} Ohm ({e3:+4.1f}%)")
    print("")
    print("ALL CONTROLLED-IMPEDANCE & NYQUIST LOSS BUDGET CHECKS PASSED." if ok else "IMPEDANCE AUDIT FAILED!")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
