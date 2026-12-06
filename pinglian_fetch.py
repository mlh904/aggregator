#!/usr/bin/env python3
"""Fetch pinglian search results via headless Chromium with the logged-in
desktop profile, for the aggregator's /api/pinglian endpoint.

Why headless Chromium: pinglian's API requires a logged-in session
(anonymous curl gets 401 ADMIN_AUTH_REQUIRED) and the session cookie
can't be decrypted on mlh (no keyring, Local State has no key). But a
copied desktop Chromium profile works: headless Chromium reads the
session from the copy. The copy must have its Singleton* lock files
removed first, or headless Chromium aborts (the desktop Chromium is
running and holds the lock).

Usage: python3 pinglian_fetch.py <keyword>
Output (stdout, one JSON object):
  {"ok": true, "results": [{"id","title","year","area","type","poster",
    "url","count_123"}]}
  {"ok": false, "error": "...", "results": []}
- Search API: GET /api/videos?search=<kw>&page_size=8 -> 8 videos.
- Detail API: GET /api/videos/<id> -> data.links, counted by pan_type;
  fetched in parallel for the top 3 videos only (each needs its own
  profile copy). count_123 is None when the detail was not fetched.
- Detail page: https://pinglian.lol/videos/<id>.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

PROFILE_SRC = "/data/home/.config/chromium"
CHROMIUM = "/usr/bin/chromium"
SEARCH_URL = "https://pinglian.lol/api/videos?search=%s&page_size=8"
DETAIL_URL = "https://pinglian.lol/api/videos/%s"
DETAIL_PAGE = "https://pinglian.lol/videos/%s"
TOP_DETAIL = 3


def _clean_profile(profile_dir):
    for lock in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        p = os.path.join(profile_dir, lock)
        if os.path.lexists(p):
            os.unlink(p)


def _fetch_json(url, profile_dir, timeout=60):
    cmd = [CHROMIUM, "--headless=new", "--disable-gpu", "--no-sandbox",
           "--user-data-dir=" + profile_dir, "--dump-dom", url]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    m = re.search(r"\{.*\}", r.stdout, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def _count_123(vid, profile_src_copy):
    try:
        data = _fetch_json(DETAIL_URL % vid, profile_src_copy)
        if not data or not data.get("success"):
            return None
        inner = data.get("data") or {}
        links = inner.get("links") or []
        return sum(1 for l in links if l.get("pan_type") == "123")
    except Exception:
        return None


def main():
    kw = (sys.argv[1] if len(sys.argv) > 1 else "").strip()
    if not kw:
        print(json.dumps({"ok": False, "error": "keyword required", "results": []},
                         ensure_ascii=False))
        return 0
    tmp = tempfile.mkdtemp(prefix="pl_fetch_")
    try:
        base = os.path.join(tmp, "profile")
        shutil.copytree(PROFILE_SRC, base, symlinks=True)
        _clean_profile(base)
        data = _fetch_json(SEARCH_URL % urllib.parse.quote(kw), base)
        if not data:
            print(json.dumps({"ok": False, "error": "平连无响应", "results": []},
                             ensure_ascii=False))
            return 0
        if not data.get("success"):
            msg = data.get("message") or ""
            if "登录" in msg or data.get("error_type") == "ADMIN_AUTH_REQUIRED":
                print(json.dumps({"ok": False, "error": "平连登录过期，请在 mlh 桌面浏览器里重新登录平连",
                                 "results": []}, ensure_ascii=False))
            else:
                print(json.dumps({"ok": False, "error": "平连暂不可用：%s" % msg,
                                 "results": []}, ensure_ascii=False))
            return 0
        videos = (data.get("data") or {}).get("list") or []
        results = []
        for v in videos:
            results.append({
                "id": v.get("id"),
                "title": v.get("title") or "",
                "year": str(v.get("year") or ""),
                "area": v.get("area") or "",
                "type": v.get("type_name") or "",
                "poster": v.get("cover") or "",
                "url": DETAIL_PAGE % v.get("id"),
                "count_123": None,
            })
        # Detail counts for the top few, in parallel (each needs its own copy).
        top = [r for r in results[:TOP_DETAIL] if r.get("id") is not None]
        if top:
            copies = []
            try:
                for i in range(len(top)):
                    p = os.path.join(tmp, "profile_d%d" % i)
                    shutil.copytree(base, p, symlinks=True)
                    copies.append(p)
                with ThreadPoolExecutor(max_workers=len(top)) as ex:
                    counts = list(ex.map(
                        lambda t: _count_123(t[0], t[1]),
                        zip([r["id"] for r in top], copies)))
                for r, c in zip(top, counts):
                    r["count_123"] = c
            except Exception:
                pass
        print(json.dumps({"ok": True, "results": results}, ensure_ascii=False))
        return 0
    except Exception as e:
        print(json.dumps({"ok": False, "error": "平连暂不可用：%s" % e,
                         "results": []}, ensure_ascii=False))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
