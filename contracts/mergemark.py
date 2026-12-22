# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }
"""MergeMark — prove an open-source contribution really landed.

Anyone registers (repo, PR number, optional issue number). Anyone may
then call check(id): validators fetch the public GitHub REST API
themselves — the PR record, the check-runs of its head commit, and the
linked issue — and agree on the raw integer observation. No LLM, no
bounty, no escrow: MergeMark is a public evidence registry for
maintainers, grant programs and contributors who need a third party to
be able to verify "merged, CI green, issue closed" without trusting a
screenshot or a self-report.

The verdict is deterministic code over the agreed observation
(verdict_for), never chosen by the leader:

  PR record is 404                                   -> NOT_FOUND
  PR record unreachable / other status               -> UNVERIFIABLE
  merged, CI present, no bad or pending runs,
    at least one success                             -> MERGED_CI_GREEN
  merged (CI red, pending, absent or unreadable)     -> MERGED
  still open                                         -> OPEN
  closed without merging                             -> CLOSED_UNMERGED

The stored record also carries the CI counts and the issue state
(0 = not tracked, 1 = open, 2 = closed, 3 = not found) so the full
picture is readable from chain state alone.

What this proves, and what it does not: it proves what GitHub reported
at check time. A merge can be reverted later, CI green says nothing
about code quality, and GitHub is trusted as the source of record.

State (TreeMap + JSON strings / u256):
  owner, entry_count, entries[id] (JSON), check_counts[id],
  history[id*32+slot] (last 32 checks, ring).
"""
import datetime
import json

from genlayer import *

HISTORY_SIZE = 32
API = "https://api.github.com/repos/"
BAD_CONCLUSIONS = ("failure", "cancelled", "timed_out", "action_required", "startup_failure")


def validate_repo(repo: str) -> str:
    text = str(repo).strip()
    parts = text.split("/")
    if len(parts) != 2 or not all(parts) or len(text) > 100:
        raise ValueError("repo must look like owner/name")
    for part in parts:
        if part in (".", "..") or any(not (ch.isalnum() or ch in "-_.") for ch in part):
            raise ValueError("repo must look like owner/name")
    return text


def verdict_for(obs) -> str:
    if obs["pr_status"] == 404:
        return "NOT_FOUND"
    if obs["pr_status"] != 200:
        return "UNVERIFIABLE"
    if obs["merged"] == 1:
        if (obs["ci_ok"] == 1 and obs["ci_total"] > 0 and obs["ci_success"] > 0
                and obs["ci_bad"] == 0 and obs["ci_pending"] == 0):
            return "MERGED_CI_GREEN"
        return "MERGED"
    return "OPEN" if obs["pr_open"] == 1 else "CLOSED_UNMERGED"


FIELDS = ("pr_status", "merged", "pr_open", "ci_ok", "ci_total",
          "ci_success", "ci_bad", "ci_pending", "issue_state")


def clean_proposal(raw):
    if not isinstance(raw, dict) or set(raw.keys()) != set(FIELDS):
        return None
    out = {}
    for field in FIELDS:
        value = raw[field]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > 100000:
            return None
        out[field] = int(value)
    if out["merged"] not in (0, 1) or out["pr_open"] not in (0, 1) or out["ci_ok"] not in (0, 1):
        return None
    if out["issue_state"] not in (0, 1, 2, 3):
        return None
    return out


def judge(leader, own) -> bool:
    a, b = clean_proposal(leader), clean_proposal(own)
    return a is not None and b is not None and a == b


def now_ts() -> int:
    return int(datetime.datetime.now(datetime.timezone.utc).timestamp())


def _get_json(url: str):
    """(status, parsed-or-None). A fetch failure is status 0."""
    try:
        response = gl.nondet.web.get(url)
        body = response.body
        text = body.decode("utf-8", "ignore") if isinstance(body, bytes) else str(body)
        try:
            return int(response.status), json.loads(text)
        except Exception:
            return int(response.status), None
    except Exception:
        return 0, None


def observe(repo: str, pr_number: int, issue_number: int) -> dict:
    obs = {field: 0 for field in FIELDS}
    status, pr = _get_json(API + repo + "/pulls/" + str(pr_number))
    obs["pr_status"] = status
    if status != 200 or not isinstance(pr, dict):
        if status == 200:
            obs["pr_status"] = 0  # answered but unparseable: unverifiable
        return obs
    obs["merged"] = 1 if pr.get("merged") is True or pr.get("merged_at") else 0
    obs["pr_open"] = 1 if pr.get("state") == "open" else 0
    sha = ""
    head = pr.get("head")
    if isinstance(head, dict):
        sha = str(head.get("sha") or "")
    if sha:
        ci_status, ci = _get_json(API + repo + "/commits/" + sha + "/check-runs?per_page=100")
        if ci_status == 200 and isinstance(ci, dict) and isinstance(ci.get("check_runs"), list):
            obs["ci_ok"] = 1
            for run in ci["check_runs"]:
                if not isinstance(run, dict):
                    continue
                obs["ci_total"] += 1
                conclusion = run.get("conclusion")
                if conclusion == "success":
                    obs["ci_success"] += 1
                elif conclusion in BAD_CONCLUSIONS:
                    obs["ci_bad"] += 1
                elif conclusion in ("skipped", "neutral"):
                    pass  # neither green nor red; does not block MERGED_CI_GREEN
                else:
                    obs["ci_pending"] += 1
    if issue_number > 0:
        issue_status, issue = _get_json(API + repo + "/issues/" + str(issue_number))
        if issue_status == 404:
            obs["issue_state"] = 3
        elif issue_status == 200 and isinstance(issue, dict):
            obs["issue_state"] = 1 if issue.get("state") == "open" else 2
        else:
            obs["issue_state"] = 3
    return obs


class MergeMark(gl.Contract):
    owner: Address
    entry_count: u256
    entries: TreeMap[u256, str]
    check_counts: TreeMap[u256, u256]
    history: TreeMap[u256, str]

    def __init__(self):
        self.owner = gl.message.sender_address
        self.entry_count = u256(0)

    def _addr_key(self, addr) -> str:
        if isinstance(addr, str):
            return Address(addr).as_bytes.hex()
        raw = addr.as_bytes if hasattr(addr, "as_bytes") else bytes(addr)
        return raw.hex()

    def _entry(self, entry_id: u256) -> dict:
        raw = self.entries.get(entry_id, "")
        if raw == "":
            raise gl.vm.UserError("Entry not found")
        return json.loads(raw)

    @gl.public.write
    def register(self, repo: str, pr_number: u256, issue_number: u256) -> u256:
        """Register a PR to prove. issue_number 0 = do not track an
        issue. Returns the entry id."""
        try:
            repo = validate_repo(repo)
        except ValueError as err:
            raise gl.vm.UserError(str(err))
        if int(pr_number) < 1 or int(pr_number) > 10000000 or int(issue_number) > 10000000:
            raise gl.vm.UserError("pr_number must be positive; issue_number may be 0")
        entry_id = self.entry_count + u256(1)
        self.entry_count = entry_id
        self.entries[entry_id] = json.dumps({
            "id": int(entry_id), "repo": repo, "pr_number": int(pr_number),
            "issue_number": int(issue_number),
            "created_by": "0x" + self._addr_key(gl.message.sender_address),
            "created_at": now_ts(), "latest_verdict": "", "latest": None,
            "latest_check_at": 0, "check_count": 0,
        })
        self.check_counts[entry_id] = u256(0)
        return entry_id

    @gl.public.write
    def check(self, entry_id: u256) -> str:
        """Validators fetch GitHub themselves and agree on the raw
        observation; the verdict is derived deterministically, stored,
        and returned."""
        entry = self._entry(entry_id)
        repo, pr_number, issue_number = entry["repo"], entry["pr_number"], entry["issue_number"]

        def leader() -> dict:
            return observe(repo, pr_number, issue_number)

        def validator(leader_result) -> bool:
            if not isinstance(leader_result, gl.vm.Return):
                return False
            return judge(leader_result.calldata, observe(repo, pr_number, issue_number))

        proposal = clean_proposal(gl.vm.run_nondet_unsafe(leader, validator))
        if proposal is None:
            raise gl.vm.UserError("Check failed, malformed proposal")
        verdict = verdict_for(proposal)
        count = int(self.check_counts.get(entry_id, u256(0))) + 1
        record = {"entry_id": int(entry_id), "check_no": count,
                  "observation": proposal, "verdict": verdict, "checked_at": now_ts()}
        self.history[u256(int(entry_id) * HISTORY_SIZE + (count - 1) % HISTORY_SIZE)] = json.dumps(record)
        self.check_counts[entry_id] = u256(count)
        entry["latest_verdict"] = verdict
        entry["latest"] = proposal
        entry["latest_check_at"] = record["checked_at"]
        entry["check_count"] = count
        self.entries[entry_id] = json.dumps(entry)
        return verdict

    @gl.public.write
    def transfer_ownership(self, new_owner: Address) -> None:
        if self._addr_key(gl.message.sender_address) != self._addr_key(self.owner):
            raise gl.vm.UserError("Only owner")
        self.owner = Address("0x" + self._addr_key(new_owner))

    @gl.public.view
    def get_entry(self, entry_id: u256) -> str:
        return json.dumps(self._entry(entry_id))

    @gl.public.view
    def list_entries(self) -> str:
        return json.dumps([json.loads(self.entries[u256(i)])
                           for i in range(1, int(self.entry_count) + 1)])

    @gl.public.view
    def get_entry_count(self) -> u256:
        return self.entry_count

    @gl.public.view
    def get_history(self, entry_id: u256, limit: u256) -> str:
        self._entry(entry_id)
        count = int(self.check_counts.get(entry_id, u256(0)))
        wanted = min(int(limit), HISTORY_SIZE, count)
        return json.dumps([json.loads(self.history[u256(int(entry_id) * HISTORY_SIZE + (no - 1) % HISTORY_SIZE)])
                           for no in range(count, count - wanted, -1)])

    @gl.public.view
    def get_owner(self) -> str:
        return "0x" + self._addr_key(self.owner)
