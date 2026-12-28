// SPDX-License-Identifier: GPL-2.0
// Simulated VOD, 30 two-second segments at 25 Mbit/s, no external content.
#include <arpa/inet.h>
#include <linux/tcp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#define CHECK(x) do { if (!(x)) { perror(#x); exit(1); } } while (0)
static long long us(void)
{
    struct timespec t;
    CHECK(!clock_gettime(CLOCK_MONOTONIC, &t));
    return t.tv_sec * 1000000LL + t.tv_nsec / 1000;
}
static int cmp(const void *a, const void *b)
{
    long long x = *(const long long *)a, y = *(const long long *)b;
    return (x > y) - (x < y);
}
int main(int argc, char **argv)
{
    CHECK(argc == 2);
    static char buf[65536];
    int tx = strcmp(argv[1], "recv"), one = 1, size = 32 << 20;
    int s = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(9021)};
    CHECK(!setsockopt(s, SOL_SOCKET, tx ? SO_SNDBUFFORCE : SO_RCVBUFFORCE, &size, sizeof(size)));
    alarm(220);
    if (tx) {
        CHECK(!setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one)));
        CHECK(!bind(s, (void *)&a, sizeof(a)));
        CHECK(!listen(s, 1));
        int c = accept(s, NULL, NULL);
        CHECK(c >= 0);
        close(s);
        s = c;
        CHECK(!setsockopt(s, IPPROTO_TCP, TCP_CONGESTION, argv[1], strlen(argv[1])));
        if (!strcmp(argv[1], "brutal")) {
            struct __attribute__((packed)) { uint64_t rate; uint32_t gain; uint64_t group; }
                cfg = {125000000, 20, 42};
            CHECK(!setsockopt(s, IPPROTO_TCP, 23301, &cfg, sizeof(cfg)));
        }
    } else {
        a.sin_addr.s_addr = inet_addr("10.89.0.1");
        CHECK(!connect(s, (void *)&a, sizeof(a)));
    }
    long long start = us(), end = 0, first = 0, stalls = 0, times[30];
    int events = 0;
    for (int i = 0; i < 30; ++i) {
        // Cap queued playback at roughly 6 seconds.
        long long delay = end - us() - 4000000;
        if (!tx && delay > 0) usleep(delay);
        long long before = us();
        if (tx) CHECK(read(s, buf, 1) == 1);
        else CHECK(write(s, buf, 1) == 1);
        for (unsigned left = 6250000; left;) {
            size_t n = left < sizeof(buf) ? left : sizeof(buf);
            ssize_t done = tx ? write(s, buf, n) : read(s, buf, n);
            CHECK(done > 0);
            left -= done;
        }
        if (!tx) {
            long long t = us();
            times[i] = t - before;
            if (!i) first = t - start;
            else if (t > end) { ++events; stalls += t - end; }
            end = (t > end ? t : end) + 2000000;
        }
    }
    if (!tx) {
        qsort(times, 30, sizeof(*times), cmp);
        printf("VIDEO start=%lld p95=%lld max=%lld events=%d stall=%lld\n",
               first, times[28], times[29], events, stalls);
    } else {
        char b;
        CHECK(read(s, &b, 1) == 0);
    }
    close(s);
    return 0;
}
