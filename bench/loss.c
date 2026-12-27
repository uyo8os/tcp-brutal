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

#ifndef MEASURE_S
#define MEASURE_S 6
#endif
#ifndef WARM_S
#define WARM_S 2
#endif
#define SAMPLE_LIMIT (MEASURE_S * 20 + 8)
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
#ifdef TRACK_READ
struct read_point { uint64_t at, bytes; };
static struct read_point points[1048576];
static unsigned reads;
static uint64_t stream;
static void correlate(int idx)
{
    char line[256], path[64];
    snprintf(path,sizeof(path),"/tmp/read%d",idx);
    FILE *out=fopen(path,"w"), *ev=fopen("/proc/arrival","r");
    if (!out || !ev) exit(7);
    fprintf(out,"READS %d %u %llu\n",idx,reads,(unsigned long long)stream);
    while (fgets(line,sizeof(line),ev)) {
        unsigned flow,seq,end,nxt;
        unsigned long long t,offset;
        char kind;
        if (sscanf(line,"EV %c %u %llu %u %u %u %llu",&kind,&flow,&t,&seq,&end,&nxt,&offset)!=7 ||
            flow!=(unsigned)idx || (kind!='C' && kind!='R') || seq!=nxt) continue;
        unsigned lo=0,hi=reads;
        while (lo<hi) {
            unsigned mid=(lo+hi)/2;
            if (points[mid].bytes<=offset) lo=mid+1;
            else hi=mid;
        }
        if (lo<reads)
            fprintf(out,"READ %d %c %llu %u %llu %llu %llu %llu\n",idx,kind,t,seq,offset,
                    (unsigned long long)(lo?points[lo-1].at:0),(unsigned long long)points[lo].at,
                    (unsigned long long)points[lo].bytes);
    }
    fclose(ev);
    fclose(out);
}
#endif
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
    int size = 64 << 20;
    if (!getenv("AUTO_BUFFER"))
        CHECK(setsockopt(fd, SOL_SOCKET, tx ? SO_SNDBUFFORCE : SO_RCVBUFFORCE, &size, sizeof(size)));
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
    socklen_t slen = sizeof(size);
    CHECK(getsockopt(fd, SOL_SOCKET, tx ? SO_SNDBUF : SO_RCVBUF, &size, &slen));
    if (!getenv("AUTO_BUFFER") && size != (128 << 20)) return 6;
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
    uint64_t start = go + WARM_S * 1000000ULL, end = start + MEASURE_S * 1000000ULL;
#ifdef TRACK_GAP
    uint64_t gap_at = start;
#endif
    uint64_t count = 0, last = start, gap = 0, next = start;
    uint32_t rtt[SAMPLE_LIMIT], n = 0;
    unsigned long long stalled = 0;
    unsigned pauses = 0, sacked = 0, holes = 0, blocked = 0, inflight = 0;
#ifdef TRACK_TIMER
    unsigned ack_age = 0, backoff = 0;
    uint64_t frozen = 0, last_change = start;
    uint32_t delivered = 0;
#endif
#ifdef TRACK_DUAL
    uint64_t bins[MEASURE_S] = {0}, head_start = start, cumulative = 0, sack_span = 0;
    unsigned halfsec = 0, longsec = 0;
#endif
    struct tcp_info before = {0};
    struct pollfd p = {.fd = fd, .events = tx ? POLLOUT : POLLIN};
    // Keep sending through the receiver's deadline.
    while (now() < end) {
        int ok = poll(&p, 1, 10);
        CHECK(ok);
        uint64_t t = now();
        if (t >= end) break;
        if (tx && t >= next && n < SAMPLE_LIMIT) {
            struct tcp_info info = sample(fd);
            if (!n) before = info;
#ifdef TRACK_DUAL
            if (!n || info.tcpi_bytes_acked != cumulative) {
                cumulative = info.tcpi_bytes_acked;
                head_start = t;
            } else if (info.tcpi_sacked && info.tcpi_delivered != delivered &&
                       t - head_start > sack_span) {
                sack_span = t - head_start;
            }
#endif
#ifdef TRACK_TIMER
            if (info.tcpi_last_ack_recv > ack_age) ack_age = info.tcpi_last_ack_recv;
            if (info.tcpi_backoff > backoff) backoff = info.tcpi_backoff;
            if (!n || delivered != info.tcpi_delivered) last_change = t;
            delivered = info.tcpi_delivered;
            if (t - last_change > frozen) frozen = t - last_change;
#endif
            if (info.tcpi_sacked > sacked) sacked = info.tcpi_sacked;
            if (info.tcpi_sacked > 0) holes++;
            if ((uint64_t)info.tcpi_unacked * info.tcpi_snd_mss >= info.tcpi_snd_wnd) blocked++;
            if (info.tcpi_unacked > inflight) inflight = info.tcpi_unacked;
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
#ifdef TRACK_READ
        if (!tx) {
            if (reads >= sizeof(points)/sizeof(points[0])) return 8;
            stream += len;
            points[reads++] = (struct read_point){t,stream};
        }
#endif
        if (t < start || t >= end) continue;
        if (t - last >= 200000) { pauses++; stalled += t - last; }
#ifdef TRACK_GAP
        if (t - last > gap) gap_at = last;
#endif
        if (t - last > gap) gap = t - last;
#ifdef TRACK_DUAL
        if (!tx) {
            bins[(t - start) / 1000000] += len;
            halfsec += t - last >= 500000;
            longsec += t - last >= 1000000;
        }
#endif
        last = t;
        count += len;
    }
    if (end - last >= 200000) { pauses++; stalled += end - last; }
#ifdef TRACK_GAP
    if (end - last > gap) gap_at = last;
    if (!tx) printf("gap_at=%llu start=%llu ", (unsigned long long)gap_at, (unsigned long long)start);
#endif
    if (end - last > gap) gap = end - last;
    if (tx) {
        struct tcp_info a = sample(fd);
#ifdef TRACK_READ
        if (getenv("END_RESET")) {
            struct linger reset_after_window = {1,0};
            CHECK(setsockopt(fd, SOL_SOCKET, SO_LINGER, &reset_after_window, sizeof(reset_after_window)));
        }
#endif
        if (!n) return 5;
#ifdef TRACK_DUAL
        printf("sack_span=%llu ", (unsigned long long)sack_span);
#endif
#ifdef TRACK_TIMER
        printf("ack_ms=%u backoff=%u frozen_us=%llu ", ack_age, backoff, (unsigned long long)frozen);
#endif
#ifdef TRACK_REORDER
        printf("reord=%u ", a.tcpi_reord_seen - before.tcpi_reord_seen);
#endif
        printf("sb=%d sacked=%u holes=%u blocked=%u flight=%u rwnd_us=%llu snd_us=%llu dsack=%u rto=%u ",
               size,sacked,holes,blocked,inflight,
               (unsigned long long)(a.tcpi_rwnd_limited-before.tcpi_rwnd_limited),
               (unsigned long long)(a.tcpi_sndbuf_limited-before.tcpi_sndbuf_limited),
               a.tcpi_dsack_dups-before.tcpi_dsack_dups, a.tcpi_total_rto-before.tcpi_total_rto);
        qsort(rtt, n, sizeof(*rtt), compare);
        printf("ver=%x rtt50=%u rtt95=%u retrans=%u sent=%llu samples=%u wnd=%u cwnd=%u\n",
               ver, rtt[n/2], rtt[n*95/100], a.tcpi_total_retrans - before.tcpi_total_retrans,
               (unsigned long long)(a.tcpi_bytes_sent - before.tcpi_bytes_sent), n, a.tcpi_snd_wnd, a.tcpi_snd_cwnd);
    } else {
#ifdef TRACK_DUAL
        printf("halfsec=%u longsec=%u bins=", halfsec + (end - last >= 500000),
               longsec + (end - last >= 1000000));
        for (int i = 0; i < MEASURE_S; i++)
            printf("%s%llu", i ? "," : "", (unsigned long long)bins[i]);
        printf(" ");
#endif
        printf("rb=%d pauses=%u stall_us=%llu ",size,pauses,stalled);
        printf("bytes=%llu gap=%llu\n",(unsigned long long)count,(unsigned long long)gap);
#ifdef TRACK_READ
        correlate(idx);
#endif
        usleep(150000);
        struct linger rst = {1, 0};
        CHECK(setsockopt(fd, SOL_SOCKET, SO_LINGER, &rst, sizeof(rst)));
    }
    close(fd);
    return 0;
}
