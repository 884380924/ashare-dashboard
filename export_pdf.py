#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用本机 Edge / Chrome 把单文件页面渲染成 PDF，方便在手机上直接预览（微信可直接打开）。"""

import os
import shutil
import subprocess

BASE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(BASE, "dist")

CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def find_browser():
    for p in CANDIDATES:
        if os.path.exists(p):
            return p
    for name in ("msedge", "chrome"):
        p = shutil.which(name)
        if p:
            return p
    return None


def build_pdf(html_path):
    """把 html_path 渲染为同目录、同名的 .pdf；失败返回 None。"""
    exe = find_browser()
    if not exe:
        return None
    out = os.path.splitext(html_path)[0] + ".pdf"
    url = "file:///" + os.path.abspath(html_path).replace("\\", "/")
    profile = os.path.join(os.environ.get("TEMP", BASE), "dsh_pdf_profile")
    cmd = [
        exe, "--headless=new", "--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage",
        f"--user-data-dir={profile}", "--virtual-time-budget=6000",
        "--no-pdf-header-footer", f"--print-to-pdf={out}", url,
    ]
    try:
        subprocess.run(cmd, timeout=180, capture_output=True)
    except Exception:
        return None
    return out if os.path.exists(out) and os.path.getsize(out) > 10240 else None


if __name__ == "__main__":
    import glob
    files = sorted(glob.glob(os.path.join(DIST, "A股复盘_*.html")))
    if not files:
        print("dist 里还没有单文件页面，先运行 build_package.py")
        raise SystemExit(1)
    path = build_pdf(files[-1])
    print(path or "未找到 Edge/Chrome，跳过 PDF 导出")
