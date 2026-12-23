"""Single BirdEye-owned Linear integration. No per-agent processes or credentials."""
from __future__ import annotations
import json
import os
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STORE = Path.home() / "AppData" / "Local" / "BirdEye" / "connections" / "linear.dpapi"
API = "https://api.linear.app/graphql"
POLICY = STORE.with_name("linear-policy.json")
SYSTEMD_CREDENTIAL_NAME = "linear_api_key"


def _decode_text_bytes(raw: bytes) -> str:
    return raw.decode("utf-8-sig")
NAMES = ("linear_status", "linear_search_issues", "linear_get_issue", "linear_list_projects", "linear_create_issue", "linear_update_issue")
SCHEMAS = [
    {"name":"linear_status","description":"Use when checking Linear gateway connectivity and whether issue writes are enabled (never exposes credentials). Fallback: use ledger_status or memory_recall for local task records.","inputSchema":{"type":"object","properties":{},"additionalProperties":False}},
    {"name":"linear_search_issues","description":"Use when finding Linear issues by keyword or topic across the shared connection (read-only). Fallback: if Linear is unavailable, use memory_search or workspace_run.","inputSchema":{"type":"object","properties":{"query":{"type":"string","minLength":1,"maxLength":200},"limit":{"type":"integer","minimum":1,"maximum":25}},"required":["query"],"additionalProperties":False}},
    {"name":"linear_get_issue","description":"Use when reading full details of one Linear issue by identifier (e.g. LET-74). Fallback: if not found or Linear is unavailable, use linear_search_issues or memory_recall.","inputSchema":{"type":"object","properties":{"id":{"type":"string","maxLength":80}},"required":["id"],"additionalProperties":False}},
    {"name":"linear_list_projects","description":"Use when listing active Linear projects through the shared connection. Fallback: use linear_status to check connectivity or birdeye_roots for local workspaces.","inputSchema":{"type":"object","properties":{"limit":{"type":"integer","minimum":1,"maximum":25}},"additionalProperties":False}},
    {"name":"linear_create_issue","description":"Use when filing a new defect or tracked issue in the configured Linear team (requires write_enabled). Fallback: if writes are disabled, use ledger_record or report the issue draft.","inputSchema":{"type":"object","properties":{"title":{"type":"string","minLength":1,"maxLength":250},"description":{"type":"string","maxLength":15000}},"required":["title"],"additionalProperties":False}},
    {"name":"linear_update_issue","description":"Use when updating an existing Linear issue's title or description (requires write_enabled). Fallback: if writes are disabled, use linear_status to check policy or ledger_record locally.","inputSchema":{"type":"object","properties":{"id":{"type":"string","minLength":1,"maxLength":80},"title":{"type":"string","minLength":1,"maxLength":250},"description":{"type":"string","maxLength":15000}},"required":["id"],"additionalProperties":False}},
]

def credential_present() -> bool:
    credential_path = _systemd_credential_path()
    return credential_path.is_file() if credential_path is not None else STORE.is_file()


def _systemd_credential_path() -> Path | None:
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    return Path(directory) / SYSTEMD_CREDENTIAL_NAME if directory else None


def _credential_backend() -> str:
    credential_path = _systemd_credential_path()
    if credential_path is not None and credential_path.is_file():
        return "systemd credential"
    return "Windows DPAPI" if os.name == "nt" else "unconfigured"

def _key() -> str | None:
    credential_path = _systemd_credential_path()
    if credential_path is not None:
        if not credential_path.is_file():
            return None
        try:
            return credential_path.read_text(encoding="utf-8").strip() or None
        except (OSError, UnicodeError):
            return None
    if not STORE.is_file():
        return None
    if os.name != "nt":
        return None
    try:
        import win32crypt
        raw = win32crypt.CryptUnprotectData(STORE.read_bytes(), None, None, None, 0)[1]
        return raw.decode("utf-8").strip() or None
    except (OSError, ValueError, ImportError):
        return None

def save_key_secret(secret: str) -> None:
    """Encrypt and store a Linear API key using Windows DPAPI for the current account."""
    if os.name != "nt":
        raise RuntimeError("Windows DPAPI storage required")
    import win32crypt
    cleaned = secret.strip() if isinstance(secret, str) else ""
    if not cleaned:
        raise ValueError("No key entered")
    if "\n" in cleaned or "\r" in cleaned or len(cleaned) > 512:
        raise ValueError("Malformed key")
    STORE.parent.mkdir(parents=True, exist_ok=True)
    blob = win32crypt.CryptProtectData(cleaned.encode("utf-8"), "BirdEye Linear integration", None, None, None, 0)
    STORE.write_bytes(blob)
    try:
        os.chmod(STORE, 0o600)
    except OSError:
        pass


def clear_key_secret() -> bool:
    """Remove the stored DPAPI credential file if present."""
    if not STORE.is_file():
        return False
    STORE.unlink()
    return True


def save_key_interactive() -> None:
    """Run manually once in the gateway owner's Windows session, never over MCP."""
    import getpass
    secret = getpass.getpass("Linear API key (hidden): ")
    save_key_secret(secret)
    print("BirdEye Linear credential stored with Windows DPAPI for this account.")

def _write_policy() -> dict:
    try:
        policy = json.loads(POLICY.read_text(encoding="utf-8"))
        team_id = policy.get("team_id")
        if (policy.get("allow_write") is True and isinstance(team_id, str)
                and len(team_id) == 36 and team_id.count("-") == 4):
            return {"team_id":team_id}
    except (OSError, ValueError, TypeError):
        pass
    return {}

def _team_of_issue(issue_id: str) -> str | None:
    result = _request("query($id:String!){issue(id:$id){team{id}}}", {"id":issue_id})
    if not result.get("ok"):
        return None
    return ((result.get("data") or {}).get("issue") or {}).get("team",{}).get("id")

def _request(query: str, variables: dict) -> dict:
    import time
    token = _key()
    if not token:
        return {"ok":False,"error":"LINEAR_NOT_CONNECTED","message":"Configure Linear once in the BirdEye gateway owner's protected credential store. No per-agent authentication is needed."}
    body = json.dumps({"query":query,"variables":variables}).encode("utf-8")
    headers = {"Content-Type":"application/json","Authorization":token, "User-Agent":"BirdEye-Linear/1"}
    last_error = None
    for attempt in range(2):
        req = urllib.request.Request(API, body, headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=12) as response:
                raw = response.read(1000001)
                if len(raw) > 1000000:
                    return {"ok":False,"error":"LINEAR_INVALID_RESPONSE","message":"Response exceeds size limit."}
                obj = json.loads(_decode_text_bytes(raw))
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt == 0 and query.lstrip().startswith("query"):
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                try:
                    delay = float(retry_after) if retry_after else 1.0
                except ValueError:
                    from email.utils import parsedate_to_datetime
                    try:
                        delay = max(0.0, parsedate_to_datetime(retry_after).timestamp() - time.time())
                    except (ValueError, TypeError, OverflowError):
                        return {"ok":False,"error":"LINEAR_RATE_LIMITED","status":429}
                if not 0 <= delay <= 5:
                    return {"ok":False,"error":"LINEAR_RATE_LIMITED","status":429}
                time.sleep(delay)
                last_error = {"ok":False,"error":"LINEAR_RATE_LIMITED","status":429}
                continue
            return {"ok":False,"error":"LINEAR_RATE_LIMITED" if exc.code == 429 else "LINEAR_HTTP_ERROR","status":exc.code}
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            return {"ok":False,"error":"LINEAR_UNAVAILABLE"}
        if not isinstance(obj, dict):
            return {"ok":False,"error":"LINEAR_INVALID_RESPONSE","message":"Expected JSON object from Linear GraphQL endpoint."}
        if obj.get("errors"):
            errs = obj["errors"] if isinstance(obj["errors"], list) else [obj["errors"]]
            return {"ok":False,"error":"LINEAR_GRAPHQL_ERROR","messages":[str(x.get("message","GraphQL error") if isinstance(x, dict) else x)[:160] for x in errs[:3]]}
        data = obj.get("data")
        if data is None or not isinstance(data, dict):
            return {"ok":False,"error":"LINEAR_INVALID_RESPONSE","message":"Missing GraphQL data object."}
        return {"ok":True,"data":data}
    return last_error or {"ok":False,"error":"LINEAR_UNAVAILABLE"}

def _validate_mutation(result: dict, operation: str) -> dict:
    if not result.get("ok"):
        return result
    data = result.get("data")
    payload = data.get(operation) if isinstance(data, dict) else None
    issue = payload.get("issue") if isinstance(payload, dict) else None
    if not isinstance(payload, dict) or payload.get("success") is not True:
        return {"ok":False,"error":"LINEAR_MUTATION_FAILED"}
    if not isinstance(issue, dict) or not isinstance(issue.get("id"), str) or not issue["id"].strip():
        return {"ok":False,"error":"LINEAR_INVALID_RESPONSE","message":"Mutation result lacks issue identity."}
    return result

def invoke(name: str, params: dict) -> dict:
    if name not in NAMES:
        return {"ok":False,"error":"UNKNOWN_LINEAR_TOOL"}
    if name == "linear_status":
        key_readable = bool(_key())
        return {"ok":True,"provider":"linear","connection_scope":"BirdEye gateway owner","credential_stored":credential_present(),
                "credential_readable":key_readable,"credential_usable":key_readable,"remote_auth_verified":False,
                "write_enabled":bool(_write_policy()),"authentication":_credential_backend()}
    if name in ("linear_create_issue","linear_update_issue"):
        policy = _write_policy()
        if not policy:
            return {"ok":False,"error":"LINEAR_WRITE_DISABLED","message":"Gateway owner must enable writes for an explicit Linear team."}
        if name == "linear_create_issue":
            title = params.get("title")
            desc = params.get("description","")
            if not isinstance(title,str) or not title.strip() or len(title)>250 or not isinstance(desc,str) or len(desc)>15000:
                return {"ok":False,"error":"INVALID_INPUT"}
            res = _request("mutation($input:IssueCreateInput!){issueCreate(input:$input){success issue{id identifier title url}}}",
                           {"input":{"teamId":policy["team_id"],"title":title.strip(),"description":desc}})
            return _validate_mutation(res, "issueCreate")
        issue = params.get("id")
        changes={key:params[key] for key in ("title","description") if key in params}
        if (not isinstance(issue,str) or not issue.strip() or len(issue)>80 or not changes or
            any(not isinstance(value,str) or len(value)>(250 if key=="title" else 15000) or (key=="title" and not value.strip())
                for key,value in changes.items())):
            return {"ok":False,"error":"INVALID_INPUT"}
        if _team_of_issue(issue)!=policy["team_id"]:
            return {"ok":False,"error":"LINEAR_TEAM_DENIED"}
        res = _request("mutation($id:String!,$input:IssueUpdateInput!){issueUpdate(id:$id,input:$input){success issue{id identifier title url}}}",
                       {"id":issue,"input":changes})
        return _validate_mutation(res, "issueUpdate")
    if name == "linear_search_issues":
        raw_term = params.get("query")
        term = raw_term.strip() if isinstance(raw_term,str) else ""
        if not term or len(term)>200:
            return {"ok":False,"error":"INVALID_QUERY"}
        try:
            limit = int(params.get("limit",10))
        except (TypeError, ValueError, OverflowError):
            return {"ok":False,"error":"INVALID_LIMIT"}
        if not 1 <= limit <= 25:
            return {"ok":False,"error":"INVALID_LIMIT"}
        return _request("""query($term: String!, $limit: Int!) { searchIssues(term: $term, first: $limit) { nodes { id identifier title url description state { name } project { name } } } }""",{"term":term,"limit":limit})
    if name == "linear_get_issue":
        raw_id = params.get("id")
        ident = raw_id.strip() if isinstance(raw_id,str) else ""
        if not ident or len(ident)>80:
            return {"ok":False,"error":"INVALID_ISSUE_ID"}
        return _request("""query($id:String!) { issue(id:$id) { id identifier title description url state {name} assignee {name} } }""",{"id":ident})
    if name == "linear_list_projects":
        try:
            limit = int(params.get("limit",10))
        except (TypeError, ValueError, OverflowError):
            return {"ok":False,"error":"INVALID_LIMIT"}
        if not 1 <= limit <= 25:
            return {"ok":False,"error":"INVALID_LIMIT"}
        return _request("""query($limit:Int!) { projects(first:$limit) { nodes { id name url description } } }""",{"limit":limit})
    return {"ok":False,"error":"UNKNOWN_LINEAR_TOOL"}

if __name__ == "__main__":
    save_key_interactive()
