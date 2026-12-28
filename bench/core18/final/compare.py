"""Serve a self-contained local report without a web server."""
import csv
from html import escape
from pathlib import Path

serial = Path("segments.py").exists()
baseline = "24f6840" if serial else "60a7d0b"

def records(file):
    with open(file + ".csv") as f:
        return list(csv.DictReader(f))

raw = records("runs")
summary = records("summary")
names = {"BBR":"BBR","2.0.17":"v2.0.17","2.0.18-" + baseline:"优化前","2.0.18":"本次候选"}
out = ["""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TCP Brutal 2.0.18 · 四组对比</title><style>
body{margin:auto;max-width:1210px;padding:25px;background:#f3f6fa;color:#153353;font:15px/1.62 system-ui,sans-serif}
section{background:white;border:1px solid #d8e1ed;border-radius:14px;padding:20px;overflow:auto;margin:18px 0}
h1,h2{margin:0 0 9px;line-height:1.4}h2{font-size:20px}
p,small{color:#576980}table{width:100%;white-space:nowrap;border-collapse:collapse;font-variant-numeric:tabular-nums}
td,th{padding:10px;text-align:right;border-bottom:1px solid #e1e8f0}th{font-size:13px;color:#516983}
td:first-child,th:first-child{text-align:left}tr.new{background:#e7f7f3;color:#006451}button{font:inherit;color:#144977;background:white;border:1px solid #adc5db;padding:6px 15px;border-radius:8px;cursor:pointer;margin:3px}
button[aria-pressed=true]{background:#164b75;color:white}.bar{display:block;height:4px;border-radius:2px;background:#458abe;margin-top:4px}.new .bar{background:#00846a}
@media print{body{padding:0;font-size:10px}td,th{font-size:10px;padding:5px}section{break-inside:avoid}button{display:none}}
</style><small>LINUX 6.12.122　/　TCP BRUTAL　/　三项增强功能关闭</small>
<h1>单流吞吐、短暂停顿和分段播放</h1>
<p>优化前为 60a7d0b。100 Mbps，1,536 MiB 来宾机，同时最多两台。每组 3 秒预热、60 秒测速，另建连接播放 60 秒固定码率视频。可按种子核对各轮波动。</p><nav></nav>"""]

def table(group, columns):
    out.append("<table><thead><tr><th>算法</th>")
    for _,label in columns:
        out.append("<th>"+label+"</th>")
    out.append("</tr></thead><tbody>")
    for r in sorted(group,key=lambda x:list(names).index(x["version"])):
        tag = ' class="new"' if r["version"]=="2.0.18" else ""
        out.append("<tr"+tag+"><td>"+names[r["version"]]+"</td>")
        for k,_ in columns:
            v=r[k]
            if k not in ("seed","short_count","medium_count","pauses200","end_wnd","pressure","events","gaps1s","stalled_runs"):
                v=f"{float(v):.3f}" if k=="unsent_MiB" else f"{float(v):.2f}"
            val=escape(v)
            if k=="Mbps":
                val+=f'<span class="bar" style="width:{min(100,float(v))}%"></span>'
            out.append("<td>"+val+"</td>")
        out.append("</tr>")
    out.append("</tbody></table>")

for seed in ("median","10009","10211","10427"):
    out.append('<div id="s'+seed+'" class="panel">')
    for p,title in [("normal","普通 · 100 ms / 1% 随机丢包"),("poor","劣质 · 200 ms / 约 5% 突发丢包")]:
        group=[r for r in (summary if seed=="median" else raw) if r["seconds"]=="60"
               and r["profile"]==p and (seed=="median" or r["seed"]==seed)]
        out.append("<section><h2>"+title+"</h2>")
        table(group,[("Mbps","单流<br>Mbps ↑"),("short_count","200–499 ms<br>次 ↓"),("medium_count","500–999 ms<br>次 ↓"),
                     ("pause_s","≥200 ms<br>累计秒 ↓"),("gap_ms","最长断档<br>毫秒 ↓"),("extra95_ms","额外 RTT<br>P95 毫秒 ↓"),
                     ("startup_s","首段<br>秒 ↓"),("stall_s","播放卡顿<br>秒 ↓"),("unsent_MiB","未发积压<br>MiB ↓")])
        out.append("</section>")
    out.append("</div>")

out.append("<section><h2>最差一轮与卡顿覆盖</h2><p>各列分别取极值或合计，可能来自不同种子。</p>")
for p,title in [("normal","普通线路"),("poor","劣质线路")]:
    out.append("<b>"+title+"</b>")
    table([r for r in summary if r["seconds"]=="60" and r["profile"]==p],
          [("min_Mbps","最低 Mbps"),("worst_gap_ms","最长断档 ms"),("gaps1s","≥1 秒断档总次数"),("worst_stall_s","最差卡顿 秒"),("stalled_runs","卡顿轮数 / 3")])
out.append("</section><section><h2>448 MiB 内存压力复测</h2><p>20 秒单流，单独统计。收发进程共享同一内核，不能据此估算跨主机提速倍数。</p>")
table([r for r in raw if r["mem"]=="448"],[("seed","种子"),("Mbps","Mbps"),("end_wnd","末窗 B"),("pressure","压力事件"),("unsent_MiB","未发送 MiB"),("gap_ms","断档 ms")])
out.append("""</section><section><h2>如何读表</h2>
<p>累计秒包括所有至少 200 ms 的数据读取间隔，取完整间隔。最长断档为同一轮的最大间隔。额外 RTT 是平滑 RTT 的 P95 减基础往返时间，含调度成本。未发积压为周期快照中位数。</p>
<p>视频采用 25 Mbps、30 个两秒分段，播放卡顿不含首段下载。此处没有使用真实 YouTube、自适应码率、QUIC 或代理应用。相同种子不保证丢失相同数据。每组仅三次，需同时检查最差轮次。</p>
<a href="runs.csv">逐轮数据</a>　<a href="summary.csv">分组统计</a>　<a href="logs.zip">原始日志</a></section>
<script>for(const key of ['median','10009','10211','10427']){
const b=document.createElement('button');b.textContent=key==='median'?'三轮中位数':'种子 '+key;
b.onclick=()=>{document.querySelectorAll('.panel').forEach(p=>p.hidden=p.id!=='s'+key);
document.querySelectorAll('button').forEach(el=>el.setAttribute('aria-pressed',el===b))};
document.querySelector('nav').append(b)}document.querySelector('button').click()</script></html>""")
html = "".join(out).replace("60a7d0b", baseline)
if serial:
    html = html.replace("同时最多两台", "一次一台").replace(
        '<a href="runs.csv">', '<a href="segments.csv">分段诊断</a>　<a href="runs.csv">')
Path("index.html").write_text(html)
