# Changelog & Patch Notes

## History

### v3-volvo (Current)
- Tested and working on hardware (CustomXC.eu Volvo RTI Retrofit DIY Kit, Allwinner F133B).
- Added 800x480 Volvo boot logo (`res/stalogo0.bin`, 19,089-byte JPEG, also in `assets/volvo_logo_800x480.jpg`).
- Built USB/SD `IMAGEWTY` update image (`firmware/melis_f133-b-pnd-16M-board_uart0_16Mnor.img`, `boot0` + `bootA` + `ROOTFS` only).
- Added patch script (`scripts/patch_v3.py`) for patching stock SPI NOR dumps.
- Added UART1 boot log (`logs/f133b-boot-log.txt`).

### v3 (`patch/wireless-carplay-fix-v3`)
- Fixed `carplay.mod` `SocketSetKeepAlive` passing `optname = 2` (`TCP_KEEPALIVE`, ms) instead of `optname = 3` (`TCP_KEEPIDLE`, s), which made LwIP abort the AirPlay control socket after 3.0-3.5s. Switched to `optname = 3` and bumped keep-alive to `(idle=5s, probes=6)` (35s abort tolerance).
- Cut AIC8800 `aicwf_sdio_get_tx_avail_bufcnt` non-yielding `udelay(200)` busy-wait retries from `29` to `1` (fixed the v2 RX starvation).
- Reordered Wi-Fi/LwIP task priorities RX-first: `tcpip_thread (19)` > `fhost_rx_task (20)` > `sdio_rx_task (21)` > `fhost_tx/cntrl/wpa (22)` > CarPlay/UI (`24`).
- Scaled LwIP mailboxes x2 (`tcpip_mbox = 256`, `recvmbox = 62`, `acceptmbox = 20`) and dropped two no-op semaphore edits from v2.

### v2 (`patch/wireless-carplay-fix-v2`, superseded)
- Raised `fhost_tx_task` to priority `19`, scaled LwIP mailboxes x4, and bumped AIC8800 `ap_max_inactivity` (`60s` -> `300s`).
- Introduced a scheduling regression where `fhost_tx_task` busy-wait polling starved RX under video + audio load (dropped after ~64s).

### v1 (`patch/wireless-carplay-fix`, reverted)
- Lowered CarPlay resolution (`1024x600` -> `800x480`), FPS (`40` -> `30`), and AirPlay timeouts (`5s/10s` -> `30s`).
- Stretched sessions to ~15 min, but didn't address the 3-second TCP keep-alive bug.

### Stock
- Initial stock F133B dump (`F133_PND_V002.03.13.003.03.001`, Melis `V3.9.0` Sep 12 2025).

## Root Cause Notes

Disassembling `ROOTFS/mod/carplay.mod` and `bootA/melis-lzma` (`epos.img`) showed why stock, v1, and v2 kept dropping Wireless CarPlay:

### 1. `carplay.mod` TCP Keep-Alive Bug (3-Second Abort)
- Once CarPlay starts streaming video or audio, `_UpdateKeepAlive` (`0xe7a3a63c`) stops the UDP `AirPlayKeepAliveReceiver` thread and turns on TCP keep-alive on the AirPlay HTTP control socket:
  ```c
  SocketSetKeepAlive(controlSock, /* idleSecs = */ 1, /* maxProbes = */ 3); // 0xe7a3a726
  ```
- Inside `SocketSetKeepAlive` (`0xe7a3084c`), `carplay.mod` passes `optname = 2` (`TCP_KEEPALIVE`) to `setsockopt(sock, IPPROTO_TCP, 2, &idleSecs, 4)` (`0xe7a308a8`).
- In this Melis LwIP kernel (`lwip_setsockopt_impl` at `0x40122286`), `optname = 2` (`TCP_KEEPALIVE`) takes milliseconds (written straight to `pcb->keep_idle`), while `optname = 3` (`TCP_KEEPIDLE` at `0x40122292`) multiplies seconds * 1000.
- So LwIP configured the control socket with `keep_idle = 1 ms`, `keep_intvl = 1000 ms`, `keep_cnt = 3`. In `tcp_slowtmr` (`0x4012e35e`), LwIP aborted the socket as soon as `elapsed_ticks > (1 + 3000) / 500 = 6` ticks (3.0-3.5 seconds).
- Any 3-second Wi-Fi hiccup caused LwIP to call `tcp_abort()`, triggering `kHTTPConnectionEvent_Finalized` -> `sessionDied` -> `AirPlayReceiverSessionTearDown` -> `screenthread2_fail` (`-6752` / `-6723`) -> `SessionFinalized` (`conn_fail`).
- **Fix**:
  - `SocketSetKeepAlive` (`0xe7a308a8`): `optname 2` (`TCP_KEEPALIVE`, ms) -> `3` (`TCP_KEEPIDLE`, s).
  - Active-streaming keep-alive (`0xe7a3a71e..0xe7a3a720`): `(idle=1s, probes=3)` (3s abort) -> `(idle=5s, probes=6)` (35s abort).
  - Initial control socket keep-alive (`0xe7a36fa6..0xe7a36fa8`): `(idle=2s, probes=5)` (10s abort) -> `(idle=5s, probes=6)` (35s abort).

### 2. TX Busy-Wait Starving RX (`aicwf_sdio_get_tx_avail_bufcnt`)
- Whenever AIC8800 TX buffer count drops to `<= 2`, `aicwf_sdio_get_tx_avail_bufcnt` (`0x401444dc`) loops up to 29 times locking `sdiodev->bus_txrx`, issuing SDIO CMD52, and busy-waiting with `rtos_udelay(200)` (~6 ms of non-yielding CPU spin).
- **Fix**:
  - Cut busy-wait retries (`0x144512`) from `29` to `1` (at most 0.4 ms fast retry, then yields via `rtos_task_suspend(2ms)`).
  - Reordered Wi-Fi/LwIP priorities: `tcpip_thread (19)` > `fhost_rx_task (20)` > `sdio_rx_task (21)` > `fhost_tx_task / fhost_cntrl_task / fhost_wpa_task (22)` > CarPlay/UI (`24`).
  - Scaled LwIP mailboxes x2 (`sys_mbox_new`, `slli s2, a1, 1`): `tcpip_mbox = 256` (`128 * 2`), `recvmbox = 62` (`31 * 2`, above 44-segment `TCP_WND`), `acceptmbox = 20`.

## Byte-Level Patch Summary (Stock -> v3-volvo)

### 1. Config & Assets (`ROOTFS` / `MINFS`)
- `app_config.fex` (`[cpl_para]`): `cpl_width`: `1024` -> `800`, `cpl_height`: `600` -> `480`
- `app_config.bin`: `0x1310`: `1024` -> `800`, `0x1314`: `600` -> `480`
- `res/stalogo0.bin` (Volvo build): Replaced with 800x480 Volvo JPEG (`19,089` bytes)
- `bootA/melis-config` (`sys_config.fex`): Unchanged.

### 2. CarPlay Module (`ROOTFS/mod/carplay.mod`)

| File Offset | Virtual Address | Stock | Patched (v3) | Effect |
| --- | --- | --- | --- | --- |
| `0x01f4e0` | `0xe7a1ed32` | `0x02800513` (`addi a0, zero, 40`) | `0x01e00513` (`addi a0, zero, 30`) | CarPlay frame rate `40` -> `30` fps |
| `0x031054` | `0xe7a308a8` | `0x4609` (`c.li a2, 2`) | `0x460d` (`c.li a2, 3`) | Fix `SocketSetKeepAlive`: `TCP_KEEPALIVE` (ms) -> `TCP_KEEPIDLE` (s) |
| `0x037752..4` | `0xe7a36fa6..8` | `c.li a2, 5; c.li a1, 2` | `c.li a2, 6; c.li a1, 5` | Initial control socket TCP keep-alive `(2s, 5)` -> `(5s, 6)` (35s abort) |
| `0x0398a6` | `0xe7a390fa` | `0x4795` (`c.li a5, 5`) | `0x47f9` (`c.li a5, 30`) | AirPlay `server->timeoutSecs` `5` -> `30`s |
| `0x03a70c` | `0xe7a39f60` | `0x4ca9` (`c.li s9, 10`) | `0x4cf9` (`c.li s9, 30`) | `AirPlayKeepAliveReceiver` `select()` timeout `10` -> `30`s |
| `0x03aeca..c` | `0xe7a3a71e..20` | `c.li a2, 3; c.li a1, 1` | `c.li a2, 6; c.li a1, 5` | Active-streaming control socket TCP keep-alive `(1s, 3)` -> `(5s, 6)` (3s -> 35s abort) |

### 3. Melis RTOS Kernel (`bootA/epos.img`)

| Kernel Offset | Component | Stock | Patched (v3) | Effect |
| --- | --- | --- | --- | --- |
| `0x1227f1` | LwIP `tcpip_init` (`TCPIP_MBOX_SIZE`) | `32` (`0x02`) | `128` (`0x08`, x2 = `256`) | 256-slot `tcpip_mbox` |
| `0x122818` | LwIP `tcpip_thread` priority | `22` (`0x59`) | `19` (`0x4d`) | Top networking tier |
| `0x124934` | LwIP `sys_mbox_new` | `2e89aa8493050002` | `13991500aa84fd45` | Scales all LwIP mailboxes x2 (`slli s2, a1, 1`) |
| `0x13393a` | LwIP `netconn_alloc` (`recvmbox`) | `10` (`0xa9`) | `31` (`0xfd`, x2 = `62`) | 62-slot TCP/UDP `recvmbox` (> 44-seg `TCP_WND`) |
| `0x13a8f9` | AIC8800 AP `ap_max_inactivity` | `60`s (`0x03`) | `300`s (`0x12`) | 5-min AP station inactivity timeout |
| `0x144512` | AIC8800 `aicwf_sdio_get_tx_avail_bufcnt` | `29` retries (`0xf5`) | `1` retry (`0x85`) | Yields after 0.4 ms instead of spinning 6 ms in `udelay(200)` |
| `0x33aa3c` | AIC8800 `fhost_cntrl_task` priority | `24` (`0x18`) | `22` (`0x16`) | Below RX (`19-21`), above CarPlay/UI (`24`) |
| `0x33aa44` | AIC8800 `fhost_rx_task` priority | `24` (`0x18`) | `20` (`0x14`) | Drains SDIO RX buffers promptly |
| `0x33aa4c` | AIC8800 `fhost_tx_task` priority | `24` (`0x18`) | `22` (`0x16`) | Below RX (`19-21`), above CarPlay/UI (`24`) |
| `0x33aa54` | AIC8800 `fhost_wpa_task` priority | `24` (`0x18`) | `22` (`0x16`) | Below RX (`19-21`), above CarPlay/UI (`24`) |
| `0x33aa6c` | AIC8800 `sdio_rx_task` priority | `20` (`0x14`) | `21` (`0x15`) | Below `tcpip_thread (19)` and `fhost_rx_task (20)` |

## Checksum (SHA-256)

| File | Size | SHA-256 |
| --- | ---: | --- |
| `firmware/melis_f133-b-pnd-16M-board_uart0_16Mnor.img` | 14,089,216 B | `0074d01f5c4d0b66818f5e7fbb434d1c5cdd63d476f68f5713e18bd5b79a06c9` |
