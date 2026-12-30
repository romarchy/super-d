#define _GNU_SOURCE
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>

#include "rs.h"
#include "sd.h"

#define BATCH 32
#define PACE_BYTES_PER_US 75
#define SLOTS 6
#define STALL_US 120000

void pack_header(uint8_t *at, const struct sd_packet *p)
{
    put_u32(at, p->frame);
    put_u32(at + 4, p->bytes);
    at[8] = p->block;
    at[9] = p->block >> 8;
    at[10] = p->shard;
    at[11] = p->data;
    at[12] = p->parity;
    at[13] = p->flags;
    at[14] = p->dmax;
    at[15] = p->blocks;
    put_u32(at + 16, p->stamp);
}

bool unpack_header(const uint8_t *at, size_t size, struct sd_packet *p)
{
    if (size != SD_DATAGRAM)
        return false;
    p->frame = get_u32(at);
    p->bytes = get_u32(at + 4);
    p->block = at[8] | at[9] << 8;
    p->shard = at[10];
    p->data = at[11];
    p->parity = at[12];
    p->flags = at[13];
    p->dmax = at[14];
    p->blocks = at[15];
    p->stamp = get_u32(at + 16);
    if (!p->bytes || p->bytes > SD_MAX_FRAME || !p->data || !p->dmax || !p->blocks)
        return false;
    if ((int)p->data + p->parity > 255 || p->shard >= p->data + p->parity || p->block >= p->blocks)
        return false;
    size_t shards = (p->bytes + SD_SHARD - 1) / SD_SHARD;
    size_t blocks = (shards + p->dmax - 1) / p->dmax;
    if (blocks != p->blocks || blocks > 255)
        return false;
    size_t expected = (size_t)p->block + 1 < blocks ? p->dmax : shards - (size_t)p->block * p->dmax;
    return expected == p->data;
}

int fec_dmax(void)
{
    return 255 * 100 / (100 + SD_FEC_PERCENT);
}

int fec_parity(int data)
{
    int parity = (data * SD_FEC_PERCENT + 99) / 100;
    if (parity < 1)
        parity = 1;
    if (data + parity > 255)
        parity = 255 - data;
    return parity;
}

struct packetizer {
    int fd;
    uint8_t *buffer;
    size_t capacity;
    uint64_t bytes;
    uint64_t sent_at;
};

struct packetizer *packetizer_new(int fd)
{
    reed_solomon_init();
    struct packetizer *p = calloc(1, sizeof *p);
    p->fd = fd;
    return p;
}

uint64_t packetizer_bytes(struct packetizer *p)
{
    uint64_t value = p->bytes;
    p->bytes = 0;
    return value;
}

static void pace(struct packetizer *p, size_t bytes)
{
    uint64_t now = now_us();
    uint64_t due = p->sent_at + bytes / PACE_BYTES_PER_US;
    if (due > now + 50) {
        struct timespec wait = {0, (long)(due - now) * 1000};
        nanosleep(&wait, NULL);
        now = due;
    }
    p->sent_at = now;
}

static int flush_batch(struct packetizer *p, uint8_t **datagrams, int count)
{
    struct mmsghdr messages[BATCH];
    struct iovec vectors[BATCH];
    memset(messages, 0, sizeof messages);
    for (int i = 0; i < count; i++) {
        vectors[i].iov_base = datagrams[i];
        vectors[i].iov_len = SD_DATAGRAM;
        messages[i].msg_hdr.msg_iov = &vectors[i];
        messages[i].msg_hdr.msg_iovlen = 1;
    }
    pace(p, (size_t)count * SD_DATAGRAM);
    int done = 0;
    while (done < count) {
        int sent = sendmmsg(p->fd, messages + done, count - done, 0);
        if (sent < 0) {
            if (errno == EINTR)
                continue;
            if (errno == ENOBUFS || errno == EAGAIN) {
                struct timespec wait = {0, 200000};
                nanosleep(&wait, NULL);
                continue;
            }
            if (errno == ECONNREFUSED)
                return 0;
            return -1;
        }
        done += sent;
    }
    p->bytes += (uint64_t)count * SD_DATAGRAM;
    return 0;
}

int packetizer_send(struct packetizer *p, const uint8_t *frame, size_t size, bool key, uint32_t number, uint32_t stamp)
{
    if (!size || size > SD_MAX_FRAME)
        return 0;
    int dmax = fec_dmax();
    size_t shards = (size + SD_SHARD - 1) / SD_SHARD;
    size_t blocks = (shards + dmax - 1) / dmax;
    size_t needed = 255 * SD_DATAGRAM;
    if (p->capacity < needed) {
        free(p->buffer);
        p->buffer = malloc(needed);
        p->capacity = needed;
    }
    uint8_t *batch[BATCH];
    int queued = 0;
    for (size_t block = 0; block < blocks; block++) {
        int data = block + 1 < blocks ? dmax : (int)(shards - block * dmax);
        int parity = fec_parity(data);
        uint8_t *pointers[255];
        for (int i = 0; i < data + parity; i++) {
            uint8_t *datagram = p->buffer + (size_t)i * SD_DATAGRAM;
            struct sd_packet header = {
                .frame = number, .bytes = size, .block = block, .shard = i, .data = data,
                .parity = parity, .flags = key ? SD_FLAG_KEY : 0, .dmax = dmax, .blocks = blocks, .stamp = stamp,
            };
            pack_header(datagram, &header);
            pointers[i] = datagram + SD_HEADER;
            if (i < data) {
                size_t offset = (block * dmax + i) * (size_t)SD_SHARD;
                size_t length = size - offset < SD_SHARD ? size - offset : SD_SHARD;
                memcpy(pointers[i], frame + offset, length);
                if (length < SD_SHARD)
                    memset(pointers[i] + length, 0, SD_SHARD - length);
            }
        }
        reed_solomon *rs = reed_solomon_new(data, parity);
        if (!rs)
            return -1;
        reed_solomon_encode(rs, pointers, data + parity, SD_SHARD);
        reed_solomon_release(rs);
        for (int i = 0; i < data + parity; i++) {
            batch[queued++] = p->buffer + (size_t)i * SD_DATAGRAM;
            if (queued == BATCH) {
                if (flush_batch(p, batch, queued) < 0)
                    return -1;
                queued = 0;
            }
        }
        if (queued && flush_batch(p, batch, queued) < 0)
            return -1;
        queued = 0;
    }
    return 0;
}

void packetizer_free(struct packetizer *p)
{
    if (!p)
        return;
    free(p->buffer);
    free(p);
}

struct slot {
    bool used;
    uint32_t number;
    uint32_t bytes;
    uint32_t stamp;
    int blocks;
    int dmax;
    bool key;
    uint8_t *storage;
    uint8_t *have;
    uint8_t *parity;
    uint8_t *data;
    uint16_t *count;
    uint8_t *done;
    int complete;
    uint64_t touched;
};

struct assembler {
    struct slot slots[SLOTS];
    bool started;
    uint32_t last;
    bool waiting;
    uint8_t *frame;
    size_t frame_capacity;
    uint64_t packets;
    uint64_t recovered;
    uint64_t lost;
};

struct assembler *assembler_new(void)
{
    reed_solomon_init();
    struct assembler *a = calloc(1, sizeof *a);
    a->waiting = true;
    return a;
}

static void slot_clear(struct slot *s)
{
    free(s->storage);
    free(s->have);
    free(s->parity);
    free(s->data);
    free(s->count);
    free(s->done);
    memset(s, 0, sizeof *s);
}

static bool newer(uint32_t a, uint32_t b)
{
    return (int32_t)(a - b) > 0;
}

static struct slot *slot_for(struct assembler *a, const struct sd_packet *p, uint64_t now)
{
    struct slot *free_slot = NULL, *oldest = NULL;
    for (int i = 0; i < SLOTS; i++) {
        struct slot *s = &a->slots[i];
        if (s->used && s->number == p->frame)
            return s->bytes == p->bytes && s->dmax == p->dmax ? s : NULL;
        if (!s->used && !free_slot)
            free_slot = s;
        if (s->used && (!oldest || newer(oldest->number, s->number)))
            oldest = s;
    }
    struct slot *s = free_slot;
    if (!s) {
        if (!newer(p->frame, oldest->number))
            return NULL;
        slot_clear(oldest);
        a->lost++;
        a->waiting = true;
        s = oldest;
    }
    s->used = true;
    s->number = p->frame;
    s->bytes = p->bytes;
    s->dmax = p->dmax;
    s->blocks = p->blocks;
    s->stamp = p->stamp;
    s->key = p->flags & SD_FLAG_KEY;
    s->storage = malloc((size_t)s->blocks * 255 * SD_SHARD);
    s->have = calloc((size_t)s->blocks * 255, 1);
    s->parity = calloc(s->blocks, 1);
    s->data = calloc(s->blocks, 1);
    s->count = calloc(s->blocks, sizeof *s->count);
    s->done = calloc(s->blocks, 1);
    s->touched = now;
    return s;
}

static bool finish_block(struct assembler *a, struct slot *s, int block)
{
    int data = s->data[block], parity = s->parity[block];
    uint8_t *have = s->have + (size_t)block * 255;
    uint8_t *base = s->storage + (size_t)block * 255 * SD_SHARD;
    bool missing = false;
    for (int i = 0; i < data; i++)
        missing |= !have[i];
    if (missing) {
        uint8_t *pointers[255], marks[255];
        for (int i = 0; i < data + parity; i++) {
            pointers[i] = base + (size_t)i * SD_SHARD;
            marks[i] = !have[i];
        }
        reed_solomon *rs = reed_solomon_new(data, parity);
        if (!rs)
            return false;
        int result = reed_solomon_decode(rs, pointers, marks, data + parity, SD_SHARD);
        reed_solomon_release(rs);
        if (result != 0)
            return false;
        a->recovered++;
    }
    s->done[block] = 1;
    s->complete++;
    return true;
}

static void drop_older(struct assembler *a, uint32_t number)
{
    for (int i = 0; i < SLOTS; i++) {
        struct slot *s = &a->slots[i];
        if (s->used && !newer(s->number, number) && s->number != number) {
            slot_clear(s);
            a->lost++;
            a->waiting = true;
        }
    }
}

int assembler_push(struct assembler *a, const uint8_t *datagram, size_t size, struct assembled *out, uint64_t now)
{
    struct sd_packet p;
    if (!unpack_header(datagram, size, &p))
        return 0;
    a->packets++;
    if (a->started && !newer(p.frame, a->last))
        return 0;
    struct slot *s = slot_for(a, &p, now);
    if (!s || s->done[p.block])
        return 0;
    if (s->count[p.block] == 0) {
        s->data[p.block] = p.data;
        s->parity[p.block] = p.parity;
    } else if (s->data[p.block] != p.data || s->parity[p.block] != p.parity) {
        return 0;
    }
    uint8_t *have = s->have + (size_t)p.block * 255;
    if (have[p.shard])
        return 0;
    have[p.shard] = 1;
    memcpy(s->storage + ((size_t)p.block * 255 + p.shard) * SD_SHARD, datagram + SD_HEADER, SD_SHARD);
    s->count[p.block]++;
    s->touched = now;
    if (s->count[p.block] < s->data[p.block])
        return 0;
    if (!finish_block(a, s, p.block)) {
        slot_clear(s);
        a->lost++;
        a->waiting = true;
        return 0;
    }
    if (s->complete < s->blocks)
        return 0;
    uint32_t number = s->number;
    bool gap = a->started && number != a->last + 1;
    drop_older(a, number);
    if (gap)
        a->waiting = true;
    a->started = true;
    a->last = number;
    if (a->waiting && !s->key) {
        slot_clear(s);
        return 2;
    }
    a->waiting = false;
    if (a->frame_capacity < s->bytes + 64) {
        free(a->frame);
        a->frame_capacity = s->bytes + 64;
        a->frame = malloc(a->frame_capacity);
    }
    size_t offset = 0;
    for (int block = 0; block < s->blocks; block++) {
        for (int i = 0; i < s->data[block] && offset < s->bytes; i++) {
            size_t length = s->bytes - offset < SD_SHARD ? s->bytes - offset : SD_SHARD;
            memcpy(a->frame + offset, s->storage + ((size_t)block * 255 + i) * SD_SHARD, length);
            offset += length;
        }
    }
    memset(a->frame + s->bytes, 0, 64);
    out->data = a->frame;
    out->size = s->bytes;
    out->key = s->key;
    out->number = number;
    out->stamp = s->stamp;
    slot_clear(s);
    return 1;
}

int assembler_expire(struct assembler *a, uint64_t now)
{
    for (int i = 0; i < SLOTS; i++) {
        struct slot *s = &a->slots[i];
        if (s->used && now - s->touched > STALL_US) {
            slot_clear(s);
            a->lost++;
            a->waiting = true;
        }
    }
    return a->waiting ? 2 : 0;
}

void assembler_stats(struct assembler *a, uint64_t *packets, uint64_t *recovered, uint64_t *lost)
{
    *packets = a->packets;
    *recovered = a->recovered;
    *lost = a->lost;
    a->packets = a->recovered = a->lost = 0;
}

void assembler_free(struct assembler *a)
{
    if (!a)
        return;
    for (int i = 0; i < SLOTS; i++)
        slot_clear(&a->slots[i]);
    free(a->frame);
    free(a);
}
