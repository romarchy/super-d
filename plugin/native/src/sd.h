#ifndef SD_H
#define SD_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define SD_DATAGRAM 1200
#define SD_HEADER 20
#define SD_SHARD (SD_DATAGRAM - SD_HEADER)
#define SD_FEC_PERCENT 20
#define SD_MAX_FRAME (24 * 1024 * 1024)
#define SD_MAX_MESSAGE (1024 * 1024)
#define SD_FLAG_KEY 1

enum sd_message {
    MSG_HELLO = 'H',
    MSG_CONFIG = 'C',
    MSG_IDR = 'I',
    MSG_MOTION = 'P',
    MSG_BUTTON = 'B',
    MSG_AXIS = 'A',
    MSG_KEY = 'K',
    MSG_MODIFIERS = 'M',
    MSG_KEYMAP = 'X',
    MSG_FOCUS = 'F',
    MSG_STATS = 'S',
    MSG_TIME = 'T',
};

struct sd_packet {
    uint32_t frame;
    uint32_t bytes;
    uint16_t block;
    uint8_t shard;
    uint8_t data;
    uint8_t parity;
    uint8_t flags;
    uint8_t dmax;
    uint8_t blocks;
    uint32_t stamp;
};

struct sd_message_buffer {
    uint8_t *data;
    size_t size;
    size_t used;
};

void emit(const char *event, const char *format, ...);
void fail(const char *format, ...) __attribute__((noreturn));
void warn(const char *format, ...);
uint64_t now_us(void);
uint32_t now_ms(void);
char *json_escape(const char *text);

int send_message(int fd, char kind, const void *payload, uint32_t size);
int read_message(int fd, struct sd_message_buffer *buffer, char *kind, const uint8_t **payload, uint32_t *size);
int pending_message(struct sd_message_buffer *buffer, char *kind, const uint8_t **payload, uint32_t *size);
void consume_message(struct sd_message_buffer *buffer);

void put_u32(uint8_t *at, uint32_t value);
uint32_t get_u32(const uint8_t *at);
void put_f64(uint8_t *at, double value);
double get_f64(const uint8_t *at);
void pack_header(uint8_t *at, const struct sd_packet *packet);
bool unpack_header(const uint8_t *at, size_t size, struct sd_packet *packet);
int fec_dmax(void);
int fec_parity(int data);

struct packetizer;
struct packetizer *packetizer_new(int fd);
int packetizer_send(struct packetizer *p, const uint8_t *frame, size_t size, bool key, uint32_t number, uint32_t stamp);
uint64_t packetizer_bytes(struct packetizer *p);
void packetizer_free(struct packetizer *p);

struct assembler;
struct assembled {
    uint8_t *data;
    size_t size;
    bool key;
    uint32_t number;
    uint32_t stamp;
};
struct assembler *assembler_new(void);
int assembler_push(struct assembler *a, const uint8_t *datagram, size_t size, struct assembled *out, uint64_t now);
int assembler_expire(struct assembler *a, uint64_t now);
void assembler_stats(struct assembler *a, uint64_t *packets, uint64_t *recovered, uint64_t *lost);
void assembler_free(struct assembler *a);

int run_sender(int argc, char **argv);
int run_viewer(int argc, char **argv);

#endif
