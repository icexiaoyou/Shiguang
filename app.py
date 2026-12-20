# Copyright (C) 2026 Yu Junzhan | SPDX-License-Identifier: AGPL-3.0-only
# Additional attribution term under AGPL-3.0 section 7(b): see NOTICE.
"""拾光：师生证书管理系统 · Yu Junzhan · 本机单用户版"""
import os,io,json,sqlite3,hashlib,re,threading,http.client,uuid,shutil
from contextlib import contextmanager
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from flask import Flask,request,send_file,jsonify,abort
from fields import award_organization,title_pair,event_fields,event_suggestions,suggest,KINDS,people,WORKS,TIERS,suggest_tier,dates,suggest_issuer,refine,document_fields
from imaging import Image,ImageOps,pdf,RapidOCR,np
base=Path(__file__).resolve().parent
root=Path(os.getenv('WORKBENCH_HOME',base.parent/'私有成果库')).resolve()
media=root/'审查原图'
vault=root/'知识库'
for d in (media,vault,root/'队列'): d.mkdir(parents=True,exist_ok=True)
import tempfile
tempfile.tempdir=str(root/'队列')
app=Flask(__name__,static_folder=None)
app.config.update(MAX_CONTENT_LENGTH=300*1024**2,TRUSTED_HOSTS=['127.0.0.1','localhost'])
port=int(os.getenv('WORKBENCH_PORT',18404))
pool=ThreadPoolExecutor(1)
# 图像识别串行复用 OCR 引擎，网络与下一份图像并行。
model_pool=ThreadPoolExecutor(2)
from intake import digest
lock=threading.RLock()
engine=None
@contextmanager
def db():
    c=sqlite3.connect(root/'成果.sqlite3',timeout=30)
    c.row_factory=sqlite3.Row
    try:
        with c:yield c
    finally:c.close()
with db() as c:
    c.execute('create table if not exists preferences(name text primary key)')
    c.execute('create table if not exists items(id integer primary key autoincrement, source text, state text, info text, created text default current_timestamp)')
    c.execute("create table if not exists bin(item_id integer unique, previous text not null, deleted_at text default current_timestamp, token text not null unique)")
    for r in c.execute("select id,info from items where state='working'").fetchall():
        previous=json.loads(r['info'])
        if previous.get('awaitingAI') and previous.get('pages'):
            previous.pop('awaitingAI',None)
            previous['aiIssue']='核对中断，已保留本地识别。'
            c.execute("update items set state='review',info=? where id=?",(json.dumps(previous,ensure_ascii=False),r['id']))
        else:c.execute("update items set state='error' where id=?",(r['id'],))
    for row in c.execute("select id,info from items where state='review'").fetchall():
        item=json.loads(row['info'])
        if 'tier' in item or item.get('edited') or not item.get('pages'):continue
        item['tier'],item['tierSource']=suggest_tier(item['pages'][0]['lines'][:35])
        c.execute('update items set info=? where id=?',(json.dumps(item,ensure_ascii=False),row['id']))
def insert(source,state,info):
    with db() as c:
        return c.execute('insert into items(source,state,info) values(?,?,?)',(source,state,json.dumps(info,ensure_ascii=False))).lastrowid
def save(i,state,info):
    with db() as c:c.execute('update items set state=?,info=? where id=?',(state,json.dumps(info,ensure_ascii=False),i))
def get(i):
    with db() as c:r=c.execute('select * from items where id=?',(i,)).fetchone()
    if not r:abort(404)
    return dict(r),json.loads(r['info'])
def read_footer(im,engine):
    # 放大落款占比，使用红通道减弱红色印章，再识别日期。
    im.thumbnail((2600,2600))
    bottom=im.crop((0,int(im.height*.54),im.width,im.height))
    r=np.asarray(bottom)[:,:,0]
    r=np.clip((r.astype(float)-95)*1.9,0,255).astype('uint8')
    res,_=engine(np.repeat(r[:,:,None],3,2))
    return [[x.replace(' ',''),round(float(c),3),round(float(.54+.46*box[0][1]/bottom.height),3)]
            for box,x,c in res or [] if '月' in x or re.search(r'20\d\d[./-]\d{1,2}',x)]


def store_image(data,ext,lines=None):
    global engine
    h=hashlib.sha256(data).hexdigest()
    name=h+ext
    im=Image.open(io.BytesIO(data))
    if im.format not in ('PNG','JPEG','BMP') or im.width*im.height>85000000:raise ValueError()
    if im.format=='BMP':
        out=io.BytesIO()
        im.save(out,'PNG')
        data=out.getvalue()
        h=hashlib.sha256(data).hexdigest()
    name=h+('.jpg' if im.format=='JPEG' else '.png')
    im=ImageOps.exif_transpose(im).convert('RGB')
    if not (media/name).exists():(media/name).write_bytes(data)
    footer=[]
    full=im.copy()
    im.thumbnail((2000,2000))
    if lines is None:
        if engine is None:engine=RapidOCR(intra_op_num_threads=4,inter_op_num_threads=1)
        res,_=engine(np.array(im)[:,:,::-1].copy())
        lines=[[v[1],round(float(v[2]),3),round(float(v[0][0][1]/im.height),3)] for v in res or []]
        if len(lines)<100:footer=read_footer(full,engine)
    im.thumbnail((340,340))
    im.save(media/(h+'.thumb.jpg'),quality=85)
    return dict(file=name,lines=lines,footer=footer)
DATE_WARNING='同一区域有不同日期，请核对'
def verify_date(a):
    # 只消解同一行、同一落款的两次 OCR 差异，保留不同位置或不同来源的冲突。
    if DATE_WARNING not in a.get('notes',[]) or len(a.get('pages',[]))!=1:return
    page=a['pages'][0]
    whole=[d for d in dates(page['lines']) if d[0]==2]
    local=[d for d in dates(page.get('footer',[])) if d[0]==2]
    if len(whole)!=1 or len(local)!=1:return
    u,v=whole[0],local[0]
    if u[5]==v[5] or abs(u[4]-v[4])>.02 or v[3]<.95 or v[3]-u[3]<.06 or a['ym']!=v[5]:return
    global engine
    if engine is None:engine=RapidOCR(intra_op_num_threads=3,inter_op_num_threads=1)
    with Image.open(media/page['file']) as raw:
        im=ImageOps.exif_transpose(raw).convert('RGB')
    y=v[4]
    strip=im.crop((0,int(im.height*(y-.045)),im.width,int(im.height*(y+.08))))
    strip.thumbnail((1900,500))
    red=ImageOps.autocontrast(strip.getchannel('R'))
    res,_=engine(np.asarray(red.convert('RGB')).copy())
    check=dates([[x[1],float(x[2]),y] for x in res or []])
    if len(check)==1 and check[0][3]>=.95 and check[0][5]==v[5]:
        a['notes'].remove(DATE_WARNING)
        a['dateSource']+=' · 同行裁切复读一致'
        a['dateVerified']=True

def check_date_once(a):
    if DATE_WARNING in a.get('notes',[]) and not a.get('dateChecked'):
        try:verify_date(a)
        except Exception:return
        a['dateChecked']=True

def check_existing_dates():
    with db() as c:
        rows=c.execute("select id,info from items where state='review' and instr(info,?)>0",(DATE_WARNING,)).fetchall()
    for r in rows:
        a=json.loads(r['info'])
        if a.get('edited') or a.get('dateChecked'):continue
        check_date_once(a)
        if a.get('dateChecked'):
            with lock,db() as c:
                c.execute("update items set info=? where id=? and state='review' and info=?",
                          (json.dumps(a,ensure_ascii=False),r['id'],r['info']))

def contrast_lines(im,engine):
    """红通道减弱印章，压低浅色水印的影响；保留原始彩色识别结果。"""
    im=im.convert('RGB')
    im.thumbnail((2400,2400))
    channel=np.asarray(im.getchannel('R'),dtype='float32')
    mono=np.clip((channel-90)*3,0,255).astype('uint8')
    res,_=engine(np.repeat(mono[:,:,None],3,axis=2))
    return [[t.strip(),round(float(c),3),round(float(box[0][1]/im.height),3)]
            for box,t,c in res or [] if t.strip() and c>=.76]

def reread_band(im,y,engine):
    rgb=im if im.mode=='RGB' else im.convert('RGB')
    band=rgb.getchannel('R').crop((0,max(0,int((y-.035)*im.height)),im.width,min(im.height,int((y+.09)*im.height))))
    band.thumbnail((1550,340))
    light=ImageOps.autocontrast(band)
    res,_=engine(np.asarray(light.convert('RGB')).copy())
    return [(t,float(c),y) for b,t,c in res or []]

def ink_runs(mask):
    idx=np.flatnonzero(mask)
    return [(int(a[0]),int(a[-1])+1) for a in np.split(idx,np.flatnonzero(np.diff(idx)>1)+1) if len(a)]

def segment_students(im,engine,line,y):
    """只有原图存在显著间隔，且各段单独识别后与整行一致，才拆开姓名。"""
    m=re.fullmatch(r'(.{2,35}(?:中学|小学|学校))([一-龥]{5,48})同学[：:]?',line)
    if not m:return ''
    width,height=im.size
    top=max(0,int(height*(y-.016)))
    zone=im.crop((0,top,width,min(height,int(height*(y+.065))))).convert('RGB')
    r=np.asarray(zone.getchannel('R'))
    ink=r<125
    for upper,lower in ink_runs(ink.sum(axis=1)>max(12,width*.014)):
        h=lower-upper
        if h<max(16,height*.012) or abs((top+upper)/height-y)>.012:continue
        strokes=ink_runs(ink[upper:lower].sum(axis=0)>=max(1,h*.03))
        parts=[]
        for left,right in strokes:
            if parts and left-parts[-1][1]<h*.25:parts[-1][1]=right
            else:parts.append([left,right])
        if not 4<=len(parts)<=18:continue
        # 学校、至少两位学生、“同学”与行尾标点。
        if parts[-1][1]-parts[-1][0]<.45*h:parts.pop()
        if len(parts)<4:continue
        if abs((parts[0][1]-parts[0][0])/h-len(m[1]))>1.2:continue
        if not 1.6*h<parts[-1][1]-parts[-1][0]<2.6*h:continue
        names=[]
        uncertain=[]
        pad=max(2,round(h*.04))
        for start,end in parts[1:-1]:
            if not 1.6*h<end-start<4.8*h:break
            crop=r[max(0,upper-pad):lower+pad,max(0,start-pad):end+pad]
            res,_=engine(np.repeat(crop[:,:,None],3,axis=2),use_det=False,use_cls=False)
            if not res or res[0][1]<.81 or not re.fullmatch('[一-龥]{2,4}',res[0][0]):break
            names.append(res[0][0])
            if res[0][1]<.93:uncertain.append(str(len(names)))
        if len(names)==len(parts)-2 and ''.join(names)==m[2]:
            return '、'.join(names),uncertain
    return ''


def inspect_stamp(a,im,engine):
    # 在已有落款候选附近重新定位每行文字，按文字边界留白后直接识别，避免再次检测时切掉笔画。
    stamp='印章遮挡，请核对颁发单位'
    joint='请核对联合颁发单位'
    page=a['pages'][0]
    small=im.copy()
    small.thumbnail((2600,2600))
    width,height=small.size
    r=np.asarray(small.convert('RGB').getchannel('R'))
    if stamp in a['notes']:
        positions=[y for t,c,y in page.get('footer',[]) if '月' in t and y>.62]
        if len(positions)!=1:return
        y=positions[0]
        ox,oy=int(width*.45),int(height*round(y-.09,2))
        area=r[oy:int(height*round(y+.095,3)),ox:]
        result,_=engine(np.repeat(area[:,:,None],3,axis=2))
        for box,t,c in result or []:
            if t==a.get('issuer') and c>=.93:
                a['notes'].remove(stamp)
            if '月' not in t or abs(oy/height+box[0][1]/height-y)>.024:continue
            pts=np.asarray(box)
            left,top=pts.min(axis=0)
            right,bottom=pts.max(axis=0)
            dx=(bottom-top)*.17
            dy=(bottom-top)*.26
            strip=np.asarray(im.crop((round((ox+left-dx)*im.width/width),round((oy+top-dy)*im.height/height),
                                      round((ox+right+dx)*im.width/width),round((oy+bottom+dy)*im.height/height))).convert('RGB').getchannel('R'))
            votes=[]
            for bias,scale in [(0,1),(65,1.5),(120,2.4)]:
                pixels=np.clip((strip.astype('float32')-bias)*scale,0,255).astype('uint8')
                res,_=engine(np.repeat(pixels[:,:,None],3,axis=2),use_det=False,use_cls=False)
                if res:
                    text,confidence=res[0]
                    value=dates([(text,confidence,y)])
                    if len(value)==1 and confidence>=.85:votes.append((value[0][5],confidence))
            if len(votes)>=2 and all(d==a['ym'] for d,c in votes) and max(c for d,c in votes)>=.90:
                a['dateSource']='第1页 · 落款单行复读一致 · '+a['ym']
                a['notes']=[s for s in a['notes'] if s!='年月识别置信度低']
    if joint in a['notes'] and a.get('issuer'):
        # 联合落款在不同列时，组委会名称须与题头及后缀同时吻合。
        title=a['title']
        if not any(t==title and c>=.96 and y<.45 for t,c,y in page['lines']):return
        base=re.sub(r'^(?:20\d\d年|第[一二三四五六七八九十0-9]+届)','',title)
        base=re.sub(r'(?<=大赛)(?:市|省|区|校|全国)?(?:选拔赛|决赛|总决赛)$','',base)
        if len(base)<8 or not base.endswith('大赛'):return
        ys=[y for t,c,y in page['lines'] if t=='组织委员会' and c>.9 and .65<y<.96]
        if not ys:return
        y=ys[-1]
        part=r[int(height*(y-.08)):int(height*(y+.035)),int(width*.48):]
        result,_=engine(np.repeat(part[:,:,None],3,axis=2))
        if not any(t=='组织委员会' and c>.92 for _,t,c in result or []):return
        for _,t,c in result or []:
            if c<.94:continue
            t=re.sub('[‘“”’]','',t)
            # 仅允许落款中间漏掉一个字，该字须在高置信度标题中完整出现。
            if t==base or any(t==base[:i]+base[i+1:] for i in range(3,len(base)-3)):
                value=a['issuer']+'、'+base+'组织委员会'
                if len(value)<=120:
                    a['issuer']=value
                    a['notes'].remove(joint)
                break

def targeted_ocr(a,im,engine):
    if any(n in a['notes'] for n in ('印章遮挡，请核对颁发单位','请核对联合颁发单位')):
        inspect_stamp(a,im,engine)
    if '请核对学生姓名分隔' in a['notes'] and not a.get('students'):
        for t,c,y in a['pages'][0]['lines']:
            if c<.95 or '同学' not in t:continue
            split=segment_students(im,engine,t,y)
            if split:
                a['students'],uncertain=split
                a['notes'].remove('请核对学生姓名分隔')
                if uncertain:a['notes'].append('请核对第'+'、'.join(uncertain)+'位学生的姓名')
                break

def confirmed_roles():
    # 只在本机内存中使用已确认的姓名。教师与学生同名时不判断其身份。
    groups={'teachers':set(),'students':set()}
    with db() as c:
        for row in c.execute("select info from items where state in ('confirmed','archived')"):
            info=json.loads(row['info'])
            for key,group in groups.items():
                group.update(n.strip() for n in re.split('[、，,;；]',info.get(key,''))
                             if re.fullmatch('[一-龥]{2,4}',n.strip()))
    t,s=groups.values()
    return t-s,s-t

def enhance_record(a):
    global engine
    if a.get('edited') or not a.get('pages') or a.get('recognitionVersion',0)>=3:return
    result=dict(a,notes=list(a['notes']))
    single=len(a['pages'])==1
    if single and (a.get('recognitionVersion',0)<2 or any(note in a['notes'] for note in
                   ('印章遮挡，请核对颁发单位','请核对联合颁发单位','请核对学生姓名分隔'))):
        page=a['pages'][0]
        if engine is None:engine=RapidOCR(intra_op_num_threads=3,inter_op_num_threads=1)
        with Image.open(media/page['file']) as raw:
            im=ImageOps.exif_transpose(raw)
            if a.get('recognitionVersion',0)<2:
                extra=contrast_lines(im,engine)
                band=[]
                for t,c,y in extra:
                    if .62<=y<=.90 and (re.search('教育.{0,3}究院',t) and '教育科学研究院' not in t or
                                       ('组委会' in t and not t.endswith('组委会'))):
                        band=reread_band(im,round(y,2),engine)
                        break
                refine(result,extra,band)
            try:targeted_ocr(result,im,engine)
            except Exception:result['notes'].append('局部复读未完成，请核对原图')
    if result['kind'] in ('著作','其它'):
        document_fields(result,*confirmed_roles())
    result['recognitionVersion']=3
    a.update(result)

def upgrade_existing():
    # OCR 在事务外运行。校验旧内容后再写入，忽略期间人工修改或移走的记录。
    with db() as c:
        ids=[r['id'] for r in c.execute("select id from items where state='review'")]
    for key in ids:
        with db() as c:
            r=c.execute("select info from items where id=? and state='review'",(key,)).fetchone()
        if not r:continue
        a=json.loads(r['info'])
        if a.get('edited') or a.get('recognitionVersion',0)>=3 or not a.get('pages'):continue
        try:enhance_record(a)
        except Exception:continue
        if json.loads(r['info'])==dict(a,recognitionVersion=2):continue
        with lock,db() as c:
            c.execute("update items set info=? where id=? and state='review' and info=?",
                      (json.dumps(a,ensure_ascii=False),key,r['info']))

def clear_page(a):
    # 同页落款另行复读。整页、角色和落款足够清楚时省略第二次整页对比度增强。
    if len(a['pages'])!=1:return False
    page=a['pages'][0]
    lines=page['lines']
    return (5<=len(lines)<=32 and all(c>=.96 for _,c,_ in lines)
            and a.get('kind') in ('竞赛','指导','课题') and not a['notes']
            and a.get('issuer') and a.get('title') and a.get('level')
            and a.get('ym') and page.get('footer') and '落款' in a.get('dateSource','')
            and (a.get('students') or a.get('teachers'))
            and not any(re.search('组委会|委员会|[、,，]|印章',t) for t,_,_ in lines))

def proposal(pages,fast=False):
    a=dict(**suggest([p['lines'] for p in pages],[p.get('footer',[]) for p in pages]),pages=pages,chosen=list(range(len(pages))),**people(pages),remark='')
    if fast:
        # 拆页在写事务内，先使用已读文字，事务结束后再做图像增强。
        refine(a)
        a.pop('recognitionVersion',None)
        return a
    check_date_once(a)
    if len(pages)==1:
        initial=dict(a,notes=list(a['notes']))
        refine(initial)
        if clear_page(initial):
            initial['recognitionVersion']=3
            return initial
    try:enhance_record(a)
    except Exception:a['notes'].append('局部复读未完成，请核对原图')
    return a
# 同批额度或认证失败时不再陆续发出无效请求。只在进程内保存最近的批次。
failed_batches={}
def complete_ai(i,route):
    r,a=get(i)
    if r['state']!='working' or not a.pop('awaitingAI',None):return
    try:
        view=review_data(dict(r,state='review'))
        text=digest(view)
        with lock:blocked=failed_batches.get(route)
        if blocked:
            a['aiIssue']=blocked
        elif not text:
            a['aiIssue']='未提取到适合核对的文字，请对照原图。'
        else:
            data=cfg.prepare(dict(provider=route[0],model=route[1],approved=True,text=text),False)
            result,status=invoke(data)
            if status==200:
                a['advice']=dict(result,model=route[1])
                # 无法应用的建议不阻断本地识别。
                review_data(dict(state='review',info=json.dumps(a)))
            else:
                a['aiIssue']=result.get('error') or '模型核对失败，已保留本地识别。'
                if route[2] and (result.get('code')=='quota' or a['aiIssue'].startswith(('HTTP 401','HTTP 403'))):
                    with lock:
                        failed_batches[route]=a['aiIssue']
                        if len(failed_batches)>64:failed_batches.pop(next(iter(failed_batches)))
    except Exception:
        a.pop('advice',None)
        a['aiIssue']='模型配置已变动或核对失败，已保留本地结果。请检查模型设置。'
    with lock,db() as c:
        c.execute("update items set state='review',info=? where id=? and state='working' and info=?",
                  (json.dumps(a,ensure_ascii=False),i,r['info']))

def process(i,path,ext,route=None):
    doc=None
    try:
        if ext=='.pdf':
            doc=pdf.PdfDocument(str(path))
            if not 1<=len(doc)<=100:raise ValueError()
            pages=[]
            for n in range(len(doc)):
                page=doc[n]
                if page.get_width()*page.get_height()*(300/72)**2>80000000:raise ValueError()
                bmp=page.render(scale=300/72)
                buf=io.BytesIO()
                bmp.to_pil().save(buf,'PNG',dpi=(300,300))
                bmp.close();page.close()
                pages.append(store_image(buf.getvalue(),'.png'))
                save(i,'working',{'progress':f'已处理 {n+1} / {len(doc)} 页'})
        else:pages=[store_image(path.read_bytes(),ext)]
        local=proposal(pages)
        if route:
            save(i,'working',dict(local,awaitingAI=True))
            try:model_pool.submit(complete_ai,i,route)
            except RuntimeError:save(i,'review',dict(local,aiIssue='核对中断，已保留本地结果。'))
        else:save(i,'review',local)
    except Exception:save(i,'error',{'notes':['无法读取，请检查图片、PDF 密码或页数限制后重新导入']})
    finally:
        if doc is not None:doc.close()
        path.unlink(missing_ok=True)

@app.before_request
def local():
    if request.method=='POST' and (request.headers.get('X-Workbench')!='local' or request.headers.get('Sec-Fetch-Site','same-origin') not in ('same-origin','none')):abort(403)
@app.after_request
def headers(r):
    r.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'self'; img-src 'self' blob:; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"})
    return r
@app.get('/')
def home():return send_file(base/'index.html')
@app.get('/api/list')
def items():
    out=[]
    with db() as c:
        for r in c.execute("select * from items where state not in ('ignored','trash') order by id desc").fetchall():
            a=review_data(r)
            if r['state']=='working' and a.get('awaitingAI'):
                a=dict(progress='AI 核对中',awaitingAI=True)
            if r['state']=='review' and not a['notes'] and not a.get('edited'):a['revision']=revision(r)
            a['editVersion']=revision(r)
            pages=a.pop('pages',[])
            selected=a.get('chosen',[0])
            if pages:
                name=pages[selected[0]]['file']
                a.update(thumb=name.split('.')[0]+'.thumb.jpg',preview=name,count=len(pages))
            out.append(dict(id=r['id'],source=r['source'],state=r['state'],**a))
        trash=[dict(id=r['id'],source=r['source'],deletedAt=r['deleted_at'],
                    previous=r['previous'],token=r['token'])
               for r in c.execute("select items.id,items.source,bin.* from bin join items on items.id=bin.item_id where items.state='trash' order by bin.rowid desc")]
    return jsonify(items=out,kinds=KINDS,tiers=TIERS,trash=trash)
@app.get('/api/item/<int:i>')
def detail(i):
    r,a=get(i)
    if r['state'] in ('trash','ignored'):abort(404)
    view=review_data(r)
    pair=title_pair(view)
    if pair and r['state']!='archived' and not view.get('subproject') and ''.join(view.get('project','').split()).startswith(pair[0]):
        view['titlePair']=pair
    if r['state']=='confirmed' and 'project' not in a and a.get('kind')=='指导' and len(a.get('pages',[]))==1:
        project,zone=event_fields(a['pages'][0]['lines'])
        if zone and zone!=a.get('tier'):view['zoneHint']=zone
        if project and project in a.get('title','') and not a['title'].startswith(project):
            view['projectSplit']=project
    return jsonify(dict(id=i,source=r['source'],state=r['state'],**view))
@app.get('/img/<name>')
def img(name):
    if not re.fullmatch('[a-f0-9]{64}(?:[.]thumb)?[.](?:png|jpe?g)',name):abort(404)
    return send_file(media/name)
@app.get('/preview/<name>')
def tile_preview(name):
    if not re.fullmatch(r'[a-f0-9]{64}\.(?:png|jpe?g)',name):abort(404)
    src=media/name
    dest=media/(name.split('.')[0]+'.tile.jpg')
    if not src.is_file():abort(404)
    if not dest.exists():
        # 按需生成平铺缩略图，原图和导出图保持原样。
        with Image.open(src) as raw:
            raw.draft('RGB',(960,960))
            raw.thumbnail((960,960),Image.Resampling.LANCZOS)
            thumb=ImageOps.exif_transpose(raw).convert('RGB')
        with lock:
            if not src.is_file():abort(404)
            if not dest.exists():
                temp=dest.with_suffix('.'+uuid.uuid4().hex+'.tmp')
                try:
                    thumb.save(temp,'JPEG',quality=92,optimize=True)
                    temp.replace(dest)
                finally:temp.unlink(missing_ok=True)
    return send_file(dest)

@app.post('/api/upload')
def upload():
    f=request.files['file']
    ext=Path(f.filename).suffix.lower()
    if ext not in ('.png','.jpg','.jpeg','.pdf') or any(x in f.filename for x in ('/','\\')):abort(400)
    route=None
    if request.form.get('auto')=='approved':
        state=cfg.status()
        provider=state.get('active')
        if provider and request.form.get('provider')==provider and request.form.get('model')==state['models'].get(provider):
            route=(provider,state['models'][provider],request.form.get('batch','')[:64])
        else:return jsonify(error='模型配置有变动，请刷新后重新导入。'),409
    path=root/'队列'/uuid.uuid4().hex
    f.save(path)
    with lock:i=insert(f.filename,'working',{})
    pool.submit(process,i,path,ext,route)
    return jsonify(id=i)

def field_errors(a):
    errors=[]
    for key,label,limit in [('title','证书名称',70),('issuer','颁发单位',120),('level','成果等级',32)]:
        if key=='level' and a.get('kind')=='著作':continue
        val=a.get(key,'')
        if not isinstance(val,str) or not val.strip() or val.strip() in ('待核','待填','未填写'):
            errors.append('缺少'+label)
        elif len(val)>limit or re.search(r'[\x00-\x1f]',val):
            errors.append('请核对'+label+'，限'+str(limit)+'字')
        elif key!='issuer' and re.search(r'[\\/:*?"<>|\[\]#^\x60_]|[. ]$',val):
            errors.append(label+'含文件名特殊字符')
    if a.get('kind') in ('指导','竞赛'):
        for key,label in [('project','二级标题'),('subproject','三级标题')]:
            if len(a.get(key,''))>80 or re.search(r'[\x00-\x1f]',a.get(key,'')):errors.append('请核对'+label+'，限80字')
        if a.get('subproject') and not a.get('project'):errors.append('请先填写二级标题')
    if a.get('kind') not in KINDS or a['kind']=='待核':errors.append('请选择正式成果类型')
    if a.get('kind')=='著作' and a.get('work') not in WORKS:errors.append('请选择著作分类')
    if not re.fullmatch(r'(19|20)\d\d-(0[1-9]|1[0-2])',a.get('ym','')):errors.append('请填写落款年月')
    if a.get('tier') not in TIERS:errors.append('请选择成果范围')
    org=a.get('organization','')
    if not isinstance(org,str) or len(org)>120 or re.search(r'[\x00-\x1f]',org):
        errors.append('请核对单位名称，限120字')
    elif not any(re.search(r'[^\s、，,;；]',a.get(k,'')) and a.get(k,'').strip() not in ('待核','未填写','待填') for k in ('teachers','students','organization')):
        errors.append('教师姓名、学生姓名或单位名称至少填写一项')
    return errors

def valid(a):
    return not field_errors(a)

def revision(r):
    return hashlib.sha256(r['info'].encode()).hexdigest()


def issuer_tier(issuer):
    """仅给出候选级别。并列单位级别冲突、落款残缺时交由人工选择。"""
    def infer(name):
        if not name or len(name)<4 or re.search('有限公司|分公司|分会|分中心|分支|赛区|区域赛',name):return ''
        if re.search(r'(中学|小学|学校|大学|幼儿园|职业学院)(?:校务处|教务处|校长室|团委)?$',name):return '校级'
        if re.search(r'(?:市|州|盟)[一-龥]{1,8}(?:区|县|旗)(?:人民政府|教育|教研|科学|科技|文化|教师|青少年|文体|体育)',name):return '区级'
        if re.match(r'^(?:.{2,6}市)?[一-龥]{1,6}(?<!自治)(?<!地)(?:区|县|旗).{1,16}(?:学会|协会|委员会|中心|研究院|教育局)$',name):return '区级'
        if re.match(r'^(?:中国人民|中国共产|中共)?(?:北京|上海|重庆|天津)市',name):return '省级'
        if re.search(r'(?:市|自治州).{1,16}(?:学会|协会|委员会|中心|研究院|教育局)$',name):return '市级'
        if re.search(r'(?:市|自治州)(?:人民政府|教育|教研|科学|科技|文化|教师|青少年|文体|体育|人力资源|实验)',name):return '市级'
        if re.search(r'(?<!自治)(?:区|县|旗)(?:人民政府|教育|教研|科学|科技|文化|教师|青少年|体育)',name):return '区级'
        if re.search(r'(?:省|自治区).{1,16}(?:学会|协会|委员会|中心|研究院|教育厅)$',name):return '省级'
        if re.search(r'(?:省|自治区)(?:人民政府|教育|教研|科学|科技|文化|教师|青少年|体育|人力资源)',name):return '省级'
        if re.match(r'^(?:中华人民共和国|国家|全国|教育部|国务院|中国)(?!.*(?:有限公司|分会|分中心|分公司|分支))',name):return '国家级'
        return ''
    names=re.split('[、,，;；]',re.sub(r'\s+','',issuer or ''))
    estimates={infer(x) for x in names}
    return estimates.pop() if len(estimates)==1 else ''

@app.post('/api/issuer-tier')
def infer_scope():
    d=request.get_json()
    if not isinstance(d,dict) or not isinstance(d.get('issuer'),str):abort(400)
    return jsonify(tier=issuer_tier(d['issuer'][:120]))


# 每次请求仅从当前归档记录生成索引，无需复制人员、文件或 OCR 到另一份样本库。
from flask import g,has_request_context
def memory_key(title,issuer):
    def clean(s):return re.sub(r'[\s　]+','',s or '')
    name=clean(title)
    name=re.sub(r'^(?:20\d{2}(?:[-—]20\d{2})?(?:学年|年度|年)?|第[一二三四五六七八九十百0-9]+届)','',name)
    org=clean(issuer)
    if len(name)<6 or len(org)<4 or name in ('优秀指导教师奖','青少年创新大赛','教师教学比赛'):return None
    return name,org

def archive_rules():
    if has_request_context() and hasattr(g,'rules'):return g.rules
    index={}
    with db() as c:
        enabled=not c.execute("select 1 from preferences where name='disable_history'").fetchone()
        count=0
        if enabled:
            for row in c.execute("""select json_extract(info,'$.title'),json_extract(info,'$.issuer'),
                    json_extract(info,'$.kind'),json_extract(info,'$.tier'),json_extract(info,'$.work'),
                    json_extract(info,'$.observedTitle'),json_extract(info,'$.project'),json_extract(info,'$.subproject') from items where state='archived'"""):
                title,org,kind,tier,work,old,project,subproject=row
                if kind not in KINDS or kind=='待核' or tier not in TIERS:continue
                count+=1
                for key in {memory_key(title,org),memory_key(old,org)}-{None}:
                    # 仅在原本识别为完全相同的标题时沿用人工改名，避免跨年复制旧届次。
                    index.setdefault((key,project or '',subproject or ''),[]).append((kind,tier,work,old,title))
    result=enabled,count,index
    if has_request_context():g.rules=result
    return result

@app.route('/api/history',methods=['GET','POST'])
def history():
    if request.method=='POST':
        d=request.get_json()
        if not isinstance(d,dict) or type(d.get('enabled')) is not bool:abort(400)
        with lock,db() as c:
            if d['enabled']:c.execute("delete from preferences where name='disable_history'")
            else:c.execute("insert or ignore into preferences(name) values('disable_history')")
    enabled,count,index=archive_rules()
    return jsonify(enabled=enabled,count=count)

def apply_history(a):
    if a.get('edited') or not a.get('title') or not a.get('issuer'):return
    key=memory_key(a['title'],a['issuer'])
    if not key:return
    records=archive_rules()[2].get((key,a.get('project',''),a.get('subproject','')),[])
    if not records:return
    kinds={(kind,tier,work or '') for kind,tier,work,_,_ in records}
    if len(kinds)!=1:return
    kind,tier,work=kinds.pop()
    if a.get('kind') not in (kind,'待核','',None) or a.get('work') and a['work']!=work:return
    if a.get('tier') and a['tier']!=tier and a.get('tierSource') not in ('根据材料预填，请核对','根据活动范围推测，请核对'):return
    if a.get('tierSource')=='出现多个级别，请核对获奖赛段':return
    hint='类型'+kind+'，范围'+tier
    changed=a.get('tierSource')=='根据材料预填，请核对'
    if kind=='著作' and work in WORKS:
        hint+='，分类'+work
        if not a.get('work'):a['work']=work;changed=True
    if a.get('kind')!=kind:
        a['kind']=kind;changed=True
    if a.get('tier')!=tier:
        a.update(tier=tier,tierSource='归档经验建议')
        changed=True
    corrections={title for _,_,_,old,title in records if old==a['title'] or title==a['title']}
    if len(corrections)==1 and a['title'] not in corrections:
        a['title']=corrections.pop()
        changed=True
    a['historyHint']=hint
    a['historyCount']=len(records)
    if changed:a['notes'].append('请核对归档经验建议')

def review_data(r):
    a=json.loads(r['info'])
    if r['state']=='confirmed' and not valid(a):
        a['notes']=field_errors(a)
    if r['state']!='review':
        if a.get('kind')=='著作':a['level']=''
        return a
    if 'issuer' not in a and a.get('pages'):
        a['issuer']=suggest_issuer(a['pages'][0]['lines'])
    v=a.get('advice')
    if v and not a.get('edited'):
        if '落款' not in a.get('dateSource','') and '期刊' not in a.get('dateSource','') and v.get('ym') and v['ym']!=a['ym']:
            a.update(ym=v['ym'],dateSource='正文预填，请核对')
        if v.get('tier') in TIERS and v['tier']!=a.get('tier') and a.get('tierSource') not in ('获奖赛段','材料明示','证书赛区','人工核对'):
            if a.get('tier') and a.get('tierSource')=='名称及获奖赛段':
                a['notes'].append('请核对获奖赛段与范围')
            elif not a.get('tier') and a.get('kind')=='著作':
                a['notes'].append('请核对著作范围')
            a.update(tier=v['tier'],tierSource='根据材料预填，请核对')
        # 模型不能将明确的著作或参赛主体降为待核或其它，也不能截短本机已辨认的完整名称。
        protect=a['kind']=='著作' and a.get('work') and v.get('kind') not in ('著作','',None)
        for k in ('kind','work','title','level','issuer'):
            if not v.get(k):continue
            if protect and k in ('kind','work','level'):continue
            if k=='kind' and v[k] in ('待核','其它') and a[k] not in ('待核','其它'):continue
            if k in ('title','issuer') and v[k] in a.get(k,''):
                if k!='title' or a[k] not in ['了'+v[k],'参加了'+v[k],'您在'+v[k],'你在'+v[k]]:continue
            a[k]=v[k]
        if a['kind']!='著作':a['work']=''
        if a.get('kind') in ('指导','竞赛') and v.get('kind')==a['kind']:
            role='students' if a['kind']=='指导' else 'teachers'
            if a.get(role) or (a['kind']=='指导' and '指导' in a.get('level','') and a.get('teachers')):
                a['notes']=[n for n in a['notes'] if n!='请判断材料类别或参赛主体']
    if 'organization' not in a:
        organization=award_organization(a)
        if organization:
            a['organization']=organization
            a['notes'].append('请核对单位名称')
    event_suggestions(a)
    apply_history(a)
    if a.get('kind')=='著作':
        if a.get('level'):a.setdefault('originalWorkLevel',a['level'])
        a['level']=''
        a['notes']=[n for n in a['notes'] if '成果等级' not in n and '获奖等级' not in n]
    if not a.get('tier') and not a.get('edited') and a.get('kind')!='著作':
        suggested=issuer_tier(a.get('issuer'))
        if suggested:
            a.update(tier=suggested,tierSource='落款单位建议')
    if a.get('tierSource')=='落款单位建议':
        a['notes'].append('请核对落款单位建议的范围')
    if a.get('aiIssue') and not a.get('edited'):a['notes'].append('AI 未完成，请核对本地结果')
    replaced={'缺少年月'}|{'缺少'+name for pair in KINDS.values() for name in pair}
    a['notes']=list(dict.fromkeys(field_errors(a)+[n for n in a['notes'] if n not in replaced]))
    return a

@app.post('/api/confirm-batch')
def confirm_batch():
    d=request.get_json()
    rows=d.get('rows') if isinstance(d,dict) else None
    if not isinstance(rows,list) or not rows:return jsonify(error='未选择可确认的材料。'),400
    pending={}
    with lock,db() as c:
        c.execute('BEGIN IMMEDIATE')
        for ref in rows:
            if not isinstance(ref,dict) or type(ref.get('id')) is not int or not 0<ref['id']<2**63 or ref['id'] in pending:abort(400)
            r=c.execute("select * from items where id=? and state='review'",(ref['id'],)).fetchone()
            if not r or ref.get('revision')!=revision(r):
                return jsonify(error='材料已变动，请刷新后重新核对。'),409
            a=review_data(r)
            if a['notes'] or a.get('edited') or not valid(a) or not a.get('chosen'):
                return jsonify(error='含需要人工复核的材料，本次未确认任何记录。'),409
            a.pop('historyHint',None);a.pop('historyCount',None)
            pending[r['id']]=json.dumps(a,ensure_ascii=False)
        c.executemany("update items set state='confirmed',info=? where id=?",[(v,i) for i,v in pending.items()])
    return jsonify(count=len(pending))

@app.post('/api/trash/restore')
def restore():
    d=request.get_json()
    token=d.get('token') if isinstance(d,dict) else None
    if not isinstance(token,str):abort(400)
    with lock,db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('select * from bin where token=?',(token,)).fetchone()
        if not row:abort(409)
        if c.execute("update items set state=? where id=? and state='trash'",(row['previous'],row['item_id'])).rowcount!=1:abort(409)
        c.execute('delete from bin where token=?',(token,))
    return jsonify(ok=True)

@app.post('/api/trash/empty')
def empty_trash():
    d=request.get_json()
    tokens=d.get('tokens') if isinstance(d,dict) else None
    if not isinstance(tokens,list) or not tokens or not all(isinstance(t,str) for t in tokens) or d.get('confirmed') is not True:abort(400)
    with lock,db() as c:
        c.execute('BEGIN IMMEDIATE')
        entries=c.execute("select token,item_id,info from bin join items on item_id=id where state='trash'").fetchall()
        if len(entries)!=len(tokens) or {r['token'] for r in entries}!=set(tokens):
            return jsonify(error='回收站已变化，请刷新后重试。'),409
        if c.execute("select 1 from items where state='working'").fetchone():
            return jsonify(error='正在导入文件，请在识别结束后清空。'),409
        def media_names(rows):
            names=set()
            for r in rows:
                for page in json.loads(r['info']).get('pages',[]):
                    name=page.get('file','')
                    if re.fullmatch(r'[a-f0-9]{64}\.(png|jpe?g)',name):
                        names.update((name,name.split('.')[0]+'.thumb.jpg',name.split('.')[0]+'.tile.jpg'))
            return names
        unused=media_names(entries)-media_names(c.execute("select info from items where state!='trash'"))
        # 仅清理程序管理的副本。原件、归档和导出文件不在此目录。
        for name in unused:
            if (media/name).is_symlink():return jsonify(error='检测到异常文件，请检查本机素材目录。'),409
        c.executemany("delete from items where id=? and state='trash'",[(r['item_id'],) for r in entries])
        c.execute('delete from bin')
        # 上传登记和清空共用 lock，防止新上传的同一内容被误删。
        c.commit()
        remaining=0
        for name in unused:
            try:(media/name).unlink(missing_ok=True)
            except OSError:remaining+=1
    return jsonify(count=len(entries),remaining=remaining)

@app.post('/api/item/<int:i>/<action>')
def action(i,action):
    with lock:
        r,a=get(i)
        data=request.get_json(silent=True)
        if isinstance(data,dict) and data.get('editVersion') and data['editVersion']!=revision(r):
            return jsonify(error='材料已变动，请先刷新核对。'),409
        if action in ('skip','trash'):
            if r['state'] not in ('review','confirmed','error','archived'):abort(409)
            with db() as c:
                c.execute('insert into bin(item_id,previous,token) values(?,?,?)',(i,r['state'],uuid.uuid4().hex))
                c.execute("update items set state='trash' where id=?",(i,))
            return jsonify(ok=True)
        if r['state'] not in ('review','confirmed','error'):abort(409)
        if r['state']=='error':abort(400)
        if action=='split' and len(a['pages'])>1:
            with db() as c:
                for n,p in enumerate(a['pages'],1):
                    c.execute('insert into items(source,state,info) values(?,?,?)',(r['source']+' · 页'+str(n),'review',json.dumps(proposal([p],fast=True),ensure_ascii=False)))
                c.execute("update items set state='ignored' where id=?",(i,))
            pool.submit(upgrade_existing)
            return jsonify(ok=True)
        if action not in ('confirm','draft'):abort(400)
        observed=a.get('observedTitle') or a.get('title','')
        a=review_data(r)
        a.pop('historyHint',None);a.pop('historyCount',None)
        payload=request.get_json()
        if not isinstance(payload,dict):abort(400)
        if any(not isinstance(payload.get(k,''),str) for k in ('ym','title','issuer','level','teachers','students','kind','work','tier')):abort(400)
        if payload.get('ym')!=a['ym']:a['dateSource']='人工填写'
        tier=payload.get('tier','')
        if tier not in ('',*TIERS):return jsonify(error='请选择有效的成果范围。'),400
        if tier!=a.get('tier','') or action=='confirm':a['tierSource']='人工核对' if tier else '未填写'
        a['tier']=tier
        a['work']=payload.get('work','') if payload.get('kind')=='著作' else ''
        if action=='confirm' and payload.get('kind')=='待核':
            return jsonify(error='待核材料可以存草稿，请先选择正式类别再确认。'),400
        a['remark']=str(payload.get('remark',a.get('remark','')))[:500]
        if observed and observed!=payload.get('title','').strip():
            a['observedTitle']=observed
        else:a.pop('observedTitle',None)
        organization=payload.get('organization',a.get('organization',''))
        if not isinstance(organization,str) or len(organization)>120 or re.search(r'[\x00-\x1f]',organization):
            return jsonify(error='单位名称最多120字，请勿换行。'),400
        a['organization']=organization.strip()
        a.pop('aiIssue',None)
        a['edited']=True
        for k in ('ym','title','issuer','level','teachers','students','kind'):a[k]=payload.get(k,'').strip()[:500]
        for key,label in [('project','二级标题'),('subproject','三级标题')]:
            value=payload.get(key,a.get(key,'')) if a['kind'] in ('指导','竞赛') else ''
            if not isinstance(value,str) or len(value)>80 or re.search(r'[\x00-\x1f]',value):
                return jsonify(error=label+'最多80字，请勿换行。'),400
            a[key]=value.strip()
        if a['subproject'] and not a['project']:return jsonify(error='请先填写二级标题。'),400
        if a['kind']=='著作':a['level']=''
        for k in ('teachers','students'):
            a[k]='、'.join(dict.fromkeys(x.strip() for x in re.split('[,，、;；]',a[k]) if x.strip()))
        a['chosen']=sorted(set(payload.get('chosen',[])))
        if not a['chosen'] or any(type(j)!=int or not 0<=j<len(a['pages']) for j in a['chosen']):abort(400)
        if a['kind'] not in KINDS or any(re.search(r'[\x00-\x1f]',a[v]) for v in ('teachers','students')):abort(400)
        if action=='confirm' and not valid(a):
            return jsonify(error='，'.join(field_errors(a))+'。'),400
        a['notes']=[] if action=='confirm' else ['草稿待确认']
        save(i,'confirmed' if action=='confirm' else 'review',a)
        return jsonify(ok=True)

def material_name(a):
    base=a['ym'].replace('-','')+'_'+a['title']
    for key in ('project','subproject'):
        if a.get('kind') not in ('指导','竞赛') or not a.get(key):continue
        part=re.sub(r'[\\/:*?"<>|\[\]#^\x60_]','－',a[key]).strip(' .')
        if part:base+='_'+part[:30 if a.get('subproject') else 60]
    return base if a['kind']=='著作' else base+'_'+a['level']

def archive(i,a):
    year=a['ym'][:4]
    folder=vault/year
    folder.mkdir(exist_ok=True)
    notes=vault/'成果笔记'
    notes.mkdir(exist_ok=True)
    stem=material_name(a)
    n=1
    pages=[a['pages'][j]['file'] for j in a['chosen']]
    while True:
        name=stem+('' if n==1 else f'（{n}）')
        names=[name+(f'-P{k:02}' if len(pages)>1 else '')+Path(file).suffix for k,file in enumerate(pages,1)]
        note=notes/(name+'.md')
        if not note.exists() and not any((folder/x).exists() for x in names):break
        n+=1
    written=[]
    try:
        for file,dest in zip(pages,names):
            with (media/file).open('rb') as src,(folder/dest).open('xb') as dst:
                written.append(folder/dest)
                shutil.copyfileobj(src,dst)
            if hashlib.sha256((folder/dest).read_bytes()).hexdigest()!=file.split('.')[0]:raise IOError()
        with note.open('x',encoding='utf8') as f:
            written.append(note)
            f.write(f"# {a['title']}\n\n{a['ym']} · {a.get('work','') if a['kind']=='著作' else a['level']}\n\n[[{year}年]] · [[{a['kind']}]]\n\n")
            if a.get('project'):f.write('    二级标题 '+a['project']+'\n\n')
            if a.get('subproject'):f.write('    三级标题 '+a['subproject']+'\n\n')
            f.write('    颁发单位 '+a['issuer']+'\n\n')
            if a.get('tier') in TIERS:f.write('成果范围 [['+a['tier']+']]\n\n')
            if a.get('work'):f.write('著作分类 '+a['work']+'\n\n')
            if a['teachers']:f.write('    教师 '+a['teachers']+'\n')
            if a['students']:f.write('    学生 '+a['students']+'\n')
            if a.get('organization'):f.write('    单位名称 '+a['organization']+'\n')
            f.write('\n'.join('    '+line for line in a['remark'].splitlines())+'\n\n')
            for dest in names:f.write(f'![[{year}/{dest}]]\n\n')
        a['files']=[year+'/'+x for x in names]
        a['note']=name
        save(i,'archived',a)
    except Exception:
        for file in written:file.unlink(missing_ok=True)
        raise
def indexes():
    with db() as c:write_indexes(c,vault)

def write_indexes(c,folder):
    groups={}
    folder.mkdir(exist_ok=True)
    for r in c.execute("select info from items where state='archived'"):
        a=json.loads(r[0])
        for key in (a['ym'][:4]+'年',a['kind'],a.get('tier')):
            if not key:continue
            groups.setdefault(key,[]).append('[[成果笔记/'+a['note']+']]')
    for key,links in {**groups,'成果索引':['[['+g+']]' for g in sorted(groups)]}.items():
        dest=folder/(key+'.md')
        marker='<!-- 自动索引 -->'
        if dest.exists() and not dest.read_text(encoding='utf8').startswith(marker):continue
        temp=dest.with_suffix('.'+uuid.uuid4().hex+'.tmp')
        temp.write_text(marker+'\n# '+key+'\n\n'+'\n'.join('- '+v for v in sorted(links,reverse=True)),encoding='utf8')
        temp.replace(dest)
@app.post('/api/archive')
def publish():
    with lock:
        ids=list(dict.fromkeys(request.json['ids']))
        if not ids or any(type(i)!=int or get(i)[0]['state']!='confirmed' for i in ids):abort(409)
        try:
            if any(not valid(get(i)[1]) for i in ids):return jsonify(error='请先补齐必填项并重新确认。'),409
            for i in ids:archive(i,get(i)[1])
            indexes()
        except OSError:return jsonify(error='写入失败，请检查路径长度、磁盘空间及权限。已完成的条目会保留。'),400
    return jsonify(count=len(ids))
# 已确认项可直接导出，归档状态保持不变。导出只读取数据库引用的本机图片。
import csv,zipfile

def csv_field(value):
    value=str(value)
    return "'"+value if value.lstrip().startswith(('=','+','-','@','＝','＋','－','＠')) else value

def export_rows(ids):
    rows=[]
    used=set()
    with db() as c:
        c.execute('BEGIN')
        for i in ids:
            row=c.execute("select info from items where id=? and state in ('confirmed','archived')",(i,)).fetchone()
            if not row:raise ValueError()
            a=json.loads(row[0])
            if not valid(a) or not a['chosen']:raise ValueError()
            pages=[a['pages'][j]['file'] for j in a['chosen']]
            if any(not re.fullmatch(r'[a-f0-9]{64}\.(jpg|png|jpeg)',f) for f in pages):raise ValueError()
            year=a['ym'][:4]
            base_name=material_name(a) if a['kind']=='著作' else a.get('note') or material_name(a)
            if '/' in base_name or '\\' in base_name or ':' in base_name:raise ValueError()
            n=1
            while True:
                stem=year+'/'+base_name+('' if n==1 else f'（{n}）')
                names=[stem+(f'-P{j:02}' if len(pages)>1 else '')+Path(f).suffix for j,f in enumerate(pages,1)]
                if not any(name.casefold() in used for name in names):break
                n+=1
            used.update(name.casefold() for name in names)
            rows.append((a,pages,names))
    return rows

@app.post('/api/export')
def export_items():
    d=request.get_json()
    if not isinstance(d,dict) or d.get('format') not in ('pdf','xlsx','zip','csv'):abort(400)
    ids=d.get('ids')
    if not isinstance(ids,list) or not ids or any(type(i)!=int or i<=0 or i>=2**63 for i in ids) or len(set(ids))!=len(ids):
        return jsonify(error='请勾选需要导出的成果。'),400
    people=d.get('people') is True
    try: rows=export_rows(ids)
    except (ValueError,IndexError,KeyError):return jsonify(error='选择中有未确认或已变动的记录，请刷新后重选。'),409
    if d['format'] in ('pdf','xlsx'):
        from documents import write_pdf, write_excel
        out=tempfile.TemporaryFile(dir=root/'队列')
        try:
            if d['format']=='pdf':
                write_pdf(out,rows,media)
                filename,mime='证书合集.pdf','application/pdf'
            else:
                write_excel(out,rows,people)
                filename,mime='成果清单.xlsx','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            out.seek(0)
            return send_file(out,as_attachment=True,download_name=filename,mimetype=mime)
        except ImportError:
            out.close()
            return jsonify(error='缺少导出组件，请重新运行启动工作台脚本安装依赖。'),500
        except Exception:
            out.close()
            return jsonify(error='生成文件失败，请核对原图、记录和可用磁盘空间。'),500
    text=io.StringIO(newline='')
    writer=csv.writer(text)
    writer.writerow(['证书名称','二级标题','三级标题','颁发单位','成果类型','著作分类','落款年月','成果范围','成果等级','页数','图片相对路径','单位名称']+(['教师','学生'] if people else []))
    for a,pages,names in rows:
        writer.writerow([csv_field(x) for x in [a['title'],a.get('project',''),a.get('subproject',''),a['issuer'],a['kind'],a.get('work',''),a['ym'],a['tier'],'' if a['kind']=='著作' else a['level'],len(pages),' | '.join(names),a.get('organization','')]+([a['teachers'],a['students']] if people else [])])
    data=text.getvalue().encode('utf-8-sig')
    if d['format']=='csv':
        return send_file(io.BytesIO(data),as_attachment=True,download_name='成果清单.csv',mimetype='text/csv')
    out=tempfile.TemporaryFile(dir=root/'队列')
    try:
        with zipfile.ZipFile(out,'w',allowZip64=True) as z:
            z.writestr('成果清单.csv',data)
            for _,pages,names in rows:
                for file,name in zip(pages,names):
                    h=hashlib.sha256()
                    with (media/file).open('rb') as src,z.open(name,'w',force_zip64=True) as dst:
                        while block:=src.read(1024**2):
                            h.update(block)
                            dst.write(block)
                    if h.hexdigest()!=file.split('.')[0]:raise OSError()
        out.seek(0)
        return send_file(out,as_attachment=True,download_name='成果图片.zip',mimetype='application/zip')
    except (OSError,zipfile.BadZipFile):
        out.close()
        return jsonify(error='无法生成压缩包。请检查原图完整性和剩余空间。'),500

from cloud import invoke,SAMPLE_TEXT,SAMPLE_EXPECTED
from config import Config
cfg=Config(root)

@app.get('/api/config')
def config_status():return jsonify(cfg.status())

@app.post('/api/config')
def update_config():
    try:
        if not isinstance(request.json,dict):abort(400)
        return jsonify(cfg.update(request.json))
    except (ValueError,OSError):return jsonify(error='保存失败，请检查模型、密钥和本机配置文件权限。'),400

def call_model(d,test=False):
    try:data=cfg.prepare(d,test)
    except (ValueError,OSError):return jsonify(error='本机模型配置已变化，请重新打开模型设置。'),409
    result,code=invoke(data,test=test)
    return result,code

@app.post('/api/ai/test')
def test_ai():
    return call_model(request.get_json(),True)

@app.post('/api/ai/sample')
def sample_ai():
    # 固定的合成样例，不读取材料库。允许在保存新配置前验证。
    data=request.get_json()
    if not isinstance(data,dict):abort(400)
    try:params=cfg.prepare(data,True)
    except (ValueError,OSError):return jsonify(error='请检查模型配置。'),409
    result,status=invoke(dict(params,text=SAMPLE_TEXT))
    if status!=200:return result,status
    checks={k:v==result.get(k) for k,v in SAMPLE_EXPECTED.items()}
    return jsonify(checks=checks,values={k:result.get(k,'') for k in checks},expected=SAMPLE_EXPECTED)

@app.post('/api/ai')
def ai():
    d=request.get_json()
    if not isinstance(d,dict) or type(d.get('id')) is not int:abort(400)
    r,original=get(d['id'])
    if r['state']!='review':return jsonify(error='材料已移出审核列表，请刷新。'),409
    if original.get('edited'):return jsonify(error='已暂存的人工填写内容不自动覆盖，本次没有发送。'),409
    result,code=call_model(d)
    if code==200:
        result['model']=d['model']
        with lock:
            current,a=get(d['id'])
            if current['state']!='review' or current['info']!=r['info']:
                return jsonify(error='模型已返回，但材料已变更。结果未覆盖新内容。'),409
            a.pop('aiIssue',None)
            a['advice']=result
            save(d['id'],'review',a)
            view=review_data(get(d['id'])[0])
            result=dict(result,applied={k:view.get(k,'') for k in ('kind','work','tier','ym','title','project','subproject','issuer','level')})
    return result,code


from migration import register,LIMIT
register(app,db,root,lock,write_indexes)

def run():
    from waitress import serve
    pool.submit(check_existing_dates)
    pool.submit(upgrade_existing)
    print('http://127.0.0.1:'+str(port),flush=True)
    serve(app,host='127.0.0.1',port=port,threads=5,max_request_body_size=LIMIT+1024)

if __name__=='__main__':run()











