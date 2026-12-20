# Copyright (C) 2026 Yu Junzhan | SPDX-License-Identifier: AGPL-3.0-only
# Additional attribution term under AGPL-3.0 section 7(b): see NOTICE.
"""只运行合成数据，在临时目录检查接口、图像和归档。"""
import os,tempfile,io,time,threading,json,http.server
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
with tempfile.TemporaryDirectory(dir='.') as folder:
    os.environ['WORKBENCH_HOME']=str(Path(folder).resolve())
    from app import app,pool,vault
    from app import issuer_tier,review_data
    for org,expected in [('中华人民共和国国家版权局','国家级'),('云川省计算机学会','省级'),('云川市教育局','市级'),('云川市星桥区教育科学研究院','区级'),('示例市第一中学','校级'),('青岚教育出版社有限公司',''),('星桥市教育局、云川省教育厅',''),('示例自治区教育厅','省级')]:
        assert issuer_tier(org)==expected,org
    sample=dict(kind='指导',title='示例比赛',level='一等奖',ym='2025-04',issuer='中国青少年科技中心',students='示例',notes=[],tier='')
    def review_sample(**patch):
        return review_data(dict(state='review',info=json.dumps(dict(sample,**patch))))
    assert review_sample()['tier']=='国家级' and review_sample()['notes']
    assert review_sample(tier='市级',tierSource='获奖赛段')['tier']=='市级'
    assert not review_sample(edited=True)['tier']
    print('PASS issuer suggestions and review guard')
    headers={'X-Workbench':'local'}
    client=app.test_client()
    def post(p,d):return client.post('/api/'+p,json=d,headers=headers)
    im=Image.new('RGB',(1500,1000),'white')
    draw=ImageDraw.Draw(im)
    for i,t in enumerate(['荣誉证书','全国青少年科技创新大赛','一等奖','2025年10月']):
        draw.text((750,200+190*i),t,font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',70),fill='black',anchor='mm')
    def upload(fmt):
        buf=io.BytesIO()
        if fmt=='pdf':im.save(buf,'PDF',resolution=150,save_all=True,append_images=[im])
        else:im.save(buf,fmt)
        buf.seek(0)
        return client.post('/api/upload',headers=headers,data={'file':(buf,'example.'+fmt)}).json['id']
    i=upload('png')
    j=upload('pdf')
    pool.submit(lambda:None).result(timeout=120)
    rows=client.get('/api/list').json['items']
    assert len(rows)==2 and rows[0]['count']==2 and rows[0]['notes'] and '缺少颁发单位' in rows[1]['notes'] and 'revision' not in rows[1]
    assert rows[1]['ym']=='2025-10' and rows[1]['level']=='一等奖'
    response=client.get('/preview/'+rows[1]['preview'])
    assert Image.open(io.BytesIO(response.data)).size==(960,640)
    response.close()
    print('PASS OCR + PDF + 960px preview')
    from fields import refine,issuer_from_page,event_tier
    from copy import deepcopy
    def proposal_for(lines,extra=(),kind='指导'):
        base=dict(kind=kind,title='',issuer='',tier='',level='一等奖',ym='',notes=[],
                  teachers='',students='',pages=[dict(lines=lines)])
        refine(base,extra)
        return base
    issued=[('示例市明川区教育科学研究院',.99,.74),('二〇二五年十一月',.99,.80)]
    noisy=[('示例市明川区教育科学研究院',.98,y) for y in (.12,.22,.52,.65,.85)]
    texts=[('示例中学张三、李四同学：',.99,.3),('在明川区2025年青少年',.99,.39),
           ('科技创新大赛中，荣获一等奖。',.98,.46),('指导老师：王五、赵六',.96,.55)]
    example=proposal_for(noisy+texts,texts+issued)
    assert example['ym']=='2025-11' and example['issuer']==issued[0][0]
    assert example['students']=='张三、李四' and example['teachers']=='王五、赵六'
    assert example['title']=='明川区2025年青少年科技创新大赛' and example['tier']=='区级'
    assert not issuer_from_page(noisy,[])
    assert not issuer_from_page([('参赛单位：示例中学',.99,.72),('组织委员会',.98,.82)],[])
    assert issuer_from_page([], [('示例市教育局',.99,.79),('示例市科学技术协会',.97,.8)])=='示例市教育局、示例市科学技术协会'
    assert event_tier('全国青少年科技创新大赛区域赛','示例市教育局','指导')==''
    assert event_tier('全国青少年科技创新大赛某省选拔赛','示例市教育局','指导')=='省级'
    assert proposal_for([('参赛选手：张三|李四｜王五',.99,.68)])['students']=='张三、李四、王五'
    assert proposal_for([('小组成员：张三，李四',.99,.53)])['students']=='张三、李四'
    assert proposal_for([('示例中学张三、李',.99,.31),('四、王五：',.98,.37),('指导教师：赵六',.99,.56)])['students']=='张三、李四、王五'
    assert proposal_for([('课题类别：2025年校本课题',.98,.31)],kind='课题')['tier']=='校级'
    assert proposal_for([('颁发机构：示例市教育局',.99,.7)],issued)['issuer']=='示例市教育局'
    for protected in [dict(example,edited=True),dict(example,pages=example['pages']*2)]:
        old=deepcopy(protected)
        refine(protected,[('颁发单位：另一机构',.99,.7)])
        assert protected==old
    split_names=[('指导老师：李四',.99,.62),('张三',.99,.621)]
    assert proposal_for(split_names,[('指导老师：李四张三',.99,.62)])['teachers']=='李四、张三'
    assert proposal_for(split_names,[('指导老师：李四王五',.99,.62)])['teachers']=='李四'
    from fields import document_fields
    from app import enhance_record
    title='数字化课堂中的分组学习'
    paper=dict(kind='著作',work='论文',ym='2018-01',dateSource='第2页 · 正文',title='引文中的书名',
               issuer='',notes=['未检出明确落款，请核对正文日期','多页材料需确认页码'],pages=[
               dict(lines=[('编辑出版：示例教育杂志社',.99,.4),(title,.99,.63),('张三、李四',.99,.66)]),
               dict(lines=[('教育学2025.1',.99,.09),('2025.1教育学',.99,.10),(title,.99,.18),
                           ('张三李四',.99,.23),('[2]某文，2018年1月',.99,.8)])])
    missing=deepcopy(paper)
    document_fields(paper,{'张三'},{'李四'})
    assert (paper['ym'],paper['title'],paper['issuer'])==('2025-01',title,'示例教育杂志社')
    assert paper['teachers']=='张三' and paper['students']=='李四' and paper['notes']==['多页材料需确认页码']
    missing['pages'][1]['lines'][1]=('教育学2024.11',.99,.08)
    missing['pages'][1]['lines'][3]=('其他作者',.99,.23)
    document_fields(missing,{'张三'},set())
    assert missing['ym']=='2018-01' and not missing.get('teachers')
    protected=dict(missing,edited=True)
    previous=deepcopy(protected)
    enhance_record(protected)
    assert protected==previous
    book=dict(kind='著作',work='软著',pages=[dict(lines=[('著作权人：王五',.99,.41)])])
    document_fields(book,{'张三'},set())
    assert not book.get('teachers')
    document_fields(book,set(),{'王五'})
    assert book['students']=='王五' and not book.get('teachers')
    school=dict(kind='其它',level='示范课',issuer='示例中学',pages=[dict(lines=[('在我校开展示范课',.99,.33),
               ('授课教师：示例中学李四、王五老师；',.99,.45)])])
    document_fields(school,set(),set())
    assert school['tier']=='校级' and school['teachers']=='李四、王五'
    print('PASS publication dates + byline + confirmed names + school activity')
    assert rows[1].get('recognitionVersion')==3
    print('PASS enhanced OCR + issuer + people + stages + manual edit protection')

    assert post('archive',{'ids':[i]}).status_code==409
    from fields import classify,suggest,suggest_tier,TIERS
    assert client.get('/api/list').json['tiers']==list(TIERS)
    for text,expected in [('全国总决赛','国家级'),('全国青少年创新大赛广东省选拔赛','省级'),('深圳市选拔赛','市级'),('龙华区选拔赛','区级'),('校内比赛','校级'),('全国青少年创新大赛区域赛',''),('华东赛区',''),('省级、市级',''),('实验中学',''),('国际竞赛','')]:
        assert suggest_tier([(text,.98,.3)])[0]==expected,text
    assert rows[1]['tier']=='国家级'
    from app import get,save,revision
    from fields import suggest_issuer
    assert suggest_issuer([['颁发单位：示例学校',.99,.5]])=='示例学校'
    assert suggest_issuer([['参赛单位：示例教育局',.99,.8]])==''
    assert suggest_issuer([['示例教育局',.99,.8]])=='示例教育局'
    assert suggest_issuer([['示例教育局',.99,.8],['示例学会',.99,.87]])==''
    row,info=get(i)
    assert post('confirm-batch',{'rows':[dict(id=i,revision=revision(row))]}).status_code==409
    info.update(teachers='教师甲',issuer='示例教育局')
    save(i,'review',info)
    r={'id':i,'revision':revision(get(i)[0])}
    assert post('confirm-batch',{'rows':[r,r]}).status_code==400
    assert post('confirm-batch',{'rows':[r,{'id':j,'revision':'stale'}]}).status_code==409
    assert client.get('/api/item/'+str(i)).json['state']=='review'
    print('PASS tier detection + rollback')
    for text,cat,work in [('专利证书','著作','专利'),('软件著作权','著作','软著'),('图书在版编目','著作','书'),('论文发表','著作','论文'),('结题证书','课题',''),('命题比赛','竞赛',''),('优秀指导教师','指导',''),('示范课','其它',''),('比赛','待核','')]:
        assert classify(text,'其他成果','')==(cat,work),text
    body=['于2023年5月参加比赛',.99,.33]
    assert suggest([[body,['二〇二五年一月',.90,.82],['打印时间2026年2月',1,.95]]])['ym']=='2025-01'
    assert suggest([[body]])['ym']=='2023-05'
    assert suggest([[body,['发证日期2024.11',.88,.55]]])['ym']=='2024-11'
    assert post('export',dict(ids=[i],format='zip')).status_code==409
    import config
    from app import root
    fake='fake-test-value'
    assert post('config',dict(provider='deepseek',model='deepseek-flash',key=fake)).status_code==200
    assert fake.encode() not in (root/'模型配置.dpapi').read_bytes()
    assert fake.encode() not in client.get('/api/config').data
    assert config.Config(root).status()['active']=='deepseek'
    assert post('config',dict(disable=True)).json['active']==''
    assert post('config',dict(clear=True)).json['models']=={}
    print('PASS dates + six types + encrypted local config')
    from unittest.mock import patch
    import json
    with patch('cloud.http.client.HTTPSConnection') as make:
        conn=make.return_value
        resp=conn.getresponse.return_value
        resp.status=200
        resp.read.return_value=json.dumps({'choices':[{'message':{'content':json.dumps({'title':'示例','tier':'省级','issuer':'模拟颁发单位'})}}]}).encode()
        for prov,model,host,path in [('glm','glm-4.7-flash','open.bigmodel.cn','/api/paas/v4/chat/completions'),('deepseek','deepseek-flash','api.deepseek.com','/chat/completions'),('deepseek','deepseek-v4-pro','api.deepseek.com','/chat/completions')]:
            cfg=dict(id=i,provider=prov,model=model,key='fake-only-'+prov,text='示例文字 模拟颁发单位',approved=True)
            valid=resp.read.return_value
            resp.read.return_value=json.dumps({'choices':[{'message':{'content':'not ok'}}]}).encode()
            assert post('ai/test',cfg).status_code==502
            resp.read.return_value=json.dumps({'choices':[{'message':{'content':'OK'}}]}).encode()
            assert post('ai/test',cfg).json['ok']
            resp.read.return_value=valid
            make.assert_called_with(host,timeout=60)
            method,url,body,h=conn.request.call_args.args
            assert method=='POST' and url==path and h['Authorization']=='Bearer '+cfg['key']
            assert json.loads(body)['messages']==[{'role':'user','content':'仅回复 OK。'}]
            res=post('ai',cfg).json
            assert res['title']=='示例' and res['tier']=='省级' and res['issuer']=='模拟颁发单位'
            assert json.loads(conn.request.call_args.args[2])['messages'][1]['content']=='示例文字 模拟颁发单位'
        resp.read.return_value=json.dumps({'choices':[{'message':{'content':json.dumps({'title':'示例','tier':'一等奖'})}}]}).encode()
        assert post('ai',cfg).json['tier']==''
        from cloud import SAMPLE_TEXT,SAMPLE_EXPECTED
        def answer(obj):
            resp.read.return_value=json.dumps({'choices':[{'message':{'content':json.dumps(obj)}}]}).encode()
        answer(dict(SAMPLE_EXPECTED,title=SAMPLE_EXPECTED['title']+'二等奖'))
        test=post('ai/sample',dict(cfg,text='不应发送用户输入'))
        assert test.status_code==200 and all(test.json['checks'].values())
        request=json.loads(conn.request.call_args.args[2])
        assert request['messages'][1]['content']==SAMPLE_TEXT and '不应发送用户输入' not in str(request)
        assert request['response_format']=={'type':'json_object'}
        assert post('ai/sample',dict(cfg,approved=False)).status_code==400
        answer(dict(title='全国示例大赛区域赛',kind='指导',tier='国家级',issuer='不存在的机构'))
        result=post('ai',dict(cfg,text='全国示例大赛区域赛')).json
        assert result['tier']==result['issuer']==''
        answer(dict(kind='其它',title='课堂实验',ym='2025-05'))
        result=post('ai',dict(cfg,text='论文发表证明\n论文题目：《课堂实验》\n发表于《示例学刊》\n发表年月：2025年3月\n签发日期：2025年5月')).json
        assert (result['kind'],result['work'],result['ym'],result['level'])==('著作','论文','2025-03','示例学刊')
        make.reset_mock()
        for bad in [dict(model='unsupported'),dict(provider='local'),dict(approved=False),dict(text=''),dict(key='bad\nheader'),dict(text='字'*4501)]:
            assert post('ai',dict(cfg,**bad)).status_code in (400,409)
        make.assert_not_called()
        for status in (302,401,402,403,404,429,500):
            resp.status=status
            err=post('ai',cfg)
            assert err.status_code==400 and (str(status) in err.json['error'] or err.json.get('code')=='quota') and cfg['key'] not in err.json['error']
        resp.status=200
        resp.read.return_value=b'invalid'
        assert post('ai',cfg).status_code==502
    print('PASS DeepSeek + GLM mock HTTPS, allowlist, confirmation and errors')

    assert post('confirm-batch',{'rows':[r]}).status_code==409
    ready=next(row for row in client.get('/api/list').json['items'] if row['id']==i)
    assert post('confirm-batch',{'rows':[dict(id=i,revision=ready['revision'])]}).json['count']==1
    assert client.get('/api/item/'+str(i)).json['state']=='confirmed'
    print('PASS batch confirmation + revision check')
    assert post('item/%s/split'%j,{}).status_code==200
    pool.shutdown(wait=True)
    rows=client.get('/api/list').json['items']
    assert len(rows)==3
    ids=[r['id'] for r in rows]
    for id in ids:
        d=dict(ym='2025-10',kind='指导',title='示例比赛',issuer='示例教育局',tier='省级',level='一等奖',students='学生甲、学生乙',teachers='教师甲',chosen=[0],remark='')
        assert post('item/%s/confirm'%id,dict(d,title='../x')).status_code==400
        assert post('item/%s/confirm'%id,dict(d,tier='一等奖')).status_code==400
        for missing in ('ym','title','issuer','tier','level','kind'):
            assert post('item/%s/confirm'%id,dict(d,**{missing:''})).status_code==400,missing
        for empty in ('',' 、，； ','  '):
            assert post('item/%s/confirm'%id,dict(d,students=empty,teachers=empty)).status_code==400
        assert post('item/%s/draft'%id,dict(d,students='',teachers='',issuer='',tier='')).status_code==200
        assert post('item/%s/confirm'%id,dict(d,students='')).status_code==200
        assert post('item/%s/confirm'%id,dict(d,teachers='')).status_code==200
        assert post('item/%s/confirm'%id,d).status_code==200
    print('PASS mandatory fields, draft and either name')
    import zipfile
    assert post('item/%s/confirm'%ids[0],dict(d,kind='待核')).status_code==400
    pack=post('export',dict(ids=ids,format='zip'))
    with zipfile.ZipFile(io.BytesIO(pack.data)) as z:
        assert z.testzip() is None and len(z.namelist())==4 and len(set(z.namelist()))==4
        assert all(n.startswith('2025/') and n.count('/')==1 for n in z.namelist() if n.endswith('.png'))
        assert '示例教育局' in z.read('成果清单.csv').decode('utf-8-sig') and '成果范围' in z.read('成果清单.csv').decode('utf-8-sig') and '省级' in z.read('成果清单.csv').decode('utf-8-sig')
        assert '学生甲' not in z.read('成果清单.csv').decode('utf-8-sig')
    pack.close()
    assert '学生甲' in post('export',dict(ids=ids,format='csv',people=True)).data.decode('utf-8-sig')
    print('PASS confirmed selection ZIP + CSV')
    assert post('archive',dict(ids=ids)).json['count']==3
    assert (vault/'省级.md').exists()
    assert '颁发单位 示例教育局' in next((vault/'成果笔记').glob('*.md')).read_text(encoding='utf8')
    assert len(list((vault/'2025').glob('*.png')))==3
    assert len(list((vault/'成果笔记').glob('*.md')))==3
    assert post('archive',dict(ids=ids)).status_code==409
    print('PASS split + validate + no overwrite + Markdown')
    from app import insert,get,media,store_image,proposal,db
    def trash_list():return client.get('/api/list').json['trash']
    def move_to_bin(n):
        assert post(f'item/{n}/trash',{}).status_code==200
        assert client.get(f'/api/item/{n}').status_code==404
        return next(x['token'] for x in trash_list() if x['id']==n)
    def empty(tokens):return post('trash/empty',dict(tokens=tokens,confirmed=True))
    buf=io.BytesIO()
    Image.new('RGB',(36,36),'green').save(buf,'PNG')
    page=store_image(buf.getvalue(),'.png',lines=[])
    original=media/page['file']
    thumb=media/(page['file'].split('.')[0]+'.thumb.jpg')
    tile=media/(page['file'].split('.')[0]+'.tile.jpg')
    response=client.get('/preview/'+page['file'])
    assert response.status_code==200 and tile.exists()
    response.close()
    assert client.get('/preview/abc.png').status_code==404
    n=insert('样例.png','review',proposal([page]))
    other=insert('重复.png','review',proposal([page]))
    first=move_to_bin(n)
    with db() as c:c.execute("update bin set deleted_at='2001-01-01 00:00:00'")
    assert trash_list()[0]['token']==first
    assert post('trash/restore',dict(token=first)).status_code==200 and get(n)[0]['state']=='review'
    second=move_to_bin(n)
    assert empty([first]).status_code==409
    assert post('trash/empty',{'tokens':[second]}).status_code==400
    assert empty([second]).json['count']==1 and original.exists() and thumb.exists() and tile.exists()
    assert empty([move_to_bin(other)]).json['count']==1
    assert not original.exists() and not thumb.exists() and not tile.exists()
    archived=move_to_bin(ids[0])
    assert post('trash/restore',dict(token=archived)).status_code==200 and get(ids[0])[0]['state']=='archived'
    assert len(list((vault/'2025').glob('*.png')))==3
    print('PASS trash, stale purge rejected, retention, restore and shared media')
    # 归档后参考同一材料，不覆盖既有赛段，移至回收站后立即退出经验库。
    from app import insert
    page=get(ids[0])[1]['pages'][0]
    source=dict(kind='指导',work='',tier='',ym='2025-11',issuer='示例教育交流中心',title='星桥机器人创意挑战比赛',level='一等奖',teachers='示例教师',students='',chosen=[0],pages=[page],notes=[])
    def addcase(**patch):return insert('示例.png','review',dict(source,**patch))
    def readcase(key):return client.get('/api/item/'+str(key)).json
    teach=addcase()
    future=addcase()
    assert not readcase(future).get('historyHint')
    assert post('item/%s/confirm'%teach,dict(source,tier='省级',title='星桥机器人创意挑战赛')).status_code==200
    assert not readcase(future).get('historyHint')
    assert post('archive',dict(ids=[teach])).status_code==200
    seen=readcase(future)
    assert seen['title']=='星桥机器人创意挑战赛' and seen['tier']=='省级' and seen['notes']
    assert seen['historyHint']=='类型指导，范围省级'
    assert not readcase(addcase(edited=True)).get('historyHint')
    assert not readcase(addcase(title=source['title']+'市选拔赛')).get('historyHint')
    assert not readcase(addcase(issuer='另一示例机构')).get('historyHint')
    assert not readcase(addcase(tier='区级',tierSource='获奖赛段')).get('historyHint')
    assert not post('history',dict(enabled=False)).json['enabled']
    assert not readcase(future).get('historyHint')
    assert post('history',dict(enabled=True)).json['enabled']
    token=move_to_bin(teach)
    assert not readcase(future).get('historyHint')
    assert post('trash/restore',dict(token=token)).status_code==200
    assert readcase(future)['historyHint']
    second=addcase()
    assert post('item/%s/confirm'%second,dict(source,tier='市级')).status_code==200
    assert post('archive',dict(ids=[second])).status_code==200
    assert not readcase(future).get('historyHint')
    print('PASS archive history + conflicts + disable + trash + restore')






    for works in ['软著','专利','论文','书']:
        n=addcase()
        data=dict(source,kind='著作',work=works,tier='省级',title='示例'+works)
        data.pop('level')
        assert post('item/%s/confirm'%n,data).status_code==200
        assert readcase(n)['level']==''
        with zipfile.ZipFile(io.BytesIO(post('export',dict(ids=[n],format='zip')).data)) as z:
            assert any(x.startswith('2025/202511_示例'+works+'.') for x in z.namelist()),z.namelist()
        assert post('archive',dict(ids=[n])).status_code==200
        assert get(n)[1]['note']=='202511_示例'+works
    print('PASS works without levels, ZIP and archive')

    from fields import event_fields
    example=[['赛项名称：',.99,.34],['“星河”机器人挑战赛',.99,.34],['赛',.99,.72],['区：广东',.99,.719]]
    assert event_fields(example)==('“星河”机器人挑战赛','省级')
    for area,scope in [('广东','省级'),('广东省','省级'),('深圳赛区','市级'),('深圳市龙华区','区级'),('北京','省级'),('广西壮族自治区','省级'),('华南',''),('大湾区','')]:
        assert event_fields([['所属赛区：'+area,.99,.6]])[1]==scope,area
    assert event_fields([['区域赛',.99,.3],['参赛单位：广东省示例中学',.99,.53]])==('','')
    k=addcase(pages=[dict(page,lines=example)],title='星桥机器人创新大赛区域赛',issuer='中国青少年科技中心')
    view=readcase(k)
    assert view['tier']=='省级' and view['project']=='“星河”机器人挑战赛'
    form={f:view[f] for f in ('title','ym','issuer','kind','level','project','chosen','teachers','students','tier')}
    assert post(f'item/{k}/confirm',form).status_code==200
    assert readcase(k)['project']==form['project']
    assert post(f'item/{k}/draft',dict(form,project='',subproject='三级测试')).status_code==400
    form['subproject']='智慧城市挑战赛赛项'
    assert post(f'item/{k}/confirm',form).status_code==200
    assert readcase(k)['subproject']==form['subproject']
    assert post('archive',dict(ids=[k])).status_code==200
    assert form['project'] in get(k)[1]['note']
    with zipfile.ZipFile(io.BytesIO(post('export',dict(ids=[k],format='zip')).data)) as z:
        assert form['subproject'] in z.read('成果清单.csv').decode('utf-8-sig')
        assert form['subproject'] in get(k)[1]['note']
        assert form['project'] in z.read('成果清单.csv').decode('utf-8-sig')
    k=addcase(pages=[dict(page,lines=example)])
    assert post(f'item/{k}/draft',dict(form,project='',subproject='')).status_code==200
    assert readcase(k)['project']==''
    assert post(f'item/{k}/confirm',dict(form,project='',subproject='')).status_code==200
    from fields import title_pair,event_suggestions
    sample=dict(kind='竞赛',title='示例科技大赛总决赛',pages=[dict(lines=[['示例科技大赛总决赛',.99,.29],['青少年设计大赛',.99,.39],['智慧城市挑战赛赛项',.98,.46]])])
    event_suggestions(sample)
    assert sample['project']=='青少年设计大赛' and sample['subproject']=='智慧城市挑战赛赛项'
    sample.update(edited=True,project='人工修改')
    event_suggestions(sample)
    assert sample['project']=='人工修改'
    print('PASS event projects and zone levels + empty field + export')

    sample=dict(kind='指导',title='示例比赛',level='一等奖',ym='2025-04',issuer='中国青少年科技中心',students='示例',notes=[],tier='')
    from intake import digest
    import app as api
    from fields import extract_people
    def scrubbed(raw):
        return digest(dict(chosen=[0],teachers='张三',students='李四',pages=[{'lines':[(t,.99,.4) for t in raw]}]))
    clean=scrubbed(['云川市实验教学比赛','指导老师：张三','学生姓名：李四','李四同学：','参赛单位：云川市第一中学','地址：云川市实验大赛中心','证书编号：AB1234','云川市教育局','2025年10月'])
    assert all(x not in clean for x in ('张三','李四','第一中学','地址','AB1234')) and '云川市教育局' in clean
    assert extract_people([['示例甲同学：',.98,.18]],'指导','一等奖')['students']=='示例甲'
    assert review_sample(advice=dict(kind='指导',title='示例比赛'),title='了示例比赛')['title']=='示例比赛'
    assert review_sample(advice=dict(kind='指导',title='示例比赛'),title='全国示例比赛')['title']=='全国示例比赛'
    assert review_sample(advice=dict(kind='指导',ym='2024-01'),dateSource='明确落款')['ym']=='2025-04'
    assert review_sample(edited=True,advice=dict(kind='竞赛',title='自动建议'))['title']=='示例比赛'
    print('PASS filtered OCR, role, stage, date and human edits')
    route=('deepseek','deepseek-flash','test')
    assert post('config',dict(provider=route[0],model=route[1],key='fake-test-token')).status_code==200
    original=dict(api.get(i)[1])
    for key in ('advice','note','files'):original.pop(key,None)
    original.update(edited=False,awaitingAI=True)
    def queued():return api.insert('generated.png','working',original)
    with patch('app.invoke') as send:
        code=queued()
        send.return_value=({'error':'额度不足，请充值','code':'quota'},400)
        api.complete_ai(code,route)
        assert '额度不足' in api.get(code)[1]['aiIssue']
        assert api.get(code)[0]['state']=='review' and api.get(code)[1]['pages']
        assert 'AI 未完成，请核对本地结果' in api.review_data(api.get(code)[0])['notes']
        api.complete_ai(queued(),route)
        assert send.call_count==1
        other=queued()
        send.return_value=(dict(title='全国青少年科技创新大赛',kind='指导'),200)
        api.complete_ai(other,route[:2]+('next',))
        api.complete_ai(other,route[:2]+('next',))
        assert send.call_count==2 and api.get(other)[1]['advice']['model']==route[1]
        assert 'key' not in api.get(other)[1] and not api.get(other)[1].get('awaitingAI')
        stale=queued()
        edited=dict(original,edited=True,title='我已修改')
        edited.pop('awaitingAI',None)
        api.save(stale,'review',edited)
        api.complete_ai(stale,route)
        assert api.get(stale)[1]['title']=='我已修改' and send.call_count==2
        assert post('config',dict(disable=True)).status_code==200
        blocked=queued()
        api.complete_ai(blocked,route[:2]+('third',))
        assert api.get(blocked)[1]['aiIssue'] and send.call_count==2
    print('PASS quota, fallback, new batch, stale write protection and disabled API')

    from fields import award_organization
    import csv
    unitpage=dict(page,lines=[['示例市明川中学',.99,.38],['被评为优秀组织单位。',.99,.55],['示例市教育局',.99,.88]])
    unit=dict(source,teachers='',students='',level='优秀组织单位',tier='市级',pages=[unitpage],issuer='示例市教育局')
    assert award_organization(unit)=='示例市明川中学'
    assert not award_organization(dict(unit,level='一等奖',pages=[dict(page,lines=unitpage['lines'][:1])]))
    assert not award_organization(dict(unit,pages=[dict(page,lines=[['参赛单位：示例中学',.99,.35],['示例学校',.99,.9]])]))
    assert not award_organization(dict(unit,pages=[dict(page,lines=unitpage['lines']+[['示例实验学校',.98,.32]])]))
    key=addcase(**unit)
    auto=readcase(key)
    assert auto['organization']=='示例市明川中学' and '请核对单位名称' in auto['notes']
    for invalid in ('','  、','待核','甲\n乙','甲'*121,42):
        assert post(f'item/{key}/confirm',dict(unit,organization=invalid)).status_code==400
    assert post(f'item/{key}/draft',dict(unit,organization='')).status_code==200
    assert readcase(key)['organization']==''
    unit['organization']='示例市第二中学'
    assert post(f'item/{key}/draft',unit).status_code==200
    assert readcase(key)['organization']==unit['organization']
    assert post(f'item/{key}/confirm',unit).status_code==200
    assert post('archive',dict(ids=[key])).status_code==200
    row=readcase(key)
    assert row['organization']==unit['organization'] and row['issuer']==unit['issuer']
    note=(vault/'成果笔记'/(row['note']+'.md')).read_text('utf8')
    assert '单位名称 示例市第二中学' in note and '颁发单位 示例市教育局' in note
    for fmt in ('zip','csv'):
        response=post('export',dict(ids=[key],format=fmt))
        payload=response.data if fmt=='csv' else zipfile.ZipFile(io.BytesIO(response.data)).read('成果清单.csv')
        record=next(csv.DictReader(io.StringIO(payload.decode('utf-8-sig'))))
        assert record['单位名称']==unit['organization'] and record['颁发单位']==unit['issuer']
        response.close()
    print('PASS recipient organization OCR, draft, unit-only approval, Markdown, CSV and ZIP')

    from openpyxl import load_workbook
    from app import store_image
    import pypdfium2 as pdf_reader
    def color_page(size,col):
        data=io.BytesIO()
        Image.new('RGB',size,col).save(data,'PNG')
        return store_image(data.getvalue(),'.png',lines=[])
    landscape=color_page((880,460),'#249854')
    portrait=color_page((440,690),'#dd4455')
    alpha=addcase(**dict(source,title='=1+2',issuer='测试机构',tier='省级',teachers='甲某',students='乙某',pages=[landscape,portrait],chosen=[0,1]))
    beta=addcase(**dict(source,title='示例第二份',tier='市级',pages=[landscape,portrait],chosen=[1]))
    for fmt in ['pdf','xlsx']:
        assert post('export',dict(ids=[alpha,beta],format=fmt)).status_code==409
        for invalid in [[],[alpha,alpha],[None],[-1]]:
            assert post('export',dict(ids=invalid,format=fmt)).status_code==400
    for item in [alpha,beta]:
        assert post(f'item/{item}/confirm',get(item)[1]).status_code==200
    document=post('export',dict(ids=[beta,alpha],format='pdf'))
    assert document.status_code==200 and document.mimetype=='application/pdf',document.get_json(silent=True)
    book=pdf_reader.PdfDocument(document.data)
    assert len(book)==3
    for i in range(3):
        page=book[i]
        w,h=page.get_size()
        assert (w>h)==(i==1) and abs(min(w,h)-595)<1 and abs(max(w,h)-842)<1
        bitmap=page.render(scale=.5)
        rendered=bitmap.to_pil().convert('RGB')
        col=rendered.getpixel((rendered.width//2,rendered.height//2))
        assert (col[1]>col[0])==(i==1)
        bitmap.close()
        page.close()
    book.close()
    document.close()
    for include in [True,False]:
        excel=post('export',dict(ids=[beta,alpha,key],format='xlsx',people=include))
        assert excel.status_code==200 and 'spreadsheetml' in excel.mimetype
        wb=load_workbook(io.BytesIO(excel.data))
        ws=wb.active
        assert ws.freeze_panes=='D2' and ws.auto_filter.ref==ws.dimensions and ws.max_row==4
        assert ws['C2'].value=='示例第二份' and ws['C3'].value=='=1+2' and ws['C3'].data_type=='s'
        assert ws['B2'].value.year==2025 and ws['K4'].value=='示例市第二中学'
        assert ws.cell(2,ws.max_column).value==1 and ws.cell(3,ws.max_column).value==2
        assert ('教师姓名' in [c.value for c in ws[1]])==include
        if include:assert ws['L3'].value=='甲某' and ws['M3'].value=='乙某'
        wb.close()
        excel.close()
    print('PASS selected pages, PDF orientation/order/rendering, filtered Excel, text, privacy and invalid selection')

    import migration
    from contextlib import contextmanager
    import sqlite3
    import shutil
    from flask import Flask
    # 另建模拟新电脑。只从本地程序初始化的测试库取得表结构。
    target=root/'模拟新机'
    for sub in ('队列','知识库','审查原图'):(target/sub).mkdir(parents=True)
    @contextmanager
    def otherdb():
        conn=sqlite3.connect(target/'新机.sqlite3')
        conn.row_factory=sqlite3.Row
        try:
            with conn:yield conn
        finally:conn.close()
    with api.db() as c,otherdb() as dest:
        for sql, in c.execute("select sql from sqlite_master where name in ('items','bin','preferences')"):
            dest.execute(sql)
    fresh=Flask('transfer-test')
    migration.register(fresh,otherdb,target,threading.RLock(),api.write_indexes)
    new=fresh.test_client()
    def unpack(payload):
        return new.post('/api/migration/import',headers={'X-Restore':'empty'},content_type='application/zip',data=payload)
    restore_id=addcase(edited=True,organization='模拟校区',notes=['草稿待确认'])
    assert post(f'item/{restore_id}/trash',{}).status_code==200
    post('history',dict(enabled=False))
    (root/'模型配置.dpapi').write_bytes(b'never-include-this-test-key')
    resp=client.post('/api/migration/export',headers=headers)
    assert resp.status_code==200,resp.get_json(silent=True)
    packet=resp.data;resp.close()
    assert b'never-include-this-test-key' not in packet
    assert unpack(packet[:100]).status_code==400
    bad=io.BytesIO(packet)
    with zipfile.ZipFile(bad,'a') as z:z.writestr('../bad.txt','bad')
    assert unpack(bad.getvalue()).status_code==400
    assert not (target/'bad.txt').exists()
    corrupt=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(packet)) as original,zipfile.ZipFile(corrupt,'w') as dest:
        for name in original.namelist():
            dest.writestr(name,original.read(name)+(b'!' if name.startswith(migration.PHOTO) else b''))
    assert unpack(corrupt.getvalue()).status_code==400
    assert not list((target/'审查原图').iterdir())
    with patch.object(migration,'transfer',side_effect=OSError('test')):
        assert unpack(packet).status_code==400
    with otherdb() as dest:assert not dest.execute('select 1 from items').fetchone()
    result=unpack(packet)
    assert result.status_code==200,result.json
    assert result.json['trash']>=1
    assert unpack(packet).status_code==409
    with api.db() as c,otherdb() as dest:
        def records(conn):
            return [(i,source,state,json.loads(info),stamp) for i,source,state,info,stamp in conn.execute("select * from items where state!='ignored' order by id")]
        assert records(c)==records(dest)
        assert dest.execute('select previous from bin where item_id=?',(restore_id,)).fetchone()[0]=='review'
        assert dest.execute('select name from preferences').fetchone()[0]=='disable_history'
    assert not (target/'模型配置.dpapi').exists()
    assert (target/'知识库/成果索引.md').exists()
    for file in (target/'知识库').glob('*/*'):
        assert file.read_bytes()==(root/file.relative_to(target)).read_bytes()
    for file in (target/'审查原图').iterdir():
        if not file.name.endswith('.thumb.jpg'):assert file.read_bytes()==(root/file.relative_to(target)).read_bytes()
    print('PASS whole-library ZIP, file roundtrip, recycle bin, drafts, indexes, privacy, rollback and non-empty protection')
