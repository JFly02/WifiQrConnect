PREFIX ?= /usr/local
DESTDIR ?=

install:
	install -Dm755 wifi_qr_connect.py "$(DESTDIR)$(PREFIX)/bin/wifi-qr-connect"
	install -Dm644 network_manager.py "$(DESTDIR)$(PREFIX)/bin/network_manager.py"
	install -Dm644 io.github.jfly02.wifiqrconnect.desktop "$(DESTDIR)$(PREFIX)/share/applications/io.github.jfly02.wifiqrconnect.desktop"
	install -Dm644 io.github.jfly02.wifiqrconnect.metainfo.xml "$(DESTDIR)$(PREFIX)/share/metainfo/io.github.jfly02.wifiqrconnect.metainfo.xml"
	install -Dm644 io.github.jfly02.wifiqrconnect.svg "$(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps/io.github.jfly02.wifiqrconnect.svg"

test:
	python3 -m unittest discover -s tests -v
	python3 -m py_compile wifi_qr_connect.py
