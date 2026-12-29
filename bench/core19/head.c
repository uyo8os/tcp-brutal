// SPDX-License-Identifier: GPL-2.0
// Local QEMU test. Drop a leading sequence range on the receiver socket.
#include <arpa/inet.h>
#include <fcntl.h>
#include <linux/filter.h>
#include <linux/tcp.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#define CHECK(x) do { if (!(x)) { perror(#x); exit(1); } } while (0)

static long long now_ms(void)
{
    struct timespec t;
    CHECK(!clock_gettime(CLOCK_MONOTONIC, &t));
    return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

#ifndef BLOCK_BYTES
#define BLOCK_BYTES 65536
#endif
static char data[BLOCK_BYTES];
#ifndef WARM_BYTES
#define WARM_BYTES 65536
#endif
enum { WARM = WARM_BYTES };

static void receive_test(int fd, struct sockaddr_in addr)
{
    int one = 1;
    unsigned char syn[256];
    socklen_t len = sizeof(syn);
    CHECK(!setsockopt(fd, IPPROTO_TCP, TCP_SAVE_SYN, &one, sizeof(one)));
    CHECK(!bind(fd, (void *)&addr, sizeof(addr)));
    CHECK(!listen(fd, 1));
    int s = accept(fd, NULL, NULL);
    CHECK(s >= 0);
    CHECK(!getsockopt(s, IPPROTO_TCP, TCP_SAVED_SYN, syn, &len));
    CHECK(len >= 40 && syn[0] == 0x45);
    uint32_t seq;
    memcpy(&seq, syn + 24, sizeof(seq));
    seq = ntohl(seq) + 1 + WARM;
    for (int pos = 0; pos < WARM; pos += 65536) {
        CHECK(recv(s, data, 65536, MSG_WAITALL) == 65536);
        if (pos + 65536 < WARM) CHECK(write(s, "w", 1) == 1);
    }
    int mss;
    len = sizeof(mss);
    CHECK(!getsockopt(s, IPPROTO_TCP, TCP_MAXSEG, &mss, &len));
    unsigned width = getenv("EXTENDED") ? 18 * mss : (getenv("DROP_BURST") ? 9 * mss : 1);
    struct sock_filter ins[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, SKF_NET_OFF + 24),
        BPF_STMT(BPF_ALU | BPF_SUB | BPF_K, seq),
        BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, width, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, 0),
        BPF_STMT(BPF_RET | BPF_K, UINT32_MAX),
    };
    struct sock_fprog filter = { .len = 5, .filter = ins };
    CHECK(!setsockopt(s, SOL_SOCKET, SO_ATTACH_FILTER, &filter, sizeof(filter)));
    CHECK(write(s, "g", 1) == 1);
    long long start = now_ms();
    while (access("/tmp/reopen", F_OK)) usleep(1000);
    // Let the fourth retransmission cross the forward 50 ms delay.
    usleep(120000);
    CHECK(!setsockopt(s, SOL_SOCKET, SO_DETACH_FILTER, &one, sizeof(one)));
    CHECK(read(s, data, 1) == 1);
    printf("first_ms=%lld\n", now_ms() - start);
    CHECK(recv(s, data + 1, sizeof(data) - 1, MSG_WAITALL) == sizeof(data) - 1);
    for (size_t i = 0; i < sizeof(data); ++i) CHECK(data[i] == (char)i);
    CHECK(write(s, "y", 1) == 1);
    close(s);
}

int main(int argc, char **argv)
{
    CHECK(argc == 2);
    CHECK(sizeof(data) >= WARM);
    alarm(getenv("EXTENDED") ? 270 : 60);
    int s = socket(AF_INET, SOCK_STREAM, 0), size = 8 << 20;
    CHECK(s >= 0);
    struct sockaddr_in addr = { .sin_family = AF_INET, .sin_port = htons(9021) };
    addr.sin_addr.s_addr = inet_addr("10.89.0.2");
    if (!strcmp(argv[1], "recv")) {
        CHECK(!setsockopt(s, SOL_SOCKET, SO_RCVBUFFORCE, &size, sizeof(size)));
        receive_test(s, addr);
        return 0;
    }
    CHECK(!setsockopt(s, SOL_SOCKET, SO_SNDBUFFORCE, &size, sizeof(size)));
    CHECK(!connect(s, (void *)&addr, sizeof(addr)));
    CHECK(!setsockopt(s, IPPROTO_TCP, TCP_CONGESTION, argv[1], strlen(argv[1])));
    if (!strcmp(argv[1], "brutal")) {
        struct __attribute__((packed)) { uint64_t rate; uint32_t gain; uint64_t group; }
            cfg = {125000000, 20, 42};
        CHECK(!setsockopt(s, IPPROTO_TCP, 23301, &cfg, sizeof(cfg)));
    }
    char reply;
    for (size_t i = 0; i < sizeof(data); ++i) data[i] = (char)i;
    for (int pos = 0; pos < WARM; pos += 65536) {
        CHECK(write(s, data, 65536) == 65536);
        if (pos + 65536 < WARM) CHECK(read(s, &reply, 1) == 1 && reply == 'w');
    }
    CHECK(read(s, &reply, 1) == 1 && reply == 'g');
    struct tcp_info info;
    socklen_t len = sizeof(info);
    CHECK(!getsockopt(s, IPPROTO_TCP, TCP_INFO, &info, &len));
    int burst = getenv("DROP_BURST") != NULL, reopened = 0;
    unsigned before = info.tcpi_total_retrans, last = 0;
    int extended = getenv("EXTENDED") != NULL, offline = getenv("OFFLINE") != NULL;
    long long start = now_ms();
    setvbuf(stdout, NULL, _IONBF, 0);
    CHECK(write(s, data, sizeof(data)) == sizeof(data));
    struct pollfd p = { .fd = s, .events = POLLIN };
    while (!poll(&p, 1, 20)) {
        CHECK(!getsockopt(s, IPPROTO_TCP, TCP_INFO, &info, &len));
        unsigned retry = info.tcpi_total_retrans - before;
        if (offline && !access("/tmp/done", F_OK)) {
            printf("END retries=%u backoff=%u rto=%u elapsed=%lld\n", retry,
                   info.tcpi_backoff, info.tcpi_rto, now_ms() - start);
            return 0;
        }
        if (retry != last) {
            if (extended) printf("time_ms=%lld ", now_ms() - start);
            printf("retry=%u outstanding=%u sacked=%u rto=%u backoff=%u\n", retry,
                   info.tcpi_unacked, info.tcpi_sacked, info.tcpi_rto, info.tcpi_backoff);
            if (extended && !reopened && info.tcpi_backoff == (offline ? 1 : 13)) {
                CHECK(info.tcpi_sacked >= 64 && info.tcpi_unacked == info.tcpi_sacked + 18);
                CHECK(!info.tcpi_notsent_bytes);
                reopened = 1;
                if (offline) {
                    printf("BEGIN retries=%u\n", retry);
                    CHECK(!close(creat("/tmp/cut", 0600)));
                } else {
                    CHECK(!close(creat("/tmp/reopen", 0600)));
                }
            }
            if (!extended && !reopened && (burst ? info.tcpi_backoff == 4 : retry == 4)) {
                reopened = 1;
                CHECK(info.tcpi_sacked >= 16 && info.tcpi_unacked == info.tcpi_sacked + (burst ? 9 : 1));
                CHECK(!close(creat("/tmp/reopen", 0600)));
            }
            last = retry;
        }
    }
    CHECK(read(s, &reply, 1) == 1 && reply == 'y');
    CHECK(!getsockopt(s, IPPROTO_TCP, TCP_INFO, &info, &len));
    CHECK(reopened);
    if (!burst && !extended) CHECK(info.tcpi_total_retrans - before == 5);
    return 0;
}
