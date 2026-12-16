#!/usr/bin/env python
"""Export every Structurizr view of a DSL workspace to PNG and SVG.

How it works (no extra downloads needed):
  1. `java -jar structurizr-*.war validate` - any ERROR line stops the export.
  2. The workspace folder is copied to a temp folder and served with
     `structurizr-*.war local` on a free localhost port.
  3. The installed Microsoft Edge is started headless (own temp profile) and
     driven over the Chrome DevTools Protocol with a tiny stdlib websocket
     client. For every view the page's own JS API is used:
       structurizr.diagram.changeView(key, cb)
       structurizr.diagram.exportCurrentDiagramToSVG({metadata: true})
       structurizr.diagram.exportCurrentDiagramKeyToSVG()   (the diagram key)
     so the layout (autoLayout) and styles are exactly those of Structurizr.
  4. Diagram + key are composed into one SVG (title stays inside the diagram,
     the key is placed below it under a "legend" heading) and rasterised to PNG
     in the browser at print resolution.
  5. Edge and the Structurizr server are stopped and temp folders removed.

Output per view <key> (in --out, default lr8/diagrams):
  <key>.svg / <key>.png          diagram + title + legend (default)
  <key>-key.svg / <key>-key.png  legend only (same content as in the diagram)

Usage:
  python -X utf8 export_views.py                       # lr8/workspace/workspace.dsl
  python -X utf8 export_views.py -w _probe/workspace.dsl -o _probe/out
  python -X utf8 export_views.py --legend separate      # legend only as separate file
  python -X utf8 export_views.py --views SystemContext,Containers --min-width 3600
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import glob
import hashlib
import json
import math
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PT_PER_MM = 1 / 0.3528  # 1 pt = 0.3528 mm


def log(msg: str) -> None:
    print(msg, flush=True)


def fail(msg: str, code: int = 1) -> "NoReturn":  # noqa: F821
    print(f"\nEXPORT FAILED: {msg}", file=sys.stderr, flush=True)
    sys.exit(code)


# --------------------------------------------------------------------------- tools

def find_war(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit)
        if not p.is_file():
            fail(f"Structurizr .war not found: {p}")
        return p
    wars = sorted(glob.glob(str(HERE / "tools" / "structurizr-*.war")))
    if not wars:
        fail(f"No structurizr-*.war in {HERE / 'tools'} (use --war)")
    return Path(wars[-1])


def find_java() -> str:
    java = shutil.which("java")
    if not java:
        fail("java not found on PATH")
    # On Windows PATH often holds Oracle's "javapath" launcher, which starts the real
    # java.exe as a child process; use the real one so the server can be stopped cleanly.
    r = subprocess.run([java, "-XshowSettings:properties", "-version"], capture_output=True)
    m = re.search(r"java\.home = (.+)", (r.stdout + r.stderr).decode("utf-8", "replace"))
    if m:
        real = Path(m.group(1).strip()) / "bin" / ("java.exe" if os.name == "nt" else "java")
        if real.is_file():
            return str(real)
    return java


def kill_tree(proc: subprocess.Popen, grace: float) -> None:
    """Stop a process we started together with all its children."""
    if proc.poll() is None and os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    elif proc.poll() is None:
        proc.terminate()
    try:
        proc.wait(grace)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(10)


def find_edge(explicit: str | None) -> str:
    candidates = [explicit] if explicit else []
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA")):
        if base:
            candidates.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
    candidates += [shutil.which("msedge"), shutil.which("chrome")]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    fail("Microsoft Edge (msedge.exe) not found (use --edge)")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


JAVA_UTF8 = ["-Dstdout.encoding=UTF-8", "-Dstderr.encoding=UTF-8", "-Dfile.encoding=UTF-8"]


# --------------------------------------------------------------------------- validate

def validate(java: str, war: Path, dsl: Path) -> None:
    log(f"[1/4] validate {dsl}")
    r = subprocess.run([java, *JAVA_UTF8, "-jar", str(war), "validate", "-workspace", str(dsl)],
                       capture_output=True)
    out = (r.stdout + r.stderr).decode("utf-8", errors="replace")
    errors = [ln for ln in out.splitlines() if re.search(r"\bERROR\b", ln)]
    warnings = [ln for ln in out.splitlines() if re.search(r"\bWARN(ING)?\b", ln)]
    for w in warnings:
        log("  " + w)
    if errors or r.returncode != 0:
        for e in errors:
            print("  " + e, file=sys.stderr)
        fail(f"validation failed ({len(errors)} error line(s), exit code {r.returncode})", 2)
    log("      OK, no errors")


# --------------------------------------------------------------------------- server

@contextlib.contextmanager
def structurizr_local(java: str, war: Path, workspace_dir: Path, port: int, keep_tmp: bool):
    tmp_root = Path(tempfile.mkdtemp(prefix="lr8_structurizr_"))
    data_dir = tmp_root / "ws"
    shutil.copytree(workspace_dir, data_dir, ignore=shutil.ignore_patterns(".structurizr", "__pycache__"))
    log_path = tmp_root / "server.log"
    log_file = open(log_path, "wb")
    cmd = [java, f"-Dserver.port={port}", *JAVA_UTF8, "-jar", str(war), "local", str(data_dir)]
    proc = subprocess.Popen(cmd, stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    log(f"[2/4] structurizr local on :{port} (pid {proc.pid}, data copy {data_dir})")
    try:
        url = f"http://localhost:{port}/workspace/1/diagrams"
        deadline = time.time() + 180
        while True:
            if proc.poll() is not None:
                log_file.flush()
                fail("Structurizr server exited early:\n" + log_path.read_text("utf-8", "replace")[-3000:])
            try:
                with urllib.request.urlopen(url, timeout=5) as resp:
                    if resp.status == 200:
                        break
            except Exception:
                pass
            if time.time() > deadline:
                fail("Structurizr server did not start in 180 s; log: " + str(log_path))
            time.sleep(1)
        yield url
    finally:
        kill_tree(proc, 15)
        log_file.close()
        log(f"      server pid {proc.pid} stopped")
        if not keep_tmp:
            shutil.rmtree(tmp_root, ignore_errors=True)


# --------------------------------------------------------------------------- browser / CDP

class WebSocket:
    """Minimal RFC 6455 client (text frames, client masking, fragmentation)."""

    def __init__(self, url: str, timeout: float = 120):
        m = re.match(r"ws://([^/:]+):(\d+)(/.*)", url)
        if not m:
            raise ValueError(url)
        host, port, path = m.group(1), int(m.group(2)), m.group(3)
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("websocket handshake failed")
            resp += chunk
        head, self.buf = resp.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError(head.decode(errors="replace"))
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        if accept not in head:
            raise ConnectionError("bad Sec-WebSocket-Accept")

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(max(65536, n - len(self.buf)))
            if not chunk:
                raise ConnectionError("websocket closed")
            self.buf += chunk
        data, self.buf = self.buf[:n], self.buf[n:]
        return data

    def send(self, text: str) -> None:
        payload = text.encode("utf-8")
        n = len(payload)
        header = bytes([0x81])
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        # fast XOR masking via int arithmetic
        reps = mask * (n // 4 + 1)
        masked = (int.from_bytes(payload, "big") ^ int.from_bytes(reps[:n], "big")).to_bytes(n, "big") if n else b""
        self.sock.sendall(header + mask + masked)

    def recv(self) -> str:
        parts = []
        while True:
            b1, b2 = self._read(2)
            opcode, fin = b1 & 0x0F, b1 & 0x80
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(n)
            if opcode == 0x8:
                raise ConnectionError("websocket closed by peer")
            if opcode == 0x9:  # ping -> ignore (CDP does not ping)
                continue
            parts.append(payload)
            if fin:
                return b"".join(parts).decode("utf-8")

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.sock.close()


class CDP:
    def __init__(self, ws_url: str):
        self.ws = WebSocket(ws_url)
        self.next_id = 0
        self.events: list[dict] = []

    def call(self, method: str, **params):
        self.next_id += 1
        my_id = self.next_id
        self.ws.send(json.dumps({"id": my_id, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == my_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method}: {msg['error']}")
                return msg.get("result", {})
            if "method" in msg:
                self.events.append(msg)

    def js(self, expression: str):
        r = self.call("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            d = r["exceptionDetails"]
            desc = d.get("exception", {}).get("description") or d.get("text")
            raise RuntimeError(f"JS error: {desc}")
        return r.get("result", {}).get("value")


@contextlib.contextmanager
def headless_edge(edge: str, keep_tmp: bool):
    port = free_port()
    profile = Path(tempfile.mkdtemp(prefix="lr8_edge_"))
    cmd = [edge, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
           "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync",
           "--hide-scrollbars", "--force-color-profile=srgb", "--window-size=1920,1080", "about:blank"]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    log(f"      headless Edge pid {proc.pid}, CDP port {port}")
    cdp = None
    try:
        deadline = time.time() + 30
        targets = None
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3) as r:
                    targets = [t for t in json.load(r) if t.get("type") == "page"]
                if targets:
                    break
            except Exception:
                pass
            time.sleep(0.3)
        if not targets:
            fail("headless Edge did not expose a DevTools page target")
        cdp = CDP(targets[0]["webSocketDebuggerUrl"])
        yield cdp
    finally:
        if cdp:
            with contextlib.suppress(Exception):
                cdp.call("Browser.close")
            cdp.ws.close()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            pass
        kill_tree(proc, 10)  # only the tree we started (own --user-data-dir)
        if os.name == "nt":
            # msedge.exe may hand off to a re-parented browser process: stop anything
            # still running with OUR unique temp profile (never the user's own Edge)
            ps = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | "
                  f"Where-Object {{ $_.CommandLine -like '*{profile.name}*' }} | "
                  "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True)
        log(f"      Edge pid {proc.pid} stopped")
        if not keep_tmp:
            time.sleep(0.5)
            shutil.rmtree(profile, ignore_errors=True)


# --------------------------------------------------------------------------- page helpers

PAGE_HELPERS = r"""
window.__lr8 = {
  changeView: function (key) {
    return new Promise(function (resolve, reject) {
      var t = setTimeout(function () { reject('timeout rendering view ' + key); }, 60000);
      structurizr.diagram.changeView(key, function () { clearTimeout(t); resolve(true); });
    });
  },
  grab: function () {
    var d = structurizr.diagram.exportCurrentDiagramToSVG({metadata: true, crop: false});
    var key = null;
    if (!structurizr.diagram.currentViewIsImage()) {
      key = structurizr.diagram.exportCurrentDiagramKeyToSVG();
    }
    return {svg: d.markup, width: d.width, height: d.height, key: key};
  },
  bbox: function (markup) {
    var div = document.createElement('div');
    div.style.cssText = 'position:absolute;left:-100000px;top:0;';
    div.innerHTML = markup;
    document.body.appendChild(div);
    var svg = div.querySelector('svg');
    var g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
    Array.from(svg.childNodes).forEach(function (n) {
      if (n.nodeName.toLowerCase() !== 'style' && n.nodeName.toLowerCase() !== 'defs') g.appendChild(n);
    });
    svg.appendChild(g);
    var b = g.getBBox();
    div.remove();
    return {x: b.x, y: b.y, w: b.width, h: b.height};
  },
  // Re-flow the Structurizr key (fixed 5x500px grid with lots of empty space) into
  // compact rows that fit maxWidth: element items first, relationship items on new row(s).
  packKey: function (markup, maxWidth, gap) {
    var div = document.createElement('div');
    div.style.cssText = 'position:absolute;left:-100000px;top:0;';
    div.innerHTML = markup;
    document.body.appendChild(div);
    var svg = div.querySelector('svg');
    var items = Array.from(svg.children).filter(function (n) { return n.tagName.toLowerCase() === 'g'; });
    var boxes = items.map(function (g) {
      var b = g.getBBox();
      return {g: g, x: b.x, y: b.y, w: b.width, h: b.height, rel: b.height < 150};
    });
    if (boxes.length === 0) { div.remove(); return null; }
    var cellW = Math.max.apply(null, boxes.map(function (b) { return b.w; }));
    var cols = Math.max(1, Math.floor((maxWidth + gap) / (cellW + gap)));
    var rows = [], row = [];
    boxes.forEach(function (b, i) {
      if (row.length && (row.length >= cols || (b.rel && !row[row.length - 1].rel))) { rows.push(row); row = []; }
      row.push(b);
    });
    if (row.length) rows.push(row);
    var y = 0, width = 0;
    rows.forEach(function (r) {
      var rowH = Math.max.apply(null, r.map(function (b) { return b.h; }));
      r.forEach(function (b, i) {
        var cx = i * (cellW + gap);
        var tx = cx + (cellW - b.w) / 2 - b.x;
        var ty = y + (rowH - b.h) / 2 - b.y;
        b.g.setAttribute('transform', 'translate(' + tx + ',' + ty + ')');
        width = Math.max(width, cx + cellW);
      });
      y += rowH + gap;
    });
    var height = y - gap;
    svg.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
    svg.removeAttribute('style');
    var out = new XMLSerializer().serializeToString(svg);
    div.remove();
    return {markup: out, w: width, h: height, n: boxes.length};
  },
  rasterize: function (markup, w, h) {
    return new Promise(function (resolve, reject) {
      var img = new Image();
      img.onload = function () {
        var c = document.createElement('canvas');
        c.width = w; c.height = h;
        var ctx = c.getContext('2d');
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(0, 0, w, h);
        ctx.drawImage(img, 0, 0, w, h);
        resolve(c.toDataURL('image/png'));
      };
      img.onerror = function () { reject('could not rasterise SVG'); };
      img.src = 'data:image/svg+xml;base64,' + structurizr.util.btoa(markup);
    });
  }
};
true;
"""

SVG_NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" version="1.1"'
FONT = "Tahoma, Verdana, Helvetica, Arial"


def svg_inner(markup: str) -> str:
    """Strip the outer <svg ...> and </svg> of a Structurizr export."""
    start = markup.index(">", markup.index("<svg")) + 1
    end = markup.rindex("</svg>")
    return markup[start:end]


# Підписи вбудованих тегів Structurizr у ключі → українською (власні теги моделі вже українські)
KEY_UA = [("Deployment Node", "Вузол розгортання"), ("Deployment", "Вузол"), ("Relationship", "Синхронна взаємодія"),
          ("Boundary, ", "Межа: "), ("Boundary", "Межа"), ("Group", "Група компонентів")]
LEGEND_NOTE = []  # рядки під ключем (розшифровка скорочень), задаються з командного рядка


def translate_key(markup: str) -> str:
    def fix(m):
        t = m.group(2)
        for en, ua in KEY_UA:
            t = t.replace(en, ua)
        return m.group(1) + t + m.group(3)
    return re.sub(r"(<(?:text|tspan)[^>]*>)([^<]+)(</)", fix, markup)


def legend_block(key: dict, legend_title: str, x: float, y: float, scale: float) -> tuple[str, float, float]:
    """Heading + packed key at (x, y) + optional note lines; returns (markup, width, height) in diagram units."""
    title_fs = 32
    kw, kh = key["w"] * scale, key["h"] * scale
    ky = y + title_fs + 25
    markup = (f'<text x="{x:g}" y="{y + title_fs:g}" font-family="{FONT}" font-size="{title_fs}px" '
              f'font-weight="bold" fill="#444444">{escape(legend_title)}</text>'
              f'<g transform="translate({x:g},{ky:g}) scale({scale:g})">{translate_key(svg_inner(key["markup"]))}</g>')
    ny = ky + kh + 20
    for line in LEGEND_NOTE:
        ny += 34
        markup += (f'<text x="{x:g}" y="{ny:g}" font-family="{FONT}" font-size="28px" fill="#222222">'
                   f'{escape(line)}</text>')
    return markup, kw, ny + 10 - y


def compose(diagram: dict, dbox: dict, key: dict | None, legend_title: str, legend_scale: float,
            pad: float = 40) -> tuple[str, float, float]:
    """Diagram (cropped to its content incl. title) + optional legend below. Diagram units."""
    dx, dy = dbox["x"] - pad, dbox["y"] - pad
    dw, dh = dbox["w"] + 2 * pad, dbox["h"] + 2 * pad
    # plain <g transform> instead of nested <svg viewBox>: renders the same in browsers,
    # Word/LibreOffice/Inkscape (nested viewports are less widely supported)
    parts = [f'<g transform="translate({-dx:g},{-dy:g})">{svg_inner(diagram["svg"])}</g>']
    width, height = dw, dh
    if key is not None:
        top = dh + 10
        lg, lw, lh = legend_block(key, legend_title, pad, top + 30, legend_scale)
        width = max(dw, lw + 2 * pad)
        parts.append(f'<line x1="{pad:g}" y1="{top:g}" x2="{width - pad:g}" y2="{top:g}" '
                     f'stroke="#bbbbbb" stroke-width="2"/>')
        parts.append(lg)
        height = top + 30 + lh + pad
    body = f'<rect x="0" y="0" width="{width:g}" height="{height:g}" fill="#ffffff"/>' + "".join(parts)
    return body, width, height


def key_only(key: dict, legend_title: str, pad: float = 40) -> tuple[str, float, float]:
    lg, lw, lh = legend_block(key, legend_title, pad, pad, 1.0)
    width, height = lw + 2 * pad, lh + 2 * pad
    return f'<rect x="0" y="0" width="{width:g}" height="{height:g}" fill="#ffffff"/>' + lg, width, height


def wrap(body: str, w: float, h: float, scale: float = 1.0) -> str:
    return (f'<svg {SVG_NS} width="{w * scale:.0f}" height="{h * scale:.0f}" viewBox="0 0 {w:g} {h:g}" '
            f'style="background: #ffffff">{body}</svg>')


def escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def png_scale(w: float, h: float, min_width: int, max_side: int = 16000, max_pixels: int = 150_000_000) -> float:
    s = max(1.0, min_width / w)
    s = min(s, max_side / w, max_side / h, math.sqrt(max_pixels / (w * h)))
    return s


def font_sizes(svg: str) -> list[float]:
    sizes = [float(v) for v in re.findall(r'font-size[=:]\s*"?([\d.]+)px', svg)]
    return sizes


# --------------------------------------------------------------------------- main export

def export(args) -> None:
    LEGEND_NOTE[:] = args.legend_note
    dsl = Path(args.workspace).resolve()
    if not dsl.is_file():
        fail(f"workspace not found: {dsl}")
    out = Path(args.out).resolve()
    war, java, edge = find_war(args.war), find_java(), find_edge(args.edge)

    validate(java, war, dsl)
    if args.validate_only:
        return

    out.mkdir(parents=True, exist_ok=True)
    port = args.port or free_port()
    results = []
    with structurizr_local(java, war, dsl.parent, port, args.keep_tmp) as url, \
            headless_edge(edge, args.keep_tmp) as cdp:
        log("[3/4] render views in headless Edge")
        cdp.call("Runtime.enable")
        cdp.call("Network.enable")
        cdp.call("Network.setCookie", name="structurizr.renderingMode", value="light",
                 url=f"http://localhost:{port}/")
        cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])
        cdp.call("Page.enable")
        cdp.call("Page.navigate", url=url)
        deadline = time.time() + 90
        while True:
            time.sleep(0.5)
            try:
                ready = cdp.js("!!(window.structurizr && structurizr.scripting && structurizr.diagram "
                               "&& structurizr.scripting.isDiagramRendered())")
            except RuntimeError:
                ready = False
            if ready:
                break
            if time.time() > deadline:
                text = cdp.js("document.body ? document.body.innerText.substring(0, 2000) : ''")
                fail("diagram page did not become ready. Page text:\n" + str(text))
        cdp.js(PAGE_HELPERS)
        cdp.js("structurizr.diagram.onViewChanged(undefined); true")

        views = cdp.js("structurizr.scripting.getViews()") or []
        if args.views:
            wanted = [v.strip() for v in args.views.split(",") if v.strip()]
            missing = set(wanted) - {v["key"] for v in views}
            if missing:
                fail(f"views not found: {sorted(missing)}; available: {[v['key'] for v in views]}")
            views = [v for v in views if v["key"] in wanted]
        if not views:
            fail("the workspace has no views")
        log(f"      {len(views)} view(s): {', '.join(v['key'] for v in views)}")

        for v in views:
            key = v["key"]
            cdp.js(f"__lr8.changeView({json.dumps(key)})")
            time.sleep(args.settle)
            d = cdp.js("__lr8.grab()")
            dbox = cdp.js(f"__lr8.bbox({json.dumps(d['svg'])})")
            packed = None
            if d.get("key") and args.legend != "none":
                # legend as wide as the diagram (in key units), at least 2 items per row
                max_w = max(2 * 450 + 40, dbox["w"] / args.legend_scale)
                packed = cdp.js(f"__lr8.packKey({json.dumps(d['key'])}, {max_w}, 40)")

            files = []
            body, w, h = compose(d, dbox, packed if args.legend == "combined" else None,
                                 args.legend_title, args.legend_scale)
            files.append((key, body, w, h))
            if packed is not None:
                kb, kw, kh = key_only(packed, args.legend_title)
                files.append((f"{key}-key", kb, kw, kh))

            for name, b, w, h in files:
                svg = wrap(b, w, h)
                (out / f"{name}.svg").write_text(svg, encoding="utf-8")
                # diagrams: at least --min-width px; stand-alone legends: 2x (they are small)
                s = png_scale(w, h, args.min_width if name == key else round(2 * w))
                pw, ph = round(w * s), round(h * s)
                data_url = cdp.js(f"__lr8.rasterize({json.dumps(wrap(b, w, h, s))}, {pw}, {ph})")
                if not data_url or not data_url.startswith("data:image/png;base64,"):
                    fail(f"PNG rasterisation failed for {name}")
                (out / f"{name}.png").write_bytes(base64.b64decode(data_url.split(",", 1)[1]))
                if name != key:  # stand-alone legend: no readability metric
                    log(f"      {name:28s} {pw:5d}x{ph:<5d} px")
                    continue
                fs = font_sizes(d["svg"])
                to_pt = (250 / w) * PT_PER_MM  # diagram units -> pt when printed 25 cm wide
                fmin = min(fs) if fs else 0
                fbody = max(set(fs), key=fs.count) if fs else 0
                results.append((name, fmin * to_pt))
                log(f"      {name:28s} {pw:5d}x{ph:<5d} px  at 25 cm: smallest text {fmin * to_pt:.1f} pt "
                    f"({fmin:g}u), typical {fbody * to_pt:.1f} pt ({fbody:g}u)")

        exceptions = [e for e in cdp.events if e.get("method") == "Runtime.exceptionThrown"]
        for e in exceptions:
            log("      JS exception: " + json.dumps(e["params"].get("exceptionDetails", {}), ensure_ascii=False)[:400])

    log(f"[4/4] done -> {out}")
    small = [r for r in results if r[1] < args.warn_pt]
    if small:
        log(f"NOTE: smallest text < {args.warn_pt} pt when printed 25 cm wide in: "
            + ", ".join(f"{n} ({pt:.1f} pt)" for n, pt in small)
            + "\n      -> raise fontSize in styles, shrink autoLayout separations or split the view.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-w", "--workspace", default=str(HERE / "workspace" / "workspace.dsl"))
    ap.add_argument("-o", "--out", default=str(HERE / "diagrams"))
    ap.add_argument("--war", help="path to structurizr-*.war (default: newest in tools/)")
    ap.add_argument("--edge", help="path to msedge.exe")
    ap.add_argument("--views", help="comma-separated view keys (default: all)")
    ap.add_argument("--legend", choices=["combined", "separate", "none"], default="combined",
                    help="combined: legend under the diagram + separate <key>-key.*; "
                         "separate: only <key>-key.*; none: no legend")
    ap.add_argument("--legend-title", default="Умовні позначення")
    ap.add_argument("--legend-note", action="append", default=[], help="text line under the key (repeatable)")
    ap.add_argument("--legend-scale", type=float, default=0.75,
                    help="size of the legend under the diagram relative to Structurizr's key (30px text)")
    ap.add_argument("--min-width", type=int, default=3000, help="minimum PNG width in px (default 3000 = 25 cm @ 300 dpi)")
    ap.add_argument("--port", type=int, help="port for structurizr local (default: free port)")
    ap.add_argument("--settle", type=float, default=0.3, help="extra wait after a view is rendered, s")
    ap.add_argument("--warn-pt", type=float, default=6.0)
    ap.add_argument("--validate-only", action="store_true")
    ap.add_argument("--keep-tmp", action="store_true", help="keep temp workspace copy / Edge profile")
    export(ap.parse_args())


if __name__ == "__main__":
    main()
