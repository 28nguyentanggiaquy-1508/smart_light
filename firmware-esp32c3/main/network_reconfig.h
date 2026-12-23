
#ifndef NETWORK_RECONFIG_H
#define NETWORK_RECONFIG_H

#include <stdbool.h>
#include "esp_err.h"

#define RECONFIG_GPIO 9
#define RECONFIG_HOLD_MS 3000

#define RECONFIG_DIRECT_HOLD_MS 7000
bool network_reconfig_requested(void);

// Consume a one-shot Direct boot request.
bool network_direct_take_request(void);

esp_err_t network_reconfig_clear(void);

esp_err_t network_reconfig_button_start(void);

#endif
