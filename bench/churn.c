// SPDX-License-Identifier: GPL-2.0
// Isolated guest only. Leave queued data while switching congestion control.
#include <arpa/inet.h>
#include <netinet/tcp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define PAIRS 128
#define CHECK(x) do { if ((x) < 0) { perror(#x); exit(1); } } while (0)

static void set_cc(int fd, const char *name)
{
    CHECK(setsockopt(fd, IPPROTO_TCP, TCP_CONGESTION, name, strlen(name)));
    if (!strcmp(name, "brutal")) {
        struct __attribute__((packed)) { uint64_t rate; uint32_t gain; uint64_t group; }
            config = {125000000, 20, 1};
        CHECK(setsockopt(fd, IPPROTO_TCP, 23301, &config, sizeof(config)));
        uint32_t version;
        socklen_t n = sizeof(version);
        CHECK(getsockopt(fd, IPPROTO_TCP, 23302, &version, &n));
#ifndef EXPECT_VERSION
#define EXPECT_VERSION 0x20009
#endif
        if (version != EXPECT_VERSION) exit(2);
    }
}

int main(void)
{
    int listener = socket(AF_INET, SOCK_STREAM, 0), rx[PAIRS], tx[PAIRS];
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    socklen_t n = sizeof(a);
    struct linger abortive = {1, 0};
    unsigned char buf[2048];
    alarm(30);
    CHECK(listener);
    CHECK(bind(listener, (void *)&a, sizeof(a)));
    CHECK(getsockname(listener, (void *)&a, &n));
    CHECK(listen(listener, PAIRS));
    for (int i = 0; i < PAIRS; i++) {
        rx[i] = socket(AF_INET, SOCK_STREAM, 0);
        CHECK(rx[i]);
        CHECK(connect(rx[i], (void *)&a, sizeof(a)));
        tx[i] = accept(listener, NULL, NULL);
        CHECK(tx[i]);
        set_cc(tx[i], "brutal");
    }
    close(listener);
    for (int round = 0; round < 8; round++) {
        for (int i = 0; i < PAIRS; i++) {
            memset(buf, round + i, sizeof(buf));
            if (send(tx[i], buf, sizeof(buf), MSG_NOSIGNAL) != sizeof(buf)) return 3;
            if ((round + i) % 2 == 0) {
                set_cc(tx[i], "reno");
                set_cc(tx[i], "brutal");
            }
        }
        usleep(5000);
    }
    for (int i = 0; i < PAIRS; i++) {
        if (i % 2) {
            for (int round = 0; round < 8; round++) {
                if (recv(rx[i], buf, sizeof(buf), MSG_WAITALL) != sizeof(buf)) return 4;
                for (unsigned j = 0; j < sizeof(buf); j++)
                    if (buf[j] != (unsigned char)(round + i)) return 5;
            }
        }
        CHECK(setsockopt(rx[i], SOL_SOCKET, SO_LINGER, &abortive, sizeof(abortive)));
        close(rx[i]);
        close(tx[i]);
    }
    puts("PASS pairs=128 switches=512 verified=64");
    return 0;
}
