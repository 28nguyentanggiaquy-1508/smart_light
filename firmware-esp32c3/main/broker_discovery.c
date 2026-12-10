
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "esp_log.h"
#include "esp_netif.h"
#include "mdns.h"

#include "broker_discovery.h"
#include <stdio.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>

#include "lwip/sockets.h"
#include "lwip/inet.h"

static const char *TAG = "BROKER_DISCOVERY";
typedef struct
{
    uint32_t ip;
    uint16_t port;

} broker_candidate_t;
/* Check an mDNS TXT property */
static bool txt_matches(
    const mdns_result_t *result,
    const char *key,
    const char *expected)
{
    if (result->txt == NULL ||
        result->txt_value_len == NULL)
    {
        return false;
    }

    size_t expected_len = strlen(expected);

    for (size_t i = 0; i < result->txt_count; i++)
    {
        const mdns_txt_item_t *item =
            &result->txt[i];

        if (item->key == NULL ||
            item->value == NULL)
        {
            continue;
        }

        if (strcmp(item->key, key) == 0 &&
            result->txt_value_len[i] == expected_len &&
            memcmp(
                item->value,
                expected,
                expected_len) == 0)
        {
            return true;
        }
    }

    return false;
}

/* Check if the service matches Exercise202 */
static bool is_expected_broker(
    const mdns_result_t *result)
{
    if (result->instance_name == NULL)
    {
        return false;
    }

    if (strcmp(
            result->instance_name,
            BROKER_INSTANCE_NAME) != 0)
    {
        return false;
    }

    if (result->port == 0)
    {
        return false;
    }

    return txt_matches(
               result,
               "project",
               BROKER_PROJECT_ID) &&
           txt_matches(
               result,
               "broker_id",
               BROKER_ID) &&
           txt_matches(
               result,
               "protocol",
               "mqtt") &&
           txt_matches(
               result,
               "auth",
               "required");
}

/* Check whether an IPv4 belongs to the current subnet */
static bool is_same_subnet(
    uint32_t ip,
    const esp_netif_ip_info_t *local)
{
    if (ip == 0 ||
        ip == UINT32_MAX ||
        ip == local->ip.addr ||
        local->netmask.addr == 0)
    {
        return false;
    }

    uint32_t network =
        local->ip.addr & local->netmask.addr;

    uint32_t broadcast =
        network | ~local->netmask.addr;

    if (ip == network || ip == broadcast)
    {
        return false;
    }

    return (ip & local->netmask.addr) == network;
}

static bool tcp_probe(
    uint32_t ip,
    uint16_t port)
{
    int sock = socket(
        AF_INET,
        SOCK_STREAM,
        IPPROTO_TCP);

    if (sock < 0)
    {
        return false;
    }

    int flags = fcntl(sock, F_GETFL, 0);

    if (flags < 0 ||
        fcntl(
            sock,
            F_SETFL,
            flags | O_NONBLOCK) < 0)
    {
        close(sock);
        return false;
    }

    struct sockaddr_in address = {
        .sin_family = AF_INET,
        .sin_port = htons(port),
        .sin_addr.s_addr = ip};

    int result = connect(
        sock,
        (struct sockaddr *)&address,
        sizeof(address));

    if (result == 0)
    {
        close(sock);
        return true;
    }

    if (errno != EINPROGRESS &&
        errno != EWOULDBLOCK)
    {
        close(sock);
        return false;
    }

    fd_set write_fds;
    fd_set error_fds;

    FD_ZERO(&write_fds);
    FD_ZERO(&error_fds);

    FD_SET(sock, &write_fds);
    FD_SET(sock, &error_fds);

    struct timeval timeout = {
        .tv_sec =
            BROKER_TCP_TIMEOUT_MS / 1000,

        .tv_usec =
            (BROKER_TCP_TIMEOUT_MS % 1000) * 1000};

    result = select(
        sock + 1,
        NULL,
        &write_fds,
        &error_fds,
        &timeout);

    bool connected = false;

    if (result > 0)
    {
        int socket_error = 0;

        socklen_t error_length =
            sizeof(socket_error);

        if (getsockopt(
                sock,
                SOL_SOCKET,
                SO_ERROR,
                &socket_error,
                &error_length) == 0)
        {
            connected =
                socket_error == 0 &&
                FD_ISSET(sock, &write_fds);
        }
    }

    close(sock);

    return connected;
}

esp_err_t broker_discovery_find(
    char *uri,
    size_t uri_size)
{
    if (uri == NULL || uri_size == 0)
    {
        return ESP_ERR_INVALID_ARG;
    }

    uri[0] = '\0';
    ESP_LOGI(
        TAG,
        "======================================");

    ESP_LOGI(
        TAG,
        "Exercise202 MQTT Broker Discovery");

    esp_netif_t *sta =
        esp_netif_get_handle_from_ifkey(
            "WIFI_STA_DEF");

    if (sta == NULL)
    {
        ESP_LOGE(
            TAG,
            "Wi-Fi interface not found");

        return ESP_ERR_INVALID_STATE;
    }

    esp_netif_ip_info_t local_ip = {0};

    esp_err_t err = esp_netif_get_ip_info(
        sta,
        &local_ip);

    if (err != ESP_OK)
    {
        return err;
    }

    if (local_ip.ip.addr == 0)
    {
        return ESP_ERR_INVALID_STATE;
    }

    ESP_LOGI(
        TAG,
        "Local IP: " IPSTR,
        IP2STR(&local_ip.ip));

    ESP_LOGI(
        TAG,
        "Netmask: " IPSTR,
        IP2STR(&local_ip.netmask));

    err = mdns_init();

    if (err != ESP_OK)
    {
        ESP_LOGE(
            TAG,
            "mDNS init failed: %s",
            esp_err_to_name(err));

        return err;
    }

    ESP_LOGI(TAG, "mDNS initialized");

    mdns_result_t *results = NULL;

    ESP_LOGI(
        TAG,
        "Searching for _mqtt._tcp.local...");

    err = mdns_query_ptr(
        BROKER_SERVICE_TYPE,
        BROKER_SERVICE_PROTO,
        BROKER_QUERY_TIMEOUT_MS,
        BROKER_MAX_RESULTS,
        &results);

    if (err != ESP_OK)
    {
        ESP_LOGW(
            TAG,
            "Discovery failed: %s",
            esp_err_to_name(err));

        if (results != NULL)
        {
            mdns_query_results_free(results);
        }

        mdns_free();

        return err;
    }

    broker_candidate_t candidates[BROKER_MAX_CANDIDATES] = {0};

    size_t candidate_count = 0;

    bool overflow = false;

    for (
        mdns_result_t *result = results;
        result != NULL;
        result = result->next)
    {
        if (!is_expected_broker(result))
        {
            ESP_LOGW(
                TAG,
                "Ignoring unrelated MQTT service");

            continue;
        }

        for (
            mdns_ip_addr_t *addr = result->addr;
            addr != NULL;
            addr = addr->next)
        {
            if (addr->addr.type !=
                ESP_IPADDR_TYPE_V4)
            {
                continue;
            }

            esp_ip4_addr_t *ip =
                &addr->addr.u_addr.ip4;

            if (!is_same_subnet(
                    ip->addr,
                    &local_ip))
            {
                ESP_LOGW(
                    TAG,
                    "Ignoring address outside subnet: " IPSTR,
                    IP2STR(ip));

                continue;
            }

            bool duplicate = false;

            for (
                size_t i = 0;
                i < candidate_count;
                i++)
            {
                if (
                    candidates[i].ip == ip->addr &&
                    candidates[i].port == result->port)
                {
                    duplicate = true;
                    break;
                }
            }

            if (duplicate)
            {
                ESP_LOGI(
                    TAG,
                    "Duplicate candidate ignored");

                continue;
            }

            if (
                candidate_count >=
                BROKER_MAX_CANDIDATES)
            {
                overflow = true;
                break;
            }

            candidates[candidate_count].ip =
                ip->addr;

            candidates[candidate_count].port =
                result->port;

            candidate_count++;

            ESP_LOGI(
                TAG,
                "Candidate: mqtt://" IPSTR ":%u",
                IP2STR(ip),
                (unsigned int)result->port);
        }

        if (overflow)
        {
            break;
        }
    }

    if (results != NULL)
    {
        mdns_query_results_free(results);
    }

    mdns_free();

    if (overflow)
    {
        ESP_LOGW(
            TAG,
            "Too many broker candidates");

        return ESP_ERR_INVALID_STATE;
    }

    ESP_LOGI(
        TAG,
        "Unique broker candidates: %u",
        (unsigned int)candidate_count);

    size_t reachable_count = 0;

    broker_candidate_t selected = {0};

    for (
        size_t i = 0;
        i < candidate_count;
        i++)
    {
        esp_ip4_addr_t ip = {
            .addr = candidates[i].ip};

        ESP_LOGI(
            TAG,
            "Checking TCP: " IPSTR ":%u",
            IP2STR(&ip),
            (unsigned int)candidates[i].port);

        if (tcp_probe(
                candidates[i].ip,
                candidates[i].port))
        {
            ESP_LOGI(
                TAG,
                "TCP probe successful");

            selected = candidates[i];

            reachable_count++;

            if (reachable_count > 1)
            {
                ESP_LOGW(
                    TAG,
                    "Multiple reachable brokers");

                return ESP_ERR_INVALID_STATE;
            }
        }
        else
        {
            ESP_LOGW(
                TAG,
                "TCP probe failed");
        }
    }

    if (reachable_count == 0)
    {
        ESP_LOGW(
            TAG,
            "No reachable broker found");

        return ESP_ERR_NOT_FOUND;
    }

    esp_ip4_addr_t selected_ip = {
        .addr = selected.ip};

    int written = snprintf(
        uri,
        uri_size,
        "mqtt://" IPSTR ":%u",
        IP2STR(&selected_ip),
        (unsigned int)selected.port);

    if (
        written < 0 ||
        (size_t)written >= uri_size)
    {
        uri[0] = '\0';

        return ESP_ERR_INVALID_SIZE;
    }

    ESP_LOGI(
        TAG,
        "Selected broker: %s",
        uri);

    return ESP_OK;
}
esp_err_t broker_discovery_test(void)
{
    char uri[BROKER_URI_SIZE] = {0};

    esp_err_t err = broker_discovery_find(
        uri,
        sizeof(uri));

    if (err == ESP_OK)
    {
        ESP_LOGI(
            TAG,
            "Discovery test successful: %s",
            uri);
    }

    return err;
}