from PIL import Image,ImageDraw,ImageFont
from functools import lru_cache
from pathlib import Path
from io import BytesIO
import math,os
NAVY='#163750';BLUE='#186597';TEAL='#008781';GOLD='#E5A542';PALE='#E6EFF4'
from exhibits import Exhibits
class Figure(Exhibits):
    def __init__(self,font=None):
        self.font=font or os.getenv('ASCEND_FONT') or next((p for p in [
        '/System/Library/Fonts/STHeiti Light.ttc','/System/Library/Fonts/PingFang.ttc',
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc','/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
        'C:/Windows/Fonts/msyh.ttc'] if Path(p).exists()),None)
        if not self.font:raise ValueError('Set ASCEND_FONT to an installed CJK .ttf/.ttc/.otf font')
    def start(self,height):
        self.im=Image.new('RGB',(1500,height),'white')
        self.pen=ImageDraw.Draw(self.im)
    def text(self,x,y,s,size=30,anchor='lm',color=NAVY,width=None):
        font=self.face(size)
        while width and font.getlength(s)>width and size>20:
            size-=1;font=self.face(size)
        if width and font.getlength(s)>width:
            while s and font.getlength(s+'…')>width:s=s[:-1]
            s+='…'
        self.pen.text((x,y),s,font=font,anchor=anchor,fill=color)
    @lru_cache(None)
    def face(self,n):return ImageFont.truetype(self.font,n)
    def finish(self):
        f=BytesIO();self.im.save(f,'PNG');f.seek(0);return f
