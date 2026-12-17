"""Fixed HTTPS Bot API transport; no secrets or untrusted URLs in logs."""
import hashlib,json,re,secrets
from pathlib import Path
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler
from urllib.error import HTTPError,URLError
from .backup import CHUNK_BYTES

class TransportError(RuntimeError):
    def __init__(self,code,retryable=False,uncertain=False,delay=60):
        super().__init__(code)
        self.code=code;self.retryable=retryable;self.uncertain=uncertain;self.delay=delay

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def validate_destination(token,chat):
    if not isinstance(token,str) or not re.fullmatch(r"[0-9]{5,20}:[A-Za-z0-9_-]{20,128}",token):
        raise ValueError("invalid Telegram token")
    if type(chat) is not int or not 0<chat<2**52:
        raise ValueError("positive private chat id required")

class Telegram:
    def __init__(self,token,chat):
        validate_destination(token,chat)
        self.token=token;self.chat=chat
        self.opener=build_opener(ProxyHandler({}),NoRedirect())
    def call(self,method,fields,*,document=None,mutating=False):
        if method not in ("getChat","getFile","sendMessage","sendDocument"):
            raise ValueError("invalid Bot API method")
        if document is None:
            data=json.dumps(fields).encode()
            headers={"Content-Type":"application/json"}
        else:
            p=Path(document)
            if p.is_symlink() or not p.is_file() or not 0<p.stat().st_size<=CHUNK_BYTES or not re.fullmatch(r"part-[0-9]{4}\.bin|parts\.json",p.name):
                raise ValueError("invalid Telegram backup part")
            boundary="masi"+secrets.token_hex(20)
            data=b""
            for k,v in fields.items():
                data+=(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").encode()
            data+=(f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{p.name}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode()+p.read_bytes()+f"\r\n--{boundary}--\r\n".encode()
            headers={"Content-Type":"multipart/form-data; boundary="+boundary}
        url="https://api.telegram.org/bot"+self.token+"/"+method
        try:
            with self.opener.open(Request(url,data=data,headers=headers),timeout=45) as response:
                raw=response.read(1024*1024+1)
        except HTTPError as exc:
            try:
                raw=exc.read(1024*1024)
                body=json.loads(raw)
                if body.get("ok") is False and body.get("error_code")==429:
                    delay=body.get("parameters",{}).get("retry_after",60)
                    raise TransportError("telegram_rate_limited",True,False,max(60,min(3600,int(delay))))
                if body.get("ok") is False and exc.code in (400,401,403,404):
                    raise TransportError("telegram_rejected")
            except TransportError:
                raise
            except Exception:
                pass
            raise TransportError("telegram_http_failure",not mutating,mutating) from None
        except (OSError,URLError,TimeoutError):
            raise TransportError("telegram_unreachable",not mutating,mutating) from None
        try:
            body=json.loads(raw)
            if len(raw)>1024*1024 or body.get("ok") is not True:
                raise ValueError
            if not isinstance(body.get("result"),dict):
                raise ValueError
            return body["result"]
        except (ValueError,TypeError,KeyError,AttributeError):
            raise TransportError("telegram_invalid_response",not mutating,mutating) from None
    def check_private(self):
        chat=self.call("getChat",{"chat_id":self.chat})
        if chat.get("type")!="private" or chat.get("id")!=self.chat:
            raise TransportError("telegram_destination_not_private")
    def message(self,text):
        r=self.call("sendMessage",{"chat_id":self.chat,"text":text},mutating=True)
        if r.get("chat",{}).get("type")!="private" or r.get("chat",{}).get("id")!=self.chat:
            raise TransportError("telegram_destination_uncertain",False,True)
    def send(self,path,caption):
        r=self.call("sendDocument",{"chat_id":self.chat,"caption":caption},document=path,mutating=True)
        if r.get("chat",{}).get("type")!="private" or r.get("chat",{}).get("id")!=self.chat:
            raise TransportError("telegram_destination_uncertain",False,True)
        doc=r.get("document",{})
        if not isinstance(doc.get("file_id"),str) or not doc["file_id"] or doc.get("file_size")!=Path(path).stat().st_size:
            raise TransportError("telegram_document_uncertain",False,True)
        return doc["file_id"]
    def verify(self,file_id,expected_bytes,expected_hash):
        info=self.call("getFile",{"file_id":file_id})
        path=info.get("file_path","")
        if not isinstance(path,str) or not re.fullmatch(r"[A-Za-z0-9_./-]+",path) or ".." in path.split("/") or path.startswith("/") or not 0<expected_bytes<=CHUNK_BYTES:
            raise TransportError("telegram_file_path_invalid")
        try:
            with self.opener.open("https://api.telegram.org/file/bot"+self.token+"/"+path,timeout=45) as r:
                body=r.read(expected_bytes+1)
        except (OSError,URLError,TimeoutError):
            raise TransportError("telegram_download_failed",True) from None
        if len(body)!=expected_bytes or hashlib.sha256(body).hexdigest()!=expected_hash:
            raise TransportError("telegram_download_checksum_mismatch")
