#define _GNU_SOURCE
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <GLES2/gl2ext.h>
#include <drm_fourcc.h>
#include <libavutil/frame.h>
#include <libavutil/hwcontext.h>
#include <libavutil/hwcontext_vaapi.h>
#include <va/va.h>
#include <va/va_drmcommon.h>
#include <wayland-egl.h>

#include "present.h"

#define IMAGES 32
#define HELD 3

struct image {
    VASurfaceID surface;
    void *frames;
    int width, height;
    bool external;
    EGLImage images[2];
    GLuint textures[2];
};

struct presenter {
    EGLDisplay display;
    EGLContext context;
    EGLSurface surface;
    struct wl_egl_window *window;
    int width, height;
    PFNGLEGLIMAGETARGETTEXTURE2DOESPROC image_target;
    GLuint external_program, plain_program, planar_program;
    GLuint upload_texture;
    struct image images[IMAGES];
    AVFrame *held[HELD];
    int held_next;
};

static const char *vertex_source =
    "attribute vec2 position;\n"
    "varying vec2 coordinate;\n"
    "void main() {\n"
    "  coordinate = vec2((position.x + 1.0) * 0.5, (1.0 - position.y) * 0.5);\n"
    "  gl_Position = vec4(position, 0.0, 1.0);\n"
    "}\n";

static const char *external_source =
    "#extension GL_OES_EGL_image_external : require\n"
    "precision mediump float;\n"
    "uniform samplerExternalOES picture;\n"
    "varying vec2 coordinate;\n"
    "void main() { gl_FragColor = vec4(texture2D(picture, coordinate).rgb, 1.0); }\n";

static const char *planar_source =
    "precision mediump float;\n"
    "uniform sampler2D luma;\n"
    "uniform sampler2D chroma;\n"
    "uniform mat3 matrix;\n"
    "uniform vec3 offset;\n"
    "varying vec2 coordinate;\n"
    "void main() {\n"
    "  vec3 yuv = vec3(texture2D(luma, coordinate).r, texture2D(chroma, coordinate).rg) - offset;\n"
    "  gl_FragColor = vec4(clamp(matrix * yuv, 0.0, 1.0), 1.0);\n"
    "}\n";

static const char *plain_source =
    "precision mediump float;\n"
    "uniform sampler2D picture;\n"
    "varying vec2 coordinate;\n"
    "void main() { gl_FragColor = vec4(texture2D(picture, coordinate).rgb, 1.0); }\n";

static GLuint compile(GLenum kind, const char *source)
{
    GLuint shader = glCreateShader(kind);
    glShaderSource(shader, 1, &source, NULL);
    glCompileShader(shader);
    GLint ok = 0;
    glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    return ok ? shader : 0;
}

static GLuint link_program(const char *fragment)
{
    GLuint vertex = compile(GL_VERTEX_SHADER, vertex_source);
    GLuint pixel = compile(GL_FRAGMENT_SHADER, fragment);
    if (!vertex || !pixel)
        return 0;
    GLuint program = glCreateProgram();
    glAttachShader(program, vertex);
    glAttachShader(program, pixel);
    glBindAttribLocation(program, 0, "position");
    glLinkProgram(program);
    GLint ok = 0;
    glGetProgramiv(program, GL_LINK_STATUS, &ok);
    glDeleteShader(vertex);
    glDeleteShader(pixel);
    return ok ? program : 0;
}

struct presenter *presenter_new(struct wl_display *display, struct wl_surface *surface, int width, int height)
{
    struct presenter *p = calloc(1, sizeof *p);
    PFNEGLGETPLATFORMDISPLAYEXTPROC get_display = (void *)eglGetProcAddress("eglGetPlatformDisplayEXT");
    if (!get_display)
        goto failed;
    p->display = get_display(EGL_PLATFORM_WAYLAND_KHR, display, NULL);
    if (p->display == EGL_NO_DISPLAY || !eglInitialize(p->display, NULL, NULL) || !eglBindAPI(EGL_OPENGL_ES_API))
        goto failed;
    EGLint config_attributes[] = {EGL_SURFACE_TYPE, EGL_WINDOW_BIT, EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8,
                                  EGL_ALPHA_SIZE, 0, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT, EGL_NONE};
    EGLConfig config;
    EGLint count = 0;
    if (!eglChooseConfig(p->display, config_attributes, &config, 1, &count) || count < 1)
        goto failed;
    EGLint context_attributes[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    p->context = eglCreateContext(p->display, config, EGL_NO_CONTEXT, context_attributes);
    if (p->context == EGL_NO_CONTEXT)
        goto failed;
    p->width = width > 0 ? width : 16;
    p->height = height > 0 ? height : 16;
    p->window = wl_egl_window_create(surface, p->width, p->height);
    p->surface = eglCreateWindowSurface(p->display, config, (EGLNativeWindowType)p->window, NULL);
    if (p->surface == EGL_NO_SURFACE || !eglMakeCurrent(p->display, p->surface, p->surface, p->context))
        goto failed;
    eglSwapInterval(p->display, 0);
    p->image_target = (void *)eglGetProcAddress("glEGLImageTargetTexture2DOES");
    p->external_program = link_program(external_source);
    p->plain_program = link_program(plain_source);
    p->planar_program = link_program(planar_source);
    if (!p->image_target || !p->plain_program)
        goto failed;
    glGenTextures(1, &p->upload_texture);
    glBindTexture(GL_TEXTURE_2D, p->upload_texture);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    return p;
failed:
    presenter_free(p);
    return NULL;
}

static void resize(struct presenter *p, int width, int height)
{
    if (width != p->width || height != p->height) {
        p->width = width;
        p->height = height;
        wl_egl_window_resize(p->window, width, height, 0, 0);
    }
    glViewport(0, 0, width, height);
}

static void draw(struct presenter *p, GLuint program, GLenum target, GLuint texture)
{
    static const GLfloat quad[] = {-1, -1, 1, -1, -1, 1, 1, 1};
    glUseProgram(program);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(target, texture);
    glUniform1i(glGetUniformLocation(program, "picture"), 0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, quad);
    glEnableVertexAttribArray(0);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

void presenter_clear(struct presenter *p, int width, int height)
{
    resize(p, width, height);
    glClearColor(0, 0, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    eglSwapBuffers(p->display, p->surface);
}

static void drop_image(struct presenter *p, struct image *image)
{
    for (int i = 0; i < 2; i++) {
        if (image->textures[i])
            glDeleteTextures(1, &image->textures[i]);
        if (image->images[i])
            eglDestroyImage(p->display, image->images[i]);
    }
    memset(image, 0, sizeof *image);
}

static const EGLAttrib plane_keys[4][5] = {
    {EGL_DMA_BUF_PLANE0_FD_EXT, EGL_DMA_BUF_PLANE0_OFFSET_EXT, EGL_DMA_BUF_PLANE0_PITCH_EXT,
     EGL_DMA_BUF_PLANE0_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE0_MODIFIER_HI_EXT},
    {EGL_DMA_BUF_PLANE1_FD_EXT, EGL_DMA_BUF_PLANE1_OFFSET_EXT, EGL_DMA_BUF_PLANE1_PITCH_EXT,
     EGL_DMA_BUF_PLANE1_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE1_MODIFIER_HI_EXT},
    {EGL_DMA_BUF_PLANE2_FD_EXT, EGL_DMA_BUF_PLANE2_OFFSET_EXT, EGL_DMA_BUF_PLANE2_PITCH_EXT,
     EGL_DMA_BUF_PLANE2_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE2_MODIFIER_HI_EXT},
    {EGL_DMA_BUF_PLANE3_FD_EXT, EGL_DMA_BUF_PLANE3_OFFSET_EXT, EGL_DMA_BUF_PLANE3_PITCH_EXT,
     EGL_DMA_BUF_PLANE3_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE3_MODIFIER_HI_EXT},
};

static EGLImage import_layer(struct presenter *p, const VADRMPRIMESurfaceDescriptor *desc, int layer, int width, int height,
                             const EGLAttrib *extra)
{
    EGLAttrib attributes[64];
    int n = 0;
    attributes[n++] = EGL_WIDTH;
    attributes[n++] = width;
    attributes[n++] = EGL_HEIGHT;
    attributes[n++] = height;
    attributes[n++] = EGL_LINUX_DRM_FOURCC_EXT;
    attributes[n++] = desc->layers[layer].drm_format;
    for (; extra && *extra != EGL_NONE; extra++)
        attributes[n++] = *extra;
    if (desc->layers[layer].num_planes > 4)
        return EGL_NO_IMAGE;
    for (uint32_t i = 0; i < desc->layers[layer].num_planes; i++) {
        uint32_t object = desc->layers[layer].object_index[i];
        uint64_t modifier = desc->objects[object].drm_format_modifier;
        attributes[n++] = plane_keys[i][0];
        attributes[n++] = desc->objects[object].fd;
        attributes[n++] = plane_keys[i][1];
        attributes[n++] = desc->layers[layer].offset[i];
        attributes[n++] = plane_keys[i][2];
        attributes[n++] = desc->layers[layer].pitch[i];
        if (modifier != DRM_FORMAT_MOD_INVALID) {
            attributes[n++] = plane_keys[i][3];
            attributes[n++] = (EGLAttrib)(modifier & 0xffffffff);
            attributes[n++] = plane_keys[i][4];
            attributes[n++] = (EGLAttrib)(modifier >> 32);
        }
    }
    attributes[n] = EGL_NONE;
    return eglCreateImage(p->display, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, NULL, attributes);
}

static GLuint bind_texture(struct presenter *p, GLenum target, EGLImage image)
{
    GLuint texture;
    glGenTextures(1, &texture);
    glBindTexture(target, texture);
    glTexParameteri(target, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(target, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(target, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(target, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    p->image_target(target, image);
    return texture;
}

static bool import_separate(struct presenter *p, VADisplay va, VASurfaceID surface, AVFrame *frame, struct image *out)
{
    VADRMPRIMESurfaceDescriptor desc;
    if (vaExportSurfaceHandle(va, surface, VA_SURFACE_ATTRIB_MEM_TYPE_DRM_PRIME_2,
                              VA_EXPORT_SURFACE_READ_ONLY | VA_EXPORT_SURFACE_SEPARATE_LAYERS, &desc) != VA_STATUS_SUCCESS)
        return false;
    bool ok = p->planar_program && desc.num_layers == 2 && desc.layers[0].drm_format == DRM_FORMAT_R8 &&
              (desc.layers[1].drm_format == DRM_FORMAT_GR88 || desc.layers[1].drm_format == DRM_FORMAT_RG88);
    if (ok) {
        out->images[0] = import_layer(p, &desc, 0, frame->width, frame->height, NULL);
        out->images[1] = import_layer(p, &desc, 1, (frame->width + 1) / 2, (frame->height + 1) / 2, NULL);
        ok = out->images[0] != EGL_NO_IMAGE && out->images[1] != EGL_NO_IMAGE;
    }
    for (uint32_t i = 0; i < desc.num_objects; i++)
        close(desc.objects[i].fd);
    if (!ok) {
        drop_image(p, out);
        return false;
    }
    out->textures[0] = bind_texture(p, GL_TEXTURE_2D, out->images[0]);
    out->textures[1] = bind_texture(p, GL_TEXTURE_2D, out->images[1]);
    out->external = false;
    return true;
}

static bool import_composed(struct presenter *p, VADisplay va, VASurfaceID surface, AVFrame *frame, struct image *out)
{
    VADRMPRIMESurfaceDescriptor desc;
    if (!p->external_program ||
        vaExportSurfaceHandle(va, surface, VA_SURFACE_ATTRIB_MEM_TYPE_DRM_PRIME_2,
                              VA_EXPORT_SURFACE_READ_ONLY | VA_EXPORT_SURFACE_COMPOSED_LAYERS, &desc) != VA_STATUS_SUCCESS)
        return false;
    EGLAttrib hints[] = {
        EGL_YUV_COLOR_SPACE_HINT_EXT,
        frame->colorspace == AVCOL_SPC_BT470BG || frame->colorspace == AVCOL_SPC_SMPTE170M ? EGL_ITU_REC601_EXT : EGL_ITU_REC709_EXT,
        EGL_SAMPLE_RANGE_HINT_EXT, frame->color_range == AVCOL_RANGE_JPEG ? EGL_YUV_FULL_RANGE_EXT : EGL_YUV_NARROW_RANGE_EXT,
        EGL_NONE,
    };
    if (desc.num_layers == 1)
        out->images[0] = import_layer(p, &desc, 0, frame->width, frame->height, hints);
    for (uint32_t i = 0; i < desc.num_objects; i++)
        close(desc.objects[i].fd);
    if (!out->images[0] || out->images[0] == EGL_NO_IMAGE) {
        out->images[0] = NULL;
        return false;
    }
    out->textures[0] = bind_texture(p, GL_TEXTURE_EXTERNAL_OES, out->images[0]);
    out->external = true;
    return true;
}

static struct image *image_for(struct presenter *p, AVFrame *frame)
{
    VASurfaceID surface = (VASurfaceID)(uintptr_t)frame->data[3];
    void *frames = frame->hw_frames_ctx->data;
    struct image *empty = NULL;
    for (int i = 0; i < IMAGES; i++) {
        struct image *image = &p->images[i];
        if (!image->images[0]) {
            if (!empty)
                empty = image;
            continue;
        }
        if (image->surface != surface)
            continue;
        if (image->frames == frames && image->width == frame->width && image->height == frame->height)
            return image;
        drop_image(p, image);
        if (!empty)
            empty = image;
    }
    if (!empty) {
        for (int i = 0; i < IMAGES; i++)
            drop_image(p, &p->images[i]);
        empty = &p->images[0];
    }
    AVHWDeviceContext *device = (AVHWDeviceContext *)((AVHWFramesContext *)frame->hw_frames_ctx->data)->device_ref->data;
    VADisplay va = ((AVVAAPIDeviceContext *)device->hwctx)->display;
    if (!import_separate(p, va, surface, frame, empty) && !import_composed(p, va, surface, frame, empty))
        return NULL;
    empty->surface = surface;
    empty->frames = frames;
    empty->width = frame->width;
    empty->height = frame->height;
    return empty;
}

static void set_colors(struct presenter *p, AVFrame *frame)
{
    bool bt601 = frame->colorspace == AVCOL_SPC_BT470BG || frame->colorspace == AVCOL_SPC_SMPTE170M;
    bool full = frame->color_range == AVCOL_RANGE_JPEG;
    float kr = bt601 ? 0.299f : 0.2126f, kb = bt601 ? 0.114f : 0.0722f, kg = 1.0f - kr - kb;
    float ys = full ? 1.0f : 255.0f / 219.0f, cs = full ? 1.0f : 255.0f / 224.0f;
    float rv = 2.0f * (1.0f - kr), bu = 2.0f * (1.0f - kb);
    float gu = -bu * kb / kg, gv = -rv * kr / kg;
    GLfloat matrix[9] = {ys, ys, ys, 0.0f, gu * cs, bu * cs, rv * cs, gv * cs, 0.0f};
    GLfloat offset[3] = {full ? 0.0f : 16.0f / 255.0f, 128.0f / 255.0f, 128.0f / 255.0f};
    glUniformMatrix3fv(glGetUniformLocation(p->planar_program, "matrix"), 1, GL_FALSE, matrix);
    glUniform3fv(glGetUniformLocation(p->planar_program, "offset"), 1, offset);
}

static void draw_planar(struct presenter *p, struct image *image, AVFrame *frame)
{
    static const GLfloat quad[] = {-1, -1, 1, -1, -1, 1, 1, 1};
    glUseProgram(p->planar_program);
    set_colors(p, frame);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, image->textures[0]);
    glUniform1i(glGetUniformLocation(p->planar_program, "luma"), 0);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, image->textures[1]);
    glUniform1i(glGetUniformLocation(p->planar_program, "chroma"), 1);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, quad);
    glEnableVertexAttribArray(0);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glActiveTexture(GL_TEXTURE0);
}

bool presenter_vaapi(struct presenter *p, AVFrame *frame)
{
    struct image *image = image_for(p, frame);
    if (!image)
        return false;
    resize(p, frame->width, frame->height);
    if (image->external)
        draw(p, p->external_program, GL_TEXTURE_EXTERNAL_OES, image->textures[0]);
    else
        draw_planar(p, image, frame);
    eglSwapBuffers(p->display, p->surface);
    if (p->held[p->held_next])
        av_frame_free(&p->held[p->held_next]);
    p->held[p->held_next] = av_frame_clone(frame);
    p->held_next = (p->held_next + 1) % HELD;
    return true;
}

bool presenter_rgb(struct presenter *p, const uint8_t *pixels, int width, int height)
{
    resize(p, width, height);
    glBindTexture(GL_TEXTURE_2D, p->upload_texture);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, width, height, 0, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    draw(p, p->plain_program, GL_TEXTURE_2D, p->upload_texture);
    eglSwapBuffers(p->display, p->surface);
    return true;
}

void presenter_free(struct presenter *p)
{
    if (!p)
        return;
    if (p->display) {
        for (int i = 0; i < IMAGES; i++)
            drop_image(p, &p->images[i]);
        for (int i = 0; i < HELD; i++)
            av_frame_free(&p->held[i]);
        eglMakeCurrent(p->display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        if (p->surface)
            eglDestroySurface(p->display, p->surface);
        if (p->context)
            eglDestroyContext(p->display, p->context);
    }
    if (p->window)
        wl_egl_window_destroy(p->window);
    if (p->display)
        eglTerminate(p->display);
    free(p);
}
