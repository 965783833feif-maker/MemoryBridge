"""Local index for a small personal corpus. No persistent mirror of private text."""
import re, unicodedata, sqlite3, difflib, contextlib
from settings import compact_text, local_rules

GROUPS=[
 ('导出格式','输出文件类型','导出文件类型','文件输出方式','输出格式','默认导出格式'),
 ('沟通偏好','回答风格','回复风格','沟通方式','表达偏好'),
 ('复盘','事后回顾','回顾总结'),('技能','能力提升','学习成长'),
 ('任务进度','项目进度','完成情况'),('选型','方案选择','技术选择')]
def canonical(x):
    x=unicodedata.normalize('NFKC',x).casefold()
    for group in GROUPS:
        for term in sorted(group,key=len,reverse=True):x=x.replace(term,group[0])
    return re.sub(r'[^\w]+','',x)
def tokens(x):
    x=canonical(x)
    return sorted(set([x[i:i+2] for i in range(len(x)-1)]+re.findall('[a-z0-9]+',x)))
def ranks(docs,q):
    terms=tokens(q)[:80]
    if not terms:return {}
    with contextlib.closing(sqlite3.connect(':memory:')) as index:
        try:index.execute('create virtual table docs using fts5(words)')
        except sqlite3.OperationalError:return {}
        index.executemany('insert into docs(rowid,words) values(?,?)',[(i,' '.join(tokens(x))) for i,x in docs])
        expr=' OR '.join('"'+t+'"' for t in terms)
        return {i:1/(n+1) for n,(i,) in enumerate(index.execute('select rowid from docs where docs match ? order by bm25(docs)',(expr,)))}
def find(c,scope,a):
    q=canonical(a.get('query','')[:180])
    hints=expand(q)
    core=re.sub('请问|帮我|我想知道|什么|怎么|如何|哪些|哪里|我的|平时|现在|应该|一下|[我的了呢吗是]', '', q)
    terms=set(tokens(q))
    # Avoid matching unrelated program names via common Latin trigrams.
    identifier=re.fullmatch(r'[a-z][a-z0-9_]{1,80}',q)
    names=[q.replace('_','')] if identifier and not hints else []
    if a.get('query','').strip() and not q:return []
    aliases={}
    for t,k in c.execute('select topic,alias from aliases where scope=?',(scope,)):
        aliases.setdefault(t,[]).append(k)
    docs=[]; hits=[]
    for r in c.execute("""select e.*,(select count(*) from events p where p.scope=e.scope and
        p.topic=e.topic and p.state='pending') pending from events e where scope=? and state='active'""",(scope,)):
        r=label(r)
        if r.get('valid_until') and r['valid_until'] < __import__('datetime').date.today().isoformat():continue
        requested=a.get('kind')
        if requested is None:
            if r['kind'] not in ('fact','reference'):continue
        elif r['kind']!=requested:continue
        if scope!='private':
            r['value']=visible(r['key'],r['value'],r['category'])
            if not r['value']:continue
        if a.get('category') and a['category']!=r['category']:continue
        keys=[canonical(x) for x in [r['topic']]+aliases.get(r['topic'],[])]
        body=canonical(r['value'])
        docs.append((r['id'],' '.join(keys+[body])))
        seq=max(difflib.SequenceMatcher(None,q,k).ratio() for k in keys)
        joined=' '.join(keys+[body]).replace('_','')
        if names and not any(name in joined for name in names):continue
        overlap=len(terms.intersection(tokens(' '.join(keys+[body]))))/max(1,len(terms))
        score=1 if not q else 110 if q in keys else 90 if any(q in k for k in keys) else 75 if q in body else max(55*seq,60*overlap)
        if q:
            if names:score=max(score,69)
            matched={h for h in hints if any(h in k for k in keys)}
            if matched:score=max(score,83+min(len(matched)-1,2)*11)
            if len(core)>=2 and any(core in k for k in keys):score=max(score,71)
            if len(core)>=3 and core in body:score=max(score,61)
            # Reward specific phrases shared with the body even for long questions.
            for size in (5,4,3):
                if any(core[j:j+size] in body for j in range(len(core)-size+1)):
                    score=max(score,29+size*6)
                    break
        if not q or score>=32:hits.append((score,dict(r)))
    rank=ranks(docs,q)
    hits.sort(key=lambda h:(h[0]+10*rank.get(h[1]['id'],0),h[1]['at'],h[1]['id']),reverse=True)
    return [r for _,r in hits[:30]]

# Query expansion never changes topic identity or write matching.
def expand(q):
    hints = []
    for topic, phrases in local_rules().get("topics", {}).items():
        if any(term and term in q for term in map(canonical, phrases)):
            target = canonical(topic)
            if target:
                hints.append(target)
    return hints


# Common data categories only. Local additions are matched literally.
_PROTECTED = re.compile(
    r"别记|不要记|不要保存|不保存|别保存|密码|私钥|助记词|验证码|口令|密钥|"
    r"password|secret|apikey|accesstoken|bearer|token[:=]|sk[a-z0-9]{12,}|gh[pousr][a-z0-9]{8,}|"
    r"身份证|护照号|住址|家庭地址|手机号|电话号|微信号|[\w.]+@[\w.]+\.\w+|\d{11}|"
    r"1[3-9]\d[.()]?\d{4}[.()]?\d{4}|出生|籍贯|家庭成员|婚姻状况|"
    r"健康数据|医疗|病史|病历|疾病|诊断|确诊|诊疗|处方|用药|服药|手术|体检|"
    r"身体指标|体重|血压|血糖|"
    r"财务|薪资|薪酬|工资|[年月]薪|收入|支出|资产|负债|存款|余额|还款|银行[卡账]|"
    r"内部机密|商业机密|客户名单|保密资料|公司机密|"
    r"salary|medicalhistory|diagnosed|bankaccount|creditcard|bloodpressure|bodyweight"
)
_CURRENCY = re.compile(
    r"(?:[$€£¥₹₩]|usd|eur|gbp|cny|jpy|hkd|人民币)\d|"
    r"\d(?:[千百十万亿]+)?(?:元|人民币|美元|欧元|英镑|日圆|usd|eur|gbp|cny|jpy|hkd)"
)


def sensitive(*parts):
    text = unicodedata.normalize("NFKC", " ".join(map(str, parts))).casefold()
    if re.search(r"/users/[^/]+/|/home/[^/]+/|[a-z]:[\\/]users[\\/]|(?:姓名|证件号):|-----begin", text):
        return True
    compact = compact_text(text)
    if _PROTECTED.search(compact) or _CURRENCY.search(compact):
        return True
    return any(term in compact for term in local_rules().get("sensitive_terms", ()))


def visible(key, value, category):
    if category in ('健康','财务') or sensitive(key,category):
        return None
    if not sensitive(value):
        return value
    return None

# Content type and provenance are independent. Never promote unverified imports.
def kind(key, value, evidence):
    text = re.sub(r'\s+', '', unicodedata.normalize('NFKC', key+'。'+value)).lower()
    advice = re.search(r'建议|推荐你|最好|不妨|应当|应该|需避开|不如试试|值得尝试|可以考虑|建议采用|you(?:should|could)|irecommend',text)
    guess = re.search(r'推断|推测|推算|猜测|估计|疑似|可能|或许|大概|也许|大概率|概率高|看起来|似乎|应该是|很像|probably|likely|mightbe',text)
    if evidence=='inference' or guess:
        return 'inference'
    if advice:
        return 'advice'
    if evidence in ('explicit','verified'):
        return 'fact'
    return 'reference'

def label(row):
    result=dict(row)
    if 'kind' not in result:
        result['kind']=kind(result['key'],result['value'],result['evidence'])
    return result
