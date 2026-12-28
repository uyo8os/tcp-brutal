// SPDX-License-Identifier: GPL-2.0
// A writable edge must still fire after unsent data drains.
#include <assert.h>
#include <errno.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdio.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/wait.h>
#include <unistd.h>

static int option(int fd, int key)
{
    int val;
    socklen_t len = sizeof(val);
    assert(!getsockopt(fd, IPPROTO_TCP, key, &val, &len));
    return val;
}

static void transfer(int family, int lowat)
{
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    struct sockaddr_in6 b = {.sin6_family = AF_INET6, .sin6_addr = IN6ADDR_LOOPBACK_INIT};
    struct sockaddr *addr = family == AF_INET ? (void *)&a : (void *)&b;
    socklen_t len = family == AF_INET ? sizeof(a) : sizeof(b);
    int l = socket(family, SOCK_STREAM, 0);
    assert(!bind(l, addr, len) && !listen(l, 1));
    assert(!getsockname(l, addr, &len));
    char buf[32768] = {0};
    int total = 0, target = 8 << 20;
    pid_t child = fork();
    assert(child >= 0);
    if (!child)
    {
        close(l);
        int c = socket(family, SOCK_STREAM, 0);
        assert(!connect(c, addr, len));
        usleep(150000);
        ssize_t n;
        while ((n = read(c, buf, sizeof(buf))) > 0)
            total += n;
        _exit(n == 0 && total == target ? 0 : 1);
    }
    int s = accept(l, NULL, NULL);
    close(l);
    int size = 8 << 20;
    assert(!setsockopt(s, SOL_SOCKET, SO_SNDBUFFORCE, &size, sizeof(size)));
    if (lowat)
        assert(!setsockopt(s, IPPROTO_TCP, TCP_NOTSENT_LOWAT, &lowat, sizeof(lowat)));
    int initial = option(s, TCP_NOTSENT_LOWAT);
    assert(!setsockopt(s, IPPROTO_TCP, TCP_CONGESTION, "brutal", 7));
    struct __attribute__((packed)) { unsigned long long rate; unsigned gain; } cfg = {12500000, 20};
    assert(!setsockopt(s, IPPROTO_TCP, 23301, &cfg, sizeof(cfg)));
    int ep = epoll_create1(0), waits = 0;
    struct epoll_event ev = {.events = EPOLLOUT | EPOLLET};
    assert(!epoll_ctl(ep, EPOLL_CTL_ADD, s, &ev));
    while (total < target)
    {
        size_t left = target - total;
        ssize_t n = send(s, buf, left < sizeof(buf) ? left : sizeof(buf), MSG_DONTWAIT);
        if (n > 0)
            total += n;
        else
        {
            assert(n < 0 && errno == EAGAIN);
            assert(epoll_wait(ep, &ev, 1, 5000) == 1 && (ev.events & EPOLLOUT));
            waits++;
        }
    }
    assert(waits && option(s, TCP_NOTSENT_LOWAT) == initial);
    assert(!setsockopt(s, IPPROTO_TCP, TCP_CONGESTION, "bbr", 4));
    assert(option(s, TCP_NOTSENT_LOWAT) == initial);
    close(ep);
    close(s);
    int status;
    assert(waitpid(child, &status, 0) == child && status == 0);
    printf("EDGE family=%d lowat=%d bytes=%d waits=%d\n", family, lowat, total, waits);
}

int main(void)
{
    for (int i = 0; i < 2; i++)
    {
        transfer(AF_INET, i ? 65536 : 0);
        transfer(AF_INET6, i ? 65536 : 0);
    }
    return 0;
}
