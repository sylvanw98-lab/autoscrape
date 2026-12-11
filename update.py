"""一键更新（Mac / Windows 通用）：采集小红书、抖音、视频号并导入 TikTok、Instagram、YouTube 和 X → 写入 data/videos.db → 导出看板数据 →（可选）上传到你自己的网站。

运行：Mac `python3 update.py`，Windows `py update.py`。
个人设置写在 config.env（不进 Git，参考 config.example.env）；不配置就只在本地更新，用 preview 看。
默认采集官方号；采集员工号时先在 ego lite 切换到员工号登录，再在 config.env 设 ACCOUNT_TYPE="alt"。
某个平台抓失败（多半是登录过期）不影响其他平台，照样入库和上传，最后以退出码 2 结束，好让定时任务知道要提醒。
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import urllib.request
from contextlib import closing
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
# script 为空的平台没有 ego-browser 版采集脚本，只能经采集容器的 CDP 采集器运行
FETCHERS = [("fetch.mjs", "小红书", "xhs"), ("fetch_douyin.mjs", "抖音", "douyin"),
            ("fetch_channels.mjs", "视频号", "channels"), ("", "快手", "kuaishou"),
            ("", "B站", "bilibili")]
ACCOUNT_LABELS = {"official": "官方号", "alt": "员工号"}


def load_config():
    """config.env 里每行 KEY="value"，# 开头是注释；值里可以用 $HOME、~。"""
    cfg = {}
    p = HERE / "config.env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                cfg[k.strip()] = os.path.expanduser(os.path.expandvars(v.strip().strip('"')))
    return cfg


def fetch(script, platform, ego, account_type, task_name, finish):
    # ego-browser nodejs 的工作目录不是项目目录，也读不到环境变量，所以把项目路径写在脚本最前面一起送进去
    code = (f"const ROOT = {json.dumps(HERE.as_posix() + '/')};\n"
            f"const PLATFORM = {json.dumps(platform)};\n"
            f"const ACCOUNT_TYPE = {json.dumps(account_type)};\n"
            f"const TASK_SPACE = {json.dumps(task_name)};\n")
    code += (HERE / "fetch_followers.mjs").read_text(encoding="utf-8")
    code += (HERE / script).read_text(encoding="utf-8")
    if finish:
        code += "\nawait task.finish({ keep: [] });\n"
    return subprocess.run([ego, "nodejs"], input=code.encode("utf-8"), stdout=sys.stderr, timeout=1200).returncode == 0


# 采集容器等服务器环境的 CDP 采集器，浏览器可达时优先使用；桌面环境仍走 ego-browser
CDP_FETCHERS = {"xhs": "fetch_xhs_cdp.py", "douyin": "fetch_douyin_cdp.py", "channels": "fetch_channels_cdp.py",
                "kuaishou": "fetch_kuaishou_cdp.py", "bilibili": "fetch_bilibili_cdp.py",
                "tiktok": "fetch_overseas_cdp.py", "instagram": "fetch_overseas_cdp.py",
                "youtube": "fetch_overseas_cdp.py", "x": "fetch_overseas_cdp.py"}


def cdp_endpoint():
    """返回可用的采集浏览器 CDP 地址，不可达时返回空字符串"""
    endpoint = os.environ.get("COLLECTOR_CDP", "http://127.0.0.1:9223").rstrip("/")
    try:
        with urllib.request.urlopen(endpoint + "/json/version", timeout=1) as response:
            return endpoint if response.status == 200 else ""
    except OSError:
        return ""


def fetch_cdp(script, platform, account_type):
    env = os.environ.copy()
    env["ACCOUNT_TYPE"] = account_type
    # 海外平台探测采集经 COLLECT_PLATFORM 与 PLATFORM_URL_<平台> 获取平台与账号链接
    env["COLLECT_PLATFORM"] = platform
    env[f"PLATFORM_URL_{platform.upper()}"] = os.environ.get(f"PLATFORM_URL_{platform.upper()}", "")
    return subprocess.run([sys.executable, script], env=env, cwd=HERE, stdout=sys.stderr, timeout=1200).returncode == 0


def main(args, outcome):
    cfg = load_config()
    work = [] if args.import_only else [entry for entry in FETCHERS if args.platform in ("all", entry[2])]
    cdp = cdp_endpoint() if work else ""
    ego = shutil.which("ego-browser") if work and not cdp else None
    # 采集容器逐账号编排时经环境变量指定账号类型，优先于 config.env，也不再按平台覆盖
    injected = os.environ.get("ACCOUNT_TYPE", "").strip().lower()
    account_type = injected or (cfg.get("ACCOUNT_TYPE") or "official").strip().lower()
    if not (args.local_only or args.import_only):
        if not ego and not cdp:
            outcome["error"] = "找不到 ego-browser 命令，也连不上采集浏览器；请先安装 ego lite，或启动带浏览器的采集环境"
            return 1
        if account_type not in ACCOUNT_LABELS:
            outcome["error"] = "ACCOUNT_TYPE 只能是 official（官方号）或 alt（员工号）"
            return 1
        print(f"本次采集账号类型：{ACCOUNT_LABELS[account_type]}")

    task_name = "OpsKit 作品数据采集" if args.local_only else "multi-platform video data"
    for index, (script, name, platform) in enumerate(work):
        if injected:
            platform_account = account_type
        else:
            platform_account = cfg.get(platform.upper() + "_ACCOUNT_TYPE", account_type).strip().lower()
        if platform_account not in ACCOUNT_LABELS:
            outcome["failed"][platform] = f"{name}的账号类型配置无效"
        elif cdp and platform in CDP_FETCHERS:
            try:
                if fetch_cdp(CDP_FETCHERS[platform], platform, platform_account):
                    outcome["collected"].append(platform)
                else:
                    outcome["failed"][platform] = f"{name}采集失败，可能登录已过期，请在采集浏览器重新登录{name}创作者中心"
            except subprocess.TimeoutExpired:
                outcome["failed"][platform] = f"{name}采集超时"
        elif not ego:
            outcome["failed"][platform] = "运行环境找不到 ego-browser"
        elif not script:
            outcome["failed"][platform] = f"{name}需要采集容器环境（CDP 浏览器）才能采集"
        else:
            try:
                if fetch(script, platform, ego, platform_account, task_name, index == len(work) - 1):
                    outcome["collected"].append(platform)
                else:
                    outcome["failed"][platform] = f"{name}采集失败，请检查 ego lite 中的登录状态"
            except subprocess.TimeoutExpired:
                outcome["failed"][platform] = f"{name}采集超时"

    env = os.environ.copy()
    if args.collections_dir:
        env["VIDEO_COLLECTIONS_DIR"] = str(args.collections_dir)
    if subprocess.run([sys.executable, "ingest.py"], env=env, stdout=sys.stderr, timeout=1200).returncode != 0:
        outcome["error"] = "作品数据入库失败"
        return 1
    outcome["imported"] = True

    if outcome["failed"]:
        print("抓取失败：" + "；".join(outcome["failed"].values()), file=sys.stderr)
    if args.local_only or args.import_only:
        return 2 if outcome["failed"] else 0
    if work and not outcome["collected"]:
        return 2

    if cfg.get("UPLOAD_URL"):
        key_file = HERE / ".upload_key"
        if not key_file.exists() or not key_file.read_text(encoding="utf-8").strip():
            outcome["error"] = f"缺少上传密钥 {key_file}"
            return 1
        # 密钥只从文件读，不打印
        req = urllib.request.Request(cfg["UPLOAD_URL"], data=(HERE / "data/video_data.json").read_bytes(), method="POST", headers={
            "Authorization": "Bearer " + key_file.read_text(encoding="utf-8").strip(), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                print(r.read().decode())
        except Exception as e:
            outcome["error"] = f"上传失败：{e}"
            return 1
        print("已上传" + (f"，{cfg['SITE_URL']} 已是最新数据" if cfg.get("SITE_URL") else ""))

    # 看板页面放在另一个网站仓库里时：页面改了才复制过去，只提交这一个文件
    if cfg.get("SITE_REPO") and cfg.get("SITE_PAGE"):
        repo, page = Path(cfg["SITE_REPO"]), cfg["SITE_PAGE"]
        shutil.copyfile(HERE / "dashboard/index.html", repo / page)
        git = lambda *a: subprocess.run(["git", *a], cwd=repo).returncode
        if git("diff", "--quiet", "--", page) != 0:
            if git("commit", "-m", f"video: 更新看板页面 {datetime.now():%Y-%m-%d %H:%M}", "--", page) or git("push", "origin", "main"):
                return 1
            print("看板页面已推送")

    return 2 if outcome["failed"] else 0


def cli():
    parser = argparse.ArgumentParser(description="采集和导入作品数据")
    parser.add_argument("--local-only", action="store_true", help="只更新本地 SQLite 和导出数据")
    parser.add_argument("--import-only", action="store_true", help="导入已有的原始数据")
    parser.add_argument("--platform", choices=["all", *(platform for _, _, platform in FETCHERS)], default="all")
    parser.add_argument("--collections-dir", type=Path, help="Platform_traffic 的采集结果目录")
    parser.add_argument("--json-status", action="store_true", help="输出本地采集结果")
    args = parser.parse_args()
    if args.json_status or args.platform != "all":
        args.local_only = True

    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    os.chdir(HERE)
    (HERE / "data").mkdir(exist_ok=True)
    outcome = {"collected": [], "failed": {}, "imported": False}
    try:
        with closing(sqlite3.connect(HERE / "data" / ".update-lock.db", timeout=0)) as lock:
            lock.execute("BEGIN EXCLUSIVE")
            code = main(args, outcome)
    except sqlite3.OperationalError:
        outcome["error"] = "作品数据正在更新，或数据目录无法写入"
        code = 1
    except subprocess.TimeoutExpired:
        outcome["error"] = "作品数据导入超时"
        code = 1

    if args.json_status:
        print(json.dumps(outcome, ensure_ascii=False))
    elif outcome.get("error"):
        print(outcome["error"], file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(cli())
