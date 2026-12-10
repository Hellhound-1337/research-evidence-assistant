"""Acquire and explicitly admit unchanged citation evidence for three fixed publishers' pages."""
import argparse
from datetime import datetime,timezone
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sqlite3
import signal
import sys
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler,Request,build_opener

import source_synthesis as synthesis

ROOT=Path(__file__).resolve().parent
MAX_PAGE=786432
MAX_PACKET=16384
FILES={"usgs-intensity":"usgs-intensity-excerpt.json",
       "usgs-magnitude":"usgs-magnitude-excerpt.json","noaa-jetstream":"noaa-jetstream-measurement-r1.json"}
HEX=re.compile(r"[0-9a-f]{64}")
PREFIX={"noaa-magnitude":"Magnitude is the most common way to describe earthquake size."}


def sha(b):
    return sha256(b).hexdigest()


def canon(v):
    return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()


def compact(s):
    return " ".join(s.split())


def read_packet(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError("Use a regular, explicit local packet.")
    with path.open("rb") as f: b=f.read(MAX_PACKET+1)
    if not 0<len(b)<=MAX_PACKET:raise ValueError("Packet outside size limit.")
    def unique(rows):
        d=dict(rows)
        if len(d)!=len(rows):raise ValueError("Duplicate packet key.")
        return d
    return json.loads(b,object_pairs_hook=unique)


def expected(alias):
    path=ROOT/"official"/FILES[alias]
    item=read_packet(path)
    if alias=="noaa-jetstream":
        base=synthesis.noaa_snapshot()
        pin=base["snapshot_sha256"]
        snippets=base["snippets"]
    else:
        pin=synthesis.prior.PINS[item["id"]]
        if sha(canon(item))!=pin or sha(item["quote"].encode())!=item["quote_sha256"]:
            raise ValueError("Current published citation pin mismatch.")
        snippets=[{"id":"definition","locator":item["location"],"quote":item["quote"],"quote_sha256":item["quote_sha256"]}]
    return {"alias":alias,"source_id":item["id"],"url":item["url"],"publisher":item["publisher"],"title":item["title"],
            "rights_url":item["rights_url"],"current_snapshot_sha256":pin,"snippets":snippets}


class ExactPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip=None
        self.headings=[]
        self.blocks=[]
        self.active=[]
    def handle_starttag(self, tag, attrs):
        if self.skip:return
        if tag in ("script","style","template","noscript"):
            self.skip=tag
        elif tag in ("h1","p","li"):
            self.active.append((tag,[]))
    def handle_endtag(self,tag):
        if self.skip:
            if self.skip==tag:self.skip=None
            return
        if self.active and self.active[-1][0]==tag:
            _,chunks=self.active.pop()
            (self.headings if tag=="h1" else self.blocks).append(compact("".join(chunks)))
    def handle_data(self,data):
        if not self.skip:
            for _,chunks in self.active:chunks.append(data)


def check_page(raw,spec):
    page=ExactPage()
    page.feed(raw.decode("utf-8"))
    if spec["title"] not in page.headings:
        raise ValueError("Expected official page heading not found; extraction unverified.")
    for s in spec["snippets"]:
        prefix=PREFIX.get(s["id"],"")
        if not any(s["quote"] in b and (not prefix or b.startswith(prefix)) for b in page.blocks):
            raise ValueError("A reviewed excerpt has drifted or was not extracted; new review is required.")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def utcstamp():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def acquire(spec):
    # Ordinary POSIX CLI; cap the full request, not only each socket read.
    def deadline(signum,frame):
        raise TimeoutError("Fixed HTTPS acquisition exceeded its deadline.")
    prev=signal.signal(signal.SIGALRM,deadline)
    signal.setitimer(signal.ITIMER_REAL,12)
    try:
        return fetch_exact(spec)
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,prev)


def fetch_exact(spec):
    req=Request(spec["url"],method="GET",headers={"Accept":"text/html","Accept-Encoding":"identity",
                "User-Agent":"A05-fixed-source-provenance/0.1"})
    with build_opener(NoRedirect).open(req,timeout=7) as r:
        if r.status!=200 or r.geturl()!=spec["url"] or r.headers.get_content_type()!="text/html":
            raise ValueError("Official endpoint did not return the exact HTML resource.")
        if r.headers.get_content_charset() not in (None,"utf-8") or r.headers.get("Content-Encoding") not in (None,"identity"):
            raise ValueError("Unsupported official response encoding.")
        raw=r.read(MAX_PAGE+1)
    if not 0<len(raw)<=MAX_PAGE:
        raise ValueError("Official response exceeded the byte ceiling.")
    check_page(raw,spec)
    return candidate(spec,"fixed_https",utcstamp(),sha(raw),len(raw),None),raw


def candidate(spec,mode,stamp,origin_sha,n,connector):
    return {"schema":"a05-acquisition-candidate-v1","source":spec,"observed_at":stamp,
            "mode":mode,"evidence_sha256":origin_sha,"evidence_bytes":n,"connector_reference":connector,
            "status":"candidate_only"}


def import_observed(path,spec):
    obj=read_packet(path)
    required={"url","title","publisher","retrieved_utc","connector_reference","snippets"}
    if set(obj)!=required or any(obj[k]!=spec[k] for k in ("url","title","publisher","snippets")):
        raise ValueError("Packet does not match the selected expected title, publisher, URL and exact citations.")
    ref=obj["connector_reference"]
    if not isinstance(ref,str) or not re.fullmatch(r"web:[A-Za-z0-9:_-]{2,80}",ref):
        raise ValueError("Use a bounded human/connector evidence reference.")
    stamp=obj["retrieved_utc"]
    validate_stamp(stamp)
    b=canon(obj)
    return candidate(spec,"operator_connector_import",stamp,sha(b),len(b),ref)


def validate_stamp(stamp):
    if type(stamp) is not str or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00",stamp):
        raise ValueError("Use an explicit UTC observation time.")
    if datetime.fromisoformat(stamp)>datetime.now(timezone.utc):
        raise ValueError("Observation time cannot be in the future.")


def verify(cand):
    keys={"schema","source","observed_at","mode","evidence_sha256","evidence_bytes","connector_reference","status"}
    if set(cand)!=keys or cand["schema"]!="a05-acquisition-candidate-v1" or cand["status"]!="candidate_only":
        raise ValueError("Unexpected candidate schema.")
    spec=expected(cand["source"]["alias"])
    if cand["source"]!=spec:raise ValueError("Citation candidate no longer matches current reviewed source.")
    validate_stamp(cand["observed_at"])
    if type(cand["evidence_bytes"]) is not int or not 0<cand["evidence_bytes"]<=MAX_PAGE or not HEX.fullmatch(cand["evidence_sha256"]):
        raise ValueError("Invalid archive evidence receipt.")
    ref=cand["connector_reference"]
    if cand["mode"]=="operator_connector_import":
        packet={"url":spec["url"],"title":spec["title"],"publisher":spec["publisher"],
                "retrieved_utc":cand["observed_at"],"connector_reference":ref,"snippets":spec["snippets"]}
        b=canon(packet)
        if not isinstance(ref,str) or not re.fullmatch(r"web:[A-Za-z0-9:_-]{2,80}",ref) or len(b)!=cand["evidence_bytes"] or sha(b)!=cand["evidence_sha256"]:
            raise ValueError("Connector evidence receipt does not reconcile.")
    elif cand["mode"]!="fixed_https" or ref is not None:
        raise ValueError("Unknown evidence mode.")
    return spec


def validate_raw(cand,spec,path):
    if cand["mode"]!="fixed_https":
        raise ValueError("Raw HTML proof only applies to a recorded direct-mode candidate.")
    if not path.is_file() or path.is_symlink():
        raise ValueError("Use a regular supplied raw evidence file.")
    with path.open("rb") as f: raw=f.read(MAX_PAGE+1)
    if len(raw)!=cand["evidence_bytes"] or sha(raw)!=cand["evidence_sha256"]:
        raise ValueError("Raw evidence length or digest does not match the candidate.")
    check_page(raw,spec)


def admit(cand,digest,raw_path=None):
    spec=verify(cand)
    if digest!=sha(canon(cand)):
        raise ValueError("Candidate digest differs; review the exact evidence before admission.")
    if raw_path is not None:
        validate_raw(cand,spec,raw_path)
    decision=("approved_as_additional_observation" if cand["mode"]=="operator_connector_import" else
              "approved_as_raw_reconciled_observation" if raw_path is not None else
              "approved_as_unverified_recorded_observation")
    return {"schema":"a05-admitted-observation-v1","candidate":cand,"operator_confirmed_sha256":digest,
            "decision":decision,"current_pin_unchanged":spec["current_snapshot_sha256"]}


def selected_raw(specs):
    result={}
    for item in specs:
        alias,sep,path=item.partition("=")
        if not sep or not path or alias not in FILES or alias in result:
            raise ValueError("Choose distinct raw proofs as SOURCE=PATH for the listed sources.")
        result[alias]=Path(path)
    return result


def report(db, aliases, questions, receipts, raw_paths):
    if not db.is_file() or db.is_symlink():raise ValueError("Use an existing regular local source register.")
    with sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True) as con:
        r=synthesis.synthesize(con,[synthesis.ALIASES[x] for x in aliases],questions)
    evidence={}
    for path in receipts:
        entry=read_packet(path)
        cand=entry["candidate"]
        spec=verify(cand)
        alias=spec["alias"]
        raw_path=raw_paths.get(alias)
        checked=admit(cand,entry["operator_confirmed_sha256"],raw_path)
        # Historical direct receipts predate raw sidecars. Their stored decision is
        # never used to attest proof; the report recomputes its label each time.
        decisions={"approved_as_additional_observation"}
        if cand["mode"]=="fixed_https":
            decisions|={"approved_as_raw_reconciled_observation","approved_as_unverified_recorded_observation"}
        if (alias not in aliases or alias in evidence or entry["decision"] not in decisions or
            {**entry,"decision":checked["decision"]}!=checked):
            raise ValueError("Choose one valid admitted observation per selected source.")
        if cand["mode"]=="operator_connector_import":
            mode="operator_connector_import"
            proof="reconciled_connector_packet_not_direct_https"
        elif raw_path is None:
            mode="fixed_https_recorded_only"
            proof="unverified_raw_response_not_supplied"
        else:
            mode="fixed_https_raw_bytes_reconciled"
            proof="raw_digest_length_title_and_citations_rechecked_not_transport_authenticated"
        evidence[alias]={"observed_at":cand["observed_at"],"mode":mode,"proof_status":proof,
                         "connector_reference":cand["connector_reference"],"evidence_sha256":cand["evidence_sha256"],
                         "current_pin_unchanged":entry["current_pin_unchanged"]}
    if raw_paths.keys()-evidence.keys():
        raise ValueError("Each supplied raw proof needs a matching selected observation receipt.")
    return {**r,"additional_source_observations":evidence,
            "acquisition_limits":"Original pins and claims remain authoritative. Direct-mode observations without supplied exact raw evidence are unverified recorded mode only. Matched raw bytes or connector packets do not authenticate TLS, a publisher or an operator."}


def render_report(r):
    from html import escape
    e=lambda s:escape(str(s),quote=True)
    entries=r["additional_source_observations"]
    rows="".join(f'<li>{e(k)} · {e(x["mode"])} · {e(x["proof_status"])} · {e(x["observed_at"])} · evidence SHA-256 <code>{e(x["evidence_sha256"])}</code></li>' for k,x in entries.items())
    return synthesis.render(r).replace("</main>",f'<h2>Additional reviewed source observations</h2><p>{e(r["acquisition_limits"])}</p><ul>{rows}</ul></main>',1)


def write_new(path,obj):
    with path.open("xb") as f:f.write(canon(obj)+b"\n")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    for cmd in ("fetch","import"):
        sp=sub.add_parser(cmd)
        sp.add_argument("source",choices=tuple(FILES))
        sp.add_argument("--out",type=Path,required=True)
        if cmd=="import":sp.add_argument("--observed",type=Path,required=True)
        else:sp.add_argument("--raw-out",type=Path,required=True,help="New explicit local raw proof file.")
    ap=sub.add_parser("admit")
    ap.add_argument("--candidate",type=Path,required=True)
    ap.add_argument("--expect-sha256",required=True)
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--raw",type=Path,help="Revalidate exact direct-mode response bytes before acceptance.")
    rp=sub.add_parser("report")
    rp.add_argument("--db",type=Path,required=True)
    rp.add_argument("--source",choices=tuple(FILES),action="append")
    rp.add_argument("--claim",choices=tuple(synthesis.CLAIMS),action="append")
    rp.add_argument("--receipt",type=Path,action="append",default=[])
    rp.add_argument("--raw",metavar="SOURCE=PATH",action="append",default=[])
    rp.add_argument("--format",choices=("json","html"),default="json")
    a=p.parse_args()
    try:
        if a.cmd in ("fetch","import"):
            if a.out.exists() or a.out.is_symlink():raise ValueError("Use a new output file.")
            spec=expected(a.source)
            if a.cmd=="fetch":
                if a.raw_out.exists() or a.raw_out.is_symlink() or a.raw_out.resolve()==a.out.resolve():
                    raise ValueError("Use two distinct new output paths for candidate and raw proof.")
                value,raw=acquire(spec)
                with a.raw_out.open("xb") as f:f.write(raw)
            else:
                value=import_observed(a.observed,spec)
            write_new(a.out,value)
            print(sha(canon(value)))
        elif a.cmd=="admit":
            write_new(a.out,admit(read_packet(a.candidate),a.expect_sha256,a.raw))
        else:
            aliases=a.source or list(FILES); questions=a.claim or list(synthesis.CLAIMS)
            if len(set(aliases))!=len(aliases) or len(set(questions))!=len(questions) or len(a.receipt)>3:
                raise ValueError("Choose distinct sources and questions and at most three receipts.")
            result=report(a.db,aliases,questions,a.receipt,selected_raw(a.raw))
            print(render_report(result) if a.format=="html" else json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
            return 3 if result["status"]=="abstained" else 0
    except (URLError,TimeoutError):
        p.exit(2,"A05 fixed HTTPS acquisition unavailable or redirected; use a separately verified connector observation if authorized.\n")
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error) as exc:
        safe=str(exc) if type(exc) is ValueError else "Local evidence could not be admitted."
        p.exit(2,f"A05 review refused: {safe}\n")
    return 0


if __name__=="__main__":
    sys.exit(main())
