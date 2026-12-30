#ifndef SD_ENCODE_H
#define SD_ENCODE_H

#include <stdbool.h>
#include <stdint.h>

#include <libavcodec/avcodec.h>

struct wl_buffer;
struct zwp_linux_dmabuf_v1;

#define CAPTURE_BUFFERS 3

struct capture_buffer {
    struct gbm_bo *bo;
    int planes;
    int fds[4];
    uint32_t strides[4];
    uint32_t offsets[4];
    uint64_t modifier;
    struct wl_buffer *wl;
    bool damaged_once;
    AVFrame *mapped;
    unsigned image_texture;
    void *image;
};

struct encoder;

typedef int (*packet_sink)(void *context, const AVPacket *packet);

struct encoder *encoder_new(const char *render_node, int fps, int bitrate_kbps);
const char *encoder_name(struct encoder *e);
bool encoder_wants_linear(struct encoder *e);
int encoder_setup(struct encoder *e, int width, int height, uint32_t fourcc, const uint64_t *modifiers, int count,
                  struct zwp_linux_dmabuf_v1 *dmabuf, struct capture_buffer *buffers);
void encoder_release(struct encoder *e, struct capture_buffer *buffers);
int encoder_encode(struct encoder *e, struct capture_buffer *buffer, bool idr, packet_sink sink, void *context);
void encoder_free(struct encoder *e);

#endif
