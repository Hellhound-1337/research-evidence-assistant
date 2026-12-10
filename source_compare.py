"""Opt-in read-only comparison of two reviewed USGS source snapshots."""
import argparse
from html import escape
import json
from pathlib import Path
import sqlite3
import sys
from source_register import export, get_source

PINS={
    "usgs.intensity.faq.r1": "46148e9cc55358edb0188ddddc040391e56a02ee9fa4f2795ebccdde36de3122",
    "usgs.earthquake-hazards.magnitude.r1": "a7f16055b25e18f003cb21bb4980f4ab37aa2f0a995d56db684df0b36d5ffa82",
}
ITEM="earthquake-intensity"
SCOPE="location-specific shaking intensity"

def compare(con):
    report=export(con,ITEM)
    live=report["current"]
    bounds="Two distinct USGS documents, one publisher. Not independent corroboration or automatic entailment."
    if live["scope"] != SCOPE:
        return {"status":"abstained","reason":"Current operator scope requires review.","bounds":bounds,
                "claims":[],"superseded":[e["fingerprint"] for e in report["superseded"]]}
    docs=[get_source(con,n) for n in PINS]
    if any(d["snapshot_sha256"]!=PINS[d["id"]] for d in docs):
        raise ValueError("Reviewed snapshot pin mismatch")
    if live["citation"]!=docs[0]:
        raise ValueError("Current citation does not match the reviewed intensity snapshot")
    return {"status":"reviewed_complementary_definitions","bounds":bounds,
            "current_revision":live["fingerprint"],"superseded":[e["fingerprint"] for e in report["superseded"]],
            "claims":[{"status":"supported_in_scope","text":"Shaking intensity and damage can vary by location.","refs":[docs[0]["id"]]},
                      {"status":"supported_in_scope","text":"Magnitude describes the size of the earthquake.","refs":[docs[1]["id"]]},
                      {"status":"not_entailed","text":"A magnitude alone specifies shaking at a given address.","refs":[]}],
            "citations":docs}

def render(r):
    q=lambda s:escape(s,quote=True)
    li="".join(f"<li><strong>{q(c['status'])}</strong>: {q(c['text'])} ({q(', '.join(c['refs']) or 'No supporting citation')})</li>" for c in r["claims"])
    docs="".join(f"<li>{q(x['id'])} · <a href='{q(x['url'])}'>{q(x['title'])}</a> · {q(x['location'])}"
        f"<blockquote>{q(x['quote'])}</blockquote><p>{q(x['publisher'])} · retrieved {q(x['retrieved_utc'])} UTC · "
        f"<a href='{q(x['rights_url'])}'>{q(x['rights'])}</a> · <code>{q(x['snapshot_sha256'])}</code></p></li>" for x in r.get("citations",[]))
    revisions="".join(f"<li><code>{q(x)}</code></li>" for x in r["superseded"])
    return ("<!doctype html><html lang='en'><meta charset='utf-8'><title>A05 source comparison</title>"
        f"<h1>A05 source comparison</h1><p>{q(r['status'])}: {q(r.get('reason',r['bounds']))}</p>"
        f"<h2>Claims</h2><ul>{li}</ul><h2>Citations</h2><ul>{docs}</ul>"
        f"<h2>Superseded operator revisions</h2><ul>{revisions}</ul></html>")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--format",choices=("json","html"),default="json")
    a=p.parse_args()
    try:
        if a.db.is_symlink() or not a.db.is_file():
            raise ValueError("Use an existing local register")
        with sqlite3.connect(a.db.resolve().as_uri()+"?mode=ro",uri=True) as con:
            r=compare(con)
        print(render(r) if a.format=="html" else json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False))
    except (OSError,ValueError,sqlite3.Error,TypeError,KeyError) as e:
        print(f"A05 compare: {e}",file=sys.stderr);return 2
    return 0 if r["status"]!="abstained" else 3

if __name__=="__main__":raise SystemExit(main())
