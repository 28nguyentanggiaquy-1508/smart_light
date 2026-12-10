
#ifndef MQTT_SUPERVISOR_H
#define MQTT_SUPERVISOR_H

#include <stdbool.h>

#include "esp_err.h"
#include "mqtt_client.h"

// Supervisor configuration
#define MQTT_SUPERVISOR_CHECK_MS       1000
#define MQTT_SUPERVISOR_OFFLINE_MS     30000

#define MQTT_SUPERVISOR_STACK_SIZE     6144
#define MQTT_SUPERVISOR_PRIORITY       5

// MQTT connection configuration
#define MQTT_RECONNECT_INTERVAL_MS    5000
#define MQTT_NETWORK_TIMEOUT_MS       5000
#define MQTT_KEEPALIVE_SECONDS        15

// Automatic Rediscovery
#define MQTT_REDISCOVERY_INTERVAL_MS  30000
#define MQTT_PENDING_URI_TTL_MS        30000

esp_err_t mqtt_supervisor_prepare(
    const char *initial_uri
);

esp_err_t mqtt_supervisor_start(void);

void mqtt_supervisor_notify_connected(void);

void mqtt_supervisor_notify_disconnected(void);

void mqtt_supervisor_before_connect(
    esp_mqtt_client_handle_t client
);

bool mqtt_supervisor_is_connected(void);

bool mqtt_supervisor_needs_rediscovery(void);

#endif
