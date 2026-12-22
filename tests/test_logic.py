import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _stub_sdk
OWNER = _stub_sdk.Address(b"\x01" * 20)
STRANGER = _stub_sdk.Address(b"\x02" * 20)
def raises(fn, frag=""):
    try: fn()
    except Exception as e:
        assert frag in str(e), (frag, str(e)); return
    raise AssertionError("expected error " + frag)

def fresh():
    w=_stub_sdk.World(); m=_stub_sdk.load(w,"mergemark.py"); w.sender=OWNER
    return w,m,m.MergeMark()
def obs(**kw):
    base={f:0 for f in ("pr_status","merged","pr_open","ci_ok","ci_total","ci_success","ci_bad","ci_pending","issue_state")}
    base.update(kw); return base
def test_verdicts():
    _,m,_=fresh()
    assert m.verdict_for(obs(pr_status=404))=="NOT_FOUND"
    assert m.verdict_for(obs(pr_status=0))=="UNVERIFIABLE"
    assert m.verdict_for(obs(pr_status=200,merged=1,ci_ok=1,ci_total=3,ci_success=2))=="MERGED_CI_GREEN"
    assert m.verdict_for(obs(pr_status=200,merged=1,ci_ok=1,ci_total=3,ci_success=2,ci_bad=1))=="MERGED"
    assert m.verdict_for(obs(pr_status=200,merged=1))=="MERGED"
    assert m.verdict_for(obs(pr_status=200,pr_open=1))=="OPEN"
    assert m.verdict_for(obs(pr_status=200))=="CLOSED_UNMERGED"
def test_flow():
    w,m,c=fresh()
    w.mock("/pulls/7",200,json.dumps({"merged":True,"merged_at":"2026-01-01T00:00:00Z","state":"closed","head":{"sha":"abc123"}}))
    w.mock("/commits/abc123/check-runs",200,json.dumps({"check_runs":[{"conclusion":"success"},{"conclusion":"skipped"}]}))
    w.mock("/issues/3",200,json.dumps({"state":"closed"}))
    eid=c.register("owner/repo",7,3)
    assert c.check(eid)=="MERGED_CI_GREEN"
    e=json.loads(c.get_entry(eid))
    assert e["latest"]["issue_state"]==2 and e["latest"]["ci_success"]==1
    assert w.run_validator() is True
    bad=dict(e["latest"]); bad["merged"]=0
    assert w.run_validator(bad) is False
    raises(lambda:c.register("not a repo",1,0),"owner/name")
    raises(lambda:c.register("owner/repo",0,0),"positive")
def test_not_found_and_open():
    w,m,c=fresh()
    w.mock("/pulls/999",404,json.dumps({"message":"Not Found"}))
    e1=c.register("owner/repo",999,0); assert c.check(e1)=="NOT_FOUND"
    w.mock("/pulls/8",200,json.dumps({"merged":False,"merged_at":None,"state":"open","head":{"sha":"def456"}}))
    w.mock("/commits/def456/check-runs",200,json.dumps({"check_runs":[{"conclusion":None}]}))
    e2=c.register("owner/repo",8,0); assert c.check(e2)=="OPEN"
    raises(lambda:c.check(999),"not found")
if __name__=="__main__":
    for n,f in sorted(globals().items()):
        if n.startswith("test_"): f(); print("ok",n)
