foreach($s in 15233,10211,10009,13171,16127){$algs='v21','fast','seek';if($s -eq 10009){$algs='fast','seek','v21'};if($s -eq 13171){$algs='seek','v21','fast'};$algs | ForEach-Object -Parallel {$ErrorActionPreference='Stop'
function Invoke-VideoTrial($alg,$line,$seed,$rate=800) {
$log="final-$alg-$line-$seed-$rate.log"
& .\q3\qemu-system-x86_64.exe -accel whpx,kernel-irqchip=off -cpu qemu64 -smp 1 -m 2048 -display none -no-reboot -nic none -serial "file:$log" -kernel kernel -initrd "final.img" -append "console=ttyS0 quiet panic=-1 alg=$alg line=$line seed=$seed rate=$rate"
if($LASTEXITCODE -or !(Select-String -Path $log -Pattern '^COMPLETE')){Get-Content $log -Tail 10;throw $log}
$log; (Select-String '^SEG [14]|^ Sent' -Path $log).Line
}

Invoke-VideoTrial $_ poor $using:s; if($using:s -in 10211,10009){Invoke-VideoTrial $_ ordinary $using:s} } -ThrottleLimit 3}
