#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <ctype.h>
#include <math.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "esp_wifi.h"
#include "esp_wifi_default.h"
#include "esp_netif.h"
#include "esp_log.h"
#include "esp_http_server.h"
#include "esp_system.h"
#include "cJSON.h"

#include "provisioning_config.h"
#include "softap_provisioning.h"
#include "config_manager.h"
#include "network_reconfig.h"

static const char *TAG = "SOFTAP_SETUP";
#define SETUP_TIMEOUT_MS 300000
#define WIFI_TEST_TIMEOUT_MS 25000
#define MAX_BODY 1024

_Static_assert(sizeof(SOFTAP_SETUP_PASSWORD) >= 9 &&
               sizeof(SOFTAP_SETUP_PASSWORD) <= 64,
               "SoftAP password must be 8-63 characters");
_Static_assert(sizeof(SOFTAP_SETUP_SSID) >= 2 &&
               sizeof(SOFTAP_SETUP_SSID) <= 33,
               "SoftAP SSID must be 1-32 bytes");

typedef struct {
    wifi_config_t station;
    char broker_host[129];
    int broker_port;
} setup_request_t;

// Accessed by the HTTP server task; queue survives until httpd_stop().
static QueueHandle_t s_requests;
static bool s_submitted;

static void clear_secret(void *data, size_t len)
{
    volatile unsigned char *p = data;
    while (len--) *p++ = 0;
}

static const char SETUP_HTML[] =
    "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "<title>Smart Light Setup</title><style>"
    "*{box-sizing:border-box}body{margin:0;background:#101522;color:#e4e7ec;"
    "font:16px system-ui,sans-serif;padding:24px}main{max-width:440px;margin:20px auto;"
    "padding:24px;background:#1c2535;border-radius:20px}h1{margin-top:0}"
    "label{display:block;margin:16px 0 6px}input,button{width:100%;padding:12px;"
    "font:inherit;border-radius:10px;border:1px solid #697586}input{background:#101522;"
    "color:#fff}button{margin-top:24px;background:#a5d6b5;color:#10271b;"
    "font-weight:700}p{line-height:1.5}#status{white-space:pre-wrap}"
    "</style></head><body><main><h1>Smart Light</h1>"
    "<p>Local network setup. Use a trusted 2.4 GHz WPA2 Wi-Fi network.</p>"
    "<form id='setup' autocomplete='off'>"
    "<label for='ssid'>Wi-Fi SSID</label><input id='ssid' required maxlength='32'>"
    "<label for='pw'>Wi-Fi password</label><input id='pw' type='password' required "
    "minlength='8' maxlength='63' autocomplete='new-password'>"
    "<label for='host'>MQTT broker host</label><input id='host' required maxlength='128' "
    "placeholder='Laptop LAN IP or hostname' autocapitalize='none'>"
    "<label for='port'>MQTT broker port</label><input id='port' type='number' "
    "min='1' max='65535' value='1884' required>"
    "<button id='save' type='submit'>SAVE &amp; CONNECT</button></form>"
    "<p id='status' role='status'></p>"
    "<p>After submitting, SmartLight-Setup will disconnect while the device tests Wi-Fi. "
    "Check the serial monitor. If Wi-Fi fails, reconnect to SmartLight-Setup and try again.</p>"
    "</main><script>const el=id=>document.getElementById(id);"
    "el('setup').addEventListener('submit',async e=>{e.preventDefault();"
    "el('save').disabled=true;el('status').textContent='Submitting configuration...';"
    "try{const r=await fetch('/api/setup',{method:'POST',headers:{"
    "'Content-Type':'application/json','X-SmartLight-Setup':'1'},"
    "body:JSON.stringify({ssid:el('ssid').value,password:el('pw').value,"
    "host:el('host').value.trim(),port:Number(el('port').value)})});"
    "const msg=await r.text();el('status').textContent=msg;"
    "if(!r.ok){el('save').disabled=false;}else{el('pw').value='';}}"
    "catch(_){el('status').textContent='Connection interrupted. Check the serial monitor before retrying.';"
    "el('save').disabled=false;}});</script></body></html>";

static bool header_equals(httpd_req_t *req, const char *name, const char *expected)
{
    char value[64];
    return httpd_req_get_hdr_value_str(req, name, value, sizeof(value)) == ESP_OK &&
           strcmp(value, expected) == 0;
}

static bool local_host(httpd_req_t *req)
{
    return header_equals(req, "Host", "192.168.4.1") ||
           header_equals(req, "Host", "192.168.4.1:80");
}

static esp_err_t reply(httpd_req_t *req, const char *status, const char *message)
{
    httpd_resp_set_status(req, status);
    httpd_resp_set_type(req, "text/plain; charset=utf-8");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_sendstr(req, message);
}

static esp_err_t root_handler(httpd_req_t *req)
{
    if (!local_host(req)) return reply(req, "403 Forbidden", "Local setup only.");
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_hdr(req, "X-Frame-Options", "DENY");
    return httpd_resp_sendstr(req, SETUP_HTML);
}

static esp_err_t favicon_handler(httpd_req_t *req)
{
    return reply(req, "204 No Content", "");
}

static bool valid_host(const char *host)
{
    size_t n = strlen(host);
    if (n == 0 || n > 128) return false;
    for (size_t i = 0; i < n; ++i) {
        unsigned char ch = (unsigned char)host[i];
        if (!isalnum(ch) && ch != '.' && ch != '-') return false;
    }
    return true;
}

static esp_err_t setup_handler(httpd_req_t *req)
{
    if (!local_host(req) || !header_equals(req, "X-SmartLight-Setup", "1") ||
        !header_equals(req, "Content-Type", "application/json")) {
        return reply(req, "403 Forbidden", "Use the local setup page.");
    }
    if (s_submitted) return reply(req, "409 Conflict", "Setup already submitted.");
    if (req->content_len == 0 || req->content_len > MAX_BODY) {
        return reply(req, "400 Bad Request", "Invalid request size.");
    }

    char body[MAX_BODY + 1] = {0};
    setup_request_t candidate = {0};
    cJSON *json = NULL;
    size_t received = 0;
    const char *error = "Invalid configuration. Check all fields.";
    esp_err_t result;
    while (received < req->content_len) {
        int n = httpd_req_recv(req, body + received, req->content_len - received);
        if (n <= 0) {
            clear_secret(body, sizeof(body));
            return ESP_FAIL; // Close the request on receive failure/timeout.
        }
        received += (size_t)n;
    }
    if (memchr(body, '\0', received) || strstr(body, "\\u0000")) goto invalid;
    json = cJSON_ParseWithLengthOpts(body, received + 1, NULL, true);
    if (!cJSON_IsObject(json)) goto invalid;
    const cJSON *ssid = cJSON_GetObjectItemCaseSensitive(json, "ssid");
    const cJSON *password = cJSON_GetObjectItemCaseSensitive(json, "password");
    const cJSON *host = cJSON_GetObjectItemCaseSensitive(json, "host");
    const cJSON *port = cJSON_GetObjectItemCaseSensitive(json, "port");
    if (!cJSON_IsString(ssid) || !cJSON_IsString(password) ||
        !cJSON_IsString(host) || !cJSON_IsNumber(port)) goto invalid;
    size_t sn = strlen(ssid->valuestring), pn = strlen(password->valuestring);
    if (sn == 0 || sn > sizeof(candidate.station.sta.ssid) ||
        pn < 8 || pn > 63 || !valid_host(host->valuestring) ||
        !isfinite(port->valuedouble) || port->valuedouble < 1 ||
        port->valuedouble > 65535 || port->valuedouble != (double)port->valueint) {
        goto invalid;
    }
    memcpy(candidate.station.sta.ssid, ssid->valuestring, sn);
    memcpy(candidate.station.sta.password, password->valuestring, pn);
    candidate.station.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    candidate.station.sta.pmf_cfg.capable = true;
    candidate.station.sta.pmf_cfg.required = false;
    memcpy(candidate.broker_host, host->valuestring, strlen(host->valuestring) + 1);
    candidate.broker_port = port->valueint;
    clear_secret(password->valuestring, pn);
    cJSON_Delete(json);
    clear_secret(body, sizeof(body));

    // A single request per physical setup session. Acknowledgement means queued,
    // not that Wi-Fi or MQTT has connected.
    s_submitted = true;
    result = reply(req, "202 Accepted", "Configuration received. Testing Wi-Fi shortly. Check the serial monitor for the result.");
    if (xQueueSend(s_requests, &candidate, 0) != pdPASS) {
        ESP_LOGE(TAG, "Unable to queue setup request");
        s_submitted = false;
    }
    clear_secret(&candidate, sizeof(candidate));
    return result;

invalid:
    if (json) cJSON_Delete(json);
    clear_secret(body, sizeof(body));
    clear_secret(&candidate, sizeof(candidate));
    return reply(req, "400 Bad Request", error);
}

// Called only after AP and HTTP server have been stopped. The caller holds
// PROVISIONING_BIT so the original network handler will not auto-connect.
static esp_err_t test_and_save(setup_request_t *candidate)
{
    esp_err_t err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    bool started = false;
    bool connected = false;
    if (err != ESP_OK) goto done;
    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err != ESP_OK) goto done;
    err = esp_wifi_set_config(WIFI_IF_STA, &candidate->station);
    if (err != ESP_OK) goto done;
    err = esp_wifi_start();
    if (err != ESP_OK) goto done;
    started = true;
    err = esp_wifi_connect();
    if (err != ESP_OK) goto done;
    ESP_LOGI(TAG, "Testing new Wi-Fi configuration (RAM only)");
    const TickType_t began = xTaskGetTickCount();
    while ((xTaskGetTickCount() - began) < pdMS_TO_TICKS(WIFI_TEST_TIMEOUT_MS)) {
        esp_netif_t *sta = esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
        esp_netif_ip_info_t ip = {0};
        wifi_ap_record_t ap = {0};
        if (sta && esp_netif_is_netif_up(sta) &&
            esp_wifi_sta_get_ap_info(&ap) == ESP_OK &&
            esp_netif_get_ip_info(sta, &ip) == ESP_OK && ip.ip.addr != 0) {
            connected = true;
            ESP_LOGI(TAG, "New Wi-Fi connected, DHCP address obtained");
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(250));
    }
    err = connected ? ESP_OK : ESP_ERR_TIMEOUT;

done:
    if (started) {
        esp_err_t stop = esp_wifi_stop();
        if (err == ESP_OK) err = stop;
    }
    if (err != ESP_OK) return err; // Reboot without committing candidate.
    // The RAM test has ended. Reinitialize the stopped Wi-Fi driver
    // so that its cached configuration cannot be mistaken for a flash write.
    ESP_LOGI(TAG, "Reinitializing Wi-Fi driver before persistent save");
    err = esp_wifi_deinit();
    if (err != ESP_OK) return err;
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&init);
    if (err != ESP_OK) return err;
    err = esp_wifi_set_storage(WIFI_STORAGE_FLASH);
    if (err != ESP_OK) return err;
    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err != ESP_OK) return err;
    err = esp_wifi_set_config(WIFI_IF_STA, &candidate->station);
    if (err != ESP_OK) return err;
    ESP_LOGI(TAG, "Wi-Fi configuration write returned ESP_OK");

    // Reload persistent Wi-Fi configuration with a fresh driver instance.
    // No credentials are printed. Wi-Fi is not started during verification.
    err = esp_wifi_deinit();
    if (err != ESP_OK) return err;
    err = esp_wifi_init(&init);
    if (err != ESP_OK) return err;
    err = esp_wifi_set_storage(WIFI_STORAGE_FLASH);
    if (err != ESP_OK) return err;
    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err != ESP_OK) return err;
    wifi_config_t saved = {0};
    err = esp_wifi_get_config(WIFI_IF_STA, &saved);
    bool matches = err == ESP_OK &&
        memcmp(saved.sta.ssid, candidate->station.sta.ssid,
               sizeof(saved.sta.ssid)) == 0 &&
        memcmp(saved.sta.password, candidate->station.sta.password,
               sizeof(saved.sta.password)) == 0;
    clear_secret(&saved, sizeof(saved));
    if (err != ESP_OK) return err;
    if (!matches) {
        ESP_LOGE(TAG, "Persistent Wi-Fi readback mismatch; setup remains requested");
        return ESP_FAIL;
    }
    ESP_LOGI(TAG, "Persistent Wi-Fi readback verified");

    err = config_save_mqtt(candidate->broker_host, candidate->broker_port);
    if (err != ESP_OK) return err;
    // Only clear the physical reconfiguration request after both saves succeed.
    return network_reconfig_clear();
}

esp_err_t softap_provisioning_probe(void)
{
    esp_err_t err = ESP_OK;
    esp_netif_t *ap_netif = NULL;
    httpd_handle_t server = NULL;
    bool wifi_started = false, ram_storage = false, has_candidate = false;
    setup_request_t candidate = {0};
    wifi_config_t config = {0};
    httpd_config_t http_config = HTTPD_DEFAULT_CONFIG();
    const httpd_uri_t root_uri = {.uri="/", .method=HTTP_GET, .handler=root_handler};
    const httpd_uri_t setup_uri = {.uri="/api/setup", .method=HTTP_POST, .handler=setup_handler};
    const httpd_uri_t favicon_uri = {.uri="/favicon.ico", .method=HTTP_GET, .handler=favicon_handler};

    s_submitted = false;
    s_requests = xQueueCreate(1, sizeof(setup_request_t));
    if (!s_requests) return ESP_ERR_NO_MEM;
    ap_netif = esp_netif_create_default_wifi_ap();
    if (!ap_netif) { err = ESP_ERR_NO_MEM; goto cleanup; }
    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) goto cleanup;
    ram_storage = true;
    err = esp_wifi_set_mode(WIFI_MODE_AP);
    if (err != ESP_OK) goto cleanup;
    memcpy(config.ap.ssid, SOFTAP_SETUP_SSID, strlen(SOFTAP_SETUP_SSID));
    config.ap.ssid_len = strlen(SOFTAP_SETUP_SSID);
    memcpy(config.ap.password, SOFTAP_SETUP_PASSWORD, strlen(SOFTAP_SETUP_PASSWORD));
    config.ap.channel = 1;
    config.ap.max_connection = 1;
    config.ap.authmode = WIFI_AUTH_WPA2_PSK;
    err = esp_wifi_set_config(WIFI_IF_AP, &config);
    clear_secret(&config, sizeof(config));
    if (err != ESP_OK) goto cleanup;
    err = esp_wifi_start();
    if (err != ESP_OK) goto cleanup;
    wifi_started = true;
    http_config.server_port = 80;
    http_config.max_uri_handlers = 3;
    http_config.stack_size = 8192;
    http_config.lru_purge_enable = true;
    err = httpd_start(&server, &http_config);
    if (err != ESP_OK) goto cleanup;
    err = httpd_register_uri_handler(server, &root_uri);
    if (err != ESP_OK) goto cleanup;
    err = httpd_register_uri_handler(server, &setup_uri);
    if (err != ESP_OK) goto cleanup;
    err = httpd_register_uri_handler(server, &favicon_uri);
    if (err != ESP_OK) goto cleanup;
    ESP_LOGI(TAG, "SoftAP setup active for 300 seconds");
    ESP_LOGI(TAG, "SSID: %s", SOFTAP_SETUP_SSID);
    ESP_LOGI(TAG, "Setup URL: http://192.168.4.1");
    has_candidate = xQueueReceive(s_requests, &candidate,
                                  pdMS_TO_TICKS(SETUP_TIMEOUT_MS)) == pdTRUE;
    if (has_candidate) {
        ESP_LOGI(TAG, "Setup request received; starting Wi-Fi test");
        vTaskDelay(pdMS_TO_TICKS(1500));
    }

cleanup:
    if (server) {
        esp_err_t stop = httpd_stop(server);
        if (stop != ESP_OK) {
            ESP_LOGE(TAG, "HTTP cleanup failed; restarting");
            clear_secret(&candidate, sizeof(candidate));
            esp_restart();
        }
    }
    if (wifi_started) {
        esp_err_t stop = esp_wifi_stop();
        if (err == ESP_OK) err = stop;
    }
    if (ram_storage) {
        esp_err_t mode = esp_wifi_set_mode(WIFI_MODE_NULL);
        if (err == ESP_OK) err = mode;
        esp_err_t storage = esp_wifi_set_storage(WIFI_STORAGE_FLASH);
        if (err == ESP_OK) err = storage;
    }
    if (ap_netif) esp_netif_destroy_default_wifi(ap_netif);
    vQueueDelete(s_requests);
    s_requests = NULL;
    if (has_candidate) {
        if (err == ESP_OK) err = test_and_save(&candidate);
        clear_secret(&candidate, sizeof(candidate));
        if (err == ESP_OK) {
            ESP_LOGI(TAG, "SETUP SUCCESS: Wi-Fi and MQTT settings saved; restarting");
        } else {
            ESP_LOGW(TAG, "SETUP FAILED: %s; reopening setup after restart", esp_err_to_name(err));
        }
        vTaskDelay(pdMS_TO_TICKS(1000));
        esp_restart();
    }
    clear_secret(&candidate, sizeof(candidate));
    if (err == ESP_OK) ESP_LOGI(TAG, "Setup timeout; returning to BLE provisioning");
    return err;
}
