"""海外平台采集（CDP 版）：TikTok、Instagram、YouTube 与 X 的统一入口，平台取环境变量 COLLECT_PLATFORM。

打开账号主页（PLATFORM_URL_<平台>，来自账号登记的链接），解析页面内嵌数据与接口响应，
产出 data/collections/collection-<时间戳>.json（ingest_overseas 的输入格式：posts 与 profiles）。
登录态在浏览器 profile 中（账号登记行「登录」后扫码）。各平台解析随改版可能失效，
失败时把页面特征与监听到的接口存到 data/raw/collections/probe/ 便于校准。
"""
import json
import os
import re
import sys
import time

from cdp_browser import ROOT, Network, open_page

# 各平台主页上的作品数据提取：页面 HTML 或 XHR 响应 → (posts, profile)，profile 可为 None
PLATFORMS = ("tiktok", "instagram", "youtube", "x")


def parse_count(value):
    """把「1.2 万」「12,345」「3K」等展示文本转成数字"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).replace(",", "").strip()
    match = re.search(r"([\d.]+)\s*(万|亿|[KkMmBb])", text)
    if match:
        number = float(match.group(1))
        unit = match.group(2).lower()
        factor = {"万": 1e4, "亿": 1e8, "k": 1e3, "m": 1e6, "b": 1e9}[unit]
        return int(number * factor)
    plain = re.search(r"[\d.]+", text.replace(",", ""))
    return int(float(plain.group())) if plain else None


# ---------- TikTok：主页 HTML 的 __UNIVERSAL_DATA_FOR_REHYDRATION__ ----------

def extract_tiktok(html, network, account_type):
    match = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">(.*?)</script>', html, re.S)
    if not match:
        return None
    scope = (json.loads(match.group(1)).get("__DEFAULT_SCOPE__") or {})
    detail = scope.get("webapp.user-detail") or {}
    user_info = detail.get("userInfo") or {}
    user = user_info.get("user") or {}
    stats = user_info.get("stats") or {}
    handle = user.get("uniqueId") or ""
    posts = []
    for item in user_info.get("itemList") or []:
        item_stats = item.get("stats") or {}
        posts.append({
            "platform": "tiktok", "id": str(item.get("id") or ""),
            "title": (item.get("desc") or "")[:160],
            "views": item_stats.get("playCount"), "likes": item_stats.get("diggCount"),
            "comments": item_stats.get("commentCount"), "shares": item_stats.get("shareCount"),
            "saves": item_stats.get("collectCount"),
            "url": f"https://www.tiktok.com/@{handle}/video/{item.get('id')}",
            "thumbnailUrl": (item.get("video") or {}).get("cover"),
            "mediaType": "video", "publishedAt": (item.get("createTime") or 0) * 1000,
            "accountType": account_type,
        })
    profile = {"platform": "tiktok", "accountType": account_type, "followers": stats.get("followerCount")} if handle else None
    return posts, profile


# ---------- X：主页 timeline 的 UserTweets GraphQL 响应 ----------

def walk_tweets(node, out):
    """递归找 tweet_results.result，兼容转发与回复的嵌套包装"""
    if isinstance(node, dict):
        result = node.get("tweet_results", {}).get("result") if isinstance(node.get("tweet_results"), dict) else None
        if result:
            tweet = result.get("legacy") or result.get("tweet", {}).get("legacy")
            if tweet and tweet.get("id_str"):
                views = ((result.get("views") or {}).get("count"))
                out.append({
                    "platform": "x", "id": str(tweet.get("id_str")),
                    "title": (tweet.get("full_text") or "")[:160],
                    "views": parse_count(views) if views is not None else None,
                    "likes": tweet.get("favorite_count"), "comments": tweet.get("reply_count"),
                    "shares": tweet.get("retweet_count"),
                    "url": f"https://x.com/i/status/{tweet.get('id_str')}",
                    "thumbnailUrl": next((m.get("media_url_https") for m in tweet.get("extended_entities", {}).get("media", []) if m.get("media_url_https")), None),
                    "mediaType": "video" if tweet.get("extended_entities", {}).get("media", [{}])[0].get("type") in ("video", "animated_gif") else ("image" if tweet.get("extended_entities", {}).get("media") else None),
                    "publishedAt": None, "accountType": os.environ.get("ACCOUNT_TYPE", "official"),
                })
        for value in node.values() if isinstance(node, dict) else []:
            walk_tweets(value, out)
    elif isinstance(node, list):
        for value in node:
            walk_tweets(value, out)


def extract_x(html, network, account_type):
    posts = []
    for response in network.bodies(r"UserTweets|UserByScreenName|UserMedia"):
        walk_tweets(response.get("json"), posts)
    # 按 id 去重（分页响应可能重叠）
    unique = {post["id"]: post for post in posts if post["id"]}
    return list(unique.values()), None


# ---------- YouTube：频道 videos 页的 ytInitialData ----------

def walk_video_renderers(node, out):
    if isinstance(node, dict):
        renderer = node.get("videoRenderer") or node.get("gridVideoRenderer") or node.get("richItemRenderer", {}).get("content", {}).get("videoRenderer") if isinstance(node.get("richItemRenderer"), dict) else node.get("videoRenderer")
        if renderer and renderer.get("videoId"):
            views = ((renderer.get("viewCountText") or {}).get("simpleText")
                     or ((renderer.get("shortViewCountText") or {}).get("simpleText")))
            published = ((renderer.get("publishedTimeText") or {}).get("simpleText"))
            out.append({
                "platform": "youtube", "id": str(renderer.get("videoId")),
                "title": next((run.get("text") for run in (renderer.get("title") or {}).get("runs", [])), "")[:160],
                "views": parse_count(views),
                "url": f"https://www.youtube.com/watch?v={renderer.get('videoId')}",
                "thumbnailUrl": next((t.get("url") for t in reversed((renderer.get("thumbnail") or {}).get("thumbnails", []))), None),
                "publishedText": published,
            })
        for value in node.values():
            walk_video_renderers(value, out)
    elif isinstance(node, list):
        for value in node:
            walk_video_renderers(value, out)


def extract_youtube(html, network, account_type):
    match = re.search(r"var ytInitialData = (\{.*?\});", html, re.S)
    if not match:
        return None
    videos = []
    walk_video_renderers(json.loads(match.group(1)), videos)
    posts = []
    for video in videos:
        published = video.pop("publishedText", None)
        posts.append({
            "platform": "youtube", **video, "comments": None, "likes": None, "shares": None, "saves": None,
            "mediaType": "video", "publishedAt": None, "publishedText": published,
            "accountType": account_type,
        })
    return posts, None


# ---------- Instagram：主页的 web_profile_info 接口响应 ----------

def extract_instagram(html, network, account_type):
    posts = []
    profile = None
    for response in network.bodies(r"web_profile_info|api/v1/users/web_profile|graphql"):
        user = ((response.get("json") or {}).get("data") or {}).get("user") or {}
        if not user:
            continue
        media = user.get("edge_owner_to_timeline_media") or user.get("edge_user_to_top_media") or {}
        for edge in media.get("edges", []):
            node = edge.get("node") or {}
            if not node.get("shortcode"):
                continue
            caption = next((e["node"].get("text") for e in node.get("edge_media_to_caption", {}).get("edges", []) if e.get("node")), "")
            is_video = node.get("is_video") or node.get("product_type") == "clips"
            posts.append({
                "platform": "instagram", "id": node.get("shortcode"),
                "title": (caption or "")[:160],
                "likes": (node.get("edge_liked_by") or node.get("edge_media_preview_like") or {}).get("count"),
                "comments": node.get("edge_media_to_comment", {}).get("count"),
                "views": (node.get("video_view_count")),
                "url": f"https://www.instagram.com/p/{node.get('shortcode')}/",
                "thumbnailUrl": node.get("thumbnail_src") or node.get("display_url"),
                "mediaType": "video" if is_video else "image",
                "publishedAt": (node.get("taken_at_timestamp") or 0) * 1000 if node.get("taken_at_timestamp") else None,
                "accountType": account_type,
            })
        followed = (user.get("edge_followed_by") or {}).get("count")
        if followed is not None:
            profile = {"platform": "instagram", "accountType": account_type, "followers": followed}
    if not posts and not profile:
        return None
    return posts, profile


EXTRACTORS = {
    "tiktok": extract_tiktok,
    "x": extract_x,
    "youtube": extract_youtube,
    "instagram": extract_instagram,
}


def save_probe(platform, html, network):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / "data" / "raw" / "collections" / "probe" / f"{platform}-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "page.html").write_text(html, encoding="utf-8")
    saved = 0
    for response in network.bodies(r".", keep_errors=True):
        name = f"{saved}.json"
        (out_dir / name).write_text(json.dumps(response, ensure_ascii=False), encoding="utf-8")
        saved += 1
    print(f"{platform}：解析失败，页面与 {saved} 份接口响应已存 {out_dir.relative_to(ROOT)}", file=sys.stderr)


def main(page):
    platform = os.environ.get("COLLECT_PLATFORM", "")
    if platform not in PLATFORMS:
        print(f"COLLECT_PLATFORM 不支持：{platform}", file=sys.stderr)
        return 1

    url = os.environ.get(f"PLATFORM_URL_{platform.upper()}", "")
    if not url:
        print(f"缺少 {platform} 的账号链接（PLATFORM_URL_{platform.upper()}），请先在账号登记里补充链接", file=sys.stderr)
        return 1

    account_type = os.environ.get("ACCOUNT_TYPE", "official")
    network = Network(page)
    network.reset()
    page.goto(url, timeout=60000)
    page.wait_for_timeout(10000)

    posts = profile = None
    if platform in EXTRACTORS:
        result = EXTRACTORS[platform](page.content(), network, account_type)
    if result:
        posts, profile = result

    if not posts:
        save_probe(platform, page.content(), network)
        print(f"{platform}：未解析到作品数据，可能未登录或平台改版，样本已存 probe/", file=sys.stderr)
        return 1

    fetched_at = int(time.time() * 1000)
    out_dir = ROOT / "data" / "collections"
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {"posts": posts}
    if profile:
        payload["profiles"] = [profile]
    (out_dir / f"collection-{fetched_at}.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"{platform} ok：{len(posts)} 条作品已写入 collection-{fetched_at}.json", file=sys.stderr)
    return 0


if __name__ == "__main__":
    with open_page() as page:
        sys.exit(main(page))
