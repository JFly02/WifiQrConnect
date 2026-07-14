import time
import uuid

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib


NM = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
PROPERTIES = "org.freedesktop.DBus.Properties"


class NetworkManagerError(RuntimeError):
    pass


class NetworkManager:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    def call(self, path, interface, method, parameters=None, reply_type=None, timeout=30_000):
        try:
            return self.bus.call_sync(
                NM,
                path,
                interface,
                method,
                parameters,
                reply_type,
                Gio.DBusCallFlags.NONE,
                timeout,
                None,
            )
        except GLib.Error as exc:
            message = exc.message.rsplit(": ", 1)[-1]
            raise NetworkManagerError(message) from exc

    def property(self, path, interface, name):
        reply = self.call(
            path,
            PROPERTIES,
            "Get",
            GLib.Variant("(ss)", (interface, name)),
            GLib.VariantType("(v)"),
        )
        return reply.get_child_value(0).get_variant().unpack()

    def wifi_device(self):
        reply = self.call(
            NM_PATH,
            NM,
            "GetDevices",
            None,
            GLib.VariantType("(ao)"),
        )
        for path in reply.unpack()[0]:
            if self.property(path, f"{NM}.Device", "DeviceType") == 2:
                return path
        raise NetworkManagerError("Kein WLAN-Adapter wurde gefunden.")

    def request_scan(self, device):
        try:
            self.call(
                device,
                f"{NM}.Device.Wireless",
                "RequestScan",
                GLib.Variant("(a{sv})", ({},)),
                None,
            )
        except NetworkManagerError as exc:
            # A scan already in progress is harmless; the access-point list is
            # still refreshed by NetworkManager.
            if "Scanning not allowed" not in str(exc) and "already" not in str(exc).lower():
                raise

    def access_point(self, device, ssid):
        reply = self.call(
            device,
            f"{NM}.Device.Wireless",
            "GetAllAccessPoints",
            None,
            GLib.VariantType("(ao)"),
        )
        wanted = ssid.encode("utf-8")
        for path in reply.unpack()[0]:
            value = bytes(self.property(path, f"{NM}.AccessPoint", "Ssid"))
            if value == wanted:
                return path
        return None

    def connect(self, wifi):
        device = self.wifi_device()
        access_point = self.access_point(device, wifi["ssid"])
        if not access_point and not wifi["hidden"]:
            self.request_scan(device)
            for _ in range(8):
                time.sleep(1)
                access_point = self.access_point(device, wifi["ssid"])
                if access_point:
                    break
        if not access_point and not wifi["hidden"]:
            raise NetworkManagerError(f"Das WLAN „{wifi['ssid']}“ ist momentan nicht sichtbar.")

        ssid_bytes = list(wifi["ssid"].encode("utf-8"))
        settings = {
            "connection": {
                "id": GLib.Variant("s", wifi["ssid"]),
                "type": GLib.Variant("s", "802-11-wireless"),
                "uuid": GLib.Variant("s", str(uuid.uuid4())),
                "autoconnect": GLib.Variant("b", True),
            },
            "802-11-wireless": {
                "ssid": GLib.Variant("ay", ssid_bytes),
                "mode": GLib.Variant("s", "infrastructure"),
                "hidden": GLib.Variant("b", wifi["hidden"]),
            },
            "ipv4": {"method": GLib.Variant("s", "auto")},
            "ipv6": {"method": GLib.Variant("s", "auto")},
        }
        if wifi["type"] == "WEP":
            settings["802-11-wireless-security"] = {
                "key-mgmt": GLib.Variant("s", "none"),
                "wep-key0": GLib.Variant("s", wifi["password"]),
                "wep-tx-keyidx": GLib.Variant("u", 0),
            }
        elif wifi["type"] not in ("", "NOPASS"):
            settings["802-11-wireless-security"] = {
                "key-mgmt": GLib.Variant("s", "wpa-psk"),
                "psk": GLib.Variant("s", wifi["password"]),
            }

        self.call(
            NM_PATH,
            NM,
            "AddAndActivateConnection",
            GLib.Variant(
                "(a{sa{sv}}oo)",
                (settings, device, access_point or "/"),
            ),
            GLib.VariantType("(oo)"),
            timeout=60_000,
        )

    def current_wifi(self):
        active_path = self.property(NM_PATH, NM, "PrimaryConnection")
        if active_path == "/":
            raise NetworkManagerError("Der Computer ist momentan mit keinem WLAN verbunden.")
        connection_path = self.property(active_path, f"{NM}.Connection.Active", "Connection")
        connection_type = self.property(active_path, f"{NM}.Connection.Active", "Type")
        if connection_type != "802-11-wireless":
            raise NetworkManagerError("Die aktive Verbindung ist kein WLAN.")

        interface = f"{NM}.Settings.Connection"
        settings_reply = self.call(
            connection_path,
            interface,
            "GetSettings",
            None,
            GLib.VariantType("(a{sa{sv}})"),
        )
        settings = settings_reply.unpack()[0]
        ssid = bytes(settings["802-11-wireless"]["ssid"]).decode("utf-8")
        security = settings.get("802-11-wireless-security", {})
        key_mgmt = security.get("key-mgmt", "")

        password = ""
        if key_mgmt:
            secrets_reply = self.call(
                connection_path,
                interface,
                "GetSecrets",
                GLib.Variant("(s)", ("802-11-wireless-security",)),
                GLib.VariantType("(a{sa{sv}})"),
            )
            secrets = secrets_reply.unpack()[0].get("802-11-wireless-security", {})
            password = secrets.get("psk", secrets.get("wep-key0", ""))
        security_type = "nopass" if not key_mgmt else ("WEP" if "wep" in key_mgmt else "WPA")
        return {"ssid": ssid, "password": password, "type": security_type}
