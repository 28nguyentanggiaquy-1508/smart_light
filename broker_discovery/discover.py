import time
from zeroconf import (
    IPVersion,
    ServiceBrowser,
    ServiceListener,
    Zeroconf
)

SERVICE_TYPE = "_mqtt._tcp.local."


class MQTTListener(ServiceListener):
    def show_service(self, zeroconf, service_type, name):
        info = zeroconf.get_service_info(
            service_type, name, timeout=3000
        )
        if info is None:
            return

        properties = {
            key.decode("utf-8", errors="replace"): (
                value.decode("utf-8", errors="replace")
                if value is not None
                else ""
            )
            for key, value in info.properties.items()
        }

        if properties.get("project") != "exercise202":
            return

        print("\n================================")
        print("Exercise202 MQTT Broker found")
        print("================================")
        print(f"Service: {name}")
        print(f"Hostname: {info.server}")
        print(f"Port: {info.port}")

        for ip in info.parsed_addresses(IPVersion.V4Only):
            print(f"IPv4: {ip}")
            print(f"URI: mqtt://{ip}:{info.port}")

        print(f"Properties: {properties}")
        print("================================", flush=True)

    def add_service(self, zeroconf, service_type, name):
        self.show_service(zeroconf, service_type, name)

    def update_service(self, zeroconf, service_type, name):
        print(f"Service updated: {name}")
        self.show_service(zeroconf, service_type, name)

    def remove_service(self, zeroconf, service_type, name):
        print(f"Service removed: {name}")


def main():
    print("Searching for Exercise202 MQTT Broker...")
    zeroconf = Zeroconf(ip_version=IPVersion.V4Only)
    listener = MQTTListener()
    browser = ServiceBrowser(zeroconf, SERVICE_TYPE, listener)

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nDiscovery stopped")
    finally:
        browser.cancel()
        zeroconf.close()


if __name__ == "__main__":
    main()
