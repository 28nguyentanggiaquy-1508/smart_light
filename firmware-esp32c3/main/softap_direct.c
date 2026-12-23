#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include "direct_cors_config.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "esp_event.h"
#include "esp_wifi.h"
#include "esp_wifi_default.h"
#include "esp_netif.h"
#include "esp_http_server.h"
#include "esp_https_server.h"
#include "esp_heap_caps.h"

extern const uint8_t cert_start[] asm("_binary_direct_server_pem_start");
extern const uint8_t cert_end[] asm("_binary_direct_server_pem_end");
extern const uint8_t key_start[] asm("_binary_direct_server_key_pem_start");
extern const uint8_t key_end[] asm("_binary_direct_server_key_pem_end");
extern const uint8_t token_start[] asm("_binary_direct_token_key_start");
#include "esp_log.h"
#include "light_controller.h"
#include "provisioning_config.h"
#include "softap_direct.h"

#define DIRECT_SSID "SmartLight-Direct"
#define DIRECT_SESSION_MS (15 * 60 * 1000)
#define DIRECT_CLOSING BIT0
static const char *TAG = "SOFTAP_DIRECT";
static EventGroupHandle_t events;
_Static_assert(sizeof(SOFTAP_SETUP_PASSWORD) >= 9 &&
               sizeof(SOFTAP_SETUP_PASSWORD) <= 64, "Invalid private AP password");

static bool header_is(httpd_req_t *r, const char *key, const char *value)
{
    char buf[80];
    return httpd_req_get_hdr_value_str(r, key, buf, sizeof(buf)) == ESP_OK && !strcmp(buf, value);
}
static bool local_request(httpd_req_t *r)
{
    return header_is(r, "Host", "192.168.4.1") || header_is(r, "Host", "192.168.4.1:443");
}
/* Exact browser origins. No wildcard, cookies, or credentialed CORS. */
static const char *allowed_origin(httpd_req_t *r)
{
    if (header_is(r,"Origin","https://192.168.4.1")) return "https://192.168.4.1";
    for (size_t i=0;i<sizeof(direct_browser_origins)/sizeof(direct_browser_origins[0]);++i) {
        if (header_is(r,"Origin",direct_browser_origins[i])) return direct_browser_origins[i];
    }
    return NULL;
}
static bool origin_ok(httpd_req_t *r)
{
    return !httpd_req_get_hdr_value_len(r,"Origin") || allowed_origin(r)!=NULL;
}
static bool closing(void) { return (xEventGroupGetBits(events) & DIRECT_CLOSING) != 0; }
static esp_err_t response(httpd_req_t *r, const char *status, const char *type, const char *body)
{
    const char *origin=local_request(r) ? allowed_origin(r) : NULL;
    if (httpd_resp_set_hdr(r,"Vary","Origin")!=ESP_OK) return ESP_FAIL;
    if (origin && httpd_resp_set_hdr(r,"Access-Control-Allow-Origin",origin)!=ESP_OK) return ESP_FAIL;
    httpd_resp_set_status(r, status);
    httpd_resp_set_type(r, type);
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    httpd_resp_set_hdr(r, "X-Frame-Options", "DENY");
    httpd_resp_set_hdr(r, "X-Content-Type-Options", "nosniff");
    httpd_resp_set_hdr(r, "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'");
    return httpd_resp_sendstr(r, body);
}
static esp_err_t reject(httpd_req_t *r) { return response(r,"403 Forbidden","text/plain","Local Direct session only"); }
static esp_err_t unavailable(httpd_req_t *r) { return response(r,"503 Service Unavailable","text/plain","Session unavailable"); }
// Direct API: exact origin allowlist, bearer token required for state and writes.
static bool authorized(httpd_req_t *r)
{
    char expected[72];
    if (strlen((const char *)token_start) != 64) return false;
    snprintf(expected,sizeof(expected),"Bearer %s",(const char *)token_start);
    return local_request(r) && header_is(r,"Authorization",expected) &&
        origin_ok(r);
}
static esp_err_t health_handler(httpd_req_t *r)
{
    if (!local_request(r) || !origin_ok(r)) return reject(r);
    if (closing()) return unavailable(r);
    return response(r,"200 OK","application/json","{\"status\":\"ok\",\"mode\":\"softap_direct\",\"transport\":\"https\"}");
}
static esp_err_t send_state(httpd_req_t *r)
{
    light_snapshot_t snapshot = {0};
    if (closing() || light_controller_get_snapshot(&snapshot) != ESP_OK) return unavailable(r);
    char json[96];
    snprintf(json,sizeof(json),"{\"state\":\"%s\",\"revision\":%lu}",snapshot.on?"ON":"OFF",(unsigned long)snapshot.revision);
    return response(r,"200 OK","application/json",json);
}
static esp_err_t state_handler(httpd_req_t *r)
{
    if (!authorized(r)) return reject(r);
    return send_state(r);
}
static bool valid_post(httpd_req_t *r)
{
    if (!authorized(r) || !header_is(r,"X-SmartLight-Direct","1") || !header_is(r,"Content-Type","text/plain")) return false;
    return true;
}
static bool read_body(httpd_req_t *r, char body[5])
{
    if (r->content_len < 2 || r->content_len > 4) return false;
    size_t received = 0;
    while (received < r->content_len) {
        int n = httpd_req_recv(r,body+received,r->content_len-received);
        if (n <= 0) return false;
        received += (size_t)n;
    }
    body[received] = '\0';
    return memchr(body,'\0',received) == NULL;
}
static esp_err_t control_handler(httpd_req_t *r)
{
    if (!valid_post(r)) return reject(r);
    if (closing()) return unavailable(r);
    char body[5] = {0};
    if (!read_body(r,body) || (strcmp(body,"ON") && strcmp(body,"OFF"))) {
        return response(r,"400 Bad Request","text/plain","Expected ON or OFF");
    }
    if (closing()) return unavailable(r);
    if (light_controller_set(!strcmp(body,"ON"),LIGHT_SOURCE_SOFTAP) != ESP_OK) return unavailable(r);
    return send_state(r);
}
static esp_err_t exit_handler(httpd_req_t *r)
{
    if (!valid_post(r)) return reject(r);
    char body[5] = {0};
    if (!read_body(r,body) || strcmp(body,"EXIT")) return response(r,"400 Bad Request","text/plain","Expected EXIT");
    if (closing()) return unavailable(r);
    // Turn off before acknowledging; cleanup repeats the fail-safe after server stop.
    if (light_controller_on_disconnect(LIGHT_SOURCE_SOFTAP) != ESP_OK) return unavailable(r);
    esp_err_t ret = response(r,"200 OK","application/json","{\"exiting\":true}");
    xEventGroupSetBits(events,DIRECT_CLOSING);
    return ret;
}
static bool preflight_headers_ok(httpd_req_t *r)
{
    size_t len=httpd_req_get_hdr_value_len(r,"Access-Control-Request-Headers");
    if (!len) return true;
    char buf[256];
    if (len>=sizeof(buf) || httpd_req_get_hdr_value_str(r,"Access-Control-Request-Headers",buf,sizeof(buf))!=ESP_OK) return false;
    char *p=buf;
    while (*p) {
        while (*p==' ' || *p=='\t') ++p;
        char *start=p;
        while (*p && *p!=',') ++p;
        char *end=p;
        while (end>start && (end[-1]==' ' || end[-1]=='\t')) --end;
        size_t n=(size_t)(end-start);
        const char *names[]={"authorization","content-type","x-smartlight-direct","accept"};
        bool ok=false;
        for(size_t i=0;i<sizeof(names)/sizeof(names[0]);++i)
            if(strlen(names[i])==n && !strncasecmp(start,names[i],n)) ok=true;
        if(!ok) return false;
        if(*p==',') ++p;
    }
    return true;
}
static esp_err_t options_handler(httpd_req_t *r)
{
    if (!local_request(r) || !allowed_origin(r)) return reject(r);
    if (closing()) return unavailable(r);
    bool read_route=!strcmp(r->uri,"/api/direct/health") || !strcmp(r->uri,"/api/direct/state");
    const char *method=read_route ? "GET" : "POST";
    if(!header_is(r,"Access-Control-Request-Method",method) || !preflight_headers_ok(r)) return reject(r);
    if (httpd_resp_set_hdr(r,"Access-Control-Allow-Methods",method)!=ESP_OK ||
        httpd_resp_set_hdr(r,"Access-Control-Allow-Headers","Authorization, Content-Type, X-SmartLight-Direct, Accept")!=ESP_OK ||
        httpd_resp_set_hdr(r,"Access-Control-Max-Age","0")!=ESP_OK) return ESP_FAIL;
    return response(r,"204 No Content","text/plain", "");
}
static void on_wifi(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg; (void)base; (void)id; (void)data;
    // One station only. End the physical session when the station leaves.
    xEventGroupSetBits(events,DIRECT_CLOSING);
}

esp_err_t softap_direct_run(void)
{
    esp_err_t err = ESP_OK;
    httpd_handle_t server = NULL;
    bool wifi_started = false;
    esp_netif_t *ap = NULL;
    wifi_config_t cfg = {0};
    const httpd_uri_t routes[] = {
        {.uri="/api/direct/health",.method=HTTP_GET,.handler=health_handler},
        {.uri="/api/direct/state",.method=HTTP_GET,.handler=state_handler},
        {.uri="/api/direct/control",.method=HTTP_POST,.handler=control_handler},
        {.uri="/api/direct/exit",.method=HTTP_POST,.handler=exit_handler},
        {.uri="/api/direct/health",.method=HTTP_OPTIONS,.handler=options_handler},
        {.uri="/api/direct/state",.method=HTTP_OPTIONS,.handler=options_handler},
        {.uri="/api/direct/control",.method=HTTP_OPTIONS,.handler=options_handler},
        {.uri="/api/direct/exit",.method=HTTP_OPTIONS,.handler=options_handler},
    };
    // This event group remains valid until the caller immediately reboots.
    events = xEventGroupCreate();
    if (!events) return ESP_ERR_NO_MEM;
    ap = esp_netif_create_default_wifi_ap();
    if (!ap) { err = ESP_ERR_NO_MEM; goto done; }
    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) goto done;
    err = esp_wifi_set_mode(WIFI_MODE_AP);
    if (err != ESP_OK) goto done;
    memcpy(cfg.ap.ssid,DIRECT_SSID,sizeof(DIRECT_SSID)-1);
    cfg.ap.ssid_len = sizeof(DIRECT_SSID)-1;
    memcpy(cfg.ap.password,SOFTAP_SETUP_PASSWORD,sizeof(SOFTAP_SETUP_PASSWORD)-1);
    cfg.ap.channel=1;
    cfg.ap.authmode=WIFI_AUTH_WPA2_PSK;
    cfg.ap.max_connection=1;
    err=esp_wifi_set_config(WIFI_IF_AP,&cfg);
    memset(&cfg,0,sizeof(cfg));
    if(err!=ESP_OK) goto done;
    err=esp_event_handler_register(WIFI_EVENT,WIFI_EVENT_AP_STADISCONNECTED,on_wifi,NULL);
    if(err!=ESP_OK) goto done;
    err=esp_wifi_start();
    if(err!=ESP_OK) goto done;
    wifi_started=true;
    httpd_ssl_config_t ssl=HTTPD_SSL_CONFIG_DEFAULT();
    ssl.port_secure=443;
    ssl.servercert=cert_start;
    ssl.servercert_len=cert_end-cert_start;
    ssl.prvtkey_pem=key_start;
    ssl.prvtkey_len=key_end-key_start;
    ssl.httpd.max_uri_handlers=8;
    ssl.httpd.max_resp_headers=12;
    ssl.httpd.stack_size=8192;
    ssl.httpd.max_open_sockets=1;
    ssl.httpd.lru_purge_enable=true;
    ssl.httpd.recv_wait_timeout=3;
    ssl.httpd.send_wait_timeout=3;
    ESP_LOGI(TAG,"TLS start: free internal heap=%u",(unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL));
    err=httpd_ssl_start(&server,&ssl);
    if(err!=ESP_OK) goto done;
    for(size_t i=0;i<sizeof(routes)/sizeof(routes[0]);++i){
        err=httpd_register_uri_handler(server,&routes[i]);
        if(err!=ESP_OK) goto done;
    }
    ESP_LOGI(TAG,"DIRECT active: %s | https://192.168.4.1 | 15 minute session",DIRECT_SSID);
    xEventGroupWaitBits(events,DIRECT_CLOSING,pdFALSE,pdFALSE,pdMS_TO_TICKS(DIRECT_SESSION_MS));
done:
    xEventGroupSetBits(events,DIRECT_CLOSING);
    if(server){esp_err_t stop=httpd_ssl_stop(server);if(err==ESP_OK)err=stop;}
    esp_err_t off=light_controller_on_disconnect(LIGHT_SOURCE_SOFTAP);
    if(err==ESP_OK)err=off;
    if(wifi_started){esp_err_t stop=esp_wifi_stop();if(err==ESP_OK)err=stop;}
    // No NVS Wi-Fi/MQTT writes. No cleanup/reinitialization needed before reboot.
    ESP_LOGI(TAG,"DIRECT ended; returning to normal boot: %s",esp_err_to_name(err));
    return err;
}
