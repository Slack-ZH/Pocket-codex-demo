"""Provision an explicitly requested, user-owned fixed site. Never print credentials."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from urllib import request

ROOT=Path(__file__).resolve().parent
WEB=ROOT/'GitHub-Pages'
RT=ROOT/'pocket-codex'/'runtime'
FILES=('.nojekyll','index.html','app.js','style.css','palette.js','notify.js','manifest.webmanifest')
LABEL='Pocket Codex personal mobile site (managed by Pocket Codex setup)'


def assets():
    data={f:(WEB/f).read_bytes() for f in FILES}
    for f,body in data.items():
        if body!=(RT/'pages'/f).read_bytes():
            raise RuntimeError('网页副本不一致：'+f)
    print('七个网页文件均已核对。',flush=True)
    return data


def api(path, method='GET', payload=None, missing=False):
    env=dict(os.environ,GH_PROMPT_DISABLED='1',GH_NO_UPDATE_NOTIFIER='1')
    cmd=['gh.exe','api','--hostname','github.com','--method',method,path]
    body=None
    if payload is not None:
        cmd+=['--input','-']
        body=json.dumps(payload,ensure_ascii=False).encode('utf8')
    result=subprocess.run(cmd,input=body,capture_output=True,timeout=70,env=env)
    if result.returncode:
        if missing and b'HTTP 404' in result.stderr:return None
        raise RuntimeError('GitHub 操作失败 '+method+' '+path+'。检查 gh auth status、仓库权限或 Pages 状态。')
    return json.loads(result.stdout) if result.stdout.strip() else {}


def publish(login,name,data):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',name):
        raise RuntimeError('站点名仅使用字母、数字、下划线或连字符。')
    path=f'repos/{login}/{name}'
    site=api(path,missing=True)
    if site is None:
        site=api('user/repos','POST',dict(name=name,description=LABEL,private=False,auto_init=True))
    if (site.get('description')!=LABEL or site.get('private') is not False or
        site.get('full_name','').lower()!=f'{login}/{name}'.lower() or site.get('fork')):
        raise RuntimeError('同名仓库不属于本工具管理。请选择另一个 -SiteName，不会覆盖原站点。')
    branch=site['default_branch']
    if not re.fullmatch('[a-zA-Z0-9_-]+',branch):raise RuntimeError('请使用普通默认分支名称。')
    ref=path+'/git/ref/heads/'+branch
    head=api(ref)['object']['sha']
    tree_sha=api(path+'/git/commits/'+head)['tree']['sha']
    tree=api(path+'/git/trees/'+tree_sha)
    if tree.get('truncated') or any(x['type']!='blob' or x['path'] not in (*FILES,'README.md') for x in tree['tree']):
        raise RuntimeError('目标含有其他文件，已停止发布。请使用新站点名。')
    existing={x['path']:x['sha'] for x in tree['tree']}
    def blob_id(b):
        return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b,usedforsecurity=False).hexdigest()
    changes=[dict(path=f,mode='100644',type='blob',content=data[f].decode('utf8')) for f in FILES
             if existing.get(f)!=blob_id(data[f])]
    pages=api(path+'/pages',missing=True)
    if pages and (pages.get('cname') or pages.get('source',{}).get('branch')!=branch or
                  pages.get('source',{}).get('path')!='/'):
        raise RuntimeError('现有 Pages 使用其他发布来源或自定义域名，已停止。')
    if changes:
        obj=api(path+'/git/trees','POST',dict(base_tree=tree['sha'],tree=changes))
        commit=api(path+'/git/commits','POST',dict(message='Update Pocket Codex mobile site',tree=obj['sha'],parents=[head]))
        api(path+'/git/refs/heads/'+branch,'PATCH',dict(sha=commit['sha'],force=False))
    if pages is None:
        api(path+'/pages','POST',dict(source=dict(branch=branch,path='/')))
    return 'https://'+login.lower()+'.github.io/'+site['name']+'/'


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None


def check_web(url,data,seconds=180):
    opener=request.build_opener(NoRedirect)
    end=time.monotonic()+seconds
    while True:
        try:
            for f in FILES:
                if f=='.nojekyll':continue
                addr=url+('' if f=='index.html' else f)+'?pc='+str(time.time_ns())
                with opener.open(addr,timeout=15) as resp:
                    if resp.read(len(data[f])+1)!=data[f]:break
            else:
                print('已核对线上首页、脚本、样式及清单。',url,flush=True)
                return
        except OSError:pass
        if time.monotonic()>=end:
            raise RuntimeError('Pages 尚未就绪或文件不一致。稍后重试，不要清除配对。')
        time.sleep(6)


def configure(login,url,store):
    import tkinter as tk
    from tkinter import simpledialog
    from locator import settings,FILE
    import requests
    if store.file.exists() or store.device.exists():raise RuntimeError('检测到原配置，已停止。')
    app=tk.Tk()
    app.withdraw()
    try:
        token=simpledialog.askstring('Pocket Codex · 本机授权',
            f'站点 {url}\n请在 GitHub 创建仅勾选 gist 的经典令牌。\n仅在本机加密保存。确定后创建专用 Secret Gist。',
            show='●',parent=app)
    finally:app.destroy()
    if not token:raise RuntimeError('已取消本地授权，网页可保留，重试可继续。')
    token=token.strip()
    settings(url,'a'*32,token)
    with requests.Session() as s:
        s.trust_env=False
        s.headers.update({'Authorization':'Bearer '+token,'User-Agent':'Pocket-Codex-Installer'})
        r=s.get('https://api.github.com/user',timeout=20,allow_redirects=False)
        if r.status_code!=200 or r.headers.get('X-OAuth-Scopes','').strip()!='gist' or r.json().get('login')!=login:
            raise RuntimeError('必须使用当前 GitHub 账号的仅 gist 权限经典令牌。')
        r=s.post('https://api.github.com/gists',json={'public':False,'files':{FILE:{'content':'{}'}}},
                 timeout=25,allow_redirects=False)
        if r.status_code!=201:raise RuntimeError('未确认 Gist 创建成功，请在 GitHub 核对。')
        gist=r.json()
        if gist.get('public') is not False or set(gist.get('files',{}))!={FILE}:
            raise RuntimeError('专用 Gist 校验失败。')
        cfg=settings(url,gist['id'],token)
        if store.file.exists() or store.device.exists():raise RuntimeError('原配置已变化，未覆盖。')
        store.save(cfg)
        if store.load()!=cfg:raise RuntimeError('本机配置回读失败。')
    print('专用 Secret Gist 和本机加密配置已就绪。')


def main():
    parser=argparse.ArgumentParser()
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--local',action='store_true')
    modes.add_argument('--health',action='store_true')
    modes.add_argument('--create',metavar='SITE')
    args=parser.parse_args()
    data=assets()
    if args.local:return
    sys.path[:0]=[str(RT),str(RT/'vendor')]
    from locator import Store
    store=Store()
    if store.file.exists():
        cfg=store.load()
        print('沿用原固定入口，不更改配对。')
        check_web(cfg.pages,data,10)
        return
    if args.health:raise RuntimeError('固定入口尚未配置。')
    if store.device.exists():raise RuntimeError('已有设备配对，未创建新配置。请在插件中核对。')
    if not shutil.which('gh.exe'):raise RuntimeError('请安装 GitHub CLI。')
    login=api('user')['login']
    if not re.fullmatch('[A-Za-z0-9-]{1,39}',login):raise RuntimeError('无法识别 GitHub 账号。')
    print('发布公开静态站点：'+login+'/'+args.create,flush=True)
    url=publish(login,args.create,data)
    check_web(url,data)
    configure(login,url,store)


if __name__=='__main__':
    try:main()
    except (RuntimeError,ValueError) as error:sys.exit(str(error))
    except Exception as error:sys.exit('配置未完成，请检查网络、GitHub 授权和本机环境。'+type(error).__name__)
