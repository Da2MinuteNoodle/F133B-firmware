#!/usr/bin/env python3
"""
Apply the Wireless CarPlay Stability Patch (v3) to an extracted Allwinner F133B
Melis RTOS firmware tree (produced by `dump_tool extract`).

Target stock firmware:
  - Version : F133_PND_V002.03.13.003.03.001 (F133B-MP5)
  - Kernel  : Melis V3.9.0 (Fri, 12 Sep 2025 19:48:59 +0800)
  - Wi-Fi   : AIC8800 (D40L-250624)

Usage:
  1. Extract your own SPI NOR dump:
       dump_tool extract my_stock_dump.bin work_tree
  2. Run this patcher:
       python3 scripts/patch_v3.py work_tree [--logo assets/volvo_logo_800x480.jpg]
  3. Repack to a 16 MiB SPI NOR .bin (for FEL / SPI programmer):
       dump_tool pack work_tree my_patched_v3.bin
     OR build a USB/SD update .img (recommended - no soldering / preserves UDISK):
       img_tool from-dump work_tree melis_f133-b-pnd-16M-board_uart0_16Mnor.img
"""

import argparse
import re
import shutil
import struct
import sys
from pathlib import Path
from typing import List, Tuple

# (offset, expected_stock_bytes, patched_v3_bytes, description)
EPOS_PATCHES: List[Tuple[int, bytes, bytes, str]] = [
    (0x1227F1, b"\x02", b"\x08", "LwIP tcpip_init: TCPIP_MBOX_SIZE 32 -> 128 (x2 = 256)"),
    (0x122818, b"\x59", b"\x4d", "LwIP tcpip_thread priority: 22 -> 19"),
    (
        0x124934,
        bytes.fromhex("2e89aa8493050002"),
        bytes.fromhex("13991500aa84fd45"),
        "LwIP sys_mbox_new: scale all LwIP mailboxes x2 (slli s2, a1, 1)",
    ),
    (0x13393A, b"\xa9", b"\xfd", "LwIP netconn_alloc: recvmbox 10 -> 31 (x2 = 62)"),
    (0x13A8F9, b"\x03", b"\x12", "AIC8800 AP ap_max_inactivity: 60s -> 300s"),
    (0x144512, b"\xf5", b"\x85", "AIC8800 aicwf_sdio_get_tx_avail_bufcnt: 29 -> 1 retries"),
    (0x33AA3C, b"\x18", b"\x16", "AIC8800 fhost_cntrl_task priority: 24 -> 22"),
    (0x33AA44, b"\x18", b"\x14", "AIC8800 fhost_rx_task priority: 24 -> 20"),
    (0x33AA4C, b"\x18", b"\x16", "AIC8800 fhost_tx_task priority: 24 -> 22"),
    (0x33AA54, b"\x18", b"\x16", "AIC8800 fhost_wpa_task priority: 24 -> 22"),
    (0x33AA6C, b"\x14", b"\x15", "AIC8800 sdio_rx_task priority: 20 -> 21"),
]

CARPLAY_PATCHES: List[Tuple[int, bytes, bytes, str]] = [
    (0x01F4E0, bytes.fromhex("8002"), bytes.fromhex("e001"), "CarPlay FPS: 40 -> 30 fps"),
    (0x031054, b"\x09", b"\x0d", "SocketSetKeepAlive: optname 2 (ms) -> 3 (TCP_KEEPIDLE, s)"),
    (0x037752, b"\x15", b"\x19", "Initial control socket keep-alive probes: 5 -> 6"),
    (0x037754, b"\x89", b"\x95", "Initial control socket keep-alive idle: 2s -> 5s"),
    (0x0398A6, b"\x95", b"\xf9", "AirPlay server->timeoutSecs: 5s -> 30s"),
    (0x03A70C, b"\xa9", b"\xf9", "AirPlayKeepAliveReceiver select() timeout: 10s -> 30s"),
    (0x03AECA, b"\x0d", b"\x19", "Active-streaming keep-alive probes: 3 -> 6"),
    (0x03AECC, b"\x85", b"\x95", "Active-streaming keep-alive idle: 1s -> 5s (35s total abort)"),
]


def apply_binary_patches(
    path: Path,
    patches: List[Tuple[int, bytes, bytes, str]],
    dry_run: bool,
) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Missing expected file: {path}")

    data = bytearray(path.read_bytes())
    to_apply = []

    for off, stock, patched, desc in patches:
        end = off + len(stock)
        if end > len(data):
            raise ValueError(f"{path.name}: offset 0x{off:x} out of range (size {len(data)})")
        cur = bytes(data[off:end])
        if cur == stock:
            to_apply.append((off, patched, desc, "PATCH"))
        elif cur == patched:
            to_apply.append((off, patched, desc, "ALREADY"))
        else:
            raise ValueError(
                f"{path.name} @ 0x{off:06x} ({desc}): unexpected bytes "
                f"{cur.hex()} (expected stock {stock.hex()} or patched {patched.hex()}). "
                "Your firmware build may differ from F133_PND_V002.03.13.003.03.001."
            )

    print(f"==> {path.name} ({len(patches)} hunks)")
    for off, patched, desc, status in to_apply:
        tag = "[OK - already patched]" if status == "ALREADY" else "[PATCH]"
        print(f"    0x{off:06x} {tag:22s} {desc}")
        if status == "PATCH":
            data[off : off + len(patched)] = patched

    if not dry_run:
        path.write_bytes(data)


def patch_app_config(rootfs_dir: Path, dry_run: bool) -> None:
    fex_path = rootfs_dir / "app_config.fex"
    bin_path = rootfs_dir / "app_config.bin"

    # 1. app_config.fex
    if not fex_path.is_file():
        raise FileNotFoundError(f"Missing {fex_path}")
    fex_raw = fex_path.read_bytes()
    fex_text = fex_raw.decode("latin-1")
    new_text = re.sub(r"(?m)^(\s*cpl_width\s*=\s*)1024\b", r"\g<1> 800", fex_text)
    new_text = re.sub(r"(?m)^(\s*cpl_height\s*=\s*)600\b", r"\g<1>480", new_text)
    if new_text != fex_text:
        print("==> app_config.fex: cpl_width 1024 -> 800, cpl_height 600 -> 480")
        if not dry_run:
            fex_path.write_bytes(new_text.encode("latin-1"))
    else:
        print("==> app_config.fex: [OK - already 800x480 or customized]")

    # 2. app_config.bin (binary script.bin representation of [cpl_para])
    if not bin_path.is_file():
        raise FileNotFoundError(f"Missing {bin_path}")
    bdata = bytearray(bin_path.read_bytes())
    if len(bdata) >= 0x1318:
        w, h = struct.unpack_from("<II", bdata, 0x1310)
        if (w, h) == (1024, 600):
            print("==> app_config.bin @ 0x1310: cpl_width 1024 -> 800, cpl_height 600 -> 480")
            if not dry_run:
                struct.pack_into("<II", bdata, 0x1310, 800, 480)
                bin_path.write_bytes(bdata)
        elif (w, h) == (800, 480):
            print("==> app_config.bin @ 0x1310: [OK - already 800x480]")
        else:
            raise ValueError(
                f"app_config.bin @ 0x1310: unexpected values ({w}, {h}), expected (1024, 600) or (800, 480)"
            )


def replace_boot_logo(rootfs_dir: Path, logo_path: Path, dry_run: bool) -> None:
    if not logo_path.is_file():
        raise FileNotFoundError(f"Logo file not found: {logo_path}")
    logo_bytes = logo_path.read_bytes()
    if not logo_bytes.startswith(b"\xff\xd8"):
        raise ValueError(f"{logo_path} does not look like a JPEG file (missing FF D8 header)")
    target = rootfs_dir / "res" / "stalogo0.bin"
    print(f"==> res/stalogo0.bin: replacing with {logo_path} ({len(logo_bytes)} bytes)")
    if not dry_run:
        shutil.copy2(logo_path, target)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Apply Wireless CarPlay Stability Patch v3 to a dump_tool extract directory."
    )
    parser.add_argument(
        "tree",
        type=Path,
        help="Path to the directory created by `dump_tool extract <dump.bin> <tree>`",
    )
    parser.add_argument(
        "--logo",
        type=Path,
        default=None,
        help="Optional 800x480 JPEG file to replace res/stalogo0.bin (boot logo)",
    )
    parser.add_argument(
        "--skip-res",
        action="store_true",
        help="Keep stock CarPlay resolution (1024x600) instead of changing to 800x480",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Verify firmware compatibility without modifying any files",
    )
    args = parser.parse_args()

    boota_dir = args.tree / "gpt.bin.out" / "1_bootA.bin.out"
    rootfs_dir = args.tree / "gpt.bin.out" / "2_ROOTFS.bin.out"

    if not boota_dir.is_dir() or not rootfs_dir.is_dir():
        print(
            f"Error: {args.tree} does not look like a dump_tool extract directory.\n"
            f"Expected:\n  {boota_dir}\n  {rootfs_dir}",
            file=sys.stderr,
        )
        return 1

    try:
        apply_binary_patches(boota_dir / "epos.img", EPOS_PATCHES, args.dry_run)
        apply_binary_patches(rootfs_dir / "mod" / "carplay.mod", CARPLAY_PATCHES, args.dry_run)
        if not args.skip_res:
            patch_app_config(rootfs_dir, args.dry_run)
        if args.logo is not None:
            replace_boot_logo(rootfs_dir, args.logo, args.dry_run)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.dry_run:
        print("\nDry run passed. Firmware matches Patch v3.")
    else:
        print("\nPatch v3 applied.")
        print("Next steps:")
        print(f"  - Repack 16 MiB SPI NOR .bin:  dump_tool pack {args.tree} f133_patched_v3.bin")
        print(
            f"  - Build USB/SD update .img:    img_tool from-dump {args.tree} "
            "melis_f133-b-pnd-16M-board_uart0_16Mnor.img"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
