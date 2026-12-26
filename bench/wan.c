// One endpoint per process. CLOCK_MONOTONIC is shared across netns.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <linux/tcp.h>
#include <poll.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define CHECK(x) do { if ((x) < 0) { perror(#x); exit(1); } } while (0)
static uint64_t now(void)
{
    struct timespec t;
    CHECK(clock_gettime(CLOCK_MONOTONIC, &t));
    return t.tv_sec * 1000000ULL + t.tv_nsec / 1000;
}
static struct tcp_info sample(int fd)
{
    struct tcp_info t = {0};
    socklen_t len = sizeof(t);
    CHECK(getsockopt(fd, IPPROTO_TCP, TCP_INFO, &t, &len));
    return t;
}
static int compare(const void *a, const void *b)
{
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return (x > y) - (x < y);
}
static unsigned char buf[65536];
int main(int argc, char **argv)
{
    if (argc == 1) {
        printf("%llu\n", (unsigned long long)now() + 150000);
        return 0;
    }
    if (argc != 5) return 2;
    int tx = strcmp(argv[1], "recv") != 0, idx = atoi(argv[2]), one = 1;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    CHECK(fd);
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons(9020 + idx)};
    uint32_t ver = 0;
    if (tx) {
        CHECK(setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one)));
        CHECK(bind(fd, (void *)&addr, sizeof(addr)));
        CHECK(listen(fd, 8));
        int c = accept(fd, NULL, NULL);
        CHECK(c);
        close(fd);
        fd = c;
        CHECK(setsockopt(fd, IPPROTO_TCP, TCP_CONGESTION, argv[1], strlen(argv[1])));
        if (!strcmp(argv[1], "brutal")) {
            struct __attribute__((packed)) { uint64_t rate; uint32_t gain; uint64_t group; }
                p = {125000ULL * atoi(argv[3]), 20, 42};
            CHECK(setsockopt(fd, IPPROTO_TCP, 23301, &p, sizeof(p)));
            socklen_t len = sizeof(ver);
            CHECK(getsockopt(fd, IPPROTO_TCP, 23302, &ver, &len));
        }
    } else {
        addr.sin_addr.s_addr = inet_addr("10.89.0.1");
        CHECK(connect(fd, (void *)&addr, sizeof(addr)));
    }
    FILE *ready = fopen(argv[4], "w");
    if (!ready) return 3;
    fclose(ready);
    unsigned long long go = 0;
    while (!go) {
        FILE *f = fopen("/tmp/go", "r");
        if (f) {
            if (fscanf(f, "%llu", &go) != 1) go = 0;
            fclose(f);
        }
        usleep(1000);
    }
    while (now() < go) usleep(500);
    uint64_t start = go + 2000000, end = start + 6000000;
    uint64_t count = 0, last = start, gap = 0, next = start;
    uint32_t rtt[128], n = 0;
    struct tcp_info before = {0};
    struct pollfd p = {.fd = fd, .events = tx ? POLLOUT : POLLIN};
    // Keep sending through the receiver's deadline.
    while (now() < end) {
        int ok = poll(&p, 1, 10);
        CHECK(ok);
        uint64_t t = now();
        if (t >= end) break;
        if (tx && t >= next && n < 128) {
            struct tcp_info info = sample(fd);
            if (!n) before = info;
            rtt[n++] = info.tcpi_rtt;
            next = t + 50000;
        }
        if (!ok) continue;
        int len = tx ? send(fd, buf, sizeof(buf), MSG_NOSIGNAL | MSG_DONTWAIT)
                     : recv(fd, buf, sizeof(buf), MSG_DONTWAIT);
        if (len < 0 && (errno == EAGAIN || errno == EINTR)) continue;
        CHECK(len);
        if (!len) return 4;
        t = now();
        if (t < start || t >= end) continue;
        if (t - last > gap) gap = t - last;
        last = t;
        count += len;
    }
    if (end - last > gap) gap = end - last;
    if (tx) {
        struct tcp_info a = sample(fd);
        if (!n) return 5;
        qsort(rtt, n, sizeof(*rtt), compare);
        printf("ver=%x rtt50=%u rtt95=%u retrans=%u sent=%llu samples=%u wnd=%u cwnd=%u\n",
               ver, rtt[n/2], rtt[n*95/100], a.tcpi_total_retrans - before.tcpi_total_retrans,
               (unsigned long long)(a.tcpi_bytes_sent - before.tcpi_bytes_sent), n, a.tcpi_snd_wnd, a.tcpi_snd_cwnd);
    } else {
        printf("bytes=%llu gap=%llu\n",(unsigned long long)count,(unsigned long long)gap);
        usleep(150000);
        struct linger rst = {1, 0};
        CHECK(setsockopt(fd, SOL_SOCKET, SO_LINGER, &rst, sizeof(rst)));
    }
    close(fd);
    return 0;
}
