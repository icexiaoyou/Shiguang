# Copyright (C) 2026 Yu Junzhan | SPDX-License-Identifier: AGPL-3.0-only
# Additional attribution term under AGPL-3.0 section 7(b): see NOTICE.
"""仅使用当前系统账户的凭据保护机制，前端永远不取回密钥。"""
import ctypes as ct
import json, os, re, threading, uuid
from ctypes import wintypes as wt
from cloud import PROVIDERS

class Blob(ct.Structure):
    _fields_=[('size',wt.DWORD),('data',ct.c_void_p)]

def dpapi(data, decrypt=False):
    b=ct.create_string_buffer(data)
    src=Blob(len(data),ct.cast(b,ct.c_void_p))
    dst=Blob()
    dll=ct.WinDLL('crypt32',use_last_error=True)
    f=dll.CryptUnprotectData if decrypt else dll.CryptProtectData
    f.argtypes=[ct.POINTER(Blob),ct.c_void_p,ct.c_void_p,ct.c_void_p,ct.c_void_p,wt.DWORD,ct.POINTER(Blob)]
    f.restype=wt.BOOL
    if not f(ct.byref(src),None,None,None,None,1,ct.byref(dst)):
        raise OSError('Windows 无法读取或保护本机配置。')
    try:return ct.string_at(dst.data,dst.size)
    finally:
        ct.memset(dst.data,0,dst.size)
        free=ct.windll.kernel32.LocalFree
        free.argtypes=[ct.c_void_p]
        free.restype=ct.c_void_p
        free(dst.data)

def system_profile(path, action, value=None):
    import sys, hashlib
    service = "Shiguang-" + hashlib.sha256(str(path.resolve()).encode()).hexdigest()
    try:
        if sys.platform == 'darwin':
            from keyring.backends.macOS import Keyring
        else:
            from keyring.backends.SecretService import Keyring
        store = Keyring()
        if action == 'save':
            store.set_password(service, 'models', json.dumps(value))
        else:
            saved = store.get_password(service, 'models')
            if saved is not None:
                if action == 'clear':
                    store.delete_password(service, 'models')
                else:
                    return json.loads(saved)
        return {'active':'','profiles':{}}
    except Exception:
        raise OSError('系统钥匙串不可用，请解锁后重试。') from None

class Config:
    def __init__(self,root):
        self.path=root/'模型配置.dpapi'
        self.lock=threading.RLock()
    def read(self):
        with self.lock:
            if os.name != 'nt':return system_profile(self.path,'read')
            if not self.path.exists():return {'active':'','profiles':{}}
            return json.loads(dpapi(self.path.read_bytes(),True))
    def status(self):
        try:
            d=self.read()
            return {'active':d['active'],'models':{p:v['model'] for p,v in d['profiles'].items()}}
        except (OSError,ValueError,KeyError):
            return {'active':'','models':{},'problem':'无法读取模型配置，请使用原账户并解锁系统凭据。'}
    def update(self,d):
        with self.lock:
            if d.get('clear') is True:
                if os.name != 'nt':system_profile(self.path,'clear')
                else:self.path.unlink(missing_ok=True)
                return self.status()
            data=self.read()
            if d.get('disable') is True:data['active']=''
            else:
                p=d.get('provider')
                if not isinstance(p,str) or p not in PROVIDERS or d.get('model') not in PROVIDERS[p][2]:raise ValueError()
                key=d.get('key') or data['profiles'].get(p,{}).get('key')
                if not isinstance(key,str) or not re.fullmatch(r'[!-~]{8,512}',key):raise ValueError()
                data['profiles'][p]=dict(key=key,model=d['model'])
                data['active']=p
            if os.name != 'nt':
                system_profile(self.path,'save',data)
                return self.status()
            temp=self.path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
            try:
                temp.write_bytes(dpapi(json.dumps(data).encode()))
                os.replace(temp,self.path)
            finally:temp.unlink(missing_ok=True)
            return self.status()
    def prepare(self,d,test):
        if not isinstance(d,dict):raise ValueError()
        p=d.get('provider')
        if not isinstance(p,str) or p not in PROVIDERS:raise ValueError()
        saved=self.read()
        profile=saved['profiles'].get(p,{})
        if d.get('key'):return d
        if not test and (saved['active']!=p or d.get('model')!=profile.get('model')):raise ValueError()
        return dict(d,key=profile.get('key'))

