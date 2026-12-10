"""Small pairwise ranker for discovery only; not a semantic evidence verifier."""
import math
import re

TOKEN=re.compile(r"[\w-]{2,}",re.UNICODE)

# Authored training cases only; the separate guard evaluation is not consulted here.
TRAINING=(
    ('evening station hours','station evening hours vary by day',
     ('hours hours hours evening station broken link disclaimer','station contact list')),
    ('bike locker availability','bike locker availability was checked every morning',
     ('bike bike locker availability click links access archive','bike shop newsletter')),
    ('housing permit queue','staff recorded the housing permit queue each week',
     ('housing housing permit queue navigation labels only','permit application notes')),
    ('community pool schedule','community pool schedule lists weekend times',
     ('pool schedule pool community schedule promotion coupons','community events feed')),
    ('garden irrigation plan','garden irrigation plan uses measured water demand',
     ('garden plan irrigation irrigation garden boilerplate','soil garden reference')),
    ('winter trail closure','winter trail closure occurs during maintenance weeks',
     ('winter winter trail closure trail footnotes appendix and footer','trail overview')),
)


def tokens(text):
    return TOKEN.findall(text.casefold())


def features(query,text):
    q=tokens(query); t=tokens(text)
    qs=set(q); ts=set(t); overlap=len(qs&ts)
    return (
        overlap/max(1,len(qs)),
        overlap/max(1,len(qs|ts)),
        float(bool(q) and ' '+' '.join(q)+' ' in ' '+' '.join(t)+' '),
        min(1,sum(w in qs for w in t)/max(1,len(qs)))-overlap/max(1,len(qs)),
    )


def lexical(query,text):
    q=set(tokens(query));t=tokens(text)
    return sum(t.count(k) for k in q)


def fit(cases=TRAINING):
    pairs=[]
    for q,positive,negatives in cases:
        pv=features(q,positive)
        for negative in negatives:
            pairs.append([a-b for a,b in zip(pv,features(q,negative))])
    weights=[0.0]*4
    for _ in range(300):
        g=[0.0]*4
        for x in pairs:
            p=1/(1+math.exp(max(-30,min(30,sum(w*f for w,f in zip(weights,x))))))
            for i,v in enumerate(x):g[i]+=p*v
        for i in range(4):
            weights[i]+=0.65*(g[i]/len(pairs)-0.03*weights[i])
    return tuple(round(w,8) for w in weights)


WEIGHTS=fit()


def rank(query,rows,method):
    def val(pair):
        i,text=pair
        if not (set(tokens(query))&set(tokens(text))):return None
        n=lexical(query,text) if method=='lexical' else sum(w*x for w,x in zip(WEIGHTS,features(query,text)))
        return n
    scored=[(i,val((i,t))) for i,t in enumerate(rows)]
    return [i for i,n in sorted(((i,n) for i,n in scored if n is not None), key=lambda p:(-p[1],p[0]))]
