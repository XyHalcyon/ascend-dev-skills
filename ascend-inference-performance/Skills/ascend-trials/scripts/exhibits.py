"""Reference-style exhibits. Only metric records enter these renderers."""
import math,os,re
from PIL import Image,ImageDraw,ImageFont
from pathlib import Path

INK='#14334B'; GRAY='#50677B'; BLUE='#186494'; TEAL='#008581'; RED='#CC5B33'

class Exhibits:
    def canvas(self,w,h,bg='white'):
        self.im=Image.new('RGB',(w,h),bg)
        self.pen=ImageDraw.Draw(self.im)
    def label(self,x,y,s,size=30,color=INK,anchor='lm',width=None):
        self.text(x,y,str(s),size,anchor,color,width)
    def box(self,x,y,w,h,color):
        if w>0:self.pen.rectangle((x,y,x+w,y+h),fill=color)

    def ranking(self,panels):
        if not 1<=len(panels)<=2:raise ValueError('split rankings by pair')
        from association import rank_unit
        unit=rank_unit(panels)
        columns=len(panels)
        self.canvas(1560,88+71*max(len(rows[:8]) for _,_,rows in panels))
        cap=max(40,10*math.ceil(max(r['share'] for _,_,rows in panels for r in rows)*10))
        for i,(name,scope,rows) in enumerate(panels):
            x=i*792;wide=columns==1
            self.label(x+3,36,name,37,width=485 if not wide else 1100)
            self.label(x+(1538 if wide else 746),36,scope,29,GRAY,'rm',235)
            for j,r in enumerate(sorted(rows,key=lambda v:-v['ms'])[:8]):
                y=105+j*71
                op=r['op']
                left,width,seconds,percent=(430,706,1345,1538) if wide else (242,243,607,748)
                self.label(x+3,y,op,30,width=left-9)
                self.box(x+left,y-17,width,34,'#E9EFF3')
                self.box(x+left,y-17,width*round(r['share']*100,2)/cap,34,[BLUE,TEAL][i])
                self.label(x+seconds,y,(f"{r['ms']/1000:.3g} s" if unit=='s' else f"{r['ms']:.3g} ms"),28,INK,'rm',seconds-left-width-4)
                self.label(x+percent,y,f"{r['share']:.2%}",29,INK,'rm',percent-seconds-5)
        return self.finish()

    def replay(self,rows,peak,unit):
        if not rows or peak<=0:raise ValueError('need matched replay and per-device specification')
        y=104;lines=[]
        for r in rows:
            if lines and r['group']!=lines[-1][1]['group']:y+=12
            lines.append((y,r));y+=68
        bottom=y-36
        self.canvas(1560,bottom+46)
        for x,color,label in [(12,TEAL,'独立回放'),(285,BLUE,'业务折算')]:
            self.box(x,21,34,22,color);self.label(x+48,32,label)
        self.box(582,13,5,39,RED)
        self.label(604,32,f'单卡参考峰值 {peak:g} {unit}',31,width=650)
        self.label(1515,32,'单位：'+unit,29,GRAY,'rm')
        scale=966.32/peak
        step=10**math.floor(math.log10(peak/3))
        step*=next(k for k in (1,2,2.5,5,10) if peak/(step*k)<=5)
        for i in range(math.ceil(peak/step)):
            v=step*i
            if v>peak*.91:break
            x=447+v*scale
            self.box(x,76,2,bottom-76,'#CEDCE7')
            self.label(x,bottom+24,f'{v:g}',27,GRAY,'mm')
        for y,r in lines:
            same=[t for t in rows if t['name']==r['name']]
            label=r['name']
            if len(same)>1:
                label=str(r['group'])+' · '+label
                matches=[j for j,t in enumerate(rows) if t['group']==r['group'] and t['name']==r['name']]
                if len(matches)>1:label+=' #'+str(next(i for i,t in enumerate(rows,1) if t is r))
            self.label(6,y,label,30,width=430)
            for yy,v,color in [(y-14,r['replay'],TEAL),(y+14,r['business'],BLUE)]:
                if v>peak*1.001 or v<=0:raise ValueError('check effective throughput')
                length=round(v,1)*scale if peak>=100 else v*scale
                self.box(447,yy-10,length,20,color)
                label=f'{v:.1f}' if peak>=10 else f'{v:.3g}'
                end=447+length;inside=end+24+self.face(26).getlength(label)>1408
                if not inside:self.box(end+6,yy-12,9+self.face(26).getlength(label),25,'white')
                self.label(end-10 if inside else end+15,yy,label,26,'white' if inside else color,'rm' if inside else 'lm')
        self.box(447+peak*scale,76,3,bottom-76,RED)
        self.label(447+peak*scale,bottom+24,f'{peak:g}',27,RED,'mm')
        return self.finish()

    def formula(self,lines):
        def font(n,italic=False):
            options=[os.getenv('ASCEND_MATH_ITALIC' if italic else 'ASCEND_MATH'),
                '/System/Library/Fonts/Supplemental/Times New Roman'+(' Italic' if italic else '')+'.ttf',
                'C:/Windows/Fonts/times'+('i' if italic else '')+'.ttf']
            options+=['/usr/share/fonts/truetype/'+p+('-Italic' if italic else '-Regular')+'.ttf' for p in ['liberation2/LiberationSerif','liberation/LiberationSerif']]
            return ImageFont.truetype(next((p for p in options if p and Path(p).exists()),self.font),n)
        self.canvas(2800,144*len(lines),'#F2F7FA')
        for i,(title,expr) in enumerate(lines):
            if expr.count('=')>1:
                expr=re.sub(r'\s{3,}(?=[^\s=]+\s*=)', ' ,   ', expr)
            y=95+i*144-(4 if i else 0)
            if i:self.pen.line((45,i*144,2755,i*144),fill='#CCDFE6',width=3)
            self.pen.rounded_rectangle((0,y-51,12,y+9),radius=5,fill='#007B78')
            self.label(51,y,title,53,'#007B78','ls',350)
            for size in range(86,53,-2):
                runs=[];x=437
                def word(v,f,dy=0,col='#103F5A'):
                    nonlocal x
                    runs.append((x,y+dy,v,f,col));x+=f.getlength(v)
                for token in expr.split():
                    if token in (',','，'):
                        x+=30;word(',',font(size-6),-3,'#007B78');x+=44
                    elif token in ('+','=','×','−','(',')'):
                        x+=24;word(token,font(size-6),-3,'#007B78');x+=24
                    elif '_' in token:
                        a,b=token.split('_',1)
                        word(a,font(size,True));x+=3;word(b,font(round(size*.64)),18,'#134D67');x+=9
                    else:word(token,font(size,token.isalpha()));x+=6
                if x<=2755:break
            else:raise ValueError('split long equations into additional rows')
            for x1,y1,v,f,col in runs:self.pen.text((x1,y1),v,font=f,anchor='ls',fill=col)
        return self.finish()

    def request_mix(self,rows,labels,focus):
        colors=['#EDA942',BLUE,TEAL,'#82639C','#80B6D5','#465663',RED,'#9c7155','#7b985e','#51538c']
        if not 0<=focus<len(labels)<=len(colors):raise ValueError('group secondary stages')
        self.canvas(3120,232+148*len(rows))
        edges=[12+3100*i/len(labels) for i in range(len(labels)+1)]
        for i,(label,col) in enumerate(zip(labels,colors)):
            x=edges[i];self.box(x,36,48,42,col);self.label(x+66,58,label,56,width=edges[i+1]-x-74)
        limit=max(sum(v) for _,v in rows)
        if not limit>0:raise ValueError('positive request duration required')
        display='秒'
        if limit<1:
            rows=[(key,[x*1000 for x in seq]) for key,seq in rows]
            display='毫秒';limit*=1000
        step=10**math.floor(math.log10(limit/6))
        step*=next(k for k in (1,1.5,2,2.5,3,4,5,6,8,10) if limit<=step*k*6)
        scale=2246.4/(step*6);bottom=135+148*len(rows)
        for j in range(7):
            x=446+j*step*scale
            self.pen.line((x,135,x,bottom),fill='#DCE6EC',width=2)
            self.label(x,bottom+47,f'{j*step:g}',52,GRAY,'mm')
        self.label(2790,bottom+47,display,52,GRAY)
        for i,(name,v) in enumerate(rows):
            y=204+148*i;x=446
            if len(v)!=len(labels) or min(v)<-1e-6:raise ValueError('invalid stage split')
            self.label(10,y,name,62,width=420)
            for amount,color in zip(v,colors):
                right=x+scale*amount
                if amount>0:self.box(round(x),y-46,max(1,round(right)-round(x)-1),92,color)
                x=right
            pct=f'{v[focus]/sum(v):.1%}' if v[focus]>0 and sum(v)>0 else ''
            if pct and scale*v[focus]>self.face(62).getlength(pct)+20:
                self.label(446+(sum(v[:focus])+v[focus]/2)*scale,y,pct,62,'white','mm')
                pct=''
            self.label(x+26,y,(pct+'  ' if pct else '')+f'{sum(v):.2f} '+display,60,width=3080-x)
        return self.finish()

    def key(self,x,y,color,label,width=300):
        self.box(x,y-11,34,22,color)
        self.label(x+48,y,label,30,width=width-52)

    def versions(self,rows,versions,metric):
        self.canvas(1560,88+110*len(rows))
        colors=['#CEDCE7',TEAL] if len(versions)==2 else [TEAL] if len(versions)==1 else (_ for _ in ()).throw(ValueError('split series'))
        for i,v in enumerate(versions):self.key(345+295*i,34,colors[i],v,295)
        self.label(1510,34,metric,29,GRAY,'rm')
        scale=1000/max(max(v) for _,v in rows)
        for i,(name,values) in enumerate(rows):
            self.label(10,118+i*110,name,32,width=285)
            for j,v in enumerate(values):
                y=80+i*110+j*43+(21 if len(values)==1 else 0)
                self.box(310,y,v*scale,33,colors[j])
                self.label(330+v*scale,y+17,f'{v:.2f}',30)
        return self.finish()

    def pipeline(self,steps):
        if not 2<=len(steps)<=6:raise ValueError('group workflow into two to six major phases')
        n=len(steps);pitch=1590/n;w=pitch-48
        self.canvas(1560,450)
        for i,(location,title,items,host) in enumerate(steps):
            x=8+i*pitch;middle=x+w/2
            if not i or steps[i-1][0]!=location:
                j=i+1
                while j<n and steps[j][0]==location:j+=1
                self.label(middle+(j-i-1)*pitch/2,48,location,33,GRAY,'mm',pitch*(j-i)-12)
            self.box(x,96,w,79,TEAL if host else BLUE)
            self.box(x,175,w,246,'#EAF4F4' if host else '#E9EFF3')
            self.label(middle,136,title,34,'white','mm',w-10)
            for k,v in enumerate(items):
                self.label(middle,297+(k-(len(items)-1)/2)*73,v,29,INK,'mm',w-8)
            if i<n-1:
                a=x+w
                self.box(a+2,258,24,4,GRAY)
                self.pen.polygon([(a+24,248),(a+43,260),(a+24,272)],fill=GRAY)
        return self.finish()

    def ranks(self,rows,phases,with_host=True,limit_ms=None,highlight=None):
        bottom=124+53*len(rows);self.canvas(1560,bottom+58)
        palette=['#7D58A3','#C34E2E',BLUE,TEAL,'#EDA942']
        if highlight:
            for x,s,col in zip([4,302,540,760,1065],['首个设备事件前',highlight,'设备计算','其他通信暴露','空闲'],palette):self.key(x,23,col,s)
        elif with_host:
            for x,s,col in zip([4,302,547,790],['首个设备事件前','设备计算','通信暴露','空闲'],[palette[j] for j in (0,2,3,4)]):self.key(x,23,col,s)
        else:
            for x,s,col in zip([5,310,620],['设备计算','通信暴露','空闲'],palette[2:]):self.key(x,23,col,s)
        self.label(1553,23,'采集总时长（秒）' if with_host else '设备窗口（秒）',29,GRAY,'rm')
        hi=limit_ms or max(sum(p)+sum(map(sum,b)) for _,p,b in rows)
        X=lambda v:110+1250*v/hi
        cuts=[]
        for i,(name,prefix,blocks) in enumerate(rows):
            y=142+53*i;self.label(4,y,name,30,width=100)
            t=0;markers=[]
            for parts,colors in [(prefix,[0,1])]+[(v,[2,3,4]) for v in blocks]:
                for v,k in zip(parts,colors):
                    self.box(X(t),y-17,X(t+v)-X(t),34,palette[k]);t+=v
                markers.append(t)
            self.label(1540,y,f'{t/1000:.3f}',31,INK,'rm')
            cuts.append(markers[1:len(phases)])
        markers=[sum(v)/len(v) for v in zip(*cuts)]
        for v in markers:
            for y in range(113,bottom-8,12):self.pen.line((X(v),y,X(v),y+6),fill='#36536B',width=2)
        boundaries=[0]+markers+[hi]
        for i,label in enumerate(phases):
            x=X((boundaries[i]+boundaries[i+1])/2)
            x=max(155+i*145,min(x,1300-145*(len(phases)-1-i)))
            self.label(x,76,label,28,INK,'mm',144)
            self.pen.line((x,96,X((boundaries[i]+boundaries[i+1])/2),116),fill=GRAY,width=2)
        self.pen.line((110,bottom,1360,bottom),fill=GRAY,width=2)
        dt=10**math.floor(math.log10(hi/5000))
        dt*=next(q for q in (1,2,5,10) if hi/1000<=dt*q*8)
        for j in range(1+int(hi/1000/dt)):
            x=X(j*dt*1000)
            self.pen.line((x,bottom,x,bottom+10),fill=GRAY,width=2)
            self.label(x,bottom+30,f'{dt*j:g}',28,GRAY,'mm')
        self.label(1540,bottom+30,'时间（秒）',28,GRAY,'rm')
        return self.finish()

    def paths(self,rows,names,steps,total):
        extra=48*((len(names)-1)//4)
        self.canvas(1560,103+extra+64*len(rows))
        if not 1<=len(names)<=12 or any(len(v)!=len(names) for _,v,_ in rows):raise ValueError('split or aggregate path families')
        colors=[BLUE,TEAL,'#79C4CB','#EDA942','#875898',RED,'#8c8544','#626C7A','#3D8C5B','#782636','#9C644F','#628DE0']
        slots=min(len(names),4)
        for i,(label,col) in enumerate(zip(names,colors)):
            self.key(4+1550*(i%slots)/slots,24+(i//slots)*48,col,label,1550/slots)
        for x,s in [(1082,f'{steps} 步累计'),(1274,'衔接'),(1460,total)]:self.label(x,83+extra,s,29,GRAY,'mm')
        scale=748/max(sum(v) for _,v,_ in rows)
        for i,(name,v,gap) in enumerate(rows):
            y=136+extra+64*i;self.label(2,y,name,30,width=200);x=208
            for a,col in zip(v,colors):
                w=a*scale;self.box(x,y-22,w,44,col)
                if w>119:self.label(x+w/2,y,f'{a:.2f}',29,'white' if col in (BLUE,TEAL) else INK,'mm')
                x+=w
            for x,s in zip([1082,1193,1274,1356,1460],[f'{sum(v):.2f}','+',f'{gap:.2f}','=',f'{sum(v)+gap:.2f}']):
                self.label(x,y,s,32,TEAL if x==1460 else INK,'mm',116)
        return self.finish()

    def breakdown(self,rows,labels,comm=False):
        colors=[BLUE,TEAL,'#EDA942','#835A86'] if comm else [BLUE,TEAL,'#8ACBC6','#A7BECE','#F0AF4A','#835A86']
        colors+=['#598644','#a15858','#625397','#735840','#375859','#916732']
        if not 0<len(labels)<=len(colors):raise ValueError('split into panels or group tails')
        line=90 if comm else 89
        self.canvas(1560,(91 if comm else 98)+line*len(rows)+(19 if comm else 20)*((len(rows)-1)//2))
        xs=[8,405,810,1250] if comm else [5,283,606,826,1080,1330]
        if len(labels)!=len(xs):xs=[5+1550*i/len(labels) for i in range(len(labels))]
        for x,col,s in zip(xs,colors,labels):self.key(x,29 if comm else 27,col,s,1520/len(labels))
        scale=(1032 if comm else 1080)/max(sum(v) for _,_,v in rows)

        for i,(scene,stage,v) in enumerate(rows):
            if len(v)!=len(labels) or min(v)<0:raise ValueError('invalid breakdown')
            y=(112 if comm else 107)+i*line+(19 if comm else 20)*(i//2)
            if comm:
                self.label(5,y,scene+'  '+stage,31,width=316);x=326
            else:
                self.label(4,y,scene,31,width=116);self.label(124,y,stage,30,width=174);x=301
            for j,(a,col) in enumerate(zip(v,colors)):
                w=a*scale;h=30 if comm else 29
                self.box(x,y-h,w,2*h,col)
                if w>(99 if comm else 106):self.label(x+w/2,y,f'{a:.1f}' if comm else f'{a:,.0f}',29,'white' if j<2 or col=='#835A86' else INK,'mm',w-3)
                x+=w
            self.label(x+(14 if comm else 16),y,f'{sum(v):.2f} ms' if comm else f'{sum(v):,.0f} ms',29 if comm else 30,width=1540-x)
        return self.finish()

    def roof_groups(self,rows,peak,bw,unit,watermark=None):
        self.canvas(1560,552)
        hinge=peak*1000/bw
        groups={}
        for r in rows:
            name=r['family']
            groups.setdefault(name,[]).append(r)
        left=min(20,hinge/3,min(r['intensity'] for r in rows)/1.3)
        right=max(40000,hinge*4,max(r['intensity'] for r in rows)*1.25)
        X=lambda v:round(125+1360*math.log(v/left)/math.log(right/left))
        ceiling=max(peak,max(r['effective_T'] for r in rows)*1.04)
        Y=lambda v:round(429-334.64*v/ceiling)
        self.label(17,28,'有效算力（'+unit+'）',31)
        dy=10**math.floor(math.log10(peak/3))
        dy*=next(q for q in (1,2,2.5,5,10) if peak/dy/q<=5)
        for v in [i*dy for i in range(6) if i*dy<peak*.9]+[peak]:
            self.box(125,Y(v),1360,2,'#CEDCE7');self.label(108,Y(v),f'{v:g}',28,GRAY,'rm')
        ticks=[hinge]
        for e in range(math.floor(math.log10(left)),1+math.floor(math.log10(right))):
            for m in ([1,3] if e>=3 else [1,2,5]):
                v=m*10**e
                if left<=v<=right and all(abs(X(v)-X(k))>94 for k in ticks):ticks.append(v)
        for v in ticks:self.label(X(v),461,f'{v:,.5g}' if v<1 else f'{v:,g}' if v!=int(v) else f'{int(v):,}',27,RED if v==hinge else GRAY,'mm')
        for y in range(Y(peak),430,18):self.box(X(hinge),y,3,9,RED)
        pts=[left*(hinge/left)**(i/300) for i in range(301)]
        self.pen.line([(X(v),Y(v*bw/1000)) for v in pts]+[(X(right),Y(peak))],fill=INK,width=6)
        if watermark:
            line=[(X(v),Y(v*bw/1000*watermark)) for v in pts]+[(X(right),Y(peak*watermark))]
            for z in range(0,len(pts)-5,10):self.pen.line(line[z:z+6],fill=GRAY,width=3)
            for x in range(X(hinge),X(right)-12,23):self.pen.line([(x,line[-1][1]),(x+12,line[-1][1])],fill=GRAY,width=3)
            self.label(1478,line[-1][1]+19,f'{watermark:.0%}',23,GRAY,'rm')
        self.label(min(265,(X(hinge)+125)/2-15),139,'带宽约束',31,INK,'mm')
        self.label((X(hinge)+1485)/2,65,'算力约束',31,INK,'mm')
        self.label(792,516,'算术强度（'+('OP' if unit=='TOPS' else 'FLOP')+'/字节，对数刻度）',30,GRAY,'mm')
        if len(groups)>3:raise ValueError("split Roofline by operator family")
        centers=[sum(X(r["intensity"]) for r in rs)/len(rs) for rs in groups.values()]
        sites=[(X(r['intensity']),Y(r['effective_T'])) for r in rows]
        for i,(name,rs) in enumerate(groups.items()):
            color=[BLUE,TEAL,'#835A86'][i];x=1544-304*(len(groups)-i)
            self.pen.ellipse((x,17,x+23,40),fill=color);self.label(x+35,29,name,30,width=263)
            for r in rs:
                a=X(r['intensity']);b=Y(r['effective_T'])
                nearest=min((math.hypot(a-u,b-v) for u,v in sites if (a,b)!=(u,v)),default=30)
                k=max(5,min(10,round(nearest*.46)))
                self.pen.ellipse((a-k,b-k,a+k,b+k),fill=color,outline='white',width=1)
            vals=[r['effective_T'] for r in rs]
            if len(groups)==2 and abs(centers[0]-centers[1])>240 and min(vals)>peak*.55 and X(min(r['intensity'] for r in rs))>X(hinge)+120:
                a=min(1375,round(sum(X(r['intensity']) for r in rs)/len(rs)))
                self.label(a,280,f'{min(vals):.1f}～{max(vals):.1f}',29,color,'mm')
        return self.finish()
