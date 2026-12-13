#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股情绪复盘 · 局域网网页服务
============================
在本机 8848 端口提供静态页面，手机/另一台电脑在同一 Wi-Fi 下即可访问。

用法：
  python serve.py            # 前台运行
  pythonw serve.py           # 后台运行（无窗口）
  python serve.py --port 9000

地址：
  http://127.0.0.1:8848
  http://<本机局域网IP>:8848
  http://<本机局域网IP>:8848/qr.png   # 手机扫码
"""

import argparse
import datetime as dt
import io
import json
import os
import socket
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(BASE, "server.log")
DEFAULT_PORT = 8848
QR_CACHE = {}
QR_LOCK = threading.Lock()


def log(msg):
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 2 * 1024 * 1024:
            try:
                os.replace(LOG_PATH, LOG_PATH + ".1")
            except Exception:
                pass
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except Exception:
        pass


def get_lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("223.5.5.5", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def make_qr(url):
    import qrcode
    qr = qrcode.QRCode(box_size=8, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class Handler(SimpleHTTPRequestHandler):
    server_version = "AshareDashboard/1.0"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE, **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def do_GET(self):
        if self.path.split("?")[0] == "/api/status":
            return self.send_status()
        if self.path.split("?")[0] == "/qr.png":
            return self.send_qr()
        if self.path.split("?")[0] == "/health":
            return self.send_text("ok")
        return super().do_GET()

    def send_status(self):
        data = {"date": None, "generated_at": None, "score": None, "stage": None}
        try:
            with open(os.path.join(BASE, "data", "latest.json"), "r", encoding="utf-8") as f:
                d = json.load(f)
            data["date"] = d.get("date")
            data["generated_at"] = d.get("generated_at")
            s = d.get("sentiment") or {}
            data["score"] = s.get("score")
            data["stage"] = s.get("stage")
        except Exception as e:  # noqa: BLE001
            data["error"] = str(e)
        self.send_json(data)

    def send_qr(self):
        url = f"http://{get_lan_ip()}:{self.server.server_address[1]}/"
        try:
            with QR_LOCK:
                if url not in QR_CACHE:
                    QR_CACHE[url] = make_qr(url)
                png = QR_CACHE[url]
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(png)))
            self.end_headers()
            self.wfile.write(png)
        except Exception as e:  # noqa: BLE001
            self.send_text(f"QR unavailable: {e}", code=500)

    def send_json(self, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_text(self, text, code=200):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        log("%s %s" % (self.address_string(), fmt % args))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = ap.parse_args()

    port = args.port
    try:
        httpd = Server(("0.0.0.0", port), Handler)
    except OSError as e:
        print(f"端口 {port} 不可用：{e}")
        sys.exit(1)

    ip = get_lan_ip()
    print("=" * 56)
    print("  A股情绪复盘 · 网页服务已启动")
    print(f"  本机访问 : http://127.0.0.1:{port}/")
    print(f"  手机/局域网: http://{ip}:{port}/")
    print(f"  手机扫码 : http://{ip}:{port}/qr.png")
    print("=" * 56)
    print("  关闭窗口或 Ctrl+C 停止服务")
    log(f"server start port={port} lan={ip}")

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        log("server stop")


if __name__ == "__main__":
    main()
