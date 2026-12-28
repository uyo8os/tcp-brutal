// SPDX-License-Identifier: GPL-2.0
// Isolated guest. One persistent TCP stream, twelve sequential 512 KiB responses.
#include <arpa/inet.h>
#include <netinet/tcp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/wait.h>

#define CHECK(x) do { if (!(x)) { perror(#x); exit(1); } } while (0)
static double ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000.0 + t.tv_nsec / 1e6;
}

int main(int argc, char **argv)
{
    static char data[512 * 1024];
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    socklen_t n = sizeof(a);
    int l = socket(AF_INET, SOCK_STREAM, 0), status;
    CHECK(argc == 2);
    alarm(60);
    CHECK(bind(l, (void *)&a, n) == 0);
    CHECK(getsockname(l, (void *)&a, &n) == 0);
    CHECK(listen(l, 1) == 0);
    pid_t child = fork();
    CHECK(child >= 0);
    if (!child) {
        int s = accept(l, NULL, NULL);
        CHECK(setsockopt(s, IPPROTO_TCP, TCP_CONGESTION, argv[1], strlen(argv[1])) == 0);
        if (!strcmp(argv[1], "brutal")) {
            struct __attribute__((packed)) { uint64_t rate; uint32_t gain; uint64_t group; }
                config = {12500000, 20, 1};
            CHECK(setsockopt(s, IPPROTO_TCP, 23301, &config, sizeof(config)) == 0);
        }
        for (int i = 0; i < 12; i++) {
            CHECK(read(s, data, 1) == 1);
            CHECK(write(s, data, sizeof(data)) == sizeof(data));
        }
        return 0;
    }
    int c = socket(AF_INET, SOCK_STREAM, 0);
    CHECK(connect(c, (void *)&a, n) == 0);
    double start = ms(), worst = 0, gap = 0;
    int slow = 0;
    for (int i = 0; i < 12; i++) {
        double t = ms(), prev = t;
        CHECK(write(c, data, 1) == 1);
        for (size_t have = 0; have < sizeof(data); ) {
            ssize_t got = read(c, data, sizeof(data) - have);
            CHECK(got > 0);
            have += got;
            double now = ms();
            if (now - prev > gap) gap = now - prev;
            prev = now;
        }
        if (prev - t > worst) worst = prev - t;
        slow += prev - t >= 1000;
    }
    double total = ms() - start;
    CHECK(waitpid(child, &status, 0) == child && status == 0);
    printf("Mbps=%.2f max_segment_ms=%.1f max_wait_ms=%.1f slow=%d\n",
           12.0 * sizeof(data) * 8 / total / 1000, worst, gap, slow);
    return 0;
}
