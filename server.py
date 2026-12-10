#!/usr/bin/env python3
"""茉莉的聚合搜索站（美国服务器 版）。
一个搜索框搜易搜，默认只搜移动云盘；下面收着常用站点和文档。
纯标准库，不用装任何依赖。跑在 美国服务器 上，端口 8899。
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8899
BASE = os.path.dirname(os.path.abspath(__file__))
SITES_FILE = os.path.join(BASE, "sites.json")

YISOU = "http://39.96.215.72:62666"
PAN123 = "https://www.123panfx.com"

PAN_TYPES = [
    ("", "全部"), ("0", "夸克"), ("1", "阿里"), ("2", "百度"),
    ("3", "UC"), ("4", "迅雷"), ("5", "123"), ("6", "115"),
    ("7", "天翼"), ("8", "移动"), ("9", "磁力"), ("10", "光鸭"),
]
TYPE_NAMES = dict(PAN_TYPES)

DEFAULT_SITES = [
    {"name": "易搜", "url": "http://39.96.215.72:62666/",
     "note": "自建网盘资源搜索，聚合夸克、百度、阿里、UC、迅雷、移动、天翼、115 等"},
    {"name": "123资源网", "url": "https://www.123panfx.com/", "note": "123云盘资源分享社区"},
    {"name": "金山文档", "url": "https://www.kdocs.cn/l/cpgviKFaTZF3?R=L1MvNA==",
     "note": "文档，需登录后查看"},
    {"name": "影盘社", "url": "https://www.yingpanshe.com/",
     "note": "夸克网盘资源为主，也聚合百度、阿里、迅雷、UC"},
     {"name": "盘搜", "url": "http://188.239.22.191:54312",
      "note": "影视收录站，搜片名找版本，移动云盘分享（链接后台生成）"},
     {"name": "INME", "url": "https://inme.anivixe.com/",
      "note": "动漫/影视站，INME 分组只展示移动云盘链接"},
]

_sites_lock = threading.Lock()


def http_get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36", "Accept": "application/json, text/plain, */*", "Accept-Language": "zh-CN,zh;q=0.9", "Referer": "http://39.96.215.72:62666/"})
    if "yiso" in url:
        try:
            _ck = open("/data/home/aggregator/yisou_cookie.txt", encoding="utf-8").read().strip()
        except Exception:
            _ck = ""
        if _ck:
            req.add_header("Cookie", _ck)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def http_post_json(url, obj, timeout=20):
    data = json.dumps(obj).encode("utf-8")
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def yisou_detail(source_id):
    try:
        d = json.loads(http_get(YISOU + "/api/source/detail/%s" % source_id, timeout=6))
        det = (d.get("data") or {}).get("detail") or {}
        return det.get("url") or ""
    except Exception:
        return ""


def search_yisou(keyword, pan_type):
    pan_type = "8"  # force mobile only: Yisou panType 8 = 移动云盘
    url = YISOU + "/api/search/local?keyword=" + urllib.parse.quote(keyword)
    if pan_type:
        url += "&panType=" + pan_type
    try:
        d = json.loads(http_get(url, timeout=6))
    except Exception as e:
        return {"ok": False, "error": "易搜暂不可用：%s" % e, "results": []}
    recs = ((d.get("data") or {}).get("records")) or []
    recs = [r for r in recs if str(r.get("isType")) == "8"]  # only mobile results
    recs = recs[:10]
    with ThreadPoolExecutor(max_workers=10) as ex:
        urls = list(ex.map(lambda r: yisou_detail(r.get("sourceId")), recs))
    results = []
    for r, u in zip(recs, urls):
        results.append({
            "title": r.get("title") or "",
            "times": r.get("times") or "",
            "type": TYPE_NAMES.get(str(r.get("isType")), ""),
            "url": u or (YISOU + "/s/%s/1" % urllib.parse.quote(keyword)),
            "desc": r.get("description") or "",
        })
    return {"ok": True, "total": (d.get("data") or {}).get("total", len(results)),
            "results": results}


DOCS_LINK = "https://www.kdocs.cn/l/cpgviKFaTZF3?R=L1MvNA=="
DOCS_FILE = os.path.join(BASE, "docs_snapshot.json")


def load_docs_snapshot():
    try:
        with open(DOCS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        recs = d.get("records") or []
        return d, [r for r in recs if isinstance(r, dict)]
    except Exception:
        return {}, []


def search_docs(keyword):
    snap, recs = load_docs_snapshot()
    if not recs:
        return {"ok": False, "error": "文档快照还没抓到，去金山表格里看",
                "results": []}
    kw = keyword.lower()
    matches = []
    for r in recs:
        hay = " ".join(str(r.get(k) or "") for k in
                       ("title", "desc", "category", "meta")).lower()
        if kw in hay:
            matches.append({
                "title": r.get("title") or "",
                "times": r.get("date") or "",
                "type": r.get("category") or "文档",
                "url": r.get("link") or DOCS_LINK,
                "desc": r.get("desc") or "",
            })
    return {"ok": True, "total": len(matches), "results": matches[:10],
            "snapshot": snap.get("updated") or ""}


def _pan123_url(keyword):
    enc = urllib.parse.quote(keyword, safe="").replace("%", "_")
    return PAN123 + "/?search-%s-1.htm" % enc


class _Pan123Parser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.results = []
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if "thread-" in href and ".htm" in href:
                self._href = href
                self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            href, text = self._href, "".join(self._text).strip()
            self._href = None
            self._text = []
            if "#" in href:
                return
            if not text or text.isdigit():
                return
            url = href
            if url.startswith("/"):
                url = PAN123 + url
            elif not url.startswith("http"):
                url = PAN123 + "/" + url
            if not any(r["url"] == url for r in self.results):
                self.results.append({"title": text, "url": url})


def search_pan123(keyword):
    try:
        html = http_get(_pan123_url(keyword), timeout=20)
    except Exception as e:
        return {"ok": False, "error": "123资源网暂不可用：%s" % e, "results": []}
    p = _Pan123Parser()
    try:
        p.feed(html)
    except Exception:
        pass
    results = []
    for r in p.results[:10]:
        results.append({"title": r["title"], "times": "", "type": "123资源网",
                        "url": r["url"], "desc": ""})
    return {"ok": True, "total": len(p.results), "results": results}




MELOST_URL = "https://www.melost.cn/v1/search/disk"
MELOST_LABELS = {"QUARK": "夸克", "BAIDU": "百度", "ALIYUN": "阿里",
                 "XUNLEI": "迅雷", "UC": "UC", "TIANYI": "天翼",
                 "115": "115", "123": "123", "PIKPAK": "PikPak",
                 "MAGNET": "磁力"}

def _strip_em(s):
    return str(s or "").replace("<em>", "").replace("</em>", "")

def _melost_post(keyword):
    # The melost API is called with curl, not urllib: the server/proxy
    # closes the connection early and urllib's http.client then raises
    # IncompleteRead on the (truncated) body, even after retries, while
    # curl reliably reads the full response. Verified 2026-11-30.
    import subprocess as _sp
    body = {"page": 1, "q": keyword, "user": "", "exact": False,
            "user_distinct": False, "format": [], "share_time": "",
            "share_year": "", "size": 50, "order": "", "type": "",
            "search_ticket": "", "exclude_user": [],
            "adv_params": {"wechat_pwd": "", "search_code": "",
                           "platform": "pc", "fp_data": "",
                           "automated": "0"}}
    payload = json.dumps(body).encode("utf-8")
    cmd = ["curl", "-s", "--max-time", "25", "-X", "POST", MELOST_URL,
           "-H", "Content-Type: application/json",
           "-H", "Accept: application/json, text/plain, */*",
           "-H", "Origin: https://www.melost.cn",
           "-H", "Referer: https://www.melost.cn/search",
           "-H", "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                 "AppleWebKit/537.36 (KHTML, like Gecko) "
                 "Chrome/124.0.0.0 Safari/537.36",
           "--data-binary", "@-"]
    r = _sp.run(cmd, input=payload, capture_output=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError("curl exit %d" % r.returncode)
    return json.loads(r.stdout.decode("utf-8", "replace"))

def search_yingpanshe(keyword):
    try:
        d = _melost_post(keyword)
    except Exception as e:
        return {"ok": False, "error": "影盘社暂不可用：%s" % e, "results": []}
    if d.get("code") != 200:
        return {"ok": False, "error": "影盘社暂不可用：%s" % (d.get("msg") or "接口异常"),
                "results": []}
    data = d.get("data") or {}
    lst = data.get("list") or []
    items = []
    for it in lst:
        link = (it.get("link") or "").strip()
        if not link:
            continue
        dtype = str(it.get("disk_type") or "").upper()
        label = MELOST_LABELS.get(dtype, dtype or "网盘")
        title = _strip_em(it.get("disk_name") or it.get("files") or "").strip()
        if not title:
            continue
        if len(title) > 80:
            title = title[:80] + "…"
        files = _strip_em(it.get("files") or "")
        names = []
        for line in files.splitlines():
            line = line.strip()
            if line.startswith("file:"):
                line = line[5:].strip()
            if line:
                names.append(line)
        desc = " · ".join(names[:2])
        pwd = (it.get("disk_pass") or "").strip()
        if pwd:
            desc = (desc + " " if desc else "") + "提取码：" + pwd
        times = str(it.get("shared_time") or "")[:10]
        items.append({"title": title, "type": label, "times": times,
                      "url": link, "desc": desc, "_quark": 1 if dtype == "QUARK" else 0})
    # Quark first (stable), then the rest; show top 10.
    items.sort(key=lambda r: -r["_quark"])
    results = []
    for r in items[:10]:
        r = dict(r)
        r.pop("_quark", None)
        results.append(r)
    return {"ok": True, "total": data.get("total") or len(lst), "results": results}


def hot_keywords():
    try:
        d = json.loads(http_get(YISOU + "/api/index/getHotSource", timeout=10))
        data = d.get("data") or []
        out = []
        for it in data:
            if isinstance(it, dict):
                out.append(it.get("keyword") or it.get("name") or it.get("title") or "")
            elif isinstance(it, str):
                out.append(it)
        return [x for x in out if x][:10]
    except Exception:
        return []



TMDB_KEY_FILE = os.path.join(BASE, "tmdb_key.txt")
TMDB_IMG = "https://image.tmdb.org/t/p/w342"

def _tmdb_key():
    try:
        with open(TMDB_KEY_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return os.environ.get("TMDB_API_KEY", "")

_daily_cache = {"key": "", "ts": 0, "data": []}
_daily_lock = threading.Lock()

def _tmdb_get(path, key):
    url = "https://api.themoviedb.org/3" + path + ("&" if "?" in path else "?") + "api_key=" + key + "&language=zh-CN"
    return json.loads(http_get(url, timeout=15))

_suggest_cache = {}
_suggest_lock = threading.Lock()

def search_tmdb(keyword):
    """TMDB 搜剧名/电影名，返回带海报的联想结果（借鉴平连的搜索下拉样式）。"""
    import time as _time
    key = _tmdb_key()
    if not key:
        return {"ok": False, "error": "TMDB 未配置", "results": []}
    now = _time.time()
    with _suggest_lock:
        hit = _suggest_cache.get(keyword)
        if hit and now - hit[0] < 600:
            return hit[1]
    try:
        d = _tmdb_get("/search/multi?query=" + urllib.parse.quote(keyword) + "&page=1&include_adult=false", key)
    except Exception as e:
        return {"ok": False, "error": "TMDB 暂不可用：%s" % e, "results": []}
    results = []
    for r in (d.get("results") or []):
        if r.get("media_type") not in ("tv", "movie"):
            continue
        if not r.get("poster_path"):
            continue
        title = r.get("name") or r.get("title") or r.get("original_name") or ""
        if not title:
            continue
        date = r.get("first_air_date") or r.get("release_date") or ""
        region = ",".join(r.get("origin_country") or []) or (r.get("original_language") or "")
        results.append({
            "id": r.get("id"),
            "type": "剧集" if r.get("media_type") == "tv" else "电影",
            "title": title,
            "year": date[:4],
            "region": region,
            "poster": TMDB_IMG + r.get("poster_path"),
            "overview": (r.get("overview") or "")[:80],
        })
        if len(results) >= 8:
            break
    out = {"ok": True, "results": results}
    with _suggest_lock:
        _suggest_cache[keyword] = (now, out)
        if len(_suggest_cache) > 50:
            _suggest_cache.clear()
    return out

_pinglian_cache = {}
_pinglian_lock = threading.Lock()
PINGLIAN_FETCH = os.path.join(BASE, "pinglian_fetch.py")


def search_pinglian(keyword):
    # 平连 123 资源：经无界面浏览器（带登录会话）调平连接口，见 pinglian_fetch.py。
    import subprocess as _sp
    import sys as _sys
    import time as _time
    now = _time.time()
    with _pinglian_lock:
        hit = _pinglian_cache.get(keyword)
        if hit and now - hit[0] < 600:
            return hit[1]
    try:
        r = _sp.run([_sys.executable, PINGLIAN_FETCH, keyword],
                    capture_output=True, text=True, timeout=60)
        d = json.loads(r.stdout)
    except Exception as e:
        return {"ok": False, "error": "平连暂不可用：%s" % e, "results": []}
    if not d.get("ok"):
        return {"ok": False, "error": d.get("error") or "平连暂不可用", "results": []}
    results = []
    for it in (d.get("results") or []):
        c = it.get("count_123")
        desc = ""
        if c is not None:
            desc = "123云盘 ×%d 个资源" % c if c > 0 else "未见 123 云盘资源"
        results.append({
            "url": it.get("url") or ("https://pinglian.lol/search?q=" + urllib.parse.quote(it.get("title") or keyword)),
            "title": it.get("title") or "",
            "type": it.get("type") or "",
            "times": " · ".join([x for x in (it.get("year"), it.get("area")) if x]),
            "desc": desc,
        })
    out = {"ok": True, "results": results}
    with _pinglian_lock:
        _pinglian_cache[keyword] = (now, out)
        if len(_pinglian_cache) > 50:
            _pinglian_cache.clear()
    return out


def _tmdb_details(tv_id, key):
    try:
        d = _tmdb_get("/tv/%s" % tv_id, key)
        nxt = d.get("next_episode_to_air") or {}
        last = d.get("last_episode_to_air") or {}
        return {"next": {"season": nxt.get("season_number"), "episode": nxt.get("episode_number"),
                "air_date": nxt.get("air_date"), "ep_name": nxt.get("name")},
                "last": {"season": last.get("season_number"), "episode": last.get("episode_number"),
                "air_date": last.get("air_date"), "ep_name": last.get("name")}}
    except Exception:
        return {}

# ---- 盘搜 / INME（2026-12-06 新增）----
PANSOU = "http://188.239.22.191:54312"
INME = "https://inme.anivixe.com"
INME_INDEX_FILE = os.path.join(BASE, "inme_index.json")
INME_INDEX_TTL = 12 * 3600  # INME 索引 12 小时刷新一次

_pansou_share_cache = {}  # package_id -> (result, expires_at datetime|None)
_pansou_share_inflight = {}  # package_id -> {"event": threading.Event, "result": dict}
_pansou_share_lock = threading.Lock()
_inme_index = {"built_at": 0, "items": [], "building": False}
_inme_lock = threading.Lock()
_inme_fresh_links = {}   # slug -> (links, ts)：搜索命中时实时重取的详情页链接，10 分钟缓存
_inme_fresh_lock = threading.Lock()


def _fmt_size(n):
    try:
        n = float(n or 0)
    except Exception:
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024
    return ""


def search_pansou(keyword):
    """盘搜：影视收录站，只读搜索接口 /api/public/search。

    这里只返回收录信息（片名/年份/画质/文件数/版本数）。真正的移动云盘
    分享链接要对每个版本再调 share 接口、由盘搜后台打包生成（约 1~2 分钟，
    见 _pansou_share），所以结果里只给 package_id，链接由前端异步取。
    """
    try:
        url = PANSOU + "/api/public/search?q=" + urllib.parse.quote(keyword) + "&limit=10"
        d = json.loads(http_get(url, timeout=8))
    except Exception as e:
        print("[pansou] q=%r error=%s" % (keyword, e), flush=True)
        return {"ok": False, "error": "盘搜没连上：" + str(e), "results": []}
    out = []
    for it in (d.get("items") or [])[:3]:
        rs = it.get("rapid_summary") or {}
        title = (it.get("title") or "").strip()
        year = it.get("release_year")
        fc = rs.get("file_count") or it.get("file_count") or 0
        size = rs.get("total_size_bytes") or it.get("total_size_bytes") or 0
        pkg = rs.get("package_count") or 0
        pid = rs.get("first_package_id")
        times = ""
        if year:
            times += str(year)
        if fc:
            times += (" · " if times else "") + "%d 个文件" % fc
        if size:
            times += (" · " if times else "") + _fmt_size(size)
        out.append({
            "title": title + (" (%s)" % year if year else ""),
            "url": PANSOU + "/search?q=" + urllib.parse.quote(keyword),
            "type": ((rs.get("qualities") or [None])[0] or it.get("quality") or "影视"),
            "times": times,
            "desc": ("盘搜收录 · %d 个版本" % pkg) if pkg else "盘搜收录",
            "package_id": pid,
            "resource_id": it.get("id"),
        })
    total = d.get("total")
    print("[pansou] q=%r total=%s n=%d" % (keyword, total, len(out)), flush=True)
    return {"ok": True, "total": total, "results": out}


def _pansou_share_poll(package_id, timeout_s=150):
    """向盘搜请求一个版本的移动云盘分享链接，轮询直到就绪/失败/超时。"""
    share_url = PANSOU + "/api/public/packages/%s/share" % package_id
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        try:
            req = urllib.request.Request(share_url, data=b"", method="POST",
                                         headers={"Accept": "application/json",
                                                  "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"})
            with urllib.request.urlopen(req, timeout=10) as r:
                last = json.loads(r.read().decode("utf-8", "ignore"))
        except Exception as e:
            last = {"status": "error", "error_code": str(e)}
        status = (last or {}).get("status")
        if status == "ready":
            url = (last.get("shared_url") or last.get("url") or "").strip()
            if url:
                return {"ok": True, "url": url, "passcode": last.get("passcode") or "",
                        "display_name": last.get("display_name") or "",
                        "expires_at": last.get("expires_at") or ""}
            return {"ok": False, "error": "盘搜已就绪但没给链接"}
        if status in ("failed", "error"):
            return {"ok": False, "error": "盘搜交付失败：" + str(last.get("error_code") or last.get("error") or status)}
        time.sleep(5)
    return {"ok": False, "status": "generating",
            "error": "移动云盘链接还在生成中（盘搜后台打包约 1~2 分钟），请稍后再试，或去盘搜站内查看"}


def _pansou_share(package_id):
    """取盘搜分享链接：先读缓存（按 expires_at），再合并并发请求。"""
    import datetime as _dt
    now = _dt.datetime.now(_dt.timezone.utc)
    with _pansou_share_lock:
        cached = _pansou_share_cache.get(str(package_id))
        if cached:
            res, exp = cached
            if exp is None or exp > now:
                return dict(res)
        inflight = _pansou_share_inflight.get(str(package_id))
        if inflight is None:
            inflight = {"event": threading.Event(), "result": None}
            _pansou_share_inflight[str(package_id)] = inflight
            owner = True
        else:
            owner = False
    if not owner:
        inflight["event"].wait(timeout=160)
        return dict(inflight["result"]) if inflight["result"] else {"ok": False, "status": "generating", "error": "移动云盘链接还在生成中，请稍后再试"}
    try:
        res = _pansou_share_poll(str(package_id))
    except Exception as e:
        res = {"ok": False, "error": "盘搜分享接口出错：" + str(e)}
    exp = None
    if res.get("ok") and res.get("expires_at"):
        try:
            exp = _dt.datetime.fromisoformat(res["expires_at"].replace("Z", "+00:00"))
        except Exception:
            exp = None
    with _pansou_share_lock:
        if res.get("ok"):
            _pansou_share_cache[str(package_id)] = (res, exp)
        inflight["result"] = res
        inflight["event"].set()
        _pansou_share_inflight.pop(str(package_id), None)
    return dict(res)

# ---- INME ----
_INME_PAN_NAMES = {
    "pan.quark.cn": "夸克", "pan.baidu.com": "百度", "yun.139.com": "移动",
    "pan.aliyun.com": "阿里", "drive.uc.cn": "UC", "www.123pan.com": "123",
    "115.com": "115", "pan.xunlei.com": "迅雷",
}
_inme_session = {"opener": None, "accepted_at": 0}
_inme_session_lock = threading.Lock()


def _inme_new_session():
    """建一个带 cookie 的 INME 会话，并点一次站内须知同意（POST /notice/accept/）。

    INME 详情页要先同意这份站内须知（只是站方免责声明，不登录、不交任何
    个人信息）；同意后服务端发 inme_visitor 等 cookie，详情页才返回 200，
    否则 302 回首页。只用站方公开的同意接口。
    """
    import http.cookiejar as _cj
    jar = _cj.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
    home = opener.open(urllib.request.Request(INME + "/", headers=headers), timeout=15).read().decode("utf-8", "ignore")
    m = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', home)
    v = re.search(r'name="version" value="([^"]+)"', home)
    if not m:
        raise RuntimeError("INME 首页没找到 csrf token")
    data = urllib.parse.urlencode({"csrfmiddlewaretoken": m.group(1),
                                   "version": v.group(1) if v else "",
                                   "acknowledged": "1"}).encode()
    req = urllib.request.Request(INME + "/notice/accept/", data=data,
                                 headers={**headers, "Content-Type": "application/x-www-form-urlencoded",
                                          "Referer": INME + "/"})
    r = opener.open(req, timeout=15)
    if r.status != 200:
        raise RuntimeError("INME 须知同意失败，HTTP %s" % r.status)
    return opener


def _inme_get_session():
    with _inme_session_lock:
        if _inme_session["opener"] is not None and time.time() - _inme_session["accepted_at"] < 3600:
            return _inme_session["opener"]
        opener = _inme_new_session()
        _inme_session["opener"] = opener
        _inme_session["accepted_at"] = time.time()
        return opener


def _inme_fetch(url, timeout=15):
    """用 INME 会话取一个页面；若被 302 回首页（须知失效），重建会话再试一次。"""
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
    opener = _inme_get_session()
    for attempt in range(2):
        try:
            with opener.open(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
                html = r.read().decode("utf-8", "ignore")
                if r.geturl().rstrip("/") == INME and url.rstrip("/") != INME:
                    raise RuntimeError("redirected-home")
                return html
        except Exception:
            if attempt == 0:
                with _inme_session_lock:
                    _inme_session["opener"] = None
                opener = _inme_get_session()
            else:
                raise
    raise RuntimeError("INME 取页失败")


def _inme_parse_media(slug, html):
    title = ""
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
    if m:
        title = re.sub(r"<[^>]+>", "", m.group(1)).strip()
    if not title:
        m = re.search(r"<title>([^<]+) · InMe</title>", html)
        title = m.group(1).strip() if m else slug
    rating = ""
    m = re.search(r"★\s*([0-9.]+)", html)
    if m:
        rating = m.group(1)
    year = ""
    mtype = ""
    m = re.search(r'<p class="eyebrow">\s*(动漫|电影|电视剧|综艺)\s*/\s*(19\d\d|20\d\d)\s*</p>', html)
    if m:
        mtype = m.group(1)
        year = m.group(2)
    if not year:
        years = [int(y) for y in re.findall(r"\b(19[0-9]{2}|20[0-9]{2})\b", html)]
        years = [y for y in years if 1990 <= y <= 2026]
        if years:
            year = str(min(years))
    links = []
    mobile_dead = False
    seen = set()
    for href in re.findall(r'href="(https://[^"]+)"', html):
        host = urllib.parse.urlparse(href).netloc
        pan = _INME_PAN_NAMES.get(host)
        if not pan:
            continue
        # INME 分组只展示移动云盘链接：139 链接保留进索引，由 search_inme 只取移动，不再丢弃
        if href in seen:
            continue
        seen.add(href)
        links.append({"pan": pan, "url": href})
    return {"slug": slug, "title": title, "year": year, "type": mtype,
            "rating": rating, "url": INME + "/media/" + slug + "/",
            "links": links, "mobile_dead": mobile_dead}


def _inme_build_index():
    with _inme_lock:
        if _inme_index["building"]:
            return
        _inme_index["building"] = True
    try:
        sm = http_get(INME + "/sitemap.xml", timeout=15)
        slugs = []
        for loc in re.findall(r"<loc>([^<]+)</loc>", sm):
            p = urllib.parse.urlparse(loc).path
            if p.startswith("/media/") and p.count("/") >= 3:
                slugs.append(urllib.parse.unquote(p.split("/")[2]))
        slugs = sorted(set(slugs))

        def _one(slug):
            try:
                return _inme_parse_media(slug, _inme_fetch(INME + "/media/" + urllib.parse.quote(slug) + "/"))
            except Exception:
                return None
        items = []
        with ThreadPoolExecutor(max_workers=6) as ex:
            for it in ex.map(_one, slugs):
                if it:
                    items.append(it)
        items.sort(key=lambda x: x["title"])
        data = {"built_at": int(time.time()), "items": items}
        with open(INME_INDEX_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        with _inme_lock:
            _inme_index.update(built_at=data["built_at"], items=items)
    except Exception as e:
        print("INME 索引建立失败：", e)
    finally:
        with _inme_lock:
            _inme_index["building"] = False


def _inme_load_cached():
    try:
        with open(INME_INDEX_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("items"):
            with _inme_lock:
                _inme_index.update(built_at=data.get("built_at", 0), items=data["items"])
            return True
    except Exception:
        pass
    return False


def _inme_ensure_index():
    with _inme_lock:
        fresh = bool(_inme_index["items"]) and (time.time() - _inme_index["built_at"] < INME_INDEX_TTL)
        building = _inme_index["building"]
    if fresh:
        return True
    if not building:
        threading.Thread(target=_inme_build_index, daemon=True).start()
    return bool(_inme_index["items"])


def search_inme(keyword):
    """INME：搜自家片库索引（sitemap 枚举 + 详情页解析，12 小时刷新）。

    不走 INME 站内那个要人机验证的第三方搜索，只读它公开的片库详情页；
    INME 分组只展示移动云盘链接（夸克/百度等一律不展示）；某部没有移动链接时照常返回该部，由前端提示暂无移动链接。
    """
    if not _inme_ensure_index():
        return {"ok": False, "error": "INME 索引建立中（全站约 46 部，首次约 1 分钟），请稍后刷新再试", "results": []}
    kw = keyword.casefold()
    out = []
    with _inme_lock:
        items = list(_inme_index["items"])

    def _fresh_links(it):
        """命中条目实时重取详情页链接：分享链接会被站方更换，
        12 小时目录缓存里的旧链接可能已失效。10 分钟缓存 + 失败回退索引值。"""
        slug = it["slug"]
        now = time.time()
        with _inme_fresh_lock:
            hit = _inme_fresh_links.get(slug)
            if hit and now - hit[1] < 600:
                return hit[0]
        try:
            parsed = _inme_parse_media(slug, _inme_fetch(INME + "/media/" + urllib.parse.quote(slug) + "/"))
            links = parsed["links"] or it["links"]
        except Exception as e:
            print("[inme] 实时刷新 %s 失败，回退索引: %s" % (slug, e), flush=True)
            links = it["links"]
        with _inme_fresh_lock:
            _inme_fresh_links[slug] = (links, now)
            if len(_inme_fresh_links) > 100:
                _inme_fresh_links.clear()
        return links

    for it in items:
        if kw in it["title"].casefold() or kw in it["slug"].casefold():
            links = [l for l in _fresh_links(it) if l.get("pan") == "移动"]
            desc = "INME 收录 · 移动云盘" if links else "INME 收录 · 暂无移动云盘链接"
            out.append({
                "title": it["title"] + (" (%s)" % it["year"] if it["year"] else ""),
                "url": it["url"],
                "type": (it["type"] or "影视") + (" · ★" + it["rating"] if it["rating"] else ""),
                "times": it["year"],
                "desc": desc,
                "links": links,
            })
        if len(out) >= 8:
            break
    return {"ok": True, "results": out}

def fetch_daily():
    import datetime as _dt
    today = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).date().isoformat()
    now = _dt.datetime.now(_dt.timezone.utc).timestamp()
    with _daily_lock:
        if _daily_cache["key"] == today and now - _daily_cache["ts"] < 3600 and _daily_cache["data"]:
            return _daily_cache["data"]
    key = _tmdb_key()
    if not key:
        return {"drama": [], "anime": [], "variety": []}
    shows = []
    def _get_with_retry(path, key):
        import time as _time
        for attempt in range(3):
            try:
                return _tmdb_get(path, key)
            except Exception as e:
                msg = str(e)
                if "429" in msg or "500" in msg or "502" in msg or "503" in msg or "timed out" in msg or "urlopen error" in msg:
                    _time.sleep(2 * (attempt + 1))
                    continue
                return {}
        return {}
    try:
        first = _get_with_retry("/tv/airing_today?page=1&timezone=Asia/Shanghai", key)
        total_pages = first.get("total_pages") or 1
        shows += first.get("results") or []
        if total_pages > 1:
            with ThreadPoolExecutor(max_workers=4) as ex:
                pages = list(ex.map(
                    lambda p: _get_with_retry("/tv/airing_today?page=%d&timezone=Asia/Shanghai" % p, key),
                    range(2, total_pages + 1)))
            for d in pages:
                shows += d.get("results") or []
    except Exception:
        return _daily_cache["data"] or {"drama": [], "anime": [], "variety": []}
    seen = set()
    uniq = []
    for r in shows:
        if r.get("id") in seen or not r.get("poster_path"):
            continue
        seen.add(r["id"])
        uniq.append(r)

    def _cat(r):
        g = r.get("genre_ids") or []
        if 16 in g:
            return "anime"
        if 10764 in g or 10767 in g or 10763 in g or 99 in g:
            return "variety"
        return "drama"

    def _rank(items):
        def _pop(r):
            return r.get("popularity") or 0
        cn = sorted([r for r in items if "CN" in (r.get("origin_country") or []) or r.get("original_language") == "zh"], key=_pop, reverse=True)
        jp = sorted([r for r in items if "JP" in (r.get("origin_country") or []) and r not in cn], key=_pop, reverse=True)
        rest = sorted([r for r in items if r not in cn and r not in jp], key=_pop, reverse=True)
        return (cn + jp + rest)[:12]

    grouped = {"drama": _rank([r for r in uniq if _cat(r) == "drama"]),
               "anime": _rank([r for r in uniq if _cat(r) == "anime"]),
               "variety": _rank([r for r in uniq if _cat(r) == "variety"])}
    all_shows = grouped["drama"] + grouped["anime"] + grouped["variety"]
    ids = [r["id"] for r in all_shows]
    with ThreadPoolExecutor(max_workers=6) as ex:
        infos = list(ex.map(lambda i: _tmdb_details(i, key), ids))
    info_by_id = {tid: info for tid, info in zip(ids, infos)}
    out = {"drama": [], "anime": [], "variety": []}
    for cat, items in grouped.items():
        for r in items:
            info = info_by_id.get(r.get("id")) or {}
            # 集数按中国日期选：优先取播出日期就是今天（北京时间）的那一集。
            # TMDB 的 next_episode_to_air 是按 UTC 算的，北京时间凌晨还停留在昨天。
            nxt = info.get("next") or {}
            last = info.get("last") or {}
            if nxt.get("air_date") == today:
                chosen = nxt
            elif last.get("air_date") == today:
                chosen = last
            elif nxt.get("episode") is not None:
                chosen = nxt
            else:
                chosen = last
            ep = ""
            if chosen.get("episode") is not None:
                ep = "S%02dE%02d" % (chosen.get("season") or 0, chosen["episode"])
            out[cat].append({
                "id": r.get("id"),
                "name": r.get("name") or r.get("original_name") or "",
                "orig": r.get("original_name") or "",
                "poster": TMDB_IMG + (r.get("poster_path") or ""),
                "ep": ep,
                "ep_name": chosen.get("ep_name") or "",
                "air_date": chosen.get("air_date") or "",
                "first_air": (r.get("first_air_date") or "")[:4],
                "origin": ",".join(r.get("origin_country") or []),
            })
    with _daily_lock:
        _daily_cache.update({"key": today, "ts": now, "data": out})
    return out

def load_sites():
    with _sites_lock:
        if os.path.exists(SITES_FILE):
            try:
                with open(SITES_FILE, "r", encoding="utf-8") as f:
                    sites = json.load(f)
                if isinstance(sites, list) and sites:
                    return sites
            except Exception:
                pass
        with open(SITES_FILE, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_SITES, f, ensure_ascii=False, indent=2)
        return list(DEFAULT_SITES)


def save_sites(sites):
    with _sites_lock:
        with open(SITES_FILE, "w", encoding="utf-8") as f:
            json.dump(sites, f, ensure_ascii=False, indent=2)


PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>聚合搜索</title>
<style>
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;background:#0f172a;color:#e2e8f0;min-height:100vh}
.wrap{max-width:760px;margin:0 auto;padding:28px 16px 60px}
h1{font-size:22px;margin:0 0 4px}
.sub{color:#94a3b8;font-size:13px;margin:0 0 18px}
.search{display:flex;gap:8px;position:relative}
.suggest{position:absolute;top:calc(100% + 6px);left:0;right:0;background:#1e293b;border:1px solid #334155;border-radius:12px;z-index:20;overflow:hidden;box-shadow:0 12px 30px rgba(0,0,0,.45);display:none}
.suggest.show{display:block}
.sug{display:flex;gap:10px;padding:9px 10px;cursor:pointer;align-items:center}
.sug:hover{background:#0f172a}
.sug img{width:40px;border-radius:6px;aspect-ratio:2/3;object-fit:cover;background:#0f172a}
.sug .t{font-size:14px;font-weight:600;color:#e2e8f0}
.sug .m{font-size:12px;color:#94a3b8;margin-top:3px}
.sug .tag{margin-left:auto;font-size:11px;color:#38bdf8;border:1px solid #334155;border-radius:999px;padding:2px 8px;white-space:nowrap}
.rec-strip{display:flex;gap:10px;overflow-x:auto;padding:2px 0 8px}
.rec-strip .poster{flex:0 0 84px}
.search input{flex:1;padding:12px 14px;font-size:16px;border-radius:10px;border:1px solid #334155;background:#1e293b;color:#e2e8f0;outline:none}
.search input:focus{border-color:#38bdf8}
.search button{padding:0 20px;font-size:15px;border:0;border-radius:10px;background:#0284c7;color:#fff;cursor:pointer}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 4px}
.chip{padding:5px 12px;border-radius:999px;border:1px solid #334155;background:#1e293b;color:#cbd5e1;font-size:13px;cursor:pointer}
.chip.on{background:#0284c7;border-color:#0284c7;color:#fff}
.hot{font-size:13px;color:#94a3b8;margin:10px 0 20px;line-height:2}
.hot b{color:#cbd5e1;font-weight:600}
.hot span{cursor:pointer;color:#7dd3fc;margin-right:12px}
.sec{font-size:15px;font-weight:700;margin:22px 0 10px}
.card{background:#1e293b;border:1px solid #334155;border-radius:12px;padding:12px 14px;margin-bottom:10px}
.card a{color:#7dd3fc;text-decoration:none;font-size:15px;font-weight:600}
.card .meta{color:#94a3b8;font-size:12px;margin-top:4px}
.card .desc{color:#cbd5e1;font-size:13px;margin-top:4px}
.err{color:#fca5a5;font-size:13px}
.err a{color:#7dd3fc}
.site{display:flex;align-items:center;gap:10px}
.site .info{flex:1;min-width:0}
.site .note{color:#94a3b8;font-size:12px;margin-top:3px}
.del{background:none;border:1px solid #475569;color:#94a3b8;border-radius:8px;padding:4px 10px;cursor:pointer;font-size:12px}
.add{display:flex;gap:8px;margin-top:10px}
.add input{flex:1;min-width:0;padding:9px 10px;font-size:14px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#e2e8f0;outline:none}
.add button{padding:0 14px;border:0;border-radius:8px;background:#0284c7;color:#fff;cursor:pointer;font-size:14px}
.foot{color:#64748b;font-size:12px;margin-top:30px;line-height:1.8}

.daily{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}
@media(max-width:560px){.daily{grid-template-columns:repeat(3,1fr)}}
.poster{cursor:pointer}
.poster img{width:100%;border-radius:10px;display:block;aspect-ratio:2/3;object-fit:cover;background:#0f172a}
.poster .t{font-size:12px;margin-top:5px;line-height:1.4;color:#e2e8f0}
.poster .e{font-size:11px;color:#38bdf8;margin-top:2px}

.sec.sub{font-size:14px;color:#94a3b8;margin:14px 0 8px}
.modal{position:fixed;inset:0;background:rgba(2,6,23,.8);display:flex;align-items:flex-start;justify-content:center;z-index:50;padding:20px 12px;overflow-y:auto}
.modal-box{position:relative;background:#1e293b;border:1px solid #334155;border-radius:14px;max-width:640px;width:100%;padding:16px;margin-top:20px}
.modal-close{position:absolute;top:10px;right:10px;background:#0f172a;border:1px solid #475569;color:#cbd5e1;border-radius:8px;width:30px;height:30px;cursor:pointer;font-size:14px}
.detail-head{display:flex;gap:12px;margin-bottom:8px}
.detail-head img{width:84px;border-radius:8px;aspect-ratio:2/3;object-fit:cover}
.detail-name{font-size:17px;font-weight:700;margin-top:4px}
.detail-meta{font-size:12px;color:#94a3b8;margin-top:6px;line-height:1.6}
</style>
</head>
<body>
<div class="wrap">
  <h1>聚合搜索</h1>
  <p class="sub">一个搜索框，搜易搜和文档 · 默认只搜移动云盘</p>
  <div class="search">
    <input id="kw" type="text" placeholder="搜点什么，比如：三体" autocomplete="off">
    <button onclick="doSearch()">搜索</button>
    <div id="suggest" class="suggest"></div>
  </div>
  <div class="chips" id="chips"></div>
  <div class="hot" id="hot"></div>
    <div class="sec">今日更新</div>
  <div id="daily-drama-wrap"><div class="sec sub">剧集</div><div class="daily" id="daily-drama"></div></div>
  <div id="daily-anime-wrap"><div class="sec sub">动漫</div><div class="daily" id="daily-anime"></div></div>
  <div id="daily-variety-wrap"><div class="sec sub">综艺</div><div class="daily" id="daily-variety"></div></div>
  <div id="detail-modal" class="modal" style="display:none" onclick="if(event.target===this)closeDetail()">
    <div class="modal-box">
      <button class="modal-close" onclick="closeDetail()">✕</button>
      <div class="detail-head">
        <img id="detail-poster" src="" alt="">
        <div>
          <div class="detail-name" id="detail-name"></div>
          <div class="detail-meta" id="detail-meta"></div>
        </div>
      </div>
      <div id="detail-results"></div>
    </div>
  </div>
  <div id="results"></div>
  <div class="sec">我的站点与文档</div>
  <div id="sites"></div>
  <div class="add">
    <input id="sname" placeholder="名字，如 Emby">
    <input id="surl" placeholder="地址，如 http://…">
    <button onclick="addSite()">添加</button>
  </div>
  <p class="foot">跑在 美国服务器 上 · 美国服务器 <br>易搜结果点开就是真实的网盘分享链接；也可以去 123资源网 站内再搜一次。文档结果来自金山表格快照，不是实时数据。</p>
</div>
<script>
var TYPES=[["","全部"],["0","夸克"],["1","阿里"],["2","百度"],["3","UC"],["4","迅雷"],["5","123"],["6","115"],["7","天翼"],["8","移动"],["9","磁力"],["10","光鸭"]];
var panType="8";
function renderChips(){
  document.getElementById("chips").innerHTML=TYPES.map(function(t){
    return '<span class="chip'+(t[0]===panType?" on":"")+'" onclick="setType(\''+t[0]+'\')">'+t[1]+'</span>';
  }).join("");
}
function setType(v){panType=v;renderChips();}
function esc(s){return String(s==null?"":s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");}
function saveRecent(kw){
  try{
    var r=JSON.parse(localStorage.getItem("recent")||"[]");
    r=[kw].concat(r.filter(function(x){return x!==kw;})).slice(0,8);
    localStorage.setItem("recent",JSON.stringify(r));
  }catch(e){}
}
var suggestCache = {kw:"", data:null};
function fetchSuggest(kw, cb){
  if(suggestCache.kw === kw && suggestCache.data){ cb(suggestCache.data); return; }
  fetch("/api/suggest?keyword="+encodeURIComponent(kw))
    .then(function(r){return r.json();})
    .then(function(d){ suggestCache={kw:kw, data:d}; cb(d); })
    .catch(function(){ cb({ok:false, results:[]}); });
}
var suggestTimer = null;
function onKwInput(){
  var kw = document.getElementById("kw").value.trim();
  var box = document.getElementById("suggest");
  clearTimeout(suggestTimer);
  if(kw.length < 2){ box.classList.remove("show"); box.innerHTML=""; return; }
  suggestTimer = setTimeout(function(){
    fetchSuggest(kw, function(d){
      if(document.getElementById("kw").value.trim() !== kw) return;
      if(!d.ok || !d.results || !d.results.length){ box.classList.remove("show"); box.innerHTML=""; return; }
      box.innerHTML = d.results.map(function(it){
        suggestById[it.id] = it;
        return '<div class="sug" onclick="openSuggestDetail('+it.id+')">'
          + '<img loading="lazy" src="'+esc(it.poster)+'" alt="">'
          + '<div><div class="t">'+esc(it.title)+'</div>'
          + '<div class="m">'+esc([it.year, it.region].filter(function(x){return x;}).join(" · "))+'</div></div>'
          + '<span class="tag">'+esc(it.type)+'</span></div>';
      }).join("");
      box.classList.add("show");
    });
  }, 350);
}
var suggestById = {};
function openSuggestDetail(id){
  var s = suggestById[id];
  if(!s) return;
  document.getElementById("suggest").classList.remove("show");
  document.getElementById("detail-poster").src = s.poster;
  document.getElementById("detail-name").textContent = s.title;
  document.getElementById("detail-meta").textContent = [s.type, s.year, s.region].filter(function(x){return x;}).join(" \u00b7 ");
  document.getElementById("detail-results").innerHTML = '<p class="err">正在搜移动链接…</p>';
  fetchPansouShares();
  document.getElementById("detail-modal").style.display = "flex";
  document.body.style.overflow = "hidden";
  fetch("/api/search?keyword="+encodeURIComponent(s.title)+"&panType=8")
    .then(function(r){return r.json();})
    .then(function(d){ renderDetailResults(d, s.title); })
    .catch(function(){ document.getElementById("detail-results").innerHTML = '<p class="err">搜失败了，稍后再试一次。</p>'; });
}
function pickSuggest(title){
  document.getElementById("suggest").classList.remove("show");
  doSearch(title);
}
function doSearch(kw){
  kw=kw||document.getElementById("kw").value.trim();
  if(!kw)return;
  document.getElementById("suggest").classList.remove("show");
  document.getElementById("kw").value=kw;
  saveRecent(kw);
  var box=document.getElementById("results");
  box.innerHTML='<div class="sec">正在搜“'+esc(kw)+'”…</div>';
  fetch("/api/search?keyword="+encodeURIComponent(kw)+"&panType="+panType)
    .then(function(r){return r.json();})
    .then(function(d){renderResults(d,kw);})
    .catch(function(){box.innerHTML='<p class="err">搜失败了，稍后再试一次。</p>';});
}
function pansouHtml(d, kw) {
  var h = '<div class="sec">盘搜 · 移动云盘</div>';
  if (!d || !d.ok) {
  h += '<p class="err">盘搜搜索失败：' + esc(d && d.error ? d.error : '暂不可用') + ' <button onclick="retryPansouSearch()">重试</button> <a target="_blank" href="http://188.239.22.191:54312/search?q=' + encodeURIComponent(kw) + '">去盘搜搜</a></p>';
    return h;
  }
  if (!d.results || !d.results.length) {
  h += '<p class="err">盘搜里没搜到相关结果（盘搜接口明确返回 0 条，库里暂无该片的移动云盘收录）。 <a target="_blank" href="http://188.239.22.191:54312/search?q=' + encodeURIComponent(kw) + '">去盘搜搜</a></p>';
    return h;
  }
  d.results.forEach(function(it) {
    h += '<div class="card"><a target="_blank" href="' + esc(it.url) + '">' + esc(it.title) + '</a>'
      + '<div class="meta">' + esc(it.type || "") + (it.type && it.times ? " · " : "") + esc(it.times || "") + '</div>'
      + (it.desc ? '<div class="desc">' + esc(it.desc) + '</div>' : "")
      + (it.package_id ? '<div class="desc" data-pansou-share="' + it.package_id + '">移动云盘链接生成中（盘搜后台打包，约 1~2 分钟）…</div>' : "")
      + '</div>';
  });
  return h;
}
function inmeHtml(d, kw) {
 var h = '<div class="sec">INME</div>';
  if (!d || !d.ok) {
    h += '<p class="err">' + esc(d && d.error ? d.error : "暂不可用") + ' <a target="_blank" href="https://inme.anivixe.com/search/?q=' + encodeURIComponent(kw) + '">去 INME 搜 &gt;</a></p>';
    return h;
  }
  if (!d.results || !d.results.length) {
    h += '<p class="err">INME 片库里没搜到相关结果（INME 主要收动漫）。</p>';
    return h;
  }
  d.results.forEach(function(it) {
    h += '<div class="card"><a target="_blank" href="' + esc(it.url) + '">' + esc(it.title) + '</a>'
      + '<div class="meta">' + esc(it.type || "") + (it.type && it.times ? " · " : "") + esc(it.times || "") + '</div>'
      + (it.desc ? '<div class="desc">' + esc(it.desc) + '</div>' : "");
  var mobileLinks = (it.links || []).filter(function(l) { return l.pan === "移动"; });
  if (mobileLinks.length) {
   h += '<div class="chips" style="margin-top:6px">';
   mobileLinks.forEach(function(l) { h += '<a class="chip" target="_blank" href="' + esc(l.url) + '">' + esc(l.pan) + '</a>'; });
   h += '</div>';
  } else {
   h += '<div class="desc">该片在 INME 里暂无移动云盘链接。</div>';
  }
    h += '</div>';
  });
  return h;
}
function retryPansouSearch() {
 var modal = document.getElementById("detail-modal");
 if (modal && modal.style.display === "flex") { openSuggestDetail(document.getElementById("detail-name").textContent); } else { doSearch(document.getElementById("kw").value.trim()); }
}
function retryPansouShare(btn) {
 var el = btn.closest('[data-pansou-share]');
 if (!el) return;
 el.removeAttribute('data-pansou-done');
 el.textContent = '移动云盘链接生成中（盘搜后台打包，约 1~2 分钟）...';
 fetchPansouShares();
}
function fetchPansouShares() {
  document.querySelectorAll("[data-pansou-share]").forEach(function(el) {
    if (el.getAttribute("data-pansou-done")) return;
    el.setAttribute("data-pansou-done", "1");
    var pid = el.getAttribute("data-pansou-share");
    fetch("/api/pansou/share?package_id=" + encodeURIComponent(pid))
      .then(function(r) { return r.json(); })
      .then(function(sd) {
        if (sd && sd.ok && sd.url) {
          el.innerHTML = '移动云盘：<a target="_blank" href="' + esc(sd.url) + '">' + esc(sd.url) + '</a>' + (sd.passcode ? '（提取码 ' + esc(sd.passcode) + '）' : '');
        } else if (sd && sd.status === "generating") {
          el.textContent = "移动云盘链接还在生成中，稍后刷新页面再看（或去盘搜站内获取）。";
        } else {
   el.innerHTML = '移动云盘链接这次没生成出来（' + esc(sd && sd.error ? sd.error : '盘搜交付失败') + '），<button onclick="retryPansouShare(this)">重试</button> 可去盘搜站内重试。';
        }
      })
   .catch(function() { el.innerHTML = '移动云盘链接获取失败，<button onclick="retryPansouShare(this)">重试</button> 可去盘搜站内重试。'; });
  });
}
function groupHtml(title,d,kw,fallbackUrl){
  var h='<div class="sec">'+title+'</div>';
  if(!d.ok){
    h+='<p class="err">'+esc(d.error||"暂不可用")+' <a target="_blank" href="'+fallbackUrl+'">去站内搜 &gt;</a></p>';
    return h;
  }
  if(!d.results||!d.results.length){
    h+='<p class="err">没搜到相关结果，换个关键词试试。</p>';
    return h;
  }
  d.results.forEach(function(it){
    h+='<div class="card"><a target="_blank" href="'+esc(it.url)+'">'+esc(it.title)+'</a>'
      +'<div class="meta">'+esc(it.type||"")+(it.type&&it.times?" · ":"")+esc(it.times||"")+'</div>'
      +(it.desc?'<div class="desc">'+esc(it.desc)+'</div>':"")+'</div>';
  });
  return h;
}
function renderResults(d,kw){
  var h="";
  h+='<div id="rec-strip-wrap"></div>';
  h+=groupHtml("易搜 · 移动云盘",d.yisou,kw,"http://39.96.215.72:62666/s/"+encodeURIComponent(kw)+"/1");
  h+=groupHtml("文档 · 金山表格",d.docs,kw,"https://www.kdocs.cn/l/cpgviKFaTZF3?R=L1MvNA==");
  h+=groupHtml("123资源网",d.pan123,kw,"https://123panfx.com/?search.htm");
  h+=groupHtml("影盘社 · 夸克",d.yingpanshe,kw,"https://www.yingpanshe.com/search?q="+encodeURIComponent(kw));
  h += pansouHtml(d.pansou, kw);
  h += inmeHtml(d.inme, kw);
  h+='<div id="pinglian-wrap"><div class="sec">平连 · 123云盘</div><p class="err">正在从平连取 123 资源…</p></div>';
  h+='<p class="foot" style="margin-top:16px">更多来源：<a target="_blank" href="https://pinglian.lol/search?q='+encodeURIComponent(kw)+'">去平连搜“'+esc(kw)+'”</a>（123云盘为主，需登录平连）</p>';
  document.getElementById("results").innerHTML=h;
  fetchPansouShares();
  fetch("/api/pinglian?keyword="+encodeURIComponent(kw))
    .then(function(r){return r.json();})
    .then(function(pd){
      var w = document.getElementById("pinglian-wrap");
      if(!w) return;
      if(document.getElementById("kw").value.trim() !== kw) return;
      w.innerHTML = groupHtml("平连 · 123云盘", pd, kw, "https://pinglian.lol/search?q="+encodeURIComponent(kw));
    })
    .catch(function(){
      var w = document.getElementById("pinglian-wrap");
      if(w) w.innerHTML = '<div class="sec">平连 · 123云盘</div><p class="err">平连取失败了，稍后再试一次。 <a target="_blank" href="https://pinglian.lol/search?q='+encodeURIComponent(kw)+'">去平连搜 &gt;</a></p>';
    });
  fetchSuggest(kw, function(sd){
    var w = document.getElementById("rec-strip-wrap");
    if(!w) return;
    if(!sd.ok || !sd.results || !sd.results.length){ w.innerHTML=""; return; }
    w.innerHTML = '<div class="sec">相似推荐</div><div class="rec-strip">'
      + sd.results.map(function(it){
          suggestById[it.id] = it;
          return '<div class="poster" onclick="openSuggestDetail('+it.id+')">'
            + '<img loading="lazy" src="'+esc(it.poster)+'" alt="'+esc(it.title)+'">'
            + '<div class="t">'+esc(it.title)+'</div>'
            + '<div class="e">'+esc([it.year, it.region].filter(function(x){return x;}).join(" · "))+'</div></div>';
        }).join("") + '</div>';
  });
}


var dailyById = {};
function dailyCard(s){
  var ep = s.ep ? ('<div class="e">'+esc(s.ep)+(s.ep_name?" · "+esc(s.ep_name):"")+'</div>') : "";
  return '<div class="poster" onclick="openDetail('+s.id+')">'
    + '<img loading="lazy" src="'+esc(s.poster)+'" alt="'+esc(s.name)+'">'
    + '<div class="t">'+esc(s.name)+'</div>'+ep+'</div>';
}
function renderDailyGroup(list, boxId, wrapId){
  var box = document.getElementById(boxId);
  var wrap = document.getElementById(wrapId);
  if(!list || !list.length){ wrap.style.display = "none"; return; }
  wrap.style.display = "";
  box.innerHTML = list.map(function(s){ dailyById[s.id] = s; return dailyCard(s); }).join("");
}
function loadDaily(){
  fetch("/api/daily").then(function(r){return r.json();}).then(function(d){
    if(!d || (!d.drama && !d.anime && !d.variety)){
      document.getElementById("daily-drama-wrap").style.display = "none";
      document.getElementById("daily-anime-wrap").style.display = "none";
      document.getElementById("daily-variety-wrap").style.display = "none";
      return;
    }
    renderDailyGroup(d.drama, "daily-drama", "daily-drama-wrap");
    renderDailyGroup(d.anime, "daily-anime", "daily-anime-wrap");
    renderDailyGroup(d.variety, "daily-variety", "daily-variety-wrap");
  }).catch(function(){
    document.getElementById("daily-drama-wrap").style.display = "none";
    document.getElementById("daily-anime-wrap").style.display = "none";
    document.getElementById("daily-variety-wrap").style.display = "none";
  });
}
function openDetail(id){
  var s = dailyById[id];
  if(!s) return;
  document.getElementById("detail-poster").src = s.poster;
  document.getElementById("detail-name").textContent = s.name;
  document.getElementById("detail-meta").textContent = [s.ep, s.ep_name, s.first_air, s.origin].filter(function(x){return x;}).join(" · ");
  document.getElementById("detail-results").innerHTML = '<p class="err">正在搜移动链接…</p>';
  document.getElementById("detail-modal").style.display = "flex";
  document.body.style.overflow = "hidden";
  fetch("/api/search?keyword="+encodeURIComponent(s.name)+"&panType=8")
    .then(function(r){return r.json();})
    .then(function(d){ renderDetailResults(d, s.name); })
    .catch(function(){ document.getElementById("detail-results").innerHTML = '<p class="err">搜失败了，稍后再试一次。</p>'; });
}
function closeDetail(){
  document.getElementById("detail-modal").style.display = "none";
  document.body.style.overflow = "";
}
function renderDetailResults(d, kw){
  var names = {"yisou": "易搜 · 移动云盘", "pan123": "123资源网", "docs": "文档", "yingpanshe": "影盘社 · 夸克"};
  var links = {"yisou": "http://39.96.215.72:62666/s/"+encodeURIComponent(kw)+"/1",
               "pan123": "https://www.123panfx.com/",
               "docs": "https://www.kdocs.cn/l/cpgviKFaTZF3?R=L1MvNA==",
               "yingpanshe": "https://www.yingpanshe.com/search?q="+encodeURIComponent(kw)};
  var order = ["yisou", "pan123", "yingpanshe", "docs"];
  var h = "";
  order.forEach(function(k){
    var g = d[k];
    if(!g) return;
    h += '<div class="sec">'+names[k]+'</div>';
    if(!g.ok){
      h += '<p class="err">'+esc(g.error||"暂不可用")+' <a target="_blank" href="'+links[k]+'">去站内搜 &gt;</a></p>';
      return;
    }
    if(!g.results || !g.results.length){
      h += '<p class="err">没搜到相关结果。</p>';
      return;
    }
    g.results.forEach(function(it){
      h += '<div class="card"><a target="_blank" href="'+esc(it.url)+'">'+esc(it.title)+'</a>'
        + '<div class="meta">'+esc(it.type||"")+(it.type&&it.times?" · ":"")+esc(it.times||"")+'</div>'
        + (it.desc?'<div class="desc">'+esc(it.desc)+'</div>':"") + '</div>';
    });
  });
  if (d.pansou) h += pansouHtml(d.pansou, kw);
  if (d.inme) h += inmeHtml(d.inme, kw);
  h += '<div id="detail-pinglian-wrap"><div class="sec">平连 · 123云盘</div><p class="err">正在从平连取 123 资源…</p></div>';
  document.getElementById("detail-results").innerHTML = h || '<p class="err">没搜到相关结果。</p>';
  fetchPansouShares();
  fetch("/api/pinglian?keyword="+encodeURIComponent(kw))
    .then(function(r){return r.json();})
    .then(function(pd){
      var w = document.getElementById("detail-pinglian-wrap");
      if(!w) return;
      if(document.getElementById("detail-name").textContent !== kw) return;
      w.innerHTML = groupHtml("平连 · 123云盘", pd, kw, "https://pinglian.lol/search?q="+encodeURIComponent(kw));
    })
    .catch(function(){
      var w = document.getElementById("detail-pinglian-wrap");
      if(!w) return;
      if(document.getElementById("detail-name").textContent !== kw) return;
      w.innerHTML = '<div class="sec">平连 · 123云盘</div><p class="err">平连取失败了，稍后再试一次。 <a target="_blank" href="https://pinglian.lol/search?q='+encodeURIComponent(kw)+'">去平连搜 &gt;</a></p>';
    });
}

function loadHot(){
  fetch("/api/hot").then(function(r){return r.json();}).then(function(d){
    if(!d||!d.length)return;
    document.getElementById("hot").innerHTML="<b>大家在搜：</b>"+d.map(function(k){
      return '<span onclick="doSearch(\''+k.replace(/'/g,"\\'")+'\')">'+esc(k)+'</span>';
    }).join("");
  }).catch(function(){});
}
function loadSites(){
  fetch("/api/sites").then(function(r){return r.json();}).then(function(list){
    document.getElementById("sites").innerHTML=list.map(function(s){
      return '<div class="card site"><div class="info"><a target="_blank" href="'+esc(s.url)+'">'+esc(s.name)+'</a>'
        +(s.note?'<div class="note">'+esc(s.note)+'</div>':"")
        +'</div><button class="del" onclick="delSite(\''+s.name.replace(/'/g,"\\'")+'\')">删除</button></div>';
    }).join("");
  });
}
function addSite(){
  var name=document.getElementById("sname").value.trim();
  var url=document.getElementById("surl").value.trim();
  if(!name||!url){alert("名字和地址都要填");return;}
  if(!/^https?:\/\//.test(url))url="http://"+url;
  fetch("/api/sites",{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({name:name,url:url})})
    .then(function(){document.getElementById("sname").value="";document.getElementById("surl").value="";loadSites();});
}
function delSite(name){
  if(!confirm("删掉「"+name+"」？"))return;
  fetch("/api/sites?name="+encodeURIComponent(name),{method:"DELETE"}).then(loadSites);
}
document.getElementById("kw").addEventListener("keydown",function(e){if(e.key==="Enter")doSearch();});
document.getElementById("kw").addEventListener("input",onKwInput);
document.addEventListener("click",function(e){var t=e.target;if(!t.closest||!t.closest(".search"))document.getElementById("suggest").classList.remove("show");});
renderChips();loadHot();loadSites();loadDaily();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send_json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_html(self):
        data = PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/":
            self._send_html()
        elif parsed.path == "/api/search":
            kw = (qs.get("keyword") or [""])[0].strip()
            pan = "8"  # force mobile only
            if not kw:
                self._send_json({"error": "keyword required"}, 400)
                return
            _fns = {"yisou": lambda: search_yisou(kw, pan), "docs": lambda: search_docs(kw), "pan123": lambda: search_pan123(kw), "yingpanshe": lambda: search_yingpanshe(kw), "pansou": lambda: search_pansou(kw), "inme": lambda: search_inme(kw)}
            _out = {}
            with ThreadPoolExecutor(max_workers=6) as _ex:
                _fut = {_ex.submit(_fns[_k]): _k for _k in _fns}
                for _f in _fut:
                    _k = _fut[_f]
                    try:
                        _out[_k] = _f.result()
                    except Exception as _e:
                        _out[_k] = {"ok": False, "error": str(_e), "results": []}
            self._send_json({"yisou": _out.get("yisou"), "docs": _out.get("docs"), "pan123": _out.get("pan123"), "yingpanshe": _out.get("yingpanshe"), "pansou": _out.get("pansou"), "inme": _out.get("inme")})
        elif parsed.path == "/api/pansou":
            kw = (qs.get("keyword") or [""])[0].strip()
            if not kw:
                self._send_json({"ok": False, "error": "缺少 keyword", "results": []})
            else:
                self._send_json(search_pansou(kw))
        elif parsed.path == "/api/pansou/share":
            _pid = (qs.get("package_id") or [""])[0].strip()
            if not _pid:
                self._send_json({"ok": False, "error": "缺少 package_id"})
            else:
                self._send_json(_pansou_share(_pid))
        elif parsed.path == "/api/inme":
            kw = (qs.get("keyword") or [""])[0].strip()
            if not kw:
                self._send_json({"ok": False, "error": "缺少 keyword", "results": []})
            else:
                self._send_json(search_inme(kw))
        elif parsed.path == "/api/suggest":
            kw = (qs.get("keyword") or [""])[0].strip()
            if not kw:
                self._send_json({"error": "keyword required"}, 400)
                return
            self._send_json(search_tmdb(kw))
        elif parsed.path == "/api/pinglian":
            kw = (qs.get("keyword") or [""])[0].strip()
            if not kw:
                self._send_json({"error": "keyword required"}, 400)
                return
            self._send_json(search_pinglian(kw))
        elif parsed.path == "/api/daily":
            self._send_json(fetch_daily())
        elif parsed.path == "/api/hot":
            self._send_json(hot_keywords())
        elif parsed.path == "/api/sites":
            self._send_json(load_sites())
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/sites":
            try:
                n = int(self.headers.get("Content-Length") or 0)
                site = json.loads(self.rfile.read(n).decode("utf-8"))
            except Exception:
                self._send_json({"error": "bad json"}, 400)
                return
            name = (site.get("name") or "").strip()
            url = (site.get("url") or "").strip()
            if not name or not url:
                self._send_json({"error": "name and url required"}, 400)
                return
            sites = load_sites()
            if not any(s.get("name") == name for s in sites):
                sites.append({"name": name, "url": url,
                              "note": (site.get("note") or "").strip()})
                save_sites(sites)
            self._send_json({"ok": True, "sites": sites})
        else:
            self.send_response(404)
            self.end_headers()

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/api/sites":
            name = (qs.get("name") or [""])[0]
            sites = [s for s in load_sites() if s.get("name") != name]
            save_sites(sites)
            self._send_json({"ok": True, "sites": sites})
        else:
            self.send_response(404)
            self.end_headers()


if __name__ == "__main__":
    load_sites()
    if not _inme_load_cached() or (time.time() - _inme_index["built_at"] > INME_INDEX_TTL):
        threading.Thread(target=_inme_build_index, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
