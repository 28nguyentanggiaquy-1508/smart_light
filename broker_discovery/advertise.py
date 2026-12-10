
import ipaddress
import socket
import subprocess
import time
from datetime import datetime

from zeroconf import IPVersion, ServiceInfo, Zeroconf


# ==========================================
# Exercise202 - MQTT Broker Advertisement
# ==========================================

INTERFACE_ALIAS = "Wi-Fi"

MQTT_PORT = 1884

SERVICE_TYPE = "_mqtt._tcp.local."
SERVICE_NAME = "Exercise202._mqtt._tcp.local."
SERVER_NAME = "exercise202-broker.local."

CHECK_INTERVAL = 10

SERVICE_PROPERTIES = {
    "project": "exercise202",
    "broker_id": "exercise202-main",
    "protocol": "mqtt",
    "auth": "required",
    "version": "2"
}


def log(message):
    now = datetime.now().strftime("%H:%M:%S")
    print(f"[{now}] {message}", flush=True)


def get_wifi_ipv4():
    """
    Read the current IPv4 of the Windows Wi-Fi interface.

    Only advertise on trusted Private network profiles.
    """

    command = f"""
    $profile = Get-NetConnectionProfile `
        -InterfaceAlias '{INTERFACE_ALIAS}' `
        -ErrorAction SilentlyContinue

    if ($profile.NetworkCategory -ne 'Private') {{
        exit 0
    }}

    Get-NetIPAddress `
        -InterfaceAlias '{INTERFACE_ALIAS}' `
        -AddressFamily IPv4 `
        -ErrorAction SilentlyContinue |
        Where-Object {{
            $_.AddressState -eq 'Preferred'
        }} |
        Select-Object -ExpandProperty IPAddress
    """

    try:
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                command
            ],
            capture_output=True,
            text=True,
            timeout=12,
            check=True
        )

        addresses = set()

        for line in result.stdout.splitlines():
            try:
                ip = ipaddress.IPv4Address(line.strip())

                if (
                    ip.is_private
                    and not ip.is_loopback
                    and not ip.is_link_local
                    and not ip.is_unspecified
                ):
                    addresses.add(str(ip))

            except ValueError:
                continue

        if len(addresses) != 1:
            return None

        return next(iter(addresses))

    except (
        subprocess.SubprocessError,
        OSError
    ) as error:
        log(f"Network detection error: {error}")
        return None


def broker_available(ip):
    """
    Check whether the published MQTT TCP port
    is reachable on the Wi-Fi address.
    """

    try:
        with socket.create_connection(
            (ip, MQTT_PORT),
            timeout=2
        ):
            return True

    except OSError:
        return False


def create_service(ip):

    return ServiceInfo(
        type_=SERVICE_TYPE,
        name=SERVICE_NAME,
        addresses=[socket.inet_aton(ip)],
        port=MQTT_PORT,
        properties=SERVICE_PROPERTIES,
        server=SERVER_NAME,
        host_ttl=30,
        other_ttl=30
    )


def start_advertisement(ip):

    zeroconf = Zeroconf(
        interfaces=[ip],
        ip_version=IPVersion.V4Only
    )

    service = create_service(ip)

    try:
        zeroconf.register_service(
            service,
            allow_name_change=False
        )

    except Exception:
        zeroconf.close()
        raise

    log("MQTT service advertised")
    log(f"Service: {SERVICE_NAME}")
    log(f"Hostname: {SERVER_NAME}")
    log(f"IPv4: {ip}")
    log(f"Port: {MQTT_PORT}")
    log(f"URI: mqtt://{ip}:{MQTT_PORT}")

    return zeroconf, service


def stop_advertisement(zeroconf, service):

    if zeroconf is None:
        return

    try:
        if service is not None:
            zeroconf.unregister_service(service)

    except Exception as error:
        log(f"Unregister warning: {error}")

    finally:
        zeroconf.close()

    log("MQTT advertisement stopped")


def main():

    zeroconf = None
    service = None
    current_ip = None
    last_status = None

    log("====================================")
    log("Exercise202 - MQTT Broker Discovery")
    log("====================================")
    log(f"Network interface: {INTERFACE_ALIAS}")
    log(f"MQTT port: {MQTT_PORT}")
    log("Monitoring network changes...")

    try:

        while True:

            detected_ip = get_wifi_ipv4()

            if detected_ip is None:
                status = "NO_PRIVATE_WIFI"

            elif not broker_available(detected_ip):
                status = "BROKER_UNAVAILABLE"

            else:
                status = "READY"

            if status != last_status:

                if status == "NO_PRIVATE_WIFI":
                    log(
                        "Waiting for a valid IPv4 "
                        "on Private Wi-Fi"
                    )

                elif status == "BROKER_UNAVAILABLE":
                    log(
                        "MQTT broker unavailable at "
                        f"{detected_ip}:{MQTT_PORT}"
                    )

                last_status = status

            if status != "READY":

                if zeroconf is not None:

                    stop_advertisement(
                        zeroconf,
                        service
                    )

                    zeroconf = None
                    service = None
                    current_ip = None

            elif detected_ip != current_ip:

                if zeroconf is not None:

                    log(
                        f"IP changed: "
                        f"{current_ip} -> {detected_ip}"
                    )

                    stop_advertisement(
                        zeroconf,
                        service
                    )

                    zeroconf = None
                    service = None
                    current_ip = None

                try:

                    zeroconf, service = (
                        start_advertisement(
                            detected_ip
                        )
                    )

                    current_ip = detected_ip

                except Exception as error:

                    log(f"Advertisement failed: {error}")

            time.sleep(CHECK_INTERVAL)

    except KeyboardInterrupt:

        log("Shutdown requested")

    finally:

        stop_advertisement(
            zeroconf,
            service
        )

        log("Broker discovery stopped")


if __name__ == "__main__":
    main()
