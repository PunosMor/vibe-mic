# Vibe Mic

把微雪 [ESP32-S3-Touch-LCD-4B](https://www.waveshare.net/wiki/ESP32-S3-Touch-LCD-4B) 开发板变成 vibe coding 桌面控制器：

- 按住说话（触发豆包输入法语音）、一键发送、一键批准；
- 屏幕上实时显示 Claude Code 在做什么（读文件、写代码、编译构建……），需要你确认时自动跳出来；
- 点「额度」查看 AI 套餐今天用了多少（板子自己联网刷新）。

插上 USB 后，电脑会看到一个 USB 键盘、一个 USB 麦克风和一个串口，不需要安装任何驱动或常驻程序。

| 说话 | 录音中 | Claude Code 工作中 | 等你确认 | 额度 |
| --- | --- | --- | --- | --- |
| ![](design/device/idle.png) | ![](design/device/listening.png) | ![](design/device/status-working.png) | ![](design/device/status-waiting.png) | ![](design/device/quota.png) |

## 怎么用

| 操作 | 效果 |
| --- | --- |
| 按住触摸屏面板 / 按住 BOOT 键 | 按住左 Alt（豆包输入法的语音快捷键），松开结束 |
| 左右滑动面板 | 在「说话」页和「状态」页之间切换 |
| 说话页：额度 | 打开额度卡并通过 WiFi 刷新，10 秒后或点一下自动关闭 |
| 说话页：发送 | Enter |
| 状态页 · 等你确认：批准 / 拒绝 | Enter / Esc |
| 状态页 · 工作中：停止 / 输入 | Esc / 回到说话页 |

语音快捷键在 `firmware/vibe_mic/vibe_mic.ino` 的 `voiceSetPressed` 里改。

## 安装

### 1. 固件

1. Arduino IDE 安装 **esp32 开发板包 3.3.x**（Espressif）。
2. 库管理器安装：**GFX Library for Arduino 1.6.9**、**lvgl 9.3.0**、**SensorLib 0.3.1**。
3. 把 `firmware/lv_conf.h` 复制到 Arduino 的 `libraries` 文件夹，与 `lvgl` 文件夹并列。
4. 打开 `firmware/vibe_mic/vibe_mic.ino`，开发板选 **ESP32S3 Dev Module**，然后设置：

   | 选项 | 值 |
   | --- | --- |
   | PSRAM | OPI PSRAM |
   | Flash Size | 16MB |
   | Partition Scheme | 16M Flash (3MB APP/9.9MB FATFS) |
   | USB Mode | USB-OTG (TinyUSB) |
   | USB CDC On Boot | Enabled |

5. 上传。如果找不到端口或上传失败：按住 BOOT，按一下 RST，松开 BOOT，再上传。

### 2. 显示 Claude Code 状态（Windows）

1. 把 `claude_hooks/vibe_mic_hook.py` 复制到 `~/.claude/hooks/`。
2. 把 `claude_hooks/settings-snippet.json` 里的 `hooks` 合并进 `~/.claude/settings.json`。
3. 如果命令行里的 `python` 不是真正的 Python（例如微软商店的占位程序），改成 Python 的完整路径。

hook 只用 Python 标准库，按 USB 设备号自动找到板子的串口；板子没插时什么也不做，也不会拖慢 Claude Code。脚本放在 `~/.claude/hooks/` 而不是仓库里，是因为 Windows 上中文路径传给 hook 会乱码。

### 3. 额度（可选）

额度卡读取兼容 sub2api 的 `/v1/usage` 接口（`daily_usage_usd`、`daily_limit_usd`、`weekly_usage_usd`、`expires_at`）。

1. 新建 `~/.claude/hooks/vibe_mic.json`：

   ```json
   {"quota_url": "https://你的服务/v1/usage", "quota_key": "你的 key"}
   ```

2. 运行 `python tools/setup_board.py <电脑上连过的 WiFi 名>`（需要 `pip install pyserial`）。WiFi 密码从 Windows 保存的配置里读，不用手输；板子只支持 2.4 GHz。

WiFi 和 key 只保存在板子里，脚本不会打印。之后打开额度卡时板子会自己刷新，hook 每分钟也会顺带推送一次。

## 目录

| 路径 | 内容 |
| --- | --- |
| `firmware/vibe_mic/vibe_mic.ino` | USB 键盘 / 麦克风、按键、串口命令 |
| `firmware/vibe_mic/voice_ui.cpp` | LVGL 界面 |
| `firmware/vibe_mic/quota_client.cpp` | 板子通过 WiFi 拉取额度 |
| `firmware/vibe_mic/es7210.*`、`audio_hal.h` | 麦克风 ADC 驱动（Espressif） |
| `firmware/vibe_mic/ui_font_*.c` | 字体，用 `design/make_fonts.sh` 生成 |
| `firmware/lv_conf.h` | LVGL 配置 |
| `claude_hooks/` | Claude Code hook 脚本和配置片段 |
| `design/dots-preview.html` | 录音光点画法对比页（浏览器打开，用和板子相同的算法与 16 位色绘制） |
| `tools/screenshot.py` | 从真机截屏（用示例数据），更新 `design/device/` |
| `tools/setup_board.py` | 给板子配置 WiFi 和额度 key |

## 串口命令（115200，每行一条）

| 命令 | 作用 |
| --- | --- |
| `PING` | 回复 `PONG VIBEMIC 1` |
| `TASK` | 新任务，进度清零 |
| `STATE <idle\|working\|waiting\|done\|error> [动作\|对象]` | Agent 状态（由 hook 发送） |
| `QUOTA 已用 上限 重置分钟 剩余天数 本周已用` | 额度数据 |
| `WIFI ssid\|密码`、`QKEY url\|key` | 存入 WiFi 和额度配置（不会回显） |
| `NET`、`WIFISCAN` | 查看网络状态 / 扫描 WiFi |
| `SHOT` | 导出屏幕帧缓冲（480×480 RGB565） |
| `PREVIEW <LISTEN\|STOP\|STATUS\|TALK\|QUOTA>` | 切到指定画面，不发送按键 |

## 许可

本项目代码使用 [MIT](LICENSE) 许可。第三方驱动和字体保留各自的许可，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
