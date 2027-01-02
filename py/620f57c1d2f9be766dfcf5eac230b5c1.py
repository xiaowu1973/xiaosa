from base.spider import Spider
from urllib.parse import quote,urlencode,parse_qs,urlparse,urljoin
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad
from Crypto.Util.number import bytes_to_long,long_to_bytes
import re,json,time,base64,hashlib,os,random,tempfile,queue,threading
import urllib.request
import urllib.error
import html
import http.server
#! ─────────────────────────────────────────────────────────────────────────────
#! 弹幕站备忘（2027-01 改版：四站 -> 六站，自动选站 + 新旧剧不串版）
#!
#! ① 上游本体：这四个站跑的都是 **LogVar 弹幕API v2024.11.0**（maoxiaoc/LogVar），
#!    同生态还有 **huangxd-/danmu_api**（dandanplay 兼容，可 vercel/netlify/edgeone/hf 一键部署）。
#!    站表在 danmu_sites，加一行就是加一个站。两种协议：
#!      fm  = LogVar/fongmi：GET {base}/api/v2/fongmi/danmaku?name=&episode=  直接给候选集
#!      ddp = dandanplay 规范：GET {base}/api/v2/search/episodes?anime=&episode=
#!           取 animes[].episodes[].episodeId，再 GET {base}/api/v2/comment/<id>?format=xml
#!           （弹幕返回 JSON 或 XML 都吃）。新站的集名/来源格式：片名（来源：bilibili）第1话 集名
#!
#! ② 选站策略（_dm_rows）：**并行竞速**，所有站同时搜+拉，谁先返回可用弹幕就用谁；
#!    首个命中不足 60 条再等 3 秒看有没有更厚的；同时到的按条数多者优先，
#!    同一部剧同一集的结果合并去重。坏站不拖慢起播（不等它）。
#!    健康度落盘 huarui_auth_dm.json：成功/失败计数 + 冷却（连续失败指数退避 10m→20m→…封顶 6h），
#!    冷却站排最后但**绝不删站**（容错/轮替必须留着）。
#!    空结果只缓存 1~3 分钟：站方上游偶尔抖一下返回空，缓存久了等于半小时没弹幕。
#!
#! ③ 新剧旧剧（新剧会配上旧剧弹幕）：候选名里全是线索，_dm_meta 先拆字段再打分：
#!    季(第N季/S2)、年(2023/2025)、篇章(刀匠村篇)、集数(第N集/第N话/EP)、版本(普通话版/重制版)、
#!    类型(动漫/电视剧)、片源(from tencent / 【qq】 / 来源：bilibili)、集名(第N集后面那段)。
#!    权重：集名完全对上 +150（各季集名不同，最硬的证据）、片源对上 +110、集数对上 +100、
#!    同名 +100、季对上 +80、年对上 +60；季对不上 -150、集数对不上 -130、篇章对不上 -110、
#!    年对不上 -90、版本对不上 -70；角色篇/小剧场/动态漫/手语版/解说版/特别版/专访 这类 -70；
#!    续作("斗罗大陆2绝世唐门"、"长津湖之水门桥") -45。
#!    请求没写年份时同名多版取更新的那版(+15)；请求写了第N季时"没写季号"的候选要压 -60。
#!
#! ④ 实测（沙箱 2027-01）：弹⑥⑪⑫⑬ 四个 LogVar 镜像 + 弹新(danmu_api) + 官方(dandanplay 官方)。
#!    六站竞速取《凡人修仙传》第1话：3576~34936 条，1.8~2.6s 拿到。
#!    官方 api.dandanplay.net 在机房 IP 被 WAF 403（家用宽带通常正常），失败只降权不报错。
#!    另：上游对《葬送的芙莉莲》这类片名的搜索会时灵时不灵（四个站同时空），属站方上游问题。
#! ─────────────────────────────────────────────────────────────────────────────
#! 网盘站复活备忘（2027-01 撤除前实测，协议要点都在这，复活成本很低）
#!
#! 前提：账号侧（浪人 admin.qaz868555.top）必须开一条**能解网盘分享链**的解析线。
#!       实测 parsesId 3/4 对**活着的**百度/夸克/UC 分享链一律「解析失败」（无 pwd /
#!       带 pwd / share/init?surl= 三种形态都试过）——它的输入是采集好的**直链**。
#!       脚本侧做法：先打配置的线路，不行就探测 1~16 号线（用无效地址探「解析接口不存在」），
#!       找到账号可用的网盘线再竞速；解不出就明说，不给假链。
#!
#! 站点（苹果CMS 模板）协议要点：
#!   ① 抽链接：详情页/播放页里网盘链接在 data-clipboard-text="..." 属性里。
#!      站点自己的线路名在同一模块的 data-dropdown-value（欧歌站=百度/UC/夸克，
#!      多多站=小克/小优），顺序与链接一一对应。定位模块要回退到 '<div class="module"'
#!      容器（tab 在 module-heading 里，比 module-downlist 更靠前；只按 class="module
#!      回退会漏掉 tab）。
#!   ② 卡片：搜索页是 module-search-item、分类页是 module-item。正则切分必须带闭合引号
#!      class="module-item"，否则会误切 module-item-cover / module-items，
#!      结果整页标题重复、条目数翻三倍。
#!   ③ 筛选（苹果CMS命名段路由，空段省略）：
#!      /index.php/vod/show[/area/x][/by/y][/class/z]/id/<cat>/page/<pg>[/year/<yy>].html
#!      实测筛选前后返回页面不同（162KB → 184KB），筛选确实生效。
#!   ④ 分类页单站单页 72 条；整部剧打包成一个网盘链接（这些站没有剧集列表）。
#!
#! 免登兜底（当时实测通；纯 urllib 版可从附件《网盘搜索.py》移植）：
#!   UC   : sharepage/token → sharepage/detail 走树 → file/download?pr=UCBrowser&fr=wechat
#!          CDN 认 Referer = 直链 + '\'（末尾是反斜杠），少了这个拉不出字节。
#!   夸克 : file/download?pr=pc&fr=wechat；匿名会话要 __sdid/__pugs 两个 cookie，
#!          先列一次目录把会话跑热，否则 download 返回空。
#!   两者游客直链单连接被限速到 0.10MB/s（多连接线性叠加）；而百度直链恰好相反
#!   （单连接最快，多并发反被 CDN 限速到 0.58×）——两条链策略冲突，不能一刀切。
#! ─────────────────────────────────────────────────────────────────────────────
class DecryptShijie:
 @staticmethod
 def decrypt(str_data,z=False):
  if not str_data:
   return None if z else str_data
  trim_str=str_data.strip()
  if trim_str.lower().startswith('<!doctype html')or trim_str.lower().startswith('<html'):
   return None if z else str_data
  try:
   json_obj=json.loads(str_data)
   if json_obj.get('code')!=1 or json_obj.get('msg')in['退出成功','热搜词库']:
    return None if z else str_data
  except Exception:
   pass
  clean_str=str_data.replace('"','').replace('\\/','/')
  prefix=''
  if clean_str.startswith('lvdou+'):
   prefix='lvdou+'
  elif clean_str.startswith('lvDou+'):
   prefix='lvDou+'
  data_after_prefix=clean_str[len(prefix):]if prefix else clean_str
  if len(data_after_prefix)<=32:
   return None if z else clean_str
  main_key=data_after_prefix[:32]
  if len(main_key)!=32 or not main_key.isalnum():
   return None if z else clean_str
  encrypted_data=data_after_prefix[32:]
  if not encrypted_data.strip()or not DecryptShijie.is_valid_base64(encrypted_data):
   return None if z else clean_str
  try:
   decrypted_raw=DecryptShijie.aes_decrypt(encrypted_data,main_key)
   if not decrypted_raw or not decrypted_raw.strip():
    return None if z else clean_str
  except Exception:
   return None if z else clean_str
  try:
   return DecryptShijie.de_obfuscate(decrypted_raw)
  except Exception:
   return decrypted_raw
 @staticmethod
 def aes_decrypt(encrypted_data,main_key):
  key_hash=hashlib.sha256((main_key+'encryption_key_salt_2024').encode()).digest()
  iv_hash=hashlib.sha256((main_key+'iv_salt_2024').encode()).digest()[:16]
  cipher=AES.new(key_hash,AES.MODE_CBC,iv_hash)
  decrypted=unpad(cipher.decrypt(base64.b64decode(encrypted_data)),AES.block_size)
  return decrypted.decode()
 @staticmethod
 def de_obfuscate(data):
  try:
   json_obj=json.loads(data)
  except Exception:
   return data
  if '_f' not in json_obj or not isinstance(json_obj['_f'],dict):
   return data
  field_map=json_obj['_f']
  required_fields=['data','timestamp','checksum']
  if not all(field in field_map for field in required_fields):
   return data
  if not all(field in json_obj for field in[field_map['data'],field_map['timestamp'],field_map['checksum']]):
   return data
  encoded_data=json_obj[field_map['data']]
  if not DecryptShijie.is_valid_base64(encoded_data):
   return data
  try:
   return base64.b64decode(encoded_data).decode()
  except Exception:
   return data
 @staticmethod
 def is_valid_base64(s):
  try:
   base64.b64decode(s,validate=True)
   return bool(s)and len(s)%4==0
  except Exception:
   return False
_DM_ITEM=re.compile(r'<d\s+p="([^"]*)"\s*>(.*?)</d>',re.S)
_DM_SRV=None
_DM_PORT=0
_DM_ROWS={}
_DM_PENDING={}
_DM_SEQ=[0]
_DM_OWNER=None
def _dm_color(value):
 try:
  v=int(str(value or '').strip())
 except Exception:
  return 16777215
 return v if 0<=v<=16777215 else 16777215
def _dm_xml(rows):
 out=['<?xml version="1.0" encoding="UTF-8"?>','<i>']
 for row in rows or[]:
  try:
   t=float(row.get('t')or 0)
   mode=int(row.get('mode')or 1)
   if mode not in(1,4,5):
    mode=1
   text=str(row.get('text')or '')
   if not text:
    continue
   out.append('<d p="%.2f,%d,25,%d,0,0,0,0">%s</d>'%(t,mode,_dm_color(row.get('color')),html.escape(text,quote=False)))
  except Exception:
   continue
 out.append('</i>')
 return ''.join(out)
class _DmHandler(http.server.BaseHTTPRequestHandler):
 protocol_version='HTTP/1.1'
 def log_message(self,*a):
  pass
 def _cors(self):
  self.send_header('Access-Control-Allow-Origin','*')
  self.send_header('Access-Control-Allow-Private-Network','true')
  self.send_header('Cache-Control','no-store')
 def do_OPTIONS(self):
  self.send_response(204)
  self.send_header('Access-Control-Allow-Methods','GET, HEAD, OPTIONS')
  self.send_header('Access-Control-Allow-Headers','*')
  self._cors()
  self.send_header('Content-Length','0')
  self.end_headers()
  self.close_connection=True
 def do_HEAD(self):
  if urlparse(self.path).path.startswith('/r/'):
   self.send_response(200)
   self.send_header('Content-Type','application/vnd.apple.mpegurl')
   self.send_header('Access-Control-Allow-Origin','*')
   self.send_header('Content-Length','0')
   self.send_header('Connection','close')
   self.end_headers()
   self.close_connection=True
   return
  self.send_response(200)
  self.send_header('Content-Type','application/xml; charset=utf-8')
  self._cors()
  self.send_header('Content-Length','0')
  self.end_headers()
  self.close_connection=True
 def do_GET(self):
  if urlparse(self.path).path.startswith('/r/'):
   try:
    _kg_relay_serve(self)
   except Exception:
    pass
   return
  rows=[]
  try:
   qs=parse_qs(urlparse(self.path).query)
   key=(qs.get('t')or[''])[0]
   rows=_DM_ROWS.get(key)
   if rows is None:
    info=_DM_PENDING.get(key)
    owner=_DM_OWNER
    rows=[]
    if info and owner is not None:
     try:
      rows=owner._dm_rows(info[0],info[1],info[2],info[3])or[]
     except Exception:
      rows=[]
    _DM_ROWS[key]=rows
  except Exception:
   rows=[]
  body=_dm_xml(rows).encode('utf-8')
  self.send_response(200)
  self.send_header('Content-Type','application/xml; charset=utf-8')
  self._cors()
  self.send_header('Content-Length',str(len(body)))
  self.send_header('Connection','close')
  self.end_headers()
  try:
   self.wfile.write(body)
  except OSError:
   pass
  self.close_connection=True
def _dm_start_server(owner=None):
 global _DM_SRV,_DM_PORT,_DM_OWNER
 if owner is not None:
  _DM_OWNER=owner
 if _DM_SRV is not None:
  return _DM_PORT
 for port in(9981,9982,9983,0):
  try:
   srv=http.server.ThreadingHTTPServer(('127.0.0.1',port),_DmHandler)
  except Exception:
   continue
  try:
   srv.daemon_threads=True
  except Exception:
   pass
  threading.Thread(target=srv.serve_forever,daemon=True).start()
  _DM_SRV=srv
  try:
   _DM_PORT=srv.server_address[1]
  except Exception:
   _DM_PORT=port
  return _DM_PORT
 return 0
 #! >>> 弹幕元信息 >>>
_DM_CN={'零':0,'一':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9}
_DM_SEASON=re.compile(r'第([0-9零一二三四五六七八九十]{1,3})季|(?<![0-9A-Za-z])[Ss]([1-9])(?![0-9A-Za-z])|[Ss]eason\s*([0-9]{1,2})')
_DM_YEAR=re.compile(r'(?<![0-9])(19\d{2}|20\d{2})(?![0-9])')
_DM_EP=re.compile(r'第([0-9零一二三四五六七八九十]{1,4})([集话期])|(?<![0-9A-Za-z])[Ee][Pp]?([0-9]{1,3})(?![0-9])')
_DM_ARC=re.compile(r'([\u4e00-\u9fff]{2,8}篇)|(终章|序章|前篇|后篇|中篇|上篇|下篇|新章)')
_DM_VER=('普通话版','国语版','粤语版','日语版','中配版','普通话','国语','粤语','日语','中配','原声','重制版','新版','旧版','TV版','剧场版','真人版','动画版','TV动画','2D','3D','TV')
_DM_JUNK=('预告','花絮','片头','片尾','回顾','解说','直播','角色篇','番外','特别篇','特摄','OVA','SP','OP','ED','MV','直拍','速看','合集','盘点','衍生','彩蛋','幕后','纯享','动态','独家','专访','音乐会','小剧场','精剪版','特别版','手语版','解说版','字幕助听版','合集篇')
_DM_TYPE=('动漫','动画','电视剧','电影','综艺','纪录片','短剧','剧场','国漫','日漫')
_DM_SRC_FROM=re.compile(r'(?:from\s+|来源[:：]\s*)([A-Za-z0-9&_.]+)')
_DM_SRC_BR=re.compile(r'【([^】]{1,40})】')
_DM_SRC_NAME=('tencent','qq','iqiyi','qiyi','youku','mgtv','mango','bilibili','bili','sohu','leshi','le','pptv','wasu','360','huace','dandan','animeko','letv','qqvideo','bilibili1')
_DM_HOST_SRC={'iqiyi':('iqiyi','qiyi'),'qq.com':('tencent','qq','qqvideo'),'youku':('youku',),'mgtv':('mgtv','mango'),'bilibili':('bilibili','bili','bilibili1'),'sohu':('sohu',),'le.com':('leshi','le','letv'),'pptv':('pptv',),'wasu':('wasu',),'huya':('huya',),'douyu':('douyu',),}
_DM_OPEN={'（':'）','(':')','【':'】','[':']'}
def _dm_num(text):
 s=str(text or '').strip()
 if not s:
  return 0
 if s.isdigit():
  return int(s)
 if s in _DM_CN:
  return _DM_CN[s]
 if '十' in s:
  a,_,b=s.partition('十')
  tens=_DM_CN.get(a,1)if a else 1
  ones=_DM_CN.get(b,0)if b else 0
  return tens*10+ones
 val=0
 for ch in s:
  if ch not in _DM_CN:
   return 0
  val=val*10+_DM_CN[ch]
 return val
def _dm_norm(text):
 return re.sub(r'[^0-9a-z\u4e00-\u9fff\u3040-\u30ff\u2160-\u217f]+','',str(text or '').lower())
def _dm_stem(norm):
 s=norm
 for w in _DM_VER+_DM_TYPE:
  s=s.replace(w,'')
 s=re.sub(r'(19\d{2}|20\d{2})','',s)
 return s
def _dm_same_tail(a,b):
 a,b=str(a or '').strip(),str(b or '').strip()
 if not a or not b:
  return False
 n=min(8,len(a),len(b))
 return a[:n]==b[:n]
def _dm_rest(raw,head):
 rem=str(raw or '')[len(str(head or '')):]
 rem=rem.lstrip(' \u3000')
 while rem[:1]in _DM_OPEN:
  close=_DM_OPEN[rem[0]]
  j=rem.find(close)
  if j<0:
   break
  rem=rem[j+1:].lstrip(' \u3000')
 return rem
def _dm_meta(name):
 raw=str(name or '')
 low=raw.lower()
 m={'raw':raw,'norm':_dm_norm(raw),'season':0,'year':0,'ep':0,'arc':'','etail':'','ver':set(),'src':set(),'junk':[],'type':''}
 m['stem']=_dm_stem(m['norm'])
 ms=_DM_SEASON.search(raw)
 if ms:
  g=[x for x in ms.groups()if x]
  m['season']=_dm_num(g[0])if g else 0
 my=_DM_YEAR.search(raw)
 if my:
  m['year']=int(my.group(1))
 me=_DM_EP.search(raw)
 if me:
  num=me.group(1)or me.group(3)
  m['ep']=_dm_num(num)if num else 0
  rest=raw[me.end():].strip()
  rest=re.split(r'[\s\-—:：,，|、]',rest,1)[0].strip(' 　-—:：,，|、')
  m['etail']=rest[:24]
 elif '正片' in raw:
  m['ep']=1
  m['etail']='正片'
 ma=_DM_ARC.search(raw)
 if ma:
  m['arc']=(ma.group(1)or ma.group(2)or '')
 for w in _DM_VER:
  if w in low:
   m['ver'].add(w)
 for w in _DM_JUNK:
  if w in low:
   m['junk'].append(w)
 for w in _DM_TYPE:
  if w in low:
   m['type']=w
   break
 mf=_DM_SRC_FROM.search(raw)
 if mf:
  for x in mf.group(1).lower().split('&'):
   if x:
    m['src'].add(x)
 for br in _DM_SRC_BR.findall(raw):
  for x in br.lower().split('&'):
   x=x.strip()
   if x in _DM_SRC_NAME:
    m['src'].add(x)
 return m
def _dm_host_src(url):
 out=set()
 try:
  host=urlparse(url or '').netloc.lower()
 except Exception:
  host=''
 if not host:
  return out
 for key,names in _DM_HOST_SRC.items():
  if key in host:
   out|=set(names)
 return out
def _dm_score_cand(m,req,srcs,maxyear=0):
 s=0
 rn,cn=req['norm'],m['norm']
 if rn:
  if cn==rn:
   s+=100
  elif rn in cn or cn in rn:
   s+=55
  else:
   k=0
   while k<min(len(rn),len(cn))and rn[k]==cn[k]:
    k+=1
   s+=int(45.0*k/max(len(rn),1))
 if req['stem']and(req['stem']in cn or cn in req['stem']):
  s+=40
 if req['raw']:
  idx=m['raw'].find(req['raw'])
  if 0<=idx:
   rem=_dm_rest(m['raw'][idx+len(req['raw']):],'')
   if rem and rem[:1]not in('第','·','・'):
    if not re.match(r'^(19\d{2}|20\d{2})',rem)and re.match(r'^[\u4e00-\u9fff0-9\u2160-\u217f]',rem[:1]):
     s-=45
 season_pen=0
 if req['season']:
  if m['season']:
   season_pen=80 if m['season']==req['season']else-150
  else:
   season_pen=-60
 elif m['season']:
  season_pen=-45
 arc_pen=0
 if req['arc']:
  if m['arc']and m['arc']==req['arc']:
   arc_pen=90
  elif m['arc']:
   arc_pen=-110
 elif m['arc']:
  arc_pen=-70
 year_pen=0
 if req['year']and m['year']:
  year_pen=60 if m['year']==req['year']else-90
 elif m['year']:
  year_pen=15 if(maxyear and m['year']==maxyear)else-8
 ep_pen=0
 if req['ep']:
  ep_pen=100 if m['ep']==req['ep']else(-130 if m['ep']else 0)
 ver_pen=0
 if req['ver']:
  if m['ver']&req['ver']:
   ver_pen=50
  elif m['ver']:
   ver_pen=-70
 type_pen=0
 if req['type']and m['type']:
  type_pen=40 if req['type']==m['type']else-60
 src_pen=0
 if srcs and m['src']:
  src_pen=110 if(srcs&m['src'])else-25
 tail_pen=0
 if req['tail']:
  if m['etail']and _dm_same_tail(req['tail'],m['etail']):
   tail_pen=150
  elif req['tail']in m['raw']:
   tail_pen=60
  elif m['etail']and len(m['etail'])>=4:
   tail_pen=-50
 junk_pen=0
 for j in m['junk']:
  if j not in req['raw']:
   junk_pen-=70
 base=s+year_pen+ep_pen+ver_pen+type_pen+src_pen+tail_pen+junk_pen
 strict=base+season_pen+arc_pen
 loose=base+(season_pen+150 if season_pen<0 else season_pen)+(arc_pen+110 if arc_pen<0 else arc_pen)
 return strict,loose
 #! <<< 弹幕元信息 <<<
_KG_RELAY={}
_KG_RELAY_SEQ=[0]
_KG_RELAY_LOCK=threading.Lock()
_KG_OPENER=[]
_KG_PREFETCH=4
_KG_CACHE_MAX=8
_KG_REFRESH_GAP=2
_KG_REFRESH_MAX=30
def _kg_opener():
 if not _KG_OPENER:
  try:
   import ssl
   ctx=ssl._create_unverified_context()
   ctx.check_hostname=False
   ctx.verify_mode=ssl.CERT_NONE
   op=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ctx))
  except Exception:
   op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
  _KG_OPENER.append(op)
 return _KG_OPENER[0]
def _kg_open(url,headers=None,rng=None,timeout=15):
 h={'User-Agent':'okhttp/4.12.0','Accept':'*/*','Accept-Encoding':'identity'}
 if rng:
  h['Range']=rng
 if headers:
  h.update(headers)
 try:
  req=urllib.request.Request(url,headers=h)
  return _kg_opener().open(req,timeout=timeout)
 except urllib.error.HTTPError as e:
  return e
 except Exception:
  return None
def _kg_status(resp):
 s=getattr(resp,'status',None)
 if s is None:
  s=getattr(resp,'code',0)
 try:
  return int(s)
 except Exception:
  return 0
def _kg_mime(head,url=''):
 if head:
  if head[:4]==b'\x1a\x45\xdf\xa3':
   return 'video/x-matroska'
  if head[4:12].find(b'ftyp')>=0:
   return 'video/mp4'
  if head[:3]==b'FLV':
   return 'video/x-flv'
  if head[:1]==b'\x47' and len(head)>188:
   return 'video/mp2t'
 try:
  ext=os.path.splitext(urlparse(url).path.lower())[1]
 except Exception:
  ext=''
 return{'.mp4':'video/mp4','.mkv':'video/x-matroska','.ts':'video/mp2t','.flv':'video/x-flv','.mov':'video/quicktime'}.get(ext,'')
def _kg_register(url,headers=None,refresh=None):
 if not url:
  return ''
 with _KG_RELAY_LOCK:
  _KG_RELAY_SEQ[0]+=1
  sid='%08x'%(_KG_RELAY_SEQ[0]*2654435761&4294967295)
  _KG_RELAY[sid]={'url':url,'headers':dict(headers or{}),'refresh':refresh,'kind':'','res':{},'cache':{},'busy':set(),'playlist':'','live':False,'lock':threading.Lock()}
  if len(_KG_RELAY)>32:
   for k in list(_KG_RELAY.keys())[:16]:
    _KG_RELAY.pop(k,None)
 return sid
def _kg_refresh(it):
 fn=it.get('refresh')
 if not fn:
  return False
 if int(it.get('refresh_n')or 0)>=_KG_REFRESH_MAX:
  return False
 if time.time()-float(it.get('refresh_at')or 0)<_KG_REFRESH_GAP:
  return False
 try:
  out=fn()
 except Exception:
  return False
 hdrs=None
 if isinstance(out,(list,tuple)):
  if len(out)>1 and out[1]:
   try:
    hdrs=dict(out[1])
   except Exception:
    hdrs=None
  out=out[0]if out else ''
 if not out or not isinstance(out,str)or not out.startswith('http'):
  return False
 it['url']=out
 if hdrs:
  it['headers']=hdrs
 it['refresh_n']=int(it.get('refresh_n')or 0)+1
 it['refresh_at']=time.time()
 with it['lock']:
  it['playlist']=''
  it['res']={}
  it['cache']={}
 return True
def _kg_build_playlist(text,base,sid):
 res={}
 out=[]
 seq=[0]
 def _repl(m):
  u=m.group(1)
  if not u or u.startswith('/r/'):
   return m.group(0)
  idx=seq[0]
  seq[0]+=1
  res[idx]={'url':urljoin(base,u),'kind':'key'}
  return 'URI="/r/%s/%d"'%(sid,idx)
 for line in text.splitlines():
  s=line.strip()
  if not s:
   continue
  if s.startswith('#'):
   if 'URI="' in s:
    s=re.sub(r'URI="([^"]*)"',_repl,s)
   out.append(s)
   continue
  idx=seq[0]
  seq[0]+=1
  res[idx]={'url':urljoin(base,s),'kind':'seg'}
  out.append('/r/%s/%d'%(sid,idx))
 return '\n'.join(out)+'\n',res
def _kg_store_playlist(it,sid,text):
 if '#EXTM3U' not in text:
  return ''
 if '#EXT-X-ENDLIST' not in text:
  with it['lock']:
   it['playlist']=text
   it['res']={}
   it['live']=True
  return text
 body,res=_kg_build_playlist(text,it.get('url')or '',sid)
 with it['lock']:
  it['playlist']=body
  it['res']=res
 return body
def _kg_playlist(it,sid):
 with it['lock']:
  cached=it.get('playlist')
  live=it.get('live')
 if cached and not live:
  if it.get('res'):
   _kg_prefetch(it,sid,0,_KG_PREFETCH)
  return cached
 resp=_kg_open(it.get('url')or '',it.get('headers'))
 if resp is None:
  return ''
 if _kg_status(resp)>=400:
  resp.close()
  if not _kg_refresh(it):
   return ''
  resp=_kg_open(it.get('url')or '',it.get('headers'))
  if resp is None:
   return ''
  if _kg_status(resp)>=400:
   resp.close()
   return ''
 try:
  raw=resp.read(4*1024*1024)
 except Exception:
  raw=b''
 resp.close()
 text=raw.decode('utf-8','replace')
 body=_kg_store_playlist(it,sid,text)
 if body and it.get('res'):
  _kg_prefetch(it,sid,0,_KG_PREFETCH)
 return body
def _kg_load(it,sid,idx):
 with it['lock']:
  it['busy'].add(idx)
 try:
  return _kg_load_body(it,sid,idx)
 finally:
  with it['lock']:
   it['busy'].discard(idx)
def _kg_load_body(it,sid,idx):
 data=None
 for attempt in range(2):
  item=(it.get('res')or{}).get(idx)
  if not item:
   _kg_playlist(it,sid)
   item=(it.get('res')or{}).get(idx)
  if not item:
   return None
  url=item.get('url')or ''
  resp=_kg_open(url,it.get('headers'))
  if resp is None:
   break
  st=_kg_status(resp)
  if st in(403,404,410)and attempt==0:
   resp.close()
   if _kg_refresh(it):
    _kg_playlist(it,sid)
    continue
   break
  if st>=400:
   resp.close()
   break
  try:
   data=resp.read()
  except Exception:
   data=None
  resp.close()
  if data:
   break
 if data:
  with it['lock']:
   it['cache'][idx]=data
   while len(it['cache'])>_KG_CACHE_MAX:
    it['cache'].pop(sorted(it['cache'].keys())[0],None)
 return data
def _kg_prefetch(it,sid,start,count=None):
 res=it.get('res')or{}
 if not res:
  return
 n=_KG_PREFETCH if count is None else count
 for i in range(start,start+n):
  if i not in res:
   continue
  with it['lock']:
   if i in it['cache']or i in it['busy']:
    continue
   it['busy'].add(i)
  try:
   threading.Thread(target=_kg_load_bg,args=(it,sid,i),daemon=True).start()
  except Exception:
   with it['lock']:
    it['busy'].discard(i)
def _kg_load_bg(it,sid,idx):
 try:
  _kg_load(it,sid,idx)
 finally:
  with it['lock']:
   it['busy'].discard(idx)
def _kg_head(handler,code,ctype,length=None,extra=None):
 handler.send_response(code)
 handler.send_header('Content-Type',ctype)
 if length is not None:
  handler.send_header('Content-Length',str(length))
 handler.send_header('Access-Control-Allow-Origin','*')
 for k,v in(extra or{}).items():
  handler.send_header(k,v)
 handler.send_header('Connection','close')
 handler.end_headers()
 handler.close_connection=True
def _kg_send(handler,code,body=b'',ctype='application/octet-stream'):
 _kg_head(handler,code,ctype,len(body))
 if body:
  try:
   handler.wfile.write(body)
  except OSError:
   pass
def _kg_serve_media(it,hs,handler):
 rng=(hs.get('range')or '').strip()
 resp=_kg_open(it.get('url')or '',it.get('headers'),rng or None)
 if resp is None:
  _kg_send(handler,502)
  return
 st=_kg_status(resp)
 if st>=400:
  try:
   resp.read(1024)
  except Exception:
   pass
  resp.close()
  if not _kg_refresh(it):
   _kg_send(handler,502)
   return
  resp=_kg_open(it.get('url')or '',it.get('headers'),rng or None)
  if resp is None:
   _kg_send(handler,502)
   return
  st=_kg_status(resp)
  if st>=400:
   resp.close()
   _kg_send(handler,502)
   return
 try:
  head=resp.read(4096)
 except Exception:
  head=b''
 if not it.get('kind')and head.startswith(b'#EXTM3U'):
  try:
   rest=resp.read(4*1024*1024)
  except Exception:
   rest=b''
  resp.close()
  it['kind']='hls'
  _kg_store_playlist(it,it.get('sid')or '',(head+rest).decode('utf-8','replace'))
  body=_kg_playlist(it,it.get('sid')or '')
  if body:
   _kg_send(handler,200,body.encode('utf-8'),'application/vnd.apple.mpegurl')
  else:
   _kg_send(handler,502)
  return
 it['kind']='media'
 ctype=_kg_mime(head,it.get('url')or '')or(resp.headers.get('Content-Type')or 'application/octet-stream')
 try:
  clen=int(resp.headers.get('Content-Length')or 0)
 except Exception:
  clen=0
 extra={'Accept-Ranges':'bytes'}
 cr=resp.headers.get('Content-Range')
 if cr:
  extra['Content-Range']=cr
 _kg_head(handler,st or 200,ctype,clen or None,extra)
 try:
  if head:
   handler.wfile.write(head)
  while True:
   chunk=resp.read(65536)
   if not chunk:
    break
   handler.wfile.write(chunk)
 except OSError:
  pass
 finally:
  try:
   resp.close()
  except Exception:
   pass
def _kg_serve_seg(it,sid,idx,handler):
 with it['lock']:
  data=it['cache'].get(idx)
 if data is None:
  if idx not in(it.get('res')or{}):
   _kg_playlist(it,sid)
  data=_kg_load(it,sid,idx)
  if data is None and it.get('res'):
   _kg_playlist(it,sid)
   data=_kg_load(it,sid,idx)
 if data is None:
  _kg_send(handler,502)
  return
 item=(it.get('res')or{}).get(idx)or{}
 ctype='application/octet-stream'
 if item.get('kind')!='key':
  u=(item.get('url')or '').lower()
  ctype='video/mp4' if('.m4s' in u or '.mp4' in u)else 'video/mp2t'
 _kg_send(handler,200,data,ctype)
 _kg_prefetch(it,sid,idx+1,_KG_PREFETCH)
def _kg_relay_serve(handler):
 path=urlparse(handler.path).path
 seg=[s for s in path.split('/')if s]
 if len(seg)<2 or seg[0]!='r':
  _kg_send(handler,404)
  return
 sid=seg[1]
 with _KG_RELAY_LOCK:
  it=_KG_RELAY.get(sid)
 if not it:
  _kg_send(handler,404)
  return
 it['sid']=sid
 if len(seg)>=3:
  try:
   idx=int(seg[2])
  except Exception:
   _kg_send(handler,404)
   return
  _kg_serve_seg(it,sid,idx,handler)
  return
 hs={}
 for l in(handler.headers or{}).items():
  hs[str(l[0]).lower()]=l[1]
 if it.get('kind')=='hls':
  body=_kg_playlist(it,sid)
  if body:
   _kg_send(handler,200,body.encode('utf-8'),'application/vnd.apple.mpegurl')
  else:
   _kg_send(handler,502)
  return
 _kg_serve_media(it,hs,handler)
class Spider(Spider):
 api='http://116.62.133.86:56688/%E9%87%87%E9%9B%86/cai.php'
 login_api='http://admin.qaz868555.top/api/users/login'
 register_api='http://admin.qaz868555.top/api/users/register'
 parse_api='http://admin.qaz868555.top/api/index?parsesId=3&appid=10000&token='
 app_id='10000'
 apk_mark='lvdou-box-ui-9'
 device_model='Xiaomi'
 headers={'User-Agent':'okhttp/4.12.0'}
 login_headers={'User-Agent':'okhttp-okgo/jeasonlzy','Content-Type':'application/x-www-form-urlencoded'}
 cache_name='huarui_auth.json'
 token_ttl=86400
 parse_ids=(3,4)
 parse_deadline=12.0
 parse_timeout=10.0
 parse_fail_ttl=5
 _account_memory=('','','')
 danmu_sites=(('弹⑥','https://dandan.wenjian.de/wenjian','fm'),('弹⑪','https://logvardm.278612356.xyz/steven','fm'),('弹⑫','https://logvar.hhht.cc.cd/87654321','fm'),('弹⑬','https://dm.66608880.xyz/87654321','fm'),('弹新','https://danmaku-api.152468.xyz','ddp'),('官方','https://api.dandanplay.net','ddp'),)
 danmu_api='/api/v2/fongmi/danmaku?name=%s&episode=%s'
 dm_race=22.0
 dm_wait_more=3.0
 dm_min_rows=60
 dm_cooldown=600.0
 dm_race=22.0
 dm_wait_more=3.0
 dm_min_rows=60
 dm_cooldown=600.0
 dm_race=22.0
 dm_wait_more=3.0
 dm_min_rows=60
 dm_cooldown=600.0
 def init(self,extend=''):
  self._cache={}
  self._play_cache={}
  self._fail_cache={}
  self._ep_meta={}
  self._dm_cache={}
  self._dm_rows_cache={}
  self._dm_health={}
  self._dm_health_loaded=False
  self._token=''
  self._token_time=0
  self._session=None
  self.username=self.password=self.device_mark=''
  self._load_account()
  ext=(extend or '').strip()
  if ext.startswith('http'):
   self.api=ext
 def _cache_paths(self):
  paths=['/storage/emulated/0/Download/cache/'+self.cache_name,'/sdcard/Download/cache/'+self.cache_name]
  try:
   paths.append(os.path.join(os.path.dirname(os.path.abspath(__file__)),self.cache_name))
  except Exception:
   pass
  try:
   paths.append(os.path.join(tempfile.gettempdir(),self.cache_name))
  except Exception:
   pass
  try:
   paths.append(os.path.join(os.getcwd(),self.cache_name))
  except Exception:
   pass
  return list(dict.fromkeys(paths))
 @staticmethod
 def _new_mark():
  return '%016x'%random.getrandbits(64)
 def _load_account(self):
  user,pwd,mark=Spider._account_memory
  if user and pwd:
   self.username,self.password,self.device_mark=user,pwd,mark or self._new_mark()
   return
  for path in self._cache_paths():
   try:
    if os.path.exists(path):
     with open(path,encoding='utf-8')as f:
      data=json.load(f)
     self.username,self.password=str(data.get('username')or ''),str(data.get('password')or '')
     self.device_mark=str(data.get('device_mark')or '')
     if self.username and self.password:
      if not self.device_mark:
       self.device_mark=self._new_mark()
       self._save_account()
      Spider._account_memory=(self.username,self.password,self.device_mark)
      return
   except Exception:
    pass
 def _save_account(self):
  Spider._account_memory=(self.username,self.password,self.device_mark)
  for path in self._cache_paths():
   try:
    os.makedirs(os.path.dirname(path)or '.',exist_ok=True)
    with open(path,'w',encoding='utf-8')as f:
     json.dump({'username':self.username,'password':self.password,'device_mark':self.device_mark},f,ensure_ascii=False)
    if os.path.getsize(path)>0:
     return True
   except Exception:
    pass
  return False
 @staticmethod
 def _text(resp):
  if isinstance(resp,str):
   return resp
  if isinstance(resp,bytes):
   return resp.decode('utf-8','ignore')
  if isinstance(resp,dict):
   return json.dumps(resp)
  text=getattr(resp,'text',None)
  if isinstance(text,bytes):
   return text.decode('utf-8','ignore')
  if text:
   return text
  content=getattr(resp,'content',b'')
  return content.decode('utf-8','ignore')if isinstance(content,bytes)else ''
 def _urlopen(self,url,body=None,timeout=15):
  req=urllib.request.Request(url,body.encode()if body else None,self.login_headers if body else self.headers,method='POST' if body else 'GET')
  with urllib.request.urlopen(req,timeout=timeout)as r:
   return r.read().decode('utf-8','ignore')
 def _requests(self,url,body=None,timeout=15):
  if not self._session:
   import requests
   self._session=requests.Session()
  if body is None:
   return self._session.get(url,headers=self.headers,timeout=timeout,verify=False)
  return self._session.post(url,data=body,headers=self.login_headers,timeout=timeout,verify=False)
 def _try_fetch(self,url,headers,timeout,body=None):
  try:
   if body is None:
    return self.fetch(url,headers=headers,timeout=timeout,verify=False)
   return self.fetch(url,headers=headers,timeout=timeout,post=body)
  except TypeError:
   if body is None:
    return self.fetch(url,headers=headers)
   return self.fetch(url,headers=headers,post=body)
 def _attempts(self,url,body=None,timeout=15):
  if isinstance(body,dict):
   body=urlencode(body)
  if body is None:
   yield lambda:self._try_fetch(url,self.headers,timeout)
   yield lambda:self.fetch(url,headers=self.headers,timeout=timeout)
   yield lambda:self._requests(url,timeout=timeout)
   yield lambda:self._urlopen(url,timeout=timeout)
  else:
   yield lambda:self._try_fetch(url,self.login_headers,timeout,body)
   yield lambda:self.post(url,body,self.login_headers)
   yield lambda:self._requests(url,body,timeout=timeout)
   yield lambda:self._urlopen(url,body,timeout=timeout)
 @staticmethod
 def ui9_decrypt(text):
  try:
   key,iv,data=text.strip().strip('"').split(':',3)[1:]
   if len(key)==16 and len(iv)==16 and data:
    cipher=AES.new(key.encode(),AES.MODE_CBC,iv.encode())
    return unpad(cipher.decrypt(base64.b64decode(data.lstrip(':'))),AES.block_size).decode()
  except Exception:
   pass
 def _json_iter(self,url,body=None,timeout=15):
  for call in self._attempts(url,body,timeout):
   try:
    text=self._text(call()).strip().strip('"')
   except Exception:
    continue
   if text.startswith('UI9')and text.count(':')>=3:
    text=self.ui9_decrypt(text)or ''
   try:
    obj=json.loads(text)
   except Exception:
    continue
   if isinstance(obj,dict):
    yield obj
 def _fetch_json(self,url,body=None,timeout=15):
  for obj in self._json_iter(url,body,timeout):
   return obj
  return{}
 def _register(self):
  for attempt in range(5):
   username=random.choice('123456789')+''.join(random.choice('0123456789')for _ in range(7))
   password=''.join(random.choice('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789')for _ in range(10))
   mark=self._new_mark()
   data={'username':username,'password':password,'client_type':'tv','app_id':self.app_id,'apk_mark':self.apk_mark,'mark':mark,'device_model':self.device_model,}
   for obj in self._json_iter(self.register_api,data):
    if((obj.get('data')or{}).get('userinfo')or{}).get('token'):
     self.username,self.password,self.device_mark=username,password,mark
     self._save_account()
     return True
    if obj.get('msg')and '参数' not in str(obj.get('msg')):
     break
   time.sleep(0.5)
  return False
 def _login(self):
  if not self.device_mark:
   self.device_mark=self._new_mark()
  data={'account':self.username,'password':self.password,'client_type':'tv','app_id':self.app_id,'apk_mark':self.apk_mark,'mark':self.device_mark,'device_model':self.device_model,}
  for obj in self._json_iter(self.login_api,data):
   token=((obj.get('data')or{}).get('userinfo')or{}).get('token')or ''
   if token:
    self._token,self._token_time=token,time.time()
    return token
   if obj.get('msg')and '参数' not in str(obj.get('msg')):
    break
  self._token,self._token_time='',0
  return ''
 def _get_token(self):
  if self._token and time.time()<self._token_time+self.token_ttl:
   return self._token
  if self.username and self.password:
   if self._login():
    return self._token
   self.username=self.password=self.device_mark=''
   Spider._account_memory=('','','')
   self._forget_account()
  if self._register()and self._login():
   return self._token
  return ''
 def _forget_account(self):
  for path in self._cache_paths():
   try:
    if os.path.exists(path):
     with open(path,'w',encoding='utf-8')as f:
      json.dump({'username':'','password':'','device_mark':''},f,ensure_ascii=False)
   except Exception:
    pass
 def _home_data(self):
  now=time.time()
  if self._cache.get('time',0)+60>now and self._cache.get('data'):
   return self._cache['data']
  data=self._fetch_json('%s?ac=detail&pg=1'%self.api)
  if data.get('list'):
   self._cache={'time':now,'data':data}
  return data
 def homeContent(self,filter):
  data=self._home_data()
  classes=[{'type_id':str(c.get('type_id')or ''),'type_name':c.get('type_name')or ''}for c in(data.get('class')or[])]
  return{'class':classes,'list':[self._vod(i)for i in(data.get('list')or[])]}
 def homeVideoContent(self):
  return{'list':[self._vod(i)for i in(self._home_data().get('list')or[])]}
 def categoryContent(self,tid,pg,filter,extend):
  page=int(pg)if str(pg).isdigit()else 1
  data=self._fetch_json('%s?ac=detail&t=%s&pg=%s'%(self.api,quote(str(tid),safe=''),page))
  pagecount=int(data.get('pagecount')or 1)
  return{'list':[self._vod(i)for i in(data.get('list')or[])],'page':int(data.get('page')or page),'pagecount':pagecount,'limit':30,'total':pagecount*30,}
 @staticmethod
 def _vod(i):
  return{'vod_id':str(i.get('vod_id')or ''),'vod_name':i.get('vod_name')or '','vod_pic':i.get('vod_pic')or '','vod_remarks':i.get('vod_remarks')or '','vod_year':i.get('vod_year')or '','vod_area':i.get('vod_area')or '',}
 def searchContent(self,key,quick,pg='1'):
  data=self._fetch_json('%s?ac=search&wd=%s'%(self.api,quote(str(key),safe='')))
  videos=[self._vod(i)for i in(data.get('list')or[])]
  return{'list':videos,'page':1,'pagecount':1,'limit':len(videos)}
 def detailContent(self,ids):
  vid=str(ids[0])if ids else ''
  if not vid:
   return{'list':[]}
  arr=self._fetch_json('%s?ac=detail&ids=%s'%(self.api,quote(vid,safe=''))).get('list')or[]
  if not arr:
   return{'list':[]}
  d=arr[0]
  vod_name=d.get('vod_name')or ''
  froms=str(d.get('vod_play_from')or '').split('$$$')
  groups=str(d.get('vod_play_url')or '').split('$$$')
  play_from,play_url=[],[]
  for name,group in zip(froms,groups):
   eps=[]
   for item in group.split('#'):
    ep_name,_,token=item.rpartition('$')
    if token:
     eps.append('%s$%s'%(ep_name,token))
     self._remember_ep(token,vod_name,ep_name)
   if eps:
    play_from.append(name.strip())
    play_url.append('#'.join(eps))
  vod=self._vod(d)
  vod.update({'vod_id':str(d.get('vod_id')or vid),'type_name':d.get('type_name')or '','vod_actor':d.get('vod_actor')or '','vod_director':d.get('vod_director')or '','vod_content':d.get('vod_content')or '','vod_play_from':'$$$'.join(play_from),'vod_play_url':'$$$'.join(play_url),})
  try:
   first=''
   for group in groups:
    for item in group.split('#'):
     ep_name,_,token=item.rpartition('$')
     if token:
      first=token
      break
    if first:
     break
   if first:
    threading.Thread(target=self._dm_prefetch,args=(first,),daemon=True).start()
  except Exception:
   pass
  return{'list':[vod]}
 def _relay_url(self,token,url,headers=None):
  if not url or not url.startswith('http'):
   return ''
  try:
   if not _dm_start_server(self):
    return ''
   h=dict(self.headers)
   h.update(headers or{})
   sid=_kg_register(url,h,self._relay_refresh(token))
   if not sid:
    return ''
   return 'http://127.0.0.1:%d/r/%s'%(_DM_PORT,sid)
  except Exception:
   return ''
 def _relay_refresh(self,token):
  def _fn():
   try:
    self._play_cache.pop(token,None)
    self._fail_cache.pop(token,None)
    return self.parse_play_url(token)or ''
   except Exception:
    return ''
  return _fn
 def playerContent(self,flag,id,vip_flags):
  url=(self.parse_play_url(id)if id else '')or ''
  result={'parse':0,'jx':0,'url':url,'header':self.headers}
  try:
   pxy=self._relay_url(id,url)
   if pxy:
    result['url']=pxy
  except Exception:
   pass
  try:
   danmaku=self.danmakuContent(id,url)
   if danmaku:
    result.update(danmaku)
  except Exception:
   pass
  return result
 @staticmethod
 def _episode_no(title):
  nums=re.findall(r'd+',str(title or ''))
  for n in nums:
   v=int(n)
   if 0<v<=999:
    return v
  return int(nums[0])if nums else 1
 @staticmethod
 def _episode_tail(title):
  text=str(title or '').strip()
  text=re.sub(r'^s*d+s*[集话]?','',text)
  text=re.sub(r'^d+s*[集话]?','',text)
  return text.strip()
 def _remember_ep(self,token,vod_name,ep_name):
  try:
   if len(self._ep_meta)>8000:
    self._ep_meta.clear()
   self._ep_meta[token]=(vod_name,self._episode_no(ep_name),self._episode_tail(ep_name))
  except Exception:
   pass
 def _dm_get(self,url,timeout=12):
  try:
   req=urllib.request.Request(url,headers={'User-Agent':self.headers.get('User-Agent')or 'okhttp/4.12.0'})
   with urllib.request.urlopen(req,timeout=timeout)as resp:
    return resp.read(4000000)
  except Exception:
   return None
 def _dm_candidates(self,base,title,episode):
  key='%s|%s|%s'%(base,title,episode)
  hit=self._dm_cache.get(key)
  if hit and time.time()-hit[0]<900:
   return hit[1]
  rows=[]
  raw=self._dm_get('%s%s'%(base.rstrip('/'),self.danmu_api%(quote(title,safe=''),episode)))
  if raw:
   try:
    items=json.loads(raw.decode('utf-8','replace'))
   except Exception:
    items=[]
   if isinstance(items,list):
    for item in items:
     if isinstance(item,dict)and item.get('url'):
      rows.append({'name':str(item.get('name')or ''),'url':str(item.get('url'))})
  self._dm_cache[key]=(time.time(),rows)
  if len(self._dm_cache)>200:
   self._dm_cache.clear()
  return rows
 def _dm_sites(self):
  out=[]
  for item in self.danmu_sites or():
   try:
    label,base=str(item[0]),str(item[1])
    proto=str(item[2])if len(item)>2 else 'fm'
   except Exception:
    continue
   if base:
    out.append((label,base,proto))
  return out
 def _dm_proto(self,base):
  for label,b,proto in self._dm_sites():
   if b==base:
    return proto
  return 'fm'
 def _dm_paths(self):
  name=(self.cache_name or 'huarui_dm').replace('.json','')+'_dm.json'
  paths=['/storage/emulated/0/Download/cache/'+name,'/sdcard/Download/cache/'+name]
  try:
   paths.append(os.path.join(os.path.dirname(os.path.abspath(__file__)),name))
  except Exception:
   pass
  try:
   paths.append(os.path.join(tempfile.gettempdir(),name))
  except Exception:
   pass
  try:
   paths.append(os.path.join(os.getcwd(),name))
  except Exception:
   pass
  return list(dict.fromkeys(paths))
 def _dm_load_health(self):
  try:
   if getattr(self,'_dm_health_loaded',False):
    return
   self._dm_health_loaded=True
   for path in self._dm_paths():
    try:
     if os.path.exists(path):
      with open(path,encoding='utf-8')as f:
       data=json.load(f)
      if isinstance(data,dict):
       self._dm_health=data
      return
    except Exception:
     pass
  except Exception:
   pass
 def _dm_save_health(self):
  try:
   for path in self._dm_paths():
    try:
     os.makedirs(os.path.dirname(path)or '.',exist_ok=True)
     with open(path,'w',encoding='utf-8')as f:
      json.dump(self._dm_health,f,ensure_ascii=False)
     if os.path.getsize(path)>0:
      return True
    except Exception:
     pass
  except Exception:
   pass
  return False
 def _dm_note(self,base,ok,dt):
  try:
   h=self._dm_health.get(base)
   if not isinstance(h,dict):
    h={}
   if ok:
    h['ok']=int(h.get('ok')or 0)+1
    h['fail']=0
    h['dt']=round((float(h.get('dt')or 0)*2+float(dt or 0))/3.0,2)
    h['cool']=0
   else:
    h['fail']=int(h.get('fail')or 0)+1
    h['ok']=int(h.get('ok')or 0)
    n=min(int(h['fail']),6)
    h['cool']=time.time()+min(self.dm_cooldown*(2**(n-1)),21600)
   self._dm_health[base]=h
  except Exception:
   pass
 def _dm_rank(self,base):
  h=self._dm_health.get(base)or{}
  return float(h.get('ok')or 0)-float(h.get('fail')or 0)*2.0-float(h.get('dt')or 0)/50.0
 def _dm_targets(self):
  self._dm_load_health()
  now=time.time()
  items=[]
  for label,base,proto in self._dm_sites():
   h=self._dm_health.get(base)or{}
   cold=float(h.get('cool')or 0)>now
   items.append((cold,-self._dm_rank(base),label,base,proto))
  items.sort()
  return[(label,base,proto)for _,_,label,base,proto in items]
 @staticmethod
 def _dm_core(pick):
  if not pick:
   return ''
  raw=str(pick.get('name')or '')
  cut=raw.split(' from ')[0]
  return _dm_stem(_dm_norm(cut))
 def _dm_candidates_ddp(self,base,title,episode):
  raw=self._dm_get('%s/api/v2/search/episodes?anime=%s&episode=%s'%(base.rstrip('/'),quote(str(title),safe=''),quote(str(episode),safe='')))
  if not raw:
   return[]
  try:
   obj=json.loads(raw.decode('utf-8','replace'))
  except Exception:
   return[]
  rows=[]
  for anime in(obj.get('animes')or[]):
   if not isinstance(anime,dict):
    continue
   atitle=str(anime.get('animeTitle')or '')
   for ep in(anime.get('episodes')or[]):
    if not isinstance(ep,dict):
     continue
    eid=ep.get('episodeId')
    if not eid:
     continue
    etitle=str(ep.get('episodeTitle')or '')
    rows.append({'name':('%s %s'%(atitle,etitle)).strip(),'url':'%s/api/v2/comment/%s?format=xml'%(base.rstrip('/'),eid)})
  return rows
 def _dm_candidates(self,base,title,episode):
  key='%s|%s|%s'%(base,title,episode)
  hit=self._dm_cache.get(key)
  if hit and time.time()-hit[0]<900:
   return hit[1]
  rows=[]
  if self._dm_proto(base)=='ddp':
   try:
    rows=self._dm_candidates_ddp(base,title,episode)
   except Exception:
    rows=[]
  else:
   raw=self._dm_get('%s%s'%(base.rstrip('/'),self.danmu_api%(quote(str(title),safe=''),episode)))
   if raw:
    try:
     items=json.loads(raw.decode('utf-8','replace'))
    except Exception:
     items=[]
    if isinstance(items,list):
     for item in items:
      if isinstance(item,dict)and item.get('url'):
       rows.append({'name':str(item.get('name')or ''),'url':str(item.get('url'))})
  self._dm_cache[key]=(time.time(),rows)
  if len(self._dm_cache)>200:
   self._dm_cache.clear()
  return rows
 def _dm_sites(self):
  out=[]
  for item in self.danmu_sites or():
   try:
    label,base=str(item[0]),str(item[1])
    proto=str(item[2])if len(item)>2 else 'fm'
   except Exception:
    continue
   if base:
    out.append((label,base,proto))
  return out
 def _dm_proto(self,base):
  for label,b,proto in self._dm_sites():
   if b==base:
    return proto
  return 'fm'
 def _dm_paths(self):
  name=(self.cache_name or 'huarui_dm').replace('.json','')+'_dm.json'
  paths=['/storage/emulated/0/Download/cache/'+name,'/sdcard/Download/cache/'+name]
  try:
   paths.append(os.path.join(os.path.dirname(os.path.abspath(__file__)),name))
  except Exception:
   pass
  try:
   paths.append(os.path.join(tempfile.gettempdir(),name))
  except Exception:
   pass
  try:
   paths.append(os.path.join(os.getcwd(),name))
  except Exception:
   pass
  return list(dict.fromkeys(paths))
 def _dm_load_health(self):
  try:
   if getattr(self,'_dm_health_loaded',False):
    return
   self._dm_health_loaded=True
   for path in self._dm_paths():
    try:
     if os.path.exists(path):
      with open(path,encoding='utf-8')as f:
       data=json.load(f)
      if isinstance(data,dict):
       self._dm_health=data
      return
    except Exception:
     pass
  except Exception:
   pass
 def _dm_save_health(self):
  try:
   for path in self._dm_paths():
    try:
     os.makedirs(os.path.dirname(path)or '.',exist_ok=True)
     with open(path,'w',encoding='utf-8')as f:
      json.dump(self._dm_health,f,ensure_ascii=False)
     if os.path.getsize(path)>0:
      return True
    except Exception:
     pass
  except Exception:
   pass
  return False
 def _dm_note(self,base,ok,dt):
  try:
   h=self._dm_health.get(base)
   if not isinstance(h,dict):
    h={}
   if ok:
    h['ok']=int(h.get('ok')or 0)+1
    h['fail']=0
    h['dt']=round((float(h.get('dt')or 0)*2+float(dt or 0))/3.0,2)
    h['cool']=0
   else:
    h['fail']=int(h.get('fail')or 0)+1
    h['ok']=int(h.get('ok')or 0)
    n=min(int(h['fail']),6)
    h['cool']=time.time()+min(self.dm_cooldown*(2**(n-1)),21600)
   self._dm_health[base]=h
  except Exception:
   pass
 def _dm_rank(self,base):
  h=self._dm_health.get(base)or{}
  return float(h.get('ok')or 0)-float(h.get('fail')or 0)*2.0-float(h.get('dt')or 0)/50.0
 def _dm_targets(self):
  self._dm_load_health()
  now=time.time()
  items=[]
  for label,base,proto in self._dm_sites():
   h=self._dm_health.get(base)or{}
   cold=float(h.get('cool')or 0)>now
   items.append((cold,-self._dm_rank(base),label,base,proto))
  items.sort()
  return[(label,base,proto)for _,_,label,base,proto in items]
 @staticmethod
 def _dm_core(pick):
  if not pick:
   return ''
  raw=str(pick.get('name')or '')
  cut=raw.split(' from ')[0]
  return _dm_stem(_dm_norm(cut))
 def _dm_candidates_ddp(self,base,title,episode):
  raw=self._dm_get('%s/api/v2/search/episodes?anime=%s&episode=%s'%(base.rstrip('/'),quote(str(title),safe=''),quote(str(episode),safe='')))
  if not raw:
   return[]
  try:
   obj=json.loads(raw.decode('utf-8','replace'))
  except Exception:
   return[]
  rows=[]
  for anime in(obj.get('animes')or[]):
   if not isinstance(anime,dict):
    continue
   atitle=str(anime.get('animeTitle')or '')
   for ep in(anime.get('episodes')or[]):
    if not isinstance(ep,dict):
     continue
    eid=ep.get('episodeId')
    if not eid:
     continue
    etitle=str(ep.get('episodeTitle')or '')
    rows.append({'name':('%s %s'%(atitle,etitle)).strip(),'url':'%s/api/v2/comment/%s?format=xml'%(base.rstrip('/'),eid)})
  return rows
 def _dm_candidates(self,base,title,episode):
  key='%s|%s|%s'%(base,title,episode)
  hit=self._dm_cache.get(key)
  if hit and time.time()-hit[0]<900:
   return hit[1]
  rows=[]
  if self._dm_proto(base)=='ddp':
   try:
    rows=self._dm_candidates_ddp(base,title,episode)
   except Exception:
    rows=[]
  else:
   raw=self._dm_get('%s%s'%(base.rstrip('/'),self.danmu_api%(quote(str(title),safe=''),episode)))
   if raw:
    try:
     items=json.loads(raw.decode('utf-8','replace'))
    except Exception:
     items=[]
    if isinstance(items,list):
     for item in items:
      if isinstance(item,dict)and item.get('url'):
       rows.append({'name':str(item.get('name')or ''),'url':str(item.get('url'))})
  self._dm_cache[key]=(time.time(),rows)
  if len(self._dm_cache)>200:
   self._dm_cache.clear()
  return rows
 def _dm_sites(self):
  out=[]
  for item in self.danmu_sites or():
   try:
    label,base=str(item[0]),str(item[1])
    proto=str(item[2])if len(item)>2 else 'fm'
   except Exception:
    continue
   if base:
    out.append((label,base,proto))
  return out
 def _dm_proto(self,base):
  for label,b,proto in self._dm_sites():
   if b==base:
    return proto
  return 'fm'
 def _dm_paths(self):
  name=(self.cache_name or 'huarui_dm').replace('.json','')+'_dm.json'
  paths=['/storage/emulated/0/Download/cache/'+name,'/sdcard/Download/cache/'+name]
  try:
   paths.append(os.path.join(os.path.dirname(os.path.abspath(__file__)),name))
  except Exception:
   pass
  try:
   paths.append(os.path.join(tempfile.gettempdir(),name))
  except Exception:
   pass
  try:
   paths.append(os.path.join(os.getcwd(),name))
  except Exception:
   pass
  return list(dict.fromkeys(paths))
 def _dm_load_health(self):
  try:
   if getattr(self,'_dm_health_loaded',False):
    return
   self._dm_health_loaded=True
   for path in self._dm_paths():
    try:
     if os.path.exists(path):
      with open(path,encoding='utf-8')as f:
       data=json.load(f)
      if isinstance(data,dict):
       self._dm_health=data
      return
    except Exception:
     pass
  except Exception:
   pass
 def _dm_save_health(self):
  try:
   for path in self._dm_paths():
    try:
     os.makedirs(os.path.dirname(path)or '.',exist_ok=True)
     with open(path,'w',encoding='utf-8')as f:
      json.dump(self._dm_health,f,ensure_ascii=False)
     if os.path.getsize(path)>0:
      return True
    except Exception:
     pass
  except Exception:
   pass
  return False
 def _dm_note(self,base,ok,dt):
  try:
   h=self._dm_health.get(base)
   if not isinstance(h,dict):
    h={}
   if ok:
    h['ok']=int(h.get('ok')or 0)+1
    h['fail']=0
    h['dt']=round((float(h.get('dt')or 0)*2+float(dt or 0))/3.0,2)
    h['cool']=0
   else:
    h['fail']=int(h.get('fail')or 0)+1
    h['ok']=int(h.get('ok')or 0)
    n=min(int(h['fail']),6)
    h['cool']=time.time()+min(self.dm_cooldown*(2**(n-1)),21600)
   self._dm_health[base]=h
  except Exception:
   pass
 def _dm_rank(self,base):
  h=self._dm_health.get(base)or{}
  return float(h.get('ok')or 0)-float(h.get('fail')or 0)*2.0-float(h.get('dt')or 0)/50.0
 def _dm_targets(self):
  self._dm_load_health()
  now=time.time()
  items=[]
  for label,base,proto in self._dm_sites():
   h=self._dm_health.get(base)or{}
   cold=float(h.get('cool')or 0)>now
   items.append((cold,-self._dm_rank(base),label,base,proto))
  items.sort()
  return[(label,base,proto)for _,_,label,base,proto in items]
 @staticmethod
 def _dm_core(pick):
  if not pick:
   return ''
  raw=str(pick.get('name')or '')
  cut=raw.split(' from ')[0]
  return _dm_stem(_dm_norm(cut))
 def _dm_candidates_ddp(self,base,title,episode):
  raw=self._dm_get('%s/api/v2/search/episodes?anime=%s&episode=%s'%(base.rstrip('/'),quote(str(title),safe=''),quote(str(episode),safe='')))
  if not raw:
   return[]
  try:
   obj=json.loads(raw.decode('utf-8','replace'))
  except Exception:
   return[]
  rows=[]
  for anime in(obj.get('animes')or[]):
   if not isinstance(anime,dict):
    continue
   atitle=str(anime.get('animeTitle')or '')
   for ep in(anime.get('episodes')or[]):
    if not isinstance(ep,dict):
     continue
    eid=ep.get('episodeId')
    if not eid:
     continue
    etitle=str(ep.get('episodeTitle')or '')
    rows.append({'name':('%s %s'%(atitle,etitle)).strip(),'url':'%s/api/v2/comment/%s?format=xml'%(base.rstrip('/'),eid)})
  return rows
 def _dm_candidates(self,base,title,episode):
  key='%s|%s|%s'%(base,title,episode)
  hit=self._dm_cache.get(key)
  if hit:
   ttl=900 if hit[1]else 60
   if time.time()-hit[0]<ttl:
    return hit[1]
  rows=[]
  if self._dm_proto(base)=='ddp':
   try:
    rows=self._dm_candidates_ddp(base,title,episode)
   except Exception:
    rows=[]
  else:
   raw=self._dm_get('%s%s'%(base.rstrip('/'),self.danmu_api%(quote(str(title),safe=''),episode)))
   if raw:
    try:
     items=json.loads(raw.decode('utf-8','replace'))
    except Exception:
     items=[]
    if isinstance(items,list):
     for item in items:
      if isinstance(item,dict)and item.get('url'):
       rows.append({'name':str(item.get('name')or ''),'url':str(item.get('url'))})
  self._dm_cache[key]=(time.time(),rows)
  if len(self._dm_cache)>200:
   self._dm_cache.clear()
  return rows
 def _dm_pick(self,cands,title,episode,ep_tail,play_url):
  req=_dm_meta(title)
  req['ep']=int(episode or 0)
  req['tail']=str(ep_tail or '').strip()
  srcs=_dm_host_src(play_url)
  items=[]
  maxyear=0
  for item in cands or[]:
   name=str(item.get('name')or '')
   if not name:
    continue
   m=_dm_meta(name)
   items.append((item,m))
   if m['year']>maxyear:
    maxyear=m['year']
  best,best_s=None,-10**9
  loose,loose_s=None,-10**9
  for item,m in items:
   s,ls=_dm_score_cand(m,req,srcs,maxyear)
   if s>best_s:
    best_s,best=s,item
   same_show=bool(req['stem'])and(req['stem']==m['stem']or req['stem']in m['stem']or m['stem']in req['stem'])
   if same_show and ls>loose_s:
    loose_s,loose=ls,item
  if best is not None and best_s>0:
   return best
  if loose is not None and loose_s>0:
   return loose
  return None
 def _dm_fetch(self,url):
  raw=self._dm_get(url)
  if not raw:
   return[]
  text=raw.decode('utf-8','replace')
  rows=[]
  if text.lstrip().startswith('{'):
   try:
    obj=json.loads(text)
   except Exception:
    return[]
   for item in obj.get('comments')or[]:
    try:
     parts=str(item.get('p')or '').split(',')
     t=float(parts[0])
     mode=int(parts[1])if len(parts)>1 else 1
     color=int(parts[2])if len(parts)>2 else 16777215
     body=str(item.get('m')or '')
    except Exception:
     continue
    if mode not in(1,4,5):
     mode=1
    if body:
     rows.append({'t':t,'mode':mode,'color':color,'text':body})
   return rows
  for m in _DM_ITEM.finditer(text):
   try:
    parts=(m.group(1)or '').split(',')
    t=float(parts[0])
    mode=int(parts[1])if len(parts)>1 else 1
    color=int(parts[3])if len(parts)>3 else 16777215
    body=html.unescape(re.sub(r'<[^>]+>','',m.group(2)or '')).strip()
   except Exception:
    continue
   if mode not in(1,4,5):
    mode=1
   if body:
    rows.append({'t':t,'mode':mode,'color':color,'text':body})
  return rows
 def _dm_rows(self,title,episode,ep_tail,play_url):
  srcs=_dm_host_src(play_url)
  key='%s|%s|%s|%s'%(title,episode,ep_tail or '',','.join(sorted(srcs)))
  hit=self._dm_rows_cache.get(key)
  if hit:
   ttl=1800 if hit[1]else 180
   if time.time()-hit[0]<ttl:
    return hit[1]
  results=[]
  lock=threading.Lock()
  def worker(label,base):
   t0=time.time()
   rows,pick=[],None
   try:
    cands=self._dm_candidates(base,title,episode)
    if cands:
     pick=self._dm_pick(cands,title,episode,ep_tail,play_url)
     if pick:
      rows=self._dm_fetch(pick['url'])or[]
   except Exception:
    rows=[]
   with lock:
    results.append({'label':label,'base':base,'rows':rows,'pick':pick,'dt':round(time.time()-t0,2)})
  for label,base,proto in self._dm_targets():
   try:
    threading.Thread(target=worker,args=(label,base),daemon=True).start()
   except Exception:
    pass
  deadline=time.time()+self.dm_race
  while time.time()<deadline:
   with lock:
    if any(r['rows']for r in results):
     break
   time.sleep(0.05)
  with lock:
   got=[r for r in results if r['rows']]
  if got:
   top=max(got,key=lambda r:len(r['rows']))
   if len(top['rows'])<self.dm_min_rows:
    end=min(deadline,time.time()+self.dm_wait_more)
    while time.time()<end:
     time.sleep(0.08)
  with lock:
   got=[r for r in results if r['rows']]
   allr=list(results)
  for r in allr:
   self._dm_note(r['base'],bool(r['rows']),r['dt'])
  if not got:
   self._dm_rows_cache[key]=(time.time(),[])
   return[]
  got.sort(key=lambda r:(-len(r['rows']),-self._dm_rank(r['base'])))
  best=got[0]
  rows=list(best['rows'])
  core=self._dm_core(best.get('pick'))
  seen=set((round(float(x.get('t')or 0),2),x.get('text')or '')for x in rows)
  for r in got[1:]:
   if core and self._dm_core(r.get('pick'))==core:
    for x in r['rows']:
     k=(round(float(x.get('t')or 0),2),x.get('text')or '')
     if k in seen:
      continue
     seen.add(k)
     rows.append(x)
  rows.sort(key=lambda x:float(x.get('t')or 0))
  self._dm_rows_cache[key]=(time.time(),rows)
  self._dm_save_health()
  return rows
 def danmakuContent(self,token,play_url=''):
  meta=self._ep_meta.get(token)
  if not meta or not meta[0]:
   return{}
  vod_name=meta[0]
  episode=meta[1]
  ep_tail=meta[2]if len(meta)>2 else ''
  port=_dm_start_server(self)
  if not port:
   return{}
  _DM_SEQ[0]+=1
  key='t%d_%d'%(int(time.time()),_DM_SEQ[0])
  _DM_PENDING[key]=(vod_name,episode,ep_tail,play_url)
  while len(_DM_PENDING)>64:
   _DM_PENDING.pop(list(_DM_PENDING.keys())[0],None)
  while len(_DM_ROWS)>64:
   _DM_ROWS.pop(list(_DM_ROWS.keys())[0],None)
  query=urlencode({'t':key,'fmt':'xml','_n':'%d%04x'%(int(time.time()*1000),random.randint(0,0xffff))})
  return{'danmaku':[{'name':'开心果弹幕','url':'http://127.0.0.1:%d/dm?%s'%(port,query)}]}
 def _dm_prefetch(self,token):
  meta=self._ep_meta.get(token)
  if not meta or not meta[0]:
   return
  try:
   self._dm_rows(meta[0],meta[1],meta[2]if len(meta)>2 else '','')
  except Exception:
   pass
 def _parse_request_url(self,parse_id,api_token,token):
  base=self.parse_api
  if parse_id:
   base=re.sub(r'parsesId=\d+','parsesId=%d'%parse_id,base)
  return '%s%s&videoUrl=%s'%(base,api_token,quote(str(token),safe=''))
 def _race_parse(self,token,api_token,ids=None):
  deadline=time.time()+self.parse_deadline
  ids=list(ids if ids else self.parse_ids)[:4]
  results=[]
  done=set()
  lock=threading.Lock()
  def worker(pid):
   try:
    _worker_body(pid)
   finally:
    with lock:
     done.add(ids.index(pid))
  def _worker_body(pid):
   left=deadline-time.time()
   if left<=0.5:
    return
   url=self._parse_request_url(pid,api_token,token)
   try:
    data=self._fetch_json(url,timeout=min(self.parse_timeout,max(1.0,left)))
   except Exception:
    return
   if not isinstance(data,dict)or not data:
    return
   raw=''
   for key in('url','playUrl','link'):
    raw=str(data.get(key)or '')
    if raw:
     break
   if not raw and isinstance(data.get('data'),dict):
    inner=data.get('data')or{}
    for key in('url','playUrl','link'):
     raw=str(inner.get(key)or '')
     if raw:
      break
   if raw:
    real=self.common_decrypt(raw)
    if real and self.is_valid_url(real)and real!=token:
     with lock:
      results.append((0,ids.index(pid),real))
     return
    if self.is_valid_url(raw)and 'baidu.con' not in raw:
     with lock:
      results.append((0,ids.index(pid),raw))
     return
    return
   msg=str(data.get('msg')or '')
   if not msg and isinstance(data.get('data'),dict):
    msg=str((data.get('data')or{}).get('msg')or '')
   if '登录' in msg or 'token' in msg.lower():
    with lock:
     results.append((1,ids.index(pid),None))
  for pid in ids:
   thread=threading.Thread(target=worker,args=(pid,))
   thread.daemon=True
   try:
    thread.start()
   except Exception:
    pass
  while time.time()<deadline:
   with lock:
    ok=[r for r in results if r[0]==0]
    need=[r for r in results if r[0]==1]
   if ok:
    ok.sort(key=lambda r:r[1])
    return ok[0][2],False
   if need:
    stop=min(deadline,time.time()+1.5)
    while time.time()<stop:
     time.sleep(0.05)
     with lock:
      ok=[r for r in results if r[0]==0]
     if ok:
      ok.sort(key=lambda r:r[1])
      return ok[0][2],False
    return None,True
   with lock:
    finished=len(done)>=len(ids)
   if finished:
    return None,False
   time.sleep(0.05)
  return None,False
 def parse_play_url(self,token):
  cached=self._play_cache.get(token)
  if cached and cached[0]>time.time():
   return cached[1]
  if self._fail_cache.get(token,0)>time.time():
   return None
  for _ in range(2):
   api_token=self._get_token()
   if not api_token:
    break
   try:
    url,need_login=self._race_parse(token,api_token)
   except Exception:
    url,need_login=None,False
   if need_login:
    self._token,self._token_time='',0
    continue
   if url:
    self._play_cache[token]=(time.time()+3600,url)
    return url
   break
  self._fail_cache[token]=time.time()+self.parse_fail_ttl
  return None
 def common_decrypt(self,dat_vurl):
  if re.match(r'^https?://baidu\.con/',dat_vurl,re.I):
   if dat_vurl.count(':')>2:
    result=self.ui9_decode(dat_vurl)
    if result:
     return result
   result=self.decode(dat_vurl)
   if result and self.is_valid_url(result):
    return result
   if result:
    result=self.ld_xor(result)
    if result:
     return result
   result=self.ld_xor(dat_vurl)
   if result:
    return result
   result=self.yd_xor(dat_vurl)
   if result:
    return result
  elif 'https://vod.baidu.com/' in dat_vurl:
   result=self.ld_xor(dat_vurl)
   if result:
    return result
  elif '6max.con' in dat_vurl:
   result=self.yd2(dat_vurl)
   if result:
    return result
  elif 'lvDou+' in dat_vurl or 'lvdou+' in dat_vurl:
   result=DecryptShijie.decrypt(dat_vurl)
   if result:
    return result
  elif dat_vurl.startswith('https://vod-parses.baidu.com/'):
   result=self.ui8(dat_vurl)
   if result:
    return result
  return None
 def ui9_decode(self,input_str):
  try:
   cleaned_input=re.sub(r'https://baidu\.con/|lvDou\+','',input_str)
   if cleaned_input.count(':')<2:
    return None
   parts=cleaned_input.split(':',3)
   if len(parts)<4:
    return None
   _,key,iv,data_part=parts
   cipher=AES.new(key.encode(),AES.MODE_CBC,iv.encode())
   decrypted=unpad(cipher.decrypt(base64.b64decode(data_part)),AES.block_size)
   return decrypted.decode()
  except Exception:
   return None
 def decode(self,d):
  original_d=d
  try:
   while re.match(r'^https?://baidu\.con/',d,re.I):
    data=re.sub(r'^https?://baidu\.con/','',d,flags=re.I)
    if len(data)<16:
     return None
    key=data[:16].encode()
    encrypted_data=data[16:]
    cipher=AES.new(key,AES.MODE_CBC,key)
    decrypted=unpad(cipher.decrypt(base64.b64decode(encrypted_data)),AES.block_size)
    d=decrypted.decode()
   return d if d!=original_d else None
  except Exception:
   return None
 def ld_xor(self,d):
  if not d:
   return None
  original_d=d
  try:
   if 'https://baidu.con/' in d or 'https://vod.baidu.com/' in d or d.startswith('2423'):
    d=d.replace('https://baidu.con/','').replace('https://vod.baidu.com/','')
    if d.startswith('2423'):
     d=d[6:]
    substring=str(int(time.time()))[:8]
    decoded=base64.b64decode(d)
    sb=''
    length=len(substring)
    for i in range(len(decoded)):
     sb+=chr(decoded[i]^ord(substring[i%length]))
    d=base64.b64decode(sb).decode()
   return d if d!=original_d else None
  except Exception:
   return None
 def yd_xor(self,d):
  if not d or 'baidu.con/' not in d:
   return None
  try:
   parts=d.split('baidu.con/',1)
   if len(parts)<2:
    return None
   decoded=base64.b64decode(parts[1])
   split_parts=decoded.split(b'|',1)
   if len(split_parts)!=2:
    return None
   str2,str3=split_parts
   key='k3yM@$k2024'
   key_length=len(key)
   sb2=''
   for i in range(len(str2)):
    sb2+=chr(str2[i]^ord(key[i%key_length]))
   sb3=''
   sb2_length=len(sb2)
   if sb2_length==0:
    return None
   for i2 in range(len(str3)):
    pos1=(i2+5)%sb2_length
    pos2=i2%sb2_length
    xor_value=(ord(sb2[pos1])+ord(sb2[pos2]))%256
    sb3+=chr(str3[i2]^xor_value)
   return sb3
  except Exception:
   return None
 def yd2(self,d):
  if not d or '6max.con' not in d:
   return None
  try:
   data=d.replace('https://6max.con/','')
   if len(data)<16:
    return None
   key=data[:16][::-1]
   encrypted_data=data[16:]
   cipher=AES.new(key.encode(),AES.MODE_CBC,key.encode())
   decrypted=unpad(cipher.decrypt(base64.b64decode(encrypted_data)),AES.block_size)
   return decrypted.decode()
  except Exception:
   return None
 def ui8_key(self,data):
  def remove_padding(data_bytes):
   if len(data_bytes)>10 and data_bytes[0:2]==b'\x00\x02':
    separator_index=-1
    for i in range(2,len(data_bytes)):
     if data_bytes[i]==0x00:
      separator_index=i
      break
    if separator_index!=-1 and separator_index>=10:
     return data_bytes[separator_index+1:]
   if len(data_bytes)>10 and data_bytes[0:2]==b'\x00\x01':
    separator_index=data_bytes.find(b'\x00',2)
    if separator_index!=-1:
     return data_bytes[separator_index+1:]
   leading_zeros=0
   for i,byte in enumerate(data_bytes):
    if byte==0x00:
     leading_zeros+=1
    else:
     break
   if 4<leading_zeros<len(data_bytes)-4:
    return data_bytes[leading_zeros:]
   return data_bytes
  try:
   ciphertext=base64.b64decode(data)
   e=65537
   key_size=256
   n=21079562076490917015219587480852512299132282846588972509613626067512096161389328018952967457235862130835563213420479656634103575049300097161679204081658154497272581125245352803881834652019229809107820308002912749854520391970510245623300240009991722378306164668314002824501199929254049911331868110702469664803250702178374575823923934377743766444104491434605938939890181211241005585699358654598872394352374955459144334648826707577459995980217087014729507004998084715621911009102107688390105352539795259098849457413742825469024104523030276553490595865329453646012415093918163886593950079624681378051572920908409755103897
   if len(ciphertext)>key_size:
    raise ValueError
   data_int=bytes_to_long(ciphertext)
   if data_int>=n:
    raise ValueError
   result_bytes=long_to_bytes(pow(data_int,e,n))
   if len(result_bytes)<key_size:
    result_bytes=b'\x00'*(key_size-len(result_bytes))+result_bytes
   cleaned_bytes=remove_padding(result_bytes)
   try:
    return cleaned_bytes.decode('utf-8')
   except UnicodeDecodeError:
    printable_bytes=bytes(b for b in cleaned_bytes if 32<=b<=126)
    if printable_bytes:
     try:
      return printable_bytes.decode('utf-8')
     except UnicodeDecodeError:
      return None
    return None
  except Exception:
   raise ValueError
 def ui8(self,data):
  try:
   if not data:
    return None
   processed=data.replace('https://vod-parses.baidu.com/','').replace('"','')
   parts=processed.split('81238',1)
   if len(parts)<2 or not parts[1]:
    return None
   aes_encrypted_part=parts[0]
   rsa_encrypted_part=parts[1]
   aes_key_iv=(self.ui8_key(rsa_encrypted_part)or '').split('|',1)
   if len(aes_key_iv)<2:
    return None
   aes_key=aes_key_iv[0].encode('utf-8')
   aes_iv=aes_key_iv[1].encode('utf-8')
   if len(aes_key)!=16 or len(aes_iv)!=16:
    raise ValueError
   cipher=AES.new(aes_key,AES.MODE_CBC,aes_iv)
   decrypted=unpad(cipher.decrypt(base64.b64decode(aes_encrypted_part)),AES.block_size).decode('utf-8')
   return decrypted.strip('"')
  except Exception:
   return None
 @staticmethod
 def is_valid_url(url):
  if not url or url=='null':
   return False
  return re.match(r'https?://.*',url,re.I)is not None
 def getName(self):
  return '花蕊～开心果'
 def isVideoFormat(self,url):
  pass
 def manualVideoCheck(self):
  pass
 def destroy(self):
  pass
