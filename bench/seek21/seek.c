// SPDX-License-Identifier: GPL-2.0
// Two groups of three 25 Mbps segments with a seek on the same TCP stream.
#include <arpa/inet.h>
#include <linux/tcp.h>
#include <stdio.h>
#include <poll.h>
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
int main(int argc, char **argv)
{
    CHECK(argc == 2);
    static char buf[65536];
    int tx = strcmp(argv[1], "recv"), one = 1, request = 0;
    int s = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(9021)};

    alarm(60);
    if (tx) setvbuf(stdout, NULL, _IONBF, 0);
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
                cfg = {100000000, 20, 42};
            CHECK(!setsockopt(s, IPPROTO_TCP, 23301, &cfg, sizeof(cfg)));
        }
    } else {
        a.sin_addr.s_addr = inet_addr("10.89.0.1");
        CHECK(!connect(s, (void *)&a, sizeof(a)));
    }
    long long seek = 0, end = 0, stalls = 0;
    for (int i = 0; i < 6; i++) {
        if (i == 3) {
            // One MiB consumed, one MiB already queued ahead of the new range.
            if (tx) {
                CHECK(read(s, &request, 1) == 1);
                memset(buf, 'x', sizeof(buf));
                for (int j = 0; j < 32; j++)
                    CHECK(write(s, buf, sizeof(buf)) == sizeof(buf));
            } else {
                CHECK(write(s, &request, 1) == 1);
                for (int j = 0; j < 32; j++) {
                    if (j == 16) {
                        seek = us();
                        CHECK(write(s, &request, 1) == 1);
                    }
                    CHECK(recv(s, buf, sizeof(buf), MSG_WAITALL) == sizeof(buf));
                    CHECK(buf[0] == 'x');
                }
                end = 0;
            }
        }
        long long before = us(), last = 0, first = 0, gap = 0, idle = 0;
        if (tx) {
            CHECK(read(s, &request, 1) == 1);
            memset(buf, 'A'+i, sizeof(buf));
        } else if (i != 3) CHECK(write(s, &request, 1) == 1);
        for (unsigned left = 6250000; left;) {
            size_t n = left < sizeof(buf) ? left : sizeof(buf);
            ssize_t done = tx ? write(s, buf, n) : read(s, buf, n);
            CHECK(done > 0);
            if (!tx) {
                CHECK(buf[0] == 'A'+i);
                long long now = us();
                if (!last) first = now;
                else {
                    if (now-last > gap) gap = now-last;
                    if (now-last >= 200000) idle += now-last;
                }
                last = now;
            }
            left -= done;
        }
        if (tx && i < 5) {
            struct pollfd f = {s, POLLIN, 0};
            while (poll(&f, 1, 250) == 0) {
                struct tcp_info t = {0};
                socklen_t len = sizeof(t);
                CHECK(!getsockopt(s, IPPROTO_TCP, TCP_INFO, &t, &len));
                printf("TCP seg=%d ms=%lld out=%u sack=%u lost=%u back=%u rto=%u unsent=%u wnd=%u\n",
                       i+1, (us()-before)/1000, t.tcpi_unacked, t.tcpi_sacked, t.tcpi_lost,
                       t.tcpi_backoff, t.tcpi_rto, t.tcpi_notsent_bytes, t.tcpi_snd_wnd);
            }
        }
        if (!tx) {
            long long start = i == 3 ? seek : before;
            if (end && last > end) stalls += last-end;
            end = (last > end ? last : end) + 2000000;
            printf("SEG %d first=%lld gap=%lld idle=%lld total=%lld stall=%lld\n",
                   i+1, first-start, gap, idle, last-start, stalls);
        }
    }
    if (tx) CHECK(read(s, buf, 1) == 0);
    close(s);
    return 0;
}
