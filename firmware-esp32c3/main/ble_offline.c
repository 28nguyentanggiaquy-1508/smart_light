
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "esp_log.h"
#include "esp_random.h"

#include "driver/gpio.h"

#include "nimble/nimble_port.h"
#include "nimble/nimble_npl.h"
#include "nimble/nimble_port_freertos.h"

#include "host/ble_hs.h"
#include "host/ble_uuid.h"
#include "host/util/util.h"

#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

#include "os/os_mbuf.h"

#include "ble_offline.h"
#include "light_controller.h"

static const char *TAG = "BLE_OFFLINE";

static uint8_t own_addr_type;

static bool s_started = false;

static uint16_t s_control_handle;

static uint16_t s_conn_handle;

static bool s_has_connection = false;

static bool s_notify_enabled = false;

static bool s_revision_valid = false;

static uint32_t s_last_revision = 0;

static struct ble_npl_callout s_state_callout;

void ble_store_config_init(void);

/* =========================================
 * BLE UUID configuration
 * ========================================= */

// e2020001-7a61-4a22-9f4e-85b1a223c001

static const ble_uuid128_t service_uuid =
    BLE_UUID128_INIT(
        0x01, 0xc0, 0x23, 0xa2,
        0xb1, 0x85, 0x4e, 0x9f,
        0x22, 0x4a, 0x61, 0x7a,
        0x01, 0x00, 0x02, 0xe2);

// e2020002-7a61-4a22-9f4e-85b1a223c001

static const ble_uuid128_t control_uuid =
    BLE_UUID128_INIT(
        0x01, 0xc0, 0x23, 0xa2,
        0xb1, 0x85, 0x4e, 0x9f,
        0x22, 0x4a, 0x61, 0x7a,
        0x02, 0x00, 0x02, 0xe2);

/* =========================================
 * GPIO control - isolated BLE test mode
 * ========================================= */

static esp_err_t set_light(bool on)
{
    return light_controller_set(
        on,
        LIGHT_SOURCE_BLE);
}

/* =========================================
 * Authenticated BLE connection check
 * ========================================= */

static bool connection_authorized(
    uint16_t conn_handle)
{
    struct ble_gap_conn_desc desc;

    int rc = ble_gap_conn_find(
        conn_handle,
        &desc);

    if (rc != 0)
    {
        return false;
    }

    return desc.sec_state.encrypted &&
           desc.sec_state.authenticated;
}

/* =========================================
 * Shared light state notification
 * ========================================= */

static void state_notification_tick(
    struct ble_npl_event *event)
{
    (void)event;

    if (
        s_has_connection &&
        s_notify_enabled &&
        connection_authorized(
            s_conn_handle))
    {
        light_snapshot_t snapshot = {0};

        esp_err_t err =
            light_controller_get_snapshot(
                &snapshot);

        if (
            err == ESP_OK &&
            (!s_revision_valid ||
             snapshot.revision != s_last_revision))
        {
            const char *state =
                snapshot.on ? "ON" : "OFF";

            struct os_mbuf *payload =
                ble_hs_mbuf_from_flat(
                    state,
                    strlen(state));

            if (payload != NULL)
            {
                int rc =
                    ble_gatts_notify_custom(
                        s_conn_handle,
                        s_control_handle,
                        payload);

                if (rc == 0)
                {
                    s_last_revision =
                        snapshot.revision;

                    s_revision_valid = true;

                    ESP_LOGI(
                        TAG,
                        "BLE_NOTIFY: State=%s, "
                        "Revision=%lu",
                        state,
                        (unsigned long)snapshot.revision);
                }
                else
                {
                    ESP_LOGW(
                        TAG,
                        "Notification failed: %d",
                        rc);
                }
            }
        }
    }

    int timer_result =
        ble_npl_callout_reset(
            &s_state_callout,
            ble_npl_time_ms_to_ticks32(500));

    if (timer_result != 0)
    {
        ESP_LOGE(
            TAG,
            "Notification timer failed: %d",
            timer_result);
    }
}

/* =========================================
 * GATT read/write handler
 * ========================================= */

static int control_access(
    uint16_t conn_handle,
    uint16_t attr_handle,
    struct ble_gatt_access_ctxt *ctxt,
    void *arg)
{
    (void)attr_handle;
    (void)arg;

    if (!connection_authorized(conn_handle))
    {
        return BLE_ATT_ERR_INSUFFICIENT_AUTHEN;
    }

    switch (ctxt->op)
    {

    case BLE_GATT_ACCESS_OP_READ_CHR:
    {
        light_snapshot_t snapshot = {0};

        if (
            light_controller_get_snapshot(
                &snapshot) != ESP_OK)
        {
            return BLE_ATT_ERR_UNLIKELY;
        }

        const char *state =
            snapshot.on ? "ON" : "OFF";

        int rc = os_mbuf_append(
            ctxt->om,
            state,
            strlen(state));

        ESP_LOGI(
            TAG,
            "BLE state read: %s, Revision=%lu",
            state,
            (unsigned long)snapshot.revision);

        return rc == 0
                   ? 0
                   : BLE_ATT_ERR_INSUFFICIENT_RES;
    }

    case BLE_GATT_ACCESS_OP_WRITE_CHR:
    {
        uint16_t length =
            OS_MBUF_PKTLEN(ctxt->om);

        if (length != 2 &&
            length != 3)
        {
            return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
        }

        char command[4] = {0};

        uint16_t copied = 0;

        int rc = ble_hs_mbuf_to_flat(
            ctxt->om,
            command,
            length,
            &copied);

        if (rc != 0 ||
            copied != length)
        {
            return BLE_ATT_ERR_UNLIKELY;
        }

        bool next_state;

        if (
            length == 2 &&
            memcmp(command, "ON", 2) == 0)
        {
            next_state = true;
        }
        else if (
            length == 3 &&
            memcmp(command, "OFF", 3) == 0)
        {
            next_state = false;
        }
        else
        {
            ESP_LOGW(
                TAG,
                "Invalid BLE command");

            return BLE_ATT_ERR_UNLIKELY;
        }

        ESP_LOGI(
            TAG,
            "BLE command: %s",
            command);

        return set_light(next_state) == ESP_OK
                   ? 0
                   : BLE_ATT_ERR_UNLIKELY;
    }

    default:
        return BLE_ATT_ERR_UNLIKELY;
    }
}

/* =========================================
 * GATT service definition
 * ========================================= */

static const struct ble_gatt_svc_def services[] =
    {
        {.type = BLE_GATT_SVC_TYPE_PRIMARY,

         .uuid = &service_uuid.u,

         .characteristics =
             (struct ble_gatt_chr_def[]){
                 {.uuid = &control_uuid.u,

                  .access_cb = control_access,

                  .val_handle = &s_control_handle,

                  .flags =
                      BLE_GATT_CHR_F_READ |
                      BLE_GATT_CHR_F_WRITE |
                      BLE_GATT_CHR_F_NOTIFY |
                      BLE_GATT_CHR_F_READ_ENC |
                      BLE_GATT_CHR_F_WRITE_ENC |
                      BLE_GATT_CHR_F_READ_AUTHEN |
                      BLE_GATT_CHR_F_WRITE_AUTHEN},

                 {0}}},

        {0}};

/* =========================================
 * BLE advertisement
 * ========================================= */

static int gap_event(
    struct ble_gap_event *event,
    void *arg);

static void start_advertising(void)
{
    if (
        s_has_connection ||
        ble_gap_adv_active())
    {
        return;
    }

    struct ble_hs_adv_fields fields = {0};

    fields.flags =
        BLE_HS_ADV_F_DISC_GEN |
        BLE_HS_ADV_F_BREDR_UNSUP;

    fields.uuids128 = &service_uuid;

    fields.num_uuids128 = 1;

    fields.uuids128_is_complete = 1;

    int rc = ble_gap_adv_set_fields(
        &fields);

    if (rc != 0)
    {
        ESP_LOGE(
            TAG,
            "Advertising fields failed: %d",
            rc);

        return;
    }

    // Place the device name in scan response
    // to stay within the legacy advertising limit.

    struct ble_hs_adv_fields response = {0};

    const char *name =
        BLE_OFFLINE_DEVICE_NAME;

    response.name =
        (const uint8_t *)name;

    response.name_len =
        strlen(name);

    response.name_is_complete = 1;

    rc = ble_gap_adv_rsp_set_fields(
        &response);

    if (rc != 0)
    {
        ESP_LOGE(
            TAG,
            "Scan response failed: %d",
            rc);

        return;
    }

    struct ble_gap_adv_params params = {0};

    params.conn_mode =
        BLE_GAP_CONN_MODE_UND;

    params.disc_mode =
        BLE_GAP_DISC_MODE_GEN;

    rc = ble_gap_adv_start(
        own_addr_type,
        NULL,
        BLE_HS_FOREVER,
        &params,
        gap_event,
        NULL);

    if (rc != 0)
    {
        ESP_LOGE(
            TAG,
            "Advertising failed: %d",
            rc);

        return;
    }

    ESP_LOGI(
        TAG,
        "Advertising: %s",
        BLE_OFFLINE_DEVICE_NAME);
}

/* =========================================
 * BLE connection events
 * ========================================= */

static int gap_event(
    struct ble_gap_event *event,
    void *arg)
{
    (void)arg;

    switch (event->type)
    {
    case BLE_GAP_EVENT_CONNECT:

        if (event->connect.status == 0)
        {
            s_conn_handle =
                event->connect.conn_handle;

            s_has_connection = true;

            s_notify_enabled = false;

            s_revision_valid = false;

            ESP_LOGI(
                TAG,
                "BLE client connected");
        }
        else
        {
            ESP_LOGW(
                TAG,
                "Connection failed: %d",
                event->connect.status);

            start_advertising();
        }

        return 0;

    case BLE_GAP_EVENT_DISCONNECT:

        s_has_connection = false;

        s_notify_enabled = false;

        s_revision_valid = false;

        ESP_LOGW(
            TAG,
            "BLE client disconnected");

        // Test-mode policy:
        // turn output OFF after disconnect.
        light_controller_on_disconnect(
            LIGHT_SOURCE_BLE);

        start_advertising();

        return 0;

    case BLE_GAP_EVENT_SUBSCRIBE:
    {
        if (
            s_has_connection &&
            event->subscribe.conn_handle ==
                s_conn_handle &&
            event->subscribe.attr_handle ==
                s_control_handle)
        {
            s_notify_enabled =
                event->subscribe.cur_notify != 0;

            s_revision_valid = false;

            ESP_LOGI(
                TAG,
                "BLE notification subscription: %s",
                s_notify_enabled
                    ? "ENABLED"
                    : "DISABLED");
        }

        return 0;
    }

    case BLE_GAP_EVENT_ADV_COMPLETE:

        start_advertising();

        return 0;

    case BLE_GAP_EVENT_PASSKEY_ACTION:
    {
        if (
            event->passkey.params.action !=
            BLE_SM_IOACT_DISP)
        {
            ble_gap_terminate(
                event->passkey.conn_handle,
                BLE_ERR_REM_USER_CONN_TERM);

            return 0;
        }

        struct ble_sm_io io = {0};

        io.action =
            BLE_SM_IOACT_DISP;

        // Generate a fresh passkey per pairing.
        io.passkey =
            esp_random() % 1000000;

        int rc = ble_sm_inject_io(
            event->passkey.conn_handle,
            &io);

        if (rc == 0)
        {
            // Local serial monitor only.
            ESP_LOGI(
                TAG,
                "Pairing passkey: %06u",
                (unsigned int)io.passkey);
        }
        else
        {
            ESP_LOGE(
                TAG,
                "Pairing failed: %d",
                rc);
        }

        return 0;
    }

    case BLE_GAP_EVENT_ENC_CHANGE:

        ESP_LOGI(
            TAG,
            "Security event: %d",
            event->enc_change.status);

        if (
            event->enc_change.status != 0 ||
            !connection_authorized(
                event->enc_change.conn_handle))
        {
            ESP_LOGW(
                TAG,
                "Authenticated pairing required");

            ble_gap_terminate(
                event->enc_change.conn_handle,
                BLE_ERR_REM_USER_CONN_TERM);
        }
        else
        {
            ESP_LOGI(
                TAG,
                "Authenticated BLE connection ready");
        }

        return 0;

    default:
        return 0;
    }
}

/* =========================================
 * NimBLE Host lifecycle
 * ========================================= */

static void on_reset(int reason)
{
    ESP_LOGW(
        TAG,
        "NimBLE reset: %d",
        reason);

    ble_npl_callout_stop(
        &s_state_callout);

    s_has_connection = false;

    s_notify_enabled = false;

    s_revision_valid = false;

    light_controller_on_disconnect(
        LIGHT_SOURCE_BLE);
}

static void on_sync(void)
{
    int rc = ble_hs_util_ensure_addr(0);

    if (rc != 0)
    {
        ESP_LOGE(
            TAG,
            "BLE address unavailable: %d",
            rc);

        return;
    }

    rc = ble_hs_id_infer_auto(
        0,
        &own_addr_type);

    if (rc != 0)
    {
        ESP_LOGE(
            TAG,
            "BLE address type error: %d",
            rc);

        return;
    }

    ESP_LOGI(
        TAG,
        "NimBLE synchronized");

    start_advertising();

    int rc_timer = ble_npl_callout_reset(
        &s_state_callout,
        ble_npl_time_ms_to_ticks32(500));

    if (rc_timer != 0)
    {
        ESP_LOGE(
            TAG,
            "Unable to start BLE state timer: %d",
            rc_timer);
    }
}

static void host_task(void *arg)
{
    (void)arg;

    ESP_LOGI(
        TAG,
        "NimBLE Host Task started");

    nimble_port_run();

    nimble_port_freertos_deinit();
}

/* =========================================
 * Public initialization
 * ========================================= */

esp_err_t ble_offline_start(void)
{
    if (s_started)
    {
        return ESP_ERR_INVALID_STATE;
    }

    light_snapshot_t snapshot = {0};

    if (
        light_controller_get_snapshot(
            &snapshot) != ESP_OK)
    {
        return ESP_ERR_INVALID_STATE;
    }

    esp_err_t err = nimble_port_init();

    if (err != ESP_OK)
    {
        ESP_LOGE(
            TAG,
            "NimBLE initialization failed");

        return err;
    }

    ble_hs_cfg.reset_cb = on_reset;

    ble_hs_cfg.sync_cb = on_sync;

    // Passkey pairing with authentication.
    ble_hs_cfg.sm_io_cap =
        BLE_HS_IO_DISPLAY_ONLY;

    ble_hs_cfg.sm_bonding = 1;

    ble_hs_cfg.sm_mitm = 1;

    ble_hs_cfg.sm_sc = 1;

    ble_hs_cfg.sm_our_key_dist =
        BLE_SM_PAIR_KEY_DIST_ENC |
        BLE_SM_PAIR_KEY_DIST_ID;

    ble_hs_cfg.sm_their_key_dist =
        BLE_SM_PAIR_KEY_DIST_ENC |
        BLE_SM_PAIR_KEY_DIST_ID;

    ble_svc_gap_init();

    ble_svc_gatt_init();

    int rc = ble_svc_gap_device_name_set(
        BLE_OFFLINE_DEVICE_NAME);

    if (rc != 0)
    {
        goto failed;
    }

    rc = ble_gatts_count_cfg(
        services);

    if (rc != 0)
    {
        goto failed;
    }

    rc = ble_gatts_add_svcs(
        services);

    if (rc != 0)
    {
        goto failed;
    }

    ble_store_config_init();

    ble_npl_callout_init(
        &s_state_callout,
        nimble_port_get_dflt_eventq(),
        state_notification_tick,
        NULL);

    s_started = true;

    nimble_port_freertos_init(
        host_task);

    ESP_LOGI(
        TAG,
        "BLE Offline Control initialized");

    return ESP_OK;

failed:

    ESP_LOGE(
        TAG,
        "GATT initialization failed: %d",
        rc);

    nimble_port_deinit();

    return ESP_FAIL;
}
