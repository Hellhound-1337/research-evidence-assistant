"""A05: offline, policy-pinned evidence briefs from structured source notes."""
import argparse, hashlib, html, json, re, sys
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote, urlsplit

SAFE_FILE=re.compile(r'[a-z0-9][a-z0-9_-]*\.txt')
KEY=re.compile(r'[a-z0-9]+(?:[_.-][a-z0-9]+)*')
DOI=re.compile(r'10\.[0-9]{4,9}/[a-z0-9._;()/:-]+',re.ASCII)
VALUE=re.compile(r'(-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?) ([a-z]+)')
METRIC=re.compile(r'FACT ([a-z0-9_.-]+) \| ([a-z0-9_.-]+) \| ([^|]+)')
UNITS={'vehicles':('vehicles',1),'minutes':('minutes',1),'hours':('minutes',60),'percent':('percent',1)}
MAX=65536

def digest(b):
    return hashlib.sha256(b).hexdigest()

def normalize_id(text):
    """Recognize a narrow DOI alias subset and explicit fictional fixture IDs; no resolution."""
    text=text.strip()
    if text.lower().startswith('https://'):
        u=urlsplit(text)
        if u.netloc.lower()!='doi.org' or u.query or u.fragment:
            raise ValueError('unrecognized identifier locator')
        text=unquote(u.path[1:])
    elif text.lower().startswith('doi:'):
        text=text[4:].strip()
    text=text.lower()
    if DOI.fullmatch(text) or (text.startswith('fixture:') and KEY.fullmatch(text[8:])):
        return text
    raise ValueError('unsupported identifier')

def quantity(raw):
    m=VALUE.fullmatch(raw)
    if not m or len(m[1])>24 or m[2] not in UNITS:
        raise ValueError('invalid evidence value')
    unit,mult=UNITS[m[2]]
    return (format((Decimal(m[1])*mult).normalize(),'f'),unit)

def source_set(directory, policy):
    claims={}; sources=[]; notices=[]; seen=set()
    if not isinstance(policy,list) or not 1<=len(policy)<=100:
        raise ValueError('expected 1–100 approved source records')
    approved={}
    for p in policy:
        name=p['file']; ident=normalize_id(p['id'])
        if not SAFE_FILE.fullmatch(name) or name in approved or ident in seen:
            raise ValueError('duplicate or invalid approved source')
        pin=p['sha256']; publisher=p['publisher']
        if not re.fullmatch(r'[a-f0-9]{64}',pin) or not KEY.fullmatch(publisher):
            raise ValueError('invalid policy pin or publisher')
        approved[name]=(ident,pin,publisher)
        seen.add(ident)
    for name in sorted(approved):
        ident,pin,publisher=approved[name]
        path=directory/name
        if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX:
            notices.append({'file':name,'reason':'missing, linked, or oversized approved source'})
            continue
        raw=path.read_bytes()
        if digest(raw)!=pin:
            notices.append({'file':name,'reason':'approved source digest mismatch; no facts used'})
            continue
        lines=raw.decode('utf-8').splitlines()
        if not lines or not lines[0].startswith('SOURCE ') or normalize_id(lines[0][7:])!=ident:
            notices.append({'file':name,'reason':'source header does not match approved identifier'})
            continue
        src={'file':name,'id':ident,'sha256':pin,'publisher':publisher}
        sources.append(src)
        for n,line in enumerate(lines[1:],2):
            if not line.startswith('FACT '):
                continue
            match=METRIC.fullmatch(line)
            if not match or not KEY.fullmatch(match[1]) or not KEY.fullmatch(match[2]):
                notices.append({'file':name,'reason':f'invalid fact at line {n}'})
                continue
            try:
                value,unit=quantity(match[3])
            except ValueError:
                notices.append({'file':name,'reason':f'invalid fact value at line {n}'})
                continue
            claims.setdefault((match[1],match[2]),[]).append(dict(src,line=n,quote=line,value=value,unit=unit))
    listed={p.name for p in directory.iterdir()}
    # macOS on exFAT writes AppleDouble companion entries. They are not source
    # documents and never read, even for an unapproved file. An orphaned entry
    # remains a visible unapproved filename, with no body access.
    names=sorted(name for name in listed if name not in approved and not
                 (name.startswith('._') and name[2:] in listed))
    for name in names:
        notices.append({'file':name,'reason':'not approved; content was not read'})
    return claims,sources,notices

def brief(directory, policy, questions):
    all_claims,sources,notices=source_set(directory,policy)
    results=[]; seen=set()
    if not isinstance(questions,list) or not 1<=len(questions)<=100:
        raise ValueError('expected 1–100 structured questions')
    for q in questions:
        query_id=q['id']; target=(q['metric'],q['scope'])
        if not KEY.fullmatch(query_id) or query_id in seen or not all(KEY.fullmatch(x) for x in target):
            raise ValueError('invalid or duplicate question ID, metric, or scope')
        seen.add(query_id)
        evidence=all_claims.get(target,[])
        vals={(e['value'],e['unit']) for e in evidence}
        groups={e['publisher'] for e in evidence}
        if not vals:
            state='abstained'; note='No eligible evidence matched this metric and scope.'
        elif len(vals)>1:
            state='conflict'; note='Eligible evidence disagrees; no value selected.'
        elif len(groups)<2:
            state='single_source'; note='One approved publisher; not independently corroborated.'
        else:
            state='corroborated'; note='At least two approved publisher groups report the same value.'
        value=list(next(iter(vals))) if len(vals)==1 else None
        results.append(dict(id=query_id,metric=target[0],scope=target[1],state=state,note=note,value=value,publisher_count=len(groups),evidence=evidence))
    return {'scope':'Offline structured-source evidence only; coverage does not imply truth.',
            'approved_count':len(policy),'accepted_count':len(sources),'sources':sources,
            'questions':results,'notices':notices}

def render(report):
    def esc(x):return html.escape(str(x),quote=True)
    def row(q):
        values=' '.join(q['value'] or []) or 'Not selected'
        cites=''.join('<li><a href="sources/%s">%s, line %d</a>: <q>%s</q>'
                      '<br><small>SHA-256 %s</small></li>'%(esc(c['file']),esc(c['file']),c['line'],
                      esc(c['quote']),esc(c['sha256'])) for c in q['evidence'])
        return '<section><h2>%s</h2><p><strong>%s</strong> · %s</p><p>%s</p>%s</section>'%(
            esc(q['id']),esc(q['state'].replace('_',' ')),esc(values),esc(q['note']),
            '<ul>'+cites+'</ul>' if cites else '')
    ns=''.join('<li>'+esc(n['file'])+': '+esc(n['reason'])+'</li>' for n in report['notices'])
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1"><title>A05 Evidence Brief</title>'
            '<style>body{font:16px/1.6 system-ui;color:#172033;max-width:62rem;margin:2rem auto;padding:0 1rem}'
            'a{color:#1d4ed8}a:focus-visible{outline:3px solid #1d4ed8}small{overflow-wrap:anywhere}'
            'section{border-top:1px solid #64748b;padding:.5rem 0}</style></head><body><main>'
            '<h1>A05 · Evidence Brief</h1><p>'+esc(report['scope'])+'</p><p>Approved sources accepted: '
            +str(report['accepted_count'])+' / '+str(report['approved_count'])+'</p>'
            +''.join(map(row,report['questions']))+'<h2>Source exclusions</h2><ul>'+ns+'</ul></main></body></html>')

def load_json(path):
    if path.stat().st_size>MAX:
        raise ValueError('oversized JSON input')
    return json.loads(path.read_text(encoding='utf-8'))

def main():
    if sys.argv[1:2] == ['workspace']:
        from workspace_web import main as workspace_main
        return workspace_main(sys.argv[2:])
    if sys.argv[1:2] == ['official-catalog']:
        from register_catalog import main as official_main
        return official_main(sys.argv[2:])
    if sys.argv[1:2] == ['catalog']:
        from research_catalog import main as catalog_main
        return catalog_main(sys.argv[2:])
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('bundle',type=Path,help='folder containing policy.json, questions.json and sources/; or use catalog --help for Crossref discovery')
    p.add_argument('--format',choices=('json','html'),default='json')
    a=p.parse_args()
    try:
        r=brief(a.bundle/'sources',load_json(a.bundle/'policy.json'),load_json(a.bundle/'questions.json'))
    except (OSError,ValueError,TypeError,KeyError) as err:
        p.exit(2,f'Input error: {err}\n')
    print(render(r) if a.format=='html' else json.dumps(r,indent=2,ensure_ascii=False,allow_nan=False))
if __name__=='__main__':
    main()
