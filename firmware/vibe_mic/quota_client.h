#pragma once

#include <stdint.h>

// Board-side quota lookup over WiFi: lets the "额度" key refresh on tap instead of
// waiting for the Claude Code hook. WiFi and the quota endpoint/key live in NVS and are
// written over USB serial (see quota_client_handle_command), never compiled in.

// Read the stored config; start WiFi, time sync and the background fetch task if set.
void quota_client_begin();

// Ask the background task to fetch now (e.g. when the quota card opens).
void quota_client_request();

// Call from loop(): moves finished results and status changes into the UI thread.
void quota_client_poll();

// Handle WIFI / QKEY / NET / WIFISCAN serial commands. Returns true if consumed.
bool quota_client_handle_command(char *line);
