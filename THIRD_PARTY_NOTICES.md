# Third-party notices

The MIT license in `LICENSE` covers this project's own code. These parts come from elsewhere
and keep their own licenses:

| Files | Source | License |
| --- | --- | --- |
| `firmware/vibe_mic/es7210.cpp`, `es7210.h`, `audio_hal.h` | Espressif Systems, via Waveshare's ESP32-S3-Touch-LCD-4B examples | ESPRESSIF MIT License (header of each file) |
| `firmware/vibe_mic/pin_config.h`, `firmware/lv_conf.h` | [waveshareteam/ESP32-S3-Touch-LCD-4B](https://github.com/waveshareteam/ESP32-S3-Touch-LCD-4B) board examples | Apache-2.0 (`lv_conf.h` is LVGL's MIT-licensed template) |
| `firmware/vibe_mic/ui_font_title.c`, `ui_font_button.c`, `ui_font_body.c` | Bitmap subsets of HarmonyOS Sans SC (Huawei) | [HarmonyOS Sans Fonts License](https://developer.huawei.com/consumer/cn/design/resource/), free to use and embed |
| `firmware/vibe_mic/ui_font_mono.c` | Bitmap subset of Cascadia Mono (Microsoft) | SIL Open Font License 1.1 |
| `firmware/vibe_mic/ui_font_timer.c`, `design/fonts/Barlow-Medium.ttf` | Barlow, The Barlow Project Authors | SIL Open Font License 1.1 (`design/fonts/OFL.txt`) |

Libraries installed through the Arduino Library Manager are not included here: GFX Library
for Arduino (BSD), LVGL (MIT), SensorLib (MIT).
