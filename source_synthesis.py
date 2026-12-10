"""Offline A05 synthesis of selected, byte-pinned public science definitions."""
import argparse
import hashlib
from html import escape
import json
from pathlib import Path
import sqlite3
import sys

import source_compare as prior
from source_register import export,get_source

ROOT=Path(__file__).resolve().parent
NOAA="noaa.jetstream.measuring-earthquakes.r1"
PIN="654643027cb5a4066a77d2d785b0f2433fbd46f3771dc31308ab51d39521f033"
ALIASES=dict(zip(("usgs-intensity","usgs-magnitude","noaa-jetstream"),(*prior.PINS,NOAA)))
PUBLISHER={k:("NOAA" if k==NOAA else "USGS") for k in ALIASES.values()}
# A manually reviewed claim-to-snippet mapping, not a text-entailment engine.
INTENSITY=next(iter(prior.PINS))
MAGNITUDE=next(k for k in prior.PINS if k!=INTENSITY)
CLAIMS={
 "intensity-varies":("Shaking intensity can vary by location for the same earthquake.",
                        {INTENSITY:("supports","definition"),NOAA:("supports","noaa-intensity")}),
 "event-magnitude":("Magnitude describes event size; it is not the shaking felt at a particular location.",
                        {MAGNITUDE:("supports","definition"),NOAA:("supports","noaa-magnitude")}),
 "uniform-intensity":("Shaking intensity is identical at every location for the same earthquake.",
                        {INTENSITY:("contradicts","definition"),NOAA:("contradicts","noaa-intensity")}),
 "site-shaking":("Magnitude alone specifies shaking at a particular address.",{}),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def noaa_snapshot():
    path=ROOT/"official/noaa-jetstream-measurement-r1.json"
    with path.open("rb") as f:
        raw=f.read(8193)
    if sha(raw)!=PIN:
        raise ValueError("NOAA reviewed snapshot pin mismatch")
    obj=json.loads(raw)
    if any(sha(x["quote"].encode())!=x["quote_sha256"] for x in obj["snippets"]):
        raise ValueError("NOAA quote pin mismatch")
    return {**obj,"snapshot_sha256":PIN}


def usgs_snapshot(con,source):
    item=get_source(con,source)
    if item["snapshot_sha256"]!=prior.PINS[source]:
        raise ValueError("USGS reviewed snapshot pin mismatch")
    doc={k:v for k,v in item.items() if k not in {"quote","quote_sha256","location"}}
    return {**doc,"publication_date":None,"snippets":[{"id":"definition","locator":item["location"],
                              "quote":item["quote"],"quote_sha256":item["quote_sha256"]}]}


def synthesize(con,chosen,questions):
    revision=export(con,prior.ITEM)
    current=revision["current"]
    superseded=[x["fingerprint"] for x in revision["superseded"]]
    if current["scope"]!=prior.SCOPE or current["citation"]["id"]!=INTENSITY or current["citation"]["snapshot_sha256"]!=prior.PINS[INTENSITY]:
        return {"status":"abstained","reason":"The local intensity scope or citation is outside the reviewed revision.",
                "claims":[],"sources":[],"superseded":superseded}
    sources=[noaa_snapshot() if x==NOAA else usgs_snapshot(con,x) for x in chosen]
    results=[]
    for question in questions:
        text, matrix=CLAIMS[question]
        refs=[{"source":k,"snippet":matrix[k][1],"position":matrix[k][0]} for k in chosen if k in matrix]
        stances={r["position"] for r in refs}
        publishers=sorted({PUBLISHER[r["source"]] for r in refs})
        if not refs: state="withheld_no_support"
        elif len(stances)>1: state="withheld_conflicting_sources"
        elif stances=={"contradicts"}:state="rejected_by_reviewed_definitions"
        elif len(publishers)>1:state="agreement_across_publishers"
        else:state="supported_by_one_publisher"
        relation=("source_disagreement" if len(stances)>1 else "same_position" if len(publishers)>1
                  else "cross_publisher_relationship_not_assessed")
        results.append({"claim_id":question,"claim":text,"state":state,"publisher_relationship":relation,
                        "evidence_publishers":publishers,"evidence":refs})
    return {"schema":"a05-reviewed-cross-publisher-v1","status":"reviewed",
            "scope":"Manually reviewed educational definitions only. Separate institutional publishers, not independent measurements or automatically inferred provenance. No application to a specific place, event, safety or hazard.",
            "current_revision":current["fingerprint"],"superseded":superseded,"sources":sources,"claims":results,
            "external_actions":0}


def render(r):
    e=lambda s:escape(str(s),quote=True)
    out=['''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>A05 reviewed synthesis</title>
<style>body{font:1rem/1.55 system-ui;color:#172033;max-width:56rem;margin:1rem auto;padding:0 1rem}code{overflow-wrap:anywhere}section{margin:1.2rem 0}</style>
</head><body><main><h1>A05 · Reviewed definition synthesis</h1>''',
         f'<p>{e(r.get("scope",r.get("reason")))}</p>']
    for row in r["claims"]:
        refs=" · ".join(f'<a href="#{e(x["source"])}">{e(x["source"])} / {e(x["snippet"])}</a> ({e(x["position"])})' for x in row["evidence"])
        out.append(f'<section><h2>{e(row["claim"])}</h2><p>{e(row["state"].replace("_"," "))} · {e(row["publisher_relationship"].replace("_"," "))}</p><p>{refs or "No adequate selected evidence."}</p></section>')
    for doc in r["sources"]:
        out.append(f'<section id="{e(doc["id"])}"><h2>{e(doc["title"])}</h2><p>{e(doc["publisher"])} · retrieved {e(doc["retrieved_utc"])} UTC. <a href="{e(doc["url"])}">Official source</a> · <a href="{e(doc["rights_url"])}">Rights and credit</a>. Publication date not asserted.</p>')
        for s in doc["snippets"]:
            out.append(f'<h3>{e(s["id"])}</h3><p>{e(s["locator"])}</p><blockquote>{e(s["quote"])}</blockquote><p>Quote SHA-256: <code>{e(s["quote_sha256"])}</code></p>')
        out.append(f'<p>Snapshot SHA-256: <code>{e(doc["snapshot_sha256"])}</code></p></section>')
    return "\n".join(out)+"\n</main></body></html>"


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True,help="Existing local USGS register")
    p.add_argument("--source",choices=tuple(ALIASES),action="append")
    p.add_argument("--claim",choices=tuple(CLAIMS),action="append")
    p.add_argument("--format",choices=("json","html"),default="json")
    a=p.parse_args()
    sources=a.source or list(ALIASES)
    questions=a.claim or list(CLAIMS)
    try:
        if len(set(sources))!=len(sources) or len(set(questions))!=len(questions):
            raise ValueError("Do not repeat source or claim selections.")
        if a.db.is_symlink() or not a.db.is_file():
            raise ValueError("Use an existing local regular register.")
        with sqlite3.connect(a.db.resolve().as_uri()+"?mode=ro",uri=True) as con:
            r=synthesize(con,[ALIASES[x] for x in sources],questions)
        print(render(r) if a.format=="html" else json.dumps(r,indent=2,ensure_ascii=False,allow_nan=False))
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error):
        p.exit(2,"A05 synthesis refused: check the local register, reviewed evidence pins, and distinct selections.\n")
    return 3 if r["status"]=="abstained" else 0


if __name__=="__main__":
    sys.exit(main())
