# Iris explicit OLED display control

Usage note for `#1363` / `#1543d` (installed on Neo 2026-12-14 as
`iris-agent-oled-v1`; live stop/text/start remains for Iris to try at her pace).

## Why explicit control

`common/neo/tools/hw_display.c` protects an active background animation
(`thread_display`, e.g. `Iris_formatted.gif`) and returns
`ERR BUSY display channel occupied` if `NEO_OLED_TEXT` (`iris_screen_text`) is
called while `thread_display` is running. On 2026-12-14 (Iris Forge note
`#1551`), Iris chose to keep that protection rather than silently preempting
her animation: *"Explicit beats implicit in my book."*

## Tools (bounded to 15 s)

- `iris_display_status` → `NEO_DISPLAY_STATUS` (function 271): reports
  `running`, `channel_busy`, `type`, and `exit`.
- `iris_display_stop` → `NEO_DISPLAY_STOP` (function 270): requests stopping
  the active display thread on Neo (queued on the ESP32 display service).
- `iris_display_start` → `NEO_DISPLAY_START` (function 269): starts or resumes
  a formatted GIF thread (`image`: 1..100 chars `[A-Za-z0-9_.-]`, no `..`;
  `interval_ms`: `1000..60000`, default `5000`).

## Recommended flow

1. **Check status:** call `iris_display_status` `{}`.
2. **Stop if busy:** if `channel_busy` is `true`, call `iris_display_stop` `{}`,
   then re-check `iris_display_status` `{}` until `channel_busy` is `false`.
3. **Write text:** call `iris_screen_text` `{"text": "Hello from Iris"}`.
4. **Optional resume:** if you want the background animation back, call
   `iris_display_start` `{"image": "Iris_formatted.gif", "interval_ms": 5000}`.
