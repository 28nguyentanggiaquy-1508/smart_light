
#include <stdint.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "driver/gpio.h"

#include "esp_system.h"
#include "esp_log.h"
#include "nvs.h"

#include "network_reconfig.h"

static const char *TAG = "NETWORK_RECONFIG";

#define NVS_NAMESPACE "net_recfg"
#define NVS_REQUEST_KEY "requested"

#define BUTTON_POLL_MS 50

static TaskHandle_t button_task_handle = NULL;

/* Save reconfiguration request */
static esp_err_t save_request(uint8_t value)
{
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

    err = nvs_set_u8(
        handle,
        NVS_REQUEST_KEY,
        value
    );

    if (err == ESP_OK)
    {
        err = nvs_commit(handle);
    }

    nvs_close(handle);

    return err;
}

/* Read saved reconfiguration request */
static uint8_t read_request(void)
{
    nvs_handle_t handle;

    esp_err_t err = nvs_open(
        NVS_NAMESPACE,
        NVS_READONLY,
        &handle
    );

    if (err == ESP_ERR_NVS_NOT_FOUND)
    {
        return false;
    }

    if (err != ESP_OK)
    {
        ESP_LOGW(
            TAG,
            "Cannot read request: %s",
            esp_err_to_name(err)
        );

        return false;
    }

    uint8_t requested = 0;

    err = nvs_get_u8(
        handle,
        NVS_REQUEST_KEY,
        &requested
    );

    nvs_close(handle);

    return err == ESP_OK ? requested : 0;
}

bool network_reconfig_requested(void)
{
    return read_request() == 1;
}

bool network_direct_take_request(void)
{
    if (read_request() != 2) return false;
    // Consume before entering AP so a reset always returns to normal mode.
    esp_err_t err = save_request(0);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Cannot consume Direct boot request: %s", esp_err_to_name(err));
        return false;
    }
    return true;
}

/* Clear reconfiguration flag */
esp_err_t network_reconfig_clear(void)
{
    esp_err_t err = save_request(0);

    if (err == ESP_OK)
    {
        ESP_LOGI(
            TAG,
            "Reconfiguration request cleared"
        );
    }

    return err;
}

/* Detect a long press and release */
static void reconfig_button_task(void *arg)
{
    (void)arg;

    bool pressed = false;
    bool long_press = false;

    TickType_t pressed_at = 0;

    /* Ignore a button already held at startup */
    while (gpio_get_level(RECONFIG_GPIO) == 0)
    {
        vTaskDelay(pdMS_TO_TICKS(BUTTON_POLL_MS));
    }

    while (1)
    {
        int level = gpio_get_level(RECONFIG_GPIO);

        if (level == 0)
        {
            if (!pressed)
            {
                pressed = true;
                long_press = false;

                pressed_at = xTaskGetTickCount();
            }

            TickType_t elapsed =
                xTaskGetTickCount() - pressed_at;

            if (!long_press &&
                elapsed >= pdMS_TO_TICKS(RECONFIG_HOLD_MS))
            {
                long_press = true;

                ESP_LOGW(
                    TAG,
                    "Long press detected. Release BOOT button."
                );
            }
        }
        else if (pressed)
        {
            const TickType_t held = xTaskGetTickCount() - pressed_at;
            if (long_press)
            {
                /* Wait for stable button release */
                vTaskDelay(pdMS_TO_TICKS(150));

                if (gpio_get_level(RECONFIG_GPIO) == 0)
                {
                    continue;
                }

                const bool direct = held >= pdMS_TO_TICKS(RECONFIG_DIRECT_HOLD_MS);
                esp_err_t err = save_request(direct ? 2 : 1);

                if (err == ESP_OK)
                {
                    ESP_LOGI(
                        TAG,
                        "Reconfiguration request saved"
                    );

                    ESP_LOGI(
                        TAG,
                        "%s", direct ? "Restarting into SoftAP Direct" : "Restarting into network provisioning"
                    );

                    vTaskDelay(pdMS_TO_TICKS(250));

                    esp_restart();
                }
                else
                {
                    ESP_LOGE(
                        TAG,
                        "Cannot save request: %s",
                        esp_err_to_name(err)
                    );
                }
            }

            pressed = false;
            long_press = false;
        }

        vTaskDelay(pdMS_TO_TICKS(BUTTON_POLL_MS));
    }
}

/* Initialize BOOT button monitoring */
esp_err_t network_reconfig_button_start(void)
{
    if (button_task_handle != NULL)
    {
        return ESP_OK;
    }

    gpio_config_t config = {
        .pin_bit_mask = (1ULL << RECONFIG_GPIO),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE
    };

    esp_err_t err = gpio_config(&config);

    if (err != ESP_OK)
    {
        return err;
    }

    BaseType_t result = xTaskCreate(
        reconfig_button_task,
        "network_reconfig",
        3072,
        NULL,
        5,
        &button_task_handle
    );

    if (result != pdPASS)
    {
        button_task_handle = NULL;

        return ESP_ERR_NO_MEM;
    }

    ESP_LOGI(
        TAG,
        "Network reconfiguration button ready"
    );

    ESP_LOGI(
        TAG,
        "BOOT: hold 3-<7 seconds for setup; >=7 seconds for Direct; release"
    );

    return ESP_OK;
}
