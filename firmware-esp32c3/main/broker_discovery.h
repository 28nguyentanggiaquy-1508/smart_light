
#ifndef BROKER_DISCOVERY_H
#define BROKER_DISCOVERY_H

#include <stddef.h>
#include "esp_err.h"

#define BROKER_SERVICE_TYPE "_mqtt"
#define BROKER_SERVICE_PROTO "_tcp"

#define BROKER_INSTANCE_NAME "Exercise202"
#define BROKER_PROJECT_ID "exercise202"
#define BROKER_ID "exercise202-main"

#define BROKER_QUERY_TIMEOUT_MS 5000
#define BROKER_MAX_RESULTS 10

#define BROKER_MAX_CANDIDATES 10
#define BROKER_TCP_TIMEOUT_MS 1500
#define BROKER_URI_SIZE 40
#define BROKER_ALLOW_DYNAMIC_URI 0
esp_err_t broker_discovery_find(
    char *uri,
    size_t uri_size
);

esp_err_t broker_discovery_test(void);

#endif
