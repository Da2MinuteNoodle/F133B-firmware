# Allwinner F133B (CustomXC.eu Volvo RTI Retrofit DIY Kit)

Firmware files, notes, patch script, and a pre-built USB update image for the Allwinner F133-B Melis RTOS board from [CustomXC.eu](https://customxc.eu) (Volvo RTI Retrofit DIY Kit).

The stock firmware has a bug that causes Wireless CarPlay to drop silently after a few minutes of driving, caused by a 3-second TCP keep-alive bug in `carplay.mod` and SDIO Wi-Fi / LwIP scheduling issues in the Melis kernel. This repo has the v3 fix along with notes on dumping, unpacking, patching, changing the boot logo, repacking, and flashing the board.

<img width="800" height="600" alt="IMG_0078" src="https://github.com/user-attachments/assets/cb1dc091-3905-4ddd-9e4c-134eedd07e82" />
<img width="800" height="600" alt="IMG_0079" src="https://github.com/user-attachments/assets/3aebc7da-41e0-40cc-b749-ba5b4b33c87d" />
<img width="800" height="600" alt="IMG_0080" src="https://github.com/user-attachments/assets/9d66db9f-d33c-4ac8-bc75-f5066c77b0c4" />

## Hardware & Firmware Info

Pulled from the UART boot log ([logs/f133b-boot-log.txt](logs/f133b-boot-log.txt)), `bootA/sys_config.fex`, and `ROOTFS/app_config.fex`:

| Component | Details |
| --- | --- |
| Product | CustomXC.eu Volvo RTI Retrofit DIY Kit (`F133B-MP5`) |
| SoC | Allwinner F133-B (RISC-V XuanTie C906 @ 1008 MHz, 64 MiB SIP DDR2 @ 528 MHz) |
| Flash | 16 MiB SPI NOR (`spi0` @ 50 MHz, DMA enabled) |
| Wi-Fi | AIC8800 over SDIO (`SDC1`, firmware `D40L-250624`, AP `192.168.1.1`) |
| Companion MCU / BT | MCU `69157` over UART (`UART COM VER=V14.48`), Bluetooth (`BT_CAR_XXXXXX`) |
| Display | 800x480 RGB LCD with G2D 2D acceleration |
| Touch | Capacitive (`1024x600` sensor mapped to `800x480` display) |
| Apple MFi Chip | I2C (`/dev/twi2`, `cpl_twi = 2`) |
| OS / Kernel | Melis RTOS `V3.9.0` (`Fri, 12 Sep 2025 19:48:59 +0800`, GCC 8.4.0 T-HEAD RISCV) |
| Firmware Version | `F133_PND_V002.03.13.003.03.001` (`applets.axf` built `Nov 19 2025`) |
| Debug Console | UART1 (`PG06`), `115200 8N1` |
| USB / SD Update Paths | USB: `F:\F133_IMG\melis_f133-b-pnd-16M-board_uart0_16Mnor.img`<br>SD: `G:\F133_IMG\melis_f133-b-pnd-16M-board_uart0_16Mnor.img` |

### SPI NOR Partition Layout (16 MiB)

| Region / Partition | Offset Range | Size | Contents |
| --- | --- | ---: | --- |
| `boot0` | `0x000000`-`0x00C000` | 48 KiB | Allwinner eGON SPL (first-stage bootloader) |
| `GPT` | `0x00C000`-`0x010000` | 16 KiB | Protective MBR + GPT partition table |
| `1_bootA` | `0x010000`-`0x290000` | 2,560 KiB | TOC1 (`sunxi-package`): `melis-lzma` (OpenSBI + Melis kernel `epos.img`) + `melis-config` (`sys_config.fex`) |
| `2_ROOTFS` | `0x290000`-`0xF40000` | 12,992 KiB | MinFS (`D:\`): `apps/`, `mod/`, `drv/`, `res/`, `appres/`, `carplay/`, `app_config.bin` |
| `3_UDISK` | `0xF40000`-`0x1000000` | 768 KiB | FAT16 (`E:\`): runtime settings, AirPlay keychain, cached MFi cert, BT/Wi-Fi state |

## Factory Settings Passwords

Found in `ROOTFS/apps/applets.axf` (`setting_factory` handler):

| Password | Menu | Features |
| --- | --- | --- |
| `112345` | Factory Menu 1 (`fty_menu1`) | Debug toggles: memory usage overlay, screenshot toggle, touch coordinate printing, USB mode, network bandwidth test, key test |
| `888888` | Factory Menu 2 (`fty_menu2`) | Hardware config: microphone settings, touch key learning (`fty_menu2_2`), interface configuration |

## Warning: Don't Replace the SPI NOR Chip

Do not solder a blank replacement SPI NOR chip onto the board if you want CarPlay to keep working.

While testing, I soldered a new 16 MiB SPI NOR chip onto the board and flashed a full 16 MiB dump from the original chip. Melis booted fine, but CarPlay refused to start because of a hardware license check.

- The Melis SPI NOR driver has `nor_read_uid` and `nor_read_otp` routines.
- A normal 16 MiB dump (`xfel` or an external SPI programmer reading `0x000000`-`0xFFFFFF`) only copies the main flash array, not the chip's factory-programmed OTP security registers or hardware Unique ID.
- Always keep and reflash the original SPI NOR chip (via USB/SD `.img` or FEL mode). Reflashing the original chip leaves the OTP/UID intact and CarPlay works normally.

## What Patch v3 Fixes

On stock firmware, Wireless CarPlay silently dropped after anywhere from a couple minutes to ~15 minutes of driving. Disassembling `ROOTFS/mod/carplay.mod` and `bootA/epos.img` turned up two root causes:

1. **3-second TCP keep-alive bug in `carplay.mod` (`SocketSetKeepAlive`)**:
   - Once CarPlay starts streaming video/audio, `_UpdateKeepAlive` disables UDP keep-alives and calls `SocketSetKeepAlive(controlSock, idleSecs=1, maxProbes=3)`.
   - `SocketSetKeepAlive` passed `optname = 2` (`TCP_KEEPALIVE`, which this Melis LwIP build takes in milliseconds) instead of `optname = 3` (`TCP_KEEPIDLE`, seconds * 1000).
   - LwIP ended up setting `keep_idle = 1 ms` and aborting the AirPlay control socket after 3.0-3.5 seconds of normal Wi-Fi jitter.
   - **Fix**: Changed `optname` to `3` (`TCP_KEEPIDLE`), bumped keep-alive to `(idle=5s, probes=6)` (35s abort tolerance), bumped AirPlay `server->timeoutSecs` and `AirPlayKeepAliveReceiver` timeouts to `30s`, lowered CarPlay FPS from `40` to `30`, and set native `800x480` CarPlay resolution (`app_config.fex` + `app_config.bin`).
2. **AIC8800 SDIO Wi-Fi busy-wait & LwIP scheduling in `epos.img`**:
   - `aicwf_sdio_get_tx_avail_bufcnt` spun up to 29 times in `rtos_udelay(200)` (~6 ms of non-yielding CPU spin) whenever TX buffers ran low, starving RX under combined video + audio load.
   - **Fix**: Cut busy-wait retries from `29` down to `1` (yields after 0.4 ms), set an RX-first priority order (`tcpip_thread 19` > `fhost_rx_task 20` > `sdio_rx_task 21` > `fhost_tx/cntrl/wpa 22` > CarPlay/UI `24`), doubled LwIP mailboxes (`tcpip_mbox = 256`, `recvmbox = 62`), and raised AIC8800 AP `ap_max_inactivity` from `60s` to `300s`.

Full byte-level patch tables and version history are in [CHANGES.md](CHANGES.md).

## Flashing

### Option A: USB / SD Update (Pre-Patched v3 + Volvo Logo)

Only use the pre-built image if you have the exact same CustomXC.eu F133B 800x480 board (`F133_PND_V002.03.13.003.03.001`). It only flashes `boot0`, `bootA`, and `ROOTFS` (`3_UDISK` is left untouched).

1. Format a USB drive (or microSD card) as FAT32.
2. Create a folder named `F133_IMG` in the root of the drive.
3. Copy `firmware/melis_f133-b-pnd-16M-board_uart0_16Mnor.img` into `F133_IMG/`:
   ```text
   <USB_ROOT>/F133_IMG/melis_f133-b-pnd-16M-board_uart0_16Mnor.img
   ```
4. Plug the drive into the board's USB host port and power it on (or trigger the update from Settings). Wait for it to finish and reboot on its own. Don't cut power while it's flashing.

### Option B: Patch Your Own Dump

Use this if you want to keep your stock boot logo, use a different logo, keep `1024x600` (`--skip-res`), or make a backup of your own board first.

You'll need Python 3 and the Allwinner F133 Melis Firmware Toolkit (`dump_tool`, `img_tool`, `xfel_spi_nor`).

#### 1. Dump the 16 MiB SPI NOR Flash

Put the board into Allwinner FEL mode (SD FEL switcher or FEL button/pad) and connect USB:

```bash
./xfel_spinor_dump.sh my_stock_dump.bin
cp my_stock_dump.bin my_stock_dump.backup.bin
```

You can also read the chip with an external SPI programmer (CH341A, XGecu, etc.), just make sure you reflash the original chip.

#### 2. Unpack

```bash
./bin/dump_tool extract my_stock_dump.bin work_tree
```

This unpacks into:
- `work_tree/boot0.bin` (eGON SPL)
- `work_tree/gpt.bin.out/1_bootA.bin.out/epos.img` (decompressed Melis kernel)
- `work_tree/gpt.bin.out/1_bootA.bin.out/sys_config.fex` (hardware pin/peripheral config)
- `work_tree/gpt.bin.out/2_ROOTFS.bin.out/` (MinFS: `apps/`, `mod/carplay.mod`, `res/stalogo0.bin`, `app_config.fex`, `app_config.bin`, etc.)
- `work_tree/gpt.bin.out/3_UDISK.bin.out/` (FAT16 user disk)

#### 3. Patch (and Optional Boot Logo)

Check that your dump matches the expected stock bytes first:

```bash
python3 scripts/patch_v3.py work_tree --dry-run
```

Apply Patch v3 (drop `--logo` if you want to keep your stock boot logo):

```bash
python3 scripts/patch_v3.py work_tree --logo assets/volvo_logo_800x480.jpg
```

Flags:
- `--logo <file.jpg>`: Replace `res/stalogo0.bin` with an 800x480 baseline JPEG (non-progressive).
- `--skip-res`: Keep stock `1024x600` CarPlay resolution instead of switching to `800x480`.

#### 4. Repack & Flash

To build a USB/SD update `.img` (easiest in the car, keeps `3_UDISK`):
```bash
./bin/img_tool from-dump work_tree melis_f133-b-pnd-16M-board_uart0_16Mnor.img
```
Copy it to `<USB_ROOT>/F133_IMG/melis_f133-b-pnd-16M-board_uart0_16Mnor.img` and flash via USB.

To repack a full 16 MiB `.bin` (for FEL or an external SPI programmer):
```bash
./bin/dump_tool pack work_tree my_patched_v3.bin
./xfel_spinor_recovery.sh my_patched_v3.bin
```

## Repo Layout

```text
.
├── README.md
├── CHANGES.md                                           # Root-cause notes & changelog
├── scripts/
│   └── patch_v3.py                                      # Patch v3 script
├── firmware/
│   └── melis_f133-b-pnd-16M-board_uart0_16Mnor.img      # Pre-patched v3 + Volvo logo USB/SD image
├── assets/
│   └── volvo_logo_800x480.jpg                           # 800x480 Volvo boot logo (for res/stalogo0.bin)
├── config/                                              # Extracted configs
│   ├── app_config.fex / app_config.bin                  # Patched 800x480 CarPlay app config
│   ├── sys_config.fex / melis-config.bin                # Board hardware/pin config
│   ├── startup.sh
│   ├── carplay/                                         # AppleAirplay.conf & AppleAirplay.plist.xml
│   ├── etc/cedarx.conf
│   └── udisk/                                           # Default UDISK files
└── logs/
    └── f133b-boot-log.txt                               # UART1 boot log
```
