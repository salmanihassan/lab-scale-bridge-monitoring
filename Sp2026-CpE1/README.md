# Spring 2026 CpE-1 (archive)

Spring 2026 CpE-1 work on the CC3220SF LaunchPad. Archived. Nothing here has changed since May 1, 2026, and the Fall 2026 work does not build on this folder directly. The current CpE-1 work is in [`../FA2026-CpE1`](../FA2026-CpE1/README.md).

## Contents

| Path | What |
|---|---|
| `pwmled2_CC3220SF_LAUNCHXL_freertos_ticlang/` | CCS project based on TI's `pwmled2` example, with `hmac_auth.h` for HMAC-signed packets |
| `twin-digi/` | `uart_to_twin.py` reads the board's UART packets, checks HMAC-SHA256 and writes `twin_feed.csv` for the ME twin. `validate.py` and the two feed CSVs go with it |
| `everythin-to-sort/` | Unsorted working files: TI example projects (`mqtt_client`, `pwmled2`, `uart2echo`), `HMAC_pipeline.py`, `replay_detection.py`, and the weekly scripts and logs for Week 8 (timing monitor), Week 9 (AES) and Week 11 (fault injection) |

The README files inside the TI example projects are TI's own and describe the examples, not this project.

## Security note

`everythin-to-sort/mqtt_client_CC3220SF_LAUNCHXL_freertos_ticlang/broker/certs/` tracks a CA private key (`ca.key`) and a broker private key (`server.key`). Treat them as public. Do not reuse that CA or broker key anywhere. The Fall 2026 Wi-Fi node makes its own CA with `dt_setup_security.py` and keeps its keys out of git.
