"""Render the measured runs into one portable, offline HTML comparison."""
from pathlib import Path
import csv
from html import escape

def read(name):
    with open(name + '.csv') as f:
        return list(csv.DictReader(f))

rows = read('runs')
summary = read('summary')
head = """<!DOCTYPE html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TCP Brutal 2.0.18 · 单流与接收窗口</title>
<style>
body{margin:auto;padding:28px;max-width:1130px;font:15px/1.65 system-ui,sans-serif;background:#f4f7fa;color:#15344d}
h1,h2{line-height:1.27;margin:.4em 0}small,p{color:#435f77}
section{margin:18px 0;padding:20px;background:white;border:1px solid #dbe4ed;border-radius:12px;overflow:auto}
table{white-space:nowrap;border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
td,th{text-align:right;border-bottom:1px solid #e2e8ef;padding:9px}th{font-size:13px;color:#48657c}
td:first-child,th:first-child{text-align:left}tr.new{color:#006453;background:#eaf8f3}
button{margin:4px;padding:8px 14px;border:1px solid #a7b8c8;color:#16476d;background:white;border-radius:7px;cursor:pointer}
.active{background:#16476d;color:white}.legend{display:flex;flex-wrap:wrap;gap:20px}
svg{width:100%;min-width:490px;font-size:14px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(500px,100%),1fr));gap:15px}
@media print{button{display:none}section{break-inside:avoid}td,th{font-size:11px;padding:4px}}
</style><small>TCP BRUTAL / 核心算法验证　•　Linux 6.12.122　•　三个增强开关全关</small>
<h1>单线程、分段播放与接收窗口</h1>
<p>正式对照使用 1,536 MiB 来宾机，每轮 3 秒预热、60 秒单连接下载、独立建连请求 30 个两秒视频分段。每组按相同种子运行，分批最多三台虚拟机。默认显示三次中位数，点击种子查看对应轮次。</p>
<div id="tabs"></div>"""
out=[head]
def table(rs, names, keys):
    out.append('<table><thead><tr>'+''.join('<th>'+n+'</th>' for n in names)+'</tr></thead><tbody>')
    for r in rs:
        out.append('<tr class="'+('new' if r['version']=='2.0.18' else 'other')+'">')
        for k in keys:
            v=r[k]
            if k not in ('version','seed','min_rx_threshold','end_wnd','saw5824','pressure','n','gaps1s'):
                v=f'{float(v):.2f}'
            out.append('<td>'+escape(v)+'</td>')
        out.append('</tr>')
    out.append('</tbody></table>')
for seed in ['median','10009','10211','10427']:
    out.append('<div class="panel" id="s'+seed+'">')
    for p,t in [('normal','普通线路 · 100 ms / 1% 随机丢包'),('poor','劣质线路 · 200 ms / 约 5% 突发丢包')]:
        rs=[r for r in (summary if seed=='median' else rows) if r['seconds']=='60' and r['profile']==p and (seed=='median' or r['seed']==seed)]
        rs.sort(key=lambda r: ['BBR','2.0.17','2.0.18'].index(r['version']))
        out.append('<section><h2>'+t+'</h2>')
        table(rs, ['算法','单流<br>Mbps','额外 RTT<br>P95 毫秒','最长交付间隔<br>毫秒','窗口受限<br>秒','未发送<br>MiB','首段<br>秒','播放卡顿<br>秒'],
              ['version','Mbps','extra95_ms','gap_ms','rwnd_s','unsent_MiB','startup_s','stall_s'])
        out.append('</section>')
    out.append('</div>')
out.append("""<section><h2>小内存复现 · 448 MiB</h2>
<p>单独测试 20 秒，使用劣质线路参数，不合并到大内存下的长测。两端共享同一台虚拟机内核。末窗为发送端最后一次采样的对端通告窗口，最小阈值来自接收端 TCP_INFO。压力事件是两端所在网络命名空间 TCPMemoryPressures 增量之和。</p>""")
table([r for r in rows if r['mem']=='448'],['算法','种子','Mbps','末窗 B','最小阈值 B','压力事件','未发送 MiB','最长间隔 ms'],['version','seed','Mbps','end_wnd','min_rx_threshold','pressure','unsent_MiB','gap_ms'])
out.append("""</section><section><h2>5,824 字节如何形成</h2>
<p>种子 10427，448 MiB，20 秒短测。接收通告窗口与发送端未发送数据按约一秒间隔采样，阈值跨越 8 KiB 时额外记录。接收阈值 4 × 1,448 = 5,792，按 64 字节对齐后为 5,824。两者是不同字段。</p><div class="legend"><b style="color:#b4562d">● 2.0.17</b><b style="color:#007864">● 2.0.18</b></div><div class="grid">""")
import re
for side,k,desc in [('R','wnd','接收端通告窗口 / MiB'),('S','unsent','发送端尚未发出的数据 / MiB')]:
    ymax=6 if side=='R' else 24
    out.append('<div><h3>'+desc+'</h3><svg viewBox="0 0 510 225">')
    for i in range(4):
        y=185-i*54
        out.append(f'<text x="6" y="{y+4}">{ymax*i//3}</text><path stroke="#dae2e9" d="M36 {y}H494"/>')
    for i in range(0,24,5):
        out.append(f'<text x="{36+i*19.7}" y="209">{i}s</text>')
    for a,color in [('old','#b4562d'),('new','#007864')]:
        s=Path('data/448-20-poor-10427-'+a).read_text()
        pts=[]
        for t,val in re.findall(r'TRACE '+side+r' ms=(\d+) .*?\b'+k+r'=(\d+)',s):
            x=36+float(t)/1000*19.7
            y=185-float(val)/1048576*162/ymax
            pts.append(f'{x:.1f},{y:.1f}')
        assert pts
        out.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.5" points="{" ".join(pts)}"/>')
    out.append('</svg></div>')
out.append("""</div></section><section><h2>口径与限制</h2>
<p>100 Mbps 网桥限速。额外 RTT 为平滑 RTT 的 P95 减基础 RTT，包含调度开销。未发送量为测量中发送端采样中位数，含预热。最长交付间隔指连续测速期间客户端两次收到数据的最大间隔，含边界。</p>
<p>固定 25 Mbps，首段下载完成开始播放，播放卡顿不含首段等待。只模拟 TCP 分段请求，不含实际 YouTube 的 CDN、QUIC 或自适应清晰度。QEMU 软件虚拟化会影响绝对速度；同一种子不能保证丢失相同序号。未改动全局内核参数。</p></section>
<script>for(const key of ['median','10009','10211','10427']){
const b=document.createElement('button');b.textContent=key==='median'?'三轮中位数':'种子 '+key;
b.onclick=()=>{document.querySelectorAll('.panel').forEach(el=>el.hidden=el.id!=='s'+key);
document.querySelectorAll('button').forEach(el=>el.classList.toggle('active',el===b))};
document.getElementById('tabs').append(b)}document.querySelector('button').click()</script></html>""")
Path('index.html').write_text(''.join(out))
