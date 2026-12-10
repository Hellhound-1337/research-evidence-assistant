"""A05 adjunct: local source-register import and correction-aware exact-quote evidence briefs."""
import argparse
from datetime import date
import hashlib
import html
import json
from pathlib import Path
import re
import sqlite3
import sys
from urllib.parse import urlsplit
from a05 import digest,KEY

MAX=65536
REQUIRED={"id","publisher","title","url","rights_url","rights","retrieved_utc","location","quote","quote_sha256"}
REASON={"initial-record","scope-correction","locator-correction","source-correction"}
HEX=re.compile(r"[a-f0-9]{64}")

def pack(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)

def read_input(path):
    if path.is_symlink() or not path.is_file(): raise ValueError("use an explicit local regular file")
    with path.open("rb") as f: data=f.read(MAX+1)
    if not data or len(data)>MAX: raise ValueError("invalid snapshot size")
    return json.loads(data)

def official_url(value,suffix="usgs.gov"):
    if type(value) is not str or len(value)>400: raise ValueError("invalid URL")
    u=urlsplit(value)
    if (u.scheme!="https" or u.netloc not in {suffix,"www."+suffix} or not u.path.startswith("/") or
            u.query or u.fragment or "\\" in u.path or any(ord(x)<32 for x in value)):
        raise ValueError("unsupported official source URL")

def validate(source):
    if type(source) is not dict or set(source)!=REQUIRED: raise ValueError("unexpected source record schema")
    if not all(type(v) is str and 1<=len(v)<=1000 and "\x00" not in v for v in source.values()):
        raise ValueError("invalid source values")
    if not KEY.fullmatch(source["id"]) or source["publisher"]!="U.S. Geological Survey":
        raise ValueError("this fixture adapter accepts only explicit USGS source records")
    for k in ("url","rights_url"): official_url(source[k])
    if source["rights"]!="USGS-authored text; U.S. public domain; credit USGS":
        raise ValueError("rights attestation required")
    interpreted=date.fromisoformat(source["retrieved_utc"])
    if interpreted.isoformat()!=source["retrieved_utc"] or interpreted>date.today():
        raise ValueError("invalid retrieval date")
    if len(source["quote"].split())>25 or not HEX.fullmatch(source["quote_sha256"]) or digest(source["quote"].encode())!=source["quote_sha256"]:
        raise ValueError("excerpt digest mismatch or excerpt too long")

def open_db(path):
    if path.is_symlink(): raise ValueError("linked register path")
    con=sqlite3.connect(path)
    con.executescript("""
      CREATE TABLE IF NOT EXISTS source_snapshot(id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, snapshot TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS correction(seq INTEGER PRIMARY KEY, item TEXT NOT NULL, previous TEXT, kind TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE, event TEXT NOT NULL);
      CREATE TRIGGER IF NOT EXISTS snapshot_no_update BEFORE UPDATE ON source_snapshot BEGIN SELECT RAISE(ABORT,'append only'); END;
      CREATE TRIGGER IF NOT EXISTS snapshot_no_delete BEFORE DELETE ON source_snapshot BEGIN SELECT RAISE(ABORT,'append only'); END;
      CREATE TRIGGER IF NOT EXISTS correction_no_update BEFORE UPDATE ON correction BEGIN SELECT RAISE(ABORT,'append only'); END;
      CREATE TRIGGER IF NOT EXISTS correction_no_delete BEFORE DELETE ON correction BEGIN SELECT RAISE(ABORT,'append only'); END;
    """)
    return con

def import_snapshot(con,source):
    validate(source)
    contents=pack(source); fingerprint=digest(contents.encode())
    with con:
        prior=con.execute("SELECT fingerprint, snapshot FROM source_snapshot WHERE id=?",(source["id"],)).fetchone()
        if prior:
            if prior!=(fingerprint,contents): raise ValueError("source ID is immutable; import a new revision ID")
            return {"status":"already_registered","id":source["id"],"fingerprint":fingerprint}
        con.execute("INSERT INTO source_snapshot VALUES (?,?,?)",(source["id"],fingerprint,contents))
    return {"status":"registered","id":source["id"],"fingerprint":fingerprint}

def get_source(con,source_id):
    row=con.execute("SELECT fingerprint,snapshot FROM source_snapshot WHERE id=?",(source_id,)).fetchone()
    if not row or digest(row[1].encode())!=row[0]: raise ValueError("missing or altered source snapshot")
    s=json.loads(row[1]);validate(s)
    if s["id"]!=source_id: raise ValueError("wrong stored source ID")
    return {**s,"snapshot_sha256":row[0]}

def audit_items(con,item):
    rows=con.execute("SELECT previous,kind,fingerprint,event FROM correction WHERE item=? ORDER BY seq",(item,)).fetchall()
    history=[]; prev=None
    for previous,kind,fingerprint,event in rows:
        e=json.loads(event)
        if (digest(event.encode())!=fingerprint or previous!=prev or e["previous"]!=prev or
            e["item"]!=item or e["reason"]!=kind or kind not in REASON or ((prev is None)!=(kind=="initial-record"))):
            raise ValueError("invalid correction chain")
        s=get_source(con,e["source_id"])
        if s["snapshot_sha256"]!=e["snapshot_sha256"] or s["quote_sha256"]!=e["quote_sha256"]:
            raise ValueError("citation no longer matches source")
        history.append({**e,"fingerprint":fingerprint,"citation":s})
        prev=fingerprint
    return history

def add_revision(con,record):
    required={"item","source_id","reason","supersedes","scope"}
    if (type(record) is not dict or set(record)!=required or
        not all(type(record[k]) is str and KEY.fullmatch(record[k]) and len(record[k])<=80 for k in ("item","source_id")) or
        type(record["scope"]) is not str or not 1<=len(record["scope"])<=120 or record["reason"] not in REASON):
        raise ValueError("invalid bounded revision record")
    # Scope is operator label only, never treated as extracted evidence or arbitrary prose.
    if not re.fullmatch(r"[a-z0-9][a-z0-9 ._-]{0,119}",record["scope"]): raise ValueError("invalid scope label")
    con.execute("BEGIN IMMEDIATE")
    try:
        rows=audit_items(con,record["item"])
        prior=rows[-1]["fingerprint"] if rows else None
        if record["supersedes"]!=prior or ((prior is None)!=(record["reason"]=="initial-record")):
            raise ValueError("expected exact latest predecessor and appropriate reason")
        s=get_source(con,record["source_id"])
        payload={"item":record["item"],"source_id":s["id"],"snapshot_sha256":s["snapshot_sha256"],
                 "quote_sha256":s["quote_sha256"],"previous":prior,"reason":record["reason"],"scope":record["scope"]}
        event=pack(payload);fingerprint=digest(event.encode())
        con.execute("INSERT INTO correction(item,previous,kind,fingerprint,event) VALUES(?,?,?,?,?)",
                    (record["item"],prior,record["reason"],fingerprint,event))
        con.commit()
    except:
        con.rollback();raise
    return {"status":"recorded","fingerprint":fingerprint}

def export(con,item):
    chain=audit_items(con,item)
    if not chain: raise ValueError("unknown evidence item")
    live=chain[-1]
    return {"status":"single_source_quote","note":"Operator-authored scope and revisions; not source changes or independent corroboration.",
            "current":live,"superseded":[{**e,"status":"superseded"} for e in chain[:-1]]}

def render(report):
    esc=html.escape
    entries=[]
    for key,item in [("Current",report["current"]),*(("Superseded",e) for e in report["superseded"])]:
        s=item["citation"]
        entries.append(f"<section><h2>{key}</h2><p>Scope: {esc(item['scope'])} · {esc(item['reason'])}</p><blockquote>{esc(s['quote'])}</blockquote>"
            f"<p>Source: <a href='{esc(s['url'],quote=True)}'>{esc(s['title'])}</a> · {esc(s['publisher'])} · {esc(s['location'])}. Retrieved {s['retrieved_utc']} UTC.</p>"
            f"<p><a href='{esc(s['rights_url'],quote=True)}'>Rights and credit</a> · {esc(s['rights'])}. Excerpt SHA-256: <code>{s['quote_sha256']}</code>.</p></section>")
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>A05 source audit</title>'
            '<h1>A05 · Single-source evidence brief</h1><p>'+esc(report["note"])+'</p>'+''.join(entries)+'</html>')

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db",type=Path,required=True)
    cmds=cli.add_subparsers(dest="cmd",required=True)
    for n in ("import","revise"):
        cmds.add_parser(n).add_argument("file",type=Path)
    e=cmds.add_parser("export");e.add_argument("item");e.add_argument("--format",choices=["html","json"],default="json")
    a=cli.parse_args(argv)
    try:
        data=None
        if a.cmd in {"import","revise"}:
            if a.file.resolve()==a.db.resolve(): raise ValueError("register cannot also be an input")
            data=read_input(a.file)
        conn=open_db(a.db)
        try:
            if a.cmd=="import": result=import_snapshot(conn,data)
            elif a.cmd=="revise": result=add_revision(conn,data)
            else: result=export(conn,a.item)
        finally: conn.close()
        print(render(result) if a.cmd=="export" and a.format=="html" else json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    except (OSError,ValueError,sqlite3.Error,TypeError,KeyError) as err:
        print(f"A05 register: {err}",file=sys.stderr);return 2
    return 0

if __name__=="__main__": raise SystemExit(main())

