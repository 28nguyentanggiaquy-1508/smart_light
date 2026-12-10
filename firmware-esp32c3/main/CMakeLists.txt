
idf_component_register(
    SRCS
        "firmware-esp32c3.c"
        "mqtt_service.c"
        "mqtt_supervisor.c"
        "config_manager.c"
        "network_reconfig.c"
        "broker_discovery.c"
        "ble_offline.c"
        "light_controller.c"

    INCLUDE_DIRS
        "."

    REQUIRES
        esp_wifi
        esp_event
        esp_netif
        nvs_flash
        mqtt
        esp_driver_gpio
        esp_system
        wifi_provisioning
        protocomm
        bt
        lwip
        freertos
)
