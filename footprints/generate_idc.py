#!/usr/bin/env python3
"""Generate KiCad footprints for planar interdigitated capacitors (IDC).

The IDC is used here as a soil-moisture sensor driven by an FDC2114
capacitance-to-digital converter (see docs/idc.md). This script emits a
parameterized .kicad_mod with two interleaved comb electrodes on F.Cu and an
optional full-area driven shield on B.Cu.

Soldermask exclusion over the IDC area is intentionally NOT handled here; do it
on the board with a mask-disabled zone.

Example (the footprint referenced by the schematic):

    python3 generate_idc.py \\
        --finger-width 0.4 --gap 0.4 --finger-length 40 --finger-pairs 8 \\
        --shielded --output-dir idc_sensor.pretty
"""

import argparse
import math
import os
import uuid

KICAD_VERSION = "20260206"
GENERATOR = "generate_idc.py"

# Standard line/text widths (mm)
SILK_WIDTH = 0.12
FAB_WIDTH = 0.1
CRTYD_WIDTH = 0.05
COURTYARD_CLEARANCE = 0.5
SILK_CLEARANCE = 0.15
FONT_SIZE = 1.0
FONT_THICK = 0.15


def uid():
    return str(uuid.uuid4())


def fnum(v):
    """Format a float the way KiCad does: trim trailing zeros, no '-0'."""
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    if s in ("", "-0"):
        s = "0"
    return s


def fp_line(x1, y1, x2, y2, width, layer):
    return f"""\t(fp_line
\t\t(start {fnum(x1)} {fnum(y1)})
\t\t(end {fnum(x2)} {fnum(y2)})
\t\t(stroke
\t\t\t(width {fnum(width)})
\t\t\t(type solid)
\t\t)
\t\t(layer "{layer}")
\t\t(uuid "{uid()}")
\t)"""


def fp_rect(x1, y1, x2, y2, width, layer, fill=False):
    fill_s = "yes" if fill else "no"
    return f"""\t(fp_rect
\t\t(start {fnum(x1)} {fnum(y1)})
\t\t(end {fnum(x2)} {fnum(y2)})
\t\t(stroke
\t\t\t(width {fnum(width)})
\t\t\t(type solid)
\t\t)
\t\t(fill {fill_s})
\t\t(layer "{layer}")
\t\t(uuid "{uid()}")
\t)"""


def pad(number, x, y, w, h, layers):
    layer_s = " ".join(f'"{l}"' for l in layers)
    return f"""\t(pad "{number}" smd rect
\t\t(at {fnum(x)} {fnum(y)})
\t\t(size {fnum(w)} {fnum(h)})
\t\t(layers {layer_s})
\t\t(uuid "{uid()}")
\t)"""


def fp_text_property(name, value, x, y, layer, hide=False):
    hide_s = "\n\t\t(hide yes)" if hide else ""
    return f"""\t(property "{name}" "{value}"
\t\t(at {fnum(x)} {fnum(y)} 0)
\t\t(unlocked yes)
\t\t(layer "{layer}"){hide_s}
\t\t(uuid "{uid()}")
\t\t(effects
\t\t\t(font
\t\t\t\t(size {fnum(FONT_SIZE)} {fnum(FONT_SIZE)})
\t\t\t\t(thickness {fnum(FONT_THICK)})
\t\t\t)
\t\t)
\t)"""


def fp_text_ref_value(kind, text, x, y, layer):
    return f"""\t(fp_text {kind} "{text}"
\t\t(at {fnum(x)} {fnum(y)} 0)
\t\t(layer "{layer}")
\t\t(uuid "{uid()}")
\t\t(effects
\t\t\t(font
\t\t\t\t(size {fnum(FONT_SIZE)} {fnum(FONT_SIZE)})
\t\t\t\t(thickness {fnum(FONT_THICK)})
\t\t\t)
\t\t)
\t)"""


def build_footprint(W, G, L, N, shielded, name, end_gap, bus_w, sharp=False):
    """Return the .kicad_mod text for the given IDC geometry.

    Origin is the center of the finger array. A (pad 1) fingers hang from the
    top bus; B (pad 2) fingers rise from the bottom bus; adjacent fingers are
    opposite electrodes and run parallel over the full length L.

    The inter-finger (side) gap G, the tip-to-opposite-bus end gap, and the bus
    trace width are independent: short/fat finger arrays need a small end gap
    and bus so a wide-pitch comb still fits a short overall length.
    """
    n_fingers = 2 * N
    fw = n_fingers * W + (n_fingers - 1) * G  # total finger-array width

    # Inner edges of the two buses. The bus-to-bus inner spacing is
    # L + 2*end_gap so that, after leaving the end gap between every finger tip
    # and the opposite bus, the fingers still overlap (run parallel) over the
    # full length L.
    busA_inner = -(L / 2 + end_gap)
    busB_inner = L / 2 + end_gap
    busA_y = busA_inner - bus_w / 2     # top bus centerline (electrode A)
    busB_y = busB_inner + bus_w / 2     # bottom bus centerline (electrode B)

    # fp_line ends are rounded and extend W/2 past the endpoint, so pull each
    # finger endpoint back by W/2 to land the copper tip exactly end_gap from
    # the opposite bus.
    a_tip = busB_inner - end_gap - W / 2     # = L/2 - W/2
    b_tip = busA_inner + end_gap + W / 2     # = -L/2 + W/2

    # Connection pads sit on the bus: height tracks the bus thickness (so a thin
    # bus is never overshot, keeping the envelope exact), width clamped to a
    # routable 1-3 mm.
    pad_h = bus_w
    pad_w = max(1.0, min(bus_w, 3.0))

    elements = []

    # Fingers and buses are drawn either as rounded-cap lines (default) or, with
    # `sharp`, as sharp-cornered filled copper rectangles.
    FILL_STROKE = 0.05

    def finger(xc, root_y, line_tip, rect_tip):
        if sharp:
            # Rect spans from the bus centerline (overlapping the bus so the
            # copper merges) to the exact copper tip -- no round-cap correction.
            return fp_rect(xc - W / 2, root_y, xc + W / 2, rect_tip,
                           FILL_STROKE, "F.Cu", fill=True)
        return fp_line(xc, root_y, xc, line_tip, W, "F.Cu")

    # --- Fingers ---
    for i in range(n_fingers):
        xc = -fw / 2 + W / 2 + i * (W + G)
        if i % 2 == 0:
            # A finger: hangs from the top bus, tip end_gap above the bottom bus.
            line_root = busA_inner if not sharp else busA_y
            elements.append(finger(xc, line_root, a_tip, L / 2))
        else:
            # B finger: rises from the bottom bus, tip end_gap below the top bus.
            line_root = busB_inner if not sharp else busB_y
            elements.append(finger(xc, line_root, b_tip, -L / 2))

    # --- Buses (full-width horizontal traces) ---
    if sharp:
        elements.append(fp_rect(-fw / 2, busA_y - bus_w / 2, fw / 2,
                                busA_y + bus_w / 2, FILL_STROKE, "F.Cu", fill=True))
        elements.append(fp_rect(-fw / 2, busB_y - bus_w / 2, fw / 2,
                                busB_y + bus_w / 2, FILL_STROKE, "F.Cu", fill=True))
    else:
        elements.append(fp_line(-fw / 2, busA_y, fw / 2, busA_y, bus_w, "F.Cu"))
        elements.append(fp_line(-fw / 2, busB_y, fw / 2, busB_y, bus_w, "F.Cu"))

    # --- Electrode pads, overlapping the buses so copper merges ---
    elements.append(pad("1", 0, busA_y, pad_w, pad_h, ["F.Cu", "F.Mask"]))
    elements.append(pad("2", 0, busB_y, pad_w, pad_h, ["F.Cu", "F.Mask"]))

    # --- Optional full-area back shield (one big B.Cu pad) ---
    if shielded:
        shield_w = fw
        shield_h = (busB_y - busA_y) + bus_w
        elements.append(pad("3", 0, 0, shield_w, shield_h, ["B.Cu", "B.Mask"]))

    # Overall copper extents (fingers + buses + pads) for silk/fab/courtyard.
    # Round-cap lines extend bus_w/2 (x) and W/2 (y) past their endpoints;
    # sharp filled rects do not.
    bb_x = fw / 2 + (0.0 if sharp else bus_w / 2)
    bb_y = max(busB_inner + bus_w,                            # bus outer edge
               abs(busA_y) + pad_h / 2,                       # connection pad
               0.0 if sharp else (L / 2 + end_gap) + W / 2)   # finger root cap

    # --- Courtyard ---
    cx = bb_x + COURTYARD_CLEARANCE
    cy = bb_y + COURTYARD_CLEARANCE
    elements.append(fp_rect(-cx, -cy, cx, cy, CRTYD_WIDTH, "F.CrtYd"))

    # --- Fab outline ---
    elements.append(fp_rect(-bb_x, -bb_y, bb_x, bb_y, FAB_WIDTH, "F.Fab"))

    # --- Silk outline + pin-1 marker ---
    sx = bb_x + SILK_CLEARANCE
    sy = bb_y + SILK_CLEARANCE
    elements.append(fp_rect(-sx, -sy, sx, sy, SILK_WIDTH, "F.SilkS"))
    # Pin-1 marker: short tick at the top-left corner (electrode A side).
    elements.append(fp_line(-sx, -sy - 0.4, -sx, -sy, SILK_WIDTH, "F.SilkS"))

    # --- Reference / value text ---
    ref_y = -sy - 1.0
    val_y = sy + 1.0
    descr = (
        f"Interdigitated capacitor soil-moisture sensor, "
        f"W={fnum(W)}mm G={fnum(G)}mm L={fnum(L)}mm, {N} finger pairs, "
        f"{fnum(fw)}x{fnum(2 * bb_y)}mm"
        + (", driven back shield" if shielded else "")
    )
    tags = "IDC interdigitated capacitor sensor FDC2114 soil moisture"

    header = f"""(footprint "{name}"
\t(version {KICAD_VERSION})
\t(generator "{GENERATOR}")
\t(generator_version "10.0")
\t(layer "F.Cu")
\t(descr "{descr}")
\t(tags "{tags}")
{fp_text_property("Reference", "REF**", 0, ref_y, "F.SilkS")}
{fp_text_property("Value", name, 0, val_y, "F.Fab")}
{fp_text_property("Description", descr, 0, 0, "F.Fab", hide=True)}
\t(attr smd)"""

    ref_text = fp_text_ref_value("user", "${REFERENCE}", 0, ref_y, "F.Fab")

    body = "\n".join(elements + [ref_text])
    return header + "\n" + body + "\n)\n"


def auto_name(W, G, L, N, shielded):
    def code(v):
        return fnum(v * 10)
    base = f"IDC_{code(W)}x{code(G)}x{fnum(L)}_{N}f"
    return base + ("_shielded" if shielded else "")


def _agm(a, b):
    """Arithmetic-geometric mean of a and b."""
    for _ in range(60):
        a, b = (a + b) / 2.0, math.sqrt(a * b)
        if abs(a - b) < 1e-15:
            break
    return (a + b) / 2.0


def _k_over_kp(k):
    """K(k) / K(k') via the AGM:  K(m) = pi / (2 * AGM(1, sqrt(1-m^2)))."""
    kp = math.sqrt(max(0.0, 1.0 - k * k))
    # K(k)  = pi/(2*AGM(1,kp)),  K(k') = pi/(2*AGM(1,k))
    return _agm(1.0, k) / _agm(1.0, kp)


def estimate_capacitance(W, G, L, N, eps_top, eps_bot):
    """Estimate IDC capacitance (pF) by conformal mapping.

        C = e0 * (eps_top + eps_bot) * (M-1) * L * K(k)/K(k')

    with metallization ratio eta = W/(W+G) and modulus k = sin(pi/2 * eta).
    M = 2N total fingers; L in metres. Accurate to roughly a factor of ~2 for
    real PCBs (fringing, finite layer thickness, finish), so treat as a guide.
    """
    EPS0 = 8.854e-12  # F/m
    M = 2 * N
    eta = W / (W + G)
    k = math.sin(math.pi / 2.0 * eta)
    ratio = _k_over_kp(k)
    C = EPS0 * (eps_top + eps_bot) * (M - 1) * (L * 1e-3) * ratio
    return C * 1e12  # pF


def main():
    p = argparse.ArgumentParser(
        description="Generate a KiCad interdigitated-capacitor footprint.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("--finger-width", type=float, default=0.4,
                   help="finger width W (mm)")
    p.add_argument("--gap", type=float, default=0.4,
                   help="gap between fingers G (mm)")
    p.add_argument("--finger-length", type=float, default=30.0,
                   help="finger / array length L (mm)")
    p.add_argument("--finger-pairs", type=int, default=12,
                   help="number of finger pairs N")
    p.add_argument("--end-gap", type=float, default=None,
                   help="tip-to-opposite-bus gap (mm); defaults to --gap")
    p.add_argument("--bus-width", type=float, default=None,
                   help="bus trace width (mm); defaults to --finger-width")
    p.add_argument("--shielded", action="store_true",
                   help="add a full-area driven shield on B.Cu (pad 3)")
    p.add_argument("--sharp", action="store_true",
                   help="draw fingers/buses as sharp-cornered filled rectangles "
                        "instead of rounded-cap lines")
    p.add_argument("--eps-top", type=float, default=80.0,
                   help="relative permittivity of the sensed medium "
                        "(80 = water @ 25C)")
    p.add_argument("--eps-bot", type=float, default=4.5,
                   help="relative permittivity below the comb (4.5 = FR4)")
    p.add_argument("--name", default=None,
                   help="override the auto-generated footprint name")
    p.add_argument("--output-dir", default="idc_sensor.pretty",
                   help="output .pretty directory")
    args = p.parse_args()

    if args.finger_pairs < 1:
        p.error("--finger-pairs must be >= 1")
    if min(args.finger_width, args.gap, args.finger_length) <= 0:
        p.error("widths and lengths must be positive")

    end_gap = args.end_gap if args.end_gap is not None else args.gap
    bus_w = args.bus_width if args.bus_width is not None else args.finger_width

    name = args.name or auto_name(
        args.finger_width, args.gap, args.finger_length,
        args.finger_pairs, args.shielded)

    text = build_footprint(
        args.finger_width, args.gap, args.finger_length,
        args.finger_pairs, args.shielded, name, end_gap, bus_w, args.sharp)

    os.makedirs(args.output_dir, exist_ok=True)
    out_path = os.path.join(args.output_dir, f"{name}.kicad_mod")
    with open(out_path, "w") as f:
        f.write(text)

    W, G, L, N = (args.finger_width, args.gap,
                  args.finger_length, args.finger_pairs)
    overall_w = 2 * N * W + (2 * N - 1) * G + (0 if args.sharp else bus_w)
    overall_h = L + 2 * end_gap + 2 * bus_w
    c_medium = estimate_capacitance(W, G, L, N, args.eps_top, args.eps_bot)
    c_air = estimate_capacitance(W, G, L, N, 1.0, args.eps_bot)

    print(f"Wrote {out_path}")
    print(f"  {2 * N} fingers, W={W} G={G} L={L} end_gap={end_gap} "
          f"bus={bus_w}" + (", shielded" if args.shielded else ""))
    print(f"  envelope ~{overall_w:.1f} x {overall_h:.1f} mm")
    print(f"  est. C  ~{c_medium:.1f} pF (eps_top={args.eps_top}, "
          f"eps_bot={args.eps_bot})")
    print(f"          ~{c_air:.1f} pF (air over FR4 baseline)")
    print("  [conformal-mapping estimate, ~2x accuracy on real PCB]")


if __name__ == "__main__":
    main()
