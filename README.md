# Research Evidence Assistant

Discovering a paper and establishing what it supports are different tasks. Retrieve research metadata, then make claim decisions against identified source excerpts.

## Run locally

Use Python 3.12 and the standard library. Run from this directory. 

    python3.12 -B a05.py workspace --port 0

Open the printed loopback URL and stop with Ctrl+C.

## Demonstration

Run python3.12 -B a05.py demo for an offline example. Conflicting evidence stays unresolved, and insufficient evidence prompts abstention.

## Where discovery stops and evidence begins

Crossref and Federal Register results route a researcher to potential sources; they have no vote in a claim decision. Verification starts from an identified text passage with an exact source span and the scope packet against which it is being checked. Supporting and conflicting statements are retained as separate outcomes; a current-status claim needs current-status evidence. This distinction avoids treating keywords or a convincing title as authority. The scoped synthesis code uses reviewed claim-to-snippet mappings; it does not infer textual entailment or claim language-model synthesis.

The historical EPA/GPO review matched four scoped values, correctly withheld an answer about current status, and rejected a forged span. Those checks test source identity and applicability, not whether a full regulatory research question has been answered. A next test would freeze independently authored conflicting snippets with scope and date changes, scoring false support separately from appropriate abstention.

**Reproduce:** From a Python 3.12 checkout, run `python3.12 -B a05.py demo` for the bundled offline example, or `python3.12 -B a05.py workspace --port 0` for the local interface. Compare a conflict and an insufficient-evidence case. In the historical EPA review inspect both the excerpt and its publication scope; compare with the current-status request. Ctrl+C stops the workspace. The delivered offline demo is not live synthesis or legal advice.

## Checkout map

- [a05.py](a05.py)

## Case study

[Portfolio case index](https://opposite-pudding-f4d.notion.site/Will-Patel-Projects-Life-Selected-Cases-43d98b9d1809817ba545c5c5d28013b0)

## Sources and redistribution

Portfolio demonstration. Copyright remains with the author; no public reuse license has been granted. See source notices for third-party data.
