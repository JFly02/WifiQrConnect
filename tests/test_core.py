import importlib.util
import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("wifi_qr_connect", ROOT / "wifi_qr_connect.py")
APP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(APP)


class WifiPayloadTests(unittest.TestCase):
    def test_android_wifi_payload(self):
        parsed = APP.parse_wifi_qr(r"WIFI:T:WPA;S:Mein\;WLAN;P:p\;a\:ss\\wort;H:true;;")
        self.assertEqual(parsed["ssid"], "Mein;WLAN")
        self.assertEqual(parsed["password"], "p;a:ss\\wort")
        self.assertTrue(parsed["hidden"])

    def test_rejects_non_wifi_code(self):
        with self.assertRaisesRegex(ValueError, "keine WLAN"):
            APP.parse_wifi_qr("https://example.com")

    def test_requires_ssid(self):
        with self.assertRaisesRegex(ValueError, "Netzwerkname"):
            APP.parse_wifi_qr("WIFI:T:WPA;P:secret;;")

    def test_escapes_reserved_characters(self):
        self.assertEqual(APP.wifi_escape(r"a;b:c,d\e"), r"a\;b\:c\,d\\e")

    def test_qr_matrix_is_square(self):
        matrix = APP.make_qr_matrix("WIFI:T:nopass;S:Test;;")
        self.assertGreaterEqual(len(matrix), 21)
        self.assertTrue(all(len(row) == len(matrix) for row in matrix))


if __name__ == "__main__":
    unittest.main()
