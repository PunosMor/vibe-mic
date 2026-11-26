# Vibe Mic

把微雪 [ESP32-S3-Touch-LCD-4B](https://www.waveshare.net/wiki/ESP32-S3-Touch-LCD-4B) 开发板变成 vibe coding 桌面控制器：

- 按住说话（触发豆包输入法语音）、一键发送、一键批准；
- 屏幕上实时显示 Claude Code 在做什么（读文件、写代码、编译构建……），需要你确认时自动跳出来；
- 点「额度」查看用量：Claude 订阅（Pro / Max）的 5 小时和每周额度，或中转站套餐今天花了多少。

支持终端版 Claude Code、Claude 桌面 App 的 Code 页和 VS Code；Windows、macOS、Linux 都能用。

插上 USB 后，电脑会看到一个 USB 键盘、一个 USB 麦克风和一个串口，不需要安装任何驱动或常驻程序。

| 说话 | 录音中 | Claude Code 工作中 | 等你确认 | Claude 订阅额度 | 中转站额度 |
| --- | --- | --- | --- | --- | --- |
| ![](design/device/idle.png) | ![](design/device/listening.png) | ![](design/device/status-working.png) | ![](design/device/status-waiting.png) | ![](design/device/quota-plan.png) | ![](design/device/quota.png) |

## 怎么用

| 操作 | 效果 |
| --- | --- |
| 按住触摸屏面板 / 按住 BOOT 键 | 按住左 Alt（豆包输入法的语音快捷键），松开结束；两个页面都能按 |
| 左右滑动面板 | 在「说话」页和「状态」页之间切换 |
| 说话页：额度 | 打开额度卡并通过 WiFi 刷新，10 秒后或点一下自动关闭 |
| 说话页：发送 | Enter；Claude Code 确认收到后，右上角显示绿色「已发送」 |
| 状态页 · 等你确认：批准 / 拒绝 | Enter / Esc |
| 状态页 · 工作中：停止 / 输入 | Esc / 回到说话页 |

- 左上角红色「● 录音中」：电脑正在使用板子的麦克风（不管是哪个软件），没人用时不显示。
- 右上角：Claude Code 的状态（空闲 / 工作中 / 等你确认 / 已完成 / 出错了）。Claude Code 等你确认时，板子会自动跳到状态页，处理完自动回到说话页。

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
6. **Windows：关掉板子麦克风的「音频增强」。** 否则麦克风闲置一会儿后再打开，开头几秒会被 Windows 的降噪处理成静音，豆包的波纹是空白、录不上字。
   1. 按 `Win + R`，输入 `mmsys.cpl` 回车，打开「声音」窗口，切到「录制」页。
   2. 双击「麦克风 TinyUSB UAC1」。
   3. 在「高级」页去掉「启用音频增强」的勾；或在「增强」页勾上「禁用所有声音效果」。点「确定」。

### 2. Claude Code 插件（显示状态）

在 Claude Code 里输入：

```
/plugin marketplace add PunosMor/vibe-mic
/plugin install vibe-mic@vibe-mic
```

桌面 App 里也可以在 Code 页点「+ → 添加插件」，添加 `PunosMor/vibe-mic`。装好后新开一个会话就生效。

- 需要电脑上有 Python 3（只用标准库）。插件会依次尝试 `py -3` 和 `python3`；都没有时什么也不做，不会影响 Claude Code。
- 插件按 USB 设备号自动找到板子的串口。macOS 上如果插着多个 `usbmodem` 设备，用环境变量 `VIBE_MIC_PORT` 指定，例如 `/dev/cu.usbmodem101`。
- 之前手动在 `settings.json` 里配过 Vibe Mic hooks 的，装插件后把旧的删掉，否则每个事件会发两遍。

### 3. 额度（可选）

**Claude 订阅（Pro / Max，用 Claude 账号登录）：** 装好插件后在 Claude Code 里运行 `/vibe-mic:setup-statusline`，它会帮你在设置里加上状态栏。之后 Claude Code 每次更新状态栏时，都会把 5 小时额度和每周额度发给板子。

- 数据来自 Claude Code 官方状态栏（[文档](https://code.claude.com/docs/en/statusline)），只在终端版 Claude Code 里运行；桌面 App 用它自带的额度圆环。
- 用 API Key 或中转站时，Claude Code 不提供订阅额度，这一项不会显示。

**中转站（兼容 sub2api 的 `/v1/usage` 接口）：**

1. 新建 `~/.claude/vibe-mic/config.json`：

   ```json
   {"quota_url": "https://你的服务/v1/usage", "quota_key": "你的 key"}
   ```

2. 运行 `python tools/setup_board.py <电脑上连过的 WiFi 名>`（需要 `pip install pyserial`）。WiFi 密码从 Windows 保存的配置里读，不用手输；板子只支持 2.4 GHz。

WiFi 和 key 只保存在板子里，脚本不会打印。之后打开额度卡时板子会自己联网刷新，插件每分钟也会顺带推送一次。两种额度都配了时，显示最近收到的那一种。

## 目录

| 路径 | 内容 |
| --- | --- |
| `firmware/vibe_mic/vibe_mic.ino` | USB 键盘 / 麦克风、按键、串口命令 |
| `firmware/vibe_mic/voice_ui.cpp` | LVGL 界面 |
| `firmware/vibe_mic/quota_client.cpp` | 板子通过 WiFi 拉取额度 |
| `firmware/vibe_mic/es7210.*`、`audio_hal.h` | 麦克风 ADC 驱动（Espressif） |
| `firmware/vibe_mic/ui_font_*.c` | 字体，用 `design/make_fonts.sh` 生成 |
| `firmware/lv_conf.h` | LVGL 配置 |
| `claude-plugin/` | Claude Code 插件：hooks（状态）、状态栏脚本（订阅额度）、`/vibe-mic:setup-statusline` |
| `.claude-plugin/marketplace.json` | 让这个仓库可以直接作为插件市场添加 |
| `design/dots-preview.html` | 录音光点画法对比页（浏览器打开，用和板子相同的算法与 16 位色绘制） |
| `tools/screenshot.py` | 从真机截屏（用示例数据），更新 `design/device/` |
| `tools/setup_board.py` | 给板子配置 WiFi 和额度 key |

## 串口命令（115200，每行一条）

| 命令 | 作用 |
| --- | --- |
| `PING` | 回复 `PONG VIBEMIC 1 uptime=运行秒数 reset=上次启动原因`（crash / task-watchdog 等表示板子自己重启过） |
| `TASK` | 新任务，进度清零 |
| `STATE <idle\|working\|waiting\|done\|error> [动作\|对象]` | Agent 状态（由插件发送） |
| `QUOTA 已用 上限 重置分钟 剩余天数 本周已用` | 中转站额度（美元） |
| `PLAN 5小时% 重置分钟 每周% 重置分钟` | Claude 订阅额度（百分比，由状态栏发送） |
| `WIFI ssid\|密码`、`QKEY url\|key` | 存入 WiFi 和额度配置（不会回显） |
| `NET`、`WIFISCAN` | 查看网络状态 / 扫描 WiFi |
| `SHOT` | 导出屏幕帧缓冲（480×480 RGB565） |
| `PREVIEW <LISTEN\|STOP\|STATUS\|TALK\|QUOTA>` | 切到指定画面，不发送按键 |

## 许可

本项目代码使用 [MIT](LICENSE) 许可。第三方驱动和字体保留各自的许可，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
