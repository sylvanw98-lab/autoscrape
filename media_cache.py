"""将作品图片保存到看板目录，导出同源地址"""
import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit, parse_qs
from urllib.request import Request, urlopen

from PIL import Image


def cache_post_images(posts, dashboard):
    directory = dashboard / "media"
    directory.mkdir(parents=True, exist_ok=True)
    manifest_path = directory / "posts.json"
    try:
        saved_posts = json.loads(manifest_path.read_text())
    except (OSError, ValueError):
        saved_posts = {}
    def available(url):
        return isinstance(url, str) and url.startswith("/media/") and (dashboard / url.lstrip("/")).is_file()
    urls = {url for post in posts for url in [post.get("thumbnail_url"), *post.get("image_urls", [])]
            if isinstance(url, str) and url.startswith(("http://", "https://"))}

    def download(url):
        # 签名和尺寸参数变化时复用已保存的原图
        parsed = urlsplit(url)
        identity = parsed.netloc + parsed.path
        if parsed.netloc == "finder.video.qq.com":
            query = parse_qs(parsed.query)
            identity += query.get("encfilekey", [""])[0] + ":" + query.get("idx", [""])[0]
        key = hashlib.sha256(identity.encode()).hexdigest()
        existing = next(directory.glob(key + ".*"), None)
        if existing:
            return url, "/media/" + existing.name
        try:
            request = Request(url.replace("http://", "https://", 1), headers={"User-Agent": "Mozilla/5.0"})
            with urlopen(request, timeout=15) as response:
                content = response.read(20 * 1024 * 1024 + 1)
            if len(content) > 20 * 1024 * 1024:
                raise ValueError("图片超过 20MB")
            with Image.open(io.BytesIO(content)) as image:
                suffix = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif", "AVIF": ".avif"}.get(image.format)
                if not suffix:
                    raise ValueError("图片格式不支持")
                image.verify()
            target = directory / (key + suffix)
            target.write_bytes(content)
            return url, "/media/" + target.name
        except Exception:
            return url, url.replace("http://", "https://", 1)

    with ThreadPoolExecutor(max_workers=8) as pool:
        mapping = dict(pool.map(download, sorted(urls)))
    failures = sum(not value.startswith("/media/") for value in mapping.values())
    print(f"作品图片：已保存 {len(mapping) - failures} 张，未取得 {failures} 张")
    for post in posts:
        post["thumbnail_url"] = mapping.get(post.get("thumbnail_url"), post.get("thumbnail_url"))
        post["image_urls"] = [mapping.get(url, url) for url in post.get("image_urls", [])]

        identity = f"{post.get('account_type', 'official')}:{post['platform']}:{post['post_id']}"
        previous = saved_posts.get(identity, {})
        if not available(post.get("thumbnail_url")) and available(previous.get("thumbnail_url")):
            post["thumbnail_url"] = previous["thumbnail_url"]
        images = post["image_urls"]
        old_images = previous.get("image_urls", [])
        post["image_urls"] = [url if available(url) else old_images[index]
                              if index < len(old_images) and available(old_images[index]) else url
                              for index, url in enumerate(images)] if images else old_images
        saved_posts[identity] = {"thumbnail_url": post.get("thumbnail_url"), "image_urls": post["image_urls"]}
    manifest_path.write_text(json.dumps(saved_posts, ensure_ascii=False, indent=2))
