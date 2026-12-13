#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把当前仪表盘打包成一个可直接发送的单文件 HTML（数据、样式、脚本全部内嵌）。"""

import json
import os

BASE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(BASE, "dist")


def build_single():
    with open(os.path.join(BASE, "index.html"), "r", encoding="utf-8") as f:
        html = f.read()
    with open(os.path.join(BASE, "assets", "app.js"), "r", encoding="utf-8") as f:
        app = f.read()
    with open(os.path.join(BASE, "data", "latest.js"), "r", encoding="utf-8") as f:
        latest = f.read()
    with open(os.path.join(BASE, "data", "history.js"), "r", encoding="utf-8") as f:
        history = f.read()
    with open(os.path.join(BASE, "data", "latest.json"), "r", encoding="utf-8") as f:
        d = json.load(f)

    html = html.replace('<script src="data/latest.js"></script>', "<script>\n" + latest + "\n</script>")
    morning_path = os.path.join(BASE, "data", "morning.js")
    if os.path.exists(morning_path):
        with open(morning_path, "r", encoding="utf-8") as f:
            morning = f.read()
        html = html.replace('<script src="data/morning.js"></script>', "<script>\n" + morning + "\n</script>")
    else:
        html = html.replace('<script src="data/morning.js"></script>', "")
    html = html.replace('<script src="data/history.js"></script>', "<script>\n" + history + "\n</script>")
    html = html.replace('<script src="assets/app.js"></script>', "<script>\n" + app + "\n</script>")
    html = html.replace("<title>A股情绪复盘</title>", f"<title>A股复盘 · {d.get('date', '')}</title>")

    os.makedirs(DIST, exist_ok=True)
    out = os.path.join(DIST, f"A股复盘_{d.get('date', 'unknown')}.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    return out


if __name__ == "__main__":
    path = build_single()
    print(path)
    print(f"{os.path.getsize(path) / 1024:.0f} KB")
