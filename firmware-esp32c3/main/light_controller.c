
#include <stdbool.h>
#include <stdint.h>

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

#include "esp_log.h"

#include "light_controller.h"

static const char *TAG = "LIGHT_CONTROLLER";

static SemaphoreHandle_t s_mutex = NULL;

static gpio_num_t s_gpio;

static int s_on_level;

static bool s_initialized = false;

static light_snapshot_t s_state = {
    .on = false,
    .source = LIGHT_SOURCE_NONE,
    .revision = 0
};


/* =========================================
 * Command source
 * ========================================= */

static const char *source_name(
    light_source_t source
)
{
    switch (source)
    {
        case LIGHT_SOURCE_MQTT:
            return "MQTT";

        case LIGHT_SOURCE_BLE:
            return "BLE";

        case LIGHT_SOURCE_SOFTAP:
            return "SOFTAP";

        default:
            return "NONE";
    }
}


/* =========================================
 * Update output while holding mutex
 * ========================================= */

static esp_err_t apply_locked(
    bool on,
    light_source_t source
)
{
    light_source_t next_source =
        on ? source : LIGHT_SOURCE_NONE;

    int level = on
        ? s_on_level
        : !s_on_level;

    esp_err_t err = gpio_set_level(
        s_gpio,
        level
    );

    if (err != ESP_OK)
    {
        return err;
    }

    if (
        s_state.on != on ||
        s_state.source != next_source
    )
    {
        s_state.on = on;

        s_state.source = next_source;

        s_state.revision++;
    }

    return ESP_OK;
}


/* =========================================
 * Initialize shared controller
 * ========================================= */

esp_err_t light_controller_init(
    gpio_num_t gpio,
    int on_level
)
{
    if (s_initialized)
    {
        return ESP_ERR_INVALID_STATE;
    }

    if (
        !GPIO_IS_VALID_OUTPUT_GPIO(gpio) ||
        (on_level != 0 && on_level != 1)
    )
    {
        return ESP_ERR_INVALID_ARG;
    }

    s_mutex = xSemaphoreCreateMutex();

    if (s_mutex == NULL)
    {
        return ESP_ERR_NO_MEM;
    }

    s_gpio = gpio;

    s_on_level = on_level;

    gpio_config_t config = {
        .pin_bit_mask = 1ULL << gpio,
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE
    };

    esp_err_t err = gpio_config(
        &config
    );

    if (err != ESP_OK)
    {
        goto failed;
    }

    err = gpio_set_level(
        s_gpio,
        !s_on_level
    );

    if (err != ESP_OK)
    {
        goto failed;
    }

    s_state.on = false;

    s_state.source = LIGHT_SOURCE_NONE;

    s_state.revision = 1;

    s_initialized = true;

    ESP_LOGI(
        TAG,
        "Shared Light Controller initialized"
    );

    ESP_LOGI(
        TAG,
        "GPIO: %d, State: OFF",
        (int)s_gpio
    );

    return ESP_OK;

failed:

    vSemaphoreDelete(s_mutex);

    s_mutex = NULL;

    return err;
}


/* =========================================
 * Set output
 * ========================================= */

esp_err_t light_controller_set(
    bool on,
    light_source_t source
)
{
    if (!s_initialized)
    {
        return ESP_ERR_INVALID_STATE;
    }

    if (
        source != LIGHT_SOURCE_MQTT &&
        source != LIGHT_SOURCE_BLE &&
        source != LIGHT_SOURCE_SOFTAP
    )
    {
        return ESP_ERR_INVALID_ARG;
    }

    if (
        xSemaphoreTake(
            s_mutex,
            portMAX_DELAY
        ) != pdTRUE
    )
    {
        return ESP_ERR_TIMEOUT;
    }

    esp_err_t err =
        apply_locked(on, source);

    uint32_t revision =
        s_state.revision;

    xSemaphoreGive(s_mutex);

    if (err == ESP_OK)
    {
        ESP_LOGI(
            TAG,
            "Command=%s, Source=%s, Revision=%lu",
            on ? "ON" : "OFF",
            source_name(source),
            (unsigned long)revision
        );
    }

    return err;
}


/* =========================================
 * Read current state
 * ========================================= */

esp_err_t light_controller_get_snapshot(
    light_snapshot_t *snapshot
)
{
    if (!s_initialized)
    {
        return ESP_ERR_INVALID_STATE;
    }

    if (snapshot == NULL)
    {
        return ESP_ERR_INVALID_ARG;
    }

    if (
        xSemaphoreTake(
            s_mutex,
            portMAX_DELAY
        ) != pdTRUE
    )
    {
        return ESP_ERR_TIMEOUT;
    }

    *snapshot = s_state;

    xSemaphoreGive(s_mutex);

    return ESP_OK;
}


/* =========================================
 * Transport disconnection
 * ========================================= */

esp_err_t light_controller_on_disconnect(
    light_source_t source
)
{
    if (!s_initialized)
    {
        return ESP_ERR_INVALID_STATE;
    }

    if (
        source != LIGHT_SOURCE_MQTT &&
        source != LIGHT_SOURCE_BLE &&
        source != LIGHT_SOURCE_SOFTAP
    )
    {
        return ESP_ERR_INVALID_ARG;
    }

    if (
        xSemaphoreTake(
            s_mutex,
            portMAX_DELAY
        ) != pdTRUE
    )
    {
        return ESP_ERR_TIMEOUT;
    }

    bool owns_output =
        s_state.on &&
        s_state.source == source;

    esp_err_t err = ESP_OK;

    if (owns_output)
    {
        err = apply_locked(
            false,
            LIGHT_SOURCE_NONE
        );
    }

    xSemaphoreGive(s_mutex);

    if (err == ESP_OK)
    {
        ESP_LOGI(
            TAG,
            "%s disconnected: %s",
            source_name(source),
            owns_output
                ? "Output OFF"
                : "Output unchanged"
        );
    }

    return err;
}
