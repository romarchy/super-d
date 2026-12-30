.PHONY: test check lint install uninstall live

# Informational: qmllint cannot resolve the shell's qs.* imports (see README).
lint:
	-/usr/lib/qt6/bin/qmllint -I "$$OMARCHY_PATH/shell" plugin/*.qml

NATIVE_TEST := $(or $(XDG_CACHE_HOME),$(HOME)/.cache)/super-d/test-native

test:
	node --test tests/*.test.cjs plugin/shortcut/*.test.cjs
	python3 -m unittest discover -s tests -p 'test_*.py'
	bash -n plugin/window-action.sh
	python3 -B tests/monitors.py
	$(MAKE) -s -C plugin/native OUT=$(NATIVE_TEST)
	cc -O2 -std=gnu11 -ffunction-sections -fdata-sections -Wl,--gc-sections -I$(NATIVE_TEST) -Iplugin/native/src $$(pkg-config --cflags libdrm libavcodec) -o $(NATIVE_TEST)/input-test tests/input_test.c $(NATIVE_TEST)/util.o $(NATIVE_TEST)/*-protocol.o -lwayland-client -lm
	$(NATIVE_TEST)/input-test
	cc -O2 -std=gnu11 -Wall -pthread -Iplugin/native/src -Iplugin/native/vendor/nanors -o $(NATIVE_TEST)/fec-test tests/fec_test.c \
		plugin/native/src/fec.c plugin/native/src/util.c plugin/native/vendor/nanors/rs.c \
		plugin/native/vendor/nanors/oblas_common.c plugin/native/vendor/nanors/oblas_lite.c -w
	$(NATIVE_TEST)/fec-test

check: test
	for file in plugin/*.qml plugin/shortcut/*.qml; do /usr/lib/qt6/bin/qmlformat -n "$$file" > /dev/null || exit; done
	omarchy plugin validate .

install: check
	python3 install.py

uninstall:
	python3 install.py --uninstall

live:
	python3 tests/live.py
