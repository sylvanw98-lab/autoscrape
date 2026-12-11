"""小红书创作者后台采集（CDP 版）：连接采集浏览器，采集近 30 天笔记的数据。

产出与 fetch.mjs 相同：data/raw/<账号类型>/_list.json 与各笔记的 <id>.json。
接口需要页面签名，同样走页面加载 + CDP 读响应体。
"""
import json
import os
import sys
import time

from cdp_browser import ROOT, Network, capture_followers, open_page

ANALYSIS_URL = "https://creator.xiaohongshu.com/statistics/data-analysis"
NOTE_DETAIL_URL = "https://creator.xiaohongshu.com/statistics/note-detail?noteId={note_id}"


def note_key(url):
    """/datacenter/note/ 之后的路径作为存储键，斜线换下划线"""
    tail = url.split("/datacenter/note/")[1].split("?")[0]
    return tail.replace("/", "_")


def capture(page, network, url, pattern):
    network.reset()
    page.goto(url, timeout=60000)
    page.wait_for_timeout(6000)
    out = {}
    for response in network.bodies(pattern, keep_errors=True):
        out[note_key(response["url"])] = response["json"]
    return out


def main(page):
    capture_followers(page, "xhs")
    network = Network(page)

    # 内容分析页默认近 30 天；只取第一页（10 条），发帖多了要翻页
    list_result = capture(page, network, ANALYSIS_URL, r"datacenter/note/analyze/list")
    notes = ((list_result.get("analyze_list") or {}).get("data") or {}).get("note_infos")
    if notes is None:
        print("没拿到笔记列表，可能未登录：" + json.dumps(list_result, ensure_ascii=False)[:300], file=sys.stderr)
        return 1
    fetched_at = int(time.time() * 1000)

    out_dir = ROOT / "data" / "raw" / os.environ.get("ACCOUNT_TYPE", "official")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "_list.json").write_text(json.dumps({"fetchedAt": fetched_at, "identity": os.environ.get("COLLECT_IDENTITY", ""), "notes": notes}, ensure_ascii=False), encoding="utf-8")

    for note in notes:
        out = capture(page, network, NOTE_DETAIL_URL.format(note_id=note["id"]), r"datacenter/note/(base|audience|analyze/audience)")
        out["fetchedAt"] = fetched_at
        (out_dir / f"{note['id']}.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        print("xhs ok", note["id"], note.get("title"), ",".join(out), file=sys.stderr)
    return 0


if __name__ == "__main__":
    with open_page() as page:
        sys.exit(main(page))
