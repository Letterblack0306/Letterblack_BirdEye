import base64
import hashlib
import pytest
from source.adapters import desktop_remote as remote

def test_unknown_target_never_dispatches(monkeypatch):
    monkeypatch.setattr(remote, "_route", lambda *_: None)
    monkeypatch.setattr(remote, "run_ssh_program", lambda *_: pytest.fail("unexpected SSH"))
    with pytest.raises(ValueError):
        remote.execute({"action":"cursor","workspace":"missing"})

@pytest.mark.parametrize("mode",["sha","diff","full"])
def test_image_choice(monkeypatch,tmp_path,mode):
    data=b"\x89PNG\r\n\x1a\nfixture"
    digest=hashlib.sha256(data).hexdigest()
    def dispatch(target, body, timeout):
        assert target=="registered"
        return {"ok":True,"result":{"ok":True,"result":{"sha256":digest,"png":base64.b64encode(data).decode() if mode=="full" else None}}}
    monkeypatch.setattr(remote,"_route",lambda *_: ("target","registered","workspace",False))
    monkeypatch.setattr(remote,"run_ssh_program",dispatch)
    out=tmp_path/"frame.png"
    result=remote.execute({"workspace":"registered","action":"capture","mode":mode},out)
    assert result["sha256"]==digest and "png" not in result
    assert out.exists()==(mode=="full")

def test_paused_no_retry(monkeypatch):
    monkeypatch.setattr(remote,"_route",lambda *_: ("target","registered","workspace",False))
    monkeypatch.setattr(remote,"run_ssh_program",lambda *a,**kw: {"ok":True,"result":{"ok":False,"error":"Desktop paused"}})
    assert remote.execute({"client_id":"registered","action":"cursor"})["error"]=="Desktop paused"



@pytest.mark.parametrize("ok,expected",[(True,0),(False,1)])
def test_cli_reports_functional_outcome(monkeypatch,capsys,ok,expected):
    import json
    monkeypatch.setattr(remote,"execute",lambda *_: {"ok":ok,"error":None if ok else "Desktop paused"})
    assert remote.main(['{"action":"status"}',''])==expected
    assert json.loads(capsys.readouterr().out)["ok"] is ok
