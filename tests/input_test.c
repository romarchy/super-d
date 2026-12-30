#define _GNU_SOURCE
#include <assert.h>
#include <string.h>
#include "virtual-keyboard-unstable-v1-client.h"
#include "wlr-virtual-pointer-unstable-v1-client.h"

static char events[512];
static unsigned count;
static unsigned last_steps;
static unsigned flushes;

#define zwp_virtual_keyboard_v1_key(k, t, key, state) (events[count++] = (state) ? 'K' : 'U')
#define zwp_virtual_keyboard_v1_modifiers(k, d, l, lock, g) (events[count++] = (d) ? 'M' : 'm')
#define zwlr_virtual_pointer_v1_motion_absolute(...) (events[count++] = 'P')
#define zwlr_virtual_pointer_v1_button(p, t, b, state) (events[count++] = (state) ? 'B' : 'b')
#define zwlr_virtual_pointer_v1_axis_discrete(p, t, a, v, steps) (last_steps = (steps), events[count++] = 'A')
#define zwlr_virtual_pointer_v1_axis_source(...) ((void)0)
#define zwlr_virtual_pointer_v1_frame(...) ((void)0)
#define wl_display_flush(...) (++flushes)
#include "../plugin/native/src/send.c"

static void input(struct sender *s, char kind, uint32_t code, uint32_t state)
{
    uint8_t data[20] = {0};
    put_u32(data, code);
    put_u32(data + 4, state);
    put_u32(data + 16, 120);
    handle_control(s, kind, data, sizeof data);
}

static struct sender start(void)
{
    memset(events, 0, sizeof events);
    count = flushes = 0;
    return (struct sender){.focused = true, .keyboard = (void *)1, .pointer = (void *)2};
}

static void release(void)
{
    struct sender s = start();
    input(&s, MSG_KEY, 14, 1);
    check_keys(&s);
    confirmed_keys(&s, s.check, true);
    input(&s, MSG_KEY, 30, 1);
    check_keys(&s);
    input(&s, MSG_KEY, 14, 0);
    assert(!strcmp(events, "KU") && !s.key_count);
    assert(flushes == 1);
    input(&s, MSG_KEY, 30, 0);
    assert(!strcmp(events, "KU"));
    confirmed_keys(&s, s.check, true);
    assert(!strcmp(events, "KUKU") && !s.queued);
    input(&s, MSG_KEY, 14, 1);
    check_keys(&s);
    input(&s, MSG_KEY, 31, 1);
    input(&s, MSG_KEY, 14, 0);
    confirmed_keys(&s, s.check, true);
    assert(!strcmp(events, "KUKUKU") && s.queued == 1);
}

static void order(bool allow)
{
    struct sender s = start();
    input(&s, MSG_KEY, 30, 1);
    check_keys(&s);
    input(&s, MSG_MOTION, 0, 0);
    input(&s, MSG_BUTTON, 272, 1);
    input(&s, MSG_BUTTON, 272, 0);
    input(&s, MSG_AXIS, 0, 0);
    input(&s, MSG_MODIFIERS, 1, 0);
    input(&s, MSG_KEY, 31, 1);
    input(&s, MSG_BUTTON, 272, 1);
    assert(!count);
    confirmed_keys(&s, s.check, allow);
    if (!allow) {
        assert(!strcmp(events, "m") && !s.queued);
        return;
    }
    assert(!strcmp(events, "KPBbA") && last_steps == 120);
    check_keys(&s);
    confirmed_keys(&s, s.check, true);
    assert(!strcmp(events, "KPBbAMKB"));
}

static void motion(void)
{
    struct sender s = start();
    input(&s, MSG_KEY, 30, 1);
    check_keys(&s);
    for (unsigned i = 0; i < 256; i++)
        input(&s, MSG_MOTION, i, 0);
    assert(s.focused && s.queued == 2 && get_u32(s.pending[1].data) == 255);
    input(&s, MSG_BUTTON, 272, 1);
    input(&s, MSG_MOTION, 0, 0);
    input(&s, MSG_AXIS, 0, 0);
    input(&s, MSG_MOTION, 0, 0);
    input(&s, MSG_KEY, 31, 1);
    input(&s, MSG_MOTION, 0, 0);
    input(&s, MSG_MOTION, 1, 0);
    confirmed_keys(&s, s.check, true);
    assert(!strcmp(events, "KPBPAP"));
    check_keys(&s);
    confirmed_keys(&s, s.check, true);
    assert(!strcmp(events, "KPBPAPKP") && !s.queued);
    input(&s, MSG_KEY, 32, 1);
    check_keys(&s);
    input(&s, MSG_MOTION, 0, 0);
    input(&s, MSG_KEY, 31, 0);
    input(&s, MSG_MOTION, 1, 0);
    assert(flushes == 1 && s.queued == 3);
    confirmed_keys(&s, s.check, true);
    assert(!strcmp(events, "KPBPAPKPUKPP"));

    s = start();
    input(&s, MSG_KEY, 30, 1);
    check_keys(&s);
    for (unsigned i = 1; i < 128; i++)
        input(&s, MSG_AXIS, 0, 0);
    input(&s, MSG_MOTION, 0, 0);
    confirmed_keys(&s, s.check, true);
    assert(s.focused && events[0] == 'K' && count == 128);
    input(&s, MSG_MOTION, 0, 0);
    assert(events[128] == 'P');
}

int main(int argc, char **argv)
{
    if (argc == 1 || !strcmp(argv[1], "motion"))
        motion();
    if (argc == 1 || !strcmp(argv[1], "release"))
        release();
    if (argc == 1 || !strcmp(argv[1], "order")) {
        order(false);
        order(true);
    }
    return 0;
}
