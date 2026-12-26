#!/usr/bin/env bash
# Run after head-build.sh. Only add this observer to the diagnostic guest.
set -euo pipefail
mkdir watch
cp "$PLUS/bench/watch.c" watch/
echo 'obj-m := watch.o' >watch/Makefile
make -C "$KERNEL_DIR" M="$PWD/watch" -j2 modules
cp watch/watch.ko guest/
sed 's/\r$//' "$PLUS/bench/watch-init" >guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../watch-common)
for mode in random burst; do
    echo "1000 1500 $mode 1707 1808" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat watch-common extra >"watch${mode}7.img"
done
sed -e 's/1707) order=.*/1404|1505|1606|1909) order="rescue";;/' "$PLUS/bench/watch-init" >guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../retry-common)
for mode in random burst; do
    echo "1000 1500 $mode 1404 1505 1606 1909" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat retry-common extra >"probe${mode}7.img"
done
