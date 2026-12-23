
#ifndef LIGHT_CONTROLLER_H
#define LIGHT_CONTROLLER_H

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"
#include "driver/gpio.h"

typedef enum
{
    LIGHT_SOURCE_NONE = 0,
    LIGHT_SOURCE_MQTT,
    LIGHT_SOURCE_BLE,
    LIGHT_SOURCE_SOFTAP
} light_source_t;

typedef struct
{
    bool on;

    light_source_t source;

    uint32_t revision;

} light_snapshot_t;

// Initialize GPIO and shared state.

esp_err_t light_controller_init(
    gpio_num_t gpio,
    int on_level
);

// Change the light output.

esp_err_t light_controller_set(
    bool on,
    light_source_t source
);

// Read a consistent state snapshot.

esp_err_t light_controller_get_snapshot(
    light_snapshot_t *snapshot
);

// Handle transport disconnection.

esp_err_t light_controller_on_disconnect(
    light_source_t source
);

#endif
