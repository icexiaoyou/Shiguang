# Copyright (C) 2026 Yu Junzhan | SPDX-License-Identifier: AGPL-3.0-only
# Additional attribution term under AGPL-3.0 section 7(b): see NOTICE.
import re,datetime
KINDS={'著作':('著作名称','成果类型'),'课题':('课题名称','课题阶段'),'竞赛':('教师竞赛名称','获奖等级'),'指导':('学生竞赛名称','获奖等级或指导奖项'),'其它':('成果名称','成果说明'),'待核':('材料名称','待核内容')}
WORKS=('专利','软著','论文','书')
TIERS=('国家级','省级','市级','区级','校级')

def suggest_tier(lines):
    # 限定在题头和赛段，避开人员所在单位、主办方和参考文献。
    text='，'.join(re.sub(r'\s+','',t) for t,c,y in lines if c>=.82 and
                  not re.search(r'主办|承办|组委会|学校[:：]|单位[:：]|教育局|参考文献|推荐参加|入围下一',t))
    stage=r'(?:选拔赛|总决赛|分赛|复赛|决赛|初赛|预赛)'
    phases=[('国家级','全国'+stage),('省级','省(?:级)?'+stage+'|省赛(?!区)|省赛区'),
            ('市级','市(?:级)?'+stage+'|市赛(?!区)|市赛区'),
            ('区级',r'(?<![赛地片辖社园新])区(?:级)?'+stage+r'|(?<![赛地片辖社园新分])区赛(?!区)'),
            ('校级','校(?:内|级)'+stage+'|校赛')]
    for patterns,hint in [(phases,'获奖赛段'),([(t,t) for t in TIERS],'材料明示')]:
        found={t for t,p in patterns if re.search(p,text)}
        if len(found)>1:return '','出现多个级别，请核对获奖赛段'
        if found:return found.pop(),hint
    if re.search('区域赛|赛区|分区赛|选拔赛|地区赛|片区赛|国际|世界',text):return '','请核对实际获奖范围'
    found={t for t,p in [('国家级','全国'),('省级','全省'),('市级','全市'),('区级','全区'),('校级','全校|校内')]
           if re.search('(?:'+p+r')[^，。]{0,26}(?:比赛|竞赛|大赛|评比|评选|课题|联赛|挑战赛)',text)}
    if len(found)==1:return found.pop(),'根据活动范围推测，请核对'
    return '','未明确级别，可留空'

DIGITS=str.maketrans('零〇○O一二三四五六七八九壹贰叁','0000123456789123')
def dates(lines,enhanced=False):
    result=[]
    for t,c,y in lines:
        if y<.065 or re.search('打印|下载|查询|编号|证书号|有效期|网址|截止|https?:|到期|学年度|[0-9]{1,2}:[0-9]{2}',t,re.I):continue
        s=t.translate(DIGITS).replace('十2月','12月').replace('十1月','11月').replace('十月','10月')
        for m in re.finditer(r'(?<![A-Za-z0-9])((?:19|20)\d\d)(?:年|[./-])(\d{1,2})(月|(?=\D|$))',s):
            yy,mm=map(int,m.groups()[:2])
            if not 1<=mm<=12 or yy>datetime.date.today().year+1:continue
            if '年' in m[0] and not m[3]:continue
            if re.search(r'\d{4}[-—至]$',s[:m.start()]):continue
            explicit=bool(re.search('发证日期|颁发日期|签发日期|落款|授予日期|发证时间|颁证日期|颁发时间|签发时间|填发日期',t))
            body=bool(re.search(r'参加|比赛|举办|大赛|荣获|培训|活动时间|评选|竞赛|参赛|于\d|赛程|开赛',t))
            foot=explicit or (y>=.60 and not body and (len(t)<=16 or re.search('委员会|组委会|研究院|教育局|协会|学会',t)))
            rank=3 if explicit else (2 if foot else 1)
            result.append((rank,int(bool(m[3])),int(enhanced and c>=.85),float(c),y,f'{yy:04}-{mm:02}',m[0]))
    return result

def choose_date(pages,footers=None):
    candidates=[]
    for n,page in enumerate(pages[:3]):
        records=dates(page)
        if footers and n<len(footers):records.extend(dates(footers[n],True))
        candidates.extend((d,n+1) for d in records)
    if not candidates:return '','未识别到完整年月',[]
    candidates.sort(key=lambda p:(p[0][0],-p[1],p[0][1],p[0][2],p[0][3],p[0][4]),reverse=True)
    d,p=candidates[0]
    source='落款' if d[0]>1 else '正文'
    notes=[]
    if d[0]==1:notes.append('未检出明确落款，请核对正文日期')
    if d[3]<.85:notes.append('年月识别置信度低')
    if any(x[0]==d[0] and x[5]!=d[5] and n==p for x,n in candidates):notes.append('同一区域有不同日期，请核对')
    return d[5],f'第{p}页 · {source}'+('（局部识别）' if d[2] else '')+' · '+d[6],notes

def classify(text,old,level):
    if old=='课题研究' or re.search(r'课题.{0,10}(?:立项|开题|结项|结题)|结题证书|立项证书|结项证书',text):return '课题',''
    if re.search('专利证书|专利号|专利权人|申请专利号',text):return '著作','专利'
    if re.search('软件著作权|软件登记号|著作权登记证书.*软件|软件名称.*登记号',text):return '著作','软著'
    if re.search('丛书.{0,50}编写|编写.{0,50}丛书|图书在版编目|ISBN|图书出版',text,re.I):return '著作','书'
    if old=='论文发表' or re.search('论文发表|论文录用|发表证明|稿件录用',text):return '著作','论文'
    if old=='教学活动' and not re.search('等奖|获奖证书',text):return '其它',''
    if old=='获奖证书' or re.search('优秀指导|优秀教练|发明奖|优秀组织单位|比赛|大赛|竞赛',text):
        if re.search('科技辅导员创新成果|教师组|教师类|教学能力|教学案例|教学技能|命题比赛|教师教学|教师基本功|教师竞赛|教师技能|教师赛道|教师个人赛',text):return '竞赛',''
        if re.search('指导教[师练]|指导老师|辅导教师|辅导老师|优秀教练|优秀指导|参赛学生|学生姓名|学生组|中学组|高中组|初中组|小学组|同学|中学生|青少年|少年儿童|大学生',text):return '指导',''
        if re.search('老师|教师在|教师参加|教师获|教师.*比赛|教学.*赛',text):return '竞赛',''
        return '待核',''
    if re.search('荣誉称号|青年人才|荣誉证书|优秀个人|人才认定|公开课|示范课|讲座|培训证书|先进个人',text):return '其它',''
    return '待核',''

def suggest_issuer(lines):
    # 优先读明确的颁发字段。落款候选要求置信度、位置和机构后缀同时满足。
    explicit,footer=[],[]
    for raw,conf,y in lines:
        t=re.sub(r'\s+','',raw)
        m=re.fullmatch(r'(?:颁发|发证|颁证|授予|颁奖|签发)(?:单位|机构|机关)[：:]?(.{3,120})',t)
        if m and conf>=.88:
            explicit.append(m[1])
        elif (conf>=.93 and y>=.64 and not re.search('学校名称|工作单位|参赛单位|所在单位|作者|主办|承办|指导教师|老师|同学|编号|[:：，,。]',t)
              and re.fullmatch(r'[\u4e00-\u9fff·（）()]{2,45}(?:委员会|组委会|协会|学会|研究院|教育局|教育厅|教育部|出版社|杂志社|人民政府|基金会|联合会|知识产权局|版权局|科技局)',t)):
            footer.append(t)
    names=list(dict.fromkeys(explicit or footer))
    return names[0] if len(names)==1 else ''

def suggest(pages,footers=None):
    lines=[(re.sub(r'\s+','',t),c,y) for page in pages[:3] for t,c,y in page]
    texts=[t for t,c,y in lines]
    s=''.join(texts)
    title=level=''
    kind='获奖证书'
    notes=[]
    if (len(pages)>=5 and re.search('论文|关键词|参考文献|期刊|学术|摘要', ''.join(t for p in pages for t,c,y in p))) or re.search(r'ISSN|CN\d{2}|期刊|国内统一刊号|关键词|参考文献|刊登|发表证明|稿件录用',s,re.I) or (len(lines)>100 and len(pages)>1 and '荣誉证书' not in s):
        kind='论文发表'
        titles=re.findall('《([^《》]{3,70})》',s)
        title=next((x for x in titles if len(x)>=10),'')
        level=next((x for x in titles if len(x)<10 and x!=title),'')
        notes.append('请核对文章题目、刊名和页码')
    elif re.search('结题|结项证书|立项证书|课题研究|课题名称',s) and '等奖' not in s:
        kind='课题研究'
        m=re.search(r'《([^》]{3,70})》',s)
        title=m[1] if m else ''
        level='结题' if '结题' in s else ('结项' if '结项' in s else ('立项' if '立项' in s else ''))
    elif '著作权登记证书' in s:
        kind='其他成果'
        level='著作权登记'
    elif re.search(r'示范课|公开课|培训学时|培训证书|授课|讲座',s) and '等奖' not in s:
        kind='教学活动'
        m=re.search(r'《([^》]{2,65})》',s)
        title=m[1] if m else ''
        level=next((x for x in ['示范课','公开课','授课','讲座','培训'] if x in s),'')
    else:
        prizes=r'优秀指导(?:教师|老师|教练|员)(?:奖)?|优秀组织(?:单位|奖)|最佳[一-龥]{1,6}奖|[特一二三四壹贰叁]等奖|优秀奖|优胜奖|[金银铜]奖|第[一二三四五六七八九十\d]+名'
        found=[]
        for t,c,y in lines:
            for x in re.findall(prizes,t):
                found.append((x.translate(str.maketrans('壹贰叁','一二三')),c))
        if found:
            level=found[0][0]
            if len(set(x[0] for x in found))>1 or found[0][1]<.84: notes.append('请核对获奖等级')
        endings=r'(?:大赛|比赛|竞赛|挑战赛|选拔赛|联赛|评比|评选活动|展示活动|交流活动|嘉年华活动)(?:全国总决赛|总决赛|决赛|区域赛|市选拔赛|广东省选拔赛)?'
        choices=[]
        for i,(t,c,y) in enumerate(lines):
            if '不作为' in t or '组委会' in t or '委员会' in t:continue
            a=re.split(r'在|参加|参与|荣获|获得|[：:，。“”《》]',t)
            for part in a:
                match=re.search(r'^[\w·（）()\-]{3,46}?'+endings,part)
                if not match:continue
                name=match[0]
                if re.search('同学|老师|姓名|教师指导|证书编号|学生姓名',name):continue
                score=(2 if re.search('全国|市|省|区|世界|第.+届|20[12]',name) else 0)+(1 if y<.6 else 0)+c
                choices.append((score,-i,name,c))
        if choices:
            _,_,title,confidence=max(choices)
            if confidence<.85 or title.startswith(('比赛','暨','赛项')):notes.append('请核对比赛全称')
        elif not level and '奖' not in s:
            kind='其他成果'
    date,reason,flags=choose_date(pages,footers)
    notes.extend(flags)
    if len(pages)>1:notes.append('多页材料需确认页码')
    kind,work=classify(s,kind,level)
    if kind=='待核':notes.append('请判断材料类别或参赛主体')
    if kind=='著作':
        if work!='论文':level=work
        if work=='软著' and not title:
            m=re.search(r'软件名称[：:]?(.{2,55}?)(?:著作权人|版本号|开发完成|登记号)',s)
            if m:title=m[1]
        if work=='论文' and not level:level='论文'
    for value,label in zip((date,title,level),('年月',*KINDS[kind])):
        if not value:notes.append('缺少'+label)
    tier,source=suggest_tier(pages[0][:35] if pages else [])
    return dict(issuer=suggest_issuer(pages[0]) if pages else '',kind=kind,work=work,tier=tier,tierSource=source,ym=date,dateSource=reason,title=title,level=level,notes=list(dict.fromkeys(notes)))

def people(pages):
    result={}
    for key,pattern in [('teachers','指导教师|指导老师|辅导教师|辅导老师'),('students','参赛学生|参赛选手|学生姓名|获奖学生')]:
        names=[]
        for t,c,y in pages[0]['lines']:
            if c<.80:continue
            m=re.fullmatch('(?:'+pattern+r')[:：]([\u4e00-\u9fff、，,；;]{2,50})',re.sub(r'\s+','',t))
            if not m:continue
            for name in re.split('[、，,；;]',m[1]):
                if 2<=len(name)<=4 and not re.search('同学|学校|老师|中学|小学|单位|教师|指导|学院|学生|优秀|参赛',name):
                    names.append(name)
        result[key]='、'.join(dict.fromkeys(names))
    return result




# 对同一页面的彩色和增强识别结果分别取证，不混合两遍文字去拼人名。
def clean_lines(lines):
    return [(re.sub(r'\s+','',t),c,y) for t,c,y in lines if c>=.84 and t.strip()]

ORG_END=r'(?:组织委员会|委员会|组委会|研究院|研究会|学会|协会|教育局|教育厅|教育部|教科院|教研院|出版社(?:有限公司)?|杂志社|人民政府|基金会|联合会|知识产权局|版权局|科技局|办公室|中心|学院|中学|大学|学校|小学)'
def issuer_from_page(lines,extra):
    label=re.compile(r'(?:颁发|发证|颁证|授予|颁奖|签发)(?:单位|机构|机关)[：:]?(.{3,120})')
    named=[]
    for t,c,y in clean_lines(lines)+clean_lines(extra):
        m=label.fullmatch(t)
        if m and c>=.88:named.append(m[1])
        if c>=.96 and y<.21 and t.endswith(('版权局','知识产权局')) and re.fullmatch('[一-龥]{5,20}',t):
            if any('登记证书' in x or '专利证书' in x for x,_,_ in lines):named.append(t)
    if named:return '、'.join(dict.fromkeys(named))[:120]
    for group in (extra,lines):
        matches=[]
        for t,c,y in clean_lines(group):
            if not .62<=y<=.97 or c<.925:continue
            if t in ('组织委员会','竞赛委员会','教育科学研究院','创新大赛组织委员会','大赛组委会','赛事组委会'):continue
            if group is lines and sum(t==v.strip() for v,_,_ in lines)>3:continue
            if re.search('参赛|所在单位|指导|辅导|主办|承办|推荐|学校名称|编号|教师|老师|同学|印制|发证日期|不作为|本活动|本次|名单|赛项',t):continue
            if re.fullmatch(r'[\u4e00-\u9fff·（）()]{2,48}'+ORG_END,t):
                if t.startswith(('市','区','省','委员会','学校','教育科学研究院')) and len(t)<10:continue
                matches.append((t,c,y))
        # 一条完整名称及其重复水印片段只记一次。
        matches=[x for x in matches if not any(x[0]!=t and t.endswith(x[0]) for t,c,y in matches)]
        names=list(dict.fromkeys(re.sub(r'(?<=协会)(?=共青团)','、',x[0]) for x in matches))
        if len(names)==1:return names[0]
        if len(names)>1:
            # 只有同一落款行、各自完整的并列机构才能合并。
            if not extra or group is not extra:continue
            if max(y for t,c,y in matches)-min(y for t,c,y in matches)<=.025 and all(len(t)>=5 and c>.95 for t,c,y in matches):
                value='、'.join(names)
                if len(value)<=120:return value
    return ''

def extract_people(lines,kind,level):
    result={'teachers':[],'students':[]}
    def add(key,value):
        value=re.sub(r'^.{1,25}(?:中学校|中学|小学|学校|高级中学|附中|学院|大学)','',value)
        names=[x.strip() for x in re.split(r'[、,，;；|｜丨/]+',value.strip('：:。;；，,')) if x]
        if not names or len(names)>24:return
        for n in names:
            if not re.fullmatch('[一-龥]{2,4}',n) or re.search('学校|教师|指导|老师|同学|姓名|学生|中学|班级|优秀|证书|奖项|奖状|项目|单位|比赛|获奖|作品|荣誉|团队|参赛|小组|高中|学校|通知|活动|冠军|颁发|科技|教育|研究院|办公室|委员会|学会|选手|级别|成员|辅导|小学|名单|名称|签发|时间|特发|特此|赛项|类別|主题|类别|单位|赛道|负责人|主办|校长|以上|中心',n):return
        result[key].extend(names)
    fields={'teachers':'指导教师|指导老师|辅导教师|辅导老师|指导教练|指导教师姓名|教师姓名|参赛教师|获奖教师|授课教师',
            'students':'参赛学生|学生姓名|获奖学生|学生名单|参赛学生姓名'}
    if kind=='指导':fields['students']+='|小组成员|参赛选手|参赛队员|参赛队员姓名|队员姓名|学生成员'
    if kind=='竞赛':fields['teachers']+='|参赛选手|参赛人员|实施者'
    if kind=='课题':fields['teachers']+='|课题负责人|课题主持人|负责人|主持人'
    clean=clean_lines(lines)
    for i,(t,c,y) in enumerate(clean):
        if c<.87:continue
        if .22<y<.45 and c>=.94 and i+1<len(clean):
            second,conf,pos=clean[i+1]
            # 学校及跨行名单必须有落款冒号和独立的指导教师字段。
            if kind=='指导' and '指导' not in level and any(re.match('(?:指导|辅导)(?:教师|老师)[：:]',v) for v,_,_ in clean):
                if re.fullmatch('[一-龥]{2,4}[：:]',t) and re.match('(?:你|您|所|创|制|报送|提交|完成|设计|撰写|申报|参赛).{0,8}《',second):
                    add('students',t)
                if re.search('中学|小学|学校',t) and '、' in t and conf>=.94 and 0<pos-y<.09 and re.fullmatch('[一-龥、]+[:：]',second):
                    add('students',t+second)
            if kind=='竞赛' and re.fullmatch('[一-龥]{2,24}(?:中学|小学|学校)[一-龥]{2,4}[:：]',t) and second.startswith('在'):
                add('teachers',t)

        for key,labels in fields.items():
            m=re.fullmatch('(?:'+labels+')[：:](.*)',t)
            if m:
                val=m[1]
                if not val and i+1<len(clean) and abs(y-clean[i+1][2])<.025:val=clean[i+1][0]
                add(key,val)
        if .19<y<.60 or (.12<y<=.19 and c>=.90 and re.fullmatch(r'[一-龥]{2,4}(老师|同学)[:：]',t)):
            m=re.fullmatch(r'(.{2,70}?)(同学|老师|教师)[：:]?',t)
            if m:add('students' if m[2]=='同学' else 'teachers',m[1])
            if re.search('优秀指导|优秀教练',level) and c>.94 and .28<y<.49:
                if re.fullmatch(r'[一-龥]{2,4}[:：]',t):add('teachers',t)
                if i+1<len(clean) and re.fullmatch(r'[一-龥]{2,4}',t) and re.match(r'在(?:[“第]|20\d\d)|老师[：:]',clean[i+1][0]):add('teachers',t)
            if kind=='指导' and '指导' not in level and c>=.94 and re.fullmatch('[一-龥]{2,4}(?:、[一-龥]{2,4})+[：:]',t) and .22<y<.37:
                add('students',t)
    return {key:'、'.join(dict.fromkeys(names)) for key,names in result.items()}

def same_line_teachers(raw,extra,current):
    # 原图分成两块、增强图合成一行时，两遍字序及位置均须一致。
    first=clean_lines(raw)
    for i,(t,c,y) in enumerate(first[:-1]):
        m=re.fullmatch(r'(?:指导|辅导)(?:教师|老师)[:：]([一-龥]{2,4})',t)
        if not m or m[1]!=current or c<.94:continue
        nxt,conf,pos=first[i+1]
        if abs(pos-y)>.008 or conf<.94 or not re.fullmatch('[一-龥]{2,4}',nxt):continue
        if not any(v==t+nxt and score>=.94 and abs(h-y)<.015 for v,score,h in clean_lines(extra)):continue
        candidate=extract_people([(t+'、'+nxt,c,y)],'指导','')['teachers']
        if candidate:return candidate
    return current

def event_name(lines,kind,old):
    # 题头、正文、竞赛级别往往分行。只拼接相邻正文，避开刊号和页脚。
    clean=clean_lines(lines)
    if kind=='著作':
        intro=''.join(t for t,c,y in clean if .20<y<.49)
        series=re.search(r'出版的[“《]([^”》]{3,50})[”》].{0,12}书名',intro)
        if series and 'ISBN' in intro:return series[1]
    if kind in ('课题','著作'):
        key='课题名称|项目名称' if kind=='课题' else '软件名称|专利名称'
        for t,c,y in clean:
            m=re.fullmatch('(?:'+key+')[：:](.{3,70})',t)
            if m:return m[1]
    if kind not in ('竞赛','指导'):return old
    text=''.join(t for t,c,y in clean if .22<=y<=.64 and not re.search('教育科学研究院|组委会|委员会',t))
    pattern=r'在[“「]?([^，。：:、》]{4,68}(?:大赛|比赛|竞赛|活动|选拔赛|决赛)(?:[（(][^）)]{1,15}[）)])?)[”」]?中(?=[，,荣获。])'
    m=re.search(pattern,text)
    if m:
        matched=m[1]
        if not re.search('作品|老师|姓名|同学|教师指导|负责|参加的|学生姓名|[?？]',matched):
            return matched
    m=re.search(r'(第[一二三四五六七八九十百0-9]{1,5}届[^，。：]{2,29}?(?:创新大赛|比赛|竞赛))',text)
    if not old and m:return m[1]
    for i,(t,c,y) in enumerate(clean):
        if y<.35 and re.fullmatch(r'[^，:：]{4,48}(?:科学调查体验活动|创客节活动|展示活动|嘉年华活动|科技创新活动)',t):
            return t
        if y<.58 and re.fullmatch('[^，:：]{4,45}大赛[-—－][^，:：]{3,23}大赛',t):
            stage=next((v.split('：')[-1] for v,_,_ in clean if re.fullmatch('竞赛级别：[^，：]{2,12}选拔赛',v)),'')
            return t+stage
    return old

def event_tier(title,issuer,kind):
    if not title or kind not in ('指导','竞赛','课题','其它'):return ''
    if re.search('区域赛|片区赛|分区赛|赛区|地区赛',title):return ''
    if re.search('全国总决赛|全国决赛',title):return '国家级'
    if re.search(r'省(?:级)?选拔赛',title):return '省级'
    if re.search(r'市(?:级)?选拔赛',title):return '市级'
    if re.search(r'(?<![赛地片社园])区选拔赛',title):return '区级'
    # 无行政后缀的地名须有落款佐证，不能把全国比赛的地方选拔当成全国奖。
    for region,unit in re.findall(r'(?:^|、)([一-龥]{2,6}?)(省|市|区)',issuer):
        if region+'选拔赛' in title:return unit+'级'
    if re.search('世界|国际|选拔赛|分赛',title):return ''
    name=re.sub(r'^(?:20\d\d年?|第[一二三四五六七八九十百0-9]+届|[“《])+','',title)
    if re.match(r'^(?:[一-龥]{2,5}市)?[一-龥]{1,6}(?<!地|赛|社|园|片)区(?=20\d\d|第|首届|青少年|中小学|教育|教师)',name):return '区级'
    if re.match(r'^[一-龥]{2,6}省(?=20\d\d|第|青少年|中小学|教育|教师|少年儿童|中学生)',name):return '省级'
    if re.match(r'^[一-龥]{2,6}市(?=20\d\d|第|青少年|中小学|教育|教师)',name):return '市级'
    return ''

def prize_from_lines(lines):
    clean=clean_lines(lines)
    for i,(t,c,y) in enumerate(clean):
        if not .27<y<.74 or c<.91:continue
        award=re.search(r'荣获[“「]([一-龥]{2,10}奖)[”」]',t) or re.search(r'(创新[一-龥]{1,6}奖)[，,。]',t)
        if award:return award[1]
        if i and t.startswith('等奖') and clean[i-1][0][-1:] in ('特','一','二','三') and y-clean[i-1][2]<.1:
            return clean[i-1][0][-1]+'等奖'
    return ''

def refine(a,extra=(),band=()):
    if a.get('edited') or not a.get('pages') or len(a['pages'])>1:return
    raw=a['pages'][0]['lines']
    kind=a['kind']
    a['issuer']=issuer_from_page(raw,extra)
    if band:
        precise=issuer_from_page([],band)
        for t,c,y in clean_lines(band):
            # 两遍各缺一字时，保留能还原机构名称的证据和复核提示。
            if c>=.90 and t.endswith('教育科学研究院') and a['issuer']==t.replace('教育科学','教育学'):
                precise=t
            if c>=.94 and t.endswith('教育科学动究院') and any(v==t.replace('动究院','究院') for v,_,_ in extra) and not a['issuer']:
                precise=t.replace('动究院','研究院')
                a['notes'].append('印章遮挡，请核对颁发单位')
        if precise and (not a['issuer'] or (len(precise)>len(a['issuer']) and precise[:3]==a['issuer'][:3])):
            a['issuer']=precise
    if not a.get('level') and kind in ('竞赛','指导'):
        a['level']=prize_from_lines(raw) or prize_from_lines(extra)
    for group in (raw,extra):
        if not group:continue
        a['title']=event_name(group,kind,a.get('title',''))
    if a.get('tierSource') not in ('材料明示','获奖赛段','人工核对'):
        tier=event_tier(a['title'],a.get('issuer',''),kind)
        if kind=='课题':
            for t,c,y in clean_lines(raw)+clean_lines(extra):
                if c<.94:continue
                if re.match(r'(?:项目|课题)类别[：:].*校本课题',t):tier='校级'
                if re.match(r'(?:项目|课题)类别[：:]全国教育科学规划',t):tier='国家级'
        if tier:a.update(tier=tier,tierSource='名称及获奖赛段')
    for group in (raw,extra):
        if not group:continue
        for field,candidate in extract_people(group,kind,a['level']).items():
            if candidate and not a.get(field):a[field]=candidate
    if a.get('teachers') and extra:
        a['teachers']=same_line_teachers(raw,extra,a['teachers'])
    if kind=='指导' and not a.get('students') and any(re.search(r'[一-龥]{6,}同学[:：]?$',t) for t,c,y in clean_lines(extra) if .2<y<.55):
        a['notes'].append('请核对学生姓名分隔')
    if a['issuer'] and any(t in ('组织委员会','组委会') and y>.65 for t,c,y in clean_lines(extra)) and '委员会' not in a['issuer'] and '组委会' not in a['issuer']:
        a['notes'].append('请核对联合颁发单位')
    if (not a['ym'] or '落款' not in a.get('dateSource','')) and (band or extra):
        verified=[]
        for t,c,y in band:
            # 手写的圆圈被识别为“の”时，须在同一区域读出其余相同的年月字符。
            if re.fullmatch('二の[一二三四五六七八九〇零]{2}年[一二三四五六七八九十]{1,2}月',t) and any(len(v)==len(t) and v[0]==t[0] and v[2:]==t[2:] and abs(pos-y)<.1 for v,_,pos in extra):
                verified.append((t.replace('の','〇'),min(.84,c),y))
        ym,source,flags=choose_date([verified+list(band)+list(extra)])
        if ym and '落款' in source:
            a.update(ym=ym,dateSource=source+' · 增强识别')
            a['notes']=[n for n in a['notes'] if n!='未检出明确落款，请核对正文日期']
            a['notes'].extend(flags)
    if '请核对比赛全称' in a['notes'] and len(a['title'])>=8 and all('在'+a['title']+'中' in ''.join(t for t,c,y in clean_lines(g)) for g in (raw,extra)):
        a['notes'].remove('请核对比赛全称')
    a['notes']=list(dict.fromkeys(a['notes']))
    a['recognitionVersion']=2
    # 原先的缺项信息按增强后数据重算，冲突、草稿及人工核对提示继续保留。
    missing={'缺少年月'}|{'缺少'+name for pair in KINDS.values() for name in pair}
    a['notes']=[note for note in a['notes'] if note not in missing]
    for value,label in zip((a['ym'],a['title'],a['level']),('年月',*KINDS[kind])):
        if not value:a['notes'].append('缺少'+label)

def matched_byline(pages,teachers,students):
    """目录和正文都要出现同一标题及作者，单次正文提及不作作者依据。"""
    matches=[]
    for j,body in enumerate(pages[1:5],1):
        index=[p for p in pages[:j] if p]
        for i,(title,c,y) in enumerate(body):
            if not (.08<=y<=.34 and c>=.95 and 8<=len(title)<=70 and re.search('[一-龥]{3}',title)):continue
            if re.search(r'[\[\]〈〉《》。/\\:*?"<>|]|^第.{1,4}期|参考文献|作者简介|https?',title):continue
            for previous in index:
                for n,(item,score,_) in enumerate(previous[:-1]):
                    if item!=title or score<.95:continue
                    ref,conf,_=previous[n+1]
                    if conf<.94 or not re.fullmatch('[一-龥、，,·]{2,48}',ref):continue
                    names=[name for name in teachers|students if name in ref and any(
                        name in t and ct>=.85 and 0<=pos-y<.10 and not re.search(r'\[|参考文献|摘要|引用',t)
                        for t,ct,pos in body[i+1:i+11])]
                    if names:matches.append((title,tuple(sorted(names))))
    return matches[0] if len(set(matches))==1 else ('',())

def paper_fields(a,pages,teachers,students):
    explicit=publication_values('\n'.join(t for page in pages for t,c,y in page if c>=.92))
    if explicit:
        a.update(explicit)
        if 'ym' in explicit:a['dateSource']='期刊明确发表年月'
        if 'title' in explicit:a['notes']=[n for n in a['notes'] if n not in ('缺少著作名称','缺少证书名称')]
    # 引文和页眉会同时包含年月。仅采用带刊名的页眉页脚，不使用参考文献内的年月。
    periods=[]
    for page in pages[:5]:
        for line,c,y in page:
            if c<.92 or not (y<.135 or y>.915) or len(line)>38:continue
            if re.search(r'[\[\]，。]|https?|收稿|投稿|访问|参考文献',line):continue
            m=re.search(r'(?<!\d)((?:19|20)\d{2})[./年](0?[1-9]|1[0-2])(?!\d)',line)
            if m and re.search('[一-龥]{2,}',line.replace(m[0],'')):
                periods.append(f'{m[1]}-{int(m[2]):02}')
    if len(periods)>=2 and len(set(periods))==1 and 'ym' not in explicit and '落款' not in a.get('dateSource',''):
        a.update(ym=periods[0],dateSource='期刊页眉页脚交叉核对')
        a['notes']=[x for x in a['notes'] if x not in ('未检出明确落款，请核对正文日期','同一区域有不同日期，请核对','年月识别置信度低')]
    if not a.get('issuer'):
        pubs={t.split('：',1)[1] for page in pages[:2] for t,c,y in page if c>=.95 and
              re.fullmatch(r'(?:编辑出版|出版单位|出版机构)：[一-龥]{3,36}(?:出版社|中心|编辑部|期刊社|杂志社|有限公司)',t)}
        if len(pubs)==1:a['issuer']=pubs.pop()
    title,names=matched_byline(pages,teachers,students)
    if title:a['title']=title
    return names

def document_fields(a,teachers,students):
    if a.get('edited') or not a.get('pages'):return
    pages=[clean_lines(p['lines']) for p in a['pages'][:5]]
    known=teachers|students
    names=[]
    if a.get('kind')=='著作':
        if a.get('work')=='论文':
            names=paper_fields(a,pages,teachers,students)
        else:
            for t,c,y in pages[0]:
                if c<.94:continue
                m=re.fullmatch(r'(?:著作权人|专利权人|发明人|作者)[：:]([一-龥、，,]{2,50})',t)
                if m:names.extend(n for n in re.split('[、，,]',m[1]) if n in known)
                proof=re.match(r'兹证明([一-龥]{2,4})[（(]身份证',t)
                if proof and proof[1] in known:names.append(proof[1])
    if a.get('kind')=='其它':
        for t,c,y in pages[0]:
            if c<.92:continue
            if not a.get('tier') and re.search('在我校|本校组织|校内公开课',t) and re.search('中学$|小学$|学校$',a.get('issuer','')) and re.search('示范课|公开课|授课|展示课',a.get('level','')):
                a.update(tier='校级',tierSource='授课地点与校方落款')
            m=re.fullmatch(r'授课教师[：:](?:.{2,24}(?:中学|小学|学校))?([一-龥、，,]{2,48}?)老师[;；。]?',t)
            if m:
                authors=re.split('[、，,]',m[1])
                if all(re.fullmatch('[一-龥]{2,4}',x) and not re.search('学校|中学|老师|教师',x) for x in authors):
                    names.extend(authors)
        if names and not a.get('teachers'):a['teachers']='、'.join(dict.fromkeys(names))
    if names and a.get('kind')=='著作':
        for role,confirmed in [('teachers',teachers),('students',students)]:
            if not a.get(role):
                a[role]='、'.join(dict.fromkeys(n for n in names if n in confirmed))

def publication_values(text):
    """仅提取有明确标签的论文元数据，避免把签发日当作发表日。"""
    values={}
    for key,pattern in [
        ('title',r'(?:论文题目|文章题目|论文名称)[：:]\s*《([^》\n]{2,70})》'),
        ('level',r'(?:发表于|发表刊物[：:]|刊名[：:])\s*《([^》\n]{2,32})》'),
        ('issuer',r'(?:编辑出版|出版单位|出版机构)[：:]\s*([一-龥]{2,45}(?:出版社|期刊社|编辑部|杂志社|中心|有限公司))')]:
        found=set(re.findall(pattern,text))
        if len(found)==1:values[key]=found.pop()
    dates_found={(y,int(m)) for y,m in re.findall(r'(?:发表年月|发表日期|发表时间|出版年月|刊期)[：:]\s*((?:19|20)\d\d)[年./-](0?[1-9]|1[0-2])(?:月|\b)',text)}
    if len(dates_found)==1:
        year,month=dates_found.pop()
        values['ym']=f'{year}-{month:02}'
    return values

# 赛区是独立字段，不能从参赛学校或落款地址推断。
PROVINCES=set('北京 天津 上海 重庆 河北 山西 辽宁 吉林 黑龙江 江苏 浙江 安徽 福建 江西 山东 河南 湖北 湖南 广东 海南 四川 贵州 云南 陕西 甘肃 青海 台湾 内蒙古 广西 西藏 宁夏 新疆 香港 澳门'.split())
CITIES=set('广州 深圳 珠海 汕头 佛山 韶关 湛江 肇庆 江门 茂名 惠州 梅州 汕尾 河源 阳江 清远 东莞 中山 潮州 揭阳 云浮 杭州 南京 苏州 宁波 厦门 青岛 成都 武汉 西安 长沙 福州 郑州 济南 大连 沈阳 合肥 南昌 昆明 南宁 海口 哈尔滨 石家庄 太原 贵阳 兰州 西宁 长春 银川 拉萨 呼和浩特 乌鲁木齐'.split())

def zone_level(value):
    region=re.sub(r'(?:分赛区|赛区|分赛场|赛段|赛站|站)$','',re.sub(r'\s+','',value.strip('。；， ')))
    if region in ('华南','华北','东北','华东','西北','西南','华中','全国','区域','地区','大湾区','粤港澳大湾区','港澳台'):return ''
    if re.fullmatch(r'[一-龥]{2,18}',region) is None:return ''
    if region.endswith(('自治区','特别行政区')) or region.rstrip('省市') in PROVINCES:return '省级'
    if region.endswith(('地区','片区','大区','园区','分区','赛区')):return ''
    if region.endswith(('区','县','旗')):return '区级'
    if region.endswith(('市','自治州')) or region in CITIES:return '市级'
    if region.endswith('省'):return '省级'
    return ''

def event_fields(lines):
    clean=[(re.sub(r'\s+','',t),y) for t,c,y in lines if c>=.88 and t.strip()]
    names=set()
    zones=set()
    for i,(t,y) in enumerate(clean):
        if re.fullmatch(r'(?:所属|参赛|比赛|竞赛)?(?:赛|分赛|赛区|赛项|项目|赛项名称|项目名称)[:：]?',t):
            for v,pos in clean[i+1:i+4]:
                if abs(pos-y)>.022:break
                t+=v
                if not re.fullmatch(r'(?:所属|参赛|比赛|竞赛)?(?:分?赛区|赛项名称|项目名称)[:：]?',t):break
        m=re.fullmatch(r'(?:参赛项目名称|参赛项目|竞赛项目|比赛项目|项目名称|赛项名称|子赛项|赛项)[：:](.{2,80})',t)
        if m and not re.search(r'姓名|编号|学校|教师|参赛单位|组别|[：:]',m[1]) and m[1].count('（')==m[1].count('）') and m[1].count('(')==m[1].count(')'):
            names.add(m[1])
        m=re.fullmatch(r'(?:(?:所属|参赛|所在|比赛|竞赛|获奖)?(?:分?赛区|赛站|分赛场)(?:名称)?|赛区所在地)[:：]?([一-龥]{2,20})',t)
        if m:zones.add(zone_level(m[1]))
        elif re.fullmatch(r'[一-龥]{2,10}(?:分赛区|赛区)',t):
            level=zone_level(t)
            if level:zones.add(level)
    return (names.pop() if len(names)==1 else '',zones.pop() if len(zones)==1 else '')

def title_pair(a):
    pages=a.get('pages',[])
    if len(pages)!=1 or a.get('kind') not in ('指导','竞赛'):return
    lines=pages[0].get('lines',[])
    title=''.join(a.get('title','').split())
    for first,second,third in zip(lines,lines[1:],lines[2:]):
        main,mid,last=[''.join(row[0].split()) for row in (first,second,third)]
        if not (main==title and main.endswith('赛') and 4<=len(mid)<=80 and 4<=len(last)<=80):continue
        if not (mid.endswith(('大赛','比赛','竞赛','挑战赛')) and last.endswith(('赛项','比赛','挑战赛','竞赛','组别'))):continue
        if len({main,mid,last})<3 or any(re.search('[：:，。]',x) for x in (mid,last)):continue
        if all(len(row)>=3 and row[1]>=.8 for row in (first,second,third)) and 0<second[2]-first[2]<.17 and 0<third[2]-second[2]<.17 and third[2]<.7:
            return [mid,last]

def event_suggestions(a):
    if a.get('kind') not in ('指导','竞赛') or a.get('edited') or len(a.get('pages',[]))!=1:return
    project,tier=event_fields(a['pages'][0]['lines'])
    pair=title_pair(a)
    advice=a.get('advice') or {}
    if pair:
        a.update(project=pair[0],subproject=pair[1])
    else:
        project=project or advice.get('project','')
        title=a.get('title','')
        if project and project!=title:
            if title.endswith(project):
                base=title[:-len(project)].rstrip(' ·_-—')
                if len(base)>=4 and base.endswith(('赛','活动','评选','评比')):a['title']=base
            if project not in a.get('title',''):a['project']=project
        if a.get('project') and a['project']==advice.get('project') and advice.get('subproject'):
            a['subproject']=advice['subproject']
    if not tier:
        title=re.sub(r'\s+','',a.get('title',''))
        m=re.search(r'(?:^|大赛|竞赛|比赛|[（(·—-])([一-龥]{2,9}?)(?:分?赛区)(?:[）)]|$|决赛|选拔赛)',title)
        if m:tier=zone_level(m[1])
    if tier and a.get('tierSource') not in ('材料明示','获奖赛段','人工核对'):
        a.update(tier=tier,tierSource='证书赛区')
    elif tier and a.get('tier') and a['tier']!=tier and '人工' not in a.get('tierSource',''):
        a['notes'].append('赛区与获奖赛段不同，请核对范围')

def award_organization(a):
    """只从单位奖证书的明确标签或正文前称谓提取，避开落款和参赛单位。"""
    if len(a.get('pages',[]))!=1:return ''
    lines=a['pages'][0].get('lines',[])
    if not re.search(r'优秀组织单位|优秀组织奖|最佳组织单位|先进集体|优秀集体|优秀参赛单位|优秀组织学校|优秀组织机构|优秀单位|获奖单位[:：]',a.get('level','')+''.join(t for t,_,_ in lines)):
        return ''
    found=set()
    for raw,confidence,y in lines:
        t=re.sub(r'\s+','',raw)
        if confidence<.93 or len(t)>120:continue
        tagged=re.fullmatch(r'(?:获奖单位|受奖单位|获奖学校|获奖机构)[:：](.{2,110})',t)
        if tagged:t=tagged[1]
        elif not (.13<=y<=.48 and re.fullmatch(r'[\u4e00-\u9fff0-9（）()·]{2,48}(?:中学|小学|大学|学校|学院|幼儿园|教育集团|少年宫|青少年活动中心)[:：]?',t)):
            continue
        t=t.rstrip('：:')
        if t!=a.get('issuer') and not re.match(r'主办|承办|组织单位|指导单位|参赛|颁发|协办|授予|在|来自',t):
            found.add(t)
    return found.pop() if len(found)==1 else ''
