#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#include "sd.h"

#define MAX_DATAGRAMS 4096

struct capture {
    int fd;
    uint8_t (*datagrams)[SD_DATAGRAM];
    int count;
    int expected;
};

static void *collect(void *data)
{
    struct capture *c = data;
    while (c->count < c->expected) {
        ssize_t got = recv(c->fd, c->datagrams[c->count], SD_DATAGRAM, 0);
        assert(got == SD_DATAGRAM);
        c->count++;
    }
    return NULL;
}

static int datagrams_for(size_t size)
{
    int dmax = fec_dmax();
    int shards = (size + SD_SHARD - 1) / SD_SHARD;
    int total = 0;
    for (int left = shards; left > 0; left -= dmax) {
        int data = left < dmax ? left : dmax;
        total += data + fec_parity(data);
    }
    return total;
}

static int packetize(const uint8_t *frame, size_t size, bool key, uint32_t number, uint8_t (*out)[SD_DATAGRAM])
{
    int pair[2];
    assert(socketpair(AF_UNIX, SOCK_DGRAM, 0, pair) == 0);
    struct capture capture = {pair[1], out, 0, datagrams_for(size)};
    pthread_t thread;
    pthread_create(&thread, NULL, collect, &capture);
    struct packetizer *p = packetizer_new(pair[0]);
    assert(packetizer_send(p, frame, size, key, number, 1234) == 0);
    pthread_join(thread, NULL);
    packetizer_free(p);
    close(pair[0]);
    close(pair[1]);
    return capture.count;
}

static void fill(uint8_t *frame, size_t size, unsigned seed)
{
    for (size_t i = 0; i < size; i++)
        frame[i] = (uint8_t)(seed * 131 + i * 7 + (i >> 9));
}

static uint8_t datagrams[MAX_DATAGRAMS][SD_DATAGRAM];

static void test_recovers_within_parity(void)
{
    struct assembler *a = assembler_new();
    srand(7);
    size_t sizes[] = {1, 700, SD_SHARD, SD_SHARD + 1, 30000, 250000, 600000};
    for (unsigned n = 0; n < sizeof sizes / sizeof *sizes; n++) {
        size_t size = sizes[n];
        uint8_t *frame = malloc(size);
        fill(frame, size, n);
        int count = packetize(frame, size, n == 0, n + 1, datagrams);
        bool dropped[MAX_DATAGRAMS] = {0};
        int dmax = fec_dmax(), shards = (size + SD_SHARD - 1) / SD_SHARD, start = 0;
        for (int left = shards; left > 0; left -= dmax) {
            int data = left < dmax ? left : dmax, parity = fec_parity(data);
            for (int k = 0; k < parity; k++)
                dropped[start + rand() % (data + parity)] = true;
            start += data + parity;
        }
        for (int i = count - 1; i > 0; i--) {
            int j = rand() % (i + 1);
            uint8_t swap[SD_DATAGRAM];
            memcpy(swap, datagrams[i], SD_DATAGRAM);
            memcpy(datagrams[i], datagrams[j], SD_DATAGRAM);
            memcpy(datagrams[j], swap, SD_DATAGRAM);
            bool d = dropped[i];
            dropped[i] = dropped[j];
            dropped[j] = d;
        }
        struct assembled out = {0};
        int delivered = 0;
        for (int i = 0; i < count; i++) {
            if (dropped[i])
                continue;
            int result = assembler_push(a, datagrams[i], SD_DATAGRAM, &out, 1000);
            if (result == 1) {
                assert(out.size == size);
                assert(memcmp(out.data, frame, size) == 0);
                assert(out.number == n + 1);
                assert(out.stamp == 1234);
                delivered++;
            }
        }
        assert(delivered == 1);
        free(frame);
    }
    assembler_free(a);
}

static void test_waits_for_key_after_loss(void)
{
    struct assembler *a = assembler_new();
    uint8_t frame[5000];
    struct assembled out;
    fill(frame, sizeof frame, 1);
    int count = packetize(frame, sizeof frame, true, 1, datagrams);
    for (int i = 0; i < count; i++)
        assembler_push(a, datagrams[i], SD_DATAGRAM, &out, 0);
    count = packetize(frame, sizeof frame, false, 2, datagrams);
    for (int i = 0; i < 2; i++)
        assert(assembler_push(a, datagrams[i], SD_DATAGRAM, &out, 0) == 0);
    count = packetize(frame, sizeof frame, false, 3, datagrams);
    int last = 0;
    for (int i = 0; i < count; i++)
        last |= assembler_push(a, datagrams[i], SD_DATAGRAM, &out, 0);
    assert(last == 2);
    count = packetize(frame, sizeof frame, true, 4, datagrams);
    last = 0;
    for (int i = 0; i < count; i++)
        last |= assembler_push(a, datagrams[i], SD_DATAGRAM, &out, 0);
    assert(last == 1 && out.key && out.number == 4);
    uint64_t packets, recovered, lost;
    assembler_stats(a, &packets, &recovered, &lost);
    assert(lost >= 1);
    assembler_free(a);
}

static void test_expires_stalled_frames(void)
{
    struct assembler *a = assembler_new();
    uint8_t frame[5000];
    struct assembled out;
    fill(frame, sizeof frame, 2);
    int count = packetize(frame, sizeof frame, true, 1, datagrams);
    for (int i = 0; i < count; i++)
        assembler_push(a, datagrams[i], SD_DATAGRAM, &out, 0);
    assert(assembler_expire(a, 1000) == 0);
    packetize(frame, sizeof frame, false, 2, datagrams);
    assembler_push(a, datagrams[0], SD_DATAGRAM, &out, 1000);
    assert(assembler_expire(a, 50000) == 0);
    assert(assembler_expire(a, 500000) == 2);
    assembler_free(a);
}

static void test_rejects_garbage(void)
{
    struct assembler *a = assembler_new();
    struct assembled out;
    uint8_t junk[SD_DATAGRAM];
    memset(junk, 0xff, sizeof junk);
    assert(assembler_push(a, junk, sizeof junk, &out, 0) == 0);
    assert(assembler_push(a, junk, 100, &out, 0) == 0);
    struct sd_packet bad = {.frame = 1, .bytes = 100, .block = 0, .shard = 5, .data = 1, .parity = 1, .dmax = 212, .blocks = 1};
    pack_header(junk, &bad);
    assert(assembler_push(a, junk, sizeof junk, &out, 0) == 0);
    bad.shard = 0;
    bad.data = 3;
    pack_header(junk, &bad);
    assert(assembler_push(a, junk, sizeof junk, &out, 0) == 0);
    assembler_free(a);
}

int main(void)
{
    test_recovers_within_parity();
    test_waits_for_key_after_loss();
    test_expires_stalled_frames();
    test_rejects_garbage();
    puts("fec tests passed");
    return 0;
}
