#!/usr/bin/env python3
"""Refuse device trees that put too much voltage on a PMIC rail or lack over-current protection.

  tools/check_rails.py BASE.dtb OVERLAY.dtbo [OVERLAY.dtbo ...]

- An overlay must not set a regulator of the base device tree above the base's maximum.
- The base device tree must respect LIMITS (datasheet).
- Every output in OCP that the base uses must have regulator-over-current-protection.
Runs in post-image.sh, so the image build stops. Rule and rail table:
.agents/rules/devicetree-hardware-configuration.md section 5. Exit code: 0 safe, 1 not safe.
"""
import struct
import sys

# compatible of the PMIC, output -> (highest allowed microvolt, what is on the rail)
LIMITS = {"radxa,cubie-a5e": {
    ("x-powers,axp717", "cldo1"): (1890000, "camera receiver, PCIe, HDMI, LVDS, eFuse (schematic v1.2 p17; A527 datasheet 6-1: damage above 2.16 V)"),
    ("x-powers,axp717", "aldo4"): (1890000, "PLL, crystal, AVCC (A527 datasheet 6-1: damage above 2.16 V)"),
}}
# compatible of the PMIC -> outputs with an over-current power-off
# (AXP717 datasheet REG 22H bit 3, AXP8191 datasheet REG 53H bit 2; one bit for all outputs of the PMIC)
A733 = {"x-powers,axp8191": ("aldo", "bldo", "cldo", "dldo", "eldo")}
OCP = {"radxa,cubie-a5e": {"x-powers,axp717": ("aldo", "bldo", "cldo")},
       "radxa,cubie-a7a": A733, "radxa,cubie-a7z": A733}
VOLT = ("regulator-min-microvolt", "regulator-max-microvolt")


def parse(path):
    """{node path: {property: bytes}}"""
    b = open(path, "rb").read()
    if b[:4] != b"\xd0\r\xfe\xed":
        raise ValueError(f"{path}: not a device tree blob")
    p, strings = struct.unpack(">II", b[8:16])
    names, out = [], {}
    while True:
        tok = struct.unpack(">I", b[p:p + 4])[0]
        p += 4
        if tok == 1:
            e = b.index(b"\0", p)
            names.append(b[p:e].decode())
            out["/".join(names) or "/"] = {}
            p = (e + 4) & ~3
        elif tok == 2:
            names.pop()
        elif tok == 3:
            n, s = struct.unpack(">II", b[p:p + 8])
            s += strings
            out["/".join(names) or "/"][b[s:b.index(b"\0", s)].decode()] = b[p + 8:p + 8 + n]
            p = (p + 8 + n + 3) & ~3
        elif tok == 9:
            return out


def text(v):
    return v.rstrip(b"\0").decode().split("\0")


def volts(props):
    return [struct.unpack(">I", props[k])[0] for k in VOLT if k in props]


def check_base(name, base):
    bad = []
    for board in text(base["/"].get("compatible", b"")):
        for (pmic, out), (limit, what) in LIMITS.get(board, {}).items():
            nodes = [p for p in base if p.endswith("/regulators/" + out)
                     and pmic in text(base[p.rsplit("/", 2)[0]].get("compatible", b""))]
            if len(nodes) != 1:
                bad.append(f"{name}: {pmic} {out} not found, cannot check {what}")
            for p in nodes:
                if not volts(base[p]):
                    bad.append(f"{name}: {out} has no voltage limits. On this rail: {what}")
                bad += [f"{name}: {out} set to {v/1e6} V, limit {limit/1e6} V. On this rail: {what}"
                        for v in volts(base[p]) if v > limit]
        for pmic, outs in OCP.get(board, {}).items():
            used = []
            for p, props in base.items():
                parent, _, out = p.rpartition("/regulators/")
                if (out.startswith(outs) and volts(props)
                        and pmic in text(base.get(parent, {}).get("compatible", b""))):
                    used.append(out)
                    if "regulator-over-current-protection" not in props:
                        bad.append(f"{name}: {out} has no regulator-over-current-protection")
            if not used:
                bad.append(f"{name}: no {pmic} LDO with regulator-over-current-protection")
    return bad


def check_overlay(name, ov, base):
    bad = []
    labels = {}
    for label, v in ov.get("/__fixups__", {}).items():
        for ref in text(v):
            node, prop, _ = ref.rsplit(":", 2)
            if prop == "target":
                labels[node] = label
    symbols = {k: text(v)[0] for k, v in base.get("/__symbols__", {}).items()}
    for path, props in ov.items():
        if not volts(props) or "/__overlay__" not in path:
            continue
        frag, rel = path.split("/__overlay__", 1)
        if "target-path" in ov[frag]:
            target = text(ov[frag]["target-path"])[0]
        else:
            target = symbols.get(labels.get(frag, ""))
        if target is None:
            bad.append(f"{name}: sets a voltage on &{labels.get(frag, frag)}, which is not in the base device tree")
            continue
        full = (target.rstrip("/") + rel) or "/"
        if full not in base:
            continue                        # a new regulator, not a rail of the board
        top = max(volts(base[full]), default=0)
        bad += [f"{name}: raises {full.rsplit('/', 1)[1]} to {v/1e6} V, the board uses {top/1e6} V"
                for v in volts(props) if v > top]
    return bad


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    base = parse(argv[1])
    bad = check_base(argv[1].rsplit("/", 1)[-1], base)
    for f in argv[2:]:
        bad += check_overlay(f.rsplit("/", 1)[-1], parse(f), base)
    for line in dict.fromkeys(bad):
        print("UNSAFE RAIL:", line, file=sys.stderr)
    if not bad:
        print(f"check_rails: {len(argv) - 1} device trees OK")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
