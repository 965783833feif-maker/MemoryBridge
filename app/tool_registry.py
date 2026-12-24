"""Local, derived tool inventory. No memory database access, no shell expansion."""
from __future__ import annotations
import os, re, stat, json, time, tempfile, hashlib, shutil, fcntl
from settings import ROOT, REGISTRY_ENABLED, local_rules, registry_sources
from pathlib import Path
from datetime import datetime, timezone
from collections import Counter
from urllib.parse import urlsplit
import tomllib
import unicodedata

SAFE = re.compile(r'[\w.-]{1,90}\Z')
VERSION_RE = re.compile(r'v?\d+(?:\.\d+){0,5}(?:[-+][A-Za-z0-9.]+)?\Z')
def name_ok(s):
    return isinstance(s,str) and bool(SAFE.fullmatch(s)) and not re.search(
        r'(?i)^(?:sk-|gh[pousr]_|eyJ)|(?:token|secret|password|api.key)[_-]|[A-Za-z0-9]{32,}|\d{11}',s)

def stamp(t=None):
    return datetime.fromtimestamp(time.time() if t is None else t,timezone.utc).isoformat(timespec='seconds')

def read_file(p,limit=2000000):
    with open(p,'rb',opener=lambda path,flags:os.open(path,flags|os.O_NONBLOCK)) as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):raise ValueError()
        data=f.read(limit+1)
        if len(data)>limit:raise ValueError()
        return data

def version(s):
    return s if isinstance(s,str) and VERSION_RE.fullmatch(s) else None

def config_file(path):
    raw=read_file(path,4000000).decode('utf-8-sig')
    if path.suffix=='.toml':
        d=tomllib.loads(raw)
    else:d=json.loads(raw)
    if not isinstance(d,dict):raise ValueError()
    return d

def field(text,key):
    m=re.search(r'(?m)^'+key+r':[ \t]*([^\n]*)',text)
    return m[1].strip().strip('"\'') if m else ''

def skill_version(meta):
    direct=version(field(meta,'version'))
    if direct:return direct
    block=re.search(r'(?m)^metadata:[ \t]*\n((?:[ \t]+[^\n]*\n?)+)',meta)
    if not block:return None
    lines=[line for line in block[1].splitlines() if line.strip()]
    if not lines:return None
    indent=min(len(line)-len(line.lstrip()) for line in lines)
    return version(field('\n'.join(line[indent:] for line in lines),'version'))

def prerequisites(meta):
    extra={}
    if field(meta,'disable-model-invocation').lower()=='true':
        extra['automatic_invocation_disabled']=True
    bins=re.search(r'(?m)^[ \t]*bins:[ \t]*(\[[^\n]*\]|(?:\n[ \t]+-[ \t]+[^\n]+)+)',meta)
    if bins:
        names=[word.strip(' \t\'"') for word in re.split(r',|\n\s*-\s*',bins[1].strip('[]'))]
        names=[n for n in names if name_ok(n)]
        if names:
            extra['declared_bins']=len(names)
            extra['missing_bins']=[n for n in names if not shutil.which(n)]
    return extra

def header(p):
    raw=read_file(p)
    text=raw.decode('utf-8-sig').replace('\r\n','\n')
    parts=re.split(r'(?m)^---[ \t]*$',text,maxsplit=2)
    meta=parts[1] if len(parts)==3 and not parts[0].strip() else ''
    n=field(meta,'name')
    desc=field(meta,'description')
    # Never send a third-party description to a model. Match locally only.
    if desc in ('>','|','>-','|-'):
        block=re.search(r'(?m)^description:.*\n((?:[ \t]+.*(?:\n|$))+)',meta)
        desc=block[1].strip() if block else ''
    good=name_ok(n) and bool(desc) and desc.lower() not in ('null','~')
    return n if name_ok(n) else p.parent.name,skill_version(meta),good,desc,raw,prerequisites(meta)

def enabled(v):
    return v.get('enabled') is not False and v.get('disabled') is not True

def resolve_entry(val,plugin):
    if plugin:
        val=val.replace('$'+'{PLUGIN_ROOT}',str(plugin)).replace('$'+'{CLAUDE_PLUGIN_ROOT}',str(plugin))
    if '$' in val or '\0' in val or val.startswith('~'):return None
    if os.path.isabs(val):return Path(val)
    return None

def static_check(cfg,plugin):
    if not enabled(cfg):return 'disabled'
    url=cfg.get('url') or cfg.get('serverUrl')
    if url:
        try:
            u=urlsplit(url)
            return 'remote_unverified' if u.scheme in ('http','https') and u.hostname else 'invalid_config'
        except Exception:return 'invalid_config'
    cmd=cfg.get('command')
    args=cfg.get('args',[])
    if not isinstance(cmd,str) or not cmd or not isinstance(args,list) or not all(isinstance(x,str) for x in args):
        return 'invalid_config'
    exe=resolve_entry(cmd,plugin)
    if not exe:
        if '/' in cmd or '$' in cmd:return 'unresolved'
        found=shutil.which(cmd)
        if not found:return 'missing_executable'
        exe=Path(found)
    if not exe.is_file() or not os.access(exe,os.X_OK):return 'missing_executable'
    if args and args[0].endswith(('.py','.mjs','.cjs','.js','.ts','.sh','.rb','.jar')):
        entry=resolve_entry(args[0],plugin)
        if not entry and args[0].startswith('./') and isinstance(cfg.get('cwd'),str):
            base=resolve_entry(cfg['cwd'],plugin)
            if base:entry=base/args[0]
        if not entry:return 'unresolved'
        if not entry.is_file() or not os.access(entry,os.R_OK):return 'missing_entry'
    return 'local_unverified'

class Inventory:
    def __init__(self,home):
        self.home=home
        self.rows=[]
        self.issues=[]
        self.descriptions={}
        self.hashes={}
        self.by_client={}

    def config(self,p,source):
        try:return config_file(p)
        except FileNotFoundError:return {}
        except (OSError,ValueError,RecursionError):
            self.issues.append(source+':unreadable_config')
            return {}

    def entries(self,p):
        try:return sorted(p.iterdir(),key=lambda f:f.name)
        except FileNotFoundError:return []
        except OSError:
            self.issues.append('directory_unreadable')
            return []

    def add(self,client,typ,name,source,check,**fields):
        if not name_ok(name):
            self.issues.append('unsafe_name_omitted')
            return None
        r=dict(client=client,type=typ,name=name,source=source,check=check)
        r.update({k:v for k,v in fields.items() if v is not None})
        self.rows.append(r)
        return r

    def skills(self,client,folder,source,state=None):
        for d in self.entries(folder):
            if d.name.startswith('.') or not name_ok(d.name):continue
            p=d/'SKILL.md'
            try:
                if not p.is_file():
                    if d.is_symlink() and not d.exists(): self.add(client,'skill',d.name,source,'broken_link')
                    elif d.is_dir() and source in ('user','shared','config'): self.add(client,'skill',d.name,source,'missing_manifest')
                    continue
                n,v,good,desc,raw,extra=header(p)
                r=self.add(client,'skill',n,source,state or ('manifest_ok' if good else 'invalid_manifest'),version=v,
                           directory=d.name,modified=stamp(p.stat().st_mtime),**extra)
                if r and r['check']=='manifest_ok' and extra.get('missing_bins'):r['check']='missing_dependency'
                if r:
                    self.hashes[id(r)]=hashlib.sha256(raw).digest()
                    self.descriptions[id(r)]=desc[:2000].lower()
            except (OSError,ValueError,RuntimeError):
                self.add(client,'skill',d.name,source,'unreadable')

    def servers(self,client,servers,source,plugin=None,state=None):
        if not isinstance(servers,dict):
            self.issues.append(source+':invalid_servers')
            return
        for name,cfg in servers.items():
            if not isinstance(cfg,dict):
                self.add(client,'mcp',name,source,'invalid_config')
                continue
            try:status=state or static_check(cfg,plugin)
            except (OSError,ValueError,TypeError):status='invalid_config'
            r=self.add(client,'mcp',name,source,status)
            if not r:continue
            key = (plugin.name+'_' if plugin else '')+name
            self.by_client[client, key] = r

    def plugin(self,client,d,source,state):
        self.skills(client,d/'skills',source,state)
        for file in ['mcp_config.json','.mcp.json']:
            if not (d/file).is_file():continue
            config=self.config(d/file,source)
            self.servers(client,config.get('mcpServers',config.get('mcp_servers',config)),source,d,state)

    def cached_plugins(self, client, base, prefs):
        for store in self.entries(base):
            if not name_ok(store.name) or not store.is_dir():continue
            for plug in self.entries(store):
                if not name_ok(plug.name) or not plug.is_dir():continue
                ident=plug.name+'@'+store.name
                pref=prefs.get(ident)
                state=('disabled' if not enabled(pref) else None) if isinstance(pref,dict) else 'cache_only'
                versions=[d for d in self.entries(plug) if name_ok(d.name) and d.is_dir() and not d.is_symlink()]
                for d in versions:
                    self.plugin(client,d,'plugin/'+ident+'/'+d.name,state or ('cached_version' if len(versions)>1 else None))

    def cached_tools(self, client, base):
        for directory in self.entries(base):
            if not name_ok(directory.name) or not directory.is_dir():continue
            files=[f for f in self.entries(directory) if f.suffix=='.json' and f.is_file()]
            if not files:continue
            row = self.by_client.get((client, directory.name))
            if not row:
                row = self.add(client, 'mcp', directory.name, 'cache', 'cache_only')
            if row:
                row['cached_tools']=len(files)
                row['cached_at']=stamp(max(f.stat().st_mtime for f in files))
                self.descriptions[id(row)]=' '.join(f.stem.lower() for f in files)

    def discover(self, sources):
        for client, groups in sources.items():
            def paths(kind):
                for value in groups.get(kind, []):
                    yield self.home / value[2:] if value.startswith("~/") else Path(value)

            prefs = {}
            for path in paths("configs"):
                cfg = self.config(path, client)
                if isinstance(cfg.get("plugins"), dict):
                    prefs.update(cfg["plugins"])
                servers = cfg.get("mcpServers", cfg.get("mcp_servers", {}))
                self.servers(client, servers, "config")
            for folder in paths("skills"):
                self.skills(client, folder, "user")
            for folder in paths("plugins"):
                for d in self.entries(folder):
                    if not name_ok(d.name) or not d.is_dir():continue
                    source = "plugin/" + d.name
                    meta = self.config(d/"plugin.json", source)
                    pref = prefs.get(d.name, {})
                    active = enabled(meta) and isinstance(pref, dict) and enabled(pref)
                    self.plugin(client, d, source, None if active else "disabled")
            for folder in paths("plugin_caches"):
                self.cached_plugins(client, folder, prefs)
            for folder in paths("tool_caches"):
                self.cached_tools(client, folder)
        manifests = {}
        for row in self.rows:
            if id(row) in self.hashes:
                manifests.setdefault(row["name"], set()).add(self.hashes[id(row)])
        for row in self.rows:
            if id(row) in self.hashes and len(manifests[row["name"]]) > 1:
                row["different_manifest"] = True
        return self


def inventory(home, caller, sources, serving=False):
    scan = Inventory(home).discover(sources)
    if serving:
        for row in scan.rows:
            if (row['type'] == 'mcp' and row['client'] == caller
                    and row['name'] == 'memory_bridge' and row['source'] == 'config'):
                row['session'] = 'responding'
    return scan


def memory_alerts(rows):
    """Compare visible facts to a fresh in-memory scan. Never cache personal facts."""
    candidates=[]
    for row in rows:
        if row.get('pending'):
            row['warning']='存在待确认记录，请先核对时间线。'
        if row['kind'] not in ('fact','reference'):continue
        text=row['key']+' '+row['value']
        versions=set(re.findall(r'(?i)(?:v|版本[为 ]*)?(\d+\.\d+\.\d+)(?![\d.])',text))
        if versions and REGISTRY_ENABLED:
            candidates.append((row, text, versions))
    if not candidates:return
    try:
        scan=Inventory(Path.home()).discover(registry_sources())
    except (OSError,ValueError,RuntimeError,RecursionError):
        for row,*_ in candidates:
            row['warning']=row.get('warning','')+'清单读取异常，请另行核验。'
        return
    installed={}
    for item in scan.rows:
        if item['check']=='manifest_ok' and item.get('version'):
            installed.setdefault(item['name'],set()).add(item['version'].lstrip('v'))
    for row, text, versions in candidates:
        for name, found in installed.items():
            if len(compact(name)) >= 4 and compact(name) in compact(text) and versions != found:
                row['warning'] = row.get('warning','') + '记忆与安装版本不一致，清单显示 ' + name + ' ' + ', '.join(sorted(found)) + '。'


def snapshot(scan):
    # Session state never transfers to another client.
    records=[{k:v for k,v in r.items() if k!='session'} for r in scan.rows]
    return dict(schema=1,scanned_at=stamp(),issues=scan.issues,items=records)

def persist(root,scan):
    if not root.is_dir():return False
    target=root/'tool-registry.json'
    with open(root/'registry.lock','a',opener=lambda p,f:os.open(p,f|os.O_NOFOLLOW,0o600)) as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        data=snapshot(scan)
        with tempfile.NamedTemporaryFile(dir=root,delete=False) as f:
            f.write(json.dumps(data,ensure_ascii=False,indent=2).encode())
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name,target)
    return True

# Only rank names already discovered. No dependency can be inferred from an alias.
def compact(s):
    return re.sub(r'[\W_]+','',unicodedata.normalize('NFKC',s).casefold())

def match(row,desc,q,term,uses):
    name=row['name'].casefold()
    ident=compact(name)
    if not q or name==q or (ident and term==ident):return 0
    if not term:return None
    if len(ident)>=3 and ident in term:return 1
    if len(term)>=3 and term in ident:return 1
    if any(w and w in term for w in uses.get(name,())):return 2
    if q in name or q in row.get('directory','').casefold():return 3
    if q in desc:return 4
    if len(term)>=3 and term in compact(desc):return 4
    return None

def query(root,caller,args,*,home=None,serving=False):
    if not REGISTRY_ENABLED:
        raise ValueError('工具清单未启用')
    if not isinstance(args,dict) or set(args)-{'session_mcp','session_skills','query','type','client','offset','limit','summary'}:
        raise ValueError('工具目录参数无效')
    sources=registry_sources()
    kind=args.get('type','all')
    client=args.get('client','all')
    q=args.get('query','')
    limit=args.get('limit',20)
    start=args.get('offset',0)
    if (client not in (*sources,'all') or kind not in ('all','skill','mcp') or
        not isinstance(q,str) or len(q)>100 or type(limit)!=int or not 1<=limit<=100 or
        type(start)!=int or start<0 or type(args.get('summary',False))!=bool):
        raise ValueError('工具目录筛选条件无效')
    observed={}
    for typ,fieldname in [('mcp','session_mcp'),('skill','session_skills')]:
        if fieldname in args:
            names=args[fieldname]
            if not isinstance(names,list) or len(names)>500 or not all(name_ok(n) for n in names):
                raise ValueError('仅接收当前会话工具名')
            observed[typ]=set(names)
    scan=inventory(home or Path.home(),caller,sources,serving)
    try:saved=persist(root,scan)
    except OSError:saved=False
    # Session observations belong only to this response, never the shared cache.
    for row in scan.rows:
        if caller==row['client'] and row['type'] in observed and 'session' not in row:
            row['session']='name_listed' if row['name'] in observed[row['type']] else 'not_listed'
    rows=[]
    q=q.strip().casefold()
    term=compact(q)
    uses={k.casefold(): list(map(compact,v)) for k,v in local_rules().get("tools",{}).items()}
    for r in scan.rows:
        if client not in ('all',r['client']) or kind not in ('all',r['type']):continue
        score=match(r,scan.descriptions.get(id(r),''),q,term,uses)
        if score is None:continue
        rows.append((score,r))
    rows=[r for _,r in sorted(rows,key=lambda pair:(pair[0],pair[1]['check'] in ('disabled','cache_only','missing_manifest','invalid_config'),pair[1]['type'],pair[1]['name'],pair[1]['client'],pair[1]['source']))]
    stats={}
    for key in sources:
        part=[r for r in rows if r['client']==key]
        if not part:continue
        stats[key]=dict(checks=dict(Counter(r['check'] for r in part)),
          unique_skill_manifests=len({r['name'] for r in part if r['check']=='manifest_ok'}),
          unique_enabled_mcp=len({r['name'] for r in part if r['type']=='mcp' and r['check'] not in ('disabled','cache_only','cached_version','invalid_config')}))
    return dict(scanned_at=stamp(),caller=caller,persisted=saved,issues=scan.issues,total=len(rows),stats=stats,
        notice=('仅静态检查配置和清单，调用前请核对当前会话权限。' if sources else '请先在本地 rules.json 的 registry 中指定扫描路径。'),
        items=[] if args.get('summary') else rows[start:start+limit],
        next_offset=start+limit if start+limit<len(rows) and not args.get('summary') else None)

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('query',nargs='?',default='')
    parser.add_argument('--client',default='all')
    parser.add_argument('--type',default='all')
    parser.add_argument('--summary',action='store_true')
    parser.add_argument('--limit',type=int,default=20)
    parser.add_argument('--offset',type=int,default=0)
    args=parser.parse_args()
    if not REGISTRY_ENABLED:
        parser.error('仅在明确允许本机工具扫描后设置 MEMORYBRIDGE_REGISTRY=1')
    from bridge import require_initialized
    require_initialized()
    print(json.dumps(query(ROOT,'cli',vars(args)),ensure_ascii=False,indent=2))
