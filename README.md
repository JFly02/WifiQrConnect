# WLAN QR Connect

Scan Wi-Fi QR codes, confirm the network name, and connect through
NetworkManager. The app can also create a QR code for the currently connected
Wi-Fi network.

The interface is currently available in German. Android's interoperable
`WIFI:` QR format is supported, including escaped punctuation, open networks,
hidden networks, WPA and WEP.

## Requirements for a native installation

- Python 3
- GTK 4 and PyGObject
- NetworkManager
- zbar (`zbarcam`)
- libqrencode 4

On Fedora:

```sh
sudo dnf install python3-gobject gtk4 NetworkManager zbar qrencode-libs
```

Run from the source tree with:

```sh
python3 wifi_qr_connect.py
```

## Privacy and security

Scanning and QR generation happen locally. No network credentials are sent to
the internet. A shared Wi-Fi QR code contains the network password in plain
text by design; only show it to people who should receive access.

## License

GPL-3.0-or-later. See `LICENSE`.
