"""Swarm task ledger: the harness state plane for agent work.

Harnesses managing many agents and models asked for one thing above
all: "done" must be a checkable state, not prose. This module is
that ledger. Tasks link to a contract (pinned by SHA-256 hash at
add time, so a worker cannot quietly weaken its own spec), carry
agent/model identity, token/time budgets and recorded spend, and
move through a small status machine. Every transition appends one
JSON object to an append-only JSONL event log, so a harness can
observe, replay, and calibrate routing from real outcomes.

Storage is two files in a ledger directory (default ``.rattle-swarm``):
``tasks.json`` (current state, rewritten atomically) and
``events.jsonl`` (append-only, hash-chained: each event carries the
SHA-256 of the previous event line, so tampering with history is
detectable by ``swarm verify``).

Honest limits: this is a local file ledger, not a distributed
consensus system and not a signature scheme. Hash chaining detects
edits to the log; it does not prove who wrote an event. Budgets are
recorded and flagged when exceeded; enforcement inside other tools
is future work. Routing is a heuristic classifier, not ML.
"""

from __future__ import annotations

import hashlib
import json
import os
import fnmatch
import re
import secrets
import time
from pathlib import Path

from .classify import classify_route

LEDGER_DIR = ".rattle-swarm"
TASKS_FILE = "tasks.json"
EVENTS_FILE = "events.jsonl"
SCHEMA = "rattle-swarm/1"
STATUSES = ("open", "claimed", "completed", "failed")
# Allowed transitions. Completed is terminal; failed may be reclaimed
# (retry/escalation) but never silently completed.
_TRANSITIONS = {
    "open": {"claimed", "failed"},
    "claimed": {"completed", "failed", "open"},
    "failed": {"claimed", "open"},
    "completed": set(),
}
LIMITS = ("local file ledger, hash-chained events detect tampering "
          "but do not prove authorship; budgets recorded and flagged, "
          "not enforced inside tools; routing is heuristic, not ML")


class SwarmError(Exception):
    """Ledger error with an agent-applicable fix hint."""

    def __init__(self, message: str, fix: str = ""):
        super().__init__(message)
        self.fix = fix


def _now() -> float:
    return time.time()


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def contract_hash(path: str | Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:48] or "task"


class Ledger:
    def __init__(self, directory: str | Path = LEDGER_DIR):
        self.dir = Path(directory)
        self.tasks_path = self.dir / TASKS_FILE
        self.events_path = self.dir / EVENTS_FILE

    # ---------------------------------------------------------- io
    def exists(self) -> bool:
        return self.tasks_path.is_file()

    def init(self, force: bool = False) -> dict:
        if self.exists() and not force:
            raise SwarmError(
                f"ledger already exists at {self.dir}",
                fix="use it, or pass --force to replace it (history lost)")
        self.dir.mkdir(parents=True, exist_ok=True)
        state = {"schema": SCHEMA, "created_at": _iso(_now()),
                 "next_seq": 1, "tasks": {}, "leases": {}}
        self.events_path.write_text("", encoding="utf-8")
        event = self._append_event(state, "swarm.initialized", None,
                                   {"ledger": str(self.dir)})
        self._save(state)
        return {"ledger": str(self.dir), "schema": SCHEMA,
                "event": event, "limits": LIMITS}

    def _load(self) -> dict:
        if not self.exists():
            raise SwarmError(
                f"no swarm ledger at {self.dir}",
                fix=f"run: rattle-kit swarm init --ledger {self.dir}")
        try:
            state = json.loads(self.tasks_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SwarmError(f"ledger unreadable: {exc}",
                             fix="restore tasks.json from version control")
        if state.get("schema") != SCHEMA:
            raise SwarmError(f"unknown ledger schema {state.get('schema')!r}",
                             fix=f"expected {SCHEMA}")
        state.setdefault("tasks", {})
        state.setdefault("leases", {})  # v0.16 ledgers predate leases
        return state

    def _save(self, state: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.tasks_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n",
                       encoding="utf-8")
        os.replace(tmp, self.tasks_path)

    def _last_event_hash(self) -> str:
        if not self.events_path.is_file():
            return "genesis"
        last = ""
        with self.events_path.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    last = line.rstrip("\n")
        return sha256_bytes(last.encode()) if last else "genesis"

    def _append_event(self, state: dict, kind: str, task_id,
                      payload: dict) -> dict:
        seq = state["next_seq"]
        state["next_seq"] = seq + 1
        event = {
            "seq": seq,
            "ts": _iso(_now()),
            "kind": kind,
            "task_id": task_id,
            "prev_hash": self._last_event_hash(),
            "payload": payload,
        }
        with self.events_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, sort_keys=True) + "\n")
        return event

    # ---------------------------------------------------------- tasks
    def add(self, title: str, contract: str | None = None,
            budget_tokens: int | None = None,
            budget_seconds: int | None = None,
            permissions: list[str] | None = None,
            acceptance: list[str] | None = None,
            evidence_required: list[str] | None = None,
            risk: str | None = None) -> dict:
        state = self._load()
        pinned = None
        if contract:
            if not Path(contract).is_file():
                raise SwarmError(f"contract not found: {contract}",
                                 fix="pass an existing contract markdown file")
            pinned = contract_hash(contract)
        base = _slug(title)
        task_id = base
        n = 2
        while task_id in state["tasks"]:
            task_id = f"{base}-{n}"
            n += 1
        task = {
            "id": task_id,
            "title": title,
            "status": "open",
            "contract": contract,
            "contract_hash": pinned,
            "budget": {"tokens": budget_tokens, "seconds": budget_seconds},
            "spend": {"tokens": 0, "seconds": 0},
            "permissions": permissions or [],
            "acceptance": acceptance or [],
            "evidence_required": evidence_required or [],
            "evidence": [],
            "risk": risk,
            "agent": None,
            "model": None,
            "attempts": 0,
            "failures": [],
            "created_at": _iso(_now()),
            "updated_at": _iso(_now()),
        }
        state["tasks"][task_id] = task
        event = self._append_event(state, "task.added", task_id, {
            "title": title, "contract": contract,
            "contract_hash": pinned, "budget": task["budget"],
            "risk": risk})
        self._save(state)
        return {"task": task, "event": event}

    def _get(self, state: dict, task_id: str) -> dict:
        task = state["tasks"].get(task_id)
        if task is None:
            known = ", ".join(sorted(state["tasks"])) or "(none)"
            raise SwarmError(f"unknown task {task_id!r}",
                             fix=f"known tasks: {known}; "
                                 "see: rattle-kit swarm list")
        return task

    def _transition(self, task: dict, target: str) -> None:
        if target not in _TRANSITIONS[task["status"]]:
            raise SwarmError(
                f"task {task['id']} is {task['status']}; "
                f"cannot move to {target}",
                fix="allowed: " + (", ".join(
                    sorted(_TRANSITIONS[task["status"]])) or "none (terminal)"))
        task["status"] = target
        task["updated_at"] = _iso(_now())

    @staticmethod
    def _check_contract_pin(task: dict) -> str | None:
        """Return a warning if the pinned contract changed on disk."""
        if task["contract"] and task["contract_hash"]:
            path = Path(task["contract"])
            if not path.is_file():
                return f"contract file missing: {task['contract']}"
            current = contract_hash(path)
            if current != task["contract_hash"]:
                return ("contract changed since pinning: "
                        f"pinned {task['contract_hash'][:12]}..., "
                        f"current {current[:12]}...; a worker must not "
                        "weaken its own spec, route this to contract review")
        return None

    def claim(self, task_id: str, agent: str, model: str | None = None) -> dict:
        state = self._load()
        task = self._get(state, task_id)
        warning = self._check_contract_pin(task)
        if warning:
            raise SwarmError(warning,
                             fix="restore the pinned contract or re-add "
                                 "the task against the approved contract")
        self._transition(task, "claimed")
        task["agent"] = agent
        task["model"] = model
        task["attempts"] += 1
        task["claimed_at"] = _iso(_now())
        event = self._append_event(state, "task.claimed", task_id, {
            "agent": agent, "model": model, "attempt": task["attempts"],
            "contract_hash": task["contract_hash"]})
        self._save(state)
        return {"task": task, "event": event}

    def complete(self, task_id: str, evidence: list[str] | None = None,
                 spend_tokens: int | None = None,
                 spend_seconds: int | None = None,
                 note: str | None = None) -> dict:
        state = self._load()
        task = self._get(state, task_id)
        warning = self._check_contract_pin(task)
        if warning:
            raise SwarmError(warning,
                             fix="completion against a changed contract "
                                 "is refused; contract review first")
        hashes = []
        for item in evidence or []:
            if Path(item).is_file():
                hashes.append({"ref": item,
                               "sha256": contract_hash(item)})
            elif re.fullmatch(r"[0-9a-f]{64}", item):
                hashes.append({"ref": None, "sha256": item})
            else:
                raise SwarmError(
                    f"evidence {item!r} is neither an existing file "
                    "nor a SHA-256 hex digest",
                    fix="pass evidence file paths or 64-char hex hashes")
        required = task["evidence_required"]
        if required and not hashes:
            raise SwarmError(
                f"task requires evidence ({', '.join(required)}); "
                "none supplied",
                fix="pass --evidence <file-or-sha256> (repeatable); "
                    "prose 'done' is not evidence")
        self._transition(task, "completed")
        task["evidence"] = hashes
        if spend_tokens is not None:
            task["spend"]["tokens"] += spend_tokens
        if spend_seconds is not None:
            task["spend"]["seconds"] += spend_seconds
        task["completed_at"] = _iso(_now())
        over = self._over_budget(task)
        event = self._append_event(state, "task.completed", task_id, {
            "agent": task["agent"], "model": task["model"],
            "evidence": hashes, "spend": task["spend"],
            "over_budget": over, "note": note})
        self._save(state)
        return {"task": task, "event": event, "over_budget": over}

    def fail(self, task_id: str, reason: str,
             counterexample: str | None = None,
             spend_tokens: int | None = None,
             spend_seconds: int | None = None) -> dict:
        state = self._load()
        task = self._get(state, task_id)
        self._transition(task, "failed")
        failure = {"reason": reason, "counterexample": counterexample,
                   "agent": task["agent"], "model": task["model"],
                   "attempt": task["attempts"], "ts": _iso(_now())}
        task["failures"].append(failure)
        if spend_tokens is not None:
            task["spend"]["tokens"] += spend_tokens
        if spend_seconds is not None:
            task["spend"]["seconds"] += spend_seconds
        over = self._over_budget(task)
        event = self._append_event(state, "task.failed", task_id, {
            **failure, "spend": task["spend"], "over_budget": over})
        self._save(state)
        return {"task": task, "event": event, "over_budget": over}

    @staticmethod
    def _over_budget(task: dict) -> list[str]:
        over = []
        for dim in ("tokens", "seconds"):
            budget = task["budget"].get(dim)
            if budget is not None and task["spend"][dim] > budget:
                over.append(f"{dim}: spent {task['spend'][dim]} "
                            f"> budget {budget}")
        return over

    def list_tasks(self, status: str | None = None) -> dict:
        state = self._load()
        tasks = [t for t in state["tasks"].values()
                 if status is None or t["status"] == status]
        tasks.sort(key=lambda t: t["created_at"])
        summary = {s: sum(1 for t in state["tasks"].values()
                          if t["status"] == s) for s in STATUSES}
        return {"ledger": str(self.dir), "summary": summary,
                "tasks": tasks, "limits": LIMITS}

    def events(self, since: int = 0, kind: str | None = None,
               task_id: str | None = None) -> dict:
        self._load()
        out = []
        if self.events_path.is_file():
            for line in self.events_path.read_text(
                    encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                event = json.loads(line)
                if event["seq"] <= since:
                    continue
                if kind and event["kind"] != kind:
                    continue
                if task_id and event["task_id"] != task_id:
                    continue
                out.append(event)
        return {"ledger": str(self.dir), "since": since,
                "count": len(out), "events": out, "limits": LIMITS}

    def verify(self) -> dict:
        """Recompute the event hash chain; report any tampering."""
        self._load()
        problems = []
        prev = "genesis"
        count = 0
        if self.events_path.is_file():
            for lineno, line in enumerate(
                    self.events_path.read_text(encoding="utf-8")
                    .splitlines(), 1):
                if not line.strip():
                    continue
                count += 1
                try:
                    event = json.loads(line)
                except ValueError:
                    problems.append(f"line {lineno}: not JSON")
                    continue
                if event.get("prev_hash") != prev:
                    problems.append(
                        f"line {lineno} (seq {event.get('seq')}): "
                        "prev_hash mismatch, history edited or reordered")
                prev = sha256_bytes(line.encode())
        return {"ledger": str(self.dir), "events_checked": count,
                "ok": not problems, "problems": problems,
                "limits": LIMITS}

    # ---------------------------------------------------------- route
    def route(self, task_id: str | None = None,
              description: str | None = None) -> dict:
        """Recommend a model tier by risk/complexity, with budget.

        Reuses the classify-route heuristic and adds harness tiers:
        solver/local-tool, small, standard, frontier, human. The
        decision is logged as an event when tied to a ledger task,
        so predicted vs actual tier can be calibrated later.
        """
        task = None
        text = description or ""
        if task_id:
            state = self._load()
            task = self._get(state, task_id)
            text = task["title"]
            if task["contract"] and Path(task["contract"]).is_file():
                text += " " + Path(task["contract"]).read_text(
                    encoding="utf-8", errors="replace")[:4000]
        if not text.strip():
            raise SwarmError("nothing to route",
                             fix="pass a task id or --task 'description'")
        base = classify_route(text)
        tier_map = {"local-tool": "local-tool", "small-model": "small",
                    "large-model": "frontier",
                    "human-review": "human"}
        tier = tier_map[base["tier"]]
        reasons = list(base["reasons"])
        risk = (task or {}).get("risk")
        if risk in ("high", "critical") and tier in ("local-tool", "small"):
            tier = "standard"
            reasons.append(f"task risk={risk}: floor raised to standard")
        if task and task["attempts"] >= 2 and tier in ("small", "standard"):
            tier = "frontier" if tier == "standard" else "standard"
            reasons.append(
                f"{task['attempts']} prior attempts: escalate one tier, "
                "carry the failure evidence, do not restart")
        budgets = {  # heuristic envelopes, calibrate from events
            "local-tool": {"tokens": 0, "seconds": 120},
            "small": {"tokens": 20000, "seconds": 600},
            "standard": {"tokens": 80000, "seconds": 1800},
            "frontier": {"tokens": 250000, "seconds": 3600},
            "human": {"tokens": 0, "seconds": 0},
        }
        result = {
            "task_id": task_id,
            "tier": tier,
            "reasons": reasons,
            "scores": base["scores"],
            "evidence": base["evidence"],
            "budget_estimate": budgets[tier],
            "escalate_on": ("failure packet with counterexample, or "
                            "budget exhausted; escalate one tier with "
                            "evidence bundle attached"),
            "limits": LIMITS,
        }
        if task_id:
            state = self._load()
            event = self._append_event(state, "task.routed", task_id, {
                "tier": tier, "budget_estimate": budgets[tier],
                "scores": base["scores"]})
            self._save(state)
            result["event"] = event
        return result

    # ---------------------------------------------------------- handoff
    def handoff(self, task_id: str, max_contract_chars: int = 6000) -> dict:
        """Self-contained agent brief generated from ledger state."""
        state = self._load()
        task = self._get(state, task_id)
        contract_text = None
        warning = self._check_contract_pin(task)
        if task["contract"] and Path(task["contract"]).is_file():
            raw = Path(task["contract"]).read_text(
                encoding="utf-8", errors="replace")
            contract_text = raw[:max_contract_chars]
            if len(raw) > max_contract_chars:
                contract_text += ("\n\n[contract truncated at "
                                  f"{max_contract_chars} chars; full text "
                                  f"at {task['contract']}]")
        route = self.route(task_id=task_id)
        lines = [
            f"# Handoff: {task['title']}",
            "",
            f"- Task: `{task['id']}` (status {task['status']}, "
            f"attempt {task['attempts'] + (0 if task['status'] == 'claimed' else 1)})",
            f"- Recommended tier: {route['tier']} "
            f"({'; '.join(route['reasons'])})",
            f"- Budget: tokens={task['budget']['tokens']}, "
            f"seconds={task['budget']['seconds']} "
            f"(estimate {route['budget_estimate']})",
            f"- Spend so far: {task['spend']}",
        ]
        if task["contract"]:
            lines.append(f"- Contract: `{task['contract']}` "
                         f"pinned sha256:{(task['contract_hash'] or '')[:16]}... "
                         "(do not edit the contract; dispute it with a "
                         "counterexample instead)")
        if warning:
            lines.append(f"- WARNING: {warning}")
        lines += ["", "## Permissions",
                  *(f"- {p}" for p in task["permissions"] or
                    ["- none declared: read-only until the harness grants more"]),
                  "", "## Acceptance checks",
                  *(f"- {a}" for a in task["acceptance"] or
                    ["- rattle-kit gate --json passes",
                     "- rattle-kit lint on the contract is clean"]),
                  "", "## Evidence required to complete",
                  *(f"- {e}" for e in task["evidence_required"] or
                    ["- evidence file or SHA-256 hash via "
                     "`swarm complete --evidence ...`"]),
                  "- Prose 'done' is not completion; the ledger transition is."]
        if task["failures"]:
            lines += ["", "## Prior failures (do not repeat these)"]
            for failure in task["failures"]:
                lines.append(f"- attempt {failure['attempt']} "
                             f"({failure['model'] or failure['agent']}): "
                             f"{failure['reason']}"
                             + (f" counterexample: {failure['counterexample']}"
                                if failure["counterexample"] else ""))
        if contract_text:
            lines += ["", "## Contract slice", "", contract_text]
        lines += ["", "## Finish",
                  f"- Claim: `rattle-kit swarm claim {task['id']} "
                  "--agent <you> --model <model>`",
                  f"- Complete: `rattle-kit swarm complete {task['id']} "
                  "--evidence <file-or-sha256> --spend-tokens <n>`",
                  f"- Fail honestly: `rattle-kit swarm fail {task['id']} "
                  "--reason <why> --counterexample <witness>`"]
        brief = "\n".join(lines) + "\n"
        return {"task_id": task_id, "tier": route["tier"],
                "brief": brief, "warning": warning, "limits": LIMITS}


    # --------------------------------------------------- capability leases
    # A lease is an attenuated, expiring capability grant for one
    # worker: scope strings like "fs:read:contracts/*", "net:none",
    # "tool:gate". The token is shown once at issue; only its
    # SHA-256 is stored, so reading the ledger never yields a usable
    # token. Honest limit: a lease is checked by cooperating tools
    # (swarm lease check); it is not an OS sandbox by itself.

    @staticmethod
    def _public_lease(lease: dict, now: float | None = None) -> dict:
        now = _now() if now is None else now
        return {
            "id": lease["id"], "subject": lease["subject"],
            "task_id": lease["task_id"], "scope": lease["scope"],
            "issued_at": lease["issued_at"],
            "expires_at": lease["expires_at"],
            "revoked": lease["revoked"],
            "expired": now >= lease["expires_at_unix"],
            "active": not lease["revoked"]
                      and now < lease["expires_at_unix"],
        }

    @staticmethod
    def _scope_grants(granted: str, required: str) -> bool:
        return granted == required or fnmatch.fnmatchcase(required, granted)

    def lease_issue(self, scope: list[str], subject: str,
                    task_id: str | None = None,
                    ttl_seconds: int = 3600) -> dict:
        if not scope:
            raise SwarmError("lease needs at least one --scope",
                             fix="e.g. --scope fs:read:contracts/* "
                                 "--scope tool:gate (repeatable)")
        if not subject:
            raise SwarmError("lease needs a --subject (agent/worker id)")
        if ttl_seconds < 1 or ttl_seconds > 7 * 24 * 3600:
            raise SwarmError("ttl must be 1 second to 7 days",
                             fix="short leases, reissue; never standing "
                                 "capability")
        state = self._load()
        if task_id:
            self._get(state, task_id)
        now = _now()
        token = "rkl_" + secrets.token_urlsafe(32)
        lease_id = "lease-" + secrets.token_hex(6)
        while lease_id in state["leases"]:
            lease_id = "lease-" + secrets.token_hex(6)
        lease = {
            "id": lease_id, "subject": subject, "task_id": task_id,
            "scope": sorted(set(scope)),
            "token_sha256": sha256_bytes(token.encode()),
            "issued_at": _iso(now), "expires_at": _iso(now + ttl_seconds),
            "expires_at_unix": now + ttl_seconds,
            "revoked": False, "revoked_at": None,
        }
        state["leases"][lease_id] = lease
        event = self._append_event(state, "lease.issued", task_id, {
            "lease_id": lease_id, "subject": subject,
            "scope": lease["scope"], "expires_at": lease["expires_at"]})
        self._save(state)
        return {"lease": self._public_lease(lease, now),
                "token": token,
                "token_note": "shown once; only its SHA-256 is stored; "
                              "pass it to tools via environment, "
                              "never commit it",
                "event": event, "limits": LIMITS}

    def lease_check(self, token: str, required_scope: str | None = None,
                    task_id: str | None = None) -> dict:
        if not token:
            raise SwarmError("no lease token supplied",
                             fix="pass --token-env NAME holding the "
                                 "token from lease issue")
        state = self._load()
        digest = sha256_bytes(token.encode())
        lease = next((entry for entry in state["leases"].values()
                      if secrets.compare_digest(
                          entry["token_sha256"], digest)), None)
        if lease is None:
            return {"ok": False, "active": False,
                    "problems": ["unknown lease token"],
                    "lease": None, "limits": LIMITS}
        public = self._public_lease(lease)
        problems = []
        if lease["revoked"]:
            problems.append(f"lease {lease['id']} was revoked")
        if public["expired"]:
            problems.append(f"lease {lease['id']} expired at "
                            f"{lease['expires_at']}")
        if task_id and lease["task_id"] not in (None, task_id):
            problems.append(f"lease is bound to task "
                            f"{lease['task_id']}, not {task_id}")
        if required_scope and not any(
                self._scope_grants(granted, required_scope)
                for granted in lease["scope"]):
            problems.append(
                f"scope {required_scope!r} not granted; lease grants "
                f"{', '.join(lease['scope'])}")
        return {"ok": not problems, "active": public["active"],
                "problems": problems, "lease": public,
                "required_scope": required_scope, "limits": LIMITS}

    def lease_revoke(self, lease_id: str) -> dict:
        state = self._load()
        lease = state["leases"].get(lease_id)
        if lease is None:
            known = ", ".join(sorted(state["leases"])) or "(none)"
            raise SwarmError(f"unknown lease {lease_id!r}",
                             fix=f"known leases: {known}; "
                                 "see: rattle-kit swarm lease list")
        already = lease["revoked"]
        lease["revoked"] = True
        lease["revoked_at"] = _iso(_now())
        event = self._append_event(state, "lease.revoked",
                                   lease["task_id"],
                                   {"lease_id": lease_id,
                                    "subject": lease["subject"],
                                    "already_revoked": already})
        self._save(state)
        return {"ok": True, "lease": self._public_lease(lease),
                "already_revoked": already, "event": event,
                "limits": LIMITS}

    def lease_list(self, task_id: str | None = None) -> dict:
        state = self._load()
        leases = [self._public_lease(entry)
                  for entry in state["leases"].values()
                  if task_id is None or entry["task_id"] == task_id]
        leases.sort(key=lambda entry: entry["issued_at"])
        return {"ledger": str(self.dir), "count": len(leases),
                "leases": leases, "limits": LIMITS}
