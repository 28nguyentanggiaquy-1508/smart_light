
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "esp_netif_ip_addr.h"

#include "mqtt_supervisor.h"
#include "broker_discovery.h"
#include "config_manager.h"

static const char *TAG = "MQTT_SUPERVISOR";

static TaskHandle_t s_supervisor_task = NULL;

static portMUX_TYPE s_lock =
    portMUX_INITIALIZER_UNLOCKED;

static bool s_connected = false;
static bool s_rediscovery_required = false;

static uint32_t s_connection_epoch = 0;

static char s_active_uri[MQTT_URI_MAX_LEN] = {0};

typedef struct
{
    esp_netif_ip_info_t ip_info;
    uint8_t bssid[6];

} network_snapshot_t;

typedef struct
{
    bool valid;

    char uri[MQTT_URI_MAX_LEN];

    uint32_t epoch;

    TickType_t created_at;

    network_snapshot_t network;

} pending_broker_t;

static pending_broker_t s_pending = {0};

/* =========================================
 * Wi-Fi network validation
 * ========================================= */

static bool get_network_snapshot(
    network_snapshot_t *snapshot)
{
    memset(snapshot, 0, sizeof(*snapshot));

    esp_netif_t *sta =
        esp_netif_get_handle_from_ifkey(
            "WIFI_STA_DEF");

    if (sta == NULL ||
        !esp_netif_is_netif_up(sta))
    {
        return false;
    }

    wifi_ap_record_t ap_info = {0};

    if (esp_wifi_sta_get_ap_info(
            &ap_info) != ESP_OK)
    {
        return false;
    }

    if (esp_netif_get_ip_info(
            sta,
            &snapshot->ip_info) != ESP_OK)
    {
        return false;
    }

    if (
        snapshot->ip_info.ip.addr == 0 ||
        snapshot->ip_info.netmask.addr == 0)
    {
        return false;
    }

    memcpy(
        snapshot->bssid,
        ap_info.bssid,
        sizeof(snapshot->bssid));

    return true;
}

static bool same_network(
    const network_snapshot_t *a,
    const network_snapshot_t *b)
{
    return a->ip_info.ip.addr ==
               b->ip_info.ip.addr &&

           a->ip_info.netmask.addr ==
               b->ip_info.netmask.addr &&

           a->ip_info.gw.addr ==
               b->ip_info.gw.addr &&

           memcmp(
               a->bssid,
               b->bssid,
               sizeof(a->bssid)) == 0;
}

/* =========================================
 * Prepare supervisor before MQTT starts
 * ========================================= */

esp_err_t mqtt_supervisor_prepare(
    const char *initial_uri)
{
    if (initial_uri == NULL ||
        initial_uri[0] == '\0')
    {
        return ESP_ERR_INVALID_ARG;
    }

    if (strlen(initial_uri) >=
        sizeof(s_active_uri))
    {
        return ESP_ERR_INVALID_SIZE;
    }

    portENTER_CRITICAL(&s_lock);

    strcpy(
        s_active_uri,
        initial_uri);

    s_connected = false;

    s_rediscovery_required = false;

    s_pending.valid = false;

    s_connection_epoch = 0;

    portEXIT_CRITICAL(&s_lock);

    return ESP_OK;
}

/* =========================================
 * MQTT event notifications
 * ========================================= */

void mqtt_supervisor_notify_connected(void)
{
    portENTER_CRITICAL(&s_lock);

    s_connected = true;

    s_rediscovery_required = false;

    s_pending.valid = false;

    s_connection_epoch++;

    portEXIT_CRITICAL(&s_lock);
}

void mqtt_supervisor_notify_disconnected(void)
{
    portENTER_CRITICAL(&s_lock);

    s_connected = false;

    portEXIT_CRITICAL(&s_lock);
}

bool mqtt_supervisor_is_connected(void)
{
    portENTER_CRITICAL(&s_lock);

    bool connected = s_connected;

    portEXIT_CRITICAL(&s_lock);

    return connected;
}

bool mqtt_supervisor_needs_rediscovery(void)
{
    portENTER_CRITICAL(&s_lock);

    bool required =
        !s_connected &&
        s_rediscovery_required;

    portEXIT_CRITICAL(&s_lock);

    return required;
}

/* =========================================
 * Automatic Rediscovery
 * ========================================= */

static void run_rediscovery(
    uint32_t expected_epoch)
{
    network_snapshot_t before = {0};
    network_snapshot_t after = {0};

    if (!get_network_snapshot(&before))
    {
        ESP_LOGW(
            TAG,
            "Rediscovery deferred: Wi-Fi unavailable");

        return;
    }

    if (mqtt_supervisor_is_connected())
    {
        return;
    }

    ESP_LOGI(
        TAG,
        "Starting automatic broker rediscovery");

    char discovered_uri[BROKER_URI_SIZE] = {0};

    esp_err_t err = broker_discovery_find(
        discovered_uri,
        sizeof(discovered_uri));

    if (err != ESP_OK)
    {
        ESP_LOGW(
            TAG,
            "Rediscovery failed: %s",
            esp_err_to_name(err));

        ESP_LOGI(
            TAG,
            "Keeping current MQTT URI");

        return;
    }

    if (!get_network_snapshot(&after) ||
        !same_network(&before, &after))
    {
        ESP_LOGW(
            TAG,
            "Network changed during rediscovery");

        return;
    }

    char current_uri[MQTT_URI_MAX_LEN] = {0};

    portENTER_CRITICAL(&s_lock);

    bool stale =
        s_connected ||
        s_connection_epoch != expected_epoch;

    strcpy(
        current_uri,
        s_active_uri);

    portEXIT_CRITICAL(&s_lock);

    if (stale)
    {
        ESP_LOGI(
            TAG,
            "MQTT recovered during rediscovery");

        return;
    }

    ESP_LOGI(
        TAG,
        "Rediscovered broker: %s",
        discovered_uri);

    if (strcmp(
            current_uri,
            discovered_uri) == 0)
    {
        ESP_LOGI(
            TAG,
            "Broker URI unchanged");

        ESP_LOGI(
            TAG,
            "Waiting for ESP-MQTT reconnect");

        return;
    }

    /*
     * mDNS and TCP reachability do not
     * authenticate the broker.
     */
    if (!BROKER_ALLOW_DYNAMIC_URI)
    {
        ESP_LOGW(
            TAG,
            "New broker URI requires authorization");

        ESP_LOGW(
            TAG,
            "Keeping provisioned MQTT URI");

        return;
    }

    /*
     * Dynamic URI mode is restricted to the
     * existing Exercise202 private LAN lab.
     */

    const char *port =
        strrchr(discovered_uri, ':');

    if (
        strncmp(discovered_uri, "mqtt://", 7) != 0 ||
        port == NULL ||
        strcmp(port, ":1884") != 0)
    {
        ESP_LOGW(
            TAG,
            "Dynamic broker URI rejected");

        return;
    }

    TickType_t created_at =
        xTaskGetTickCount();

    bool queued = false;

    portENTER_CRITICAL(&s_lock);

    if (
        !s_connected &&
        s_connection_epoch == expected_epoch)
    {
        strcpy(
            s_pending.uri,
            discovered_uri);

        s_pending.network = after;

        s_pending.epoch =
            expected_epoch;

        s_pending.created_at =
            created_at;

        s_pending.valid = true;

        queued = true;
    }

    portEXIT_CRITICAL(&s_lock);

    if (queued)
    {
        ESP_LOGW(
            TAG,
            "Dynamic URI queued in trusted LAN lab mode");

        ESP_LOGI(
            TAG,
            "Pending MQTT URI: %s",
            discovered_uri);
    }
}

/* =========================================
 * Apply pending URI before MQTT connects
 * ========================================= */

void mqtt_supervisor_before_connect(
    esp_mqtt_client_handle_t client)
{
    if (client == NULL)
    {
        return;
    }

    pending_broker_t pending = {0};

    char previous_uri[MQTT_URI_MAX_LEN] = {0};

    uint32_t current_epoch;

    portENTER_CRITICAL(&s_lock);

    pending = s_pending;

    s_pending.valid = false;

    current_epoch = s_connection_epoch;

    strcpy(
        previous_uri,
        s_active_uri);

    portEXIT_CRITICAL(&s_lock);

    if (!pending.valid ||
        !BROKER_ALLOW_DYNAMIC_URI)
    {
        return;
    }

    if (pending.epoch != current_epoch)
    {
        return;
    }

    if (
        xTaskGetTickCount() -
            pending.created_at >=
        pdMS_TO_TICKS(
            MQTT_PENDING_URI_TTL_MS))
    {
        ESP_LOGW(
            TAG,
            "Pending URI expired");

        return;
    }

    network_snapshot_t network = {0};

    if (!get_network_snapshot(&network) ||
        !same_network(
            &pending.network,
            &network))
    {
        ESP_LOGW(
            TAG,
            "Pending URI discarded: network changed");

        return;
    }

    esp_err_t err =
        esp_mqtt_client_set_uri(
            client,
            pending.uri);

    if (err != ESP_OK)
    {
        ESP_LOGE(
            TAG,
            "Unable to update MQTT URI: %s",
            esp_err_to_name(err));

        esp_err_t restore =
            esp_mqtt_client_set_uri(
                client,
                previous_uri);

        if (restore != ESP_OK)
        {
            ESP_LOGE(
                TAG,
                "Previous URI restore failed: %s",
                esp_err_to_name(restore));
        }

        return;
    }

    portENTER_CRITICAL(&s_lock);

    strcpy(
        s_active_uri,
        pending.uri);

    portEXIT_CRITICAL(&s_lock);

    ESP_LOGI(
        TAG,
        "MQTT URI updated: %s -> %s",
        previous_uri,
        pending.uri);

    ESP_LOGI(
        TAG,
        "MQTT source: MDNS_REDISCOVERY");
}

/* =========================================
 * Supervisor task
 * ========================================= */

static void mqtt_supervisor_task(void *arg)
{
    (void)arg;

    TickType_t offline_since =
        xTaskGetTickCount();

    TickType_t last_scan_finished = 0;

    uint32_t last_epoch = 0;

    bool last_connected = false;

    bool attempted = false;

    ESP_LOGI(
        TAG,
        "MQTT Connection Supervisor started");

    ESP_LOGI(
        TAG,
        "Automatic Rediscovery enabled");

    ESP_LOGI(
        TAG,
        "State: CONNECTING");
    network_snapshot_t previous_network = {0};

    bool previous_network_available =
        get_network_snapshot(&previous_network);

    bool fast_rediscovery = false;
    while (true)
    {
        TickType_t now =
            xTaskGetTickCount();

        network_snapshot_t current_network = {0};

        bool network_available =
            get_network_snapshot(&current_network);

        bool network_changed =
            network_available != previous_network_available;

        if (
            network_available &&
            previous_network_available &&
            !same_network(
                &previous_network,
                &current_network))
        {
            network_changed = true;
        }

        if (network_changed)
        {
            // Invalidate any broker candidate obtained
            // on the previous network.
            portENTER_CRITICAL(&s_lock);

            s_pending.valid = false;

            portEXIT_CRITICAL(&s_lock);

            if (!network_available)
            {
                fast_rediscovery = false;

                ESP_LOGW(
                    TAG,
                    "NETWORK_CHANGE: Wi-Fi unavailable");

                ESP_LOGW(
                    TAG,
                    "Rediscovery suspended");
            }
            else
            {
                ESP_LOGI(
                    TAG,
                    "NETWORK_CHANGE: Wi-Fi ready");

                ESP_LOGI(
                    TAG,
                    "Local IPv4: " IPSTR,
                    IP2STR(&current_network.ip_info.ip));

                ESP_LOGI(
                    TAG,
                    "Gateway: " IPSTR,
                    IP2STR(&current_network.ip_info.gw));

                fast_rediscovery = true;

                attempted = false;
            }
        }

        previous_network_available =
            network_available;

        if (network_available)
        {
            previous_network = current_network;
        }

        portENTER_CRITICAL(&s_lock);

        bool connected = s_connected;

        uint32_t epoch =
            s_connection_epoch;

        portEXIT_CRITICAL(&s_lock);

        if (connected)
        {
            fast_rediscovery = false;

            if (!last_connected)
            {
                ESP_LOGI(
                    TAG,
                    "State: ONLINE");

                ESP_LOGI(
                    TAG,
                    "MQTT connection recovered");
            }

            offline_since = now;

            attempted = false;
        }
        else
        {
            if (
                last_connected ||
                epoch != last_epoch)
            {
                offline_since = now;

                attempted = false;

                ESP_LOGW(
                    TAG,
                    "State: OFFLINE");

                ESP_LOGW(
                    TAG,
                    "Waiting for ESP-MQTT reconnect");
            }

            TickType_t elapsed =
                now - offline_since;

            bool offline_threshold =
                elapsed >= pdMS_TO_TICKS(
                               MQTT_SUPERVISOR_OFFLINE_MS);

            bool retry_due =
                !attempted ||
                now - last_scan_finished >=
                    pdMS_TO_TICKS(
                        MQTT_REDISCOVERY_INTERVAL_MS);

            if (
                network_available &&
                (offline_threshold || fast_rediscovery) &&
                retry_due)
            {
                bool still_offline;

                portENTER_CRITICAL(&s_lock);

                still_offline =
                    !s_connected &&
                    s_connection_epoch == epoch;

                if (still_offline)
                {
                    s_rediscovery_required = true;
                }

                portEXIT_CRITICAL(&s_lock);

                if (still_offline)
                {
                    if (fast_rediscovery)
                    {
                        ESP_LOGI(
                            TAG,
                            "Rediscovery triggered by network change");
                    }
                    else if (!attempted)
                    {
                        ESP_LOGW(
                            TAG,
                            "MQTT offline threshold reached");
                    }

                    ESP_LOGW(
                        TAG,
                        "Rediscovery required");

                    run_rediscovery(epoch);
                    fast_rediscovery = false;

                    attempted = true;

                    last_scan_finished =
                        xTaskGetTickCount();

                    ESP_LOGI(
                        TAG,
                        "Supervisor stack high water mark: %u bytes",
                        (unsigned int)
                            uxTaskGetStackHighWaterMark(NULL));
                }
            }
        }

        last_connected = connected;

        last_epoch = epoch;

        vTaskDelay(
            pdMS_TO_TICKS(
                MQTT_SUPERVISOR_CHECK_MS));
    }
}

/* =========================================
 * Start Supervisor
 * ========================================= */

esp_err_t mqtt_supervisor_start(void)
{
    if (s_supervisor_task != NULL)
    {
        return ESP_OK;
    }

    if (s_active_uri[0] == '\0')
    {
        return ESP_ERR_INVALID_STATE;
    }

    BaseType_t result = xTaskCreate(
        mqtt_supervisor_task,
        "mqtt_supervisor",
        MQTT_SUPERVISOR_STACK_SIZE,
        NULL,
        MQTT_SUPERVISOR_PRIORITY,
        &s_supervisor_task);

    if (result != pdPASS)
    {
        s_supervisor_task = NULL;

        ESP_LOGE(
            TAG,
            "Failed to create supervisor task");

        return ESP_ERR_NO_MEM;
    }

    return ESP_OK;
}
