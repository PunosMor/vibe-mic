#include <Arduino.h>
#include <Wire.h>
#include <USB.h>
#include <USBHIDKeyboard.h>
#include <USBAudioCard.h>
#include <driver/i2s.h>
#include <math.h>
#include "es7210.h"
#include "pin_config.h"
#include "voice_ui.h"
#include "quota_client.h"

// LVGL renders from loop(); the default 8 KB loop stack is too small for it.
SET_LOOP_TASK_STACK_SIZE(32 * 1024);

void voiceSetPressed(bool pressed);

// The computer opened or closed the board's microphone (USB audio streaming on/off),
// whichever app it was: drives the "录音中" indicator.
void onAudioInterface(void *, esp_event_base_t, int32_t, void *eventData) {
  auto *data = (arduino_usb_audio_card_event_data_t *)eventData;
  if (data->interface_enable.interface == UAC_INTERFACE_MIC) {
    voice_ui_set_mic_in_use(data->interface_enable.enable);
  }
}

namespace {
constexpr uint32_t kSampleRate = 16000;
constexpr uint32_t kFrameMs = 10;
constexpr size_t kFrameSamples = kSampleRate * kFrameMs / 1000;
constexpr i2s_port_t kI2sPort = I2S_NUM_1;
constexpr uint8_t kBootButton = 0;
constexpr uint32_t kDebounceMs = 25;
// MIC1 (the left I2S slot) carries the onboard microphone. 0 dB was far too quiet
// for speech recognition (ambient peaks of ~40/32767), so use analog gain here.
constexpr es7210_gain_value_t kMicGain = GAIN_30DB;

USBHIDKeyboard keyboard;
USBAudioCard audio(kSampleRate, UAC_BPS_16, UAC_SPK_NONE, UAC_MIC_MONO);
int16_t audioFrame[kFrameSamples];
bool uiReady = false;
bool rawPressed = false;
bool stablePressed = false;
bool voicePressed = false;
// BOOT (GPIO0) only counts after it has been seen released once since boot.
bool bootArmed = false;
uint32_t rawChangedAt = 0;
uint8_t pendingMod = 0;
uint8_t pendingKey = 0;
uint32_t releaseKeyAt = 0;

// A key plus an optional modifier, e.g. Ctrl+Enter.
struct KeyChord {
  uint8_t mod;
  uint8_t key;
};

// Approve and send are both Enter in Claude Code, Codex and Kimi Code.
constexpr KeyChord kApproveKey = {0, KEY_RETURN};
constexpr KeyChord kSendKey = {0, KEY_RETURN};

bool initMicrophone() {
  audio_hal_codec_config_t codecConfig = {
    .adc_input = AUDIO_HAL_ADC_INPUT_ALL,
    .codec_mode = AUDIO_HAL_CODEC_MODE_ENCODE,
    .i2s_iface = {
      .mode = AUDIO_HAL_MODE_SLAVE,
      .fmt = AUDIO_HAL_I2S_NORMAL,
      .samples = AUDIO_HAL_16K_SAMPLES,
      .bits = AUDIO_HAL_BIT_LENGTH_16BITS,
    },
  };

  esp_err_t result = es7210_adc_init(&Wire, &codecConfig);
  result |= es7210_adc_config_i2s(codecConfig.codec_mode, &codecConfig.i2s_iface);
  result |= es7210_adc_set_gain(
    (es7210_input_mics_t)(ES7210_INPUT_MIC1 | ES7210_INPUT_MIC2),
    kMicGain
  );
  result |= es7210_adc_set_gain(
    (es7210_input_mics_t)(ES7210_INPUT_MIC3 | ES7210_INPUT_MIC4),
    GAIN_37_5DB
  );
  result |= es7210_adc_ctrl_state(codecConfig.codec_mode, AUDIO_HAL_CTRL_START);
  if (result != ESP_OK) {
    Serial.printf("ES7210 init failed: 0x%08lx\n", (unsigned long)result);
    return false;
  }

  i2s_config_t i2sConfig = {
    .mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX),
    .sample_rate = kSampleRate,
    .bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT,
    .channel_format = I2S_CHANNEL_FMT_ALL_LEFT,
    .communication_format = I2S_COMM_FORMAT_STAND_I2S,
    .intr_alloc_flags = ESP_INTR_FLAG_LEVEL1,
    // 8 x 256 frames = 128 ms of headroom if the audio task is briefly delayed.
    .dma_buf_count = 8,
    .dma_buf_len = 256,
    .use_apll = false,
    .tx_desc_auto_clear = true,
    .fixed_mclk = 0,
    .mclk_multiple = I2S_MCLK_MULTIPLE_256,
    .bits_per_chan = I2S_BITS_PER_CHAN_16BIT,
    .chan_mask = (i2s_channel_t)(I2S_TDM_ACTIVE_CH0 | I2S_TDM_ACTIVE_CH1),
  };
  i2s_pin_config_t pins = {};
  // Every unused pin must be I2S_PIN_NO_CHANGE: a zero-initialised data_out_num would
  // route I2S output onto GPIO0 (the BOOT button) and make it read as "pressed".
  pins.mck_io_num = PIN_ES7210_MCLK;
  pins.bck_io_num = PIN_ES7210_BCLK;
  pins.ws_io_num = PIN_ES7210_LRCK;
  pins.data_out_num = I2S_PIN_NO_CHANGE;
  pins.data_in_num = PIN_ES7210_DIN;

  result = i2s_driver_install(kI2sPort, &i2sConfig, 0, nullptr);
  if (result == ESP_OK) {
    result = i2s_set_pin(kI2sPort, &pins);
  }
  if (result == ESP_OK) {
    result = i2s_zero_dma_buffer(kI2sPort);
  }
  if (result != ESP_OK) {
    Serial.printf("I2S init failed: %s\n", esp_err_to_name(result));
    i2s_driver_uninstall(kI2sPort);
    return false;
  }
  return true;
}

// Microphone capture runs in its own task so full-screen LVGL redraws in loop()
// can never starve the I2S DMA ring or the USB audio FIFO.
void audioTask(void *) {
  for (;;) {
    size_t bytesRead = 0;
    esp_err_t result = i2s_read(kI2sPort, audioFrame, sizeof(audioFrame), &bytesRead, pdMS_TO_TICKS(50));
    if (result != ESP_OK || bytesRead != sizeof(audioFrame)) {
      continue;
    }
    // Frame loudness drives the voice sweep on screen.
    uint64_t frameSum = 0;
    for (size_t i = 0; i < kFrameSamples; ++i) {
      int32_t sample = audioFrame[i];
      frameSum += (uint64_t)(sample * sample);
    }
    voice_ui_set_audio_level((uint32_t)sqrtf(frameSum / (float)kFrameSamples));
    audio.write(audioFrame, bytesRead);
  }
}

void updateButton() {
  bool pressed = digitalRead(kBootButton) == LOW;
  uint32_t now = millis();
  if (pressed != rawPressed) {
    rawPressed = pressed;
    rawChangedAt = now;
  }
  if (rawPressed != stablePressed && now - rawChangedAt >= kDebounceMs) {
    stablePressed = rawPressed;
    if (!stablePressed) {
      bootArmed = true;
    }
    if (bootArmed) {
      voiceSetPressed(stablePressed);
    }
  }
}

void releasePendingChord() {
  if (pendingKey) {
    keyboard.release(pendingKey);
  }
  if (pendingMod) {
    keyboard.release(pendingMod);
  }
  pendingKey = 0;
  pendingMod = 0;
}

// Tap a chord: press now, release ~30 ms later from loop() so the host sees a clean press.
void queueChord(KeyChord chord) {
  if (!chord.key) {
    return;
  }
  releasePendingChord();
  pendingMod = chord.mod;
  pendingKey = chord.key;
  releaseKeyAt = millis() + 30;
  if (pendingMod) {
    keyboard.press(pendingMod);
  }
  keyboard.press(pendingKey);
}

void processPendingKey() {
  if (pendingKey && (int32_t)(millis() - releaseKeyAt) >= 0) {
    releasePendingChord();
  }
}
}

void voiceSetPressed(bool pressed) {
  if (voicePressed == pressed) {
    return;
  }
  voicePressed = pressed;
  if (pressed) {
    keyboard.press(KEY_LEFT_ALT);
  } else {
    keyboard.release(KEY_LEFT_ALT);
  }
  if (uiReady) {
    voice_ui_set_listening(pressed);
  }
}

void voiceApprove() {
  queueChord(kApproveKey);
}

void voiceSend() {
  queueChord(kSendKey);
}

void voiceCancel() {
  voiceSetPressed(false);
  queueChord({0, KEY_ESC});
}

void setup() {
  Serial.begin(115200);
  USB.productName("Vibe Coding Mic");
  USB.manufacturerName("Vibe Mic");
  keyboard.begin();
  audio.onEvent(ARDUINO_USB_AUDIO_CARD_INTERFACE_ENABLE_EVENT, onAudioInterface);
  audio.begin();
  USB.begin();

  pinMode(kBootButton, INPUT_PULLUP);
  rawPressed = digitalRead(kBootButton) == LOW;
  stablePressed = rawPressed;
  bootArmed = !rawPressed;
  rawChangedAt = millis();

  uiReady = voice_ui_init(voiceSetPressed, voiceApprove, voiceSend, voiceCancel);
  if (!uiReady) {
    Serial.println("UI INIT FAILED");
  }
  // Core 0, above loop() priority; loop() (UI, keys) stays on core 1.
  if (initMicrophone() &&
      xTaskCreatePinnedToCore(audioTask, "audio", 4096, nullptr, 5, nullptr, 0) != pdPASS) {
    Serial.println("AUDIO TASK FAILED");
  }
  voiceSetPressed(stablePressed && bootArmed);
  // Quota over WiFi: opening the quota card asks the board to fetch fresh numbers.
  voice_ui_set_quota_refresh(quota_client_request);
  quota_client_begin();
}

// Line-based serial protocol (USB CDC, 115200, '\n' terminated):
//   PING                                  -> "PONG VIBEMIC 1 uptime=<s> reset=<why it last started>"
//   WIFI ssid|pass, QKEY url|key, NET, WIFISCAN  -> board WiFi + quota config (quota_client.cpp)
//   TASK                                  -> a new request: reset the progress count
//   STATE <idle|working|waiting|done|error> [action|detail]
//                                         -> agent status from Claude Code hooks
//                                            (see claude_hooks/vibe_mic_hook.py)
//   QUOTA used limit reset_min days_left week -> relay plan usage (USD) for the quota card
//   PLAN five_pct five_reset_min week_pct week_reset_min
//                                         -> Claude subscription usage (percent) from the
//                                            Claude Code status line
//   SHOT                                  -> dump the frame buffer (raw RGB565, 480x480);
//                                            tools/screenshot.py turns it into a PNG
//   PREVIEW <LISTEN|STOP|STATUS|TALK|QUOTA|SENT>
//                                         -> show a screen without sending keys (for screenshots)
bool previewWave = false;
char commandLine[512];  // UTF-8: a Chinese character takes 3 bytes
size_t commandLength = 0;

void dumpFramebuffer() {
  const uint8_t *pixels = (const uint8_t *)voice_ui_framebuffer();
  const size_t total = BOARD_LCD_WIDTH * BOARD_LCD_HEIGHT * 2;
  Serial.printf("FBSTART %d %d\n", BOARD_LCD_WIDTH, BOARD_LCD_HEIGHT);
  for (size_t offset = 0; offset < total; offset += 4096) {
    size_t chunk = total - offset < 4096 ? total - offset : 4096;
    Serial.write(pixels + offset, chunk);
  }
  Serial.flush();
  Serial.println("FBEND");
}

// "STATE working Bash|npm run test" -> state "working", tool "Bash", detail "npm run test".
void handleState(char *args) {
  char *state = args;
  char *rest = strchr(args, ' ');
  const char *tool = "";
  const char *detail = "";
  if (rest) {
    *rest++ = '\0';
    char *bar = strchr(rest, '|');
    if (bar) {
      *bar = '\0';
      tool = rest;
      detail = bar + 1;
    } else {
      detail = rest;
    }
  }
  voice_ui_set_agent(state, tool, detail);
  Serial.printf("OK STATE %s\n", state);
}

void handleCommand(char *line) {
  if (quota_client_handle_command(line)) {
    return;
  }
  if (strcmp(line, "PING") == 0) {
    // Uptime and the reason for the last start tell whether the board restarted by itself.
    static const char *const kReasons[] = {"unknown", "power-on", "external", "software", "crash",
                                           "interrupt-watchdog", "task-watchdog", "watchdog",
                                           "deep-sleep", "brownout", "sdio", "usb", "jtag", "efuse",
                                           "power-glitch", "cpu-lockup"};
    const unsigned reason = (unsigned)esp_reset_reason();
    Serial.printf("PONG VIBEMIC 1 uptime=%lus reset=%s\n", (unsigned long)(millis() / 1000),
                  reason < sizeof(kReasons) / sizeof(kReasons[0]) ? kReasons[reason] : "other");
  } else if (strncmp(line, "TASK", 4) == 0) {
    voice_ui_new_task();
  } else if (strncmp(line, "STATE ", 6) == 0) {
    handleState(line + 6);
  } else if (strncmp(line, "QUOTA ", 6) == 0) {
    // "QUOTA used limit reset_minutes days_left week_used"
    float used = 0, limit = 0, week = 0;
    int resetMinutes = -1, daysLeft = -1;
    if (sscanf(line + 6, "%f %f %d %d %f", &used, &limit, &resetMinutes, &daysLeft, &week) >= 2) {
      voice_ui_set_quota(used, limit, resetMinutes, daysLeft, week);
      Serial.println("OK QUOTA");
    }
  } else if (strncmp(line, "PLAN ", 5) == 0) {
    float five = -1, week = -1;
    int fiveReset = -1, weekReset = -1;
    if (sscanf(line + 5, "%f %d %f %d", &five, &fiveReset, &week, &weekReset) >= 1) {
      voice_ui_set_plan_quota(five, fiveReset, week, weekReset);
    }
  } else if (strcmp(line, "SHOT") == 0) {
    dumpFramebuffer();
  } else if (strcmp(line, "PREVIEW LISTEN") == 0) {
    previewWave = true;
    voice_ui_set_listening(true);
    voice_ui_set_mic_in_use(true);  // as if the computer were recording
  } else if (strcmp(line, "PREVIEW STOP") == 0) {
    previewWave = false;
    voice_ui_set_listening(false);
    voice_ui_set_mic_in_use(false);
  } else if (strcmp(line, "PREVIEW STATUS") == 0) {
    voice_ui_show_status_page(true);
  } else if (strcmp(line, "PREVIEW QUOTA") == 0) {
    voice_ui_show_quota(true);
  } else if (strcmp(line, "PREVIEW SENT") == 0) {
    voice_ui_show_sent();
  } else if (strcmp(line, "PREVIEW TALK") == 0) {
    voice_ui_show_status_page(false);
  }
}

void readSerialCommands() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') {
      continue;
    }
    if (c == '\n') {
      commandLine[commandLength] = '\0';
      if (commandLength > 0) {
        handleCommand(commandLine);
      }
      commandLength = 0;
    } else if (commandLength < sizeof(commandLine) - 1) {
      commandLine[commandLength++] = c;
    }
  }
}

void loop() {
  readSerialCommands();
  quota_client_poll();
  if (previewWave) {
    // Fake speech for previews: a syllable roughly every 450 ms.
    uint32_t phase = millis() % 450;
    voice_ui_set_audio_level(phase < 180 ? 2600 - phase * 6 : 120);
  }
  updateButton();
  processPendingKey();
  if (uiReady) {
    voice_ui_loop();
  }
  delay(1);
}
