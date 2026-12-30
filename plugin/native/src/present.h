#ifndef SD_PRESENT_H
#define SD_PRESENT_H

#include <stdbool.h>
#include <stdint.h>

#include <libavutil/frame.h>

struct wl_display;
struct wl_surface;
struct presenter;

struct presenter *presenter_new(struct wl_display *display, struct wl_surface *surface, int width, int height);
void presenter_clear(struct presenter *p, int width, int height);
bool presenter_vaapi(struct presenter *p, AVFrame *frame);
bool presenter_rgb(struct presenter *p, const uint8_t *pixels, int width, int height);
void presenter_free(struct presenter *p);

#endif
