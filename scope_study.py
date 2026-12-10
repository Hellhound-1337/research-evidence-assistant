"""Offline scope-stable evidence annotation audit; no semantic entailment or acquisition."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

SCHEMA='a05-scoped-study-1'
STUDY=Path(__file__).resolve().parent/'official/noaa-tide-study.json'
PINNED_SHA256='f7e7e90a1a2e2fe5d3b69c17be4c9132a2f24c7bba6363ff87bda6704e68b2a5'
EPA_STUDY=Path(__file__).resolve().parent/'official/epa-pm-history-study.json'
EPA_SHA='4c6bbea2e6599c425ed46c77b84856d82f37e32f63f5767e721716b31718c74a'
EPA_ORIGIN='bundled-epa-govinfo-pinned-excerpts'
EPA_DEFAULT={'packet':'','source':'all','metric':'annual_pm25','scope':'annual_final_2024','output':'html'}
PROVIDED_ORIGIN='operator-supplied-unverified-origin'
BUNDLED_ORIGIN='bundled-noaa-nos-pinned-capture'
LIMIT=48_000
FIELDS={'packet','source','metric','scope','output'}
TOKEN=re.compile(r'[a-z][a-z0-9_-]{0,47}',re.ASCII)
HEX=re.compile(r'[a-f0-9]{64}',re.ASCII)
NUM=re.compile(r'-?[0-9]{1,9}(\.[0-9]{1,6})?',re.ASCII)
UTC=re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ',re.ASCII)
DEFAULT={'packet':'','source':'all','metric':'high_tide_count','scope':'coastal_general','output':'html'}


def check(ok,message):
    if not ok:raise ValueError(message)


def exact(obj,fields):
    return isinstance(obj,dict) and set(obj)==set(fields.split())


def token(x):
    return isinstance(x,str) and TOKEN.fullmatch(x) is not None


def text(x,limit):
    return isinstance(x,str) and 1<=len(x)<=limit and x.isprintable()


def packet(raw):
    check(0<len(raw)<=LIMIT,'Study JSON is missing or exceeds 48,000 bytes.')
    def unique(pairs):
        out={}
        for k,v in pairs:
            check(k not in out,'Repeated JSON field.')
            out[k]=v
        return out
    data=json.loads(raw,object_pairs_hook=unique,parse_constant=lambda _:check(False,'Nonfinite JSON is not supported.'))
    check(exact(data,'schema title docs annotations') and data['schema']==SCHEMA and text(data['title'],140),
          'Invalid scope-study schema or title.')
    check(isinstance(data['docs'],list) and 1<=len(data['docs'])<=5,'Use 1–5 authorized text sources.')
    docs={}
    for doc in data['docs']:
        check(exact(doc,'id publisher title url captured_at original_sha256 text_sha256 text') and token(doc['id']) and
              doc['id']!='all' and doc['id'] not in docs and token(doc['publisher']) and text(doc['title'],200),'Invalid or repeated source.')
        url=urlsplit(doc['url']) if text(doc['url'],400) else None
        check(url and url.scheme=='https' and url.hostname and not url.username and not url.password and not url.query and not url.fragment,
              'Use a clean HTTPS source reference without credentials, query or fragment.')
        check(isinstance(doc['captured_at'],str) and UTC.fullmatch(doc['captured_at']),'Supply exact UTC capture timestamps.')
        datetime.fromisoformat(doc['captured_at'].replace('Z','+00:00'))
        check(doc['original_sha256'] is None or isinstance(doc['original_sha256'],str) and HEX.fullmatch(doc['original_sha256']),
              'Provide an original source receipt hash or null.')
        chars=doc['text']
        check(isinstance(chars,str) and 1<=len(chars)<=20_000 and all(ch.isprintable() or ch in '\n\r\t' for ch in chars)
              and sha256(chars.encode()).hexdigest()==doc['text_sha256'],'Source text identity or character limits failed.')
        docs[doc['id']]=doc
    check(isinstance(data['annotations'],list) and len(data['annotations'])<=60,'Use up to 60 reviewer annotations.')
    for row in data['annotations']:
        check(exact(row,'source metric scope unit value start end quote') and all(token(row[k]) for k in ('source','metric','scope','unit'))
              and row['source'] in docs and isinstance(row['value'],str) and NUM.fullmatch(row['value']),'Invalid typed reviewer annotation.')
        t=docs[row['source']]['text']; start,end=row['start'],row['end']
        check(type(start) is int and type(end) is int and 0<=start<end<=len(t) and isinstance(row['quote'],str)
              and 1<=len(row['quote'])<=520 and t[start:end]==row['quote'],'Annotation does not match exact source-span offsets.')
    return data


def evaluate(raw,fields,*,built_in=False,epa=False):
    study_sha=sha256(raw).hexdigest()
    if epa:check(study_sha==EPA_SHA,'Historical EPA study differs from the pinned local evidence.')
    if built_in:
        check(study_sha==PINNED_SHA256,'Bundled NOAA capture differs from its pinned receipt. Restore the checked-in source before using it.')
    origin=EPA_ORIGIN if epa else BUNDLED_ORIGIN if built_in else PROVIDED_ORIGIN
    data=packet(raw)
    docmap={d['id']:d for d in data['docs']}
    source,metric,scope=(fields[k].strip() for k in ('source','metric','scope'))
    check(token(metric) and token(scope),'Use lowercase metric and scope keys.')
    check(source=='all' or source in docmap,'Select a source ID listed in the study.')
    filtered={k:v for k,v in docmap.items() if source in ('all',k)}
    rows=[row for row in data['annotations'] if row['metric']==metric and row['source'] in filtered]
    values=defaultdict(list); outside=[]
    for row in rows:
        r=dict(row,coordinates='Unicode code points, zero-based end-exclusive',
               source_text_sha256=filtered[row['source']]['text_sha256'])
        if r['scope']!=scope:outside.append(r)
        else:values[(r['unit'],Decimal(r['value']))].append(r)
    publishers={filtered[k]['publisher'] for k in {r['source'] for v in values.values() for r in v}}
    if not values:state='abstain-no-exact-scope-annotation'
    elif len({k[0] for k in values})>1:state='abstain-incompatible-units'
    elif len(values)>1:state='abstain-same-scope-conflict'
    else:state='one-coded-value-not-independent-verification' if len(publishers)<2 else 'aligned-coded-values-independence-unverified'
    citations=[{'unit':unit,'value':format(val.normalize(),'f'),'anchors':anchors} for (unit,val),anchors in sorted(values.items())]
    return {'schema':SCHEMA+'-audit','study_title':data['title'],'study_sha256':study_sha, 'origin':origin,
            'integrity_note':'The local text and exact spans were checked. Publisher labels, capture timestamps, URLs, and any original response hash are recorded provenance, not live source authentication.',
            'selected_source':source,'metric':metric,'scope':scope,'status':state,'distinct_publisher_labels':len(publishers),
            'in_scope':citations,'out_of_scope':outside,'documents':[{k:v for k,v in d.items() if k!='text'} for d in filtered.values()],
            'limit':'Reviewer-coded scope and value; only exact quote location is verified. Different scope does not prove a contradiction; matching labels do not establish scientific truth or source independence.',
            'inference':'unavailable-not-executed'}
