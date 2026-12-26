#define _GNU_SOURCE
#include <arpa/inet.h>
#include <linux/tcp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#ifndef TARGET_BPS
#define TARGET_BPS 1000000
#endif

#define CHECK(x) do { if ((x) < 0) { perror(#x); return 1; } } while (0)
static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

int main(int argc, char **argv) {
    char buf[32768] = {0};
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons(9011)};
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    CHECK(fd);
    if (argc == 2) {
        CHECK(bind(fd, (void *)&addr, sizeof(addr)));
        CHECK(listen(fd, 1));
        int conn = accept(fd, NULL, NULL);
        CHECK(conn);
        CHECK(setsockopt(conn, IPPROTO_TCP, TCP_CONGESTION, argv[1], strlen(argv[1])));
        if (!strcmp(argv[1], "brutal")) {
            struct __attribute__((packed)) { uint64_t rate; uint32_t gain; uint64_t group; }
                p = {TARGET_BPS, 20, 42};
            CHECK(setsockopt(conn, IPPROTO_TCP, 23301, &p, sizeof(p)));
            uint32_t version;
            socklen_t len = sizeof(version);
            CHECK(getsockopt(conn, IPPROTO_TCP, 23302, &version, &len));
            printf("version=%x\n", version);
        }
        while (send(conn, buf, sizeof(buf), MSG_NOSIGNAL) > 0) {}
        struct tcp_info info = {0};
        socklen_t len = sizeof(info);
        CHECK(getsockopt(conn, IPPROTO_TCP, TCP_INFO, &info, &len));
        printf("retrans=%u sent=%llu rtt_us=%u\n", info.tcpi_total_retrans,
               (unsigned long long)info.tcpi_bytes_sent, info.tcpi_rtt);
        return 0;
    }
    addr.sin_addr.s_addr = inet_addr("10.89.0.1");
    struct timeval timeout = {5, 0};
    CHECK(setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)));
    CHECK(connect(fd, (void *)&addr, sizeof(addr)));
    double start = now(), elapsed = 0;
    unsigned long long bytes = 0;
    while (elapsed < 12) {
        int n = read(fd, buf, sizeof(buf));
        CHECK(n);
        if (!n) return 2;
        elapsed = now() - start;
        if (elapsed < 12) bytes += n;
    }
    printf("bytes=%llu mbps=%.4f\n", bytes, bytes * 8.0 / 12000000);
    struct linger rst = {1, 0};
    CHECK(setsockopt(fd, SOL_SOCKET, SO_LINGER, &rst, sizeof(rst)));
    close(fd);
    return 0;
}
