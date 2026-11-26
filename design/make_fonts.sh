#!/usr/bin/env bash
# Regenerate the LVGL fonts used by voice_ui.cpp. Keep the glyph lists in sync with
# the UI strings: lv_font_conv only embeds the characters listed here.
#
# Needs lv_font_conv (npm install lv_font_conv) and these fonts:
#   HarmonyOS Sans SC Bold/Regular  https://developer.huawei.com/consumer/cn/design/resource/
#   Cascadia Mono (SIL OFL)         https://github.com/microsoft/cascadia-code
#   Barlow Medium (SIL OFL)         https://github.com/jpt/barlow
# Override the paths below with environment variables if yours differ.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/../firmware/vibe_mic"
CONV="${LV_FONT_CONV:-npx lv_font_conv}"
BOLD="${FONT_BOLD:-C:/Windows/Fonts/HarmonyOS_Sans_SC_Bold.ttf}"
REG="${FONT_REGULAR:-C:/Windows/Fonts/HarmonyOS_Sans_SC_Regular.ttf}"
MONO="${FONT_MONO:-C:/Windows/Fonts/CascadiaMono.ttf}"
DIGITS="${FONT_DIGITS:-$HERE/fonts/Barlow-Medium.ttf}"
COMMON="--bpp 4 --format lvgl --no-compress --no-prefilter"

TITLE_CN="按住说话正在聆听允许继续吗？空闲工作中等你确认已完成出错了"
BUTTON_CN="发送完成拒绝批准输入停止额度"
# Body text can show any common Chinese (GB2312 level 1 + UI strings): the status page
# shows file names and task text. Edit design/body_glyphs.txt to change it.
BODY_CN="$(cat "$HERE/body_glyphs.txt")"

$CONV $COMMON --font "$BOLD" --range 0x20-0x7E --symbols "$TITLE_CN" --size 30 --lv-font-name ui_font_title -o "$OUT/ui_font_title.c"
$CONV $COMMON --font "$BOLD" --symbols "$BUTTON_CN" --size 22 --lv-font-name ui_font_button -o "$OUT/ui_font_button.c"
$CONV $COMMON --font "$REG" --range 0x20-0x7E --symbols "$BODY_CN" --size 16 --lv-font-name ui_font_body -o "$OUT/ui_font_body.c"
$CONV $COMMON --font "$DIGITS" --symbols "0123456789:" --size 56 --lv-font-name ui_font_timer -o "$OUT/ui_font_timer.c"
$CONV $COMMON --font "$MONO" --range 0x20-0x7E --size 20 --lv-font-name ui_font_mono -o "$OUT/ui_font_mono.c"
# Arduino finds LVGL as <lvgl.h>; drop lv_font_conv's "lvgl/lvgl.h" fallback.
sed -i '/^#ifdef LV_LVGL_H_INCLUDE_SIMPLE$/,/^#endif$/c\#include "lvgl.h"' "$OUT"/ui_font_*.c
echo FONTS OK
