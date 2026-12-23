#ifndef SOFTAP_DIRECT_H
#define SOFTAP_DIRECT_H
#include "esp_err.h"
// Called at boot, before MQTT/BLE or the STA interface is started.
// Caller must restart after this function returns, including on failure.
esp_err_t softap_direct_run(void);
#endif
