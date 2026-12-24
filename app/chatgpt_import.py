"""Offline import. Only selected reference extracts enter knowledge.sqlite."""
import argparse
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile
import zlib
from collections import Counter
from datetime import datetime,timezone
import knowledge as kb

from settings import ROOT
from bridge import require_initialized
PART=re.compile(r'(^|/)conversations(?:[-_]\d+)?\.json$',re.I)
MAX_BYTES=2*1024**3
MAX_CHARS=64*1024**2
class Invalid(ValueError):pass

def array(raw):
    """Parse a top-level array incrementally. Bound a single conversation."""
    with io.TextIOWrapper(raw,encoding='utf-8-sig') as stream:
        yield from decode_array(stream)

def decode_array(stream):
    decoder=json.JSONDecoder()
    buf=''
    eof=False
    def fill(n=65536):
        nonlocal buf,eof
        more=stream.read(n)
        if not more:eof=True
        buf+=more
    def space():
        nonlocal buf
        while True:
            buf=buf.lstrip()
            if buf or eof:return
            fill()
    space()
    if not buf.startswith('['):raise Invalid('导出内容应为 ChatGPT 会话列表')
    buf=buf[1:]
    space()
    first=True
    while not buf.startswith(']'):
        if not first:
            if not buf.startswith(','):raise Invalid('JSON 列表损坏')
            buf=buf[1:]
            space()
        first=False
        if not buf.startswith('{'):raise Invalid('会话格式错误或文件被截断')
        while True:
            try:
                obj,idx=decoder.raw_decode(buf)
                break
            except json.JSONDecodeError:
                if eof or len(buf)>=MAX_CHARS:raise Invalid('会话损坏或单条超过 64 Mi 字符')
                fill(min(MAX_CHARS-len(buf),max(len(buf),65536)))
        yield obj
        buf=buf[idx:]
        space()
    buf=buf[1:]
    space()
    if buf:raise Invalid('会话列表尾部存在多余内容')

def conversations(path):
    if path.is_symlink() or not path.is_file():raise Invalid('请选择本地 ZIP 或 JSON 文件')
    if path.suffix.lower()=='.json':
        if path.stat().st_size>MAX_BYTES:raise Invalid('JSON 超过 2 GiB，请按分卷导入')
        with path.open('rb') as raw:yield from array(raw)
        return
    if path.suffix.lower()!='.zip':raise Invalid('只支持 ZIP 和 JSON')
    with zipfile.ZipFile(path) as z:
        parts=[i for i in z.infolist() if PART.search(i.filename) and not i.is_dir()]
        if not parts:raise Invalid('ZIP 中未找到 conversations.json 或其分卷')
        if len(parts)>256 or sum(i.file_size for i in parts)>MAX_BYTES:
            raise Invalid('会话数据过大，请分卷导入 JSON')
        for i in parts:
            if i.flag_bits&1:raise Invalid('不支持加密 ZIP')
            # No extraction. Attachments, user profiles and other archive members stay closed.
            with z.open(i) as raw:yield from array(raw)

def branch(record):
    nodes=record.get('mapping')
    if not isinstance(nodes,dict):raise Invalid('缺少 ChatGPT mapping，请确认导出来源')
    if not nodes:return []
    cursor=record.get('current_node')
    if not cursor:
        parents={n.get('parent') for n in nodes.values() if isinstance(n,dict)}
        leaves=set(nodes)-parents
        if len(leaves)!=1:return None
        cursor=leaves.pop()
    chain=[]
    seen=set()
    while cursor is not None:
        if not isinstance(cursor,str) or cursor in seen or not isinstance(nodes.get(cursor),dict):return None
        seen.add(cursor)
        node=nodes[cursor]
        message=node.get('message')
        if isinstance(message,dict):chain.append((cursor,message))
        cursor=node.get('parent')
    return reversed(chain)

def text_of(msg):
    data=msg.get('content')
    if not isinstance(data,dict) or data.get('content_type') not in ('text','multimodal_text'):return ''
    parts=data.get('parts',[])
    if not isinstance(parts,list):return ''
    return '\n'.join(part for part in parts if isinstance(part,str))

TOPIC=re.compile('《([^《》\\n]{1,64})》')
LABELS=[
 ('podcast',r'播客|podcast|音频访谈'),
 ('video',r'视频|纪录片|youtube|b站|讲座'),
 ('article',r'文章|论文|文献|公众号|期刊|article|research paper'),
 ('book',r'读书|阅读|精读|书籍|书评|书摘|著作|这本书|本书|书中|书单|作者观点|拆书|图书|书名|书讲|book\b|《[^》]+》')]
SUMMARY=re.compile('总结|提炼|读书笔记|摘要|梳理|观点|启示|概括|讲了什么|归纳|精读|笔记|解读|核心|要点|summary|summari[sz]e|takeaways',re.I)

def classify(s):
    return next((kind for kind,pattern in LABELS if re.search(pattern,s,re.I)),None)

def excerpt(text):
    # Keep a few complete sentences from an existing answer. No generative inference.
    text=re.sub(r'~{3}.*?(?:~{3}|$)|\x60{3}.*?(?:\x60{3}|$)','',text,flags=re.S)
    parts=[]
    for s in re.split(r'\n+|(?<=[。！？])|(?<=[.!?])\s+',text):
        s=kb.clean(re.sub(r'[*_#\x60>]+','',s).lstrip(' -•'))
        if len(s)<8 or len(s)>360 or s.endswith(('？','?',':','：')):continue
        if re.search('^(?:好的|当然|没问题|如果你|下面我|我可以|我会|以下是|你可以|你应该|建议你|请你|sure[,!]|here (?:is|are))',s,re.I):continue
        if s not in parts:parts.append(s)
        if len(parts)>=120:break
    chosen=[]
    for i,s in sorted(enumerate(parts),key=lambda x:(not bool(SUMMARY.search(x[1])),x[0])):
        if sum(len(t)+1 for _,t in chosen)+len(s)<=600:chosen.append((i,s))
        if len(chosen)>=5:break
    return ' '.join(s for _,s in sorted(chosen))

def date_of(stamp):
    try:return datetime.fromtimestamp(float(stamp),timezone.utc).date().isoformat()
    except (TypeError,ValueError,OverflowError,OSError):return ''

def preview(root,path,scope='reading',match=''):
    known=kb.known(root)
    items=[]
    counts=Counter()
    for record in conversations(path):
        counts['conversations']+=1
        chain=branch(record)
        if chain is None:
            counts['unclear_branch']+=1
            continue
        title=kb.clean(record.get('title') or '')[:140]
        if kb.excluded(title):
            counts['filtered']+=1
            continue
        prompt=''
        category=classify(title)
        work=''
        for uid,msg in chain:
            author=msg.get('author') or {}
            meta=msg.get('metadata') or {}
            if not isinstance(author,dict) or not isinstance(meta,dict) or meta.get('is_visually_hidden_from_conversation'):continue
            role=author.get('role')
            if role=='user':
                prompt=text_of(msg)
                if len(prompt)>4096 or kb.excluded(prompt):
                    prompt='不要保存'
                    work=''
                    category=classify(title)
                    continue
                if classify(prompt) and classify(prompt)!=category:work=''
                works=TOPIC.findall(prompt)
                if works:
                    work='《'+works[0]+'》' if len(works)==1 else ''
                category=classify(prompt) or category
                continue
            if role!='assistant' or msg.get('recipient') not in (None,'all'):continue
            if msg.get('channel') not in (None,'final') or msg.get('status') not in (None,'finished_successfully'):continue
            text=text_of(msg)
            if not text:continue
            if len(text)>150000 or prompt=='不要保存' or kb.excluded(text):
                counts['filtered']+=1
                continue
            kind=category or classify(text[:300]) or 'discussion'
            if scope=='reading' and (kind=='discussion' or not SUMMARY.search(title+' '+prompt+' '+text[:800])):
                counts['outside_scope']+=1
                continue
            if scope not in ('reading','all') and kind!=scope:continue
            display=title or '未命名资料'
            if work and work not in display:display=(work+' '+display)[:140]
            if match and match.casefold() not in (display+' '+text).casefold():continue
            short=excerpt(text)
            if len(short)<8:
                counts['no_excerpt']+=1
                continue
            ref=kb.digest(str(record.get('conversation_id') or record.get('id') or '')+'/'+uid)[:20]
            try:
                note=kb.make_note('chatgpt',kind,display,short,date_of(msg.get('create_time') or record.get('create_time')),ref)
            except ValueError:
                counts['filtered']+=1
                continue
            if note['key'] in known:
                counts['duplicates']+=1
                continue
            known.add(note['key'])
            items.append(note)
    return counts,items

def select(items,choice):
    if choice=='all':return items
    indices=set()
    for part in choice.split(','):
        m=re.fullmatch(r'(\d+)(?:-(\d+))?',part.strip())
        if not m:raise Invalid('编号格式错误，未保存')
        first=int(m[1])
        last=int(m[2] or first)
        if not 1<=first<=last<=len(items):raise Invalid('编号超出范围，未保存')
        indices.update(range(first-1,last))
    return [items[i] for i in sorted(indices)]

def choose():
    try:
        proc=subprocess.run(['/usr/bin/osascript','-e',
          'POSIX path of (choose file with prompt "选择 ChatGPT 官方导出 ZIP 或 conversations.json")'],
          capture_output=True,text=True,check=False)
        if not proc.returncode:return proc.stdout.rstrip('\n')
        if '-128' in proc.stderr:return ''
    except OSError:pass
    return input('选择器不可用，请输入本地文件路径，回车取消\n').strip()

def interactive():
    print('MemoryBridge 4.0   ·   ChatGPT 知识导入\n只在本机处理，不上传文件。不会写入个人记忆。')
    action=input('回车选择导出文件，输入 u 撤销历史批次，输入 q 退出\n').strip().lower()
    if action=='q':return
    if action in ('u','undo'):
        batch=input('请输入要撤销的批次号\n').strip()
        if not re.fullmatch('[0-9a-f]{32}',batch):
            print('批次号无效。')
            return
        n=kb.undo(ROOT,batch)
        if not n:print('未找到该批次。')
        elif input('将移除该批次的 %d 条笔记。输入 yes 确认，其他输入取消\n'%n).strip()=='yes':
            print('已撤销',kb.undo(ROOT,batch,True),'条笔记。')
        return
    chosen=choose()
    if not chosen:return
    mode=input('回车筛选阅读和音视频总结，输入 2 只看书籍，输入 3 包括其他讨论。输入 q 退出\n').strip()
    if mode not in ('','2','3'):return
    keyword=input('可输入书名或关键词缩小范围，直接回车跳过\n').strip()
    counts,items=preview(ROOT,Path(chosen),{'':'reading','2':'book','3':'all'}[mode],keyword)
    print('共检查 %d 个会话，有 %d 条新候选。跳过 %d 条重复项，过滤 %d 项。'%(
        counts['conversations'],len(items),counts['duplicates'],counts['filtered']))
    if counts['unclear_branch']:print('跳过分支不明确的会话',counts['unclear_branch'])
    if not items:return
    print(kb.NOTICE+'\n标题和摘句会保存在本机，过滤可能有遗漏，请先核对。')
    labels=dict(book='书籍',article='文章',podcast='播客',video='视频',discussion='讨论')
    start=0
    while True:
        for i,n in enumerate(items[start:start+6],start+1):
            print('\n%d. [%s] %s  %s\n%s'%(i,labels[n['kind']],n['title'],n['day'],n['summary']))
        choice=input('\n输入 n 下一页、p 上一页、编号（如 1,3-5）或 all 全部候选。直接回车取消\n').strip()
        if not choice or choice=='q':return
        if choice=='n':
            if start+6<len(items):start+=6
            else:print('已经到最后一页。')
        elif choice=='p':start=max(0,start-6)
        else:
            try:picked=select(items,choice)
            except Invalid:
                print('请重新输入有效编号。')
                continue
            break
    if input('将保存 %d 条知识摘句。输入 yes 确认，其他输入取消\n'%len(picked)).strip().lower()!='yes':return
    out=kb.save(ROOT,picked)
    print('已新增 %d 条，跳过重复 %d 条。'%(out['added'],out['duplicates']))
    if out['batch']:print('撤销批次号',out['batch'])

def main():
    parser=argparse.ArgumentParser(description='只导入本地 ChatGPT 导出包中的知识摘句，默认仅预览数量。')
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--file',type=Path)
    group.add_argument('--interactive',action='store_true')
    group.add_argument('--undo')
    parser.add_argument('--scope',choices=('reading','all',*kb.TYPES),default='reading')
    parser.add_argument('--match',default='')
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    try:require_initialized()
    except ValueError as exc:raise Invalid(str(exc)) from None
    if args.interactive:return interactive()
    if args.undo:
        result=dict(batch=args.undo,affected=kb.undo(ROOT,args.undo,args.apply),applied=args.apply)
    else:
        counts,items=preview(ROOT,args.file,args.scope,args.match)
        result=dict(counts=counts,candidates=len(items),types=Counter(x['kind'] for x in items),applied=args.apply)
        if args.apply:result.update(kb.save(ROOT,items))
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':
    os.umask(0o077)
    try:main()
    except Invalid as e:sys.exit(str(e))
    except (EOFError,KeyboardInterrupt):sys.exit('已取消。')
    except (ValueError,TypeError,AttributeError,RecursionError,RuntimeError,OSError,zipfile.BadZipFile,zlib.error,kb.sqlite3.Error):
        sys.exit('无法处理该文件。请检查官方导出格式、文件完整性和本地读写权限。')
