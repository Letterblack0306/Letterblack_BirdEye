"""Registration adapter: existing BirdEye owns execution and receipts."""
import base64,hashlib,json,sys
from pathlib import Path
from source.adapters.browser_tool import ACTIONS
SCHEMA={"name":"browser_action","description":"Control existing local Chrome through shared BirdEye extension relay. Discover tabs first. Bind to exact tab_id and expected_url. Reconcile request_id after uncertain effects.","inputSchema":{"type":"object","properties":{
"action":{"type":"string","enum":ACTIONS},"request_id":{"type":"string"},"tab_id":{"type":"string"},"expected_url":{"type":"string"},"url":{"type":"string"},"ref":{"type":"string"},"selector":{"type":"string"},"text":{"type":"string"},"value":{"type":"string"},"key":{"type":"string"},"append":{"type":"boolean"},"active":{"type":"boolean"},"x":{"type":"number"},"y":{"type":"number"},"frame_id":{"type":"integer"},"wait_seconds":{"type":"number","minimum":0,"maximum":25}},"required":["action"],"additionalProperties":False}}
_READ_ACTIONS = frozenset({"tabs", "status", "read", "screenshot"})
def invoke(params,bird):
    p=dict(params)
    action=p.get("action")
    if action=="status" and not p.get("request_id"):raise ValueError("status requires request_id")
    is_read = action in _READ_ACTIONS
    tool_id = "browser.action" if is_read else "browser.action.modify"
    capability = "inspect" if is_read else "modify"
    req_args = {k: v for k, v in p.items() if k != "request_id"}
    payload_str = json.dumps(p)
    argv = [sys.executable, str(bird.BIRDEYE_DIR / "source/adapters/browser_tool.py"), "--json", payload_str]
    def _runner(_gate):
        return bird._execute_control_plane_argv(argv, timeout_seconds=35, workspace_id="birdeye-browser")
    gate, receipt = bird.governed_tool_invoke(
        bird.CONFIG_PATH,
        tool_id=tool_id,
        capability=capability,
        arguments={"action": str(action or ""), "params": req_args},
        runner=_runner,
        workspace_id="birdeye-browser",
        workspace_root=bird.BIRDEYE_DIR,
        operation_id=p.get("request_id"),
        approval_granted=False,
    )
    if not receipt.get("ok"):
        receipt["authority"] = gate
        return receipt
    out=json.loads(receipt.get("stdout") or "{}")
    out["execution_receipt_path"]=receipt.get("execution_history",{}).get("receipt_path")
    out["authority"]=gate
    image=out.get("command",{}).get("result") or {}
    if image.get("image_path"):
        raw=Path(image["image_path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=image.get("image_sha256"):raise ValueError("BROWSER_CAPTURE_HASH_MISMATCH")
        out["_image_base64"]=base64.b64encode(raw).decode()
    return out
