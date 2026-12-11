#!/usr/bin/env python3
"""
generate_devmem_map.py - Automatic Memory Translation & Devmem Report Generator
Runs during 'make' for any RISC-V firmware target.

Generates:
  <target>_<core>_devmem.md  (Markdown documentation table and devmem2 cheat-sheet)

Translates RISC-V Core Device Addresses (DA) into Host Linux Physical Addresses
for both:
  - e906: Allwinner Sun55i A527/T527 (Cubie A5E)
  - e902: Allwinner Sun60i A733 (Cubie A7A / A7Z)
"""

import argparse
import os
import re
import subprocess
import sys

# Verified Physical Bases for Allwinner Sun55i (A523 / A527 / T527, E906)
# Note: 0x07200000 does NOT exist in silicon memory map and triggers a Bus Error.
E906_SRAM0_PHYS_BASE = 0x07280000  # r_sram  (SRAM_A3 Space 0, Core DA 0x3FFC0000, 256 KB)
E906_SRAM1_PHYS_BASE = 0x072C0000  # r_sram1 (SRAM_A3 Space 1, Core DA 0x40000000, 256 KB)
E906_CFG_PHYS_BASE   = 0x07130000  # RISC-V CFG Block

# Verified Physical Bases for Allwinner Sun60i (A733, E902)
# E902 sees System SRAM A2 (host 0x00040000..0x00073FFF, 208 KB) at DA 0x40000000.
# Note: first 16 KB (DA 0x40000000..0x40003FFF) is not executable on E902;
# firmware links at DA 0x40004000 (host 0x00044000).
E902_SRAM_PHYS_BASE  = 0x00040000  # SRAM A2 (Core DA 0x40000000, 208 KB)
E902_CFG_PHYS_BASE   = 0x07032000  # E902_CFG Block
E902_PRCM_PHYS_BASE  = 0x07050000  # R_PRCM (E902 core reset @ +0x08)

CORE_PROFILES = {
    "e906": {
        "soc": "Allwinner Sun55i (A527/T527, Cubie A5E)",
        "core_label": "XuanTie E906",
        "status_reg": 0x07130248,
        "status_reg_comment": "# Check RISC-V Hardware Lockup / Run Status (WORK_MODE_REG):",
        "fixed_regs": {
            "WORK_MODE_REG (CFG)": 0x07130248,
            "STA_ADD_REG   (CFG)": 0x07130204,
        },
    },
    "e902": {
        "soc": "Allwinner Sun60i (A733, Cubie A7A/A7Z)",
        "core_label": "XuanTie E902",
        "status_reg": 0x07032204,
        "status_reg_comment": "# Check E902 Boot Start Address (E902_STA_ADD_REG):",
        "fixed_regs": {
            "E902_STA_ADD_REG (CFG)": 0x07032204,
            "E902_CORE_RST   (PRCM)": 0x07050008,
        },
    },
}


def da_to_phys(da, core="e906"):
    if core == "e902":
        if 0x40000000 <= da < 0x40034000:
            offset = da - 0x40000000
            return E902_SRAM_PHYS_BASE + offset, f"SRAM A2 (+0x{offset:X})"
        if 0x07032000 <= da < 0x07033000:
            offset = da - 0x07032000
            return E902_CFG_PHYS_BASE + offset, f"E902_CFG Block (+0x{offset:X})"
        if 0x07050000 <= da < 0x07051000:
            offset = da - 0x07050000
            return E902_PRCM_PHYS_BASE + offset, f"R_PRCM Block (+0x{offset:X})"
        if 0x40034000 <= da < 0x80000000:
            return da, f"DDR DRAM Carveout (+0x{da - 0x40000000:X})"
        return None, "Unmapped/Forbidden"

    # Default: e906 (Sun55i)
    if 0x3FFC0000 <= da < 0x40000000:
        offset = da - 0x3FFC0000
        return E906_SRAM0_PHYS_BASE + offset, f"SRAM_A3 Space 0 (+0x{offset:X})"
    if 0x40000000 <= da < 0x40040000:
        offset = da - 0x40000000
        return E906_SRAM1_PHYS_BASE + offset, f"SRAM_A3 Space 1 (+0x{offset:X})"
    if 0x07130000 <= da < 0x07131000:
        offset = da - 0x07130000
        return E906_CFG_PHYS_BASE + offset, f"CFG Block (+0x{offset:X})"
    if 0x40040000 <= da < 0x80000000:
        return da, f"DDR DRAM Carveout (+0x{da - 0x40040000:X})"
    return None, "Unmapped/Forbidden"


def extract_symbols_from_map(map_path):
    """Parse GNU ld map file for memory sections and variable symbols."""
    symbols = {}
    if not os.path.isfile(map_path):
        return symbols

    interest = [
        "sram_c_loc1", "sram_c_loc2", "dtcm_scratch",
        "g_rproc_trace_buffer", "__trace_start", "__trace_end",
        "__sram_c_start", "__sram_c_end", "_stack_top", "_stack_bottom",
        "global_resource_table", "g_trace_head",
        "main", "_start", "default_trap_entry",
    ]

    with open(map_path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            for item in interest:
                m = re.search(
                    r"(0x[0-9a-fA-F]{8})\s+(?:.*(?:_ZL\d+)?|\s*)(" + re.escape(item) + r")\b",
                    line,
                )
                if m:
                    addr_val = int(m.group(1), 16)
                    if item not in symbols or addr_val > 0:
                        symbols[item] = addr_val
    return symbols


def extract_symbols_from_nm(elf_path, cross_compile=""):
    """Extract symbols using nm if available."""
    symbols = {}
    nm_bin = cross_compile + "nm"
    if not os.path.isfile(elf_path):
        return symbols

    cmd = [nm_bin, "-C", elf_path] if cross_compile else ["nm", "-C", elf_path]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
        for line in res.stdout.splitlines():
            parts = line.strip().split()
            if len(parts) >= 3:
                try:
                    addr = int(parts[0], 16)
                    name = parts[2]
                    for key in [
                        "sram_c_loc1", "sram_c_loc2", "dtcm_scratch",
                        "g_rproc_trace_buffer", "__trace_start", "__trace_end",
                        "__sram_c_start", "__sram_c_end", "_stack_top",
                        "global_resource_table", "g_trace_head", "main", "_start",
                    ]:
                        if key in name:
                            symbols[key] = addr
                except ValueError:
                    continue
    except Exception:
        pass
    return symbols


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Generate per-core Linux physical address & devmem2 map for RISC-V firmware."
    )
    parser.add_argument("elf_path", help="Path to target .elf file")
    parser.add_argument("map_path", help="Path to target .map file")
    parser.add_argument("output_prefix", nargs="?", default=None, help="Output filename prefix")
    parser.add_argument("cross_compile", nargs="?", default="", help="Cross-compile toolchain prefix")
    parser.add_argument(
        "--core",
        choices=("e906", "e902"),
        default="e906",
        help="Target RISC-V core profile (default: e906)",
    )
    return parser.parse_args(argv)


def main():
    args = parse_args(sys.argv[1:])

    elf_path = args.elf_path
    map_path = args.map_path
    target_name = args.output_prefix or os.path.splitext(os.path.basename(elf_path))[0]
    cross_compile = args.cross_compile
    core = args.core
    profile = CORE_PROFILES[core]

    symbols = extract_symbols_from_nm(elf_path, cross_compile)
    map_symbols = extract_symbols_from_map(map_path)
    for k, v in map_symbols.items():
        if k not in symbols or symbols[k] == 0:
            symbols[k] = v

    for reg_name, reg_addr in profile["fixed_regs"].items():
        symbols[reg_name] = reg_addr

    sorted_syms = sorted(symbols.items(), key=lambda x: (x[1] if x[1] else 0))

    md_file = f"{target_name}_{core}_devmem.md"

    with open(md_file, "w", encoding="utf-8") as md:
        md.write(f"# Linux Physical Address & `devmem2` Map: `{target_name}` ({profile['core_label']})\n\n")
        md.write(
            f"Generated automatically during build from `{os.path.basename(elf_path)}` "
            f"for **{profile['soc']}** (`CORE={core}`).\n\n"
        )
        md.write(
            f"This document maps {profile['core_label']} RISC-V Core Device Addresses (`DA`) to "
            "**Linux Host (ARM64) Physical Addresses** for direct memory inspection in Linux "
            "process space via `devmem2` or `/dev/mem`.\n\n"
        )

        if core == "e906":
            md.write("> [!CAUTION]\n")
            md.write("> **NEVER USE `0x07200000` (CAUSES HARDWARE BUS ERROR)**\n")
            md.write(
                "> In the actual Sun55i silicon bus architecture, `0x07200000` is unmapped and "
                "accessing it triggers an immediate hardware **Bus error** (external abort). "
                "The primary on-chip SRAM (`r_sram` / SRAM_A3 Space 0) is physically located at "
                "**`0x07280000`**.\n\n"
            )
        else:
            md.write("> [!NOTE]\n")
            md.write("> **A733 E902 SRAM A2 Window (`0x40000000` -> Host `0x00040000`)**\n")
            md.write(
                "> On the Allwinner A733, E902 device address `0x40000000` maps to host physical "
                "SRAM A2 `0x00040000` (208 KB, `0x00040000`–`0x00073FFF`). The first 16 KB "
                "(`0x40000000`–`0x40003FFF`) is not executable on the E902; firmware links at "
                "`0x40004000` (host `0x00044000`).\n\n"
            )

        md.write("## 1. Symbol Address Translation Table\n\n")
        md.write(
            f"| Symbol Name | {profile['core_label']} Core DA | Host Physical Address | "
            "Memory Region | Linux `devmem2` Command |\n"
        )
        md.write("| :--- | :--- | :--- | :--- | :--- |\n")

        for name, da in sorted_syms:
            phys, reg = da_to_phys(da, core)
            phys_str = f"`0x{phys:08X}`" if phys is not None else "N/A"
            devmem_cmd = f"`devmem2 0x{phys:08X} w`" if phys is not None else "N/A"
            md.write(f"| **`{name}`** | `0x{da:08X}` | {phys_str} | {reg} | {devmem_cmd} |\n")

        md.write("\n---\n\n")
        md.write("## 2. Inspecting in Linux Process Space\n\n")
        md.write("### Option A: Shell Inspection via `devmem2`\n")
        md.write("```bash\n")
        if "sram_c_loc1" in symbols:
            p, _ = da_to_phys(symbols["sram_c_loc1"], core)
            if p is not None:
                md.write("# Read sram_c_loc1 magic (0xDEADBEEF) and counter:\n")
                md.write(f"devmem2 0x{p:08X} w 2\n\n")
        if "sram_c_loc2" in symbols:
            p2, _ = da_to_phys(symbols["sram_c_loc2"], core)
            if p2 is not None:
                md.write("# Read sram_c_loc2 magic ('RISC' / 0x52495343) and counter:\n")
                md.write(f"devmem2 0x{p2:08X} w 2\n\n")
        md.write(f"{profile['status_reg_comment']}\n")
        md.write(f"devmem2 0x{profile['status_reg']:08X} w\n")
        md.write("```\n\n")

        md.write("### Option B: Python Direct Process Address Space Mapping\n")
        md.write("```python\n")
        md.write("import mmap, struct\n\n")
        md.write("# Open physical memory and map SRAM page\n")
        md.write("with open('/dev/mem', 'r+b') as f:\n")
        if "sram_c_loc1" in symbols:
            p, _ = da_to_phys(symbols["sram_c_loc1"], core)
            if p is not None:
                page_base = p & ~0xFFF
                offset = p & 0xFFF
                md.write(f"    # Page Base: 0x{page_base:08X}, Offset: 0x{offset:03X} (sram_c_loc1)\n")
                md.write(f"    mm = mmap.mmap(f.fileno(), 0x1000, offset=0x{page_base:08X})\n")
                md.write(f"    magic, count = struct.unpack_from('<II', mm, 0x{offset:X})\n")
                md.write("    print(f'sram_c_loc1: Magic=0x{magic:08X}, Counter={count}')\n")
        md.write("```\n")

    print(f"\n\033[1;32m[Memory Map Generated ({core})]\033[0m -> {md_file}")
    print(f"{'SYMBOL':<22} | {'CORE DA':<10} | {'PHYS ADDR':<10} | {'LINUX DEVMEM2 COMMAND'}")
    print("-" * 68)
    for name in ["sram_c_loc1", "sram_c_loc2", "dtcm_scratch", "g_rproc_trace_buffer"]:
        if name in symbols:
            da = symbols[name]
            pa, _ = da_to_phys(da, core)
            if pa is not None:
                print(f"{name:<22} | 0x{da:08X} | 0x{pa:08X} | devmem2 0x{pa:08X} w 2")
    print("-" * 68)


if __name__ == "__main__":
    main()
