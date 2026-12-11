"""抖音创作者中心采集（CDP 版）：连接采集浏览器，采集近 30 天作品的数据。

产出与 fetch_douyin.mjs 相同：data/raw/<账号类型>/douyin/_list.json 与各作品的 <id>.json，
由 update.py 在采集浏览器可达时以独立进程运行；登录态在浏览器 profile 中。
"""
import json
import os
import sys
import time
from pathlib import Path

from cdp_browser import ROOT, Network, capture_followers, open_page, response_key

LIST_URL = "https://creator.douyin.com/creator-micro/data-center/content"
DETAIL_URL = "https://creator.douyin.com/creator-micro/work-management/work-detail/{item_id}?enter_from=item_data"
DETAIL_PATTERN = r"data/item/summarize|realtime/analysis/data_center|item/play/source|fans/item/portrait|item_analysis/metrics_trend"


def main(page):
    capture_followers(page, "douyin")
    network = Network(page)

    network.reset()
    page.goto(LIST_URL, timeout=60000)
    page.wait_for_timeout(7000)
    responses = network.bodies(r"web/api/creator/item/list")
    items = (responses[0]["json"] if responses else {}).get("items")
    if items is None:
        print("没拿到抖音作品列表，可能登录已过期，请在采集浏览器重新登录抖音创作者中心", file=sys.stderr)
        return 1

    since = time.time() - 30 * 86400
    # 只取列表第一页（count=10），近 30 天发得多了要翻页
    items = [item for item in items if float(item.get("create_time") or 0) >= since]
    fetched_at = int(time.time() * 1000)

    out_dir = ROOT / "data" / "raw" / os.environ.get("ACCOUNT_TYPE", "official") / "douyin"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "_list.json").write_text(json.dumps({"fetchedAt": fetched_at, "identity": os.environ.get("COLLECT_IDENTITY", ""), "items": items}, ensure_ascii=False), encoding="utf-8")

    for item in items:
        network.reset()
        page.goto(DETAIL_URL.format(item_id=item["id"]), timeout=60000)
        page.wait_for_timeout(6000)
        for tab in ("流量分析", "观众分析"):
            try:
                page.click(f'text="{tab}"', timeout=5000)
                page.wait_for_timeout(3000)
            except Exception:
                pass
        out = {"fetchedAt": fetched_at}
        for response in network.bodies(DETAIL_PATTERN):
            out[response_key(response["url"])] = response["json"]
        (out_dir / f"{item['id']}.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        print("douyin ok", item["id"], (item.get("description") or "")[:20], ",".join(out), file=sys.stderr)
    return 0


if __name__ == "__main__":
    with open_page() as page:
        sys.exit(main(page))
