
#ifndef SOFTAP_PROVISIONING_H
#define SOFTAP_PROVISIONING_H

#include "esp_err.h"

// Temporary SoftAP connectivity test.
#define SMARTLIGHT_SOFTAP_PROBE 1

esp_err_t softap_provisioning_probe(void);

#endif
