#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <getopt.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <unistd.h>

#include <drm_fourcc.h>
#include <wayland-client.h>
#include <xf86drm.h>

#include "encode.h"
#include "ext-foreign-toplevel-list-v1-client.h"
#include "ext-image-capture-source-v1-client.h"
#include "ext-image-copy-capture-v1-client.h"
#include "hyprland-toplevel-mapping-v1-client.h"
#include "linux-dmabuf-v1-client.h"
#include "virtual-keyboard-unstable-v1-client.h"
#include "wlr-virtual-pointer-unstable-v1-client.h"
#include "sd.h"

#define MAX_FORMATS 16
#define MAX_MODIFIERS 64
#define MAX_KEYS 32
#define MAX_OUTPUTS 16
#define STATS_US 2000000

struct format_entry {
    uint32_t fourcc;
    int count;
    uint64_t modifiers[MAX_MODIFIERS];
};

struct output_entry {
    struct wl_output *output;
    char name[64];
};

struct handle_entry {
    struct ext_foreign_toplevel_handle_v1 *handle;
    uint64_t address;
    bool mapped;
};

struct sender {
    uint64_t address;
    const char *output_name;
    int fps;
    int bitrate;
    struct wl_display *display;
    struct wl_seat *seat;
    struct zwp_linux_dmabuf_v1 *dmabuf;
    struct ext_foreign_toplevel_list_v1 *list;
    struct hyprland_toplevel_mapping_manager_v1 *mapping;
    struct ext_foreign_toplevel_image_capture_source_manager_v1 *sources;
    struct ext_image_copy_capture_manager_v1 *captures;
    struct zwlr_virtual_pointer_manager_v1 *pointers;
    struct zwp_virtual_keyboard_manager_v1 *keyboards;
    struct output_entry outputs[MAX_OUTPUTS];
    int output_count;
    struct handle_entry *handles;
    int handle_count;
    struct ext_foreign_toplevel_handle_v1 *target;
    struct ext_image_copy_capture_session_v1 *session;
    uint32_t pending_width, pending_height;
    struct format_entry formats[MAX_FORMATS];
    int format_count;
    bool has_device;
    dev_t device;
    bool reconfigure;
    bool collecting;
    uint32_t width, height, fourcc;
    struct encoder *encoder;
    struct capture_buffer buffers[CAPTURE_BUFFERS];
    bool configured;
    struct ext_image_copy_capture_frame_v1 *frame;
    int frame_index;
    bool frame_damaged;
    uint64_t frame_time;
    uint64_t encode_stamp;
    int frame_state;
    unsigned consecutive_failures;
    uint64_t retry_at;
    int next_index;
    bool force_idr;
    int control;
    int video;
    struct packetizer *packets;
    uint32_t frame_number;
    struct zwlr_virtual_pointer_v1 *pointer;
    struct zwp_virtual_keyboard_v1 *keyboard;
    uint64_t keymap_hash;
    uint32_t keys[MAX_KEYS];
    int key_count;
    bool focused;
    uint32_t check;
    uint64_t deadline;
    struct {
        char kind;
        uint8_t data[20];
    } pending[128];
    unsigned queued, checking;
    bool merge_motion;
    uint32_t buttons[MAX_KEYS];
    int button_count;
    bool running;
    const char *ended;
    uint64_t frames, unchanged, idrs, encode_us, failures;
};

static volatile sig_atomic_t stop_requested;

static void on_signal(int signal)
{
    if (stop_requested)
        _exit(0);
    stop_requested = 1;
}

static void stop(struct sender *s, const char *reason)
{
    if (s->running && !s->ended)
        s->ended = reason;
    s->running = false;
}

static void output_name(void *data, struct wl_output *output, const char *name)
{
    struct sender *s = data;
    for (int i = 0; i < s->output_count; i++)
        if (s->outputs[i].output == output)
            snprintf(s->outputs[i].name, sizeof s->outputs[i].name, "%s", name);
}

static void output_geometry(void *d, struct wl_output *o, int32_t x, int32_t y, int32_t pw, int32_t ph, int32_t sp,
                            const char *make, const char *model, int32_t transform) {}
static void output_mode(void *d, struct wl_output *o, uint32_t flags, int32_t w, int32_t h, int32_t refresh) {}
static void output_done(void *d, struct wl_output *o) {}
static void output_scale(void *d, struct wl_output *o, int32_t factor) {}
static void output_description(void *d, struct wl_output *o, const char *description) {}

static const struct wl_output_listener output_listener = {
    output_geometry, output_mode, output_done, output_scale, output_name, output_description,
};

static void registry_global(void *data, struct wl_registry *registry, uint32_t name, const char *interface, uint32_t version)
{
    struct sender *s = data;
    if (!strcmp(interface, wl_seat_interface.name) && !s->seat)
        s->seat = wl_registry_bind(registry, name, &wl_seat_interface, 1);
    else if (!strcmp(interface, wl_output_interface.name) && version >= 4 && s->output_count < MAX_OUTPUTS) {
        struct output_entry *entry = &s->outputs[s->output_count++];
        entry->output = wl_registry_bind(registry, name, &wl_output_interface, 4);
        wl_output_add_listener(entry->output, &output_listener, s);
    } else if (!strcmp(interface, zwp_linux_dmabuf_v1_interface.name) && version >= 3)
        s->dmabuf = wl_registry_bind(registry, name, &zwp_linux_dmabuf_v1_interface, 3);
    else if (!strcmp(interface, ext_foreign_toplevel_list_v1_interface.name))
        s->list = wl_registry_bind(registry, name, &ext_foreign_toplevel_list_v1_interface, 1);
    else if (!strcmp(interface, hyprland_toplevel_mapping_manager_v1_interface.name))
        s->mapping = wl_registry_bind(registry, name, &hyprland_toplevel_mapping_manager_v1_interface, 1);
    else if (!strcmp(interface, ext_foreign_toplevel_image_capture_source_manager_v1_interface.name))
        s->sources = wl_registry_bind(registry, name, &ext_foreign_toplevel_image_capture_source_manager_v1_interface, 1);
    else if (!strcmp(interface, ext_image_copy_capture_manager_v1_interface.name))
        s->captures = wl_registry_bind(registry, name, &ext_image_copy_capture_manager_v1_interface, 1);
    else if (!strcmp(interface, zwlr_virtual_pointer_manager_v1_interface.name) && version >= 2)
        s->pointers = wl_registry_bind(registry, name, &zwlr_virtual_pointer_manager_v1_interface, 2);
    else if (!strcmp(interface, zwp_virtual_keyboard_manager_v1_interface.name))
        s->keyboards = wl_registry_bind(registry, name, &zwp_virtual_keyboard_manager_v1_interface, 1);
}

static void registry_remove(void *data, struct wl_registry *registry, uint32_t name) {}

static const struct wl_registry_listener registry_listener = {registry_global, registry_remove};

static void handle_closed(void *data, struct ext_foreign_toplevel_handle_v1 *handle)
{
    struct sender *s = data;
    if (handle == s->target)
        stop(s, "window closed");
}

static void handle_done(void *d, struct ext_foreign_toplevel_handle_v1 *h) {}
static void handle_title(void *d, struct ext_foreign_toplevel_handle_v1 *h, const char *t) {}
static void handle_app_id(void *d, struct ext_foreign_toplevel_handle_v1 *h, const char *a) {}
static void handle_identifier(void *d, struct ext_foreign_toplevel_handle_v1 *h, const char *i) {}

static const struct ext_foreign_toplevel_handle_v1_listener handle_listener = {
    handle_closed, handle_done, handle_title, handle_app_id, handle_identifier,
};

static void list_toplevel(void *data, struct ext_foreign_toplevel_list_v1 *list, struct ext_foreign_toplevel_handle_v1 *handle)
{
    struct sender *s = data;
    s->handles = realloc(s->handles, sizeof *s->handles * (s->handle_count + 1));
    s->handles[s->handle_count++] = (struct handle_entry){handle, 0, false};
    ext_foreign_toplevel_handle_v1_add_listener(handle, &handle_listener, s);
}

static void list_finished(void *data, struct ext_foreign_toplevel_list_v1 *list) {}

static const struct ext_foreign_toplevel_list_v1_listener list_listener = {list_toplevel, list_finished};

struct mapping_result {
    struct sender *sender;
    int index;
};

static void mapping_address(void *data, struct hyprland_toplevel_window_mapping_handle_v1 *mapping, uint32_t hi, uint32_t lo)
{
    struct mapping_result *result = data;
    struct handle_entry *entry = &result->sender->handles[result->index];
    entry->address = (uint64_t)hi << 32 | lo;
    entry->mapped = true;
}

static void mapping_failed(void *data, struct hyprland_toplevel_window_mapping_handle_v1 *mapping) {}

static const struct hyprland_toplevel_window_mapping_handle_v1_listener mapping_listener = {mapping_address, mapping_failed};

static void begin_batch(struct sender *s)
{
    if (!s->collecting) {
        s->collecting = true;
        s->format_count = 0;
    }
}

static void session_size(void *data, struct ext_image_copy_capture_session_v1 *session, uint32_t width, uint32_t height)
{
    struct sender *s = data;
    begin_batch(s);
    s->pending_width = width;
    s->pending_height = height;
}

static void session_shm(void *data, struct ext_image_copy_capture_session_v1 *session, uint32_t format) {}

static void session_device(void *data, struct ext_image_copy_capture_session_v1 *session, struct wl_array *device)
{
    struct sender *s = data;
    begin_batch(s);
    if (device->size == sizeof(dev_t)) {
        memcpy(&s->device, device->data, sizeof(dev_t));
        s->has_device = true;
    }
}

static void session_format(void *data, struct ext_image_copy_capture_session_v1 *session, uint32_t format, struct wl_array *modifiers)
{
    struct sender *s = data;
    begin_batch(s);
    if (s->format_count >= MAX_FORMATS)
        return;
    struct format_entry *entry = &s->formats[s->format_count++];
    entry->fourcc = format;
    entry->count = 0;
    uint64_t *modifier;
    wl_array_for_each(modifier, modifiers) if (entry->count < MAX_MODIFIERS) entry->modifiers[entry->count++] = *modifier;
}

static void session_done(void *data, struct ext_image_copy_capture_session_v1 *session)
{
    struct sender *s = data;
    s->collecting = false;
    s->reconfigure = true;
}

static void session_stopped(void *data, struct ext_image_copy_capture_session_v1 *session)
{
    stop(data, "capture stopped");
}

static const struct ext_image_copy_capture_session_v1_listener session_listener = {
    session_size, session_shm, session_device, session_format, session_done, session_stopped,
};

static void frame_transform(void *d, struct ext_image_copy_capture_frame_v1 *f, uint32_t t) {}

static void frame_damage(void *data, struct ext_image_copy_capture_frame_v1 *frame, int32_t x, int32_t y, int32_t w, int32_t h)
{
    struct sender *s = data;
    s->frame_damaged = true;
}

static void frame_time(void *data, struct ext_image_copy_capture_frame_v1 *frame, uint32_t hi, uint32_t lo, uint32_t ns)
{
    struct sender *s = data;
    s->frame_time = ((uint64_t)hi << 32 | lo) * 1000000u + ns / 1000;
}

static void frame_ready(void *data, struct ext_image_copy_capture_frame_v1 *frame)
{
    struct sender *s = data;
    s->frame_state = 1;
}

static void frame_failed(void *data, struct ext_image_copy_capture_frame_v1 *frame, uint32_t reason)
{
    struct sender *s = data;
    s->frame_state = reason == EXT_IMAGE_COPY_CAPTURE_FRAME_V1_FAILURE_REASON_STOPPED ? -2 : -1;
}

static const struct ext_image_copy_capture_frame_v1_listener frame_listener = {
    frame_transform, frame_damage, frame_time, frame_ready, frame_failed,
};

static void find_target(struct sender *s)
{
    wl_display_roundtrip(s->display);
    wl_display_roundtrip(s->display);
    int count = s->handle_count;
    struct mapping_result *results = calloc(count ? count : 1, sizeof *results);
    struct hyprland_toplevel_window_mapping_handle_v1 **mappings = calloc(count ? count : 1, sizeof *mappings);
    for (int i = 0; i < count; i++) {
        results[i] = (struct mapping_result){s, i};
        mappings[i] = hyprland_toplevel_mapping_manager_v1_get_window_for_toplevel(s->mapping, s->handles[i].handle);
        hyprland_toplevel_window_mapping_handle_v1_add_listener(mappings[i], &mapping_listener, &results[i]);
    }
    wl_display_roundtrip(s->display);
    for (int i = 0; i < s->handle_count; i++) {
        if (i < count)
            hyprland_toplevel_window_mapping_handle_v1_destroy(mappings[i]);
        if (s->handles[i].mapped && s->handles[i].address == s->address && !s->target)
            s->target = s->handles[i].handle;
        else
            ext_foreign_toplevel_handle_v1_destroy(s->handles[i].handle);
    }
    free(mappings);
    free(results);
    if (!s->target)
        fail("window not found");
}

static const struct format_entry *pick_format(struct sender *s)
{
    static const uint32_t preferred[] = {DRM_FORMAT_XRGB8888, DRM_FORMAT_ARGB8888, DRM_FORMAT_XBGR8888, DRM_FORMAT_ABGR8888};
    for (size_t p = 0; p < sizeof preferred / sizeof *preferred; p++)
        for (int i = 0; i < s->format_count; i++)
            if (s->formats[i].fourcc == preferred[p])
                return &s->formats[i];
    return NULL;
}

static void configure(struct sender *s)
{
    s->reconfigure = false;
    if (!s->has_device)
        fail("compositor offers no gpu capture");
    const struct format_entry *format = pick_format(s);
    if (!format) {
        for (int i = 0; i < s->format_count; i++)
            warn("capture format %.4s with %d modifiers", (const char *)&s->formats[i].fourcc, s->formats[i].count);
        fail("compositor offers no usable capture format");
    }
    if (!s->encoder) {
        drmDevicePtr device = NULL;
        if (drmGetDeviceFromDevId(s->device, 0, &device) != 0 || !(device->available_nodes & (1 << DRM_NODE_RENDER)))
            fail("no render node for capture device");
        s->encoder = encoder_new(device->nodes[DRM_NODE_RENDER], s->fps, s->bitrate);
        drmFreeDevice(&device);
    }
    if (s->configured && s->pending_width == s->width && s->pending_height == s->height && format->fourcc == s->fourcc)
        return;
    uint64_t linear = DRM_FORMAT_MOD_LINEAR;
    bool has_linear = false;
    for (int i = 0; i < format->count; i++)
        has_linear |= format->modifiers[i] == DRM_FORMAT_MOD_LINEAR;
    const uint64_t *modifiers = format->modifiers;
    int count = format->count;
    if (encoder_wants_linear(s->encoder) && has_linear) {
        modifiers = &linear;
        count = 1;
    }
    s->configured = false;
    if (encoder_setup(s->encoder, s->pending_width, s->pending_height, format->fourcc, modifiers, count, s->dmabuf, s->buffers) < 0) {
        if (count > 1 && has_linear && encoder_setup(s->encoder, s->pending_width, s->pending_height, format->fourcc, &linear, 1,
                                                     s->dmabuf, s->buffers) >= 0)
            goto ready;
        fail("cannot set up %s for %ux%u", encoder_name(s->encoder), s->pending_width, s->pending_height);
    }
ready:
    s->width = s->pending_width;
    s->height = s->pending_height;
    s->fourcc = format->fourcc;
    s->configured = true;
    s->next_index = 0;
    s->force_idr = true;
    uint8_t config[8];
    put_u32(config, s->width & ~1u);
    put_u32(config + 4, s->height & ~1u);
    send_message(s->control, MSG_CONFIG, config, sizeof config);
    emit("configured", "\"width\":%u,\"height\":%u,\"encoder\":\"%s\"", s->width, s->height, encoder_name(s->encoder));
}

static void request_frame(struct sender *s)
{
    struct capture_buffer *b = &s->buffers[s->next_index];
    s->frame = ext_image_copy_capture_session_v1_create_frame(s->session);
    ext_image_copy_capture_frame_v1_add_listener(s->frame, &frame_listener, s);
    ext_image_copy_capture_frame_v1_attach_buffer(s->frame, b->wl);
    if (!b->damaged_once) {
        ext_image_copy_capture_frame_v1_damage_buffer(s->frame, 0, 0, s->width, s->height);
        b->damaged_once = true;
    }
    ext_image_copy_capture_frame_v1_capture(s->frame);
    s->frame_index = s->next_index;
    s->frame_damaged = false;
    s->frame_time = 0;
    s->frame_state = 0;
}

static int send_packet(void *context, const AVPacket *packet)
{
    struct sender *s = context;
    bool key = packet->flags & AV_PKT_FLAG_KEY;
    s->idrs += key;
    if (packetizer_send(s->packets, packet->data, packet->size, key, ++s->frame_number, (uint32_t)(s->encode_stamp / 1000)) < 0) {
        stop(s, "viewer gone");
        return -1;
    }
    return 0;
}

static void finish_frame(struct sender *s)
{
    int state = s->frame_state;
    int index = s->frame_index;
    bool damaged = s->frame_damaged;
    uint64_t now = now_us();
    uint64_t captured = s->frame_time && s->frame_time <= now && now - s->frame_time < 1000000 ? s->frame_time : now;
    ext_image_copy_capture_frame_v1_destroy(s->frame);
    s->frame = NULL;
    s->frame_state = 0;
    if (state == -2) {
        stop(s, "capture stopped");
        return;
    }
    if (state < 0) {
        s->failures++;
        s->buffers[index].damaged_once = false;
        if (++s->consecutive_failures > 5)
            stop(s, "capture failed repeatedly");
        else
            s->retry_at = now + (20000u << (s->consecutive_failures - 1));
        return;
    }
    s->consecutive_failures = 0;
    s->next_index = (index + 1) % CAPTURE_BUFFERS;
    if (!s->reconfigure)
        request_frame(s);
    if (!damaged && !s->force_idr) {
        s->unchanged++;
        return;
    }
    bool idr = s->force_idr;
    s->force_idr = false;
    s->encode_stamp = captured;
    uint64_t start = now_us();
    if (encoder_encode(s->encoder, &s->buffers[index], idr, send_packet, s) < 0) {
        if (s->running)
            stop(s, "encoder failed");
        return;
    }
    s->encode_us += now_us() - start;
    s->frames++;
}

static struct wl_output *find_output(struct sender *s)
{
    if (!s->output_name)
        return NULL;
    for (int i = 0; i < s->output_count; i++)
        if (!strcmp(s->outputs[i].name, s->output_name))
            return s->outputs[i].output;
    return NULL;
}

static bool ensure_pointer(struct sender *s)
{
    if (s->pointer)
        return true;
    struct wl_output *output = find_output(s);
    if (!s->pointers || !output)
        return false;
    s->pointer = zwlr_virtual_pointer_manager_v1_create_virtual_pointer_with_output(s->pointers, s->seat, output);
    return true;
}

static void set_keymap(struct sender *s, const uint8_t *text, uint32_t size)
{
    if (!s->keyboards || !s->seat || !size)
        return;
    uint64_t hash = 1469598103934665603ull;
    for (uint32_t i = 0; i < size; i++)
        hash = (hash ^ text[i]) * 1099511628211ull;
    if (s->keyboard && hash == s->keymap_hash)
        return;
    s->keymap_hash = hash;
    if (!s->keyboard)
        s->keyboard = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(s->keyboards, s->seat);
    int fd = memfd_create("sd-keymap", MFD_CLOEXEC);
    if (fd < 0)
        return;
    if (write(fd, text, size) == (ssize_t)size && write(fd, "", 1) == 1)
        zwp_virtual_keyboard_v1_keymap(s->keyboard, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, size + 1);
    close(fd);
}

static void track(uint32_t *list, int *count, uint32_t value, bool down)
{
    for (int i = 0; i < *count; i++) {
        if (list[i] == value) {
            if (!down)
                list[i] = list[--*count];
            return;
        }
    }
    if (down && *count < MAX_KEYS)
        list[(*count)++] = value;
}

static void release_input(struct sender *s)
{
    uint32_t time = now_ms();
    if (s->keyboard) {
        for (int i = 0; i < s->key_count; i++)
            zwp_virtual_keyboard_v1_key(s->keyboard, time, s->keys[i], WL_KEYBOARD_KEY_STATE_RELEASED);
        zwp_virtual_keyboard_v1_modifiers(s->keyboard, 0, 0, 0, 0);
    }
    if (s->pointer) {
        for (int i = 0; i < s->button_count; i++)
            zwlr_virtual_pointer_v1_button(s->pointer, time, s->buttons[i], WL_POINTER_BUTTON_STATE_RELEASED);
        zwlr_virtual_pointer_v1_frame(s->pointer);
    }
    s->key_count = s->button_count = 0;
}

static void discard_keys(struct sender *s)
{
    s->focused = false;
    s->queued = s->checking = 0;
    release_input(s);
}

static void check_keys(struct sender *s)
{
    if (!s->queued || s->checking)
        return;
    s->checking = s->queued;
    s->deadline = now_us() + 2000000;
    emit("keys", "\"id\":%u", ++s->check);
}

static bool delivered_release(struct sender *s, char kind, const uint8_t *payload)
{
    if (kind != MSG_KEY || get_u32(payload + 4))
        return false;
    uint32_t key = get_u32(payload);
    for (int i = 0; i < s->key_count; i++)
        if (s->keys[i] == key)
            return true;
    return false;
}

static void deliver_input(struct sender *s, char kind, const uint8_t *payload)
{
    uint32_t time = now_ms();
    switch (kind) {
    case MSG_KEY: {
        uint32_t key = get_u32(payload), state = !!get_u32(payload + 4);
        if (state && s->key_count == MAX_KEYS)
            break;
        track(s->keys, &s->key_count, key, state);
        zwp_virtual_keyboard_v1_key(s->keyboard, time, key, state);
        break;
    }
    case MSG_MODIFIERS:
        zwp_virtual_keyboard_v1_modifiers(s->keyboard, get_u32(payload), get_u32(payload + 4),
                                          get_u32(payload + 8), get_u32(payload + 12));
        break;
    case MSG_MOTION:
        if (ensure_pointer(s)) {
            double x = get_f64(payload), y = get_f64(payload + 8);
            x = x < 0 ? 0 : x > 1 ? 1 : x;
            y = y < 0 ? 0 : y > 1 ? 1 : y;
            zwlr_virtual_pointer_v1_motion_absolute(s->pointer, time, (uint32_t)(x * 65535), (uint32_t)(y * 65535), 65535, 65535);
            zwlr_virtual_pointer_v1_frame(s->pointer);
        }
        break;
    case MSG_BUTTON:
        if (ensure_pointer(s)) {
            uint32_t button = get_u32(payload), state = get_u32(payload + 4) ? 1 : 0;
            track(s->buttons, &s->button_count, button, state);
            zwlr_virtual_pointer_v1_button(s->pointer, time, button, state);
            zwlr_virtual_pointer_v1_frame(s->pointer);
        }
        break;
    case MSG_AXIS:
        if (ensure_pointer(s)) {
            uint32_t axis = get_u32(payload) ? 1 : 0, source = get_u32(payload + 4);
            double value = get_f64(payload + 8);
            int32_t steps = (int32_t)get_u32(payload + 16);
            if (source <= WL_POINTER_AXIS_SOURCE_WHEEL_TILT)
                zwlr_virtual_pointer_v1_axis_source(s->pointer, source);
            if (steps)
                zwlr_virtual_pointer_v1_axis_discrete(s->pointer, time, axis, wl_fixed_from_double(value), steps);
            else if (value != 0)
                zwlr_virtual_pointer_v1_axis(s->pointer, time, axis, wl_fixed_from_double(value));
            else
                zwlr_virtual_pointer_v1_axis_stop(s->pointer, time, axis);
            zwlr_virtual_pointer_v1_frame(s->pointer);
        }
        break;
    }
}

static void confirmed_keys(struct sender *s, uint32_t id, bool ok)
{
    if (!s->checking || id != s->check)
        return;
    if (!ok || now_us() >= s->deadline) {
        discard_keys(s);
        return;
    }
    unsigned waiting = 0;
    for (unsigned i = 0; i < s->queued; i++) {
        char kind = s->pending[i].kind;
        const uint8_t *data = s->pending[i].data;
        if (i < s->checking || delivered_release(s, kind, data)
            || (!waiting && kind != MSG_KEY && kind != MSG_MODIFIERS))
            deliver_input(s, kind, data);
        else
            s->pending[waiting++] = s->pending[i];
    }
    s->queued = waiting;
    s->checking = 0;
}

static bool queue_full(const struct sender *s)
{
    return s->queued == sizeof s->pending / sizeof s->pending[0];
}

static bool handle_control(struct sender *s, char kind, const uint8_t *payload, uint32_t size)
{
    switch (kind) {
    case MSG_IDR:
        s->force_idr = true;
        break;
    case MSG_TIME:
        if (size >= 8) {
            uint8_t reply[16];
            memcpy(reply, payload, 8);
            uint64_t now = now_us();
            put_u32(reply + 8, (uint32_t)now);
            put_u32(reply + 12, (uint32_t)(now >> 32));
            send_message(s->control, MSG_TIME, reply, sizeof reply);
        }
        break;
    case MSG_KEYMAP:
        set_keymap(s, payload, size);
        break;
    case MSG_MOTION:
    case MSG_BUTTON:
    case MSG_AXIS:
    case MSG_KEY:
    case MSG_MODIFIERS: {
        bool keyboard = kind == MSG_KEY || kind == MSG_MODIFIERS;
        unsigned length = kind == MSG_AXIS ? 20 : kind == MSG_KEY || kind == MSG_BUTTON ? 8 : 16;
        if (size < length || (keyboard && (!s->focused || !s->keyboard)))
            break;
        if (delivered_release(s, kind, payload)) {
            deliver_input(s, kind, payload);
            wl_display_flush(s->display);
        } else if (!keyboard && !s->queued) {
            deliver_input(s, kind, payload);
        } else if (kind == MSG_MOTION && s->merge_motion) {
            memcpy(s->pending[s->queued - 1].data, payload, length);
        } else if (queue_full(s)) {
            return false;
        } else {
            s->pending[s->queued].kind = kind;
            memcpy(s->pending[s->queued++].data, payload, length);
        }
        s->merge_motion = kind == MSG_MOTION && s->queued;
        break;
    }
    case MSG_FOCUS:
        if (size >= 1) {
            if (!payload[0] || s->focused)
                discard_keys(s);
            s->focused = payload[0] != 0;
            emit("focus", "\"on\":%s", payload[0] ? "true" : "false");
        }
        break;
    }
    return true;
}

static int connect_control(const char *host, int port, const char *source)
{
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (source && *source) {
        struct sockaddr_in local = {.sin_family = AF_INET};
        inet_pton(AF_INET, source, &local.sin_addr);
        if (bind(fd, (struct sockaddr *)&local, sizeof local) < 0)
            fail("cannot bind %s", source);
    }
    struct sockaddr_in remote = {.sin_family = AF_INET, .sin_port = htons(port)};
    if (inet_pton(AF_INET, host, &remote.sin_addr) != 1)
        fail("bad viewer address");
    struct timeval timeout = {5, 0};
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout);
    if (connect(fd, (struct sockaddr *)&remote, sizeof remote) < 0)
        fail("cannot reach viewer");
    struct timeval limit = {2, 0};
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof limit);
    int one = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
    return fd;
}

static int connect_video(const char *host, int port, const char *source)
{
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    int size = 4 * 1024 * 1024;
    setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &size, sizeof size);
    int tos = 0xb8;
    setsockopt(fd, IPPROTO_IP, IP_TOS, &tos, sizeof tos);
    if (source && *source) {
        struct sockaddr_in local = {.sin_family = AF_INET};
        inet_pton(AF_INET, source, &local.sin_addr);
        if (bind(fd, (struct sockaddr *)&local, sizeof local) < 0)
            fail("cannot bind %s", source);
    }
    struct sockaddr_in remote = {.sin_family = AF_INET, .sin_port = htons(port)};
    inet_pton(AF_INET, host, &remote.sin_addr);
    if (connect(fd, (struct sockaddr *)&remote, sizeof remote) < 0)
        fail("cannot reach viewer");
    return fd;
}

static void print_stats(struct sender *s, uint64_t elapsed)
{
    uint64_t bytes = packetizer_bytes(s->packets);
    emit("stats", "\"frames\":%llu,\"unchanged\":%llu,\"bytes\":%llu,\"idr\":%llu,\"failed\":%llu,\"encodeMs\":%.2f,\"seconds\":%.2f",
         (unsigned long long)s->frames, (unsigned long long)s->unchanged, (unsigned long long)bytes,
         (unsigned long long)s->idrs, (unsigned long long)s->failures,
         s->frames ? s->encode_us / 1000.0 / s->frames : 0.0, elapsed / 1e6);
    s->frames = s->unchanged = s->idrs = s->encode_us = s->failures = 0;
}

int run_sender(int argc, char **argv)
{
    static struct option options[] = {
        {"address", required_argument, 0, 'a'}, {"host", required_argument, 0, 'h'}, {"port", required_argument, 0, 'p'},
        {"source", required_argument, 0, 's'},  {"token", required_argument, 0, 't'}, {"fps", required_argument, 0, 'f'},
        {"output", required_argument, 0, 'o'},  {"bitrate", required_argument, 0, 'b'}, {0, 0, 0, 0},
    };
    struct sender s = {.fps = 60, .running = true};
    const char *host = NULL, *source = NULL, *token = NULL;
    int port = 0, option;
    while ((option = getopt_long(argc, argv, "", options, NULL)) != -1) {
        switch (option) {
        case 'a': s.address = strtoull(optarg, NULL, 16); break;
        case 'h': host = optarg; break;
        case 'p': port = atoi(optarg); break;
        case 's': source = optarg; break;
        case 't': token = optarg; break;
        case 'f': s.fps = atoi(optarg); break;
        case 'o': s.output_name = optarg; break;
        case 'b': s.bitrate = atoi(optarg); break;
        default: fail("bad arguments");
        }
    }
    if (!s.address || !host || port < 1024 || port > 65535 || !token || s.fps < 1 || s.fps > 240)
        fail("bad arguments");
    signal(SIGTERM, on_signal);
    signal(SIGINT, on_signal);
    signal(SIGPIPE, SIG_IGN);
    s.control = connect_control(host, port, source);
    if (send_message(s.control, MSG_HELLO, token, strlen(token)) < 0)
        fail("cannot reach viewer");
    s.video = connect_video(host, port, source);
    s.packets = packetizer_new(s.video);
    s.display = wl_display_connect(NULL);
    if (!s.display)
        fail("no wayland display");
    struct wl_registry *registry = wl_display_get_registry(s.display);
    wl_registry_add_listener(registry, &registry_listener, &s);
    wl_display_roundtrip(s.display);
    if (!s.dmabuf || !s.list || !s.mapping || !s.sources || !s.captures)
        fail("compositor lacks window capture");
    ext_foreign_toplevel_list_v1_add_listener(s.list, &list_listener, &s);
    find_target(&s);
    struct ext_image_capture_source_v1 *capture_source =
        ext_foreign_toplevel_image_capture_source_manager_v1_create_source(s.sources, s.target);
    s.session = ext_image_copy_capture_manager_v1_create_session(s.captures, capture_source, 0);
    ext_image_copy_capture_session_v1_add_listener(s.session, &session_listener, &s);
    struct sd_message_buffer inbox = {0};
    bool paused = false;
    uint64_t last_stats = now_us();
    while (s.running && !stop_requested) {
        if (s.reconfigure && !s.frame)
            configure(&s);
        int timeout = 500;
        if (s.configured && !s.frame) {
            uint64_t now = now_us();
            if (now >= s.retry_at)
                request_frame(&s);
            else
                timeout = (int)((s.retry_at - now + 999) / 1000);
        }
        while (wl_display_prepare_read(s.display) != 0)
            wl_display_dispatch_pending(s.display);
        wl_display_flush(s.display);
        bool resume = paused && !queue_full(&s);
        struct pollfd fds[3] = {{wl_display_get_fd(s.display), POLLIN, 0}, {paused ? -1 : s.control, POLLIN, 0}, {STDIN_FILENO, POLLIN, 0}};
        int ready = poll(fds, 3, resume ? 0 : timeout);
        if (ready > 0 && fds[0].revents & POLLIN)
            wl_display_read_events(s.display);
        else
            wl_display_cancel_read(s.display);
        if (wl_display_dispatch_pending(s.display) < 0)
            stop(&s, "compositor gone");
        if (resume || (ready > 0 && fds[1].revents & (POLLIN | POLLHUP | POLLERR))) {
            char kind;
            const uint8_t *payload;
            uint32_t size;
            int got = resume ? pending_message(&inbox, &kind, &payload, &size)
                             : read_message(s.control, &inbox, &kind, &payload, &size);
            if (got < 0)
                stop(&s, "viewer gone");
            while (got > 0 && handle_control(&s, kind, payload, size)) {
                consume_message(&inbox);
                got = pending_message(&inbox, &kind, &payload, &size);
            }
            paused = got > 0;
        }
        if (ready > 0 && fds[2].revents) {
            uint8_t reply[5];
            if (read(STDIN_FILENO, reply, sizeof reply) != sizeof reply)
                stop(&s, "link gone");
            else if (s.running && !stop_requested) {
                confirmed_keys(&s, get_u32(reply), reply[4] == 1);
                wl_display_flush(s.display);
            }
        }
        if (s.checking && now_us() >= s.deadline)
            discard_keys(&s);
        check_keys(&s);
        if (s.frame && s.frame_state)
            finish_frame(&s);
        uint64_t now = now_us();
        if (now - last_stats >= STATS_US) {
            print_stats(&s, now - last_stats);
            last_stats = now;
        }
    }
    release_input(&s);
    wl_display_flush(s.display);
    if (s.ended) {
        char *reason = json_escape(s.ended);
        emit("ended", "\"reason\":\"%s\"", reason);
        free(reason);
    }
    fflush(stdout);
    _exit(0);
}
