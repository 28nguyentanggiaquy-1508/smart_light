
#include <stdio.h>
#include <string.h>
#include <stdbool.h>
#include <stdint.h>
#include <ctype.h>

#include "esp_log.h"
#include "esp_event.h"
#include "esp_err.h"

#include "mqtt_client.h"
#include "mqtt_config.h"
#include "mqtt_service.h"
#include "mqtt_supervisor.h"

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "light_controller.h"

static const char *TAG = "MQTT_SERVICE";

static esp_mqtt_client_handle_t mqtt_client = NULL;
static TaskHandle_t s_state_publish_task = NULL;

/* Sync protocol (7.5E). Use shared header definitions when available. */
#ifndef MQTT_TOPIC_SYNC_REQUEST
#define MQTT_TOPIC_SYNC_REQUEST "exercise202/device/sync/request"
#endif

#ifndef MQTT_TOPIC_SYNC_RESPONSE
#define MQTT_TOPIC_SYNC_RESPONSE "exercise202/device/sync/response"
#endif

#define SYNC_REQUEST_ID_LEN 32

/* Request a publish from the single shared state publisher. */
static void request_state_publish(void)
{
    TaskHandle_t task = s_state_publish_task;

    if (task != NULL)
    {
        xTaskNotifyGive(task);
    }
}

/* Xu ly lenh MQTT */
static void process_command(const char *data, int len)
{
    char command[32];

    if (data == NULL || len <= 0 || len >= (int)sizeof(command))
    {
        ESP_LOGW(TAG, "Invalid command length");
        return;
    }

    int start = 0;
    int end = len;

    while (start < end &&
           isspace((unsigned char)data[start]))
    {
        start++;
    }

    while (end > start &&
           isspace((unsigned char)data[end - 1]))
    {
        end--;
    }

    int command_len = end - start;

    for (int i = 0; i < command_len; i++)
    {
        command[i] = toupper(
            (unsigned char)data[start + i]);
    }

    command[command_len] = '\0';

    ESP_LOGI(TAG, "Received command: %s", command);

    if (command_len == 2 &&
        memcmp(command, "ON", 2) == 0)
    {
        esp_err_t result = light_controller_set(
            true,
            LIGHT_SOURCE_MQTT);

        if (result != ESP_OK)
        {
            ESP_LOGE(
                TAG,
                "MQTT ON command failed: %s",
                esp_err_to_name(result));
            return;
        }

        request_state_publish();
    }
    else if (command_len == 3 &&
             memcmp(command, "OFF", 3) == 0)
    {
        esp_err_t result = light_controller_set(
            false,
            LIGHT_SOURCE_MQTT);

        if (result != ESP_OK)
        {
            ESP_LOGE(
                TAG,
                "MQTT OFF command failed: %s",
                esp_err_to_name(result));
            return;
        }

        request_state_publish();
    }
    else
    {
        ESP_LOGW(TAG, "Unsupported command");
    }
}

/* Device State Synchronization (7.5E). */
static bool is_sync_request(esp_mqtt_event_handle_t event)
{
    return event != NULL &&
           event->topic != NULL &&
           event->topic_len == (int)strlen(MQTT_TOPIC_SYNC_REQUEST) &&
           memcmp(
               event->topic,
               MQTT_TOPIC_SYNC_REQUEST,
               event->topic_len) == 0;
}

static void handle_sync_request(
    esp_mqtt_event_handle_t event,
    bool output_on)
{
    if (event == NULL ||
        event->data == NULL ||
        event->retain ||
        event->current_data_offset != 0 ||
        event->data_len != event->total_data_len ||
        event->data_len != SYNC_REQUEST_ID_LEN)
    {
        ESP_LOGW(TAG, "Invalid sync request ignored");
        return;
    }

    for (int i = 0; i < SYNC_REQUEST_ID_LEN; i++)
    {
        char ch = event->data[i];

        if (!((ch >= '0' && ch <= '9') ||
              (ch >= 'a' && ch <= 'f')))
        {
            ESP_LOGW(TAG, "Invalid sync request ID");
            return;
        }
    }

    char response[SYNC_REQUEST_ID_LEN + 1 + 3 + 1] = {0};

    int written = snprintf(
        response,
        sizeof(response),
        "%.*s|%s",
        SYNC_REQUEST_ID_LEN,
        event->data,
        output_on ? "ON" : "OFF");

    if (written < 0 || written >= (int)sizeof(response))
    {
        ESP_LOGE(TAG, "Unable to format sync response");
        return;
    }

    int msg_id = esp_mqtt_client_publish(
        event->client,
        MQTT_TOPIC_SYNC_RESPONSE,
        response,
        written,
        0,
        0);

    if (msg_id < 0)
    {
        ESP_LOGW(TAG, "MQTT sync response publish failed");
        return;
    }

    ESP_LOGI(TAG, "Sync response: %s", response);
}

/* Xu ly su kien MQTT */
static void mqtt_event_handler(
    void *handler_args,
    esp_event_base_t base,
    int32_t event_id,
    void *event_data)
{
    esp_mqtt_event_handle_t event = event_data;

    switch ((esp_mqtt_event_id_t)event_id)
    {
    case MQTT_EVENT_BEFORE_CONNECT:

        mqtt_supervisor_before_connect(
            event->client);

        break;
    case MQTT_EVENT_CONNECTED:

        mqtt_supervisor_notify_connected();

        ESP_LOGI(TAG, "MQTT connected successfully");

        esp_mqtt_client_subscribe(
            mqtt_client,
            MQTT_TOPIC_CONTROL,
            1);

        esp_mqtt_client_subscribe(
            mqtt_client,
            MQTT_TOPIC_SYNC_REQUEST,
            0);

        esp_mqtt_client_publish(
            mqtt_client,
            MQTT_TOPIC_DEVICE,
            "ONLINE",
            0,
            1,
            1);

        request_state_publish();

        break;

    case MQTT_EVENT_DISCONNECTED:

        mqtt_supervisor_notify_disconnected();

        light_controller_on_disconnect(
            LIGHT_SOURCE_MQTT);

        ESP_LOGW(TAG, "MQTT disconnected - Light Controller notified");

        break;

    case MQTT_EVENT_SUBSCRIBED:

        ESP_LOGI(
            TAG,
            "Subscribed successfully, msg_id=%d",
            event->msg_id);

        break;

    case MQTT_EVENT_PUBLISHED:

        ESP_LOGI(
            TAG,
            "Publish acknowledged, msg_id=%d",
            event->msg_id);

        break;

    case MQTT_EVENT_DATA:

        if (event->current_data_offset != 0 ||
            event->data_len != event->total_data_len)
        {
            ESP_LOGW(TAG, "Fragmented command ignored");
            break;
        }

        if (event->retain)
        {
            ESP_LOGW(TAG, "Retained command ignored");
            break;
        }

        if (is_sync_request(event))
        {
            light_snapshot_t snapshot = {0};

            esp_err_t err =
                light_controller_get_snapshot(&snapshot);

            if (err == ESP_OK)
            {
                handle_sync_request(
                    event,
                    snapshot.on);
            }
            else
            {
                ESP_LOGW(
                    TAG,
                    "Sync snapshot unavailable: %s",
                    esp_err_to_name(err));
            }

            break;
        }

        if (event->topic != NULL &&
            event->topic_len == strlen(MQTT_TOPIC_CONTROL) &&
            memcmp(
                event->topic,
                MQTT_TOPIC_CONTROL,
                event->topic_len) == 0)
        {
            process_command(
                event->data,
                event->data_len);
        }

        break;

    case MQTT_EVENT_ERROR:

        ESP_LOGE(TAG, "MQTT connection error");

        if (event->error_handle != NULL)
        {
            ESP_LOGE(
                TAG,
                "MQTT error type: %d",
                event->error_handle->error_type);

            ESP_LOGE(
                TAG,
                "Connect return code: %d",
                event->error_handle->connect_return_code);
        }

        break;

    default:
        break;
    }
}

static void mqtt_state_publish_task(void *arg)
{
    esp_mqtt_client_handle_t mqtt =
        (esp_mqtt_client_handle_t)arg;

    uint32_t last_revision = 0;

    TickType_t last_publish = 0;

    bool previously_connected = false;

    bool published = false;
    bool publish_requested = false;

    ESP_LOGI(
        TAG,
        "MQTT Shared State Publisher started");

    while (true)
    {
        bool connected =
            mqtt_supervisor_is_connected();

        if (!connected)
        {
            previously_connected = false;

            published = false;
        }
        else
        {
            light_snapshot_t snapshot = {0};

            esp_err_t err =
                light_controller_get_snapshot(
                    &snapshot);

            if (err == ESP_OK)
            {
                TickType_t now =
                    xTaskGetTickCount();

                bool changed =
                    snapshot.revision !=
                    last_revision;

                bool refresh_due =
                    now - last_publish >=
                    pdMS_TO_TICKS(5000);

                if (
                    !previously_connected ||
                    !published ||
                    publish_requested ||
                    changed ||
                    refresh_due)
                {
                    const char *payload =
                        snapshot.on
                            ? "ON"
                            : "OFF";

                    int result =
                        esp_mqtt_client_publish(
                            mqtt,
                            MQTT_TOPIC_STATUS,
                            payload,
                            0,
                            0,
                            1);

                    if (result >= 0)
                    {
                        published = true;

                        last_revision =
                            snapshot.revision;

                        last_publish =
                            xTaskGetTickCount();

                        ESP_LOGI(
                            TAG,
                            "Shared state published: %s, "
                            "Revision=%lu",
                            payload,
                            (unsigned long)
                                snapshot.revision);
                    }
                    else
                    {
                        published = false;
                    }
                }
            }

            previously_connected = true;
        }

        publish_requested =
            ulTaskNotifyTake(
                pdTRUE,
                pdMS_TO_TICKS(250)) > 0;
    }
}

/* Khoi dong MQTT Client */
void mqtt_service_start(const char *broker_uri)
{
    if (broker_uri == NULL ||
        broker_uri[0] == '\0')
    {
        ESP_LOGW(TAG, "MQTT broker not configured");
        return;
    }
    if (mqtt_client != NULL)
    {
        return;
    }
    esp_mqtt_client_config_t mqtt_cfg = {

        .broker.address.uri = broker_uri,

        .credentials.username = MQTT_USERNAME,

        .credentials.client_id = MQTT_CLIENT_ID,

        .credentials.authentication.password =
            MQTT_PASSWORD,

        .session.protocol_ver = MQTT_PROTOCOL_V_3_1_1,

        .session.keepalive = 30,

        .session.last_will.topic = MQTT_TOPIC_DEVICE,

        .session.last_will.msg = "OFFLINE",

        .session.last_will.msg_len = 7,

        .session.last_will.qos = 1,

        .session.last_will.retain = true,

        .network.disable_auto_reconnect = false,

        .network.reconnect_timeout_ms = 5000};

    /* MQTT Connection Supervisor configuration */

    mqtt_cfg.network.disable_auto_reconnect = false;

    mqtt_cfg.network.reconnect_timeout_ms =
        MQTT_RECONNECT_INTERVAL_MS;

    mqtt_cfg.network.timeout_ms =
        MQTT_NETWORK_TIMEOUT_MS;

    mqtt_cfg.session.keepalive =
        MQTT_KEEPALIVE_SECONDS;

    mqtt_cfg.session.disable_keepalive = false;

    mqtt_client = esp_mqtt_client_init(&mqtt_cfg);

    if (mqtt_client == NULL)
    {
        ESP_LOGE(TAG, "MQTT initialization failed");
        return;
    }

    ESP_ERROR_CHECK(
        esp_mqtt_client_register_event(
            mqtt_client,
            ESP_EVENT_ANY_ID,
            mqtt_event_handler,
            NULL));

    /* Prepare the supervisor before MQTT can emit connection events. */
    esp_err_t prepare_result =
        mqtt_supervisor_prepare(
            broker_uri);

    if (prepare_result != ESP_OK)
    {
        ESP_LOGE(
            TAG,
            "MQTT Supervisor prepare failed: %s",
            esp_err_to_name(prepare_result));

        esp_mqtt_client_destroy(mqtt_client);
        mqtt_client = NULL;
        return;
    }

    ESP_ERROR_CHECK(
        esp_mqtt_client_start(mqtt_client));

    ESP_LOGI(TAG, "MQTT Client started");

    esp_err_t supervisor_result =
        mqtt_supervisor_start();

    if (supervisor_result != ESP_OK)
    {
        ESP_LOGE(
            TAG,
            "MQTT Supervisor start failed: %s",
            esp_err_to_name(supervisor_result));

        return;
    }

    if (s_state_publish_task == NULL)
    {
        BaseType_t task_result = xTaskCreate(
            mqtt_state_publish_task,
            "mqtt_state_pub",
            3072,
            mqtt_client,
            4,
            &s_state_publish_task);

        if (task_result != pdPASS)
        {
            s_state_publish_task = NULL;

            ESP_LOGE(
                TAG,
                "Failed to create shared state publisher");
        }
    }
}
