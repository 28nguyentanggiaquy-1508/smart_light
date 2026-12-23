
#include <stdio.h>
#include <string.h>
#include <stdbool.h>
#include <stdlib.h>
#include <stdint.h>
#include <sys/types.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/event_groups.h"

#include "esp_wifi.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"

#include "nvs.h"
#include "nvs_flash.h"

#include "driver/gpio.h"

#include "wifi_provisioning/manager.h"
#include "wifi_provisioning/scheme_ble.h"

#include "provisioning_config.h"
#include "mqtt_config.h"
#include "mqtt_service.h"
#include "config_manager.h"
#include "network_reconfig.h"
#include "softap_provisioning.h"
#include "softap_direct.h"
#include "broker_discovery.h"
#include "ble_offline.h"

#include "light_controller.h"
#include "esp_system.h"

/* =====================================================
 * SYSTEM CONFIGURATION
 * ===================================================== */

static const char *TAG = "EXERCISE202";

#define MQTT_CONFIG_ENDPOINT "mqtt-config"

#define WIFI_CONNECTED_BIT BIT0
#define PROVISIONING_BIT BIT1
#define PROV_FINISHED_BIT BIT2
#define PROV_CRED_SUCCESS_BIT BIT3

static EventGroupHandle_t network_events;

/* =====================================================
 * NETWORK EVENT HANDLER
 * ===================================================== */

static void network_event_handler(
    void *arg,
    esp_event_base_t event_base,
    int32_t event_id,
    void *event_data)
{
    (void)arg;

    /* Wi-Fi provisioning events */
    if (event_base == WIFI_PROV_EVENT)
    {
        switch (event_id)
        {
        case WIFI_PROV_START:

            ESP_LOGI(
                TAG,
                "BLE provisioning started");

            ESP_LOGI(
                TAG,
                "Device name: %s",
                PROV_SERVICE_NAME);

            break;

        case WIFI_PROV_CRED_RECV:

            xEventGroupClearBits(
                network_events,
                PROV_CRED_SUCCESS_BIT);

            ESP_LOGI(
                TAG,
                "Wi-Fi credentials received");

            break;

        case WIFI_PROV_CRED_FAIL:
        {
            xEventGroupClearBits(
                network_events,
                PROV_CRED_SUCCESS_BIT);

            ESP_LOGW(
                TAG,
                "Provisioning failed");

            if (event_data != NULL)
            {
                wifi_prov_sta_fail_reason_t *reason =
                    (wifi_prov_sta_fail_reason_t *)event_data;

                ESP_LOGW(
                    TAG,
                    "Provisioning reason: %d",
                    (int)*reason);
            }

            esp_err_t err =
                wifi_prov_mgr_reset_sm_state_on_failure();

            if (err != ESP_OK)
            {
                ESP_LOGW(
                    TAG,
                    "Reset provisioning state: %s",
                    esp_err_to_name(err));
            }

            break;
        }

        case WIFI_PROV_CRED_SUCCESS:

            ESP_LOGI(
                TAG,
                "Wi-Fi provisioning successful");

            xEventGroupSetBits(
                network_events,
                PROV_CRED_SUCCESS_BIT);

            break;

        case WIFI_PROV_END:

            ESP_LOGI(
                TAG,
                "Provisioning finished");

            xEventGroupSetBits(
                network_events,
                PROV_FINISHED_BIT);

            break;

        default:
            break;
        }

        return;
    }

    /* Wi-Fi connection events */
    if (event_base == WIFI_EVENT)
    {
        EventBits_t bits =
            xEventGroupGetBits(network_events);

        bool provisioning =
            (bits & PROVISIONING_BIT) != 0;

        if (event_id == WIFI_EVENT_STA_START)
        {
            if (!provisioning)
            {
                ESP_LOGI(
                    TAG,
                    "Connecting to saved Wi-Fi");

                esp_wifi_connect();
            }
        }

        else if (
            event_id == WIFI_EVENT_STA_DISCONNECTED)
        {
            xEventGroupClearBits(
                network_events,
                WIFI_CONNECTED_BIT);

            if (event_data != NULL)
            {
                wifi_event_sta_disconnected_t *event =
                    (wifi_event_sta_disconnected_t *)
                        event_data;

                ESP_LOGW(
                    TAG,
                    "Wi-Fi disconnected. Reason: %u",
                    (unsigned int)event->reason);
            }

            /*
             * Provisioning Manager handles Wi-Fi
             * while provisioning is active.
             */

            if (!provisioning)
            {
                esp_wifi_connect();
            }
        }

        return;
    }

    /* ESP32 receives an IPv4 address */
    if (
        event_base == IP_EVENT &&
        event_id == IP_EVENT_STA_GOT_IP)
    {
        ip_event_got_ip_t *event =
            (ip_event_got_ip_t *)event_data;

        ESP_LOGI(
            TAG,
            "Wi-Fi connected successfully");

        ESP_LOGI(
            TAG,
            "ESP32 IP: " IPSTR,
            IP2STR(&event->ip_info.ip));

        ESP_LOGI(
            TAG,
            "Gateway: " IPSTR,
            IP2STR(&event->ip_info.gw));

        xEventGroupSetBits(
            network_events,
            WIFI_CONNECTED_BIT);
    }
}

/* =====================================================
 * NVS STORAGE INITIALIZATION
 * ===================================================== */

static void storage_init(void)
{
    esp_err_t ret = nvs_flash_init();

    if (
        ret == ESP_ERR_NVS_NO_FREE_PAGES ||
        ret == ESP_ERR_NVS_NEW_VERSION_FOUND)
    {
        ESP_ERROR_CHECK(nvs_flash_erase());

        ret = nvs_flash_init();
    }

    ESP_ERROR_CHECK(ret);

    ESP_LOGI(
        TAG,
        "NVS initialized");
}

/* =====================================================
 * NETWORK INITIALIZATION
 * ===================================================== */

static void network_init(void)
{
    network_events = xEventGroupCreate();

    configASSERT(network_events != NULL);

    ESP_ERROR_CHECK(
        esp_netif_init());

    ESP_ERROR_CHECK(
        esp_event_loop_create_default());

    esp_netif_create_default_wifi_sta();

    wifi_init_config_t cfg =
        WIFI_INIT_CONFIG_DEFAULT();

    ESP_ERROR_CHECK(
        esp_wifi_init(&cfg));

    /*
     * Store Wi-Fi credentials in Flash/NVS.
     */

    ESP_ERROR_CHECK(
        esp_wifi_set_storage(
            WIFI_STORAGE_FLASH));

    /* Register Wi-Fi events */
    ESP_ERROR_CHECK(
        esp_event_handler_register(
            WIFI_EVENT,
            ESP_EVENT_ANY_ID,
            network_event_handler,
            NULL));

    /* Register IP events */
    ESP_ERROR_CHECK(
        esp_event_handler_register(
            IP_EVENT,
            IP_EVENT_STA_GOT_IP,
            network_event_handler,
            NULL));

    /* Register provisioning events */
    ESP_ERROR_CHECK(
        esp_event_handler_register(
            WIFI_PROV_EVENT,
            ESP_EVENT_ANY_ID,
            network_event_handler,
            NULL));

    ESP_LOGI(
        TAG,
        "Network system initialized");
}

/* =====================================================
 * MQTT CONFIGURATION BLE ENDPOINT
 *
 * Request format:
 *     HOST:PORT
 *
 * Example:
 *     192.168.1.229:1884
 *
 * Response:
 *     OK
 *     ERR_INVALID_FORMAT
 *     ERR_INVALID_PORT
 *     ERR_SAVE_FAILED
 * ===================================================== */

static esp_err_t mqtt_config_handler(
    uint32_t session_id,
    const uint8_t *inbuf,
    ssize_t inlen,
    uint8_t **outbuf,
    ssize_t *outlen,
    void *priv_data)
{
    (void)session_id;
    (void)priv_data;

    if (
        outbuf == NULL ||
        outlen == NULL)
    {
        return ESP_ERR_INVALID_ARG;
    }

    *outbuf = NULL;
    *outlen = 0;

    const char *response =
        "ERR_INVALID_FORMAT";

    char request[135] = {0};

    /* Validate incoming data */
    if (
        inbuf != NULL &&
        inlen > 0 &&
        (size_t)inlen < sizeof(request) &&
        memchr(
            inbuf,
            '\0',
            (size_t)inlen) == NULL)
    {
        memcpy(
            request,
            inbuf,
            (size_t)inlen);

        /* Separate host and port */
        char *separator =
            strrchr(request, ':');

        if (separator != NULL)
        {
            *separator = '\0';

            char *host = request;

            char *port_text =
                separator + 1;

            size_t port_len =
                strlen(port_text);

            bool valid_port =
                port_len > 0 &&
                port_len <= 5;

            /* Port must contain only digits */
            for (
                size_t i = 0;
                i < port_len;
                i++)
            {
                if (
                    port_text[i] < '0' ||
                    port_text[i] > '9')
                {
                    valid_port = false;

                    break;
                }
            }

            if (valid_port)
            {
                long port = strtol(
                    port_text,
                    NULL,
                    10);

                if (
                    port >= 1 &&
                    port <= 65535)
                {
                    ESP_LOGI(
                        TAG,
                        "Received MQTT broker configuration");

                    /* Save MQTT configuration to NVS */
                    esp_err_t err =
                        config_save_mqtt(
                            host,
                            (int)port);

                    if (err == ESP_OK)
                    {
                        ESP_LOGI(
                            TAG,
                            "MQTT configuration received and saved");

                        response = "OK";
                    }
                    else
                    {
                        ESP_LOGW(
                            TAG,
                            "MQTT config error: %s",
                            esp_err_to_name(err));

                        response =
                            "ERR_SAVE_FAILED";
                    }
                }
                else
                {
                    response =
                        "ERR_INVALID_PORT";
                }
            }
            else
            {
                response =
                    "ERR_INVALID_PORT";
            }
        }
    }

    /* Allocate response buffer */
    *outbuf = (uint8_t *)strdup(response);

    if (*outbuf == NULL)
    {
        return ESP_ERR_NO_MEM;
    }

    *outlen = (ssize_t)strlen(response);

    return ESP_OK;
}

/* =====================================================
 * PROVISIONING MANAGER INITIALIZATION
 * ===================================================== */

static void provisioning_init(void)
{
    wifi_prov_mgr_config_t config = {

        .scheme =
            wifi_prov_scheme_ble,

        /*
         * Do not permanently release Bluetooth
         * memory because BLE Control will be
         * implemented in the next phase.
         */

        .scheme_event_handler =
            WIFI_PROV_EVENT_HANDLER_NONE};

    ESP_ERROR_CHECK(
        wifi_prov_mgr_init(config));

    /*
     * Custom endpoints must be created
     * before starting provisioning.
     */

    ESP_ERROR_CHECK(
        wifi_prov_mgr_endpoint_create(
            MQTT_CONFIG_ENDPOINT));

    ESP_LOGI(
        TAG,
        "MQTT configuration endpoint created");
}

/* =====================================================
 * START BLE WI-FI PROVISIONING
 * ===================================================== */

static void start_ble_provisioning(void)
{
    xEventGroupSetBits(
        network_events,
        PROVISIONING_BIT);

    xEventGroupClearBits(
        network_events,
        WIFI_CONNECTED_BIT |
            PROV_FINISHED_BIT |
            PROV_CRED_SUCCESS_BIT);

    ESP_LOGI(
        TAG,
        "Starting BLE Wi-Fi provisioning");

    /* Start secure BLE provisioning */
    ESP_ERROR_CHECK(
        wifi_prov_mgr_start_provisioning(
            WIFI_PROV_SECURITY_1,
            PROV_POP,
            PROV_SERVICE_NAME,
            NULL));

    /*
     * Register MQTT endpoint after
     * provisioning service has started.
     */

    ESP_ERROR_CHECK(
        wifi_prov_mgr_endpoint_register(
            MQTT_CONFIG_ENDPOINT,
            mqtt_config_handler,
            NULL));

    ESP_LOGI(
        TAG,
        "MQTT configuration endpoint ready");

    /* Wait for provisioning completion */
    xEventGroupWaitBits(
        network_events,
        PROV_FINISHED_BIT,
        pdFALSE,
        pdTRUE,
        portMAX_DELAY);

    wifi_prov_mgr_deinit();

    xEventGroupClearBits(
        network_events,
        PROVISIONING_BIT);

    if (
        !(xEventGroupGetBits(network_events) &
          WIFI_CONNECTED_BIT))
    {
        esp_wifi_connect();
    }

    ESP_LOGI(
        TAG,
        "BLE provisioning completed");
}

/* =====================================================
 * DYNAMIC WI-FI AND MQTT SETUP
 * ===================================================== */

static void setup_wifi(void)
{
    provisioning_init();

    if (network_reconfig_requested())
    {
        ESP_LOGW(
            TAG,
            "Manual network reconfiguration requested");

        ESP_LOGI(
            TAG,
            "Starting full network provisioning");

        start_ble_provisioning();

        return;
    }

    bool provisioned = false;

    /* Check saved Wi-Fi configuration */
    ESP_ERROR_CHECK(
        wifi_prov_mgr_is_provisioned(
            &provisioned));

    /* Check saved MQTT configuration */
    char saved_mqtt_uri[MQTT_URI_MAX_LEN];

    esp_err_t mqtt_cfg_status =
        config_load_mqtt(
            saved_mqtt_uri,
            sizeof(saved_mqtt_uri));

    /*
     * If MQTT configuration does not exist,
     * start full network provisioning.
     */

    if (
        mqtt_cfg_status ==
        ESP_ERR_NVS_NOT_FOUND)
    {
        ESP_LOGW(
            TAG,
            "MQTT configuration missing");

        ESP_LOGI(
            TAG,
            "Entering full network provisioning");

        start_ble_provisioning();

        return;
    }

    else if (mqtt_cfg_status != ESP_OK)
    {
        ESP_LOGW(
            TAG,
            "Unable to load MQTT configuration: %s",
            esp_err_to_name(mqtt_cfg_status));
    }

    /* Wi-Fi configuration does not exist */
    if (!provisioned)
    {
        ESP_LOGI(
            TAG,
            "No saved Wi-Fi configuration");

        start_ble_provisioning();

        return;
    }

    ESP_LOGI(
        TAG,
        "Saved Wi-Fi configuration found");

    /* Start Wi-Fi using saved credentials */
    ESP_ERROR_CHECK(
        esp_wifi_set_mode(
            WIFI_MODE_STA));

    ESP_ERROR_CHECK(
        esp_wifi_start());

    /* Wait for saved Wi-Fi connection */
    EventBits_t bits =
        xEventGroupWaitBits(
            network_events,
            WIFI_CONNECTED_BIT,
            pdFALSE,
            pdTRUE,
            pdMS_TO_TICKS(
                WIFI_CONNECT_TIMEOUT_MS));

    if (bits & WIFI_CONNECTED_BIT)
    {
        ESP_LOGI(
            TAG,
            "Connected using saved credentials");

        wifi_prov_mgr_deinit();

        return;
    }

    /*
     * Saved Wi-Fi connection failed.
     * Switch to BLE provisioning.
     */

    ESP_LOGW(
        TAG,
        "Saved Wi-Fi connection timed out");

    xEventGroupSetBits(
        network_events,
        PROVISIONING_BIT);

    ESP_ERROR_CHECK(
        esp_wifi_stop());

    start_ble_provisioning();
}

/* =====================================================
 * START MQTT USING SAVED CONFIGURATION
 * ===================================================== */

static void setup_mqtt(void)
{
    static char broker_uri[MQTT_URI_MAX_LEN];

    esp_err_t mqtt_config_result =
        config_load_mqtt(
            broker_uri,
            sizeof(broker_uri));

    if (mqtt_config_result == ESP_OK)
    {
        ESP_LOGI(
            TAG,
            "Using saved MQTT configuration");

        ESP_LOGI(
            TAG,
            "MQTT broker: %s",
            broker_uri);

        /* =========================================
         * Automatic MQTT Broker Selection
         * ========================================= */

        static char discovered_uri[BROKER_URI_SIZE] = {0};

        const char *active_broker_uri = broker_uri;

        ESP_LOGI(
            TAG,
            "Starting automatic MQTT broker discovery");

        esp_err_t discovery_result =
            broker_discovery_find(
                discovered_uri,
                sizeof(discovered_uri));

        if (discovery_result == ESP_OK)
        {
            ESP_LOGI(
                TAG,
                "Discovered broker: %s",
                discovered_uri);

            bool same_broker =
                strcmp(
                    discovered_uri,
                    broker_uri) == 0;

            if (same_broker)
            {
                active_broker_uri = discovered_uri;

                ESP_LOGI(
                    TAG,
                    "MQTT source: MDNS_CONFIRMED");
            }
            else if (BROKER_ALLOW_DYNAMIC_URI)
            {
                active_broker_uri = discovered_uri;

                ESP_LOGW(
                    TAG,
                    "Using dynamic broker in trusted LAN lab mode");

                ESP_LOGI(
                    TAG,
                    "MQTT source: MDNS_DYNAMIC");
            }
            else
            {
                ESP_LOGW(
                    TAG,
                    "Discovered URI differs from saved configuration");

                ESP_LOGW(
                    TAG,
                    "Dynamic URI is not authorized");

                ESP_LOGI(
                    TAG,
                    "MQTT source: NVS_FALLBACK");
            }
        }
        else
        {
            ESP_LOGW(
                TAG,
                "Broker discovery unavailable: %s",
                esp_err_to_name(discovery_result));

            ESP_LOGI(
                TAG,
                "MQTT source: NVS_FALLBACK");
        }

        ESP_LOGI(
            TAG,
            "Saved MQTT URI: %s",
            broker_uri);

        ESP_LOGI(
            TAG,
            "Active MQTT URI: %s",
            active_broker_uri);

        mqtt_service_start(active_broker_uri);
    }
    else
    {
        ESP_LOGW(
            TAG,
            "MQTT configuration unavailable: %s",
            esp_err_to_name(
                mqtt_config_result));

        ESP_LOGW(
            TAG,
            "MQTT service not started");
    }
}

static void hybrid_network_task(void *arg)
{
    (void)arg;

    ESP_LOGI(
        TAG,
        "Hybrid Network Task started");

    wifi_config_t wifi_config = {0};

    esp_err_t err = esp_wifi_set_mode(
        WIFI_MODE_STA);

    if (err != ESP_OK)
    {
        goto failed;
    }

    err = esp_wifi_get_config(
        WIFI_IF_STA,
        &wifi_config);

    if (
        err != ESP_OK ||
        wifi_config.sta.ssid[0] == '\0')
    {
        ESP_LOGW(
            TAG,
            "No saved Wi-Fi configuration");

        ESP_LOGI(
            TAG,
            "BLE Direct remains available");

        vTaskDelete(NULL);
        return;
    }

    // Read credentials only from existing storage.
    // Never print the saved password.

    err = esp_wifi_start();

    if (err != ESP_OK)
    {
        goto failed;
    }

    ESP_LOGI(
        TAG,
        "Waiting for Wi-Fi without blocking BLE");

    while (true)
    {
        esp_netif_t *sta =
            esp_netif_get_handle_from_ifkey(
                "WIFI_STA_DEF");

        esp_netif_ip_info_t ip_info = {0};

        wifi_ap_record_t ap_info = {0};

        bool ready =
            sta != NULL &&
            esp_netif_is_netif_up(sta) &&
            esp_wifi_sta_get_ap_info(
                &ap_info) == ESP_OK &&
            esp_netif_get_ip_info(
                sta,
                &ip_info) == ESP_OK &&
            ip_info.ip.addr != 0;

        if (ready)
        {
            break;
        }

        vTaskDelay(
            pdMS_TO_TICKS(1000));
    }

    char broker_uri[MQTT_URI_MAX_LEN] = {0};

    err = config_load_mqtt(
        broker_uri,
        sizeof(broker_uri));

    if (err != ESP_OK)
    {
        ESP_LOGW(
            TAG,
            "No saved MQTT configuration");

        ESP_LOGI(
            TAG,
            "BLE Direct remains available");

        vTaskDelete(NULL);
        return;
    }

    ESP_LOGI(
        TAG,
        "Wi-Fi ready, starting MQTT Service");

    // Existing MQTT initialization, discovery
    // and supervisor logic.
    setup_mqtt();

    vTaskDelete(NULL);
    return;

failed:

    ESP_LOGE(
        TAG,
        "Hybrid network initialization failed: %s",
        esp_err_to_name(err));

    ESP_LOGI(
        TAG,
        "BLE Direct remains available");

    vTaskDelete(NULL);
}

/* =====================================================
 * MAIN APPLICATION
 * ===================================================== */

void app_main(void)
{
    ESP_LOGI(
        TAG,
        "======================================");

    ESP_LOGI(
        TAG,
        "Exercise202 - Smart Light V3");

    ESP_LOGI(
        TAG,
        "Hybrid MQTT + BLE Direct");

    ESP_LOGI(
        TAG,
        "======================================");

    /* Initialize persistent storage */
    storage_init();

    /* Shared Light Controller owns GPIO initialization. */
    ESP_ERROR_CHECK(
        light_controller_init(
            RELAY_GPIO,
            RELAY_ON_LEVEL));

    /* Initialize network subsystem once. */
    network_init();

    // One-shot physical Direct mode; never start MQTT or BLE in this boot.
    if (network_direct_take_request())
    {
        xEventGroupSetBits(network_events, PROVISIONING_BIT);
        xEventGroupClearBits(network_events, WIFI_CONNECTED_BIT);
        ESP_LOGI(TAG, "BOOT MODE: SOFTAP DIRECT");
        esp_err_t direct_err = softap_direct_run();
        ESP_LOGI(TAG, "Direct session ended: %s", esp_err_to_name(direct_err));
        esp_restart();
        return;
    }

    if (network_reconfig_requested())
    {

#if SMARTLIGHT_SOFTAP_PROBE

        ESP_LOGI(
            TAG,
            "BOOT MODE: SOFTAP NETWORK SETUP");

        // Pause the original automatic Wi-Fi reconnect.
        xEventGroupSetBits(
            network_events,
            PROVISIONING_BIT);

        xEventGroupClearBits(
            network_events,
            WIFI_CONNECTED_BIT);

        esp_err_t softap_result =
            softap_provisioning_probe();

        xEventGroupClearBits(
            network_events,
            PROVISIONING_BIT);

        if (softap_result != ESP_OK)
        {
            ESP_LOGE(
                TAG,
                "SoftAP setup failed: %s",
                esp_err_to_name(softap_result));

            return;
        }

        ESP_LOGI(
            TAG,
            "SoftAP timeout, switching to BLE provisioning");

#endif

        ESP_LOGI(
            TAG,
            "BOOT MODE: NETWORK PROVISIONING");

        /* Use the existing provisioning flow.
         * Do not start BLE Direct in this boot.
         */
        setup_wifi();

        /* setup_wifi() must have completed provisioning and
         * deinitialized the manager before clearing the NVS flag.
         */
        const EventBits_t required_prov_bits =
            PROV_FINISHED_BIT | PROV_CRED_SUCCESS_BIT;

        EventBits_t prov_bits =
            xEventGroupGetBits(network_events);

        if ((prov_bits & required_prov_bits) != required_prov_bits ||
            (prov_bits & PROVISIONING_BIT) != 0)
        {
            ESP_LOGE(
                TAG,
                "Provisioning did not complete successfully");

            return;
        }

        /* Confirm Wi-Fi has an IP after provisioning. */
        EventBits_t wifi_bits =
            xEventGroupWaitBits(
                network_events,
                WIFI_CONNECTED_BIT,
                pdFALSE,
                pdTRUE,
                pdMS_TO_TICKS(WIFI_CONNECT_TIMEOUT_MS));

        if (!(wifi_bits & WIFI_CONNECTED_BIT))
        {
            ESP_LOGE(
                TAG,
                "Provisioned Wi-Fi is unavailable");

            return;
        }

        char saved_uri[MQTT_URI_MAX_LEN] = {0};

        esp_err_t err = config_load_mqtt(
            saved_uri,
            sizeof(saved_uri));

        if (err != ESP_OK || saved_uri[0] == '\0')
        {
            ESP_LOGE(
                TAG,
                "Provisioning configuration incomplete");

            return;
        }

        err = network_reconfig_clear();

        if (err != ESP_OK)
        {
            ESP_LOGE(
                TAG,
                "Unable to clear reconfiguration request");

            return;
        }

        ESP_LOGI(
            TAG,
            "Provisioning completed, restarting");

        esp_restart();

        return;
    }

    ESP_LOGI(
        TAG,
        "BOOT MODE: HYBRID MQTT + BLE");

    esp_err_t ble_result =
        ble_offline_start();

    if (ble_result != ESP_OK)
    {
        ESP_LOGE(
            TAG,
            "BLE startup failed: %s",
            esp_err_to_name(ble_result));
    }

    esp_err_t button_result =
        network_reconfig_button_start();

    if (button_result != ESP_OK)
    {
        ESP_LOGE(
            TAG,
            "Reconfiguration button unavailable: %s",
            esp_err_to_name(button_result));
    }

    BaseType_t network_result =
        xTaskCreate(
            hybrid_network_task,
            "hybrid_network",
            6144,
            NULL,
            5,
            NULL);

    if (network_result != pdPASS)
    {
        ESP_LOGE(
            TAG,
            "Unable to start Hybrid Network Task");
    }

    /* Main monitoring loop */
    while (1)
    {
        EventBits_t bits =
            xEventGroupGetBits(
                network_events);

        if (bits & WIFI_CONNECTED_BIT)
        {
            ESP_LOGI(
                TAG,
                "Wi-Fi connected");
        }
        else
        {
            ESP_LOGW(
                TAG,
                "Wi-Fi disconnected");
        }

        vTaskDelay(
            pdMS_TO_TICKS(10000));
    }
}
