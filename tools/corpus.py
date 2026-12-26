"""Build entities.json from local PoB-PoE2 data."""
import re,json,sys,glob,os
from tools.gemlines import add_lines, translate

root,out=sys.argv[1:3]; E=[]
SD=root+'/src/Data/StatDescriptions/'
def descs(path):
    '''stat id -> first text, for single-stat descriptions'''
    out={}
    if not os.path.exists(path): return out
    for b in re.split(r'\n\t\[\d+\]=\{',open(path,encoding='utf8').read()):
        ids=re.findall(r'\[\d+\]="([^"]+)"',b.split('stats={')[-1]) if 'stats={' in b else []
        tx=re.findall(r'text="((?:[^"\\]|\\.)*)"',b)
        for i in ids[:1]:
            if len(set(tx))==1 and 'metre' not in tx[0]: out.setdefault(i,tx[0])  # several texts depend on the value: skip
    return out
GEN=descs(SD+'skill_stat_descriptions.lua')
def rules(blk,stats):
    '''Readable rule lines from a skill's own stat descriptions'''
    r=[]
    for sc in dict.fromkeys(re.findall(r'statDescriptionScope = "([^"]+)"',blk)):
        d={**GEN,**descs(SD+'Specific_Skill_Stat_Descriptions/'+sc+'.lua')}
        val=dict(x.split('=') for x in stats)
        flags=[f for grp in re.findall(r'\n\t\t\tstats = \{(.*?)\n\t\t\t\}',blk,re.S) for f in re.findall(r'"([^"]+)"',grp)]
        for k in list(val)+flags:
            if k in d:
                t=re.sub(r'\{0(?::\+d)?\}',val.get(k,'#'),d[k]); t=re.sub(r'\{\d[^}]*\}','#',t).replace('\\n','. ')
                if t and t not in r: r.append(t)
    return r
t=json.load(open(root+'/src/TreeData/1_0/tree.json',encoding='utf8'))
for i,n in t['nodes'].items():
    s=list(n.get('stats',[])); opts=n.get('options') or []
    if isinstance(opts,dict): opts=list(opts.values())
    asc=n.get('ascendancyName')
    if s and (n.get('isNotable') or n.get('isKeystone') or asc): E.append(dict(kind='asc:'+asc if asc else ('keystone' if n.get('isKeystone') else 'notable'),name=n.get('name'),text=s,node=int(i)))
    for o in opts:
        if asc and isinstance(o,dict) and o.get('stats'): E.append(dict(kind='asc:'+asc if asc else 'option',name=o.get('name'),text=list(o['stats']),node=int(i),option=True))
# Preserve the original snapshot's reverse filename order, including duplicate UID suffixes.
for f in sorted(glob.glob(glob.escape(root)+'/src/Data/Skills/*.lua'), reverse=True):
    b=os.path.basename(f)
    if b in('spectre.lua','minion.lua','SkillAssets.lua'): continue
    for blk in re.split(r'\nskills\["',open(f,encoding='utf8').read())[1:]:
        g=lambda k:(re.search(r'\n\t'+k+r' = "((?:[^"\\]|\\.)*)"',blk) or [None,''])[1]
        tt=lambda k:re.findall(r'SkillType\.(\w+)\]',(re.search(k+r' = \{(.*?)\}',blk,re.S) or [None,''])[1])
        types=tt('skillTypes')
        w=re.findall(r'\["([^"]+)"\] = true',(re.search(r'weaponTypes = \{(.*?)\n\t\}',blk,re.S) or [None,''])[1])
        stats=[a+'='+v for a,v in dict(re.findall(r'\{ "([a-z0-9_+%\-]+)", (-?[\d.]+) \}',blk)).items()]
        rt=lambda k:re.findall(r'SkillType\.(\w+)',(re.search(k+r' = \{(.*?)\}',blk,re.S) or [None,''])[1])
        E.append(dict(requires=rt('requireSkillTypes'),excludes=rt('excludeSkillTypes'),kind=('support:' if blk.find('support = true')>0 else 'skill:')+b[:-4],id=blk.split('"')[0],name=g('name'),text=[g('description')],types=types,weapons=w,stats=stats,text0=rules(blk,stats)))
        if E[-1]['kind'].startswith('support:') and (added := rt('addSkillTypes')):
            E[-1]['adds_types'] = added
        if minion_types := tt('minionSkillTypes'):
            E[-1]['minion_types'] = minion_types
        if '\n\tignoreMinionTypes = true' in blk:
            E[-1]['ignores_minion_types'] = True
for f in sorted(glob.glob(glob.escape(root)+'/src/Data/Uniques/*.lua'), reverse=True):
    for blk in re.findall(r'\[\[\n(.*?)\]\]',open(f,encoding='utf8').read(),re.S):
        L=blk.strip().split('\n'); vs=[l for l in L if l.startswith('Version:')]; cur=str(len(vs)); va=[l for l in L if l.startswith('Variant:')]; vcur=str(len(va)) if va and va[-1]=='Variant: Current' else None; keep=[]
        for l in L[1:]:
            m=re.search(r'\{version:([\d,]+)\}',l)
            if m and cur not in m[1].split(','): continue
            m=re.search(r'\{variant:([\d,]+)\}',l)
            if m and vcur and vcur not in m[1].split(','): continue
            if re.match(r'(Version|Variant|League|Implicits|Source|Selected|Has Alt|Requires|LevelReq)',l): continue
            keep.append(re.sub(r'\{[^}]*\}','',l))
        E.append(dict(kind='unique:'+os.path.basename(f)[:-4],name=L[0],text=keep))
seen={}
translated = translate(root)
for e in E:
    e['text']+=e.pop('text0',[])
    e['text']=[x.replace('\\n',' ').strip() for x in e['text'] if x and x.strip()]
    k=e['kind']+'/'+(e['name'] or e.get('id') or '?'); seen[k]=seen.get(k,0)+1
    e['uid']=k if seen[k]==1 else f'{k}#{seen[k]}'
    if "id" in e:
        add_lines(e, translated[e["id"]])
json.dump(E,open(out,'w',encoding='utf8',newline='\n'),ensure_ascii=False,indent=0); print(len(E))
from collections import Counter; print(Counter(e['kind'].split(':')[0] for e in E))
