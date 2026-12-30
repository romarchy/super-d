#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl3.h>
#include <GLES2/gl2ext.h>
#include <drm_fourcc.h>
#include <gbm.h>
#include <xf86drm.h>

typedef struct CUctx_st *CUcontext;
typedef struct CUstream_st *CUstream;
typedef void *CUarray;
typedef struct {
    size_t Width, Height, Depth;
    int Format;
    unsigned NumChannels, Flags;
} CUDA_ARRAY3D_DESCRIPTOR;
#define CUDA_VERSION 12000
#include <libavfilter/avfilter.h>
#include <libavfilter/buffersink.h>
#include <libavfilter/buffersrc.h>
#include <libavutil/hwcontext.h>
#include <libavutil/hwcontext_cuda.h>
#include <libavutil/hwcontext_drm.h>
#include <libavutil/opt.h>
#include <libswscale/swscale.h>

#include "encode.h"
#include "linux-dmabuf-v1-client.h"
#include "sd.h"

typedef int CUresult;
typedef void *CUgraphicsResource;
typedef unsigned long long CUdeviceptr;

typedef struct {
    size_t srcXInBytes, srcY;
    int srcMemoryType;
    const void *srcHost;
    CUdeviceptr srcDevice;
    CUarray srcArray;
    size_t srcPitch;
    size_t dstXInBytes, dstY;
    int dstMemoryType;
    void *dstHost;
    CUdeviceptr dstDevice;
    CUarray dstArray;
    size_t dstPitch;
    size_t WidthInBytes, Height;
} CudaCopy;

struct cuda {
    void *library;
    CUresult (*register_image)(CUgraphicsResource *, GLuint, GLenum, unsigned);
    CUresult (*unregister)(CUgraphicsResource);
    CUresult (*map)(unsigned, CUgraphicsResource *, CUstream);
    CUresult (*unmap)(unsigned, CUgraphicsResource *, CUstream);
    CUresult (*mapped_array)(CUarray *, CUgraphicsResource, unsigned, unsigned);
    CUresult (*copy)(const CudaCopy *);
    CUresult (*push)(CUcontext);
    CUresult (*pop)(CUcontext *);
};

enum backend { BACKEND_VAAPI, BACKEND_NVENC, BACKEND_SOFTWARE };

struct encoder {
    enum backend backend;
    char render_node[64];
    int render_fd;
    int fps;
    int bitrate_kbps;
    struct gbm_device *gbm;
    AVBufferRef *drm_device;
    AVBufferRef *device;
    AVBufferRef *drm_frames;
    AVBufferRef *frames;
    AVFilterGraph *graph;
    AVFilterContext *source;
    AVFilterContext *sink;
    AVCodecContext *codec;
    int width, height, encode_width, encode_height;
    uint32_t fourcc;
    int64_t first_pts;
    struct cuda cuda;
    EGLDisplay egl;
    EGLContext context;
    PFNGLEGLIMAGETARGETTEXTURE2DOESPROC image_target;
    GLuint target_texture;
    GLuint read_fbo, draw_fbo;
    CUgraphicsResource resource;
    struct SwsContext *sws;
    uint8_t *rgb;
};

static const char *backend_names[] = {"h264_vaapi", "h264_nvenc", "libx264"};

const char *encoder_name(struct encoder *e)
{
    return backend_names[e->backend];
}

bool encoder_wants_linear(struct encoder *e)
{
    return e->backend == BACKEND_VAAPI;
}

static bool load_cuda(struct cuda *c)
{
    c->library = dlopen("libcuda.so.1", RTLD_NOW | RTLD_LOCAL);
    if (!c->library)
        return false;
    c->register_image = dlsym(c->library, "cuGraphicsGLRegisterImage");
    c->unregister = dlsym(c->library, "cuGraphicsUnregisterResource");
    c->map = dlsym(c->library, "cuGraphicsMapResources");
    c->unmap = dlsym(c->library, "cuGraphicsUnmapResources");
    c->mapped_array = dlsym(c->library, "cuGraphicsSubResourceGetMappedArray");
    c->copy = dlsym(c->library, "cuMemcpy2D_v2");
    c->push = dlsym(c->library, "cuCtxPushCurrent_v2");
    c->pop = dlsym(c->library, "cuCtxPopCurrent_v2");
    return c->register_image && c->unregister && c->map && c->unmap && c->mapped_array && c->copy && c->push && c->pop;
}

static bool setup_egl(struct encoder *e)
{
    PFNEGLGETPLATFORMDISPLAYEXTPROC get_display = (void *)eglGetProcAddress("eglGetPlatformDisplayEXT");
    if (!get_display)
        return false;
    e->egl = get_display(EGL_PLATFORM_GBM_KHR, e->gbm, NULL);
    if (e->egl == EGL_NO_DISPLAY || !eglInitialize(e->egl, NULL, NULL))
        return false;
    if (!eglBindAPI(EGL_OPENGL_ES_API))
        return false;
    EGLint attributes[] = {EGL_CONTEXT_MAJOR_VERSION, 3, EGL_NONE};
    e->context = eglCreateContext(e->egl, EGL_NO_CONFIG_KHR, EGL_NO_CONTEXT, attributes);
    if (e->context == EGL_NO_CONTEXT || !eglMakeCurrent(e->egl, EGL_NO_SURFACE, EGL_NO_SURFACE, e->context))
        return false;
    e->image_target = (void *)eglGetProcAddress("glEGLImageTargetTexture2DOES");
    return e->image_target != NULL;
}

struct encoder *encoder_new(const char *render_node, int fps, int bitrate_kbps)
{
    struct encoder *e = calloc(1, sizeof *e);
    snprintf(e->render_node, sizeof e->render_node, "%s", render_node);
    e->fps = fps;
    e->bitrate_kbps = bitrate_kbps;
    e->render_fd = open(render_node, O_RDWR | O_CLOEXEC);
    if (e->render_fd < 0)
        fail("cannot open %s", render_node);
    drmVersionPtr version = drmGetVersion(e->render_fd);
    bool nvidia = version && strstr(version->name, "nvidia");
    drmFreeVersion(version);
    const char *forced = getenv("SD_ENCODER");
    if (forced)
        nvidia = strcmp(forced, "nvenc") == 0;
    e->backend = forced && strcmp(forced, "software") == 0 ? BACKEND_SOFTWARE : nvidia ? BACKEND_NVENC : BACKEND_VAAPI;
    e->gbm = gbm_create_device(e->render_fd);
    if (!e->gbm)
        fail("gbm unavailable on %s", render_node);
    if (e->backend == BACKEND_VAAPI) {
        if (av_hwdevice_ctx_create(&e->drm_device, AV_HWDEVICE_TYPE_DRM, render_node, NULL, 0) < 0)
            fail("drm device unavailable");
        if (av_hwdevice_ctx_create_derived(&e->device, AV_HWDEVICE_TYPE_VAAPI, e->drm_device, 0) < 0)
            fail("vaapi unavailable on %s", render_node);
    } else {
        if (e->backend == BACKEND_NVENC &&
            (!load_cuda(&e->cuda) || av_hwdevice_ctx_create(&e->device, AV_HWDEVICE_TYPE_CUDA, NULL, NULL, 0) < 0)) {
            warn("cuda unavailable, encoding with libx264");
            e->backend = BACKEND_SOFTWARE;
        }
        if (!setup_egl(e))
            fail("egl unavailable");
    }
    return e;
}

static int64_t bitrate(struct encoder *e)
{
    if (e->bitrate_kbps > 0)
        return (int64_t)e->bitrate_kbps * 1000;
    int64_t bits = (int64_t)e->encode_width * e->encode_height * e->fps / 10;
    if (bits < 6000000)
        bits = 6000000;
    if (bits > 60000000)
        bits = 60000000;
    return bits;
}

static void free_descriptor(void *opaque, uint8_t *data)
{
    av_free(data);
}

static AVFrame *map_vaapi(struct encoder *e, struct capture_buffer *b)
{
    AVDRMFrameDescriptor *desc = av_mallocz(sizeof *desc);
    desc->nb_objects = 1;
    desc->objects[0].fd = b->fds[0];
    desc->objects[0].size = lseek(b->fds[0], 0, SEEK_END);
    desc->objects[0].format_modifier = b->modifier;
    desc->nb_layers = 1;
    desc->layers[0].format = e->fourcc;
    desc->layers[0].nb_planes = b->planes;
    for (int i = 0; i < b->planes; i++) {
        desc->layers[0].planes[i].object_index = 0;
        desc->layers[0].planes[i].offset = b->offsets[i];
        desc->layers[0].planes[i].pitch = b->strides[i];
    }
    AVFrame *source = av_frame_alloc();
    source->format = AV_PIX_FMT_DRM_PRIME;
    source->width = e->width;
    source->height = e->height;
    source->data[0] = (uint8_t *)desc;
    source->buf[0] = av_buffer_create((uint8_t *)desc, sizeof *desc, free_descriptor, NULL, 0);
    source->hw_frames_ctx = av_buffer_ref(e->drm_frames);
    AVFrame *mapped = av_frame_alloc();
    mapped->format = AV_PIX_FMT_VAAPI;
    mapped->hw_frames_ctx = av_buffer_ref(e->frames);
    int result = av_hwframe_map(mapped, source, AV_HWFRAME_MAP_READ);
    av_frame_free(&source);
    if (result < 0) {
        av_frame_free(&mapped);
        return NULL;
    }
    return mapped;
}

static int setup_filter(struct encoder *e)
{
    e->graph = avfilter_graph_alloc();
    e->source = avfilter_graph_alloc_filter(e->graph, avfilter_get_by_name("buffer"), "in");
    AVBufferSrcParameters *params = av_buffersrc_parameters_alloc();
    params->format = AV_PIX_FMT_VAAPI;
    params->width = e->width;
    params->height = e->height;
    params->time_base = (AVRational){1, 1000};
    params->sample_aspect_ratio = (AVRational){1, 1};
    params->hw_frames_ctx = e->frames;
    av_buffersrc_parameters_set(e->source, params);
    av_free(params);
    if (avfilter_init_str(e->source, NULL) < 0)
        return -1;
    char args[128];
    snprintf(args, sizeof args, "w=%d:h=%d:format=nv12:out_range=tv", e->encode_width, e->encode_height);
    AVFilterContext *scale = NULL;
    if (avfilter_graph_create_filter(&scale, avfilter_get_by_name("scale_vaapi"), "scale", args, NULL, e->graph) < 0)
        return -1;
    if (avfilter_graph_create_filter(&e->sink, avfilter_get_by_name("buffersink"), "out", NULL, NULL, e->graph) < 0)
        return -1;
    if (avfilter_link(e->source, 0, scale, 0) < 0 || avfilter_link(scale, 0, e->sink, 0) < 0)
        return -1;
    return avfilter_graph_config(e->graph, NULL);
}

static int open_codec(struct encoder *e, AVBufferRef *frames)
{
    const AVCodec *codec = avcodec_find_encoder_by_name(encoder_name(e));
    if (!codec)
        return -1;
    AVCodecContext *c = avcodec_alloc_context3(codec);
    c->width = e->encode_width;
    c->height = e->encode_height;
    c->time_base = (AVRational){1, 1000};
    c->framerate = (AVRational){e->fps, 1};
    c->pix_fmt = e->backend == BACKEND_VAAPI ? AV_PIX_FMT_VAAPI
               : e->backend == BACKEND_NVENC ? AV_PIX_FMT_CUDA
                                             : AV_PIX_FMT_YUV420P;
    if (frames)
        c->hw_frames_ctx = av_buffer_ref(frames);
    c->gop_size = 100000;
    c->max_b_frames = 0;
    c->bit_rate = bitrate(e);
    c->rc_max_rate = c->bit_rate;
    c->rc_buffer_size = (int)(c->bit_rate / e->fps * 2);
    c->flags |= AV_CODEC_FLAG_LOW_DELAY;
    c->color_range = AVCOL_RANGE_MPEG;
    c->colorspace = AVCOL_SPC_BT709;
    c->color_primaries = AVCOL_PRI_BT709;
    c->color_trc = AVCOL_TRC_BT709;
    AVDictionary *options = NULL;
    if (e->backend == BACKEND_VAAPI) {
        av_dict_set(&options, "async_depth", "1", 0);
        av_dict_set(&options, "rc_mode", "VBR", 0);
        av_dict_set(&options, "idr_interval", "2147483647", 0);
        av_dict_set(&options, "sei", "0", 0);
    } else if (e->backend == BACKEND_SOFTWARE) {
        av_dict_set(&options, "preset", "ultrafast", 0);
        av_dict_set(&options, "tune", "zerolatency", 0);
        av_dict_set(&options, "forced-idr", "1", 0);
    } else {
        av_dict_set(&options, "preset", "p1", 0);
        av_dict_set(&options, "tune", "ull", 0);
        av_dict_set(&options, "zerolatency", "1", 0);
        av_dict_set(&options, "delay", "0", 0);
        av_dict_set(&options, "forced-idr", "1", 0);
        av_dict_set(&options, "rc", "vbr", 0);
    }
    int result = avcodec_open2(c, codec, &options);
    av_dict_free(&options);
    if (result < 0) {
        avcodec_free_context(&c);
        return -1;
    }
    e->codec = c;
    e->first_pts = -1;
    return 0;
}

static void reset_pipeline(struct encoder *e)
{
    if (e->codec)
        avcodec_free_context(&e->codec);
    if (e->graph)
        avfilter_graph_free(&e->graph);
    e->source = e->sink = NULL;
    av_buffer_unref(&e->frames);
    av_buffer_unref(&e->drm_frames);
    if (e->sws) {
        sws_freeContext(e->sws);
        e->sws = NULL;
    }
    free(e->rgb);
    e->rgb = NULL;
    if (e->backend != BACKEND_VAAPI) {
        if (e->resource) {
            e->cuda.unregister(e->resource);
            e->resource = NULL;
        }
        if (e->target_texture)
            glDeleteTextures(1, &e->target_texture);
        if (e->read_fbo)
            glDeleteFramebuffers(1, &e->read_fbo);
        if (e->draw_fbo)
            glDeleteFramebuffers(1, &e->draw_fbo);
        e->target_texture = e->read_fbo = e->draw_fbo = 0;
    }
}

void encoder_release(struct encoder *e, struct capture_buffer *buffers)
{
    for (int i = 0; i < CAPTURE_BUFFERS; i++) {
        struct capture_buffer *b = &buffers[i];
        if (b->mapped)
            av_frame_free(&b->mapped);
        if (b->image_texture)
            glDeleteTextures(1, &b->image_texture);
        if (b->image)
            eglDestroyImage(e->egl, b->image);
        if (b->wl)
            wl_buffer_destroy(b->wl);
        for (int p = 0; p < b->planes; p++)
            if (b->fds[p] >= 0)
                close(b->fds[p]);
        if (b->bo)
            gbm_bo_destroy(b->bo);
        memset(b, 0, sizeof *b);
    }
    reset_pipeline(e);
}

static bool import_egl(struct encoder *e, struct capture_buffer *b)
{
    EGLAttrib attributes[64];
    int n = 0;
    attributes[n++] = EGL_WIDTH;
    attributes[n++] = e->width;
    attributes[n++] = EGL_HEIGHT;
    attributes[n++] = e->height;
    attributes[n++] = EGL_LINUX_DRM_FOURCC_EXT;
    attributes[n++] = e->fourcc;
    static const EGLAttrib keys[4][5] = {
        {EGL_DMA_BUF_PLANE0_FD_EXT, EGL_DMA_BUF_PLANE0_OFFSET_EXT, EGL_DMA_BUF_PLANE0_PITCH_EXT,
         EGL_DMA_BUF_PLANE0_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE0_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE1_FD_EXT, EGL_DMA_BUF_PLANE1_OFFSET_EXT, EGL_DMA_BUF_PLANE1_PITCH_EXT,
         EGL_DMA_BUF_PLANE1_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE1_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE2_FD_EXT, EGL_DMA_BUF_PLANE2_OFFSET_EXT, EGL_DMA_BUF_PLANE2_PITCH_EXT,
         EGL_DMA_BUF_PLANE2_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE2_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE3_FD_EXT, EGL_DMA_BUF_PLANE3_OFFSET_EXT, EGL_DMA_BUF_PLANE3_PITCH_EXT,
         EGL_DMA_BUF_PLANE3_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE3_MODIFIER_HI_EXT},
    };
    for (int p = 0; p < b->planes; p++) {
        attributes[n++] = keys[p][0];
        attributes[n++] = b->fds[p];
        attributes[n++] = keys[p][1];
        attributes[n++] = b->offsets[p];
        attributes[n++] = keys[p][2];
        attributes[n++] = b->strides[p];
        if (b->modifier != DRM_FORMAT_MOD_INVALID) {
            attributes[n++] = keys[p][3];
            attributes[n++] = (EGLAttrib)(b->modifier & 0xffffffff);
            attributes[n++] = keys[p][4];
            attributes[n++] = (EGLAttrib)(b->modifier >> 32);
        }
    }
    attributes[n] = EGL_NONE;
    b->image = eglCreateImage(e->egl, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, NULL, attributes);
    if (b->image == EGL_NO_IMAGE)
        return false;
    glGenTextures(1, &b->image_texture);
    glBindTexture(GL_TEXTURE_2D, b->image_texture);
    e->image_target(GL_TEXTURE_2D, b->image);
    return glGetError() == GL_NO_ERROR;
}

static void setup_target(struct encoder *e)
{
    glGenTextures(1, &e->target_texture);
    glBindTexture(GL_TEXTURE_2D, e->target_texture);
    glTexStorage2D(GL_TEXTURE_2D, 1, GL_RGBA8, e->encode_width, e->encode_height);
    glGenFramebuffers(1, &e->read_fbo);
    glGenFramebuffers(1, &e->draw_fbo);
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, e->draw_fbo);
    glFramebufferTexture2D(GL_DRAW_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, e->target_texture, 0);
}

static int setup_software(struct encoder *e)
{
    setup_target(e);
    e->rgb = malloc((size_t)e->encode_width * e->encode_height * 4);
    e->sws = sws_getContext(e->encode_width, e->encode_height, AV_PIX_FMT_RGB0, e->encode_width, e->encode_height,
                            AV_PIX_FMT_YUV420P, SWS_FAST_BILINEAR, NULL, NULL, NULL);
    if (!e->rgb || !e->sws)
        return -1;
    sws_setColorspaceDetails(e->sws, sws_getCoefficients(SWS_CS_ITU709), 1, sws_getCoefficients(SWS_CS_ITU709), 0, 0,
                             1 << 16, 1 << 16);
    return 0;
}

static int setup_nvenc_frames(struct encoder *e)
{
    setup_target(e);
    AVCUDADeviceContext *cuda = ((AVHWDeviceContext *)e->device->data)->hwctx;
    CUcontext ignored;
    e->cuda.push(cuda->cuda_ctx);
    CUresult result = e->cuda.register_image(&e->resource, e->target_texture, GL_TEXTURE_2D, 0);
    e->cuda.pop(&ignored);
    if (result != 0) {
        e->resource = NULL;
        return -1;
    }
    e->frames = av_hwframe_ctx_alloc(e->device);
    AVHWFramesContext *frames = (AVHWFramesContext *)e->frames->data;
    frames->format = AV_PIX_FMT_CUDA;
    frames->sw_format = AV_PIX_FMT_RGB0;
    frames->width = e->encode_width;
    frames->height = e->encode_height;
    frames->initial_pool_size = 0;
    return av_hwframe_ctx_init(e->frames);
}

int encoder_setup(struct encoder *e, int width, int height, uint32_t fourcc, const uint64_t *modifiers, int count,
                  struct zwp_linux_dmabuf_v1 *dmabuf, struct capture_buffer *buffers)
{
    encoder_release(e, buffers);
    e->width = width;
    e->height = height;
    e->encode_width = width & ~1;
    e->encode_height = height & ~1;
    e->fourcc = fourcc;
    if (e->encode_width < 16 || e->encode_height < 16)
        return -1;
    if (count == 1 && modifiers[0] == DRM_FORMAT_MOD_INVALID)
        count = 0;
    for (int i = 0; i < CAPTURE_BUFFERS; i++) {
        struct capture_buffer *b = &buffers[i];
        for (int p = 0; p < 4; p++)
            b->fds[p] = -1;
        b->bo = count > 0 ? gbm_bo_create_with_modifiers2(e->gbm, width, height, fourcc, modifiers, count, GBM_BO_USE_RENDERING)
                          : gbm_bo_create(e->gbm, width, height, fourcc, GBM_BO_USE_RENDERING | GBM_BO_USE_LINEAR);
        if (!b->bo)
            return -1;
        b->planes = gbm_bo_get_plane_count(b->bo);
        b->modifier = gbm_bo_get_modifier(b->bo);
        struct zwp_linux_buffer_params_v1 *params = zwp_linux_dmabuf_v1_create_params(dmabuf);
        for (int p = 0; p < b->planes; p++) {
            b->fds[p] = gbm_bo_get_fd_for_plane(b->bo, p);
            b->strides[p] = gbm_bo_get_stride_for_plane(b->bo, p);
            b->offsets[p] = gbm_bo_get_offset(b->bo, p);
            if (b->fds[p] < 0)
                return -1;
            zwp_linux_buffer_params_v1_add(params, b->fds[p], p, b->offsets[p], b->strides[p],
                                           (uint32_t)(b->modifier >> 32), (uint32_t)b->modifier);
        }
        b->wl = zwp_linux_buffer_params_v1_create_immed(params, width, height, fourcc, 0);
        zwp_linux_buffer_params_v1_destroy(params);
    }
    if (e->backend == BACKEND_VAAPI) {
        e->drm_frames = av_hwframe_ctx_alloc(e->drm_device);
        AVHWFramesContext *drm = (AVHWFramesContext *)e->drm_frames->data;
        drm->format = AV_PIX_FMT_DRM_PRIME;
        drm->sw_format = fourcc == DRM_FORMAT_XBGR8888 || fourcc == DRM_FORMAT_ABGR8888 ? AV_PIX_FMT_RGB0 : AV_PIX_FMT_BGR0;
        drm->width = width;
        drm->height = height;
        if (av_hwframe_ctx_init(e->drm_frames) < 0)
            return -1;
        if (av_hwframe_ctx_create_derived(&e->frames, AV_PIX_FMT_VAAPI, e->device, e->drm_frames,
                                          AV_HWFRAME_MAP_READ | AV_HWFRAME_MAP_DIRECT) < 0)
            return -1;
        for (int i = 0; i < CAPTURE_BUFFERS; i++)
            if (!(buffers[i].mapped = map_vaapi(e, &buffers[i])))
                return -1;
        if (setup_filter(e) < 0)
            return -1;
        return open_codec(e, av_buffersink_get_hw_frames_ctx(e->sink));
    }
    for (int i = 0; i < CAPTURE_BUFFERS; i++)
        if (!import_egl(e, &buffers[i]))
            return -1;
    if (e->backend == BACKEND_NVENC) {
        if (setup_nvenc_frames(e) == 0 && open_codec(e, e->frames) == 0)
            return 0;
        warn("h264_nvenc unavailable, encoding with libx264");
        reset_pipeline(e);
        e->backend = BACKEND_SOFTWARE;
    }
    if (setup_software(e) < 0)
        return -1;
    return open_codec(e, NULL);
}

static int drain(struct encoder *e, packet_sink sink, void *context)
{
    AVPacket *packet = av_packet_alloc();
    int result = 0;
    while (true) {
        int got = avcodec_receive_packet(e->codec, packet);
        if (got == AVERROR(EAGAIN) || got == AVERROR_EOF)
            break;
        if (got < 0) {
            result = -1;
            break;
        }
        result = sink(context, packet);
        av_packet_unref(packet);
        if (result < 0)
            break;
    }
    av_packet_free(&packet);
    return result;
}

static int64_t next_pts(struct encoder *e)
{
    int64_t now = (int64_t)(now_us() / 1000);
    if (e->first_pts < 0)
        e->first_pts = now;
    return now - e->first_pts;
}

static void blit(struct encoder *e, struct capture_buffer *b)
{
    glBindFramebuffer(GL_READ_FRAMEBUFFER, e->read_fbo);
    glFramebufferTexture2D(GL_READ_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, b->image_texture, 0);
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, e->draw_fbo);
    glBlitFramebuffer(0, 0, e->encode_width, e->encode_height, 0, 0, e->encode_width, e->encode_height,
                      GL_COLOR_BUFFER_BIT, GL_NEAREST);
}

static AVFrame *copy_software(struct encoder *e, struct capture_buffer *b)
{
    blit(e, b);
    glBindFramebuffer(GL_READ_FRAMEBUFFER, e->draw_fbo);
    glPixelStorei(GL_PACK_ALIGNMENT, 4);
    glReadPixels(0, 0, e->encode_width, e->encode_height, GL_RGBA, GL_UNSIGNED_BYTE, e->rgb);
    if (glGetError() != GL_NO_ERROR)
        return NULL;
    AVFrame *frame = av_frame_alloc();
    frame->format = AV_PIX_FMT_YUV420P;
    frame->width = e->encode_width;
    frame->height = e->encode_height;
    if (av_frame_get_buffer(frame, 0) < 0) {
        av_frame_free(&frame);
        return NULL;
    }
    const uint8_t *source[1] = {e->rgb};
    int stride[1] = {e->encode_width * 4};
    sws_scale(e->sws, source, stride, 0, e->encode_height, frame->data, frame->linesize);
    return frame;
}

static AVFrame *copy_nvenc(struct encoder *e, struct capture_buffer *b)
{
    blit(e, b);
    AVFrame *frame = av_frame_alloc();
    if (av_hwframe_get_buffer(e->frames, frame, 0) < 0) {
        av_frame_free(&frame);
        return NULL;
    }
    AVCUDADeviceContext *cuda = ((AVHWDeviceContext *)e->device->data)->hwctx;
    CUcontext ignored;
    e->cuda.push(cuda->cuda_ctx);
    CUarray array = NULL;
    bool ok = e->cuda.map(1, &e->resource, 0) == 0;
    if (ok && e->cuda.mapped_array(&array, e->resource, 0, 0) == 0) {
        CudaCopy copy = {0};
        copy.srcMemoryType = 3;
        copy.srcArray = array;
        copy.dstMemoryType = 2;
        copy.dstDevice = (CUdeviceptr)frame->data[0];
        copy.dstPitch = frame->linesize[0];
        copy.WidthInBytes = (size_t)e->encode_width * 4;
        copy.Height = e->encode_height;
        ok = e->cuda.copy(&copy) == 0;
    } else {
        ok = false;
    }
    e->cuda.unmap(1, &e->resource, 0);
    e->cuda.pop(&ignored);
    if (!ok)
        av_frame_free(&frame);
    return frame;
}

int encoder_encode(struct encoder *e, struct capture_buffer *b, bool idr, packet_sink sink, void *context)
{
    AVFrame *frame = NULL;
    if (e->backend == BACKEND_VAAPI) {
        AVFrame *input = av_frame_clone(b->mapped);
        input->pts = next_pts(e);
        if (av_buffersrc_add_frame(e->source, input) < 0) {
            av_frame_free(&input);
            return -1;
        }
        av_frame_free(&input);
        frame = av_frame_alloc();
        if (av_buffersink_get_frame(e->sink, frame) < 0) {
            av_frame_free(&frame);
            return -1;
        }
    } else {
        frame = e->backend == BACKEND_NVENC ? copy_nvenc(e, b) : copy_software(e, b);
        if (!frame)
            return -1;
        frame->pts = next_pts(e);
    }
    frame->pict_type = idr ? AV_PICTURE_TYPE_I : AV_PICTURE_TYPE_NONE;
    if (idr)
        frame->flags |= AV_FRAME_FLAG_KEY;
    frame->color_range = AVCOL_RANGE_MPEG;
    frame->colorspace = AVCOL_SPC_BT709;
    int result = avcodec_send_frame(e->codec, frame);
    av_frame_free(&frame);
    if (result < 0)
        return -1;
    return drain(e, sink, context);
}

void encoder_free(struct encoder *e)
{
    if (!e)
        return;
    reset_pipeline(e);
    av_buffer_unref(&e->device);
    av_buffer_unref(&e->drm_device);
    if (e->egl != EGL_NO_DISPLAY && e->egl) {
        eglMakeCurrent(e->egl, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        eglTerminate(e->egl);
    }
    if (e->gbm)
        gbm_device_destroy(e->gbm);
    if (e->render_fd >= 0)
        close(e->render_fd);
    free(e);
}
