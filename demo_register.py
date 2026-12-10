"""Exercise the real CLI against the bundled official-excerpt record."""
import json
from pathlib import Path
import subprocess
import sys

root=Path(__file__).resolve().parent

def main():
    out=Path(sys.argv[1]).resolve()
    out.mkdir()
    cli=[sys.executable,str(root/"source_register.py"),"--db",str(out/"register.sqlite")]
    def step(name,*args):
        r=subprocess.run([*cli,*map(str,args)],text=True,capture_output=True,check=True)
        (out/name).write_text(r.stdout,encoding="utf-8")
        return r.stdout
    step("import.json","import",root/"official/usgs-intensity-excerpt.json")
    first=json.loads(step("initial.json","revise",root/"official/initial.json"))
    x=json.loads((root/"official/initial.json").read_text())
    x.update(reason="scope-correction",scope="location-specific shaking intensity",supersedes=first["fingerprint"])
    (out/"revision-input.json").write_text(json.dumps(x,indent=2)+"\n")
    step("correction.json","revise",out/"revision-input.json")
    step("brief.json","export",x["item"])
    step("brief.html","export",x["item"],"--format","html")

if __name__=="__main__":
    main()
