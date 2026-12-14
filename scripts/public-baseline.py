"""Read-only public HTTP observations; never use credentials or mutate the live site."""
import json,re,ssl,urllib.request,urllib.error,xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urlsplit

class Meta(HTMLParser):
    def __init__(self):super().__init__();self.canonical=None;self.robots=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="link" and a.get("rel")=="canonical":self.canonical=a.get("href")
        if tag=="meta" and a.get("name")=="robots":self.robots=a.get("content")

def probe(url):
    try:
        req=urllib.request.Request(url,headers={"User-Agent":"Masi-English-ReadOnly-Audit/1"})
        with urllib.request.urlopen(req,timeout=12,context=ssl.create_default_context()) as r:
            raw=r.read(1024*1024+1)
            item={"url":url,"status":r.status,"final_url":r.geturl(),"bytes_sampled":len(raw),"robots_header":r.headers.get("X-Robots-Tag"),"cache_control":r.headers.get("Cache-Control"),"server":r.headers.get("Server")}
            if "html" in r.headers.get("Content-Type",""):
                meta=Meta();meta.feed(raw.decode("utf-8","replace"));item.update(canonical=meta.canonical,robots=meta.robots)
            return item,raw
    except urllib.error.HTTPError as e:return {"url":url,"status":e.code},b""
    except (OSError,urllib.error.URLError,ValueError) as e:return {"url":url,"status":None,"error":type(e).__name__},b""

def main():
    urls=["https://masienglish.ir/","https://panel.masienglish.ir/","https://masienglish.ir/robots.txt","https://masienglish.ir/sitemap.xml"]
    rows=[];sitemap=[]
    for url in urls:
        row,body=probe(url);rows.append(row)
        if url.endswith("/sitemap.xml") and row["status"]==200:
            try:
                sitemap=[e.text for e in ET.fromstring(body).iter() if e.tag.split("}")[-1]=="loc" and e.text]
            except ET.ParseError:row["sitemap_error"]="invalid XML"
    for url in sorted(set(sitemap))[:100]:
        parts=urlsplit(url)
        if parts.scheme=="https" and parts.hostname=="masienglish.ir" and not parts.username and not parts.password and not parts.query and not parts.fragment:
            if url not in urls:rows.append(probe(url)[0])
    result={"scope":"public read-only GET; no authenticated panel, no PageSpeed scores","rows":rows,"sitemap_urls":sitemap}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    open("public-baseline.json","w").write(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=="__main__":main()
