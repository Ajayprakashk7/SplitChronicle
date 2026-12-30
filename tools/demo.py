"""End-to-end packaged-product smoke test using invented data."""
from pathlib import Path
import subprocess
import tempfile
import sys
import json
root=Path(__file__).resolve().parents[1]
base=[sys.executable,str(root/"dist"/"splitchronicle-1.0.0.pyz")]
with tempfile.TemporaryDirectory() as d:
    db=Path(d)/"audit.sqlite"; key=Path(d)/"audit.key"
    def run(*args,code=0):
        r=subprocess.run(base+list(map(str,args)),check=False,capture_output=True,text=True,timeout=30)
        if r.returncode!=code:
            raise RuntimeError(f"expected {code}, got {r.returncode}: {r.stderr} {r.stdout}")
        return json.loads(r.stdout)
    run("keygen","--key",key)
    common=["--ledger",db,"--key",key]
    run("init",*common,"--group-column","group","--freeze-column","label")
    for rev, name in [("v1","v1.csv"),("v2","v2-clean.csv")]:
        r=run("record",*common,"--revision",rev,"--csv",root/"examples"/name)
        assert r["status"]=="recorded"
        print(f"{rev}: recorded ({r['rows']['train']} train, {r['rows']['test']} test)")
    r=run("record",*common,"--revision","v3","--csv",root/"examples"/"v3-contaminated.csv","--allow-holdout-change",code=1)
    assert "historical_id_crossing" in [x["code"] for x in r["findings"]]
    assert "historical_group_crossing" in [x["code"] for x in r["findings"]]
    print("v3: blocked; held-out ID and group became exposed")
    print(json.dumps(r,indent=2))
    history=run("history",*common)
    assert [x["revision"] for x in history["versions"]]==["v1","v2"]
    print("History contains only v1 and v2.")
