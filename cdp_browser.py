"""CDP 采集的公共部分：连接采集浏览器、按正则收集接口响应体与请求、记录粉丝总数。

采集脚本由 update.py 以独立进程运行，浏览器 CDP 地址取环境变量 COLLECTOR_CDP（默认 http://127.0.0.1:9223）；
登录态保存在浏览器 profile 中，脚本只新开页面采集、用完关闭，不动浏览器的其他页面。
"""
import base64
import json
import os
import re
import sys
import time
import urllib.parse
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent

FOLLOWER_HOME = {
    "douyin": "https://creator.douyin.com/creator-micro/home",
    "xhs": "https://creator.xiaohongshu.com/",
    "channels": "https://channels.weixin.qq.com/platform",
}

# 页面文本里明确标注的账号粉丝总数，多处出现且数值一致时才采用
COUNT_ON_PAGE = r"""
() => {
  const pattern = /^(?:(?:粉丝总数|粉丝数|总粉丝数|粉丝量|粉丝累计数量|粉丝总量|粉丝)\s*[:：]?\s*([\d,]+)|([\d,]+)\s*(?:粉丝总数|粉丝数|总粉丝数|粉丝量|粉丝累计数量|粉丝总量|粉丝))$/;
  const values = new Set();
  for (const element of document.querySelectorAll("a, div, span, p, dt, dd, strong")) {
    if (!element.getClientRects().length) continue;
    const match = element.innerText?.trim().match(pattern);
    if (match) values.add(Number((match[1] || match[2]).replaceAll(",", "")));
  }
  if (values.size !== 1) return null;
  const [followers] = values;
  return Number.isSafeInteger(followers) ? followers : null;
}
"""


class Network:
    """按正则收集页面加载期间的接口响应体与请求，reset 开启一轮新的采集窗口"""

    def __init__(self, page):
        self.session = page.context.new_cdp_session(page)
        self.session.send("Network.enable")
        self.events = []
        self.requests = []
        self.session.on("Network.responseReceived", self._on_response)
        self.session.on("Network.requestWillBeSent", self._on_request)

    @staticmethod
    def _params(event):
        # playwright 新版的事件参数不再包一层 params，兼容两种结构
        return event.get("params") or event

    def _on_response(self, event):
        self.events.append({"params": self._params(event)})

    def _on_request(self, event):
        self.requests.append(self._params(event).get("request") or {})

    def reset(self):
        self.events = []
        self.requests = []

    def bodies(self, pattern, keep_errors=False):
        out = []
        for event in self.events:
            params = event.get("params") or {}
            response = params.get("response") or {}
            url = response.get("url") or ""
            if not re.search(pattern, url):
                continue
            try:
                body = self.session.send("Network.getResponseBody", {"requestId": params["requestId"]})
                text = base64.b64decode(body["body"]).decode("utf-8") if body.get("base64Encoded") else body["body"]
                out.append({"url": url, "json": json.loads(text)})
            except Exception as err:
                if keep_errors:
                    out.append({"url": url, "json": {"err": str(err)[:120]}})
        return out


def response_key(url):
    """接口响应对应的存储键：metrics_trend 带查询参数，其余取路径最后两段"""
    parsed = urllib.parse.urlsplit(url)
    if "metrics_trend" in url:
        query = urllib.parse.parse_qs(parsed.query)
        return "trend_{}_{}".format(query.get("metrics", [""])[0], query.get("time_unit", [""])[0])
    parts = [part for part in parsed.path.split("/") if part]
    return "_".join(parts[-2:])


@contextmanager
def open_page():
    """连接采集浏览器并开一个新页面，采集结束关闭页面"""
    endpoint = os.environ.get("COLLECTOR_CDP", "http://127.0.0.1:9223")
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(endpoint, timeout=10000)
        if not browser.contexts:
            raise RuntimeError("采集浏览器没有可用的页面上下文")
        page = browser.contexts[0].new_page()
        try:
            yield page
        finally:
            page.close()


def _save_followers(platform, followers, source=None):
    fetched_at = int(time.time() * 1000)
    directory = ROOT / "data" / "raw" / os.environ.get("ACCOUNT_TYPE", "official") / "followers" / platform
    directory.mkdir(parents=True, exist_ok=True)
    record = {"fetchedAt": fetched_at, "followers": followers}
    if source:
        record["source"] = source
    (directory / f"{fetched_at}.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    print(f"{platform}：已记录粉丝数 {followers}", file=sys.stderr)


def _followers_on_page(page, platform):
    """从后台首页的页面文本读取粉丝总数（抖音、视频号）"""
    page.goto(FOLLOWER_HOME[platform], timeout=60000)
    page.wait_for_function("() => (document.body?.innerText || '').includes('粉丝')", timeout=5000)
    followers = page.evaluate(COUNT_ON_PAGE)
    if followers is None:
        print(f"{platform}：页面没有可确认的粉丝总数", file=sys.stderr)
        return
    _save_followers(platform, followers)


def _followers_xhs(page):
    """小红书的粉丝总数以账号资料接口为准，并与页面显示核对"""
    network = Network(page)
    network.reset()
    page.goto(FOLLOWER_HOME["xhs"], timeout=60000)
    network.reset()
    page.reload(timeout=60000)
    page.wait_for_function(
        """() => document.body.innerText.includes('数据最后更新时间') &&
            [...document.querySelectorAll('.description-text')]
              .some((element) => element.innerText.includes('粉丝数') && element.querySelector('.numerical'))""",
        timeout=15000)
    responses = network.bodies(r"/creator/home/personal_info(?:\?|$)")
    if not responses:
        raise RuntimeError("未取得账号资料响应")
    followers = ((responses[0]["json"].get("data") or {}).get("fans_count"))
    displayed = page.evaluate(
        r"""() => {
          const label = [...document.querySelectorAll('.description-text span')]
            .find((element) => element.textContent.trim() === '粉丝数');
          const value = label?.parentElement.querySelector('.numerical')?.textContent.trim();
          return value && /^[\d,]+$/.test(value) ? Number(value.replaceAll(',', '')) : null;
        }""")
    if not (isinstance(followers, int) and followers >= 0 and displayed == followers):
        raise RuntimeError("接口粉丝总数与页面显示不一致")
    _save_followers("xhs", followers, "creator/home/personal_info.fans_count")


def capture_followers(page, platform):
    """从创作者后台首页读取粉丝总数，读不到不影响后续采集"""
    try:
        if platform == "xhs":
            _followers_xhs(page)
        else:
            _followers_on_page(page, platform)
    except Exception:
        print(f"{platform}：未读取到账号粉丝总数", file=sys.stderr)
