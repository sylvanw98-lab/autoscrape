"""B 站创作中心采集（CDP 版）：连接采集浏览器，采集近 30 天稿件的数据。

产出：data/raw/<账号类型>/bilibili/_list.json 与各稿件的 <aid>.json，
由 ingest.py 的 ingest_bilibili 入库；登录态在浏览器 profile 中
（member.bilibili.com 扫码或账号登录）。列表与统计接口随创作中心改版可能变化，
抓不到预期数据时把本轮监听到的接口打印出来，便于校准匹配规则。
"""
import json
import os
import sys
import time

from cdp_browser import ROOT, Network, open_page, response_key

LIST_URL = "https://member.bilibili.com/platform/upload-manager/article"
LIST_PATTERN = r"archive/list|arc/list|data/archive"
STAT_PATTERN = r"archive/stat|data/stat|overview"

SINCE_DAYS = 30


def pick_archives(responses):
    for response in responses:
        data = response.get("json")
        if not isinstance(data, dict):
            continue
        for container in (data, data.get("data") or {}):
            for key in ("archives", "list", "items", "arcList"):
                value = container.get(key)
                if isinstance(value, list) and value and isinstance(value[0], dict):
                    return value
    return None


def main(page):
    network = Network(page)
    network.reset()
    page.goto(LIST_URL, timeout=60000)
    page.wait_for_timeout(8000)
    responses = network.bodies(LIST_PATTERN)
    archives = pick_archives(responses)
    if archives is None:
        seen = sorted({(response.get("url") or "")[:120] for response in network.bodies(r".", keep_errors=True)})
        print("没拿到 B 站稿件列表，本轮监听到的接口如下，请据此校准 LIST_PATTERN：", file=sys.stderr)
        for url in seen:
            print("  ", url, file=sys.stderr)
        return 1

    since_ms = (time.time() - SINCE_DAYS * 86400) * 1000
    archives = [arc for arc in archives if not arc.get("ctime") or arc["ctime"] * 1000 >= since_ms]
    fetched_at = int(time.time() * 1000)

    out_dir = ROOT / "data" / "raw" / os.environ.get("ACCOUNT_TYPE", "official") / "bilibili"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "_list.json").write_text(json.dumps({"fetchedAt": fetched_at, "identity": os.environ.get("COLLECT_IDENTITY", ""), "items": archives}, ensure_ascii=False), encoding="utf-8")

    for arc in archives:
        aid = str(arc.get("aid") or arc.get("bvid") or "")
        if not aid:
            continue
        network.reset()
        # 打开数据中心的稿件页让页面请求单稿统计，稿件列表里通常已带 stat
        page.goto("https://member.bilibili.com/platform/upload-manager/article", timeout=60000)
        page.wait_for_timeout(5000)
        out = {"fetchedAt": fetched_at, "list": arc}
        for response in network.bodies(STAT_PATTERN):
            out[response_key(response["url"])] = response["json"]
        (out_dir / f"{aid}.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        print("bilibili ok", aid, str(arc.get("title") or "")[:20], file=sys.stderr)
    return 0


if __name__ == "__main__":
    with open_page() as page:
        sys.exit(main(page))
