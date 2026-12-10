"""A05 study view attached to the private main workspace."""
from html import escape
import scope_study as study


def render(fields=None,result=None,error='',epa=False):
    from workspace_web import page
    f=fields or (study.EPA_DEFAULT if epa else study.DEFAULT)
    path="/epa-study" if epa else "/scope-study"
    guidance=('Use <code>annual_pm25</code> with <code>annual_final_2024</code>, <code>annual_prechange</code>, <code>proposal_lower</code>, or <code>proposal_upper</code>. These are different historical statements, not advice or evidence of current status. Source IDs: all, epa-proposal, fr-final.' if epa else 'Leave the packet blank for the pinned NOAA tide study. Source IDs: <code>all</code>, <code>frequency</code>, <code>high-tide</code>. Try <code>high_tide_count</code> with <code>coastal_general</code>, <code>most_coastal</code> or <code>some_places</code>.')
    e=lambda x:escape(str(x),quote=True)
    alerts=f'<p role="alert" class="er">{e(error)}</p>' if error else ''
    details=''
    if result:
        def ref(row):
            return f'<li>{e(row["source"])} · {e(row["scope"])} · code points {row["start"]}–{row["end"]}: <q>{e(row["quote"])}</q></li>'
        rows=''.join(f'<li>{e(v["value"])} {e(v["unit"])}<ul>'+
                     ''.join(ref(a) for a in v["anchors"])+'</ul></li>' for v in result['in_scope'])
        outside=''.join(ref(a) for a in result['out_of_scope'])
        origin=('Bundled NOAA National Ocean Service capture · pinned local copy'
                if result['origin']==study.BUNDLED_ORIGIN else 'Bundled EPA / GovInfo historical excerpts · pinned local copies' if result['origin']==study.EPA_ORIGIN else
                'Operator-supplied packet · origin and publisher claims not verified')
        docs=''.join(f'<li>{e(a["id"])} · {e(a["title"])} · {e(a["publisher"])}<br><a href="{e(a["url"])}" rel="noreferrer noopener">Read source</a> · <code>{e(a["url"])}</code>'
                     f'<br>Recorded capture {e(a["captured_at"])} · verified local text SHA-256 <code>{e(a["text_sha256"])}</code>'
                     f'<br>Recorded original-response SHA-256 <code>{e(a["original_sha256"] or "not supplied")}</code></li>'
                     for a in result['documents'])
        details=f"""<section id="result"><h2>Scope review · {e(result['study_title'])}</h2>
<p><strong>{e(result['status'])}</strong> · {result['distinct_publisher_labels']} cited publisher labels.</p>
<p id="scope-origin"><strong>{e(origin)}</strong></p>
<p>{e(result['limit'])}</p><h3>In scope</h3><ul>{rows or '<li>No qualifying exact-scope annotation.</li>'}</ul>
<h3>Different scope, not counted</h3><ul>{outside or '<li>No selected-source annotations under a different scope.</li>'}</ul></section>
<section><h2>Selected source versions</h2><p>{e(result['integrity_note'])}</p><ul>{docs}</ul><p>Study SHA-256 <code>{result['study_sha256']}</code>.</p>
<p>Language-model synthesis is unavailable and was not executed.</p></section>"""
    return page('Scope and contradiction study',f"""<header><a href="/">Research evidence workspace</a>
<h1>{'Historical EPA citation study' if epa else 'Scope and contradiction study'}</h1><p>Filter exact checked quotes before treating two statements as comparable.</p></header>
<form method="post" action="{path}#result">
<h2>Open a study</h2>{alerts}
<p>{guidance}</p><p>A distinct scope is not an automatic conflict. A pasted packet does not authenticate its publisher, URL or interpretation.</p>
<label for="packet">Authorized local study JSON (optional, paste from your file)</label>
<textarea id="packet" name="packet" rows="4" maxlength="{study.LIMIT}">{e(f['packet'])}</textarea>
<div class="controls"><label>Source ID <input name="source" maxlength="48" value="{e(f['source'])}" required></label>
<label>Metric <input name="metric" maxlength="48" value="{e(f['metric'])}" required></label>
<label>Exact scope <input name="scope" maxlength="48" value="{e(f['scope'])}" required></label></div>
<p>Downloads contain exact excerpts and source metadata, not the full documents. The browser makes no new source or provider requests.</p>
<button name="output" value="html">Check the scope</button> <button name="output" value="json">Download scope audit</button>
</form>{details}""")
