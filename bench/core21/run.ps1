$ErrorActionPreference='Stop'
$tmp=$PWD.Path
function Invoke-Trial([string]$line,[string]$alg,[int]$seed=10009,[int]$secs=20,[string]$initrd='cal'){
$log="$line-$seed-$alg.log"
& .\q\qemu-system-x86_64.exe -accel whpx,kernel-irqchip=off -cpu qemu64 -smp 1 -m 2048 -display none -no-reboot -nic none -serial "file:$log" -kernel kernel -initrd $initrd -append "console=ttyS0 quiet panic=1 tbline=$line tbseed=$seed alg=$alg secs=$secs"
if($LASTEXITCODE -or !(Select-String -Path $log -Pattern '^COMPLETE')){Get-Content $log -Tail 12; throw $log}
Select-String -Path $log -Pattern '^cpu |^VIDEO|bytes=|^START|^RESULT'|ForEach-Object {$_.Line -replace 'bins=[0-9,]+',''}
}
Invoke-Trial clean cubic 10211 20 main
$content=Get-Content -Raw clean-10211-cubic.log
if(!($content -match 'stall_us=\d+ bytes=(\d+)') -or [long]$Matches[1] -lt 2250000000 -or $content -notmatch 'dropped 0,'){throw 'Calibration failed'}
$cpu=[regex]::Matches($content,'(?m)^cpu  (.+)$')
$begin=$cpu[0].Groups[1].Value.Trim().Split(' ')
$end=$cpu[1].Groups[1].Value.Trim().Split(' ')
$total=0
for($i=0;$i -lt 8;$i++){$total+=[int]$end[$i]-[int]$begin[$i]}
if(([int]$end[3]-[int]$begin[3]) -lt 0.1*$total){throw 'CPU saturated'}
$ErrorActionPreference='Stop'
foreach($seed in 10009,10211,10427){
$order = switch($seed){10009 {'v2','v21','v20','bbr'} 10211 {'v20','bbr','v21','v2'} 10427 {'bbr','v20','v2','v21'}}
foreach($line in 'normal','poor'){foreach($alg in $order){Invoke-Trial $line $alg $seed 10 main}}}
function Run-Pair($mode,$a,$b,$seed,$duration,$img){
$jobs=foreach($alg in $a,$b){$log="$mode-$seed-$alg.log"; $arg="-accel whpx,kernel-irqchip=off -cpu qemu64 -smp 2 -m 1536 -display none -no-reboot -nic none -serial file:$log -kernel kernel -initrd $img -append `"console=ttyS0 quiet panic=1 tbline=$mode tbseed=$seed alg=$alg secs=$duration`""; Start-Process -FilePath .\q\qemu-system-x86_64.exe -WindowStyle Hidden -ArgumentList $arg -PassThru -RedirectStandardError "$log.err" -WorkingDirectory $tmp}
foreach($j in $jobs){if(!$j.WaitForExit(200000)){$j.Kill();throw 'VM timeout'}}
foreach($alg in $a,$b){$log="$mode-$seed-$alg.log";if(!(Select-String -Path $log -Pattern '^COMPLETE')){Get-Content "$log.err"; Get-Content $log -Tail 5;throw $log}; Select-String -Path $log -Pattern '^cpu |^VIDEO|^halfsec|^START|^RESULT'|ForEach-Object {$_.Line -replace 'bins=[0-9,]+',''}}
}
Run-Pair fixed v20 v21 10009 20 fixed
Run-Pair late v20 v21 10009 20 late
