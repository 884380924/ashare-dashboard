#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成可发送的单文件 HTML + 完整项目 ZIP。"""

import os
import zipfile

from export_single import build_single
from export_pdf import build_pdf

BASE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(BASE, "dist")

GUIDE = """A股复盘 · 使用说明
========================================

一、只想在手机 / 另一台电脑上看（不需要安装 Python）
  首选：发 dist 里的 “A股复盘_YYYY-MM-DD.pdf”，微信里点开就能看，
      不用装浏览器、不会被压缩、可以缩放，最稳。
  其次：发 “A股复盘_YYYY-MM-DD.html”，但必须用系统浏览器打开
      （微信里长按文件 → 用其他应用打开 → 选择 Chrome / Safari / 夸克等）；
      直接点“预览”通常不执行脚本，会看到白屏。
  注意：这是导出当天的静态快照，之后每天的数据需要重新导出。

二、在个人电脑上每天自动更新
  1. 安装 Python 3.10+（安装时勾选 Add Python to PATH）
  2. 解压 ashare-dashboard.zip
  3. 双击 update.bat 生成数据
  4. 双击 index.html 查看
  5. 双击 install_task.bat，创建“每个工作日 15:40 自动更新”的计划任务
  6. 需要盘前策略：双击 install_morning_task.bat（每个工作日 08:45 生成早盘）

三、手机访问自己电脑（同一 Wi-Fi）
  1. 双击 start_server.bat
  2. 手机浏览器打开 http://电脑局域网IP:8848/
     （电脑 IP 可在命令行输入 ipconfig 查看）
  3. 停止服务：双击 stop_server.bat

四、免费公网访问
  见 README.md 的“免费公网方案”章节，推荐 Netlify Drop 或
  Cloudflare Pages，无需自己的服务器。

五、合规提示
  数据来自东方财富、同花顺、新浪财经的公开接口，仅供个人复盘学习；
  请勿公开传播、转售数据或用于商业用途。建议只在自己的个人设备上运行。
"""


def main():
    os.makedirs(DIST, exist_ok=True)
    single = build_single()

    guide_path = os.path.join(DIST, "使用说明.txt")
    with open(guide_path, "w", encoding="utf-8") as f:
        f.write(GUIDE)

    zip_path = os.path.join(DIST, "ashare-dashboard.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(BASE):
            dirs[:] = [d for d in dirs if d not in ("dist", "__pycache__", ".git", ".edge", "_chk")]
            for fn in files:
                if fn in ("server.log", "server.log.1") or fn.endswith(".pyc"):
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, BASE)
                z.write(full, os.path.join("ashare-dashboard", rel))
        z.write(single, os.path.join("ashare-dashboard", os.path.basename(single)))
        z.write(guide_path, os.path.join("ashare-dashboard", "使用说明.txt"))

    print("单文件:", single, f"{os.path.getsize(single) / 1024:.0f} KB")

    pdf = build_pdf(single)
    if pdf:
        print("PDF  :", pdf, f"{os.path.getsize(pdf) / 1024:.0f} KB")
    else:
        print("PDF  : 未找到 Edge/Chrome，跳过（不影响 HTML 导出）")
    print("压缩包:", zip_path, f"{os.path.getsize(zip_path) / 1024:.0f} KB")
    print("说明:", guide_path)


if __name__ == "__main__":
    main()
