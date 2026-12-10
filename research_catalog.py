"""Bounded, attended Crossref catalog discovery; never a full-text evidence adapter."""
import argparse
import contextlib
from datetime import date, datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import unicodedata
import os

ENDPOINT = 'https://api.crossref.org/v1/works'
DOCS = 'https://www.crossref.org/documentation/retrieve-metadata/rest-api/'
RIGHTS = 'https://www.crossref.org/documentation/retrieve-metadata/'
SCHEMA = 'a05.catalog-crossref.v1'
MAX_BYTES = 512 * 1024
LIMIT = 20
CAUTION = 'Bibliographic metadata only. A title or citation is not evidence for a claim, a full-text licence, or proof of source independence.'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def query_url(query, since, until, rows):
    if not isinstance(query, str) or any(not ch.isprintable() for ch in query):
        raise ValueError('Query must be single-line printable text.')
    q = ' '.join(query.split())
    if not 2 <= len(q) <= 180:
        raise ValueError('Enter 2–180 characters of public research terms.')
    if type(rows) is not int or not 1 <= rows <= LIMIT:
        raise ValueError(f'Request 1–{LIMIT} results.')
    for bound in (since, until):
        if bound is not None and (not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', bound) or not date.fromisoformat(bound)):
            raise ValueError('Expected YYYY-MM-DD publication date.')
    if since and until and since > until:
        raise ValueError('Publication date range is reversed.')
    params = {'query.bibliographic': q, 'rows': rows, 'select': 'DOI,title,type,published,container-title'}
    filters = [name + ':' + value for name, value in (('from-pub-date', since), ('until-pub-date', until)) if value]
    if filters:
        params['filter'] = ','.join(filters)
    return q, ENDPOINT + '?' + urllib.parse.urlencode(params)


def fetch(url):
    # No environment proxy, redirects, credentials, alternate host or automatic retry.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(urllib.request.Request(url, headers={
            'Accept': 'application/json', 'User-Agent': 'A05-Research-Catalog/0.2 (single attended metadata query)'
        }), timeout=10) as response:
            if response.status != 200 or response.headers.get_content_type() != 'application/json':
                raise ValueError('Expected an HTTP 200 application/json metadata response.')
            if response.headers.get('Content-Length') and int(response.headers['Content-Length']) > MAX_BYTES:
                raise ValueError('Metadata response exceeds the byte cap.')
            raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError('Metadata response exceeds the byte cap.')
        return raw
    except urllib.error.HTTPError as error:
        with contextlib.closing(error):
            if error.code in (401, 403, 402):
                raise ValueError(f'Provider refused access (HTTP {error.code}); no retry or fallback.') from None
            if error.code == 429 or error.code >= 500:
                raise ValueError(f'Provider unavailable (HTTP {error.code}); no retry. Wait before a new query, or replay a saved catalog.') from None
            raise ValueError(f'Unexpected provider response (HTTP {error.code}); refresh not recorded.') from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ValueError('Provider connection failed; refresh not recorded. A saved catalog remains available.') from None


def text_value(value, limit=600):
    if not isinstance(value, str):
        return ''
    return ' '.join(value.split())[:limit]


def first(values):
    return text_value(values[0]) if isinstance(values, list) and values else ''


def period(value):
    parts = value.get('date-parts') if isinstance(value, dict) else None
    if not isinstance(parts, list) or not parts or not isinstance(parts[0], list):
        return None
    p = parts[0]
    if not 1 <= len(p) <= 3 or any(type(i) is not int for i in p):
        return None
    try:
        date(*(p + [1] * (3 - len(p))))
    except ValueError:
        return None
    return '-'.join([f'{p[0]:04d}', *(f'{i:02d}' for i in p[1:])])


DOI = re.compile(r'10\.\d{4,9}/[\x21-\x7e]{1,240}', flags=re.ASCII)


def normalize(raw, requested):
    if len(raw) > MAX_BYTES:
        raise ValueError('Response exceeds byte cap.')
    response = json.loads(raw)
    if not isinstance(response, dict) or response.get('status') != 'ok' or response.get('message-type') != 'work-list':
        raise ValueError('Response is not a supported Crossref work list.')
    m = response.get('message')
    if not isinstance(m, dict):
        raise ValueError('Missing Crossref metadata message.')
    items, total = m.get('items'), m.get('total-results')
    if (not isinstance(items, list) or type(total) is not int or not len(items) <= total
            or len(items) > requested):
        raise ValueError('Unexpected Crossref result bounds.')
    records = {}
    duplicate = skipped = 0
    for item in items:
        if not isinstance(item, dict):
            skipped += 1
            continue
        doi = text_value(item.get('DOI'), 400).lower()
        title = first(item.get('title'))
        if not DOI.fullmatch(doi) or not title:
            skipped += 1
            continue
        if doi in records:
            duplicate += 1
            continue
        records[doi] = {
            'id': doi, 'citation_url': 'https://doi.org/' + urllib.parse.quote(doi, safe='/'),
            'title': title, 'type': text_value(item.get('type'), 80) or None,
            'container': first(item.get('container-title')) or None,
            'published': period(item.get('published')),
        }
    if items and not records:
        raise ValueError('Non-empty provider response contained no usable citations; no snapshot promoted.')
    return list(records.values()), total, duplicate, skipped


def acquire(query, since, until, rows, *, download=fetch, clock=lambda: datetime.now(timezone.utc)):
    q, url = query_url(query, since, until, rows)
    raw = download(url)
    records, total, duplicate, skipped = normalize(raw, rows)
    payload = {
        'schema': SCHEMA, 'provider': 'Crossref public REST API', 'scope': 'metadata-only',
        'documentation': DOCS, 'rights': RIGHTS, 'notice': CAUTION,
        'query': {'text': q, 'published_from': since, 'published_until': until, 'limit': rows},
        'retrieved_at_utc': clock().astimezone(timezone.utc).isoformat(timespec='milliseconds'),
        'raw_sha256': sha(raw), 'raw_bytes': len(raw), 'provider_reported_total': total,
        'duplicate_rows': duplicate, 'skipped_rows': skipped, 'records': records,
    }
    return {'payload': payload, 'payload_sha256': sha(canonical(payload))}


def save(envelope, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    # Random sibling directory disambiguates rapid/concurrent queries on ExFAT as well as APFS.
    run_dir = Path(tempfile.mkdtemp(prefix='catalog-', dir=directory))
    part = run_dir / '.staging'
    try:
        with part.open('xb') as f:
            f.write(canonical(envelope) + b'\n')
            f.flush()
            os.fsync(f.fileno())
        final = run_dir / 'catalog.json'
        part.replace(final)
        return final
    except BaseException:
        part.unlink(missing_ok=True)
        run_dir.rmdir()
        raise


def read_snapshot(path):
    with Path(path).open('rb') as f:
        raw = f.read(MAX_BYTES + 1)
    return parse_snapshot(raw)


def parse_snapshot(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError('Snapshot exceeds byte cap.')
    env = json.loads(raw)
    if not isinstance(env, dict) or not isinstance(env.get('payload'), dict):
        raise ValueError('Not an A05 snapshot.')
    p = env['payload']
    if p.get('schema') != SCHEMA or sha(canonical(p)) != env.get('payload_sha256'):
        raise ValueError('Snapshot schema or integrity mismatch.')
    if p.get('scope') != 'metadata-only' or not isinstance(p.get('records'), list) or len(p['records']) > LIMIT:
        raise ValueError('Invalid snapshot scope or results.')
    for record in p['records']:
        if (not isinstance(record, dict) or not isinstance(record.get('id'), str)
                or not DOI.fullmatch(record['id']) or record.get('citation_url') !=
                'https://doi.org/' + urllib.parse.quote(record['id'], safe='/')):
            raise ValueError('Invalid verified citation link.')
    return env


def compare(older, newer):
    a, b = older['payload'], newer['payload']
    if a['query'] != b['query']:
        raise ValueError('Compare two snapshots with the same query, date filters and result cap.')
    left, right = ({r['id']:r for r in p['records']} for p in (a, b))
    return {
        'scope': 'bounded catalog comparison, not evidence of withdrawal or publication',
        'query': a['query'], 'older_hash': older['payload_sha256'], 'newer_hash': newer['payload_sha256'],
        'entered_results': sorted(right.keys() - left.keys()), 'left_results': sorted(left.keys() - right.keys()),
        'metadata_changed': sorted(k for k in left.keys() & right.keys() if left[k] != right[k]),
        'shared_ids': len(left.keys() & right.keys()),
    }


def candidate_overlaps(records):
    # Exact case-normalized title is a lead for human review, never a merge or relation claim.
    groups = {}
    for record in records:
        key = ' '.join(unicodedata.normalize('NFKC', html.unescape(record['title'])).casefold().split())
        if len(key) >= 12:
            by_doi = groups.setdefault(key, {})
            by_doi[record['id']] = record.get('type')
    return [
        {'normalized_title': key, 'records': [{'id': doi, 'type': kind} for doi, kind in group.items()]}
        for key, group in groups.items() if len(group) > 1
    ]


def render(envelope):
    p = envelope['payload']
    e = lambda v: html.escape(str(v), quote=True)
    results = ''.join(
        f'<tr><td><a href="{e(r["citation_url"])}">{e(html.unescape(r["title"]))}</a><br><small>{e(r["id"])}</small></td>'
        f'<td>{e(r["published"] or "Not supplied")}</td><td>{e(html.unescape(r["container"]) if r["container"] else "Not supplied")}</td></tr>'
        for r in p['records']
    )
    if not results:
        results = '<tr><td colspan="3">No usable results for this snapshot.</td></tr>'
    overlaps = candidate_overlaps(p['records'])
    overlap_html = ''.join('<li>' + e(group['normalized_title']) + ': ' +
        ', '.join(e(record['id']) + ' (' + e(record['type'] or 'untyped') + ')' for record in group['records']) +
        '</li>' for group in overlaps)
    overlap_html = ('<ul>' + overlap_html + '</ul>') if overlaps else '<p>No exact normalized-title matches in this result window.</p>'
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>A05 · Research catalog</title><style>
body{{background:#edf2f7;color:#16283d;font:16px/1.5 system-ui,sans-serif;margin:0}}main{{max-width:76ch;margin:auto;padding:2rem 1rem}}
header,section{{background:white;border:1px solid #d4dfeb;border-radius:12px;padding:1rem 1.25rem;margin-bottom:1rem}}
h1,h2{{margin:.25rem 0}}.eyebrow{{font-size:.85rem;letter-spacing:.08em;color:#354960}}
a{{color:#0d4f81}}:focus-visible{{outline:3px solid #962b12;outline-offset:3px}}.table{{overflow:auto}}
table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;border-bottom:1px solid #d4dfeb;padding:.65rem;vertical-align:top}}
code,small{{overflow-wrap:anywhere}}dt{{font-weight:650}}dd{{margin:0 0 .5rem}}
</style><main><header><div class="eyebrow">A05 · SOURCE DISCOVERY</div><h1>Research catalog</h1>
<p>{e(p['query']['text'])}</p><p><strong>Metadata only.</strong> {e(CAUTION)}</p></header>
<section><h2>Snapshot results</h2><p>{len(p['records'])} displayed / {p['provider_reported_total']} provider matches. 
Retrieved <time>{e(p['retrieved_at_utc'])}</time>; dates below are publication metadata, not retrieval time.</p>
<div class="table" tabindex="0" aria-label="Citation results table"><table><caption>Crossref citation records</caption>
<thead><tr><th scope="col">Title / DOI</th><th scope="col">Published</th><th scope="col">Publication</th></tr></thead><tbody>
{results}</tbody></table></div></section>
<section><h2>Possible work-family overlap</h2><p>Distinct DOIs with identical normalized titles are review leads only.
All are retained. This check neither proves versions are related nor finds semantic duplicates.</p>{overlap_html}</section>
<section><h2>Provenance</h2><dl><dt>Publication filters</dt><dd>{e(p['query']['published_from'] or 'None')} → {e(p['query']['published_until'] or 'None')}</dd>
<dt>Raw response SHA-256</dt><dd><code>{e(p['raw_sha256'])}</code></dd><dt>Normalized snapshot SHA-256</dt>
<dd><code>{e(envelope['payload_sha256'])}</code></dd></dl><a href="{DOCS}">Crossref documentation</a> · <a href="{RIGHTS}">Metadata use</a></section></main></html>"""


def main(argv):
    parser = argparse.ArgumentParser(prog='a05.py catalog', description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    refresh = commands.add_parser('refresh', help='send a bounded public bibliographic query to Crossref')
    refresh.add_argument('query', help='public query terms; never enter secrets or confidential text')
    refresh.add_argument('--published-from')
    refresh.add_argument('--published-until')
    refresh.add_argument('--limit', type=int, default=8)
    refresh.add_argument('--store', type=Path, required=True, help='private snapshot directory')
    replay = commands.add_parser('replay', help='read and export a saved metadata snapshot, no network')
    replay.add_argument('snapshot', type=Path)
    replay.add_argument('--format', choices=['json', 'html', 'review'], default='json')
    diff = commands.add_parser('compare', help='compare two saved result windows for the same query')
    diff.add_argument('older', type=Path)
    diff.add_argument('newer', type=Path)
    a = parser.parse_args(argv)
    try:
        if a.command == 'refresh':
            env = acquire(a.query, a.published_from, a.published_until, a.limit)
            print(save(env, a.store))
        elif a.command == 'replay':
            env = read_snapshot(a.snapshot)
            if a.format == 'html':
                print(render(env))
            else:
                data = env if a.format == 'json' else {
                    'source_snapshot_sha256': env['payload_sha256'],
                    'scope': 'metadata-only; identical title lead, not a confirmed publication relationship',
                    'possible_work_family_overlap': candidate_overlaps(env['payload']['records']),
                }
                print(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False))
        else:
            print(json.dumps(compare(read_snapshot(a.older), read_snapshot(a.newer)), indent=2, ensure_ascii=False))
    except (OSError, ValueError, TypeError, KeyError, UnicodeError) as error:
        parser.exit(2, f'Catalog error: {error}\n')
