#!/bin/bash
# /new = v2.0.20, /old = v2.0.18 (fixture builder), /v2 = 9269159, /v21 = working tree
set -euo pipefail
cd /new
bash bench/core19/prepare.sh
export KERNEL_DIR=$(echo /lib/modules/*/build)
for d in new v2 v21; do
 (cd /$d && make -s -j4)
 cp /$d/brutal.ko /lab/guest/$d.ko
done
cp /lab/guest/new.ko /lab/guest/v20.ko
set -eu
cd /lab
sed -e '/^ echo MASK/d;/^ test .*features/d;/^ if .*cc.*brutal.*then/,/^ fi/d' \
 -e 's/if \[ "$alg" = bbr \]; then cc=bbr;/if [ "$alg" = bbr ] || [ "$alg" = cubic ]; then cc=$alg;/' \
 -e '/^echo START/i if [ "$tbline" = clean ]; then d=50ms; loss="random 0%"; fi\ncat /proc/stat|grep ^cpu\ncat /proc/sys/net/ipv4/tcp_thin_linear_timeouts' \
 -e '/^cat \/tmp\/R/i cat /proc/stat|grep ^cpu' -e 's/if \[ "$secs" = 20 \]/if [ "$tbline" = clean ]/' init >guest/init
cp flow.c measure.c
sed -e 's/times\[30\]/times[6]/;s/i < 30/i < 6/;s/qsort(times, 30/qsort(times, 6/;s/times\[28\], times\[29\]/times[5], times[5]/' vod.c >play.c
gcc -static -O2 -Wall -DTRACK_DUAL -DTRACK_TIMER -DWARM_S=3 -DMEASURE_S=10 measure.c -o guest/flow10
gcc -static -O2 -Wall play.c -o guest/vod
cd guest
find .|grep -Ev '^\./(new|old)\.ko$'|cpio -o -H newc >/lab/main
sha256sum v2.ko v20.ko v21.ko ../kernel
cd /lab
set -eu
cd /lab
mkdir -p test
cp -a guest/. test/
cd test
sed -e 's/unsigned width = getenv.*/unsigned width = 3 * mss;/' \
    -e '/^    long long start = now_ms();$/,/^    usleep(120000);$/c\    long long start = now_ms();\n    if (getenv("OFFLINE")) { sleep(75); return; }\n    usleep(1000*atoi(getenv("TAIL")));\n    long long opened = now_ms();' \
    -e 's/printf("first_ms=/printf("release_ms=%lld delivery_ms=%lld first_ms=/;s/", now_ms() - start);/", opened-start, now_ms()-opened, now_ms() - start);/' \
    /new/bench/core19/head.c >../stub
# Replace only the receiver wait; leave the sender clock independent.
sed '/^    int burst =/,$d' ../stub >../fixed.c
cat >>../fixed.c <<'EOF'
    long long cut = 0;
    unsigned before = info.tcpi_total_retrans, last = 0;
    long long start = now_ms();
    setvbuf(stdout, NULL, _IONBF, 0);
    size_t amount = sizeof(data);
    CHECK(write(s, data, amount) == (ssize_t)amount);
    struct pollfd p = { .fd = s, .events = POLLIN };
    while (!poll(&p, 1, 10)) {
        CHECK(!getsockopt(s, IPPROTO_TCP, TCP_INFO, &info, &len));
        unsigned retry = info.tcpi_total_retrans - before;
        if (retry != last) {
            printf("ms=%lld retry=%u out=%u sack=%u rto=%u backoff=%u thresh=%u\n",
                   now_ms()-start,retry,info.tcpi_unacked,info.tcpi_sacked,
                   info.tcpi_rto,info.tcpi_backoff,info.tcpi_snd_ssthresh);
            last=retry;
        }
        if (getenv("OFFLINE") && !cut && info.tcpi_sacked==135 && info.tcpi_unacked==138) {
            printf("CUT retries=%u ms=%lld\n", retry,now_ms()-start);
            CHECK(!close(creat("/tmp/cut", 0600)));
            while (access("/tmp/go", F_OK)) usleep(1000);
            cut = now_ms();
        }
        if (cut && now_ms()-cut >= 60000) {
            printf("OFFLINE retries=%u\n", retry);
            return 0;
        }
    }
    CHECK(read(s,&reply,1)==1 && reply=='y');
    CHECK(!getsockopt(s,IPPROTO_TCP,TCP_INFO,&info,&len));
    printf("DONE retries=%u\n",info.tcpi_total_retrans-before);
    return 0;
}
EOF
sed -i 's/alarm(getenv.*);/alarm(90);/;s/htons(9021)/htons(9021+atoi(getenv("TAIL")))/' ../fixed.c
gcc -O2 -Wall -Werror -static -DBLOCK_BYTES=199824 ../fixed.c -o headtest
sed -i '/^echo START/,$d' init
cat >>init <<'EOF'
trap 'poweroff -f' EXIT
d=100ms; loss='random 0%'
for TAIL in 1550 2600 3600 4500 2; do
 export TAIL
 echo CASE $alg $TAIL
 tool=/headtest
 if [ "$TAIL" = 2 ];then export OFFLINE=1; fi
 reset_link
 $ipf netns exec r $tool recv &
 r=$!
 sleep .2
 $ipf netns exec s $tool "$cc" &
 s=$!
 if [ "$TAIL" = 2 ]; then
    until test -e /tmp/cut; do kill -0 $s; sleep .01;done
    for link in left right; do tc qdisc replace dev $link root netem loss 100%; done
    touch /tmp/go
    wait $s
 else
    wait $s
    wait $r
 fi
done
echo COMPLETE
poweroff -f
EOF
find .|cpio -o -H newc >../fixed
cd /lab/test
sed -i 's/for TAIL in 1550 2600 3600 4500 2/for TAIL in 1550 2250 3200 5200 5600 6400/' init
find .|cpio -o -H newc >../late
