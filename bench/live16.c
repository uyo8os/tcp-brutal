#include <assert.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

int main(void)
{
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    socklen_t len = sizeof(a);
    int l = socket(AF_INET, SOCK_STREAM, 0);
    assert(bind(l, (void *)&a, len) == 0 && listen(l, 1) == 0);
    assert(getsockname(l, (void *)&a, &len) == 0);
    unsigned char buf[8192];
    unsigned long total = 0;
    pid_t child = fork();
    assert(child >= 0);
    if (!child)
    {
        close(l);
        int c = socket(AF_INET, SOCK_STREAM, 0);
        assert(connect(c, (void *)&a, len) == 0);
        ssize_t n;
        while ((n = read(c, buf, sizeof(buf))) > 0)
        {
            for (int i = 0; i < n; ++i)
                assert(buf[i] == (unsigned char)(total++));
            FILE *f = fopen("/progress.new", "w");
            assert(f);
            fprintf(f, "%lu\n", total);
            fclose(f);
            assert(!rename("/progress.new", "/progress"));
        }
        assert(n == 0 && total);
        printf("received %lu\n", total);
        return 0;
    }
    int s = accept(l, NULL, NULL);
    close(l);
    struct __attribute__((packed))
    {
        unsigned long long rate;
        unsigned gain;
    } opt = {1250000, 20};
    assert(!setsockopt(s, IPPROTO_TCP, TCP_CONGESTION, "brutal", 7));
    assert(!setsockopt(s, IPPROTO_TCP, 23301, &opt, sizeof(opt)));
    for (unsigned i = 0; i < sizeof(buf); ++i)
        buf[i] = i;
    while (access("/stop", F_OK))
    {
        ssize_t n = write(s, buf + total % sizeof(buf), sizeof(buf) - total % sizeof(buf));
        assert(n > 0);
        total += n;
    }
    char cc[32];
    len = sizeof(cc);
    assert(!getsockopt(s, IPPROTO_TCP, TCP_CONGESTION, cc, &len) && !strcmp(cc, "brutal"));
    close(s);
    int status;
    assert(waitpid(child, &status, 0) == child && status == 0);
    FILE *f = fopen("/progress", "r");
    unsigned long received;
    assert(f && fscanf(f, "%lu", &received) == 1 && received == total);
    printf("sent %lu via %s\n", total, cc);
    return 0;
}
