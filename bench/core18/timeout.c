// SPDX-License-Identifier: GPL-2.0
#include <fcntl.h>
#include <poll.h>
#include <arpa/inet.h>
#include <linux/tcp.h>
#include <stdio.h>
#include <stdint.h>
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
    int tx = strcmp(argv[1], "recv"), one = 1, size = 32 << 20;
    int s = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(9021)};
    CHECK(!setsockopt(s, SOL_SOCKET, tx ? SO_SNDBUFFORCE : SO_RCVBUFFORCE, &size, sizeof(size)));
    alarm(45);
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
    if (tx) {
        if (getenv("OPTOUT")) {
            int off = 0;
            CHECK(!setsockopt(s, IPPROTO_TCP, TCP_THIN_LINEAR_TIMEOUTS, &off, sizeof(off)));
        }
        CHECK(write(s, buf, sizeof(buf)) == sizeof(buf));
        CHECK(read(s, buf, 1) == 1);
        CHECK(!close(creat("/tmp/ready",0600)));
        while (access("/tmp/go", F_OK)) usleep(1000);
        struct tcp_info base;
        socklen_t base_len = sizeof(base);
        CHECK(!getsockopt(s, IPPROTO_TCP, TCP_INFO, &base, &base_len));
        long long start = us();
        CHECK(write(s, "x", 1) == 1);
        struct pollfd fd = {.fd=s, .events=POLLIN};
        unsigned last = UINT32_MAX;
        while (!poll(&fd,1,50)) {
            struct tcp_info ti;
            socklen_t len=sizeof(ti);
            CHECK(!getsockopt(s, IPPROTO_TCP, TCP_INFO, &ti, &len));
            ti.tcpi_total_retrans -= base.tcpi_total_retrans;
            if (last != ti.tcpi_total_retrans) {
                last = ti.tcpi_total_retrans;
                // Count this socket's retries, excluding ARP, ND and other traffic.
                if (last == 4) CHECK(!close(creat("/tmp/reopen",0600)));
                printf("retry=%u backoff=%u rto=%u\n",last,ti.tcpi_backoff,ti.tcpi_rto);
            }
        }
        CHECK(read(s,buf,1)==1 && *buf=='x');
        CHECK(!getsockopt(s, IPPROTO_TCP, TCP_INFO, &base, &base_len));
        CHECK(!base.tcpi_unacked);
        printf("echo_ms=%lld\n",(us()-start)/1000);
    } else {
        CHECK(recv(s,buf,sizeof(buf),MSG_WAITALL)==sizeof(buf));
        CHECK(write(s,buf,1)==1);
        CHECK(read(s,buf,1)==1 && *buf=='x');
        CHECK(write(s,buf,1)==1);
    }
    return 0;
}
