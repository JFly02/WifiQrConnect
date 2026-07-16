#!/usr/bin/python3
import threading
import ctypes
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst, Gtk

from network_manager import NetworkManager


class QRcode(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_int),
        ("width", ctypes.c_int),
        ("data", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def make_qr_matrix(text):
    library = ctypes.CDLL("libqrencode.so.4")
    library.QRcode_encodeString8bit.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
    library.QRcode_encodeString8bit.restype = ctypes.POINTER(QRcode)
    library.QRcode_free.argtypes = [ctypes.POINTER(QRcode)]
    code = library.QRcode_encodeString8bit(text.encode("utf-8"), 0, 2)
    if not code:
        raise RuntimeError("Der QR-Code konnte nicht erzeugt werden.")
    try:
        width = code.contents.width
        return [[bool(code.contents.data[y * width + x] & 1) for x in range(width)] for y in range(width)]
    finally:
        library.QRcode_free(code)


def wifi_escape(value):
    return "".join("\\" + char if char in "\\;,:" else char for char in value)


def parse_wifi_qr(payload):
    if not payload.startswith("WIFI:"):
        raise ValueError("Der QR-Code enthält keine WLAN-Zugangsdaten.")

    fields = {}
    key = []
    value = []
    reading_value = False
    escaped = False

    for char in payload[5:]:
        target = value if reading_value else key
        if escaped:
            target.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":" and not reading_value:
            reading_value = True
        elif char == ";" and reading_value:
            fields["".join(key)] = "".join(value)
            key, value, reading_value = [], [], False
        else:
            target.append(char)

    if reading_value:
        fields["".join(key)] = "".join(value)

    ssid = fields.get("S", "")
    if not ssid:
        raise ValueError("Im WLAN-QR-Code fehlt der Netzwerkname (SSID).")
    return {
        "ssid": ssid,
        "password": fields.get("P", ""),
        "type": fields.get("T", "WPA").upper(),
        "hidden": fields.get("H", "false").lower() == "true",
    }


class WifiQrApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="io.github.jfly02.wifiqrconnect")
        Gst.init(None)
        self.window = None
        self.scan_button = None
        self.status = None
        self.camera_window = None
        self.camera_pipeline = None
        self.scan_timeout_id = None

    def do_activate(self):
        if self.window:
            self.window.present()
            return

        self.window = Gtk.ApplicationWindow(application=self)
        self.window.set_title("WLAN per QR-Code")
        self.window.set_default_size(440, 260)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.set_margin_top(32)
        box.set_margin_bottom(32)
        box.set_margin_start(32)
        box.set_margin_end(32)

        icon = Gtk.Image.new_from_icon_name("io.github.jfly02.wifiqrconnect")
        icon.set_pixel_size(72)
        title = Gtk.Label()
        title.set_markup("<span size='x-large' weight='bold'>WLAN-QR-Code scannen</span>")
        title.set_wrap(True)

        self.status = Gtk.Label(label="Nach dem Scan fragst du zuerst, bevor die Verbindung hergestellt wird.")
        self.status.set_wrap(True)
        self.status.set_justify(Gtk.Justification.CENTER)

        self.scan_button = Gtk.Button(label="Kamera öffnen und scannen")
        self.scan_button.add_css_class("suggested-action")
        self.scan_button.set_halign(Gtk.Align.CENTER)
        self.scan_button.connect("clicked", self.start_scan)

        share_button = Gtk.Button(label="Aktuelles WLAN teilen")
        share_button.set_halign(Gtk.Align.CENTER)
        share_button.connect("clicked", self.start_share)

        for child in (icon, title, self.status, self.scan_button, share_button):
            box.append(child)
        self.window.set_child(box)
        self.window.present()
        if os.environ.get("WIFI_QR_CONNECT_SHOWCASE") == "1":
            self.status.set_text("Lokale Demo mit fiktiven WLAN-Zugangsdaten")
            GLib.timeout_add_seconds(3, self.show_showcase_qr)

    def show_showcase_qr(self):
        ssid = "Beispiel-WLAN"
        payload = f"WIFI:T:WPA;S:{ssid};P:Nur-ein-Demo-Passwort;;"
        self.show_share_window(ssid, make_qr_matrix(payload))
        return False

    def start_scan(self, _button):
        self.scan_button.set_sensitive(False)
        self.status.set_text("Kamera läuft – QR-Code vor die Kamera halten …")
        try:
            self.camera_pipeline = Gst.parse_launch(
                # Prefer the camera's compressed HD stream. This avoids the
                # horizontal tearing some UVC cameras show with high-bandwidth
                # uncompressed YUYV frames while keeping QR details sharp.
                "v4l2src io-mode=mmap ! "
                "image/jpeg,width=1280,height=720,framerate=30/1 ! "
                "jpegdec ! videoconvert ! tee name=video "
                "video. ! queue leaky=downstream max-size-buffers=2 "
                "! gtk4paintablesink name=preview "
                "video. ! queue leaky=downstream max-size-buffers=1 "
                "! videorate drop-only=true ! video/x-raw,framerate=10/1 "
                "! videoscale ! videoconvert "
                "! video/x-raw,format=I420,width=640,height=360 "
                "! zbar name=decoder ! fakesink sync=false"
            )
            sink = self.camera_pipeline.get_by_name("preview")
            picture = Gtk.Picture.new_for_paintable(sink.get_property("paintable"))
            picture.set_content_fit(Gtk.ContentFit.CONTAIN)

            self.camera_window = Gtk.Window(title="WLAN-QR-Code scannen")
            self.camera_window.set_transient_for(self.window)
            self.camera_window.set_modal(True)
            self.camera_window.set_default_size(640, 480)
            self.camera_window.set_child(picture)
            self.camera_window.connect("close-request", self.cancel_scan)

            bus = self.camera_pipeline.get_bus()
            bus.add_signal_watch()
            bus.connect("message", self.camera_message)
            if self.camera_pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
                raise RuntimeError("Die Kamera konnte nicht gestartet werden.")
            self.camera_window.present()
            self.scan_timeout_id = GLib.timeout_add_seconds(120, self.scan_timed_out)
        except Exception as exc:
            self.stop_camera()
            self.show_error(str(exc))

    def camera_message(self, _bus, message):
        if message.type == Gst.MessageType.ELEMENT:
            structure = message.get_structure()
            if structure and structure.get_name() == "barcode":
                payload = structure.get_string("symbol")
                self.stop_camera()
                try:
                    self.ask_to_connect(parse_wifi_qr(payload))
                except Exception as exc:
                    self.show_error(str(exc))
        elif message.type == Gst.MessageType.ERROR:
            error, debug = message.parse_error()
            self.stop_camera()
            self.show_error(error.message if error else (debug or "Kamerafehler"))

    def stop_camera(self):
        if self.scan_timeout_id:
            GLib.source_remove(self.scan_timeout_id)
            self.scan_timeout_id = None
        if self.camera_pipeline:
            bus = self.camera_pipeline.get_bus()
            bus.remove_signal_watch()
            self.camera_pipeline.set_state(Gst.State.NULL)
            self.camera_pipeline = None
        if self.camera_window:
            window, self.camera_window = self.camera_window, None
            window.destroy()

    def cancel_scan(self, _window):
        self.stop_camera()
        self.status.set_text("Scan abgebrochen.")
        self.scan_button.set_sensitive(True)
        return False

    def scan_timed_out(self):
        self.scan_timeout_id = None
        self.stop_camera()
        self.show_error("Der Scan wurde nach zwei Minuten beendet.")
        return False

    def start_share(self, _button):
        self.status.set_text("Aktuelles WLAN wird gelesen …")
        threading.Thread(target=self.share_worker, daemon=True).start()

    def share_worker(self):
        try:
            wifi = NetworkManager().current_wifi()
            payload = (
                f"WIFI:T:{wifi['type']};S:{wifi_escape(wifi['ssid'])};"
                f"P:{wifi_escape(wifi['password'])};;"
            )
            matrix = make_qr_matrix(payload)
            GLib.idle_add(self.show_share_window, wifi["ssid"], matrix)
        except Exception as exc:
            GLib.idle_add(self.show_error, str(exc))

    def show_share_window(self, ssid, matrix):
        window = Gtk.Window(title=f"WLAN „{ssid}“ teilen")
        window.set_transient_for(self.window)
        window.set_modal(True)
        window.set_default_size(430, 500)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        box.set_margin_start(20)
        box.set_margin_end(20)

        title = Gtk.Label()
        title.set_markup(f"<span size='large' weight='bold'>Mit „{GLib.markup_escape_text(ssid)}“ verbinden</span>")
        hint = Gtk.Label(label="Diesen QR-Code mit einem Smartphone scannen.\nEr enthält das WLAN-Passwort.")
        hint.set_justify(Gtk.Justification.CENTER)

        drawing = Gtk.DrawingArea()
        drawing.set_content_width(360)
        drawing.set_content_height(360)

        def draw_qr(_area, context, width, height):
            modules = len(matrix)
            border = 4
            scale = min(width, height) / (modules + 2 * border)
            context.set_source_rgb(1, 1, 1)
            context.paint()
            context.set_source_rgb(0, 0, 0)
            for y, row in enumerate(matrix):
                for x, dark in enumerate(row):
                    if dark:
                        context.rectangle((x + border) * scale, (y + border) * scale, scale + 0.2, scale + 0.2)
            context.fill()

        drawing.set_draw_func(draw_qr)
        close = Gtk.Button(label="Schließen")
        close.set_halign(Gtk.Align.CENTER)
        close.connect("clicked", lambda _button: window.close())
        for child in (title, drawing, hint, close):
            box.append(child)
        window.set_child(box)
        window.present()
        self.status.set_text(f"QR-Code für „{ssid}“ wird angezeigt.")
        return False

    def ask_to_connect(self, wifi):
        security = "offen" if wifi["type"] in ("", "NOPASS") else wifi["type"]
        dialog = Gtk.AlertDialog()
        dialog.set_message(f"Mit „{wifi['ssid']}“ verbinden?")
        dialog.set_detail(f"Sicherheit: {security}\nDie Verbindung wird erst nach deiner Bestätigung hergestellt.")
        dialog.set_buttons(["Abbrechen", "Verbinden"])
        dialog.set_default_button(1)
        dialog.set_cancel_button(0)
        dialog.choose(self.window, None, self.confirm_finished, wifi)
        return False

    def confirm_finished(self, dialog, result, wifi):
        try:
            choice = dialog.choose_finish(result)
        except GLib.Error:
            choice = 0
        if choice != 1:
            self.status.set_text("Verbindung abgebrochen.")
            self.scan_button.set_sensitive(True)
            return
        self.status.set_text(f"Verbinde mit „{wifi['ssid']}“ …")
        threading.Thread(target=self.connect_worker, args=(wifi,), daemon=True).start()

    def connect_worker(self, wifi):
        try:
            NetworkManager().connect(wifi)
            GLib.idle_add(self.connected, wifi["ssid"])
        except Exception as exc:
            GLib.idle_add(self.show_error, str(exc))

    def connected(self, ssid):
        self.status.set_text(f"Verbunden mit „{ssid}“.")
        self.scan_button.set_sensitive(True)
        return False

    def show_error(self, detail):
        self.status.set_text("Scan oder Verbindung fehlgeschlagen.")
        self.scan_button.set_sensitive(True)
        dialog = Gtk.AlertDialog()
        dialog.set_message("Das hat nicht funktioniert")
        dialog.set_detail(detail)
        dialog.set_buttons(["OK"])
        dialog.show(self.window)
        return False


if __name__ == "__main__":
    raise SystemExit(WifiQrApp().run())
