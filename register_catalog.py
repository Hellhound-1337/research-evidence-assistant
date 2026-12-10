"""Attended read-only Federal Register metadata discovery; never formatted as evidence."""
import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
from urllib.parse import urlencode
import research_catalog as catalog

SCHEMA = "a05.catalog-federal-register.v1"
ENDPOINT = "https://www.federalregister.gov/api/v1/documents.json"
DOCS = "https://www.federalregister.gov/developers/documentation/api/v1"
RIGHTS = "https://www.govinfo.gov/about/policies"
ID = re.compile(r"[0-9]{4}-[A-Z0-9]{3,10}", re.ASCII)
FIELDS = ("document_number","title","type","publication_date","html_url","pdf_url","citation")
TYPES = {"Rule","Proposed Rule","Notice","Presidential Document"}
SAMPLE_SHA = "d92ad457bc815587f2364073c0a0d2eb287df2a5ef98c680c0d6695882e66119"
SAMPLE = Path(__file__).resolve().parent/"official"/"federal-register-pm-snapshot.json"


def query(term, start, stop, rows):
    q, _ = catalog.query_url(term,start,stop,rows)
    if not start or not stop or (date.fromisoformat(stop)-date.fromisoformat(start)).days>366:
        raise ValueError("Enter a bounded publication window of at most 366 days.")
    p=[("conditions[term]",q),("conditions[publication_date][gte]",start),
       ("conditions[publication_date][lte]",stop),("per_page",rows),*(("fields[]",x) for x in FIELDS)]
    return q, ENDPOINT+"?"+urlencode(p)


def parts(number, published):
    if not isinstance(number,str) or not ID.fullmatch(number) or not isinstance(published,str) or date.fromisoformat(published).isoformat()!=published:
        raise ValueError("Invalid publication anchor.")
    return f"https://www.govinfo.gov/content/pkg/FR-{published}/pdf/{number}.pdf"


def normalize(raw, term, start, stop, rows, timestamp):
    q, url = query(term,start,stop,rows)
    if len(raw)>catalog.MAX_BYTES:
        raise ValueError("Metadata response exceeds cap.")
    response=json.loads(raw)
    if not isinstance(response,dict):
        raise ValueError("Expected Federal Register metadata envelope.")
    total, results = response.get("count"),response.get("results")
    if total==0 and results is None:results=[]
    if type(total) is not int or not isinstance(results,list) or not len(results)<=min(rows,total):
        raise ValueError("Unexpected Federal Register result bounds.")
    records={}
    duplicates=0
    for x in results:
        number, kind, published=x["document_number"],x["type"],x["publication_date"]
        title=catalog.text_value(x["title"])
        official=parts(number,published)
        if not (kind in TYPES and start<=published<=stop and title and x.get("pdf_url")==official):
            raise ValueError("Unexpected result type, date or official publication link.")
        row=dict(id=number, title=title, type=kind, container=catalog.text_value(x.get("citation"),90) or "Federal Register",
                 published=published,citation_url=official)
        if number in records:
            if row!=records[number]:raise ValueError("Conflicting same-ID Federal Register metadata.")
            duplicates+=1
        records[number]=row
    p=dict(schema=SCHEMA, provider="Federal Register public REST API", scope="metadata-only", documentation=DOCS, rights=RIGHTS,
           notice="Catalog metadata only, not publisher full text or a claim. For historical document content use the corresponding official GovInfo publication.",
           query=dict(text=q,published_from=start,published_until=stop,limit=rows),query_url=url,
           retrieved_at_utc=timestamp,raw_sha256=catalog.sha(raw),raw_bytes=len(raw),provider_reported_total=total,
           duplicate_rows=duplicates,skipped_rows=0,records=list(records.values()))
    return dict(payload=p,payload_sha256=catalog.sha(catalog.canonical(p)))


def parse(raw):
    if len(raw)>catalog.MAX_BYTES:raise ValueError("Snapshot exceeds cap.")
    e=json.loads(raw)
    p=e.get("payload")
    if not isinstance(p,dict) or p.get("schema")!=SCHEMA or p.get("scope")!="metadata-only" or p.get("provider")!="Federal Register public REST API" or catalog.sha(catalog.canonical(p))!=e.get("payload_sha256"):
        raise ValueError("Metadata receipt scope or checksum is invalid.")
    q=p["query"]
    _, expected_url=query(q["text"],q["published_from"],q["published_until"],q["limit"])
    if p.get("query_url")!=expected_url or type(p["provider_reported_total"]) is not int or not isinstance(p.get("records"),list) or not len(p["records"])<=min(p["provider_reported_total"],q["limit"]):
        raise ValueError("Metadata receipt query bounds are invalid.")
    seen=set()
    for v in p["records"]:
        if not isinstance(v,dict) or v.get("type") not in TYPES or v.get("citation_url")!=parts(v.get("id"),v.get("published")) or not q["published_from"]<=v["published"]<=q["published_until"] or v["id"] in seen:
            raise ValueError("Unexpected official publication citation.")
        seen.add(v["id"])
    return e


def bundled_sample():
    raw=SAMPLE.read_bytes()
    if catalog.sha(raw)!=SAMPLE_SHA:raise ValueError("Saved official metadata receipt is unavailable or changed.")
    parse(raw)
    return raw.decode("utf-8")


def main(argv):
    p=argparse.ArgumentParser(prog="a05.py official-catalog",description=__doc__)
    commands=p.add_subparsers(dest="command",required=True)
    r=commands.add_parser("refresh");r.add_argument("term");r.add_argument("--from-date",required=True);r.add_argument("--to-date",required=True)
    r.add_argument("--limit",type=int,default=8);r.add_argument("--store",required=True,type=Path)
    d=commands.add_parser("compare");d.add_argument("older",type=Path);d.add_argument("newer",type=Path)
    a=p.parse_args(argv)
    try:
        if a.command=="refresh":
            q,url=query(a.term,a.from_date,a.to_date,a.limit)
            raw=catalog.fetch(url);now=datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            print(catalog.save(normalize(raw,q,a.from_date,a.to_date,a.limit,now),a.store))
        else:
            def opened(path):
                with path.open("rb") as f:return parse(f.read(catalog.MAX_BYTES+1))
            print(json.dumps(catalog.compare(opened(a.older),opened(a.newer)),indent=2))
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as err:
        p.exit(2,f"Federal Register catalog: {err}\n")
