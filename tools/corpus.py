"""Parse PoB-PoE2 data as text (never executes it) into entities.json"""
import re,json,sys,glob,os
root,out=sys.argv[1:3]; E=[]
t=json.load(open(root+'/src/TreeData/1_0/tree.json'))
for i,n in t['nodes'].items():
    s=list(n.get('stats',[])); opts=n.get('options') or []
    if isinstance(opts,dict): opts=list(opts.values())
    asc=n.get('ascendancyName')
    if s and (n.get('isNotable') or n.get('isKeystone') or asc): E.append(dict(kind='asc:'+asc if asc else ('keystone' if n.get('isKeystone') else 'notable'),name=n.get('name'),text=s))
    for o in opts:
        if asc and isinstance(o,dict) and o.get('stats'): E.append(dict(kind='asc:'+asc if asc else 'option',name=o.get('name'),text=o['stats']))
for f in glob.glob(root+'/src/Data/Skills/*.lua'):
    b=os.path.basename(f)
    if b in('spectre.lua','minion.lua','SkillAssets.lua'): continue
    for blk in re.split(r'\nskills\["',open(f,encoding='utf8').read())[1:]:
        g=lambda k:(re.search(r'\n\t'+k+r' = "((?:[^"\\]|\\.)*)"',blk) or [None,''])[1]
        types=re.findall(r'SkillType\.(\w+)\]',(re.search(r'skillTypes = \{(.*?)\n',blk) or [None,''])[1])
        w=re.findall(r'\["([^"]+)"\] = true',(re.search(r'weaponTypes = \{(.*?)\n\t\}',blk,re.S) or [None,''])[1])
        stats=[a+'='+v for a,v in dict(re.findall(r'\{ "([a-z0-9_+%\-]+)", (-?[\d.]+) \}',blk)).items()]
        rt=lambda k:re.findall(r'SkillType\.(\w+)',(re.search(k+r' = \{(.*?)\}',blk) or [None,''])[1])
        E.append(dict(requires=rt('requireSkillTypes'),excludes=rt('excludeSkillTypes'),kind=('support:' if blk.find('support = true')>0 else 'skill:')+b[:-4],id=blk.split('"')[0],name=g('name'),text=[g('description')],types=types,weapons=w,stats=stats))
for f in glob.glob(root+'/src/Data/Uniques/*.lua'):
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
for e in E:
    e['text']=[x.replace('\\n',' ').strip() for x in e['text'] if x and x.strip()]
    k=e['kind']+'/'+(e['name'] or e.get('id') or '?'); seen[k]=seen.get(k,0)+1
    e['uid']=k if seen[k]==1 else f'{k}#{seen[k]}'
json.dump(E,open(out,'w'),ensure_ascii=False,indent=0); print(len(E))
from collections import Counter; print(Counter(e['kind'].split(':')[0] for e in E))
