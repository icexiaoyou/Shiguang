# Copyright (C) 2026 Yu Junzhan | SPDX-License-Identifier: AGPL-3.0-only
# Additional attribution term under AGPL-3.0 section 7(b): see NOTICE.
"""拾光整库迁移。仅导入程序生成的数据结构，不执行外部 SQL，不直接展开 ZIP。"""
import hashlib, json, os, re, shutil, tempfile, uuid, zipfile
from pathlib import Path
from datetime import datetime
from flask import request, jsonify, send_file
from PIL import Image, ImageOps
from fields import KINDS, TIERS

LIMIT = 8*1024**3
META = '拾光/成果记录.json'
MANIFEST = '拾光/迁移清单.json'
PHOTO = '拾光/审查原图/'
LIB = '拾光/知识库/'
IMAGE = r'[a-f0-9]{64}\.(?:png|jpe?g)'
STATES = {'error','confirmed','review','archived'}
def require(ok):
    if not ok:raise ValueError('invalid migration')

def transfer(stream, dest):
    h=hashlib.sha256()
    while chunk:=stream.read(1024**2):
        dest.write(chunk)
        h.update(chunk)
    return h.hexdigest()

def safe_leaf(s):
    return (isinstance(s,str) and 1<=len(s)<=245 and s==s.rstrip('. ')
            and not re.search(r'[\x00-\x1f<>:"/\\|?*]',s)
            and not re.match(r'(?i)^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)',s))

def validate(data):
    ids=set()
    trash={}
    photos=set()
    notes=set()
    copies={}
    for row in data['bin']:
        i,previous,stamp=row
        require(type(i)==int and i not in trash and previous in STATES and isinstance(stamp,str))
        trash[i]=previous
    require(data['preferences'] in ([],['disable_history']))
    require(isinstance(data['items'],list) and data['items'])
    for row in data['items']:
        i,source,state,info,created=row
        require(type(i)==int and 0<i<2**53 and i not in ids and isinstance(created,str))
        ids.add(i)
        require(isinstance(source,str) and len(source)<=1024 and (state=='trash')==(i in trash))
        actual=trash.get(i,state)
        require(actual in STATES and isinstance(info,dict))
        require(not set(info).intersection({'id','source','state','token','preview','thumb','revision','editVersion','awaitingAI'}))
        require(all(isinstance(x,str) for x in info.get('notes',[])))
        if actual=='error':
            require(not info.get('pages'))
            continue
        pages=info['pages']
        require(isinstance(pages,list) and 1<=len(pages)<=100)
        chosen=info['chosen']
        require(isinstance(chosen,list) and chosen and all(type(k)==int and 0<=k<len(pages) for k in chosen))
        require(chosen==sorted(set(chosen)))
        for page in pages:
            name=page['file']
            require(re.fullmatch(IMAGE,name))
            photos.add(name)
            for line in page['lines']+page.get('footer',[]):
                require(len(line)==3 and isinstance(line[0],str) and all(type(v) in (float,int) for v in line[1:]))
        for k in ('title','kind','tier','level','issuer','ym','work','students','teachers','organization','remark','project','subproject'):
            require(isinstance(info.get(k,''),str))
        require(info['kind'] in KINDS and info.get('tier','') in ('',*TIERS))
        if actual=='archived':
            note=info['note']
            require(safe_leaf(note) and note not in notes and re.fullmatch(r'(?:19|20)\d\d-\d\d',info['ym']))
            notes.add(note)
            require(len(info['files'])==len(chosen))
            for dest,k in zip(info['files'],chosen):
                year,leaf=dest.split('/')
                name=pages[k]['file']
                require(year==info['ym'][:4] and safe_leaf(leaf) and Path(leaf).suffix==Path(name).suffix and dest not in copies)
                copies[dest]=name
        elif actual in ('review','confirmed'):
            require(not info.get('files') and not info.get('note'))
    require(set(trash)<=ids)
    return photos, notes, copies

def backup(db,root,out):
    with db() as c:
        c.execute('BEGIN')
        if c.execute("select 1 from items where state='working'").fetchone():
            raise RuntimeError('请等待识别结束再导出迁移包。')
        data={'items':[[i,s,state,json.loads(info),created] for i,s,state,info,created in c.execute(
            "select id,source,state,info,created from items where state!='ignored' order by id")],
              'bin':[list(row) for row in c.execute('select item_id,previous,deleted_at from bin order by rowid')],
              'preferences':[r[0] for r in c.execute("select name from preferences where name='disable_history'")]}
    if not data['items']:raise RuntimeError('当前资料库为空。')
    photos,notes,copies=validate(data)
    checks={}
    payload=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode('utf8')
    require(len(payload)<=128*1024**2)
    with zipfile.ZipFile(out,'w',allowZip64=True) as z:
        z.writestr(META,payload,compress_type=zipfile.ZIP_DEFLATED)
        checks[META]=hashlib.sha256(payload).hexdigest()
        # 归档图片由审查原图重建，避免重复存放，并确认归档副本与原图相同。
        for path,name in copies.items():
            with (root/'知识库'/path).open('rb') as src:
                require(hashlib.file_digest(src,'sha256').hexdigest()==name.split('.')[0])
        paths=[PHOTO+x for x in sorted(photos)]+[LIB+'成果笔记/'+x+'.md' for x in sorted(notes)]
        for entry in paths:
            local=root/entry.removeprefix('拾光/')
            require(local.resolve().is_relative_to(root.resolve()) and not local.is_symlink())
            with local.open('rb') as src,z.open(entry,'w',force_zip64=True) as dest:
                checks[entry]=transfer(src,dest)
            if entry.startswith(PHOTO):require(checks[entry]==local.stem)
        z.writestr(MANIFEST,json.dumps(dict(version=1,sha256=checks),ensure_ascii=False).encode('utf8'))
    if out.tell()>LIMIT or sum(m.file_size for m in z.infolist())>LIMIT:
        raise RuntimeError('本版迁移包上限为 8 GB。')
    out.seek(0)

def unpack(src,stage):
    with zipfile.ZipFile(src) as z:
        require(len(z.infolist())<=100000 and len(z.namelist())==len(set(z.namelist())))
        require(sum(m.file_size for m in z.infolist())<=LIMIT)
        require(z.getinfo(MANIFEST).file_size<=32*1024**2 and z.getinfo(META).file_size<=128*1024**2)
        manifest=json.loads(z.read(MANIFEST))
        require(manifest['version']==1)
        checks=manifest['sha256']
        payload=z.read(META)
        require(hashlib.sha256(payload).hexdigest()==checks[META])
        data=json.loads(payload)
        photos,notes,copies=validate(data)
        allowed={META}|{PHOTO+x for x in photos}|{LIB+'成果笔记/'+x+'.md' for x in notes}
        require(set(checks)==allowed and set(z.namelist())==allowed|{MANIFEST})
        for entry in allowed-{META}:
            path=stage/entry.removeprefix('拾光/')
            require(path.resolve().is_relative_to(stage.resolve()))
            path.parent.mkdir(parents=True,exist_ok=True)
            with z.open(entry) as source,path.open('xb') as dst:
                require(transfer(source,dst)==checks[entry])
            if entry.startswith(PHOTO):
                require(checks[entry]==path.stem)
                with Image.open(path) as image:
                    require(image.format in ('JPEG','PNG') and image.width*image.height<=85000000)
                    image.thumbnail((340,340))
                    ImageOps.exif_transpose(image).convert('RGB').save(path.with_suffix('.thumb.jpg'),quality=85)
            else:path.read_text('utf8')
    for relative,name in copies.items():
        path=stage/'知识库'/relative
        path.parent.mkdir(parents=True,exist_ok=True)
        with (stage/'审查原图'/name).open('rb') as source,path.open('xb') as dst:
            shutil.copyfileobj(source,dst,1024**2)
    return data

def empty(c,root):
    if c.execute("select 1 from items where state!='ignored'").fetchone() or c.execute('select 1 from bin').fetchone():
        raise RuntimeError('这台电脑已有成果或回收站记录。请在新电脑的空资料库中恢复，现有数据不会被覆盖。')
    for name in ('审查原图','知识库'):
        folder=root/name
        if folder.is_symlink() or folder.resolve()!=folder or any(folder.iterdir()):
            raise RuntimeError('目标资料夹不为空。请使用全新的空资料库。')

def restore(db,root,src,lock,indexes):
    with db() as c:empty(c,root)
    with tempfile.TemporaryDirectory(dir=root/'队列') as temp:
        stage=Path(temp)
        data=unpack(src,stage)
        with lock:
            moved=[]
            try:
                with db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    empty(c,root)
                    c.execute('delete from preferences where name=?',('disable_history',))
                    for setting in data['preferences']:c.execute('insert into preferences values(?)',(setting,))
                    for i,source,state,info,created in data['items']:
                        c.execute('insert into items(id,source,state,info,created) values(?,?,?,?,?)',
                            (i,source,state,json.dumps(info,ensure_ascii=False),created))
                    for i,previous,stamp in data['bin']:
                        c.execute('insert into bin values(?,?,?,?)',(i,previous,stamp,uuid.uuid4().hex))
                    indexes(c,stage/'知识库')
                    for folder in ('审查原图','知识库'):
                        if not (stage/folder).exists():continue
                        for file in (stage/folder).iterdir():
                            target=root/folder/file.name
                            if target.exists():raise FileExistsError()
                            file.rename(target)
                            moved.append(target)
                    c.commit()
            except Exception:
                for target in reversed(moved):target.rename(stage/target.relative_to(root))
                raise
    return dict(count=len(data['items'])-len(data['bin']),trash=len(data['bin']))

def register(app,db,root,lock,indexes):
    @app.post('/api/migration/export')
    def migration_export():
        out=tempfile.TemporaryFile(dir=root/'队列')
        try:
            with lock:backup(db,root,out)
            return send_file(out,as_attachment=True,download_name=datetime.now().strftime('拾光迁移包_%Y%m%d_%H%M%S.zip'),mimetype='application/zip')
        except Exception as e:
            out.close()
            return jsonify(error=str(e) if isinstance(e,RuntimeError) else '生成迁移包失败，请检查原图、归档笔记、空间与文件权限。'),409

    @app.post('/api/migration/import')
    def migration_import():
        if request.mimetype!='application/zip' or request.headers.get('X-Restore')!='empty':return jsonify(error='请选择拾光迁移包。'),400
        request.max_content_length=LIMIT
        try:
            with tempfile.TemporaryFile(dir=root/'队列') as src:
                shutil.copyfileobj(request.stream,src,1024**2)
                src.seek(0)
                return jsonify(restore(db,root,src,lock,indexes))
        except RuntimeError as e:return jsonify(error=str(e)),409
        except OSError:return jsonify(error='恢复失败，请检查可用磁盘空间、资料夹权限或图片完整性。'),400
        except Exception:return jsonify(error='迁移包损坏、内容不完整或版本不兼容，未导入。'),400
