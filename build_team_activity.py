#!/usr/bin/env python3
"""
Mapa del equipo: ¿está trabajando cada persona del equipo y en qué?

Única fuente: GitHub, a través de la CLI `gh` ya autenticada (ve lo que ve tu `gh`: lo público y lo privado a lo que tengas acceso). Lo usa server.py para la vista
«Equipo» de ClawGraph (al arrancar y con «Actualizar ahora») y también se puede ejecutar a mano:

    python3 build_team_activity.py <follows.json> [--days 14] [--out datos.json]

follows.json = {"repos": ["dueño/nombre", ...], "users": ["login", ...]}. Escribe {"snapshot": ..., "team": [...]} en --out (o en la
salida estándar) y termina imprimiendo UNA línea «OK: …» (o «ERROR: …», sin escribir nada). El progreso va
a stderr. Tarda 1–3 min.

Sin dependencias: solo librería estándar de Python 3.8+ y `gh`.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

TICKET_RE = re.compile(r"\b([A-Z][A-Z0-9]{1,14}-\d{1,7})\b")
TICKET_SKIP = ("UTF-", "ISO-", "SHA-", "RFC-", "HTTP-", "CVE-")
BOT_RE = re.compile(r"\[bot\]|bot$|^copilot$", re.I)
LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9_.-]{1,100}$")  # dueño/nombre
RETRIES = 5
COMMITS_MAX = 500
PAGE = 7  # días por página en la vista
DISCOVER_DAYS = 90  # repos en los que cada persona ha tenido PRs: también se revisan rama a rama
WORKERS = 4  # consultas GraphQL a la vez (personas y ramas de repos)
SEARCH_GAP = 2.2  # la búsqueda de commits admite 30 peticiones/min
SEARCH_LOCK = threading.Lock()  # y de una en una: es la que dispara el límite secundario de GitHub (65 s de espera)

DEFAULT_FOLLOWS = {"users": [], "repos": []}  # lienzo en blanco: se añaden desde la vista «Equipo»


class TeamError(Exception):
    """Error que impide generar los datos (no se toca nada)."""


class GhError(Exception):
    pass


class ResourceLimit(GhError):
    pass


def _log(msg):
    print(msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- GitHub

def _gh(args, stdin=None, timeout=120, cwd=None):
    env = dict(os.environ, GH_PROMPT_DISABLED="1", NO_COLOR="1", GH_NO_UPDATE_NOTIFIER="1")
    try:
        p = subprocess.run(["gh", *args], input=stdin, capture_output=True, timeout=timeout, env=env,
                           cwd=cwd or os.path.dirname(os.path.abspath(__file__)))
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except FileNotFoundError:
        raise TeamError("no está instalada la CLI gh.")
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace")
    if p.returncode != 0:
        return out, err or out or f"código {p.returncode}"
    return out, None


def _wait_for(err):
    """Segundos a esperar antes de reintentar, o None si el error no se arregla reintentando."""
    e = (err or "").lower()
    if "rate limit" in e or "secondary" in e or "http 403" in e or "http 429" in e or "abuse" in e:
        return 65
    if "http 502" in e or "http 504" in e or "timeout" in e or "timed out" in e or "http 500" in e \
            or "unexpected end of json" in e:
        return 5
    return None


def gh_api(path, fields=None, method="GET"):
    """REST: `gh api -X <method> <path> -f k=v …` con reintentos. Devuelve el JSON."""
    args = ["api", "-X", method, path]
    for k, v in (fields or {}).items():
        args += ["-f", f"{k}={v}"]
    last = ""
    for _ in range(RETRIES):
        out, err = _gh(args)
        if err is None:
            return json.loads(out or "null")
        last = err
        w = _wait_for(err)
        if w is None:
            break
        _log(f"    gh: {err.strip()[:120]} · reintento en {w} s")
        time.sleep(w)
    raise GhError(last.strip()[:300])


def gh_graphql(query, variables):
    body = json.dumps({"query": query, "variables": variables})
    last = ""
    for _ in range(RETRIES):
        out, err = _gh(["api", "graphql", "--input", "-"], stdin=body.encode("utf-8"))
        data = None
        try:
            data = json.loads(out) if out else None
        except ValueError:
            data = None
        msgs = " · ".join(str(e.get("message", "")) for e in (data or {}).get("errors") or [] if isinstance(e, dict))
        if err is None and not msgs:
            return (data or {}).get("data") or {}
        text = msgs or err or ""
        if "resource limits" in text.lower():
            raise ResourceLimit(text[:300])
        last = text
        w = _wait_for(text)
        if w is None:
            # error que no se arregla esperando: si hay datos parciales, se usan
            if data and data.get("data"):
                _log(f"    graphql: {text.strip()[:160]} (datos parciales)")
                return data["data"]
            break
        _log(f"    graphql: {text.strip()[:120]} · reintento en {w} s")
        time.sleep(w)
    raise GhError(last.strip()[:300])


# ---------------------------------------------------------------- fechas

LOCAL_TZ = datetime.now().astimezone().tzinfo


def parse_iso(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def to_local(s):
    d = parse_iso(s) if isinstance(s, str) else s
    return d.astimezone(LOCAL_TZ).strftime("%Y-%m-%dT%H:%M") if d else None


def utc_iso(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tickets_of(*texts):
    out = []
    for t in texts:
        for m in TICKET_RE.findall(t or ""):
            if not m.startswith(TICKET_SKIP) and m not in out:
                out.append(m)
    return out


# ---------------------------------------------------------------- consultas

PR_FIELDS = """number title url isDraft state createdAt updatedAt mergedAt closedAt headRefName additions deletions
  repository { nameWithOwner } author { login } reviewDecision reviewRequests(first: 10) { totalCount }
  reviews(last: 30) { nodes { author { login } state submittedAt } }
  commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }"""
PR_LIGHT = "number createdAt updatedAt mergedAt closedAt repository { nameWithOwner }"


def search_prs(q, fields, limit=200, extra_vars=None, extra_decl=""):
    query = f"""query($q: String!, $n: Int!, $after: String{extra_decl}) {{
      search(query: $q, type: ISSUE, first: $n, after: $after) {{
        pageInfo {{ hasNextPage endCursor }}
        nodes {{ ... on PullRequest {{ {fields} }} }}
      }}
    }}"""
    n, after, out = 50, None, []
    while len(out) < limit:
        try:
            d = gh_graphql(query, {"q": q, "n": min(n, limit - len(out)), "after": after, **(extra_vars or {})})
        except ResourceLimit:
            if n <= 5:
                raise
            n //= 2
            _log(f"    graphql: límite de recursos, páginas de {n}")
            continue
        s = d.get("search") or {}
        out += [x for x in s.get("nodes") or [] if x]
        pi = s.get("pageInfo") or {}
        if not pi.get("hasNextPage"):
            break
        after = pi.get("endCursor")
    return out


def _search_commits_page(fields):
    with SEARCH_LOCK:
        time.sleep(SEARCH_GAP)
        return (gh_api("search/commits", {"sort": "committer-date", "order": "desc", **fields}) or {}).get("items") or []


def search_commits(login, since_day):
    """Commits en la rama por defecto de cualquier repo (lo que indexa la búsqueda) desde since_day.
    Solo la ventana: pedir más días son muchas más páginas y GitHub corta con su límite secundario.
    Hasta 10 páginas de 100: el máximo que da la búsqueda de GitHub."""
    items = []
    for page in range(1, 11):
        got = _search_commits_page({"q": f"author:{login} committer-date:>={since_day}", "per_page": 100, "page": page})
        items += got
        if len(got) < 100:
            break
    return items


def last_commit_ever(login):
    for it in _search_commits_page({"q": f"author:{login}", "per_page": 1}):
        return ((it.get("commit") or {}).get("committer") or {}).get("date")
    return None


REPO_Q = """query($owner: String!, $name: String!, $since: GitTimestamp!, $refs: Int!) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef { name }
    refs(refPrefix: "refs/heads/", first: $refs, orderBy: {field: TAG_COMMIT_DATE, direction: DESC}) {
      nodes { name target { ... on Commit { committedDate
        history(first: 60, since: $since) { nodes { oid messageHeadline committedDate url parents { totalCount } author { user { login } } } }
      } } }
    }
  }
}"""


def scan_repo(name, since_iso, since_dt):
    """Commits de la ventana en TODAS las ramas del repo «dueño/nombre»: (rama por defecto, [(rama, commit)])."""
    owner, short = name.split("/", 1)
    refs = 40
    while True:
        try:
            d = gh_graphql(REPO_Q, {"owner": owner, "name": short, "since": since_iso, "refs": refs})
            break
        except GhError as e:
            if refs <= 5:
                _log(f"    {name}: {e}")
                return None, []
            refs //= 2
            _log(f"    {name}: reintento con {refs} ramas")
    repo = d.get("repository")
    if not repo:
        return None, []
    default = (repo.get("defaultBranchRef") or {}).get("name")
    out = []
    for ref in (repo.get("refs") or {}).get("nodes") or []:
        tgt = ref.get("target") or {}
        last = parse_iso(tgt.get("committedDate"))
        if not last or last < since_dt:
            continue  # rama sin commits en la ventana
        for c in (tgt.get("history") or {}).get("nodes") or []:
            out.append((ref.get("name"), c))
    return default, out


# ---------------------------------------------------------------- normalización

def norm_pr(p, login):
    reviews = [r for r in ((p.get("reviews") or {}).get("nodes") or []) if r]
    rec = 0
    for r in reviews:
        who = ((r.get("author") or {}).get("login") or "")
        if who and who.lower() != login.lower() and not BOT_RE.search(who) and r.get("state") != "PENDING":
            rec += 1
    commits = (p.get("commits") or {}).get("nodes") or []
    roll = (((commits[0] or {}).get("commit") or {}).get("statusCheckRollup") or {}) if commits else {}
    title, branch = p.get("title") or "", p.get("headRefName") or ""
    return {
        "repo": (p.get("repository") or {}).get("nameWithOwner"), "number": p.get("number"), "title": title, "url": p.get("url"),
        "branch": branch, "draft": bool(p.get("isDraft")), "state": "MERGED" if p.get("mergedAt") else p.get("state"),
        "created": to_local(p.get("createdAt")), "merged": to_local(p.get("mergedAt")), "closed": to_local(p.get("closedAt")),
        "updated": to_local(p.get("updatedAt")), "review": p.get("reviewDecision"),
        "reviewers": (p.get("reviewRequests") or {}).get("totalCount") or 0, "reviewsReceived": rec,
        "ci": roll.get("state"), "add": p.get("additions") or 0, "del": p.get("deletions") or 0,
        "tickets": tickets_of(branch, title),
    }


def build_streams(commits, prs, open_prs):
    """Agrupa «en qué trabaja» por el primer ticket (o por repo si no hay). Misma lógica que la página."""
    st = {}

    def get(key, ticket):
        if key not in st:
            st[key] = {"key": key, "ticket": ticket, "repos": [], "commits": 0, "prs": [], "title": None, "last": None,
                       "open": False, "_prT": None, "_cT": None}
        return st[key]

    for c in commits:
        t = c["tickets"][0] if c["tickets"] else None
        if c["merge"] and not t:
            continue  # sincronizar ramas (merge sin ticket): actividad, no «en qué»
        s = get(t or f"repo:{c['repo']}", t)
        s["commits"] += 1
        if c["repo"] not in s["repos"]:
            s["repos"].append(c["repo"])
        if not s["_cT"] or c["date"] > s["_cT"][0]:
            s["_cT"] = (c["date"], c["msg"])
        s["last"] = max(filter(None, [s["last"], c["date"]]))
    open_ids = {(p["repo"], p["number"]) for p in open_prs}
    for p in prs:
        t = p["tickets"][0] if p["tickets"] else None
        s = get(t or f"repo:{p['repo']}", t)
        ref = f"{p['repo']}#{p['number']}"
        if ref not in s["prs"]:
            s["prs"].append(ref)
        if p["repo"] not in s["repos"]:
            s["repos"].append(p["repo"])
        when = max(filter(None, [p["created"], p["merged"], p["closed"]]), default=None)
        if not s["_prT"] or (when or "") > s["_prT"][0]:
            s["_prT"] = (when or "", p["title"])
        if when:
            s["last"] = max(filter(None, [s["last"], when]))
        if (p["repo"], p["number"]) in open_ids:
            s["open"] = True
    out = []
    for s in st.values():
        s["title"] = (s["_prT"] or s["_cT"] or (None, None))[1]
        out.append({k: v for k, v in s.items() if not k.startswith("_")})
    out.sort(key=lambda s: s["last"] or "", reverse=True)
    return out


# ---------------------------------------------------------------- recogida

def collect(follows, days=14, log=_log):
    """Consulta GitHub y devuelve {"snapshot": …, "team": […], "ok": "OK: …"}. Lanza TeamError si no puede."""
    users, seen = [], set()
    for u in follows.get("users") or []:
        u = str(u).strip().lstrip("@")
        if LOGIN_RE.match(u) and u.lower() not in seen:
            seen.add(u.lower())
            users.append(u)
    team_repos = []
    for r in follows.get("repos") or []:
        r = str(r).strip()
        if REPO_RE.match(r) and r not in team_repos:
            team_repos.append(r)

    if not users:
        raise TeamError("no hay nadie en el equipo: añade a alguien por su login de GitHub.")
    try:
        gh_api("user")
    except (GhError, TeamError):
        raise TeamError("gh sin sesion o sin red. No se toca nada.")

    now = datetime.now().astimezone()
    today = now.date()
    first = today - timedelta(days=days - 1)
    since_dt = datetime(first.year, first.month, first.day, tzinfo=LOCAL_TZ).astimezone()
    since_iso = utc_iso(since_dt)
    since_day = since_dt.astimezone(timezone.utc).strftime("%Y-%m-%d")   # para los filtros de búsqueda (luego se afina)
    since_disc = (now - timedelta(days=DISCOVER_DAYS)).astimezone(timezone.utc).strftime("%Y-%m-%d")
    window = [(first + timedelta(days=i)).isoformat() for i in range(days)]
    since_local = to_local(since_dt)

    def in_win(local):
        return bool(local) and local >= since_local

    fallos, discovered = [], set()
    # 1) por persona: perfil, commits de la rama por defecto, PRs y reviews
    def person(i, login):
        log(f"persona {login} ({i}/{len(users)})")
        try:
            prof = gh_api(f"users/{login}")
        except GhError:
            fallos.append(login)
            return None
        login = prof.get("login") or login
        p = {"login": login, "name": (prof.get("name") or "").strip(), "avatar": prof.get("avatar_url") or "", "_dates": []}
        # commits (rama por defecto, cualquier repo)
        p["_search"] = []
        for it in search_commits(login, since_day):
            repo = (it.get("repository") or {})
            full = repo.get("full_name")
            if not full or not REPO_RE.match(full):
                continue
            discovered.add(full)
            cm = it.get("commit") or {}
            date = to_local((cm.get("committer") or {}).get("date") or (cm.get("author") or {}).get("date"))
            p["_dates"].append(date)
            if in_win(date):
                msg = (cm.get("message") or "").split("\n", 1)[0]
                p["_search"].append({"oid": it.get("sha"), "repo": full, "msg": msg, "date": date,
                                     "url": it.get("html_url"), "merge": len(it.get("parents") or []) > 1})
        if not p["_dates"]:
            p["_dates"].append(to_local(last_commit_ever(login)))
        # PRs propias
        q = f"is:pr author:{login}"
        opened = [x for x in search_prs(f"{q} is:open", PR_FIELDS)]
        closed = [x for x in search_prs(f"{q} is:closed updated:>={since_day}", PR_FIELDS)]
        recent = search_prs(f"{q} updated:>={since_disc}", PR_LIGHT, limit=500)
        for x in recent:
            discovered.add((x.get("repository") or {}).get("nameWithOwner"))
            p["_dates"] += [to_local(x.get("createdAt")), to_local(x.get("mergedAt"))]
        p["prsOpen"] = sorted((norm_pr(x, login) for x in opened), key=lambda x: x["created"] or "")
        done = [norm_pr(x, login) for x in closed]
        done = [x for x in done if in_win(x["merged"] or x["closed"])]
        p["prsDone"] = sorted(done, key=lambda x: x["merged"] or x["closed"] or "", reverse=True)
        for x in p["prsOpen"] + p["prsDone"]:
            discovered.add(x["repo"])
            p["_dates"] += [x["created"], x["merged"]]
        # reviews hechas a otros
        rq = f"is:pr reviewed-by:{login} -author:{login} updated:>={since_day}"
        rv_fields = """number title url repository { nameWithOwner } author { login }
          reviews(author: $login, last: 20) { nodes { state submittedAt } }"""
        revs = []
        for x in search_prs(rq, rv_fields, extra_vars={"login": login}, extra_decl=", $login: String!"):
            subs = [r for r in ((x.get("reviews") or {}).get("nodes") or [])
                    if r and r.get("state") != "PENDING" and in_win(to_local(r.get("submittedAt")))]
            if not subs:
                continue
            states = {r.get("state") for r in subs}
            state = "APPROVED" if "APPROVED" in states else "CHANGES_REQUESTED" if "CHANGES_REQUESTED" in states else "COMMENTED"
            dates = sorted(to_local(r.get("submittedAt")) for r in subs)
            revs.append({"repo": (x.get("repository") or {}).get("nameWithOwner"), "number": x.get("number"), "title": x.get("title") or "",
                         "url": x.get("url"), "author": (x.get("author") or {}).get("login") or "", "state": state,
                         "n": len(subs), "date": dates[-1], "_dates": dates})
            p["_dates"] += dates
        p["reviews"] = sorted(revs, key=lambda r: r["date"], reverse=True)
        # reviews pendientes (pedidas a la persona, no a equipos)
        pq = f"is:pr is:open user-review-requested:{login}"
        pend_fields = """number title url isDraft createdAt repository { nameWithOwner } author { login }
          timelineItems(itemTypes: [REVIEW_REQUESTED_EVENT], last: 20) { nodes { ... on ReviewRequestedEvent {
            createdAt requestedReviewer { ... on User { login } } } } }"""
        pend = []
        for x in search_prs(pq, pend_fields):
            asked = [e.get("createdAt") for e in ((x.get("timelineItems") or {}).get("nodes") or [])
                     if e and ((e.get("requestedReviewer") or {}).get("login") or "").lower() == login.lower()]
            pend.append({"repo": (x.get("repository") or {}).get("nameWithOwner"), "number": x.get("number"), "title": x.get("title") or "",
                         "url": x.get("url"), "author": (x.get("author") or {}).get("login") or "",
                         "draft": bool(x.get("isDraft")), "since": to_local(max(asked) if asked else x.get("createdAt"))})
        p["reviewsPending"] = sorted(pend, key=lambda r: r["since"] or "")
        return p

    with ThreadPoolExecutor(WORKERS) as ex:
        people = [p for p in ex.map(person, range(1, len(users) + 1), users) if p]

    # 2) commits en todas las ramas de los repos del equipo y de los descubiertos (una consulta por repo)
    low = {r.lower() for r in team_repos}
    scan = team_repos + sorted(r for r in discovered if r and REPO_RE.match(r) and r.lower() not in low)
    branch_commits, scanned = [], 0

    def branches(name):
        log(f"  ramas {name}")
        return scan_repo(name, since_iso, since_dt)

    with ThreadPoolExecutor(WORKERS) as ex:
        results = list(ex.map(branches, scan))
    for name, (default, found) in zip(scan, results):
        if default is None and not found:
            continue
        scanned += 1
        for branch, c in found:
            branch_commits.append((name, default, branch, c))

    # 3) por persona: fusionar, derivar y resumir
    team, summary = [], []
    for p in people:
        lg = p["login"].lower()
        byoid = {}
        for c in p.pop("_search"):
            c["branch"] = None
            byoid[c["oid"]] = c
        for name, default, branch, c in branch_commits:
            if ((((c.get("author") or {}).get("user")) or {}).get("login") or "").lower() != lg:
                continue
            date = to_local(c.get("committedDate"))
            if not in_win(date):
                continue
            oid = c.get("oid")
            on_default = branch == default
            if oid in byoid:
                if on_default:
                    byoid[oid]["branch"] = None
                continue
            byoid[oid] = {"oid": oid, "repo": name, "msg": c.get("messageHeadline") or "", "date": date, "url": c.get("url"),
                          "merge": ((c.get("parents") or {}).get("totalCount") or 0) > 1, "branch": None if on_default else branch}
        commits = sorted(byoid.values(), key=lambda c: c["date"], reverse=True)
        for c in commits:
            c["tickets"] = tickets_of(c["branch"], c["msg"])
            c.pop("oid", None)
            p["_dates"].append(c["date"])
        days_map = {d: {"c": 0, "p": 0, "r": 0} for d in window}
        for c in commits:
            if c["date"][:10] in days_map:
                days_map[c["date"][:10]]["c"] += 1
        seen_pr = set()
        for x in p["prsOpen"] + p["prsDone"]:
            if (x["repo"], x["number"]) in seen_pr:
                continue
            seen_pr.add((x["repo"], x["number"]))
            for f in ("created", "merged"):
                if x[f] and x[f][:10] in days_map:
                    days_map[x[f][:10]]["p"] += 1
        for r in p["reviews"]:
            for d in r.pop("_dates"):
                if d[:10] in days_map:
                    days_map[d[:10]]["r"] += 1
        p["commitsTotal"] = len(commits)
        p["noTicket"] = sum(1 for c in commits if not c["tickets"] and not c["merge"])
        p["merges"] = sum(1 for c in commits if c["merge"])
        p["commits"] = commits[:COMMITS_MAX]
        p["days"] = days_map
        p["streams"] = build_streams(commits, p["prsOpen"] + p["prsDone"], p["prsOpen"])
        p["last"] = max(filter(None, p.pop("_dates")), default=None)
        out = {k: p[k] for k in ("login", "name", "avatar", "last", "days", "streams", "commits", "commitsTotal", "noTicket",
                                 "merges", "prsOpen", "prsDone", "reviews", "reviewsPending")}
        team.append(out)
        active = sum(1 for d in days_map.values() if d["c"] or d["p"] or d["r"])
        summary.append(f"{out['login']}={active} dias/{out['commitsTotal']} commits/{len(out['prsOpen'])} PR abiertas")

    snapshot = {"date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H:%M"), "days": days, "page": PAGE,
                "window": window, "teamRepos": len(team_repos), "reposScanned": scanned, "fallos": fallos}
    ok = (f"OK: personas={len(team)} (fallos: {fallos if fallos else 'ninguno'}) | repos escaneados={scanned} | "
          + ", ".join(summary))
    return {"snapshot": snapshot, "team": team, "ok": ok}


def main():
    ap = argparse.ArgumentParser(description="Mapa del equipo: actividad en GitHub de cada persona")
    ap.add_argument("follows", help='JSON {"repos": ["dueño/nombre", ...], "users": ["login", ...]}')
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--out", help="Fichero de salida (por defecto, la salida estándar)")
    a = ap.parse_args()
    try:
        with open(a.follows, encoding="utf-8") as f:
            follows = json.load(f)
        if not isinstance(follows, dict):
            raise ValueError("no es un objeto")
    except (OSError, ValueError) as e:
        print(f"ERROR: no se puede leer {a.follows}: {e}")
        return 1
    try:
        res = collect(follows, days=max(PAGE, a.days))
    except TeamError as e:
        print(f"ERROR: {e}")
        return 1
    data = json.dumps({"snapshot": res["snapshot"], "team": res["team"]}, ensure_ascii=False, separators=(",", ":"))
    if a.out:
        tmp = a.out + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, a.out)
    else:
        sys.stdout.write(data + "\n")
    print(res["ok"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
