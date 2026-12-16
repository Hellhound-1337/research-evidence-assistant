# Research Evidence Assistant

How often should the east ferry be inspected? Compare the supplied passages, then check which claim the evidence supports. A search result can point you to a source. The decision depends on the exact wording and scope.

## Run locally

Use Python 3.12 and the standard library. From the repository root, run the offline ferry example.

    python3.12 -B a05.py demo

Here `demo` is a directory containing a source policy, questions and source files. Compare a disagreement with a case where there is too little evidence to answer. For the browser interface, run

    python3.12 -B a05.py workspace --port 0

Open the printed local address. Stop with Ctrl+C.

## Historical evidence

A separate EPA/GPO review matched four historical values, rejected a false source location and withheld a claim about current status. A historical document alone could not support that later claim.

Crossref and Federal Register metadata aid discovery. The review uses manually mapped passages and checks exact source spans. It neither infers meaning from arbitrary text nor supplies legal advice.

## Source files

- [a05.py](a05.py)

[View the case study in Notion (access required)](https://app.notion.com/p/43298b9d18098194aea0f54749a34f4f)

## Sources and redistribution

Private review snapshot; no public distribution license is granted here.
