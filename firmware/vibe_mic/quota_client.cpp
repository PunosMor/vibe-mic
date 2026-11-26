#include "quota_client.h"

#include <Arduino.h>
#include <Preferences.h>
#include <WiFi.h>
#include <math.h>
#include <time.h>
#include "esp_crt_bundle.h"
#include "esp_http_client.h"
#include "voice_ui.h"

namespace {
constexpr uint32_t kPeriodicRefreshMs = 10 * 60 * 1000;
constexpr size_t kBodyMax = 4096;

enum QuotaStatus : uint8_t { kIdle, kFetching, kOk, kNoWifi, kFailed, kNotConfigured };

struct QuotaResult {
  float used;
  float limit;
  float week;
  int resetMinutes;
  int daysLeft;
};

Preferences prefs;
String wifiSsid;
String wifiPass;
String quotaUrl;
String quotaKey;
TaskHandle_t fetchTask = nullptr;

// Written by the fetch task, consumed by quota_client_poll() on the UI thread.
portMUX_TYPE resultLock = portMUX_INITIALIZER_UNLOCKED;
QuotaResult pendingResult;
volatile bool resultReady = false;
volatile QuotaStatus status = kIdle;
QuotaStatus shownStatus = kIdle;

bool configured() {
  return wifiSsid.length() > 0 && quotaUrl.length() > 0 && quotaKey.length() > 0;
}

void loadConfig() {
  prefs.begin("vibemic", true);
  wifiSsid = prefs.getString("ssid", "");
  wifiPass = prefs.getString("pass", "");
  quotaUrl = prefs.getString("qurl", "");
  quotaKey = prefs.getString("qkey", "");
  prefs.end();
}

void startWifi() {
  if (wifiSsid.length() == 0) {
    return;
  }
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(wifiSsid.c_str(), wifiPass.c_str());
  // China Standard Time; the quota service's daily reset is expressed in +08:00.
  configTzTime("CST-8", "ntp.aliyun.com", "cn.pool.ntp.org", "pool.ntp.org");
}

// Minimal JSON helpers for the flat /v1/usage response: find "key": and read what follows.
const char *findValue(const char *body, const char *key) {
  char pattern[48];
  snprintf(pattern, sizeof(pattern), "\"%s\":", key);
  const char *at = strstr(body, pattern);
  if (!at) {
    return nullptr;
  }
  at += strlen(pattern);
  while (*at == ' ') {
    ++at;
  }
  return at;
}

float numberValue(const char *body, const char *key) {
  const char *at = findValue(body, key);
  return at && strncmp(at, "null", 4) != 0 ? strtof(at, nullptr) : 0.0f;
}

bool clockValid() {
  return time(nullptr) > 1700000000;
}

// "2026-12-13T02:05:51.787+08:00" -> days until it, and minutes until the next daily
// reset at the same time of day (the plan's anchor). -1 when unknown.
void expiryInfo(const char *body, int &daysLeft, int &resetMinutes) {
  daysLeft = -1;
  resetMinutes = -1;
  const char *at = findValue(body, "expires_at");
  if (!at || *at != '"' || !clockValid()) {
    return;
  }
  struct tm expires = {};
  if (sscanf(at + 1, "%d-%d-%dT%d:%d:%d", &expires.tm_year, &expires.tm_mon, &expires.tm_mday,
             &expires.tm_hour, &expires.tm_min, &expires.tm_sec) != 6) {
    return;
  }
  expires.tm_year -= 1900;
  expires.tm_mon -= 1;
  expires.tm_isdst = 0;
  time_t expiresAt = mktime(&expires);  // local time is CST, like the timestamp
  time_t now = time(nullptr);
  daysLeft = expiresAt > now ? (int)ceil((expiresAt - now) / 86400.0) : 0;

  struct tm reset;
  localtime_r(&now, &reset);
  reset.tm_hour = expires.tm_hour;
  reset.tm_min = expires.tm_min;
  reset.tm_sec = expires.tm_sec;
  time_t resetAt = mktime(&reset);
  if (resetAt <= now) {
    resetAt += 24 * 3600;
  }
  resetMinutes = (int)((resetAt - now) / 60);
}

bool fetchQuota(QuotaResult &result) {
  esp_http_client_config_t config = {};
  config.url = quotaUrl.c_str();
  config.timeout_ms = 8000;
  config.crt_bundle_attach = esp_crt_bundle_attach;  // verify the server against IDF's CA bundle
  esp_http_client_handle_t client = esp_http_client_init(&config);
  if (!client) {
    return false;
  }
  String auth = "Bearer " + quotaKey;
  esp_http_client_set_header(client, "Authorization", auth.c_str());
  esp_http_client_set_header(client, "User-Agent", "vibe-mic");
  bool ok = false;
  char *body = (char *)malloc(kBodyMax);
  esp_err_t openResult = body ? esp_http_client_open(client, 0) : ESP_ERR_NO_MEM;
  if (openResult != ESP_OK) {
    Serial.printf("QUOTA open failed: %s (internal free %u, largest %u)\n", esp_err_to_name(openResult),
                  (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                  (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
  }
  if (openResult == ESP_OK) {
    esp_http_client_fetch_headers(client);
    int code = esp_http_client_get_status_code(client);
    int length = 0;
    int got;
    while (length < (int)kBodyMax - 1 &&
           (got = esp_http_client_read(client, body + length, kBodyMax - 1 - length)) > 0) {
      length += got;
    }
    body[length] = '\0';
    if (code == 200 && strstr(body, "daily_limit_usd")) {
      result.used = numberValue(body, "daily_usage_usd");
      result.limit = numberValue(body, "daily_limit_usd");
      result.week = numberValue(body, "weekly_usage_usd");
      expiryInfo(body, result.daysLeft, result.resetMinutes);
      ok = true;
    } else {
      Serial.printf("QUOTA HTTP %d\n", code);
    }
  }
  free(body);
  esp_http_client_close(client);
  esp_http_client_cleanup(client);
  return ok;
}

void fetchLoop(void *) {
  for (;;) {
    // Wake on request, or periodically so the key's little bar stays roughly current.
    ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(kPeriodicRefreshMs));
    if (!configured()) {
      status = kNotConfigured;
      continue;
    }
    if (WiFi.status() != WL_CONNECTED) {
      status = kNoWifi;
      continue;
    }
    status = kFetching;
    QuotaResult result = {};
    if (fetchQuota(result)) {
      portENTER_CRITICAL(&resultLock);
      pendingResult = result;
      resultReady = true;
      portEXIT_CRITICAL(&resultLock);
      status = kOk;
    } else {
      status = kFailed;
    }
  }
}

void startTask() {
  if (!fetchTask) {
    // TLS needs a roomy stack; low priority on core 0, below the audio task.
    xTaskCreatePinnedToCore(fetchLoop, "quota", 12288, nullptr, 1, &fetchTask, 0);
  }
}

// "a|b" -> a, b (split at the first '|').
bool splitPair(char *text, char *&first, char *&second) {
  char *bar = strchr(text, '|');
  if (!bar) {
    return false;
  }
  *bar = '\0';
  first = text;
  second = bar + 1;
  return true;
}
}  // namespace

void quota_client_begin() {
  loadConfig();
  startWifi();
  if (configured()) {
    startTask();
  }
}

void quota_client_request() {
  if (!configured()) {
    status = kNotConfigured;
    return;
  }
  startTask();
  xTaskNotifyGive(fetchTask);
}

void quota_client_poll() {
  if (resultReady) {
    QuotaResult result;
    portENTER_CRITICAL(&resultLock);
    result = pendingResult;
    resultReady = false;
    portEXIT_CRITICAL(&resultLock);
    voice_ui_set_quota(result.used, result.limit, result.resetMinutes, result.daysLeft, result.week);
  }
  QuotaStatus now = status;
  if (now != shownStatus) {
    shownStatus = now;
    switch (now) {
      case kFetching: voice_ui_set_quota_status("正在更新"); break;
      case kNoWifi: voice_ui_set_quota_status("网络未连接"); break;
      case kFailed: voice_ui_set_quota_status("更新失败"); break;
      case kNotConfigured: voice_ui_set_quota_status("未连接网络"); break;
      default: voice_ui_set_quota_status(nullptr); break;
    }
  }
}

bool quota_client_handle_command(char *line) {
  char *first;
  char *second;
  if (strncmp(line, "WIFI ", 5) == 0 && splitPair(line + 5, first, second)) {
    prefs.begin("vibemic", false);
    prefs.putString("ssid", first);
    prefs.putString("pass", second);
    prefs.end();
    loadConfig();
    WiFi.disconnect();
    startWifi();
    if (configured()) {
      startTask();
    }
    Serial.println("OK WIFI");  // never echo the password
    return true;
  }
  if (strncmp(line, "QKEY ", 5) == 0 && splitPair(line + 5, first, second)) {
    prefs.begin("vibemic", false);
    prefs.putString("qurl", first);
    prefs.putString("qkey", second);
    prefs.end();
    loadConfig();
    if (configured()) {
      startTask();
    }
    Serial.println("OK QKEY");
    return true;
  }
  if (strcmp(line, "NET") == 0) {
    Serial.printf("NET ssid=%s wifi=%d ip=%s time=%d quota=%d heap=%u/%u\n", wifiSsid.c_str(),
                  (int)WiFi.status(), WiFi.localIP().toString().c_str(), (int)clockValid(), (int)configured(),
                  (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                  (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
    return true;
  }
  if (strcmp(line, "WIFISCAN") == 0) {
    int count = WiFi.scanNetworks();
    for (int i = 0; i < count; ++i) {
      Serial.printf("SCAN %s rssi=%d ch=%d\n", WiFi.SSID(i).c_str(), WiFi.RSSI(i), WiFi.channel(i));
    }
    Serial.println("SCAN END");
    return true;
  }
  return false;
}
