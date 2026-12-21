"""Local-only Windows form. Credentials never pass through an MCP argument or result."""
import ctypes,sys,json
from pathlib import Path
rt=Path(__file__).resolve().parent/'runtime'
sys.path[:0]=[str(rt),str(rt/'vendor')]
from locator import Store,settings
from pairing import protect
import tkinter as tk
from tkinter import ttk,messagebox

def edit(store):
    try:old=store.load()
    except (KeyError,TypeError,ValueError,OSError):old=None
    try:ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:pass
    root=tk.Tk()
    root.title('Pocket Codex · 固定入口')
    root.resizable(False,False)
    root.configure(bg='#fafafa')
    body=tk.Frame(root,bg='#fafafa',padx=24,pady=20)
    body.pack()
    def label(text,size=10,color='#686870',weight='normal'):
        tk.Label(body,text=text,font=('Microsoft YaHei UI',size,weight),bg='#fafafa',fg=color,anchor='w',justify='left').pack(fill='x',pady=(0,5))
    label('手机固定入口',15,'#212126','bold')
    label('仅保存在当前 Windows 账户，令牌不会发到聊天中。')
    entries=[]
    for title,initial in [('GitHub Pages 首页',old.pages if old else ''),('Secret Gist ID',old.gid if old else ''),('GitHub Token · 仅勾选 gist 权限','')]:
        label(title,10,'#212126')
        e=ttk.Entry(body,width=48,font=('Segoe UI',11),show='●' if len(entries)==2 else '')
        e.insert(0,initial);e.pack(fill='x',ipady=4,pady=(0,12));entries.append(e)
    label('已保存令牌，留空沿用。更换网址或 Gist 需要重新配对。' if old else '请使用专用的 Secret Gist 和仅有 gist 权限的经典令牌。')
    result=[]
    def save():
        try:cfg=settings(entries[0].get(),entries[1].get(),entries[2].get().strip() or (old.token if old else ''))
        except ValueError as e:messagebox.showerror('请检查配置',str(e),parent=root);return
        changed=not old or old.binding!=cfg.binding
        if changed and store.device.exists() and not messagebox.askyesno('更换固定入口','将撤销原配对、推送订阅和临时草稿，需要重新扫码。继续吗？',parent=root):return
        result.append(protect(json.dumps(vars(cfg)).encode()))
        entries[2].delete(0,'end');root.destroy()
    row=tk.Frame(body,bg='#fafafa');row.pack(fill='x',pady=(10,0))
    ttk.Button(row,text='保存设置',command=save).pack(side='right',ipadx=8,ipady=4)
    ttk.Button(row,text='取消',command=root.destroy).pack(side='right',padx=8,ipady=4)
    root.bind('<Escape>',lambda e:root.destroy())
    root.update_idletasks()
    root.geometry(f'+{max(0,(root.winfo_screenwidth()-root.winfo_width())//2)}+{max(0,(root.winfo_screenheight()-root.winfo_height())//2)}')
    root.lift();root.attributes('-topmost',True);root.after(250,lambda:root.attributes('-topmost',False))
    entries[2 if old else 0].focus_set()
    root.mainloop()
    if result:sys.stdout.buffer.write(result[0])
if __name__=='__main__':edit(Store())
