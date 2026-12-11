"""从快手创作者平台的作品分析页采集近 30 天的作品和互动数据"""

import json
import os
import sys
import time

from playwright.sync_api import TimeoutError

from cdp_browser import ROOT, open_page

LIST_URL = "https://cp.kuaishou.com/statistics/article"
LIST_API = "https://cp.kuaishou.com/rest/cp/creator/analysis/pc/photo/list"
SINCE_DAYS = 30


def photo_list(response):
    if response.get("result") != 1:
        raise ValueError("快手作品分析接口返回失败")
    result = response["data"]["photoList"]
    return result["photoItems"], result["totalCount"]


def fetch_works(page, since):
    with page.expect_response(
        lambda response: response.url.partition("?")[0] == LIST_API and response.request.method == "POST",
        timeout=20000,
    ) as pending:
        page.goto(LIST_URL, wait_until="domcontentloaded", timeout=20000)

    first = pending.value
    query = first.request.post_data_json
    rows, total = photo_list(first.json())
    page_size = query["count"]
    works = {}
    for number in range(max(1, (total + page_size - 1) // page_size)):
        if number:
            response = page.evaluate(
                """async ({ url, body }) => {
                    const response = await fetch(url, {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(body),
                        signal: AbortSignal.timeout(15000)
                    });
                    return response.json();
                }""",
                {"url": first.url, "body": {**query, "page": number}},
            )
            rows, _ = photo_list(response)
        for row in rows:
            if row["publishTime"] >= since:
                works[row["photoId"]] = row
        # 作品分析默认按发布时间从新到旧排列
        if not rows or rows[-1]["publishTime"] < since:
            break
    return list(works.values())


def main(page):
    fetched_at = int(time.time() * 1000)
    try:
        items = fetch_works(page, fetched_at - SINCE_DAYS * 86400 * 1000)
    except TimeoutError:
        print("快手作品分析页未返回作品列表，请检查登录状态", file=sys.stderr)
        return 1

    out_dir = ROOT / "data" / "raw" / os.environ.get("ACCOUNT_TYPE", "official") / "kuaishou"
    out_dir.mkdir(parents=True, exist_ok=True)
    record = {"fetchedAt": fetched_at, "identity": os.environ.get("COLLECT_IDENTITY", ""), "items": items}
    (out_dir / "_list.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    print(f"快手：已采集 {len(items)} 条作品", file=sys.stderr)
    return 0


if __name__ == "__main__":
    with open_page() as page:
        sys.exit(main(page))
