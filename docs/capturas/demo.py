#!/usr/bin/env python3
"""Demo de ClawGraph con datos inventados, para hacer las capturas del README.

Monta en una carpeta temporal todo lo que lee el servidor y lo arranca de verdad, aislado del resto del equipo:
  - una «.claude» falsa (--root) con cinco sesiones y sus transcripts en inglés: prompts, respuestas, herramientas,
    un subagente, una pregunta pendiente y mensajes entre sesiones (las flechas del grafo);
  - repos git reales con su remoto en GitHub (inventado), su rama y ficheros cambiados (el contador «± N»);
  - un «gh» falso, primero en el PATH del servidor, que devuelve PRs inventadas (vista PRs y línea de PR de las tarjetas);
  - los datos de la vista «Equipo» ya recogidos (cuatro personas inventadas) y su configuración;
  - XDG_CONFIG_HOME, XDG_CACHE_HOME y TMUX_TMPDIR propios: no ve tus sesiones ni toca tu ~/.config/clawgraph.

Uso: python3 docs/capturas/demo.py [--port 8767] [--dir carpeta]. Ctrl+C lo para y borra la carpeta (salvo con --dir).
Nada sale a la red: el «gh» falso no llama a GitHub. Las fechas son relativas a ahora, para que todo sea «de hoy».
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, APP)
import build_team_activity as bta  # noqa: E402  (build_streams: la misma agrupación que los datos reales)

NOW = time.time()
MODEL = "claude-opus-5-5"


def iso(min_ago):
    return datetime.fromtimestamp(NOW - min_ago * 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def ms(min_ago):
    return int((NOW - min_ago * 60) * 1000)


def local(days_ago=0, hour=None, minute=0):
    d = datetime.now() - timedelta(days=days_ago)
    if hour is not None:
        d = d.replace(hour=hour, minute=minute)
    return d.strftime("%Y-%m-%dT%H:%M")


# ---------------------------------------------------------------- sesiones
# name, repo, rama, estado, contexto usado (tokens), coste, ficheros cambiados
SESSIONS = [
    ("payments-api", "acme/payments-api", "feature/PAY-142-partial-refunds", "busy", 412_000, 6.84,
     {"src/refunds/service.py": "modified", "src/refunds/models.py": "modified", "tests/test_refunds.py": "new", "src/api/routes.py": "modified"}),
    ("checkout-web", "acme/checkout-web", "feature/PAY-142-refund-ui", "idle", 268_000, 3.12,
     {"src/components/RefundDialog.tsx": "new", "src/api/refunds.ts": "modified"}),
    ("code-reviewer", "acme/payments-api", "main", "busy", 154_000, 1.47, {}),
    ("platform-infra", "acme/platform-infra", "chore/INF-77-staging-replica", "waiting", 721_000, 9.30,
     {"terraform/staging/db.tf": "modified"}),
    ("dev-portal", "acme/dev-portal", "docs/PAY-142-refunds-guide", "idle", 96_000, 0.88,
     {"docs/payments/refunds.md": "new"}),
]
SID = {name: str(uuid.uuid5(uuid.NAMESPACE_URL, "clawgraph-demo/" + name)) for name, *_ in SESSIONS}


class T:
    """Escribe un transcript con el formato de Claude Code (solo lo que lee el servidor)."""

    def __init__(self, name, cwd, branch):
        self.name, self.cwd, self.branch, self.lines, self.n = name, cwd, branch, [], 0

    def _id(self, p="toolu_"):
        self.n += 1
        return f"{p}{uuid.uuid5(uuid.NAMESPACE_URL, f'{self.name}/{self.n}').hex[:24]}"

    def rec(self, typ, min_ago, **kw):
        self.lines.append({"type": typ, "timestamp": iso(min_ago), "cwd": self.cwd, "gitBranch": self.branch,
                           "sessionId": SID[self.name], **kw})

    def prompt(self, m, text):
        self.rec("user", m, origin={"kind": "human"}, message={"role": "user", "content": text})

    def say(self, m, text, used, out=900):
        self.rec("assistant", m, message={"id": self._id("msg_"), "role": "assistant", "model": MODEL,
                                         "usage": {"input_tokens": 6, "cache_read_input_tokens": used - 6, "output_tokens": out},
                                         "content": [{"type": "text", "text": text}]})

    def tool(self, m, name, inp, used, result="ok", error=False, done=True):
        tid = self._id()
        self.rec("assistant", m, message={"id": self._id("msg_"), "role": "assistant", "model": MODEL,
                                         "usage": {"input_tokens": 4, "cache_read_input_tokens": used - 4, "output_tokens": 180},
                                         "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]})
        if done:
            self.rec("user", m - 0.2, message={"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": tid, "content": result, "is_error": error}]})
        return tid

    def send(self, m, to, summary, text, used):
        self.tool(m, "SendMessage", {"to": to, "summary": summary, "message": text}, used,
                  result='{"success":true}')

    def recv(self, m, frm, text):
        self.rec("user", m, origin={"kind": "peer", "from": frm, "name": frm, "body": text},
                 message={"role": "user", "content": text})

    def turn(self, m, dur_min):
        self.lines.append({"type": "system", "subtype": "turn_duration", "timestamp": iso(m), "durationMs": int(dur_min * 60000)})

    def meta(self, effort, cost):
        self.lines.insert(0, {"type": "api-request", "querySource": "repl_main_thread",
                              "params": {"model": MODEL, "output_config": {"effort": effort}}})
        self.lines.append({"type": "cost-state", "totalCostUSD": cost})


# Mensajes entre sesiones: (minutos atrás, de, a, resumen, texto). Cada uno va como SendMessage en el emisor y como
# mensaje «peer» en el receptor, con el mismo texto (así los empareja el visor).
MESSAGES = [
    (95, "payments-api", "checkout-web", "Refund API contract ready",
     "The partial refunds endpoint is ready on `feature/PAY-142-partial-refunds`:\n\n`POST /v2/payments/{id}/refunds` with `{ amount, reason }`. It returns `202` and the refund in `pending` state. Amounts are in minor units, and the total refunded can't exceed the captured amount (`422 REFUND_EXCEEDS_CAPTURE`)."),
    (88, "checkout-web", "payments-api", "Question about refund states",
     "Thanks! The dialog needs to show progress: which states can a refund go through, and is there a webhook when it settles?"),
    (84, "payments-api", "checkout-web", "Refund states",
     "`pending` → `succeeded` or `failed`. You get a `refund.updated` webhook on every change; poll `GET /v2/refunds/{id}` only as a fallback."),
    (61, "checkout-web", "payments-api", "UI done, testing against staging",
     "Refund dialog is done and wired to the new endpoint. Testing against staging now."),
    (52, "payments-api", "code-reviewer", "Please review PAY-142",
     "Can you review PR #318 (partial refunds)? Focus on the rounding in `split_amount()` and the idempotency key handling."),
    (31, "code-reviewer", "payments-api", "Review: two issues",
     "Reviewed #318. Two things:\n\n1. `split_amount()` rounds each part separately, so 3 × 33.33 loses a cent. Allocate the remainder to the last part.\n2. The idempotency key is per request, not per refund: a retry after a timeout creates a second refund."),
    (24, "payments-api", "code-reviewer", "Both fixed",
     "Fixed both in a7c19e2: remainder goes to the last part, and the key is now derived from `(payment_id, client_ref)`. Tests added."),
    (12, "code-reviewer", "payments-api", "Approved",
     "Looks good now. Approved on GitHub, and all checks are green."),
    (40, "platform-infra", "payments-api", "Staging DB replica",
     "Heads up: I'm adding a read replica to the staging payments DB. Expect a short failover window in the next hour."),
    (20, "checkout-web", "dev-portal", "Docs for refunds",
     "Could you add a \"Partial refunds\" page to the developer portal? The API contract is in the PR description of acme/payments-api#318."),
    (8, "dev-portal", "checkout-web", "Draft is up",
     "Draft is up on `docs/PAY-142-refunds-guide`: request/response examples, the three states and the webhook payload."),
]


def build_transcripts():
    tr = {}
    for name, repo, branch, *_ in SESSIONS:
        tr[name] = T(name, None, branch)
    return tr


def write_demo(base, pane=None):
    root = os.path.join(base, "claude")
    repos = os.path.join(base, "repos")
    os.makedirs(os.path.join(root, "sessions"))
    os.makedirs(repos)
    tr = build_transcripts()
    cwds = {}
    for name, repo, branch, status, used, cost, changes in SESSIONS:
        cwd = os.path.join(repos, name)
        cwds[name] = cwd
        tr[name].cwd = cwd
        make_repo(cwd, repo, branch, changes)

    used = {name: u for name, _, _, _, u, *_ in SESSIONS}

    # --- payments-api: la conversación que se ve en el panel
    a = tr["payments-api"]
    a.prompt(120, "Add partial refunds to the payments API (PAY-142). Several refunds per payment, never more than what was captured, and make retries safe.")
    a.say(119, "I'll start by looking at how refunds work today.", used["payments-api"] - 300_000)
    a.tool(118.5, "Grep", {"pattern": "def refund", "path": "src"}, used["payments-api"] - 290_000, "src/refunds/service.py:42: def refund(payment, reason):")
    a.tool(118, "Read", {"file_path": "src/refunds/service.py"}, used["payments-api"] - 280_000, "(file contents)")
    a.say(116, "Refunds are all-or-nothing today: `refund()` reverses the whole capture in one call. Plan:\n\n"
               "| Step | Change |\n|---|---|\n| 1 | `Refund` model with `amount`, `state` and `client_ref` |\n"
               "| 2 | `POST /v2/payments/{id}/refunds` with a cap on the captured amount |\n"
               "| 3 | Idempotency on `(payment_id, client_ref)` |\n| 4 | `refund.updated` webhook |\n\n"
               "I'll also ask a subagent to look for edge cases in the existing tests.", used["payments-api"] - 270_000)
    a.tool(115, "Agent", {"subagent_type": "Explore", "description": "Find refund edge cases in tests",
                          "prompt": "List the refund and capture edge cases covered (and not covered) by tests/.", "run_in_background": True},
           used["payments-api"] - 260_000, "Async agent launched successfully. agentId: a3f9c1e7b2d4")
    a.tool(110, "Edit", {"file_path": "src/refunds/models.py"}, used["payments-api"] - 230_000)
    a.tool(105, "Edit", {"file_path": "src/refunds/service.py"}, used["payments-api"] - 200_000)
    a.tool(100, "Write", {"file_path": "tests/test_refunds.py"}, used["payments-api"] - 180_000)
    a.turn(96, 24)
    for m, frm, to, summ, text in MESSAGES:
        if frm == "payments-api":
            a.send(m, to, summ, text, used["payments-api"] - int(m * 1000))
        if to == "payments-api":
            a.recv(m - 0.3, frm, text)
    a.tool(23, "Edit", {"file_path": "src/refunds/service.py"}, used["payments-api"] - 20_000)
    a.say(14, "Both review comments are fixed and the unit tests pass (**48 passed**). Running the integration suite before marking the PR ready.", used["payments-api"] - 8_000)
    a.tool(2, "Bash", {"command": "pytest tests/integration -k refunds", "description": "Run refund integration tests"},
           used["payments-api"], done=False)
    a.meta("high", 6.84)

    # --- el resto
    w = tr["checkout-web"]
    w.prompt(100, "Build the refund dialog for the order page (PAY-142). Wait for the API contract from payments-api.")
    w.say(98, "I'll wait for the contract and scaffold the dialog meanwhile.", used["checkout-web"] - 60_000)
    w.tool(97, "Write", {"file_path": "src/components/RefundDialog.tsx"}, used["checkout-web"] - 50_000)
    for m, frm, to, summ, text in MESSAGES:
        if frm == "checkout-web":
            w.send(m, to, summ, text, used["checkout-web"] - int(m * 500))
        if to == "checkout-web":
            w.recv(m - 0.3, frm, text)
    w.say(7, "The refund dialog is done: amount input with the remaining refundable amount, reason, and live state updates from the webhook.", used["checkout-web"])
    w.turn(6, 18)
    w.meta("medium", 3.12)

    r = tr["code-reviewer"]
    r.prompt(55, "You review PRs for the payments team. Wait for requests from other sessions.")
    for m, frm, to, summ, text in MESSAGES:
        if frm == "code-reviewer":
            r.send(m, to, summ, text, used["code-reviewer"] - int(m * 400))
        if to == "code-reviewer":
            r.recv(m - 0.3, frm, text)
    r.tool(30, "Bash", {"command": "gh pr diff 318 -R acme/payments-api"}, used["code-reviewer"] - 30_000, "(diff)")
    r.tool(1, "Bash", {"command": "gh pr checks 318 --watch"}, used["code-reviewer"], done=False)
    r.meta("high", 1.47)

    i = tr["platform-infra"]
    i.prompt(70, "Add a read replica to the staging payments database (INF-77).")
    i.tool(66, "Edit", {"file_path": "terraform/staging/db.tf"}, used["platform-infra"] - 40_000)
    i.turn(60, 11)
    for m, frm, to, summ, text in MESSAGES:
        if frm == "platform-infra":
            i.send(m, to, summ, text, used["platform-infra"] - 30_000)
    i.tool(5, "Bash", {"command": "terraform plan -out=staging.tfplan", "description": "Plan the staging change"},
           used["platform-infra"] - 5_000, "Plan: 1 to add, 1 to change, 0 to destroy.")
    i.tool(3, "AskUserQuestion", {"questions": [{"question": "The plan restarts the primary for about 40 s. When should I apply it?",
                                                 "header": "Apply", "multiSelect": False,
                                                 "options": [{"label": "Apply now", "description": "Short failover window on staging"},
                                                             {"label": "Tonight at 22:00", "description": "Schedule it for the maintenance window"},
                                                             {"label": "Don't apply", "description": "Leave the plan for review"}]}]},
           used["platform-infra"], done=False)
    i.meta("max", 9.30)

    d = tr["dev-portal"]
    d.prompt(30, "Keep the developer portal docs up to date with the payments team.")
    for m, frm, to, summ, text in MESSAGES:
        if frm == "dev-portal":
            d.send(m, to, summ, text, used["dev-portal"] - 2_000)
        if to == "dev-portal":
            d.recv(m - 0.3, frm, text)
    d.tool(15, "Write", {"file_path": "docs/payments/refunds.md"}, used["dev-portal"] - 5_000)
    d.say(9, "The **Partial refunds** guide is drafted with examples for each state.", used["dev-portal"])
    d.turn(8, 6)
    d.meta("medium", 0.88)

    # ficheros: registro de cada sesión y su transcript
    start = {"payments-api": 125, "checkout-web": 105, "code-reviewer": 58, "platform-infra": 75, "dev-portal": 35}
    since = {"busy": 2, "idle": 6, "waiting": 3}
    for name, repo, branch, status, *_ in SESSIONS:
        sid = SID[name]
        proj = os.path.join(root, "projects", "-demo-" + name)
        os.makedirs(proj, exist_ok=True)
        with open(os.path.join(proj, sid + ".jsonl"), "w", encoding="utf-8") as f:
            for line in tr[name].lines:
                f.write(json.dumps(line, separators=(",", ":")) + "\n")
        info = {"sessionId": sid, "name": name, "cwd": cwds[name], "status": status, "startedAt": ms(start[name]),
                "statusUpdatedAt": ms(since[status]), "entrypoint": "cli", "kind": "interactive"}
        if status == "waiting":
            info["waitingFor"] = "question"
        if pane:  # dentro de tmux: el visor la empareja con su panel por el PID
            info["pid"] = pane(name, cwds[name])
        with open(os.path.join(root, "sessions", sid + ".json"), "w", encoding="utf-8") as f:
            json.dump(info, f)
    # el subagente de payments-api, trabajando
    sub = os.path.join(root, "projects", "-demo-payments-api", SID["payments-api"], "subagents")
    os.makedirs(sub)
    with open(os.path.join(sub, "agent-a3f9c1e7b2d4.jsonl"), "w", encoding="utf-8") as f:
        for k, (tool, inp) in enumerate([("Grep", {"pattern": "refund", "path": "tests"}),
                                          ("Read", {"file_path": "tests/test_capture.py"})]):
            f.write(json.dumps({"type": "assistant", "timestamp": iso(3 - k), "isSidechain": True, "agentId": "a3f9c1e7b2d4",
                                "message": {"role": "assistant", "model": MODEL, "content": [
                                    {"type": "tool_use", "id": f"toolu_sub{k}", "name": tool, "input": inp}]}}) + "\n")
    with open(os.path.join(sub, "agent-a3f9c1e7b2d4.meta.json"), "w", encoding="utf-8") as f:
        json.dump({"agentType": "Explore", "toolUseId": None, "requestShape": "background"}, f)
    return root, cwds


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=Demo", "-c", "user.email=demo@example.com", "-c", "commit.gpgsign=false", *args],
                   cwd=cwd, check=True, capture_output=True)


def make_repo(cwd, repo, branch, changes):
    os.makedirs(cwd)
    git(cwd, "init", "-q", "-b", "main")
    git(cwd, "remote", "add", "origin", f"git@github.com:{repo}.git")
    for path in list(changes) + ["README.md"]:
        if changes.get(path) == "new":
            continue
        p = os.path.join(cwd, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write("# demo\n" * 20)
    git(cwd, "add", "-A")
    git(cwd, "commit", "-q", "-m", "Initial commit")
    if branch != "main":
        git(cwd, "checkout", "-q", "-b", branch)
    for k, (path, kind) in enumerate(changes.items()):
        p = os.path.join(cwd, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a" if kind == "modified" else "w", encoding="utf-8") as f:
            f.write("".join(f"line {n}\n" for n in range(12 + 9 * k)))


# ---------------------------------------------------------------- pantallas (tmux)
# Cada sesión corre en un panel de un tmux propio de la demo que solo muestra una pantalla fija de Claude Code: así
# el visor la trata como una sesión en tmux (caja para escribir, vista Terminal) y lee de ella la línea de estado y,
# en la que espera, la pregunta con sus opciones. Lo que se le «escriba» desde el visor no va a ninguna parte.
BOX = "╭" + "─" * 96 + "╮\n│ > " + " " * 92 + " │\n╰" + "─" * 96 + "╯\n  ? for shortcuts\n"
SCREENS = {
    "payments-api": "● Both review comments are fixed and the unit tests pass (48 passed).\n  Running the integration suite\n  before marking the PR ready.\n\n● Bash(pytest tests/integration -k refunds)\n  ⎿  Running…\n\n✻ Running refund integration tests… (2m 41s · ↓ 4.9k tokens)\n\n" + BOX,
    "code-reviewer": "● Bash(gh pr checks 318 --watch)\n  ⎿  lint         pass\n     unit         pass\n     integration  pending\n\n✶ Watching CI… (1m 12s · ↓ 1.1k tokens)\n\n" + BOX,
    "platform-infra": "● Bash(terraform plan -out=staging.tfplan)\n  ⎿  Plan: 1 to add, 1 to change, 0 to destroy.\n\n"
                      "─" * 98 + "\n ☐ Apply\n\nThe plan restarts the primary for about 40 s. When should I apply it?\n\n"
                      "❯ 1. Apply now\n     Short failover window on staging\n  2. Tonight at 22:00\n     Schedule it for the maintenance window\n"
                      "  3. Don't apply\n     Leave the plan for review\n  4. Type something.\n\nEnter to select · ↑/↓ to navigate · Esc to cancel\n",
    "checkout-web": "● The refund dialog is done: amount input with the remaining refundable\n  amount, reason, and live state updates from the webhook.\n\n" + BOX,
    "dev-portal": "● The Partial refunds guide is drafted with examples for each state.\n\n" + BOX,
}


def tmux(env, *args):
    return subprocess.run(["tmux", "-L", "clawgraph", *args], env=env, capture_output=True, text=True, check=True).stdout.strip()


def pane_maker(base, env):
    def pane(name, cwd):
        screen = os.path.join(base, f"screen-{name}.txt")
        with open(screen, "w", encoding="utf-8") as f:
            f.write(SCREENS[name])
        tmux(env, "new-session", "-d", "-s", name, "-x", "100", "-y", "34", "-c", cwd,
             f"clear; cat '{screen}'; printf '\\033[?25l'; exec sleep 1000000")
        return int(tmux(env, "display-message", "-p", "-t", name, "#{pane_pid}"))
    return pane


# ---------------------------------------------------------------- PRs (el «gh» falso)
def check(name, ok=True, pending=False):
    if pending:
        return {"__typename": "CheckRun", "name": name, "status": "IN_PROGRESS", "conclusion": ""}
    return {"__typename": "CheckRun", "name": name, "status": "COMPLETED", "conclusion": "SUCCESS" if ok else "FAILURE"}


def pr(number, title, author, head, base, review, state, checks, add, dele, files, hours, labels=(), draft=False):
    return {"number": number, "title": title, "url": f"https://github.com/acme/x/pull/{number}", "author": {"login": author},
            "headRefName": head, "baseRefName": base, "headRefOid": uuid.uuid5(uuid.NAMESPACE_URL, f"pr{number}").hex + "00000000",
            "isDraft": draft, "reviewDecision": review, "mergeable": "MERGEABLE" if state != "DIRTY" else "CONFLICTING",
            "mergeStateStatus": state, "statusCheckRollup": checks, "updatedAt": iso(hours * 20), "createdAt": iso(hours * 60),
            "labels": [{"name": l} for l in labels], "additions": add, "deletions": dele, "changedFiles": files}


PRS = {
    "acme/payments-api": [
        pr(318, "PAY-142 Partial refunds", "maya-chen", "feature/PAY-142-partial-refunds", "main", "APPROVED", "CLEAN",
           [check("lint"), check("unit"), check("integration")], 642, 88, 14, 6, ["payments", "feature"]),
        pr(315, "PAY-139 Retry webhooks with backoff", "leo-park", "feature/PAY-139-webhook-retries", "main", "CHANGES_REQUESTED", "BLOCKED",
           [check("lint"), check("unit", ok=False), check("integration")], 210, 41, 6, 30, ["payments"]),
        pr(311, "Bump fastapi to 0.135", "renovate[bot]", "renovate/fastapi-0.x", "main", "APPROVED", "CLEAN",
           [check("lint"), check("unit"), check("integration")], 4, 4, 2, 50, ["dependencies"]),
    ],
    "acme/checkout-web": [
        pr(902, "PAY-142 Refund dialog on the order page", "maya-chen", "feature/PAY-142-refund-ui", "main", "REVIEW_REQUIRED", "BLOCKED",
           [check("build"), check("e2e", pending=True)], 388, 22, 9, 3, ["ui"]),
        pr(897, "CHK-88 Remember the last payment method", "sara-iqbal", "feature/CHK-88-last-method", "main", "APPROVED", "CLEAN",
           [check("build"), check("e2e")], 120, 15, 4, 20),
    ],
    "acme/platform-infra": [
        pr(77, "INF-77 Staging read replica for payments", "tom-weber", "chore/INF-77-staging-replica", "main", "", "BLOCKED",
           [check("terraform plan")], 34, 2, 1, 2, ["infra"], draft=True),
    ],
    "acme/dev-portal": [],
}
REPO_SETTINGS = {"mergeCommitAllowed": False, "squashMergeAllowed": True, "rebaseMergeAllowed": True,
                 "deleteBranchOnMerge": True, "viewerPermission": "WRITE", "defaultBranchRef": {"name": "main"}}

FAKE_GH = '''#!/usr/bin/env python3
# «gh» falso de la demo de ClawGraph: solo «pr list -R repo» y «repo view repo»; nada sale a la red.
import json, sys
d = json.load(open(%r, encoding="utf-8"))
a = sys.argv[1:]
if a[:2] == ["pr", "list"] and "-R" in a:
    repo = a[a.index("-R") + 1]
    prs = d["prs"].get(repo, [])
    for p in prs:
        p["url"] = p["url"].replace("acme/x", repo)
    print(json.dumps(prs)); sys.exit(0)
if a[:2] == ["repo", "view"]:
    print(json.dumps(d["settings"])); sys.exit(0)
sys.stderr.write("gh (demo): no disponible\\n"); sys.exit(1)
'''


# ---------------------------------------------------------------- Equipo
def team_data():
    days = 14
    window = [(datetime.now().date() - timedelta(days=days - 1 - i)).isoformat() for i in range(days)]

    def person(login, name, commits, prs_open, prs_done, reviews, pending, last):
        for c in commits:
            c["tickets"] = bta.tickets_of(c.get("branch"), c["msg"])
            c["url"] = "https://github.com/" + c["repo"] + "/commit/0"
        dm = {d: {"c": 0, "p": 0, "r": 0} for d in window}
        for c in commits:
            if c["date"][:10] in dm:
                dm[c["date"][:10]]["c"] += 1
        for x in prs_open + prs_done:
            for f in ("created", "merged"):
                if x.get(f) and x[f][:10] in dm:
                    dm[x[f][:10]]["p"] += 1
        for r in reviews:
            if r["date"][:10] in dm:
                dm[r["date"][:10]]["r"] += 1
        return {"login": login, "name": name, "avatar": "", "last": last, "days": dm,
                "streams": bta.build_streams(commits, prs_open + prs_done, prs_open), "commits": commits,
                "commitsTotal": len(commits), "noTicket": sum(1 for c in commits if not c["tickets"] and not c["merge"]),
                "merges": 0, "prsOpen": prs_open, "prsDone": prs_done, "reviews": reviews, "reviewsPending": pending}

    def c(repo, msg, days_ago, hour, branch=None):
        return {"repo": repo, "msg": msg, "date": local(days_ago, hour), "merge": False, "branch": branch}

    def p(repo, number, title, branch, created, ci="SUCCESS", review=None, merged=None, draft=False, add=120, dele=30):
        return {"repo": repo, "number": number, "title": title, "url": f"https://github.com/{repo}/pull/{number}", "branch": branch,
                "draft": draft, "state": "MERGED" if merged else "OPEN", "created": created, "merged": merged, "closed": merged,
                "updated": merged or created, "review": review, "reviewers": 1, "reviewsReceived": 1 if review else 0, "ci": ci,
                "add": add, "del": dele, "tickets": bta.tickets_of(branch, title)}

    def rv(repo, number, title, author, state, days_ago, hour):
        return {"repo": repo, "number": number, "title": title, "url": f"https://github.com/{repo}/pull/{number}",
                "author": author, "state": state, "n": 1, "date": local(days_ago, hour)}

    pa, cw, pi, dp = "acme/payments-api", "acme/checkout-web", "acme/platform-infra", "acme/dev-portal"
    maya = person("maya-chen", "Maya Chen",
                  [c(pa, "PAY-142 Allocate refund remainder to the last part", 0, 10, "feature/PAY-142-partial-refunds"),
                   c(pa, "PAY-142 Idempotency key per refund", 0, 9, "feature/PAY-142-partial-refunds"),
                   c(cw, "PAY-142 Refund dialog with live state", 1, 16, "feature/PAY-142-refund-ui"),
                   c(pa, "PAY-142 Refund model and endpoint", 2, 11, "feature/PAY-142-partial-refunds"),
                   c(pa, "PAY-131 Fix currency rounding in reports", 6, 15)],
                  [p(pa, 318, "PAY-142 Partial refunds", "feature/PAY-142-partial-refunds", local(1, 17), review="APPROVED", add=642, dele=88),
                   p(cw, 902, "PAY-142 Refund dialog on the order page", "feature/PAY-142-refund-ui", local(0, 9), ci="PENDING")],
                  [p(pa, 309, "PAY-131 Fix currency rounding in reports", "fix/PAY-131-rounding", local(7, 10), merged=local(6, 16))],
                  [rv(pa, 315, "PAY-139 Retry webhooks with backoff", "leo-park", "CHANGES_REQUESTED", 1, 12)], [], local(0, 10))
    leo = person("leo-park", "Leo Park",
                  [c(pa, "PAY-139 Exponential backoff for webhook retries", 2, 14, "feature/PAY-139-webhook-retries"),
                   c(pa, "PAY-139 Dead-letter queue for failed webhooks", 3, 11, "feature/PAY-139-webhook-retries"),
                   c(pa, "wip", 3, 18, "feature/PAY-139-webhook-retries")],
                  [p(pa, 315, "PAY-139 Retry webhooks with backoff", "feature/PAY-139-webhook-retries", local(5, 10), ci="FAILURE", review="CHANGES_REQUESTED", add=210, dele=41)],
                  [], [], [{"repo": cw, "number": 902, "title": "PAY-142 Refund dialog on the order page", "url": f"https://github.com/{cw}/pull/902",
                            "author": "maya-chen", "draft": False, "since": local(0, 9)}], local(2, 14))
    sara = person("sara-iqbal", "Sara Iqbal",
                  [c(cw, "CHK-88 Remember the last payment method", 1, 12, "feature/CHK-88-last-method"),
                   c(cw, "CHK-88 Tests for the saved method", 0, 11, "feature/CHK-88-last-method"),
                   c(dp, "Fix broken links in the checkout guide", 4, 9)],
                  [p(cw, 897, "CHK-88 Remember the last payment method", "feature/CHK-88-last-method", local(2, 10), review="APPROVED", add=120, dele=15)],
                  [p(cw, 890, "CHK-85 Faster address autocomplete", "feature/CHK-85-autocomplete", local(9, 10), merged=local(8, 12))],
                  [rv(pa, 318, "PAY-142 Partial refunds", "maya-chen", "APPROVED", 0, 11)], [], local(0, 11))
    tom = person("tom-weber", "Tom Weber",
                  [c(pi, "INF-77 Staging read replica for payments", 0, 8, "chore/INF-77-staging-replica"),
                   c(pi, "INF-70 Rotate staging certificates", 5, 10)],
                  [p(pi, 77, "INF-77 Staging read replica for payments", "chore/INF-77-staging-replica", local(0, 8), draft=True, add=34, dele=2)],
                  [p(pi, 72, "INF-70 Rotate staging certificates", "chore/INF-70-certs", local(6, 9), merged=local(5, 15))],
                  [], [], local(0, 8))
    now = datetime.now()
    snap = {"date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H:%M"), "days": days, "page": bta.PAGE, "window": window,
            "teamRepos": 4, "reposScanned": 4, "fallos": []}
    return {"snapshot": snap, "team": [maya, leo, sara, tom]}


# ---------------------------------------------------------------- arranque
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8767)
    ap.add_argument("--dir", help="carpeta donde montar la demo (por defecto, una temporal que se borra al salir)")
    args = ap.parse_args()
    base = os.path.abspath(args.dir) if args.dir else tempfile.mkdtemp(prefix="clawgraph-demo-")
    if args.dir:
        shutil.rmtree(base, ignore_errors=True)
        os.makedirs(base)
    os.makedirs(os.path.join(base, "tmux"))
    bindir = os.path.join(base, "bin")
    env = dict(os.environ, PATH=bindir + os.pathsep + os.environ.get("PATH", ""),
               XDG_CONFIG_HOME=os.path.join(base, "config"), XDG_CACHE_HOME=os.path.join(base, "cache"),
               TMUX_TMPDIR=os.path.join(base, "tmux"), TMUX="")
    root, cwds = write_demo(base, pane_maker(base, env))

    conf = os.path.join(base, "config", "clawgraph")
    cache = os.path.join(base, "cache", "clawgraph")
    os.makedirs(conf)
    os.makedirs(cache)
    json.dump({"idioma": "en", "recorrido": True}, open(os.path.join(conf, "primera-vez.json"), "w"))
    json.dump({"users": ["maya-chen", "leo-park", "sara-iqbal", "tom-weber"],
               "repos": ["acme/payments-api", "acme/checkout-web", "acme/platform-infra", "acme/dev-portal"]},
              open(os.path.join(conf, "equipo.json"), "w"))
    json.dump({"favorites": [SID["payments-api"]], "folders": [], "placement": {}}, open(os.path.join(conf, "library.json"), "w"))
    tab = "t0a1b2c3d"
    json.dump({"tabs": [{"id": tab, "name": "Payments"}],
               "assign": {SID[n]: tab for n in ("payments-api", "checkout-web", "code-reviewer")}, "pos": {}},
              open(os.path.join(conf, "grafo.json"), "w"))
    json.dump(team_data(), open(os.path.join(cache, "equipo.json"), "w"), ensure_ascii=False)

    os.makedirs(bindir)
    data = os.path.join(base, "gh-data.json")
    json.dump({"prs": PRS, "settings": REPO_SETTINGS}, open(data, "w"))
    with open(os.path.join(bindir, "gh"), "w") as f:
        f.write(FAKE_GH % data)
    os.chmod(os.path.join(bindir, "gh"), 0o755)
    log = os.path.join(base, "server.log")
    srv = subprocess.Popen([sys.executable, os.path.join(APP, "server.py"), "--port", str(args.port), "--root", root,
                            "--log", log], env=env, cwd=APP)
    print(f"Demo en http://localhost:{args.port}/  (carpeta {base}; Ctrl+C para parar)", flush=True)
    try:
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
        srv.wait()
    except KeyboardInterrupt:
        pass
    finally:
        srv.terminate()
        try:
            srv.wait(5)
        except subprocess.TimeoutExpired:
            srv.kill()
        subprocess.run(["tmux", "-L", "clawgraph", "kill-server"], env=env, capture_output=True)
        if not args.dir:
            shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    main()
