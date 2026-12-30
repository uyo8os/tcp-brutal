$ErrorActionPreference='Stop'
function Invoke-VideoTrial($alg,$line,$seed,$rate=800) {
$log="$alg-$line-$seed-$rate.log"
$image=if($line -eq 'fixed'){'fixed.img'}else{"$alg.img"}
& .\q2\qemu-system-x86_64.exe -accel whpx,kernel-irqchip=off -cpu qemu64 -smp 1 -m 2048 -display none -no-reboot -nic none -serial "file:$log" -kernel kernel -initrd $image -append "console=ttyS0 quiet panic=-1 alg=$alg line=$line seed=$seed rate=$rate"
if($LASTEXITCODE -or !(Select-String -Path $log -Pattern '^COMPLETE')){Get-Content $log -Tail 10;throw $log}
$log; (Select-String '^VIDEO|^ Sent' -Path $log).Line
}
