"""视频号助手采集（CDP 版）：连接采集浏览器，采集近 30 天视频的数据。

产出与 fetch_channels.mjs 相同：data/raw/<账号类型>/channels/_list.json 与各视频的 <objectId>.json。
先在页面里点开「单篇视频」让页面发一次 post_list，记下请求头与参数模板，再用同样的头在页面内调列表与详情接口。
"""
import json
import os
import sys
import time

from cdp_browser import ROOT, Network, capture_followers, open_page

POST_URL = "https://channels.weixin.qq.com/platform/statistic/post"
HEADER_KEEP = ("x-", "finger", "content-type")


def main(page):
    capture_followers(page, "channels")
    network = Network(page)

    page.goto(POST_URL, timeout=60000)
    # 登录过期时页面停在扫码页，等不到这个按钮；网慢时也最多等 20 秒
    try:
        page.wait_for_selector('text="单篇视频"', timeout=20000)
    except Exception:
        print("视频号助手没登录：请在采集浏览器里用微信扫码登录视频号助手", file=sys.stderr)
        return 1
    page.wait_for_timeout(1000)
    network.reset()
    page.click('text="单篇视频"', timeout=10000)
    page.wait_for_timeout(4000)
    request = next((r for r in network.requests if "statistic/post_list" in r.get("url", "")), None)
    if request is None:
        print("没拿到视频号作品列表请求，可能登录已过期，请在采集浏览器重新扫码登录视频号助手", file=sys.stderr)
        return 1

    template = json.loads(request.get("postData") or "{}")
    headers = {k: v for k, v in (request.get("headers") or {}).items() if k.lower().startswith(HEADER_KEEP)}
    base = request["url"].split("statistic/post_list")[0] + "statistic/"
    query = request["url"].split("?")[1]

    def call(name, body):
        payload = {**template, **body, "timestamp": str(int(time.time() * 1000))}
        text = page.evaluate(
            """async ([url, headers, body]) => {
                 const r = await fetch(url, { method: 'POST', headers, body: JSON.stringify(body), signal: AbortSignal.timeout(15000) });
                 return await r.text();
               }""",
            [f"{base}{name}?{query}", headers, payload])
        result = json.loads(text)
        if result.get("errCode") != 0:
            raise RuntimeError(f"{name} 返回 {result.get('errCode')} {result.get('errMsg')}")
        return result.get("data")

    now = int(time.time())
    day0 = now - (now + 8 * 3600) % 86400  # 北京时间今天零点
    listing = call("post_list", {"pageSize": 50, "currentPage": 1, "startTime": day0 - 30 * 86400, "endTime": day0 + 86400})
    posts = listing.get("list") or []
    fetched_at = int(time.time() * 1000)

    out_dir = ROOT / "data" / "raw" / os.environ.get("ACCOUNT_TYPE", "official") / "channels"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "_list.json").write_text(json.dumps({"fetchedAt": fetched_at, "identity": os.environ.get("COLLECT_IDENTITY", ""), "list": posts}, ensure_ascii=False), encoding="utf-8")

    for post in posts:
        out = {"fetchedAt": fetched_at}
        # 单条详情拿不到不影响列表里的完播率等指标，所以只记下错误
        try:
            out["lost_rate"] = call("get_feed_lost_rate", {"feedId": post["objectId"]})
        except Exception as err:
            out["lost_rate_err"] = str(err)
        try:
            start = post["createTime"] - (post["createTime"] + 8 * 3600) % 86400
            out["by_source"] = call("feed_aggreagate_data_by_tab_type", {"feedId": post["objectId"], "startTs": str(start), "endTs": str(day0), "interval": 3})
            out["by_source_start"] = start
        except Exception as err:
            out["by_source_err"] = str(err)
        (out_dir / f"{post['objectId']}.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        print("channels ok", post["objectId"], ((post.get("desc") or {}).get("description") or "")[:20], ",".join(out), file=sys.stderr)
    return 0


if __name__ == "__main__":
    with open_page() as page:
        sys.exit(main(page))
