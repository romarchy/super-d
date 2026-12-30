OUT ?= build
SYSTEM_PROTOCOLS := $(shell pkg-config --variable=pkgdatadir wayland-protocols)
PACKAGES := wayland-client wayland-egl libavcodec libavutil libavfilter libswscale libva libva-drm libdrm gbm egl glesv2
CFLAGS ?= -O2
CFLAGS += -std=gnu11 -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers -pthread -I$(OUT) -Isrc -Ivendor/nanors $(shell pkg-config --cflags $(PACKAGES))
LDLIBS := $(shell pkg-config --libs $(PACKAGES)) -ldl -lm -pthread

PROTOCOLS := \
	$(SYSTEM_PROTOCOLS)/stable/xdg-shell/xdg-shell.xml \
	$(SYSTEM_PROTOCOLS)/stable/viewporter/viewporter.xml \
	$(SYSTEM_PROTOCOLS)/stable/linux-dmabuf/linux-dmabuf-v1.xml \
	$(SYSTEM_PROTOCOLS)/stable/tablet/tablet-v2.xml \
	$(SYSTEM_PROTOCOLS)/staging/cursor-shape/cursor-shape-v1.xml \
	$(SYSTEM_PROTOCOLS)/staging/ext-foreign-toplevel-list/ext-foreign-toplevel-list-v1.xml \
	$(SYSTEM_PROTOCOLS)/staging/ext-image-capture-source/ext-image-capture-source-v1.xml \
	$(SYSTEM_PROTOCOLS)/staging/ext-image-copy-capture/ext-image-copy-capture-v1.xml \
	protocols/wlr-foreign-toplevel-management-unstable-v1.xml \
	protocols/hyprland-toplevel-mapping-v1.xml \
	protocols/wlr-virtual-pointer-unstable-v1.xml \
	protocols/virtual-keyboard-unstable-v1.xml

NAMES := $(basename $(notdir $(PROTOCOLS)))
HEADERS := $(NAMES:%=$(OUT)/%-client.h)
GLUE := $(NAMES:%=$(OUT)/%-protocol.o)
SOURCES := $(wildcard src/*.c)
OBJECTS := $(SOURCES:src/%.c=$(OUT)/%.o) $(OUT)/rs.o $(OUT)/oblas_common.o $(OUT)/oblas_lite.o $(GLUE)

vpath %.xml $(sort $(dir $(PROTOCOLS)))

$(OUT)/sd-stream: $(OBJECTS)
	$(CC) $(CFLAGS) -o $@ $^ $(LDLIBS)

$(OUT)/%-client.h: %.xml | $(OUT)
	wayland-scanner client-header $< $@

$(OUT)/%-protocol.c: %.xml | $(OUT)
	wayland-scanner private-code $< $@

$(OUT)/%-protocol.o: $(OUT)/%-protocol.c
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/%.o: src/%.c $(HEADERS) src/sd.h | $(OUT)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/%.o: vendor/nanors/%.c | $(OUT)
	$(CC) $(CFLAGS) -O3 -w -c -o $@ $<

$(OUT):
	mkdir -p $@

clean:
	rm -rf $(OUT)

.PHONY: clean
