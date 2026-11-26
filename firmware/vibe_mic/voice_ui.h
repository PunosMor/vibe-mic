#pragma once

#include <stdint.h>

using VoicePressCallback = void (*)(bool pressed);
using VoiceActionCallback = void (*)();

bool voice_ui_init(VoicePressCallback onTalk, VoiceActionCallback onApprove, VoiceActionCallback onSend,
                   VoiceActionCallback onCancel);
void voice_ui_loop();
void voice_ui_set_listening(bool listening);
void voice_ui_set_audio_level(uint32_t rms);
// The computer started / stopped recording from the board's microphone (any app).
// Safe to call from the USB event task.
void voice_ui_set_mic_in_use(bool inUse);
// Agent status pushed from Claude Code hooks: state is idle|working|waiting|done|error,
// tool/detail are short ASCII strings (may be empty).
void voice_ui_set_agent(const char *state, const char *tool, const char *detail);
// A new request was sent to the agent: restart the progress count on the status page.
void voice_ui_new_task();
// Today's plan usage in USD from the quota service; resetMinutes/daysLeft are -1 if unknown.
void voice_ui_set_quota(float used, float limit, int resetMinutes, int daysLeft, float weekUsed);
// Claude subscription usage from the Claude Code status line: percent used of the 5-hour
// and weekly limits (-1 when unknown) and minutes until each resets (-1 when unknown).
void voice_ui_set_plan_quota(float fivePct, int fiveResetMin, float weekPct, int weekResetMin);
// Short status shown on the quota card instead of "updated N minutes ago" (nullptr clears).
void voice_ui_set_quota_status(const char *text);
// Called when the quota card opens, so the board can fetch fresh numbers.
void voice_ui_set_quota_refresh(VoiceActionCallback onRefresh);
// Screen previews for the PREVIEW serial command (used when taking screenshots).
void voice_ui_show_status_page(bool show);
void voice_ui_show_quota(bool show);
void voice_ui_show_sent();  // the "已发送" moment after the send button, for screenshots

// The on-screen frame buffer (480x480 RGB565), dumped by the SHOT serial command.
const uint16_t *voice_ui_framebuffer();
