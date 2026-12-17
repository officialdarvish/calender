"""Decode and re-encode private screenshots; never serve original uploaded bytes."""
import base64
import binascii
from io import BytesIO

from PIL import Image, ImageOps

MAX_BYTES=512*1024
MAX_B64=4*((MAX_BYTES+2)//3)
MAX_PIXELS=4_000_000
TYPES={'JPEG':'image/jpeg','PNG':'image/png','WEBP':'image/webp'}
EXTENSIONS={'image/jpeg':'jpg','image/png':'png','image/webp':'webp'}


def normalize(item):
    if (not isinstance(item,dict) or set(item)!={'data'}
            or not isinstance(item['data'],str) or not 1<=len(item['data'])<=MAX_B64):
        raise ValueError('invalid_support_attachment')
    try:
        raw=base64.b64decode(item['data'],validate=True)
        if not 1<=len(raw)<=MAX_BYTES:
            raise ValueError
        with Image.open(BytesIO(raw),formats=tuple(TYPES)) as image:
            fmt=image.format
            w,h=image.size
            if (fmt not in TYPES or not 1<=w<=4096 or not 1<=h<=4096
                    or w*h>MAX_PIXELS or getattr(image,'is_animated',False)):
                raise ValueError
            image.load()
            image=ImageOps.exif_transpose(image)
            mode='RGBA' if fmt!='JPEG' and ('A' in image.getbands() or 'transparency' in image.info) else 'RGB'
            converted=image.convert(mode)
            converted.info.clear()
            out=BytesIO()
            converted.save(out,format=fmt)
        clean=out.getvalue()
        if not 1<=len(clean)<=MAX_BYTES:
            raise ValueError
        return TYPES[fmt],clean
    except (ValueError,TypeError,OSError,Image.DecompressionBombError,binascii.Error) as exc:
        raise ValueError('invalid_support_attachment') from exc
