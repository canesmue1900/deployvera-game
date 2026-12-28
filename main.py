#!/usr/bin/env python3
"""DeployVera 免费容器：贪吃蛇小游戏 + 容器实测配置页。
纯标准库，无第三方依赖。监听 $PORT（默认 8080）。
"""
import html
import json
import os
import platform
import shutil
import socket
import sys
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

START = time.time()
PORT = int(os.environ.get("PORT") or os.environ.get("SERVER_PORT") or "8080")
_ip_cache = {"value": None, "at": 0.0}


def fmt_bytes(n):
    if n is None:
        return "未知"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} PB"


def fmt_uptime(sec):
    sec = int(sec)
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m, s = divmod(sec, 60)
    parts = []
    if d:
        parts.append(f"{d} 天")
    if h:
        parts.append(f"{h} 小时")
    if m:
        parts.append(f"{m} 分")
    parts.append(f"{s} 秒")
    return " ".join(parts)


def read_first(*paths):
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            continue
    return None


def cgroup_memory():
    """容器内存上限/当前用量（cgroup v2 优先，v1 兜底）。"""
    limit = read_first("/sys/fs/cgroup/memory.max",
                       "/sys/fs/cgroup/memory/memory.limit_in_bytes")
    current = read_first("/sys/fs/cgroup/memory.current",
                         "/sys/fs/cgroup/memory/memory.usage_in_bytes")
    def parse(v):
        if not v or v == "max":
            return None
        try:
            n = int(v)
        except ValueError:
            return None
        # v1 无上限时是一个极大值
        return n if n < (1 << 62) else None
    return parse(limit), parse(current)


def cgroup_cpu():
    """容器 CPU 配额，返回等效 vCPU 数（float）或 None。"""
    v2 = read_first("/sys/fs/cgroup/cpu.max")
    if v2:
        parts = v2.split()
        if len(parts) == 2 and parts[0] != "max":
            try:
                return int(parts[0]) / int(parts[1])
            except (ValueError, ZeroDivisionError):
                pass
        return None
    quota = read_first("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
    period = read_first("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    try:
        q, p = int(quota), int(period)
        if q > 0 and p > 0:
            return q / p
    except (TypeError, ValueError):
        pass
    return None


def read_meminfo():
    info = {}
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                if ":" in line:
                    k, v = line.split(":", 1)
                    info[k.strip()] = v.strip()
    except OSError:
        pass
    return info


def mem_kb(info, key):
    try:
        return int(info.get(key, "0").split()[0]) * 1024
    except (ValueError, IndexError):
        return None


def cpu_model():
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.lower().startswith("model name") and ":" in line:
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "未知"


def load_avg():
    try:
        return " / ".join(f"{x:.2f}" for x in os.getloadavg())
    except (OSError, AttributeError):
        return "未知"


def local_ips():
    ips = set()
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None):
            ips.add(item[4][0])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(ips) or ["未知"]


def dns_servers():
    servers = []
    try:
        with open("/etc/resolv.conf", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "nameserver":
                    servers.append(parts[1])
    except OSError:
        pass
    return servers or ["未知"]


def public_ip():
    now = time.time()
    if _ip_cache["value"] and now - _ip_cache["at"] < 600:
        return _ip_cache["value"]
    value = "未知"
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                value = r.read().decode("utf-8", "ignore").strip() or "未知"
            if value != "未知":
                break
        except Exception:
            continue
    _ip_cache.update(value=value, at=now)
    return value


def collect(client_ip=""):
    mem = read_meminfo()
    host_total = mem_kb(mem, "MemTotal")
    host_avail = mem_kb(mem, "MemAvailable")
    cg_limit, cg_current = cgroup_memory()
    cg_cpu = cgroup_cpu()
    try:
        disk = shutil.disk_usage(os.getcwd())
        disk_info = {
            "total": fmt_bytes(disk.total),
            "used": fmt_bytes(disk.used),
            "free": fmt_bytes(disk.free),
            "used_percent": f"{disk.used / disk.total * 100:.1f}%" if disk.total else "未知",
        }
    except OSError:
        disk_info = {"total": "未知", "used": "未知", "free": "未知", "used_percent": "未知"}
    try:
        with open("/proc/uptime", encoding="utf-8") as f:
            sys_uptime = float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        sys_uptime = None
    return {
        "service": {
            "name": "DeployVera 免费容器",
            "plan": "免费容器 $0/月 · 1 个应用 · 0.5 vCPU / 512 MB RAM / 2 GB SSD · 每月 100 万次请求",
            "process_uptime": fmt_uptime(time.time() - START),
        },
        "container_measured": {
            "cpu_quota_vcpu": f"{cg_cpu:.2f}" if cg_cpu else "未设上限/未读到",
            "memory_limit": fmt_bytes(cg_limit) if cg_limit else "未设上限/未读到",
            "memory_current": fmt_bytes(cg_current) if cg_current is not None else "未知",
            "hostname": socket.gethostname(),
            "os": f"{platform.system()} {platform.release()}",
            "platform": platform.platform(),
            "arch": platform.machine(),
            "python": sys.version.split()[0],
            "cwd": os.getcwd(),
            "listen": f"0.0.0.0:{PORT}",
        },
        "host": {
            "cpu_model": cpu_model(),
            "cpu_cores_visible": os.cpu_count(),
            "load_avg_1_5_15": load_avg(),
            "memory_total": fmt_bytes(host_total),
            "memory_available": fmt_bytes(host_avail),
            "disk": disk_info,
            "system_uptime": fmt_uptime(sys_uptime) if sys_uptime else "未知",
        },
        "network": {
            "local_ips": local_ips(),
            "public_ip": public_ip(),
            "dns_servers": dns_servers(),
            "your_ip": client_ip or "未知",
        },
        "time_utc": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
    }


def rows(pairs):
    return "".join(
        f"<tr><td>{html.escape(str(k))}</td><td>{html.escape(str(v))}</td></tr>"
        for k, v in pairs
    )


def render(info):
    s, c, h, n = info["service"], info["container_measured"], info["host"], info["network"]
    container_rows = rows([
        ("套餐分配", "0.5 vCPU / 512 MB RAM / 2 GB SSD"),
        ("实测 CPU 配额", c["cpu_quota_vcpu"] + " vCPU" if c["cpu_quota_vcpu"][0].isdigit() else c["cpu_quota_vcpu"]),
        ("实测内存上限", c["memory_limit"]),
        ("容器当前内存", c["memory_current"]),
        ("主机名", c["hostname"]), ("操作系统", c["os"]),
        ("平台", c["platform"]), ("架构", c["arch"]),
        ("Python 版本", c["python"]), ("工作目录", c["cwd"]),
        ("监听", c["listen"]), ("进程运行时间", s["process_uptime"]),
    ])
    host_rows = rows([
        ("CPU", h["cpu_model"]), ("可见核数", h["cpu_cores_visible"]),
        ("负载 (1/5/15 分)", h["load_avg_1_5_15"]),
        ("宿主机内存", h["memory_total"]), ("宿主机内存可用", h["memory_available"]),
        ("文件系统总量", h["disk"]["total"]),
        ("文件系统已用", f'{h["disk"]["used"]} ({h["disk"]["used_percent"]})'),
        ("文件系统剩余", h["disk"]["free"]),
        ("系统运行时间", h["system_uptime"]),
        ("本机 IP", ", ".join(n["local_ips"])), ("出口公网 IP", n["public_ip"]),
        ("DNS 服务器", ", ".join(n["dns_servers"])), ("您的 IP", n["your_ip"]),
        ("套餐", s["plan"]), ("服务器时间", info["time_utc"]),
    ])
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeployVera 小游戏 · 容器实测配置</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;font-family:system-ui,-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#0b1020;color:#e8ecf8}}
.wrap{{max-width:980px;margin:0 auto;padding:24px 16px 48px}}
h1{{font-size:26px;margin:8px 0 4px}}.sub{{color:#9aa7c7;margin-bottom:20px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}@media(max-width:720px){{.grid{{grid-template-columns:1fr}}}}
.card{{background:#141b33;border:1px solid #26325c;border-radius:14px;padding:16px}}
.card h2{{font-size:17px;margin:0 0 10px}}
table{{width:100%;border-collapse:collapse;font-size:14px}}
td{{padding:6px 4px;border-bottom:1px solid #22305a;vertical-align:top;word-break:break-all}}
td:first-child{{color:#9aa7c7;width:38%;white-space:nowrap}}
.game{{margin-bottom:16px;text-align:center}}
canvas{{background:#0e152c;border:1px solid #26325c;border-radius:10px;max-width:100%;touch-action:none}}
button{{background:#3b5bdb;color:#fff;border:0;border-radius:8px;padding:9px 18px;font-size:15px;cursor:pointer;margin:6px 3px}}
button:active{{background:#2f4bc0}}.score{{font-size:16px;margin:8px 0}}
.pad button{{width:58px;height:48px;font-size:20px;padding:0}}
a{{color:#8fb0ff}}
</style></head><body><div class="wrap">
<h1>🐍 DeployVera 贪吃蛇</h1>
<div class="sub">免费 Docker 容器 · $0/月 · <a href="/info">/info</a> · <a href="/health">/health</a></div>
<section class="card game"><h2>🎮 网页小游戏</h2>
<div class="score">得分 <b id="score">0</b> · 最高 <b id="best">0</b></div>
<canvas id="cv" width="400" height="400"></canvas><br>
<button id="start">开始 / 重开</button>
<div class="pad">
<button data-d="up">↑</button><br>
<button data-d="left">←</button><button data-d="down">↓</button><button data-d="right">→</button>
</div>
<div class="sub">键盘方向键 / WASD，或点按钮、滑动屏幕</div>
</section>
<div class="grid">
<section class="card"><h2>📦 容器实测配置</h2><table>{container_rows}</table></section>
<section class="card"><h2>💻 宿主机与网络</h2><table>{host_rows}</table></section>
</div></div>
<script>
const cv=document.getElementById('cv'),ctx=cv.getContext('2d'),N=20,S=cv.width/N;
let snake,dir,nextDir,food,score,best=+(localStorage.getItem('deployvera-snake-best')||0),timer=null;
document.getElementById('best').textContent=best;
function placeFood(){{while(true){{food={{x:Math.random()*N|0,y:Math.random()*N|0}};
if(!snake.some(p=>p.x===food.x&&p.y===food.y))return;}}}}
function draw(){{ctx.fillStyle='#0e152c';ctx.fillRect(0,0,cv.width,cv.height);
ctx.fillStyle='#ff6b6b';ctx.beginPath();ctx.arc(food.x*S+S/2,food.y*S+S/2,S/2-2,0,7);ctx.fill();
snake.forEach((p,i)=>{{ctx.fillStyle=i?'#51cf66':'#94d82d';ctx.fillRect(p.x*S+1,p.y*S+1,S-2,S-2);}});}}
function step(){{dir=nextDir;const head={{x:snake[0].x+dir.x,y:snake[0].y+dir.y}};
if(head.x<0||head.y<0||head.x>=N||head.y>=N||snake.some(p=>p.x===head.x&&p.y===head.y)){{
clearInterval(timer);timer=null;ctx.fillStyle='rgba(0,0,0,.55)';ctx.fillRect(0,0,cv.width,cv.height);
ctx.fillStyle='#fff';ctx.font='bold 26px system-ui';ctx.textAlign='center';
ctx.fillText('游戏结束，得分 '+score,cv.width/2,cv.height/2);return;}}
snake.unshift(head);
if(head.x===food.x&&head.y===food.y){{score+=10;document.getElementById('score').textContent=score;
if(score>best){{best=score;localStorage.setItem('deployvera-snake-best',best);document.getElementById('best').textContent=best;}}
placeFood();}}else snake.pop();draw();}}
function start(){{snake=[{{x:10,y:10}},{{x:9,y:10}},{{x:8,y:10}}];dir={{x:1,y:0}};nextDir=dir;score=0;
document.getElementById('score').textContent=0;placeFood();draw();
clearInterval(timer);timer=setInterval(step,140);}}
const DIRS={{up:{{x:0,y:-1}},down:{{x:0,y:1}},left:{{x:-1,y:0}},right:{{x:1,y:0}}}};
function setDir(d){{const v=DIRS[d];if(v&&!(v.x===-dir.x&&v.y===-dir.y))nextDir=v;}}
document.getElementById('start').onclick=start;
document.querySelectorAll('.pad button').forEach(b=>b.onclick=()=>setDir(b.dataset.d));
addEventListener('keydown',e=>{{const k=e.key.toLowerCase();
const m={{arrowup:'up',w:'up',arrowdown:'down',s:'down',arrowleft:'left',a:'left',arrowright:'right',d:'right'}};
if(m[k]){{setDir(m[k]);e.preventDefault();}}}});
let tx,ty;cv.addEventListener('touchstart',e=>{{tx=e.touches[0].clientX;ty=e.touches[0].clientY;}},{{passive:true}});
cv.addEventListener('touchend',e=>{{const dx=e.changedTouches[0].clientX-tx,dy=e.changedTouches[0].clientY-ty;
if(Math.max(Math.abs(dx),Math.abs(dy))<24)return;
setDir(Math.abs(dx)>Math.abs(dy)?(dx>0?'right':'left'):(dy>0?'down':'up'));}});
snake=[{{x:10,y:10}},{{x:9,y:10}},{{x:8,y:10}}];dir={{x:1,y:0}};nextDir=dir;score=0;placeFood();draw();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        client_ip = self.headers.get("X-Forwarded-For", "").split(",")[0].strip() or self.client_address[0]
        if self.path == "/health":
            body, ctype, code = b"ok\n", "text/plain; charset=utf-8", 200
        elif self.path == "/info":
            body = json.dumps(collect(client_ip), ensure_ascii=False, indent=2).encode()
            ctype, code = "application/json; charset=utf-8", 200
        elif self.path in ("/", "/index.html"):
            body = render(collect(client_ip)).encode()
            ctype, code = "text/html; charset=utf-8", 200
        else:
            body, ctype, code = b"not found\n", "text/plain; charset=utf-8", 404
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        print(f"{self.client_address[0]} - {fmt % args}", flush=True)


if __name__ == "__main__":
    print(f"listening on 0.0.0.0:{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
