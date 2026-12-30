$ErrorActionPreference='Stop'
function Invoke-TestFlow($alg,$rate=800,$n=8,$kind='clean',$cap=270,$depth=400,$delay=100,$dual=0,$seed=10009,$secs=10){
$log="$alg-$rate-$n-$kind-$cap-$depth-$delay-$dual-$seed.log"
& .\q\qemu-system-x86_64.exe -accel whpx,kernel-irqchip=off -cpu qemu64 -smp 1 -m 2048 -display none -no-reboot -nic none -serial "file:$log" -kernel kernel -initrd image -append "console=ttyS0 quiet panic=-1 alg=$alg rate=$rate n=$n kind=$kind cap=$cap depth=$depth delay=$delay dual=$dual seed=$seed secs=$secs"
if($LASTEXITCODE -or !(Select-String -Path $log -Pattern '^COMPLETE')){Get-Content $log -Tail 14;throw $log}
$log; (Select-String '^RX' -Path $log).Line -join ';';(Select-String '^ Sent' -Path $log).Line
}
