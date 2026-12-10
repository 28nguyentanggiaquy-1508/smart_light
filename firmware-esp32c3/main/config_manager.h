
#ifndef CONFIG_MANAGER_H
#define CONFIG_MANAGER_H

#include <stddef.h>
#include "esp_err.h"

#define MQTT_URI_MAX_LEN 160

esp_err_t config_save_mqtt(
    const char *host,
    int port
);

esp_err_t config_load_mqtt(
    char *uri,
    size_t uri_size
);

#endif
