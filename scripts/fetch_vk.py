#!/usr/bin/env python3
"""Скачивает последние посты со стены ВК и сохраняет их в posts.json.

Запускается ботом GitHub Actions по расписанию (см. .github/workflows/vk-posts.yml).
Удалённые во ВК посты пропадают из posts.json сами: файл каждый раз собирается заново.
Если ВК вернул ошибку — старый posts.json остаётся нетронутым, сайт продолжает работать.
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POSTS_FILE = ROOT / "posts.json"
IMG_DIR = ROOT / "vk"

DOMAIN = os.environ.get("VK_DOMAIN", "honoredartist")
TOKEN = os.environ.get("VK_TOKEN", "")
API_HOST = os.environ.get("VK_API_HOST", "api.vk.com")
API_VERSION = "5.199"
MAX_POSTS = int(os.environ.get("VK_MAX_POSTS", "10"))
MAX_IMAGES = 4
WALL_URL = "https://vk.ru/" + DOMAIN


def api_call(method, **params):
    params.update({"access_token": TOKEN, "v": API_VERSION})
    url = "https://%s/method/%s?%s" % (API_HOST, method, urllib.parse.urlencode(params))
    with urllib.request.urlopen(url, timeout=30) as r:
        data = json.load(r)
    if "error" in data:
        raise RuntimeError("VK API error: %s" % data["error"].get("error_msg", data["error"]))
    return data["response"]


def best_photo_url(photo):
    sizes = photo.get("sizes") or []
    if not sizes:
        return None
    best = max(sizes, key=lambda s: (s.get("width") or 0) * (s.get("height") or 0))
    return best.get("url")


def collect_images(attachments):
    urls = []
    for a in attachments or []:
        if a.get("type") == "photo":
            u = best_photo_url(a["photo"])
            if u:
                urls.append(u)
        elif a.get("type") == "video":
            imgs = a["video"].get("image") or []
            if imgs:
                urls.append(max(imgs, key=lambda s: (s.get("width") or 0) * (s.get("height") or 0))["url"])
    return urls[:MAX_IMAGES]


def has_video(attachments):
    return any(a.get("type") == "video" for a in attachments or [])


def build_posts(items):
    posts = []
    for it in items:
        if it.get("marked_as_ads"):
            continue
        src = (it.get("copy_history") or [it])[0]        # у репоста берём оригинал
        text = (it.get("text") or "").strip() or (src.get("text") or "").strip()
        images = collect_images(src.get("attachments")) or collect_images(it.get("attachments"))
        if not text and not images:
            continue
        posts.append({
            "id": "%s_%s" % (it["owner_id"], it["id"]),
            "url": "https://vk.ru/wall%s_%s" % (it["owner_id"], it["id"]),
            "date": it["date"],
            "text": text,
            "images": images,
            "video": has_video(src.get("attachments")) or has_video(it.get("attachments")),
            "repost": bool(it.get("copy_history")),
            "pinned": bool(it.get("is_pinned")),
        })
        if len(posts) >= MAX_POSTS:
            break
    return posts


def download_images(posts):
    """Сохраняем картинки в vk/, чтобы они не пропали, если ВК сменит ссылки."""
    IMG_DIR.mkdir(exist_ok=True)
    keep = set()
    for p in posts:
        local = []
        for i, url in enumerate(p["images"]):
            name = "%s_%d.jpg" % (p["id"].replace("-", "m"), i)
            path = IMG_DIR / name
            keep.add(name)
            if not path.exists():
                try:
                    with urllib.request.urlopen(url, timeout=30) as r:
                        path.write_bytes(r.read())
                except Exception as e:  # не вышло — оставим ссылку на ВК
                    print("image failed:", e, file=sys.stderr)
                    local.append(url)
                    continue
            local.append("vk/" + name)
        p["images"] = local
    for f in IMG_DIR.iterdir():          # удалённые посты — удаляем и их картинки
        if f.is_file() and f.name not in keep and f.name != ".gitkeep":
            f.unlink()


def main():
    if not TOKEN:
        sys.exit("Нет VK_TOKEN (секрет репозитория).")
    # берём с запасом: часть постов может быть рекламой или пустой
    resp = api_call("wall.get", domain=DOMAIN, count=MAX_POSTS + 10, filter="owner")
    posts = build_posts(resp.get("items", []))
    download_images(posts)

    old = None
    if POSTS_FILE.exists():
        try:
            old = json.loads(POSTS_FILE.read_text(encoding="utf-8"))
        except ValueError:
            old = None
    if old and old.get("posts") == posts:
        print("Без изменений.")
        return
    out = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": WALL_URL,
        "posts": posts,
    }
    POSTS_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("Сохранено постов:", len(posts))


if __name__ == "__main__":
    main()
