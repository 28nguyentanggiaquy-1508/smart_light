
#include <stdio.h>
#include <string.h>
#include <stdbool.h>
#include <ctype.h>

#include "nvs.h"
#include "esp_log.h"
#include "config_manager.h"

static const char *TAG = "CONFIG_MANAGER";

#define NVS_NAMESPACE "mqtt_cfg"
#define NVS_MQTT_URI  "broker_uri"

/* Validate hostname or IPv4 */
static bool valid_host(const char *host)
{
    if (host == NULL)
    {
        return false;
    }

    size_t len = strlen(host);

    if (len == 0 || len > 128)
    {
        return false;
    }

    for (size_t i = 0; i < len; i++)
    {
        unsigned char c = (unsigned char)host[i];

        if (!isalnum(c) && c != '.' && c != '-')
        {
            return false;
        }
    }

    return true;
}

/* Save MQTT configuration */
esp_err_t config_save_mqtt(
    const char *host,
    int port)
{
    if (!valid_host(host) ||
        port < 1 ||
        port > 65535)
    {
        return ESP_ERR_INVALID_ARG;
    }

    char uri[MQTT_URI_MAX_LEN];

    int length = snprintf(
        uri,
        sizeof(uri),
        "mqtt://%s:%d",
        host,
        port
    );

    if (length < 0 ||
        (size_t)length >= sizeof(uri))
    {
        return ESP_ERR_INVALID_SIZE;
    }

    nvs_handle_t handle;

    esp_err_t err = nvs_open(
        NVS_NAMESPACE,
        NVS_READWRITE,
        &handle
    );

    if (err != ESP_OK)
    {
        return err;
    }

    err = nvs_set_str(
        handle,
        NVS_MQTT_URI,
        uri
    );

    if (err == ESP_OK)
    {
        err = nvs_commit(handle);
    }

    nvs_close(handle);

    if (err == ESP_OK)
    {
        ESP_LOGI(TAG,
                 "MQTT configuration saved");
    }

    return err;
}

/* Load MQTT configuration */
esp_err_t config_load_mqtt(
    char *uri,
    size_t uri_size)
{
    if (uri == NULL || uri_size == 0)
    {
        return ESP_ERR_INVALID_ARG;
    }

    uri[0] = '\0';

    nvs_handle_t handle;

    esp_err_t err = nvs_open(
        NVS_NAMESPACE,
        NVS_READONLY,
        &handle
    );

    if (err != ESP_OK)
    {
        return err;
    }

    size_t required_size = uri_size;

    err = nvs_get_str(
        handle,
        NVS_MQTT_URI,
        uri,
        &required_size
    );

    nvs_close(handle);

    if (err == ESP_OK)
    {
        ESP_LOGI(TAG,
                 "MQTT configuration loaded");
    }

    return err;
}
