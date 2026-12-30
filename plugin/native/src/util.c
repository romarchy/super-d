#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "sd.h"

void emit(const char *event, const char *format, ...)
{
    char body[2048] = "";
    if (format) {
        va_list args;
        va_start(args, format);
        vsnprintf(body, sizeof body, format, args);
        va_end(args);
    }
    printf("{\"event\":\"%s\"%s%s}\n", event, body[0] ? "," : "", body);
    fflush(stdout);
}

void warn(const char *format, ...)
{
    va_list args;
    va_start(args, format);
    fputs("sd-stream: ", stderr);
    vfprintf(stderr, format, args);
    fputc('\n', stderr);
    va_end(args);
}

void fail(const char *format, ...)
{
    char message[512];
    va_list args;
    va_start(args, format);
    vsnprintf(message, sizeof message, format, args);
    va_end(args);
    char *escaped = json_escape(message);
    emit("error", "\"message\":\"%s\"", escaped);
    warn("%s", message);
    fflush(stdout);
    _exit(1);
}

char *json_escape(const char *text)
{
    size_t length = strlen(text);
    char *out = malloc(length * 6 + 1);
    char *at = out;
    for (const unsigned char *c = (const unsigned char *)text; *c; c++) {
        if (*c == '"' || *c == '\\') {
            *at++ = '\\';
            *at++ = *c;
        } else if (*c < 0x20) {
            at += sprintf(at, "\\u%04x", *c);
        } else {
            *at++ = *c;
        }
    }
    *at = 0;
    return out;
}

uint64_t now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000u + ts.tv_nsec / 1000;
}

uint32_t now_ms(void)
{
    return (uint32_t)(now_us() / 1000);
}

void put_u32(uint8_t *at, uint32_t value)
{
    at[0] = value;
    at[1] = value >> 8;
    at[2] = value >> 16;
    at[3] = value >> 24;
}

uint32_t get_u32(const uint8_t *at)
{
    return at[0] | (uint32_t)at[1] << 8 | (uint32_t)at[2] << 16 | (uint32_t)at[3] << 24;
}

void put_f64(uint8_t *at, double value)
{
    uint64_t bits;
    memcpy(&bits, &value, 8);
    put_u32(at, (uint32_t)bits);
    put_u32(at + 4, (uint32_t)(bits >> 32));
}

double get_f64(const uint8_t *at)
{
    uint64_t bits = get_u32(at) | (uint64_t)get_u32(at + 4) << 32;
    double value;
    memcpy(&value, &bits, 8);
    return value;
}

static int write_all(int fd, const uint8_t *data, size_t size)
{
    while (size) {
        ssize_t written = write(fd, data, size);
        if (written < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        data += written;
        size -= written;
    }
    return 0;
}

int send_message(int fd, char kind, const void *payload, uint32_t size)
{
    uint8_t header[5];
    header[0] = kind;
    put_u32(header + 1, size);
    uint8_t *packet = malloc(5 + size);
    memcpy(packet, header, 5);
    if (size)
        memcpy(packet + 5, payload, size);
    int result = write_all(fd, packet, 5 + size);
    free(packet);
    return result;
}

int pending_message(struct sd_message_buffer *buffer, char *kind, const uint8_t **payload, uint32_t *size)
{
    if (buffer->used < 5)
        return 0;
    uint32_t length = get_u32(buffer->data + 1);
    if (length > SD_MAX_MESSAGE)
        return -1;
    if (buffer->used < 5 + length)
        return 0;
    *kind = buffer->data[0];
    *payload = buffer->data + 5;
    *size = length;
    return 1;
}

void consume_message(struct sd_message_buffer *buffer)
{
    uint32_t length = get_u32(buffer->data + 1) + 5;
    memmove(buffer->data, buffer->data + length, buffer->used - length);
    buffer->used -= length;
}

int read_message(int fd, struct sd_message_buffer *buffer, char *kind, const uint8_t **payload, uint32_t *size)
{
    if (!buffer->data) {
        buffer->size = 64 * 1024;
        buffer->data = malloc(buffer->size);
    }
    if (buffer->size - buffer->used < 64 * 1024) {
        if (buffer->size >= SD_MAX_MESSAGE * 2)
            return -1;
        buffer->size *= 2;
        buffer->data = realloc(buffer->data, buffer->size);
    }
    ssize_t got = read(fd, buffer->data + buffer->used, buffer->size - buffer->used);
    if (got == 0)
        return -1;
    if (got < 0)
        return errno == EAGAIN || errno == EINTR ? 0 : -1;
    buffer->used += got;
    return pending_message(buffer, kind, payload, size);
}
