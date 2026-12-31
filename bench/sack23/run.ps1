$ErrorActionPreference='Stop'
$tasks=foreach($case in 'poor-15233','bulk-poor-10211','multi-poor-10211','poor-26317','bulk-poor-10009','multi-poor-10009','bulk-ordinary-10009','multi-ordinary-10009','ordinary-10009','bulk-ordinary-10211','multi-ordinary-10211','ordinary-10211','bulk-ordinary-15233','multi-ordinary-15233','ordinary-15233'){
 foreach($a in 'sack','lean','v22','bbr'){ "$a-$case" }
}
$tasks | ForEach-Object -Parallel {
$ErrorActionPreference='Stop'
$a,$l,$s,$extra=$_ -split '-'
$mode='video'
if($extra){$mode=$l;$l=$s;$s=$extra}
$log="sack-$_-800.log"
& .\q3\qemu-system-x86_64.exe -accel whpx,kernel-irqchip=off -cpu qemu64 -smp 1 -m 2048 -display none -no-reboot -nic none -serial "file:$log" -kernel kernel -initrd sack.img -append "console=ttyS0 quiet panic=-1 alg=$a line=$l seed=$s rate=800 mode=$mode"
if($LASTEXITCODE -or !(Select-String -Path $log -Pattern '^COMPLETE')){throw $log}
$log
} -ThrottleLimit 4
$tasks=foreach($case in 'poor-15233','multi-poor-10009','poor-26317','multi-poor-10211','bulk-poor-10009','bulk-poor-10211'){
 foreach($a in 'bbr','v22','lean','sack'){ "$a-$case" }
}
$tasks | ForEach-Object -Parallel {
$ErrorActionPreference='Stop'
$a,$l,$s,$extra=$_ -split '-'
$mode='video'
if($extra){$mode=$l;$l=$s;$s=$extra}
$log="srpt-$_-800.log"
& .\q3\qemu-system-x86_64.exe -accel whpx,kernel-irqchip=off -cpu qemu64 -smp 1 -m 2048 -display none -no-reboot -nic none -serial "file:$log" -kernel kernel -initrd sack.img -append "console=ttyS0 quiet panic=-1 alg=$a line=$l seed=$s rate=800 mode=$mode"
if($LASTEXITCODE -or !(Select-String -Path $log -Pattern '^COMPLETE')){throw $log}
$log
} -ThrottleLimit 4
