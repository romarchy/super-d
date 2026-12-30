#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <math.h>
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
#include <libavcodec/avcodec.h>
#include <libavutil/hwcontext.h>
#include <libswscale/swscale.h>
#include <wayland-client.h>
#include <xf86drm.h>

#include "cursor-shape-v1-client.h"
#include "present.h"
#include "linux-dmabuf-v1-client.h"
#include "viewporter-client.h"
#include "sd.h"
#include "xdg-shell-client.h"

#define SHM_BUFFERS 3
#define RECV_BATCH 64
#define STATS_US 2000000
#define IDR_RETRY_US 200000
#define RESIZE_DELAY_US 250000
#define CLOCK_SAMPLES 8

struct shm_buffer {
    struct wl_buffer *buffer;
    uint8_t *pixels;
    size_t size;
    int width, height, stride;
    bool busy;
};

struct viewer {
    const char *bind_ip;
    const char *peer_ip;
    const char *token;
    const char *title;
    int width, height;
    double scale;
    double wait;
    int listener, control, video;
    int port;
    struct in_addr peer;
    struct wl_display *display;
    struct wl_compositor *compositor;
    struct wl_shm *shm;
    struct xdg_wm_base *wm;
    struct wp_viewporter *viewporter;
    struct zwp_linux_dmabuf_v1 *dmabuf;
    struct wl_seat *seat;
    struct wl_pointer *pointer;
    struct wl_keyboard *keyboard;
    struct wp_cursor_shape_manager_v1 *cursor_shapes;
    struct wp_cursor_shape_device_v1 *cursor_shape;
    struct wl_surface *surface;
    struct wp_viewport *viewport;
    struct xdg_surface *xdg_surface;
    struct xdg_toplevel *toplevel;
    bool configured;
    bool closed;
    dev_t main_device;
    bool has_main_device;
    AVBufferRef *hw;
    AVCodecContext *decoder;
    bool hardware;
    struct presenter *presenter;
    uint8_t *rgb;
    size_t rgb_size;
    struct shm_buffer shm_buffers[SHM_BUFFERS];
    struct SwsContext *sws;
    struct assembler *assembler;
    int stream_width, stream_height;
    int resize_width, resize_height;
    uint64_t resize_at;
    uint64_t idr_at;
    uint64_t keymap_hash;
    uint32_t modifiers[4];
    uint32_t pressed_keys[64];
    int pressed_count;
    uint32_t pressed_buttons[16];
    int button_count;
    int axis_source;
    double axis_value[2];
    int axis_steps[2];
    bool axis_pending[2];
    bool axis_stop[2];
    uint64_t frames, bytes, decode_us, idr_requests, zero_copy;
    int64_t clock_offset;
    uint64_t sample_rtt[CLOCK_SAMPLES];
    int64_t sample_offset[CLOCK_SAMPLES];
    int rtt_samples;
    uint64_t ping_at;
    uint64_t latency_sum, latency_count, latency_max;
    uint64_t last_rtt;
};

static volatile sig_atomic_t stop_requested;

static void on_signal(int signal)
{
    if (stop_requested)
        _exit(0);
    stop_requested = 1;
}

static void control_send(struct viewer *v, char kind, const void *payload, uint32_t size)
{
    if (v->control >= 0 && send_message(v->control, kind, payload, size) < 0)
        v->closed = true;
}

static void wm_ping(void *data, struct xdg_wm_base *wm, uint32_t serial)
{
    xdg_wm_base_pong(wm, serial);
}

static const struct xdg_wm_base_listener wm_listener = {wm_ping};

static void feedback_done(void *d, struct zwp_linux_dmabuf_feedback_v1 *f) {}

static void feedback_table(void *data, struct zwp_linux_dmabuf_feedback_v1 *f, int32_t fd, uint32_t size)
{
    close(fd);
}

static void feedback_main(void *data, struct zwp_linux_dmabuf_feedback_v1 *f, struct wl_array *device)
{
    struct viewer *v = data;
    if (device->size == sizeof(dev_t)) {
        memcpy(&v->main_device, device->data, sizeof(dev_t));
        v->has_main_device = true;
    }
}

static void feedback_tranche_done(void *d, struct zwp_linux_dmabuf_feedback_v1 *f) {}
static void feedback_target(void *d, struct zwp_linux_dmabuf_feedback_v1 *f, struct wl_array *device) {}

static void feedback_formats(void *d, struct zwp_linux_dmabuf_feedback_v1 *f, struct wl_array *indices) {}

static void feedback_flags(void *d, struct zwp_linux_dmabuf_feedback_v1 *f, uint32_t flags) {}

static const struct zwp_linux_dmabuf_feedback_v1_listener feedback_listener = {
    feedback_done, feedback_table, feedback_main, feedback_tranche_done, feedback_target, feedback_formats, feedback_flags,
};

static void send_motion(struct viewer *v, wl_fixed_t x, wl_fixed_t y)
{
    uint8_t payload[16];
    put_f64(payload, wl_fixed_to_double(x) / (v->width > 0 ? v->width : 1));
    put_f64(payload + 8, wl_fixed_to_double(y) / (v->height > 0 ? v->height : 1));
    control_send(v, MSG_MOTION, payload, sizeof payload);
}

static void pointer_enter(void *data, struct wl_pointer *pointer, uint32_t serial, struct wl_surface *surface, wl_fixed_t x, wl_fixed_t y)
{
    struct viewer *v = data;
    if (!v->cursor_shape && v->cursor_shapes)
        v->cursor_shape = wp_cursor_shape_manager_v1_get_pointer(v->cursor_shapes, pointer);
    if (v->cursor_shape)
        wp_cursor_shape_device_v1_set_shape(v->cursor_shape, serial, WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_DEFAULT);
    send_motion(v, x, y);
}

static void release_buttons(struct viewer *v)
{
    for (int i = 0; i < v->button_count; i++) {
        uint8_t payload[8];
        put_u32(payload, v->pressed_buttons[i]);
        put_u32(payload + 4, 0);
        control_send(v, MSG_BUTTON, payload, sizeof payload);
    }
    v->button_count = 0;
}

static void pointer_leave(void *data, struct wl_pointer *pointer, uint32_t serial, struct wl_surface *surface)
{
    release_buttons(data);
}

static void pointer_motion(void *data, struct wl_pointer *pointer, uint32_t time, wl_fixed_t x, wl_fixed_t y)
{
    send_motion(data, x, y);
}

static void pointer_button(void *data, struct wl_pointer *pointer, uint32_t serial, uint32_t time, uint32_t button, uint32_t state)
{
    struct viewer *v = data;
    if (state) {
        if (v->button_count < 16)
            v->pressed_buttons[v->button_count++] = button;
    } else {
        for (int i = 0; i < v->button_count; i++)
            if (v->pressed_buttons[i] == button)
                v->pressed_buttons[i] = v->pressed_buttons[--v->button_count];
    }
    uint8_t payload[8];
    put_u32(payload, button);
    put_u32(payload + 4, state);
    control_send(v, MSG_BUTTON, payload, sizeof payload);
}

static void pointer_axis(void *data, struct wl_pointer *pointer, uint32_t time, uint32_t axis, wl_fixed_t value)
{
    struct viewer *v = data;
    if (axis > 1)
        return;
    v->axis_value[axis] += wl_fixed_to_double(value);
    v->axis_pending[axis] = true;
}

static void pointer_frame(void *data, struct wl_pointer *pointer)
{
    struct viewer *v = data;
    for (int axis = 0; axis < 2; axis++) {
        if (!v->axis_pending[axis] && !v->axis_stop[axis])
            continue;
        uint8_t payload[20];
        put_u32(payload, axis);
        put_u32(payload + 4, v->axis_source);
        put_f64(payload + 8, v->axis_pending[axis] ? v->axis_value[axis] : 0);
        put_u32(payload + 16, (uint32_t)v->axis_steps[axis]);
        control_send(v, MSG_AXIS, payload, sizeof payload);
        v->axis_value[axis] = 0;
        v->axis_steps[axis] = 0;
        v->axis_pending[axis] = v->axis_stop[axis] = false;
    }
}

static void pointer_axis_source(void *data, struct wl_pointer *pointer, uint32_t source)
{
    ((struct viewer *)data)->axis_source = source;
}

static void pointer_axis_stop(void *data, struct wl_pointer *pointer, uint32_t time, uint32_t axis)
{
    struct viewer *v = data;
    if (axis <= 1)
        v->axis_stop[axis] = true;
}

static void pointer_axis_discrete(void *data, struct wl_pointer *pointer, uint32_t axis, int32_t discrete)
{
    struct viewer *v = data;
    if (axis <= 1)
        v->axis_steps[axis] += discrete;
}

static const struct wl_pointer_listener pointer_listener = {
    pointer_enter, pointer_leave, pointer_motion, pointer_button, pointer_axis,
    pointer_frame, pointer_axis_source, pointer_axis_stop, pointer_axis_discrete,
};

static void keyboard_keymap(void *data, struct wl_keyboard *keyboard, uint32_t format, int32_t fd, uint32_t size)
{
    struct viewer *v = data;
    if (format != WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1 || size == 0 || size > SD_MAX_MESSAGE) {
        close(fd);
        return;
    }
    char *map = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (map == MAP_FAILED)
        return;
    uint32_t length = strnlen(map, size);
    uint64_t hash = 1469598103934665603ull;
    for (uint32_t i = 0; i < length; i++)
        hash = (hash ^ (uint8_t)map[i]) * 1099511628211ull;
    if (hash != v->keymap_hash) {
        v->keymap_hash = hash;
        control_send(v, MSG_KEYMAP, map, length);
    }
    munmap(map, size);
}

static void send_focus(struct viewer *v, bool on)
{
    uint8_t value = on;
    control_send(v, MSG_FOCUS, &value, 1);
}

static void keyboard_enter(void *data, struct wl_keyboard *keyboard, uint32_t serial, struct wl_surface *surface, struct wl_array *keys)
{
    send_focus(data, true);
}

static void keyboard_leave(void *data, struct wl_keyboard *keyboard, uint32_t serial, struct wl_surface *surface)
{
    struct viewer *v = data;
    for (int i = 0; i < v->pressed_count; i++) {
        uint8_t payload[8];
        put_u32(payload, v->pressed_keys[i]);
        put_u32(payload + 4, 0);
        control_send(v, MSG_KEY, payload, sizeof payload);
    }
    v->pressed_count = 0;
    send_focus(v, false);
}

static void keyboard_key(void *data, struct wl_keyboard *keyboard, uint32_t serial, uint32_t time, uint32_t key, uint32_t state)
{
    struct viewer *v = data;
    if (state) {
        if (v->pressed_count < 64)
            v->pressed_keys[v->pressed_count++] = key;
    } else {
        for (int i = 0; i < v->pressed_count; i++)
            if (v->pressed_keys[i] == key)
                v->pressed_keys[i] = v->pressed_keys[--v->pressed_count];
    }
    uint8_t payload[8];
    put_u32(payload, key);
    put_u32(payload + 4, state);
    control_send(v, MSG_KEY, payload, sizeof payload);
}

static void keyboard_modifiers(void *data, struct wl_keyboard *keyboard, uint32_t serial, uint32_t depressed, uint32_t latched,
                               uint32_t locked, uint32_t group)
{
    struct viewer *v = data;
    uint32_t values[4] = {depressed, latched, locked, group};
    if (!memcmp(values, v->modifiers, sizeof values))
        return;
    memcpy(v->modifiers, values, sizeof values);
    uint8_t payload[16];
    for (int i = 0; i < 4; i++)
        put_u32(payload + 4 * i, values[i]);
    control_send(v, MSG_MODIFIERS, payload, sizeof payload);
}

static void keyboard_repeat(void *data, struct wl_keyboard *keyboard, int32_t rate, int32_t delay) {}

static const struct wl_keyboard_listener keyboard_listener = {
    keyboard_keymap, keyboard_enter, keyboard_leave, keyboard_key, keyboard_modifiers, keyboard_repeat,
};

static void seat_capabilities(void *data, struct wl_seat *seat, uint32_t caps)
{
    struct viewer *v = data;
    if (caps & WL_SEAT_CAPABILITY_POINTER && !v->pointer) {
        v->pointer = wl_seat_get_pointer(seat);
        wl_pointer_add_listener(v->pointer, &pointer_listener, v);
    }
    if (caps & WL_SEAT_CAPABILITY_KEYBOARD && !v->keyboard) {
        v->keyboard = wl_seat_get_keyboard(seat);
        wl_keyboard_add_listener(v->keyboard, &keyboard_listener, v);
    }
}

static void seat_name(void *data, struct wl_seat *seat, const char *name) {}

static const struct wl_seat_listener seat_listener = {seat_capabilities, seat_name};

static void registry_global(void *data, struct wl_registry *registry, uint32_t name, const char *interface, uint32_t version)
{
    struct viewer *v = data;
    if (!strcmp(interface, wl_compositor_interface.name))
        v->compositor = wl_registry_bind(registry, name, &wl_compositor_interface, 4);
    else if (!strcmp(interface, wl_shm_interface.name))
        v->shm = wl_registry_bind(registry, name, &wl_shm_interface, 1);
    else if (!strcmp(interface, xdg_wm_base_interface.name)) {
        v->wm = wl_registry_bind(registry, name, &xdg_wm_base_interface, 2);
        xdg_wm_base_add_listener(v->wm, &wm_listener, v);
    } else if (!strcmp(interface, wp_viewporter_interface.name))
        v->viewporter = wl_registry_bind(registry, name, &wp_viewporter_interface, 1);
    else if (!strcmp(interface, zwp_linux_dmabuf_v1_interface.name) && version >= 4)
        v->dmabuf = wl_registry_bind(registry, name, &zwp_linux_dmabuf_v1_interface, 4);
    else if (!strcmp(interface, wl_seat_interface.name) && !v->seat && version >= 5) {
        v->seat = wl_registry_bind(registry, name, &wl_seat_interface, version < 7 ? version : 7);
        wl_seat_add_listener(v->seat, &seat_listener, v);
    }
    else if (!strcmp(interface, wp_cursor_shape_manager_v1_interface.name))
        v->cursor_shapes = wl_registry_bind(registry, name, &wp_cursor_shape_manager_v1_interface, 1);
}

static void registry_remove(void *data, struct wl_registry *registry, uint32_t name) {}

static const struct wl_registry_listener registry_listener = {registry_global, registry_remove};

static void request_resize(struct viewer *v)
{
    int width = (int)fmax(64, round(v->width * v->scale)) / 2 * 2;
    int height = (int)fmax(64, round(v->height * v->scale)) / 2 * 2;
    if ((width != v->resize_width || height != v->resize_height) && (width != v->stream_width || height != v->stream_height)) {
        v->resize_width = width;
        v->resize_height = height;
        v->resize_at = now_us() + RESIZE_DELAY_US;
    }
}

static void xdg_surface_configure(void *data, struct xdg_surface *surface, uint32_t serial)
{
    struct viewer *v = data;
    xdg_surface_ack_configure(surface, serial);
    v->configured = true;
    wp_viewport_set_destination(v->viewport, v->width, v->height);
    wl_surface_commit(v->surface);
}

static const struct xdg_surface_listener xdg_surface_listener = {xdg_surface_configure};

static void toplevel_configure(void *data, struct xdg_toplevel *toplevel, int32_t width, int32_t height, struct wl_array *states)
{
    struct viewer *v = data;
    if (width > 0 && height > 0 && (width != v->width || height != v->height)) {
        v->width = width;
        v->height = height;
        request_resize(v);
    }
}

static void toplevel_close(void *data, struct xdg_toplevel *toplevel)
{
    ((struct viewer *)data)->closed = true;
}

static void toplevel_bounds(void *d, struct xdg_toplevel *t, int32_t w, int32_t h) {}
static void toplevel_capabilities(void *d, struct xdg_toplevel *t, struct wl_array *c) {}

static const struct xdg_toplevel_listener toplevel_listener = {
    toplevel_configure, toplevel_close, toplevel_bounds, toplevel_capabilities,
};

static void shm_release(void *data, struct wl_buffer *buffer)
{
    ((struct shm_buffer *)data)->busy = false;
}

static const struct wl_buffer_listener shm_listener = {shm_release};

static int create_shm(struct viewer *v, struct shm_buffer *b, int width, int height)
{
    if (b->buffer) {
        wl_buffer_destroy(b->buffer);
        munmap(b->pixels, b->size);
    }
    b->width = width;
    b->height = height;
    b->stride = width * 4;
    b->size = (size_t)b->stride * height;
    int fd = memfd_create("sd-view", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, b->size) < 0)
        return -1;
    b->pixels = mmap(NULL, b->size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    struct wl_shm_pool *pool = wl_shm_create_pool(v->shm, fd, b->size);
    b->buffer = wl_shm_pool_create_buffer(pool, 0, width, height, b->stride, WL_SHM_FORMAT_XRGB8888);
    wl_buffer_add_listener(b->buffer, &shm_listener, b);
    wl_shm_pool_destroy(pool);
    close(fd);
    b->busy = false;
    return b->pixels == MAP_FAILED ? -1 : 0;
}

static void commit_buffer(struct viewer *v, struct wl_buffer *buffer, int width, int height)
{
    wl_surface_attach(v->surface, buffer, 0, 0);
    wl_surface_damage_buffer(v->surface, 0, 0, width, height);
    wp_viewport_set_destination(v->viewport, v->width, v->height);
    wl_surface_commit(v->surface);
}

static void present_blank(struct viewer *v)
{
    struct shm_buffer *b = &v->shm_buffers[0];
    if (create_shm(v, b, 16, 16) == 0) {
        memset(b->pixels, 0, b->size);
        b->busy = true;
        commit_buffer(v, b->buffer, 16, 16);
    }
}

static bool present_software(struct viewer *v, AVFrame *frame);

static bool present_shm(struct viewer *v, AVFrame *frame)
{
    if (v->presenter)
        return present_software(v, frame);
    AVFrame *software = frame;
    AVFrame *downloaded = NULL;
    if (frame->format == AV_PIX_FMT_VAAPI) {
        downloaded = av_frame_alloc();
        if (av_hwframe_transfer_data(downloaded, frame, 0) < 0) {
            av_frame_free(&downloaded);
            return false;
        }
        software = downloaded;
    }
    struct shm_buffer *target = NULL;
    for (int i = 0; i < SHM_BUFFERS; i++) {
        if (!v->shm_buffers[i].busy) {
            target = &v->shm_buffers[i];
            break;
        }
    }
    if (!target) {
        av_frame_free(&downloaded);
        return false;
    }
    if (target->width != frame->width || target->height != frame->height)
        if (create_shm(v, target, frame->width, frame->height) < 0) {
            av_frame_free(&downloaded);
            return false;
        }
    v->sws = sws_getCachedContext(v->sws, software->width, software->height, software->format, frame->width, frame->height,
                                  AV_PIX_FMT_BGR0, SWS_POINT, NULL, NULL, NULL);
    if (!v->sws) {
        av_frame_free(&downloaded);
        return false;
    }
    uint8_t *planes[1] = {target->pixels};
    int strides[1] = {target->stride};
    sws_scale(v->sws, (const uint8_t *const *)software->data, software->linesize, 0, software->height, planes, strides);
    av_frame_free(&downloaded);
    target->busy = true;
    commit_buffer(v, target->buffer, target->width, target->height);
    return true;
}

static bool present_software(struct viewer *v, AVFrame *frame)
{
    AVFrame *software = frame;
    AVFrame *downloaded = NULL;
    if (frame->format == AV_PIX_FMT_VAAPI) {
        downloaded = av_frame_alloc();
        if (av_hwframe_transfer_data(downloaded, frame, 0) < 0) {
            av_frame_free(&downloaded);
            return false;
        }
        software = downloaded;
    }
    size_t needed = (size_t)frame->width * frame->height * 4;
    if (v->rgb_size < needed) {
        free(v->rgb);
        v->rgb = malloc(needed);
        v->rgb_size = needed;
    }
    v->sws = sws_getCachedContext(v->sws, software->width, software->height, software->format, frame->width, frame->height,
                                  AV_PIX_FMT_RGB0, SWS_POINT, NULL, NULL, NULL);
    bool ok = v->sws != NULL;
    if (ok) {
        uint8_t *planes[1] = {v->rgb};
        int strides[1] = {frame->width * 4};
        sws_scale(v->sws, (const uint8_t *const *)software->data, software->linesize, 0, software->height, planes, strides);
        ok = presenter_rgb(v->presenter, v->rgb, frame->width, frame->height);
    }
    av_frame_free(&downloaded);
    return ok;
}

static enum AVPixelFormat pick_vaapi(AVCodecContext *context, const enum AVPixelFormat *formats)
{
    for (const enum AVPixelFormat *f = formats; *f != AV_PIX_FMT_NONE; f++)
        if (*f == AV_PIX_FMT_VAAPI)
            return *f;
    return formats[0];
}

static void open_decoder(struct viewer *v)
{
    const AVCodec *codec = avcodec_find_decoder(AV_CODEC_ID_H264);
    if (!codec)
        fail("no h264 decoder");
    v->decoder = avcodec_alloc_context3(codec);
    v->decoder->flags |= AV_CODEC_FLAG_LOW_DELAY;
    v->decoder->thread_count = 1;
    if (!getenv("SD_SOFTWARE") && v->has_main_device) {
        drmDevicePtr device = NULL;
        if (drmGetDeviceFromDevId(v->main_device, 0, &device) == 0 && device->available_nodes & (1 << DRM_NODE_RENDER)) {
            if (av_hwdevice_ctx_create(&v->hw, AV_HWDEVICE_TYPE_VAAPI, device->nodes[DRM_NODE_RENDER], NULL, 0) == 0) {
                v->decoder->hw_device_ctx = av_buffer_ref(v->hw);
                v->decoder->get_format = pick_vaapi;
                v->decoder->extra_hw_frames = 8;
                v->hardware = true;
            }
        }
        if (device)
            drmFreeDevice(&device);
    }
    if (avcodec_open2(v->decoder, codec, NULL) < 0)
        fail("cannot open decoder");
}

static void decode(struct viewer *v, struct assembled *frame)
{
    AVPacket *packet = av_packet_alloc();
    packet->data = frame->data;
    packet->size = frame->size;
    if (frame->key)
        packet->flags |= AV_PKT_FLAG_KEY;
    uint64_t start = now_us();
    int result = avcodec_send_packet(v->decoder, packet);
    av_packet_free(&packet);
    if (result < 0)
        return;
    AVFrame *out = av_frame_alloc();
    while (avcodec_receive_frame(v->decoder, out) == 0) {
        v->decode_us += now_us() - start;
        if (out->width != v->stream_width || out->height != v->stream_height) {
            v->stream_width = out->width;
            v->stream_height = out->height;
            if (v->resize_width == v->stream_width && v->resize_height == v->stream_height)
                v->resize_width = v->resize_height = 0;
        }
        bool shown = v->presenter && out->format == AV_PIX_FMT_VAAPI && presenter_vaapi(v->presenter, out);
        v->zero_copy += shown;
        if (!shown)
            shown = present_shm(v, out);
        v->frames += shown;
        if (shown && v->rtt_samples) {
            uint32_t local = (uint32_t)(((int64_t)now_us() + v->clock_offset) / 1000);
            int32_t latency = (int32_t)(local - frame->stamp);
            if (latency >= 0 && latency < 10000) {
                v->latency_sum += latency;
                v->latency_count++;
                if ((uint64_t)latency > v->latency_max)
                    v->latency_max = latency;
            }
        }
        av_frame_unref(out);
    }
    av_frame_free(&out);
}

static void setup_window(struct viewer *v)
{
    v->display = wl_display_connect(NULL);
    if (!v->display)
        fail("no wayland display");
    struct wl_registry *registry = wl_display_get_registry(v->display);
    wl_registry_add_listener(registry, &registry_listener, v);
    wl_display_roundtrip(v->display);
    if (!v->compositor || !v->wm || !v->viewporter || !v->shm)
        fail("compositor lacks window support");
    if (v->dmabuf) {
        struct zwp_linux_dmabuf_feedback_v1 *feedback = zwp_linux_dmabuf_v1_get_default_feedback(v->dmabuf);
        zwp_linux_dmabuf_feedback_v1_add_listener(feedback, &feedback_listener, v);
        wl_display_roundtrip(v->display);
        zwp_linux_dmabuf_feedback_v1_destroy(feedback);
    }
    v->surface = wl_compositor_create_surface(v->compositor);
    v->viewport = wp_viewporter_get_viewport(v->viewporter, v->surface);
    v->xdg_surface = xdg_wm_base_get_xdg_surface(v->wm, v->surface);
    xdg_surface_add_listener(v->xdg_surface, &xdg_surface_listener, v);
    v->toplevel = xdg_surface_get_toplevel(v->xdg_surface);
    xdg_toplevel_add_listener(v->toplevel, &toplevel_listener, v);
    xdg_toplevel_set_title(v->toplevel, v->title);
    xdg_toplevel_set_app_id(v->toplevel, "sd-stream");
    wl_surface_commit(v->surface);
    while (!v->configured)
        if (wl_display_dispatch(v->display) < 0)
            fail("compositor gone");
    int width = (int)fmax(16, round(v->width * v->scale));
    int height = (int)fmax(16, round(v->height * v->scale));
    v->presenter = getenv("SD_NO_EGL") ? NULL : presenter_new(v->display, v->surface, width, height);
    if (v->presenter)
        presenter_clear(v->presenter, width, height);
    else
        present_blank(v);
    wl_display_roundtrip(v->display);
}

static void open_sockets(struct viewer *v)
{
    struct sockaddr_in address = {.sin_family = AF_INET};
    if (inet_pton(AF_INET, v->bind_ip, &address.sin_addr) != 1 || inet_pton(AF_INET, v->peer_ip, &v->peer) != 1)
        fail("bad address");
    for (int attempt = 0; attempt < 20; attempt++) {
        v->listener = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
        address.sin_port = 0;
        if (bind(v->listener, (struct sockaddr *)&address, sizeof address) < 0)
            fail("cannot bind %s", v->bind_ip);
        socklen_t length = sizeof address;
        getsockname(v->listener, (struct sockaddr *)&address, &length);
        v->video = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
        if (bind(v->video, (struct sockaddr *)&address, sizeof address) == 0) {
            int size = 8 * 1024 * 1024;
            setsockopt(v->video, SOL_SOCKET, SO_RCVBUF, &size, sizeof size);
            listen(v->listener, 2);
            v->port = ntohs(address.sin_port);
            return;
        }
        close(v->listener);
        close(v->video);
    }
    fail("no free port");
}

static bool token_matches(const char *expected, const uint8_t *given, uint32_t size)
{
    size_t length = strlen(expected);
    unsigned char difference = size != length;
    for (size_t i = 0; i < length; i++)
        difference |= (unsigned char)expected[i] ^ (i < size ? given[i] : 0);
    return difference == 0;
}

static void accept_sender(struct viewer *v)
{
    uint64_t deadline = now_us() + (uint64_t)(v->wait * 1e6);
    while (!stop_requested && now_us() < deadline) {
        struct pollfd fd = {v->listener, POLLIN, 0};
        int left = (int)((deadline - now_us()) / 1000);
        if (poll(&fd, 1, left > 0 ? left : 0) <= 0)
            continue;
        struct sockaddr_in remote;
        socklen_t length = sizeof remote;
        int client = accept4(v->listener, (struct sockaddr *)&remote, &length, SOCK_CLOEXEC);
        if (client < 0)
            continue;
        if (remote.sin_addr.s_addr != v->peer.s_addr) {
            close(client);
            continue;
        }
        uint64_t greeting = now_us() + 5000000;
        struct timeval timeout = {1, 0};
        setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout);
        struct sd_message_buffer inbox = {0};
        char kind = 0;
        const uint8_t *payload = NULL;
        uint32_t size = 0;
        int got = 0;
        while (got == 0 && !stop_requested && now_us() < greeting)
            got = read_message(client, &inbox, &kind, &payload, &size);
        if (got > 0 && kind == MSG_HELLO && token_matches(v->token, payload, size)) {
            free(inbox.data);
            struct timeval none = {0, 0}, limit = {2, 0};
            setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &none, sizeof none);
            setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof limit);
            int one = 1;
            setsockopt(client, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
            close(v->listener);
            v->listener = -1;
            v->control = client;
            return;
        }
        free(inbox.data);
        close(client);
    }
    if (stop_requested)
        exit(0);
    fail("no stream arrived");
}

static void receive_video(struct viewer *v)
{
    static uint8_t storage[RECV_BATCH][SD_DATAGRAM + 16];
    struct mmsghdr messages[RECV_BATCH];
    struct iovec vectors[RECV_BATCH];
    struct sockaddr_in sources[RECV_BATCH];
    while (true) {
        memset(messages, 0, sizeof messages);
        for (int i = 0; i < RECV_BATCH; i++) {
            vectors[i].iov_base = storage[i];
            vectors[i].iov_len = sizeof storage[i];
            messages[i].msg_hdr.msg_iov = &vectors[i];
            messages[i].msg_hdr.msg_iovlen = 1;
            messages[i].msg_hdr.msg_name = &sources[i];
            messages[i].msg_hdr.msg_namelen = sizeof sources[i];
        }
        int count = recvmmsg(v->video, messages, RECV_BATCH, MSG_DONTWAIT, NULL);
        if (count <= 0)
            return;
        uint64_t now = now_us();
        for (int i = 0; i < count; i++) {
            if (sources[i].sin_addr.s_addr != v->peer.s_addr)
                continue;
            v->bytes += messages[i].msg_len;
            struct assembled frame;
            int result = assembler_push(v->assembler, storage[i], messages[i].msg_len, &frame, now);
            if (result == 1)
                decode(v, &frame);
        }
        if (count < RECV_BATCH)
            return;
    }
}

static void handle_time(struct viewer *v, const uint8_t *payload, uint32_t size)
{
    if (size < 16)
        return;
    uint64_t sent = get_u32(payload) | (uint64_t)get_u32(payload + 4) << 32;
    uint64_t remote = get_u32(payload + 8) | (uint64_t)get_u32(payload + 12) << 32;
    uint64_t now = now_us();
    if (sent > now)
        return;
    uint64_t rtt = now - sent;
    int slot = v->rtt_samples % CLOCK_SAMPLES;
    v->sample_rtt[slot] = rtt;
    v->sample_offset[slot] = (int64_t)remote - (int64_t)(sent + rtt / 2);
    v->rtt_samples++;
    v->last_rtt = rtt;
    int count = v->rtt_samples < CLOCK_SAMPLES ? v->rtt_samples : CLOCK_SAMPLES;
    int best = 0;
    for (int i = 1; i < count; i++)
        if (v->sample_rtt[i] < v->sample_rtt[best])
            best = i;
    v->clock_offset = v->sample_offset[best];
}

static void maybe_ping(struct viewer *v)
{
    uint64_t now = now_us();
    if (now - v->ping_at < (v->rtt_samples < 5 ? 100000u : 1000000u))
        return;
    v->ping_at = now;
    uint8_t payload[8];
    put_u32(payload, (uint32_t)now);
    put_u32(payload + 4, (uint32_t)(now >> 32));
    control_send(v, MSG_TIME, payload, sizeof payload);
}

static void maybe_request_idr(struct viewer *v)
{
    uint64_t now = now_us();
    if (assembler_expire(v->assembler, now) && now - v->idr_at > IDR_RETRY_US) {
        v->idr_at = now;
        v->idr_requests++;
        control_send(v, MSG_IDR, NULL, 0);
    }
}

static void print_stats(struct viewer *v, uint64_t elapsed)
{
    uint64_t packets, recovered, lost;
    assembler_stats(v->assembler, &packets, &recovered, &lost);
    emit("stats", "\"frames\":%llu,\"bytes\":%llu,\"packets\":%llu,\"recovered\":%llu,\"lost\":%llu,\"idr\":%llu,"
                  "\"decodeMs\":%.2f,\"latencyMs\":%.1f,\"latencyMaxMs\":%llu,\"rttMs\":%.2f,"
                  "\"zeroCopy\":%s,\"hardware\":%s,\"seconds\":%.2f",
         (unsigned long long)v->frames, (unsigned long long)v->bytes, (unsigned long long)packets, (unsigned long long)recovered,
         (unsigned long long)lost, (unsigned long long)v->idr_requests, v->frames ? v->decode_us / 1000.0 / v->frames : 0.0,
         v->latency_count ? (double)v->latency_sum / v->latency_count : 0.0, (unsigned long long)v->latency_max, v->last_rtt / 1000.0,
         v->zero_copy ? "true" : "false", v->hardware ? "true" : "false", elapsed / 1e6);
    v->frames = v->bytes = v->decode_us = v->idr_requests = v->zero_copy = 0;
    v->latency_sum = v->latency_count = v->latency_max = 0;
}

int run_viewer(int argc, char **argv)
{
    static struct option options[] = {
        {"bind", required_argument, 0, 'b'},  {"peer", required_argument, 0, 'p'},  {"token", required_argument, 0, 't'},
        {"title", required_argument, 0, 'T'}, {"width", required_argument, 0, 'w'}, {"height", required_argument, 0, 'h'},
        {"scale", required_argument, 0, 's'}, {"wait", required_argument, 0, 'W'},  {0, 0, 0, 0},
    };
    struct viewer v = {.title = "Window", .width = 1280, .height = 800, .scale = 1.0, .wait = 30.0, .control = -1, .listener = -1};
    int option;
    while ((option = getopt_long(argc, argv, "", options, NULL)) != -1) {
        switch (option) {
        case 'b': v.bind_ip = optarg; break;
        case 'p': v.peer_ip = optarg; break;
        case 't': v.token = optarg; break;
        case 'T': v.title = optarg; break;
        case 'w': v.width = atoi(optarg); break;
        case 'h': v.height = atoi(optarg); break;
        case 's': v.scale = atof(optarg); break;
        case 'W': v.wait = atof(optarg); break;
        default: fail("bad arguments");
        }
    }
    if (!v.bind_ip || !v.peer_ip || !v.token || strlen(v.token) < 16 || v.width < 1 || v.height < 1 || !(v.scale > 0))
        fail("bad arguments");
    signal(SIGTERM, on_signal);
    signal(SIGINT, on_signal);
    signal(SIGPIPE, SIG_IGN);
    open_sockets(&v);
    emit("port", "\"port\":%d", v.port);
    accept_sender(&v);
    setup_window(&v);
    open_decoder(&v);
    v.assembler = assembler_new();
    struct sd_message_buffer inbox = {0};
    uint64_t last_stats = now_us();
    while (!v.closed && !stop_requested) {
        while (wl_display_prepare_read(v.display) != 0)
            wl_display_dispatch_pending(v.display);
        wl_display_flush(v.display);
        struct pollfd fds[3] = {{wl_display_get_fd(v.display), POLLIN, 0}, {v.control, POLLIN, 0}, {v.video, POLLIN, 0}};
        int ready = poll(fds, 3, 50);
        if (ready > 0 && fds[0].revents & POLLIN)
            wl_display_read_events(v.display);
        else
            wl_display_cancel_read(v.display);
        if (wl_display_dispatch_pending(v.display) < 0)
            fail("compositor gone");
        if (ready > 0 && fds[2].revents & POLLIN)
            receive_video(&v);
        if (ready > 0 && fds[1].revents & (POLLIN | POLLHUP | POLLERR)) {
            char kind;
            const uint8_t *payload;
            uint32_t size;
            int got = read_message(v.control, &inbox, &kind, &payload, &size);
            if (got < 0)
                break;
            while (got > 0) {
                if (kind == MSG_TIME)
                    handle_time(&v, payload, size);
                consume_message(&inbox);
                got = pending_message(&inbox, &kind, &payload, &size);
            }
        }
        maybe_request_idr(&v);
        maybe_ping(&v);
        uint64_t now = now_us();
        if (v.resize_at && now >= v.resize_at) {
            emit("resize", "\"width\":%d,\"height\":%d", v.resize_width, v.resize_height);
            v.resize_at = 0;
        }
        if (now - last_stats >= STATS_US) {
            print_stats(&v, now - last_stats);
            last_stats = now;
        }
    }
    fflush(stdout);
    _exit(0);
}
