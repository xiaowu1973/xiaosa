# -*- coding: utf-8 -*-
# 午夜影视 蜘蛛（源自 Hamo 插件 com.butterfly.wuyeyingshi 的解析逻辑移植）
import json
import re
import urllib.request
import urllib.error
import urllib.parse

from base.spider import Spider as BaseSpider


class Spider(BaseSpider):
    DEFAULT_HOST = "https://xn--5us888dtla.wuye.mom"
    UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8"
    PAGE_SIZE = 24
    SITE_NAME = "午夜影视"
    CATS = [
        ("4", "新电影", [("78", "动漫电影"), ("38", "动作片"), ("39", "爱情片"), ("40", "喜剧片"), ("41", "科幻片"), ("42", "恐怖片"), ("43", "剧情片"), ("44", "战争片"), ("45", "惊悚片"), ("46", "纪录片")]),
        ("5", "电视剧", [("47", "国产剧"), ("48", "香港剧"), ("49", "韩剧"), ("50", "欧美剧"), ("51", "日本剧"), ("52", "泰国剧"), ("53", "台湾剧"), ("54", "海外剧")]),
        ("9", "热短剧", [("64", "重生民国"), ("65", "穿越现代"), ("66", "反转爽剧"), ("67", "言情总裁"), ("68", "现代都市"), ("69", "古装仙侠"), ("70", "悬疑烧脑")]),
        ("7", "火动漫", [("60", "国产动漫"), ("61", "日本动漫"), ("62", "欧美动漫"), ("63", "海外动漫")]),
        ("6", "综艺片", [("55", "大陆综艺"), ("56", "日韩综艺"), ("57", "港台综艺"), ("58", "欧美综艺"), ("59", "演唱会")]),
        ("1", "国产区", [("11", "强奸迷奸"), ("12", "网曝黑料"), ("13", "国产厂牌"), ("14", "丝袜制服"), ("15", "主播网红"), ("16", "AI换脸"), ("17", "家庭乱伦"), ("18", "SM调教"), ("19", "群交多P")]),
        ("2", "日韩区", [("20", "学生萝莉"), ("21", "自拍偷拍"), ("22", "口交自慰"), ("23", "国产三级"), ("24", "素人特摄"), ("25", "无码高清"), ("26", "经典有码"), ("27", "中文字幕"), ("28", "日韩三级")]),
        ("3", "精品区", [("29", "日韩精选"), ("30", "国产精选"), ("31", "欧美精选"), ("32", "VR专区"), ("33", "厂牌经典"), ("34", "重口调教"), ("35", "人兽动物"), ("36", "激情H漫"), ("37", "异族风情")]),
        ("8", "伦理片", []),
        ("10", "体育赛事", [("71", "篮球"), ("72", "足球"), ("73", "网球"), ("74", "斯诺克"), ("75", "LPL")]),
    ]
    LI_RE = re.compile(r'<li[^>]*class=["\'][^"\']*stui-vodlist__item[^"\']*["\'][^>]*>([\s\S]*?)</li>', re.I)
    A_RE = re.compile(r'<a[^>]*class=["\'][^"\']*stui-vodlist__thumb[^"\']*["\'][\s\S]*?</a>', re.I)

    def getName(self):
        return "午夜影视"

    def init(self, extend=""):
        self.host = self.DEFAULT_HOST
        if isinstance(extend, str) and extend.strip().startswith("http"):
            self.host = extend.strip().rstrip("/")

    # ---------- transport ----------
    def _fetch_once(self, url):
        headers = {
            "User-Agent": self.UA,
            "Accept": self.ACCEPT,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": self.host + "/",
        }
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception:
            return None

    def _fetch(self, url):
        full = url if str(url).startswith("http") else self.host + "/" + str(url).lstrip("/")
        text = self._fetch_once(full)
        if text is None and full.startswith("https://"):
            text = self._fetch_once("http://" + full[8:])
        return text if text is not None else ""

    # ---------- helpers ----------
    def _strip(self, s):
        if not s:
            return ""
        return re.sub(r"<[^>]+>", "", str(s)).strip()

    def _format_poster(self, raw):
        if not raw:
            return ""
        clean = str(raw).strip().replace("&amp;", "&")
        if clean.startswith("//"):
            return "https:" + clean
        if clean.startswith("/"):
            return self.host + clean
        if not clean.startswith("http"):
            return self.host + "/" + clean
        return clean

    def _parse_cards(self, html_text):
        text = str(html_text or "")
        blocks = self.LI_RE.findall(text)
        if not blocks:
            blocks = self.A_RE.findall(text)
        items = []
        seen = set()
        for block in blocks:
            idm = re.search(r'href=["\'][^"\']*?/voddetail/(\d+)\.html["\']', block, re.I)
            if not idm:
                continue
            vod_id = idm.group(1)
            if vod_id in seen:
                continue
            nm = re.search(r'title=["\']([^"\']+)["\']', block, re.I)
            title = nm.group(1).strip() if nm else ""
            pm = re.search(r'data-original=["\']([^"\']+)["\']', block, re.I) or re.search(r'src=["\']([^"\']+)["\']', block, re.I)
            poster = self._format_poster(pm.group(1).strip()) if pm else ""
            rm = re.search(r'<span[^>]*class=["\'][^"\']*pic-text[^"\']*["\'][^>]*>([\s\S]*?)</span>', block, re.I)
            raw_remarks = self._strip(rm.group(1)) if rm else ""
            status = ("蝴蝶影视 | " + raw_remarks) if raw_remarks else "蝴蝶影视"
            seen.add(vod_id)
            items.append({
                "vod_id": vod_id,
                "vod_name": title if title else vod_id,
                "vod_pic": poster,
                "vod_remarks": status,
            })
        return items

    # ---------- entries ----------
    def homeContent(self, filter=False):
        classes = [{"type_id": cid, "type_name": name} for cid, name, _subs in self.CATS]
        result = {"class": classes}
        if filter:
            filters = {}
            for cid, _name, subs in self.CATS:
                opts = [{"n": "全部", "v": ""}] + [{"n": n, "v": v} for v, n in subs]
                filters[cid] = [{"key": "sub", "name": "子分类", "init": "", "value": opts}]
            result["filters"] = filters
        return result

    def homeVideoContent(self):
        html_text = self._fetch(self.host + "/vodshow/4-----------.html")
        return {"list": self._parse_cards(html_text) if html_text else []}

    def categoryContent(self, tid, pg, filter, extend):
        try:
            page = int(pg)
        except Exception:
            page = 1
        if page < 1:
            page = 1
        ext = extend if isinstance(extend, dict) else {}
        sub = str(ext.get("sub") or "").strip()
        actual_tid = sub if sub else str(tid)
        if page <= 1:
            url = self.host + "/vodshow/" + actual_tid + "-----------.html"
        else:
            url = self.host + "/vodshow/" + actual_tid + "--------" + str(page) + "---.html"
        html_text = self._fetch(url)
        items = self._parse_cards(html_text) if html_text else []
        return {"list": items, "page": page, "pagecount": page + 1 if items else page, "limit": self.PAGE_SIZE, "total": len(items)}

    def searchContent(self, key, quick, pg="1"):
        try:
            page = int(pg)
        except Exception:
            page = 1
        if page < 1:
            page = 1
        empty = {"list": [], "page": page, "pagecount": page, "limit": self.PAGE_SIZE, "total": 0}
        keyword = str(key or "").strip()
        if not keyword:
            return empty
        enc = urllib.parse.quote(keyword, safe="!~*'()")
        if page <= 1:
            url = self.host + "/vodsearch/-------------.html?wd=" + enc
        else:
            url = self.host + "/vodsearch/" + enc + "----------" + str(page) + "---.html?wd=" + enc
        html_text = self._fetch(url)
        items = self._parse_cards(html_text) if html_text else []
        return {"list": items, "page": page, "pagecount": page + 1 if items else page, "limit": self.PAGE_SIZE, "total": len(items)}

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        item_id = str(ids[0] or "").strip()
        if not item_id:
            return {"list": []}
        detail_url = self.host + "/voddetail/" + item_id + ".html"
        html_text = self._fetch(detail_url)
        if not html_text:
            return {"list": [], "msg": "详情页加载失败，请稍后重试"}
        text = html_text
        vod_name = ""
        nm = re.search(r'<h1[^>]*class=["\'][^"\']*title[^"\']*["\'][^>]*>([\s\S]*?)</h1>', text, re.I)
        if not nm:
            nm = re.search(r"<title>(.*?)</title>", text, re.I)
        if nm:
            raw_name = self._strip(nm.group(1))
            vod_name = raw_name.split("-")[0].replace("剧情介绍", "").strip()
        if not vod_name:
            vod_name = item_id
        vod_pic = ""
        pm = re.search(r'<div[^>]*class=["\'][^"\']*stui-content__thumb[^"\']*["\'][\s\S]*?<img[^>]*data-original=["\']([^"\']+)["\']', text, re.I) or re.search(r'<div[^>]*class=["\'][^"\']*stui-content__thumb[^"\']*["\'][\s\S]*?<img[^>]*src=["\']([^"\']+)["\']', text, re.I)
        if pm:
            vod_pic = self._format_poster(pm.group(1))
        real_desc = ""
        desc_patterns = [
            r'<span[^>]*class=["\'][^"\']*(?:detail-content|desc|data)[^"\']*["\'][^>]*>([\s\S]*?)</span>',
            r'<div[^>]*class=["\'][^"\']*stui-content__desc[^"\']*["\'][^>]*>([\s\S]*?)</div>',
            r'<p[^>]*class=["\'][^"\']*desc[^"\']*["\'][^>]*>([\s\S]*?)</p>',
        ]
        for pat in desc_patterns:
            dm = re.search(pat, text, re.I)
            if dm:
                candidate = self._strip(dm.group(1))
                if len(candidate) > len(real_desc):
                    real_desc = candidate
        playlist_blocks = re.findall(r'<ul[^>]*class=["\'][^"\']*(?:stui-content__playlist|playlist)[^"\']*["\'][^>]*>([\s\S]*?)</ul>', text, re.I)
        if not playlist_blocks:
            playlist_blocks = re.findall(r'<ul[^>]*class=["\'][^"\']*clearfix[^"\']*["\'][^>]*>([\s\S]*?)</ul>', text, re.I)
        froms = []
        play_urls = []
        for p, block in enumerate(playlist_blocks):
            episodes = []
            ep_index = 1
            for em in re.finditer(r'<a[^>]*href=["\']([^"\']*?/vodplay/([^"\']+)\.html)["\'][^>]*>([\s\S]*?)</a>', block, re.I):
                play_route = em.group(2)
                ep_name = self._strip(em.group(3)) or ("第 " + str(ep_index) + " 集")
                clean = ep_name.replace("$", "").replace("#", "").strip() or ("第 " + str(ep_index) + " 集")
                episodes.append(clean + "$" + play_route)
                ep_index += 1
            if episodes:
                froms.append("🦋 蝴蝶专线 " + str(p + 1))
                play_urls.append("#".join(episodes))
        lines = [
            "🦋 午夜影视官方交流群：@tvshare23",
            "导演：🦋 蝴蝶影视",
            "当前主站：" + self.host,
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            "━━━━━━━",
        ]
        if real_desc:
            lines.append(real_desc)
        else:
            lines.append("标题：" + vod_name)
            lines.append("片源：午夜影视")
            lines.append("编号：" + item_id)
        vod = {
            "vod_id": item_id,
            "vod_name": vod_name,
            "vod_pic": vod_pic,
            "vod_bg": vod_pic,
            "vod_background": vod_pic,
            "vod_banner": vod_pic,
            "vod_remarks": "蝴蝶影视",
            "vod_year": "",
            "vod_class": "",
            "vod_actor": "🦋 TG群: @tvshare23",
            "vod_director": "🦋 蝴蝶影视",
            "vod_content": "\n".join(lines),
            "vod_play_from": "$$$".join(froms),
            "vod_play_url": "$$$".join(play_urls),
        }
        return {"list": [vod]}

    def playerContent(self, flag, id, vipFlags):
        play_route = ""
        try:
            data = json.loads(id)
            if isinstance(data, dict):
                play_route = str(data.get("playRoute") or "").strip()
        except Exception:
            pass
        if not play_route:
            play_route = str(id or "").strip()
        play_url = self.host + "/vodplay/" + play_route + ".html"
        headers = {"User-Agent": self.UA, "Referer": self.host + "/"}
        final_url = ""
        html_text = self._fetch(play_url)
        if html_text:
            pm = re.search(r"player_aaaa\s*=\s*(\{[\s\S]*?\})\s*</script>", html_text, re.I)
            if pm:
                try:
                    pobj = json.loads(pm.group(1))
                    if pobj and pobj.get("url"):
                        raw_stream = str(pobj["url"]).strip()
                        if raw_stream.startswith("http"):
                            final_url = raw_stream
                        else:
                            final_url = urllib.parse.unquote(raw_stream)
                except Exception:
                    pass
            if not final_url:
                sm = re.search(r"['\"](https?://[^'\"\s]+\.(?:m3u8|mp4)[^'\"\s]*)['\"]", html_text, re.I)
                if sm:
                    final_url = sm.group(1)
        if final_url and final_url.startswith("http"):
            return {"parse": 0, "playUrl": "", "url": final_url, "header": headers}
        return {"parse": 1, "playUrl": "", "url": play_url, "header": headers}

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

# --- System Signature ---
#‍​​‌‌​‌​‌​​‌‌​‌‌​​​‌‌​​‌​​​‌‌​​‌‌​​‌‌​‌‌​​​‌‌​‌​‌​​‌‌‌​​‌​​‌‌​​​‌​​‌‌​​‌​​​‌‌​​‌​‍
