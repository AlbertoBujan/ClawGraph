#!/usr/bin/env python3
"""
ClawGraph - visor local de las interacciones entre sesiones de Claude Code.

Lee (solo lectura) el registro de sesiones vivas (~/.claude/sessions/*.json) y
los transcripts (~/.claude/projects/*/<sessionId>.jsonl), extrae los mensajes
entre sesiones (SendMessage -> <cross-session-message>), los prompts del
usuario y los subagentes, y los sirve a una página web local que los pinta.

Sin dependencias: solo librería estándar de Python 3.8+.

Uso:
    python3 server.py                      # ~/.claude, puerto 8765
    python3 server.py --port 9000
    python3 server.py --root ~/.claude --root /mnt/c/Users/yo/.claude   # WSL: vigilar también Windows
"""
import argparse
import glob
import html
import json
import os
import random
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
POLL_SECONDS = 1.5
MAX_TEXT = 20000  # caracteres máximos por mensaje que se envían al navegador


def now_ms():
    return int(time.time() * 1000)


def iso_to_ms(ts):
    if not ts:
        return None
    try:
        # 2026-12-04T10:14:37.787Z
        from datetime import datetime, timezone
        ts = ts.replace("Z", "+00:00")
        return int(datetime.fromisoformat(ts).timestamp() * 1000)
    except Exception:
        return None


def model_label(mid):
    """claude-opus-5-5 → Opus 5.5 · claude-haiku-4-5-20251001 → Haiku 4.5"""
    m = re.match(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?(?:\[.*\])?$", str(mid or ""))
    if not m:
        return str(mid or "")
    return f"{m.group(1).capitalize()} {m.group(2)}{'.' + m.group(3) if m.group(3) else ''}"


CMD_NAME_RE = re.compile(r"<command-name>(.*?)</command-name>", re.S)
CMD_ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.S)
CMD_OUT_RE = re.compile(r"<local-command-(stdout|stderr)>(.*?)(?:</local-command-(?:stdout|stderr)>|$)", re.S)
# modo bash de Claude Code («!comando»): registros user sin origin, uno con la orden y otro con su salida
BASH_IN_RE = re.compile(r"<bash-input>(.*?)(?:</bash-input>|$)", re.S)
BASH_OUT_RE = re.compile(r"<bash-(stdout|stderr)>(.*?)(?:</bash-(?:stdout|stderr)>|$)", re.S)
# CSI (colores…) y OSC (títulos, enlaces OSC 8), que pueden acabar en BEL o en ESC \
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def clip(s, n=MAX_TEXT):
    if s is None:
        return ""
    if not isinstance(s, str):
        s = json.dumps(s, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "\n…[recortado]"


def blocks_text(content):
    """Texto plano de un content de mensaje (str o lista de bloques)."""
    if isinstance(content, str):
        return content
    out = []
    for b in content or []:
        if isinstance(b, dict):
            if b.get("type") == "text":
                out.append(b.get("text", ""))
            elif b.get("type") == "image":
                out.append("[imagen]")
    return "\n".join(out)


AGENT_ID_RE = re.compile(r"agentId:\s*([a-z0-9]+)")
CONTEXT_WINDOW_OVERRIDE = None  # --context-window


def context_window(model, used):
    """Tamaño de la ventana de contexto. No viene en los transcripts: se deduce del modelo y del uso real."""
    if CONTEXT_WINDOW_OVERRIDE:
        return CONTEXT_WINDOW_OVERRIDE
    m = (model or "").lower()
    if "[1m]" in m:
        return 1_000_000
    w = 200_000 if "haiku" in m or not re.search(r"(opus|sonnet|fable)-[5-9]", m) else 1_000_000
    return 1_000_000 if used > w else w


def usage_tokens(u):
    return int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0)


def tool_brief(name, inp):
    """Resumen de una línea de una llamada a herramienta, para la vista de conversación."""
    if name == "AskUserQuestion":  # la pregunta que Claude te está haciendo
        qs = inp.get("questions") or []
        if qs and isinstance(qs[0], dict):
            q = " ".join(str(qs[0].get("question") or "").split())
            return (q[:300] + (f" (+{len(qs) - 1} preguntas más)" if len(qs) > 1 else "")) if q else ""
    for k in ("description", "command", "file_path", "pattern", "url", "query", "path", "skill", "prompt"):
        v = inp.get(k)
        if isinstance(v, str) and v.strip():
            v = v.strip().replace("\n", " ")
            return v[:300]
    return ""


AGENT_FILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
SYSREM_RE = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
AGENT_FEED_MAX = 2_000_000  # bytes máximos por petición al leer el transcript de un subagente


def agent_feed_items(lines):
    """Convierte líneas del .jsonl de un subagente en elementos para el panel lateral del grafo."""
    items, model, used = [], None, None
    for raw in lines:
        if b'"user"' not in raw and b'"assistant"' not in raw:
            continue
        try:
            o = json.loads(raw)
        except Exception:
            continue
        typ = o.get("type")
        if typ not in ("user", "assistant"):
            continue
        ts = iso_to_ms(o.get("timestamp"))
        msg = o.get("message") or {}
        content = msg.get("content") if isinstance(msg, dict) else None
        if typ == "assistant":
            u = msg.get("usage") or {}
            if u and msg.get("model") and msg.get("model") != "<synthetic>":
                model, used = msg.get("model"), usage_tokens(u)
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and (b.get("text") or "").strip():
                    items.append({"k": "text", "ts": ts, "text": clip(b["text"], 12000)})
                elif b.get("type") == "tool_use":
                    inp = b.get("input") or {}
                    items.append({"k": "tool", "ts": ts, "id": b.get("id"), "name": b.get("name"),
                                  "brief": tool_brief(b.get("name"), inp),
                                  "input": clip(json.dumps(inp, ensure_ascii=False, indent=1), 4000)})
            continue
        # user: la tarea inicial, mensajes de la sesión principal y resultados de herramientas
        if isinstance(content, str):
            text = SYSREM_RE.sub("", content).strip()
            if text:
                items.append({"k": "prompt", "ts": ts, "text": clip(text, 12000)})
            continue
        texts = []
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_result":
                items.append({"k": "result", "ts": ts, "id": b.get("tool_use_id"), "err": bool(b.get("is_error")),
                              "text": clip(blocks_text(b.get("content")) if not isinstance(b.get("content"), str) else b["content"], 4000)})
            elif b.get("type") == "text":
                texts.append(b.get("text", ""))
        text = SYSREM_RE.sub("", "\n".join(texts)).strip()
        if text:
            items.append({"k": "prompt", "ts": ts, "text": clip(text, 12000)})
    return items, model, used


GITHUB_URL_RE = re.compile(r"github\.com[:/]+([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")


def find_git_common_dir(cwd):
    """Directorio .git común (en un worktree, el del repo principal)."""
    d = cwd
    for _ in range(40):
        g = os.path.join(d, ".git")
        try:
            if os.path.isdir(g):
                return g
            if os.path.isfile(g):
                with open(g, encoding="utf-8") as f:
                    line = f.read().strip()
                if not line.startswith("gitdir:"):
                    return None
                gd = line.split(":", 1)[1].strip()
                if not os.path.isabs(gd):
                    gd = os.path.normpath(os.path.join(d, gd))
                cd = os.path.join(gd, "commondir")
                if os.path.isfile(cd):
                    with open(cd, encoding="utf-8") as f:
                        c = f.read().strip()
                    return c if os.path.isabs(c) else os.path.normpath(os.path.join(gd, c))
                return gd
        except OSError:
            return None
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent
    return None


def read_github_repo(cwd):
    """'owner/repo' del remoto origin (o el primero de GitHub) leyendo .git/config."""
    if not cwd:
        return None
    gd = find_git_common_dir(cwd)
    if not gd:
        return None
    try:
        with open(os.path.join(gd, "config"), encoding="utf-8") as f:
            cfg = f.read()
    except OSError:
        return None
    remotes, cur = {}, None
    for line in cfg.splitlines():
        s = line.strip()
        m = re.match(r'\[remote\s+"([^"]+)"\]', s)
        if m:
            cur = m.group(1)
            continue
        if s.startswith("["):
            cur = None
            continue
        if cur and s.startswith("url"):
            remotes[cur] = s.split("=", 1)[1].strip()
    for name in ["origin"] + sorted(remotes):
        m = GITHUB_URL_RE.search(remotes.get(name, ""))
        if m:
            return f"{m.group(1)}/{m.group(2)}"
    return None


def read_git_branch(cwd):
    """Rama actual leyendo .git/HEAD (sin ejecutar git). Soporta worktrees."""
    if not cwd:
        return None
    d = cwd
    for _ in range(40):
        g = os.path.join(d, ".git")
        try:
            if os.path.isdir(g):
                head_path = os.path.join(g, "HEAD")
            elif os.path.isfile(g):
                with open(g, encoding="utf-8") as f:
                    line = f.read().strip()
                gd = line.split(":", 1)[1].strip() if line.startswith("gitdir:") else None
                if not gd:
                    return None
                if not os.path.isabs(gd):
                    gd = os.path.normpath(os.path.join(d, gd))
                head_path = os.path.join(gd, "HEAD")
            else:
                head_path = None
            if head_path:
                with open(head_path, encoding="utf-8") as f:
                    head = f.read().strip()
                if head.startswith("ref:"):
                    ref = head[4:].strip()
                    return ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref
                return "(detached " + head[:8] + ")"
        except OSError:
            return None
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent
    return None


class Transcript:
    """Lee un .jsonl de forma incremental (solo las líneas nuevas)."""

    def __init__(self, path, session_id, store):
        self.path = path
        self.sid = session_id
        self.store = store
        self.offset = 0
        self.partial = b""
        self.pending_sends = {}   # tool_use_id -> True
        self.pending_spawns = {}  # tool_use_id -> True
        self.branch = None        # última rama git vista en el transcript
        self.cwd = None           # último cwd visto en el transcript
        self.agents = {}          # toolUseId -> estado de cada subagente lanzado por la sesión
        self.agent_key = {}       # agentId -> toolUseId
        self.meta_seen = set()    # ficheros .meta.json de subagents/ ya leídos
        self.pending_resume = {}  # toolUseId del SendMessage -> (agente, ts)
        self.context = None       # {used, model, ts}: tokens de contexto de la última respuesta
        self.inflight = {}        # toolUseId -> {name, text, ts, cmd}: herramientas aún sin resultado (cmd: el de Bash)
        self.err_at = None        # ms del último resultado de herramienta con error (el muñeco se lleva las manos a la cara)
        self.text_at = None       # ms del último texto de Claude (el muñeco «escribe la respuesta»)
        self.bg_shells = {}       # id de tarea -> comando lanzado en segundo plano y aún sin terminar
        self.cost = None          # coste acumulado (cost-state)
        self.llm = None           # {model, effort}: de la última petición del hilo principal (api-request) o de /model y /effort
        self.turns = []           # [(ts_fin, durationMs)] de cada turno de Claude (system/turn_duration)
        self.pending_asks = set() # toolUseId de las preguntas (AskUserQuestion) aún sin respuesta
        self.turn_out = {}        # id de mensaje -> output_tokens desde el último prompt (el «↓ N tokens» de la terminal)

    def agent_by_id(self, aid):
        k = self.agent_key.get(aid)
        return self.agents.get(k) if k else None

    def poll(self):
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return
        if size < self.offset:  # el fichero se ha reescrito
            self.offset, self.partial = 0, b""
        if size == self.offset:
            return
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            data = f.read(size - self.offset)
        self.offset = size
        data = self.partial + data
        lines = data.split(b"\n")
        self.partial = lines.pop()  # última línea posiblemente incompleta
        for raw in lines:
            if not raw.strip():
                continue
            # filtro barato antes de parsear JSON
            if (b'"type":"user"' not in raw and b'"type":"assistant"' not in raw and b'"queued_command"' not in raw
                    and not raw.startswith(b'{"type":"cost-state"') and b'"subtype":"turn_duration"' not in raw
                    and b'"subtype":"compact_boundary"' not in raw and b'"subtype":"local_command"' not in raw
                    and not raw.startswith(b'{"type":"api-request","')):
                continue
            try:
                o = json.loads(raw)
            except Exception:
                continue
            try:
                self.handle(o)
            except Exception as e:  # nunca romper el bucle por una línea rara
                print(f"[warn] {self.sid[:8]}: {e}", file=sys.stderr)

    def local_command(self, content, ts):
        """Comandos de Claude Code (/effort, /context, /model…): según la versión se escriben como registro
        system/local_command o como user con <command-name>…; la salida, aparte, en <local-command-stdout>.
        Devuelve True si el contenido era uno de ellos."""
        text = (content if isinstance(content, str) else blocks_text(content) or "").strip()
        # el orden de las etiquetas cambia con la versión: «<command-name>…» o, en las skills y comandos
        # de plugins (Claude Code 2.1), «<command-message>…</command-message><command-name>…»
        if text.startswith("<bash-input>"):  # «!git status»: se muestra como un comando más, «! git status»
            self.emit({"kind": "command", "ts": ts, "name": "!",
                       "args": clip(html.unescape(BASH_IN_RE.match(text).group(1)).strip(), 2000)})
            return True
        if text.startswith(("<bash-stdout>", "<bash-stderr>")):
            outs = {k: html.unescape(ANSI_RE.sub("", v)).strip() for k, v in BASH_OUT_RE.findall(text)}
            out = "\n".join(x for x in (outs.get("stdout"), outs.get("stderr")) if x)
            if out:
                self.emit({"kind": "cmdout", "ts": ts, "text": clip(out, 6000),
                           "error": bool(outs.get("stderr")) and not outs.get("stdout")})
            return True
        name = CMD_NAME_RE.search(text) if text.startswith("<command-") else None
        if name:
            args = CMD_ARGS_RE.search(text)
            self.emit({"kind": "command", "ts": ts, "name": name.group(1).strip() if name else "",
                       "args": clip(args.group(1).strip(), 2000) if args else ""})
            return True
        m = CMD_OUT_RE.match(text)
        if m:
            out = ANSI_RE.sub("", m.group(2)).strip()
            me = re.match(r"Set effort level to (\w+)", out)
            mm = re.match(r"Set model to (.+?)(?: and saved| for this session|\s*$| with )", out)
            if me and me.group(1).lower() in EFFORT_LEVELS:
                self.llm = {**(self.llm or {}), "effort": me.group(1).lower()}
            if mm:
                self.llm = {**(self.llm or {}), "label": mm.group(1).strip().strip("`"), "model": None}
                mw = re.search(r"with (\w+) effort", out)
                if mw and mw.group(1).lower() in EFFORT_LEVELS:
                    self.llm["effort"] = mw.group(1).lower()
            if out:
                self.emit({"kind": "cmdout", "ts": ts, "text": clip(out, 6000), "error": m.group(1) == "stderr"})
            return True
        return False

    def emit(self, ev):
        ev["session"] = self.sid
        self.store.add_event(ev)

    def handle(self, o):
        typ = o.get("type")
        if typ == "api-request":
            # modelo y esfuerzo con los que Claude Code hace las peticiones de esta sesión (incluido el esfuerzo
            # «solo esta sesión», que no queda en settings.json); las de subagentes o títulos van con otro querySource
            if o.get("querySource") == "repl_main_thread":
                prm = o.get("params") or {}
                eff = (prm.get("output_config") or {}).get("effort")
                if prm.get("model"):
                    self.llm = {"model": prm["model"], "label": model_label(prm["model"]), "effort": eff}
            return
        if typ == "cost-state":
            self.cost = o.get("totalCostUSD")
            return
        if typ == "system" and o.get("subtype") == "turn_duration":
            if not o.get("isSidechain") and o.get("durationMs"):
                self.turns.append((iso_to_ms(o.get("timestamp")) or 0, int(o["durationMs"])))
            return
        if o.get("isSidechain"):
            return
        if typ == "system" and o.get("subtype") == "local_command":
            self.local_command(o.get("content"), iso_to_ms(o.get("timestamp")))
            return
        if typ == "system" and o.get("subtype") == "compact_boundary":
            # /compact (o el automático): hasta la siguiente respuesta de Claude no hay otro "usage", así que el
            # contexto se toma de aquí; si no, seguiría marcando lo de antes de compactar
            meta = o.get("compactMetadata") or {}
            ts = iso_to_ms(o.get("timestamp"))
            pre, post = meta.get("preTokens"), meta.get("postTokens")
            if isinstance(post, int) and self.context:
                self.context = {**self.context, "used": post, "ts": ts}
            self.inflight.clear()
            self.emit({"kind": "compact", "ts": ts, "trigger": meta.get("trigger") or "",
                       "pre": pre if isinstance(pre, int) else None, "post": post if isinstance(post, int) else None})
            return
        if typ == "attachment":
            a = o.get("attachment") or {}
            if a.get("type") != "queued_command":
                return
            # Lo que llega mientras Claude trabaja (tus mensajes, los de otras sesiones o subagentes y los avisos de
            # tareas terminadas) se cuela en el turno en curso: Claude Code no escribe un registro "user" sino este
            # adjunto. Se trata como el mensaje de usuario equivalente.
            origin = dict(a.get("origin") or {})
            if not origin.get("kind"):
                origin["kind"] = "task-notification" if a.get("commandMode") == "task-notification" else "human"
            return self.handle({"type": "user", "timestamp": a.get("timestamp") or o.get("timestamp"), "origin": origin,
                                "message": {"content": a.get("prompt")}, "queued": True})
        ts = iso_to_ms(o.get("timestamp"))
        msg = o.get("message") or {}
        content = msg.get("content") if isinstance(msg, dict) else None

        # rama git y cwd en el momento de cada registro
        br, cwd = o.get("gitBranch"), o.get("cwd")
        if cwd:
            self.cwd = cwd
        if br and br != self.branch:
            if self.branch is not None:
                self.emit({"kind": "branch", "ts": ts, "branch": br, "prev": self.branch})
            self.branch = br

        if typ == "assistant" and isinstance(content, list):
            u = msg.get("usage") or {}
            if u and msg.get("model") and msg.get("model") != "<synthetic>":
                self.context = {"used": usage_tokens(u), "model": msg.get("model"), "ts": ts}
                if msg.get("id"):  # cada bloque del mismo mensaje repite el usage: nos quedamos con el mayor
                    self.turn_out[msg["id"]] = max(self.turn_out.get(msg["id"], 0), int(u.get("output_tokens") or 0))
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and (b.get("text") or "").strip():
                    self.emit({"kind": "atext", "ts": ts, "text": clip(b["text"], 12000)})
                    self.text_at = ts
                    continue
                if b.get("type") != "tool_use":
                    continue
                name, inp = b.get("name"), b.get("input") or {}
                self.inflight[b.get("id")] = {"name": name, "text": tool_brief(name, inp), "ts": ts}
                if name == "Bash" and isinstance(inp.get("command"), str):  # para distinguir git, tests, compilar…
                    self.inflight[b.get("id")]["cmd"] = inp["command"].strip()[:300]
                if name in ("KillShell", "KillBash", "TaskStop"):  # parar un comando en segundo plano
                    self.bg_shells.pop(str(inp.get("shell_id") or inp.get("task_id") or inp.get("id") or ""), None)
                if name == "AskUserQuestion":
                    self.pending_asks.add(b.get("id"))
                    qs = []
                    for q in inp.get("questions") or []:
                        if not isinstance(q, dict):
                            continue
                        qs.append({
                            "question": q.get("question", ""), "header": q.get("header", ""),
                            "multiSelect": bool(q.get("multiSelect")),
                            "options": [{"label": o.get("label", ""), "description": o.get("description", "")}
                                        for o in (q.get("options") or []) if isinstance(o, dict)],
                        })
                    self.emit({"kind": "ask", "ts": ts, "toolId": b.get("id"), "questions": qs})
                elif name not in ("SendMessage", "Agent", "Task"):
                    self.emit({"kind": "tool", "ts": ts, "name": name, "text": tool_brief(name, inp)})
                if name == "SendMessage":
                    a = self.agent_by_id(str(inp.get("to", "")).strip())
                    if a:  # puede reanudar a un subagente terminado: se confirma con el resultado
                        self.pending_resume[b.get("id")] = (a, ts)
                    self.pending_sends[b.get("id")] = True
                    self.emit({
                        "kind": "send", "ts": ts, "toolId": b.get("id"),
                        "to": inp.get("to", ""), "summary": inp.get("summary", ""),
                        "text": clip(inp.get("message", "")),
                        "notifyIdle": bool(inp.get("notify_when_idle")),
                    })
                elif name in ("Agent", "Task"):
                    self.pending_spawns[b.get("id")] = True
                    self.agents[b.get("id")] = {
                        "key": b.get("id"), "id": None,
                        "type": inp.get("subagent_type") or "general-purpose",
                        "description": inp.get("description", ""),
                        "background": bool(inp.get("run_in_background")),
                        "startedAt": ts, "lastActivity": ts, "state": "running", "endedAt": None,
                    }
                    self.emit({
                        "kind": "spawn", "ts": ts, "toolId": b.get("id"),
                        "agentType": inp.get("subagent_type") or "general-purpose",
                        "description": inp.get("description", ""),
                        "text": clip(inp.get("prompt", ""), 4000),
                    })
            return

        if typ != "user":
            return
        if not o.get("isMeta") and self.local_command(content, ts):
            if (o.get("origin") or {}).get("kind") == "human" and not o.get("queued"):
                self.inflight.clear()  # como un prompt: una skill lanzada con «/» empieza un turno nuevo
                self.turn_out = {}
            return
        origin = o.get("origin") or {}
        kind = origin.get("kind")

        if kind == "peer":
            frm = origin.get("from", "")
            body = origin.get("body")
            if body is None:
                body = blocks_text(content)
            if not origin.get("senderTaskId"):  # otra sesión (no un subagente propio)
                self.emit({
                    "kind": "recv", "ts": ts, "from": frm,
                    "fromName": origin.get("name", ""), "fromMode": origin.get("fromMode", ""),
                    "msgId": origin.get("msg_id", ""), "text": clip(body),
                })
            else:  # mensaje de un subagente propio (hand-back o SendMessage a main)
                a = self.agent_by_id(frm)
                if a:
                    a["lastActivity"] = ts
                    if str(body).lstrip().startswith("[Subagent hand-back]"):
                        a.update(state="done", endedAt=ts)
                self.emit({
                    "kind": "handback", "ts": ts, "agentId": frm,
                    "name": origin.get("name", ""), "text": clip(body, 8000),
                })
            return

        if kind == "task-notification":
            text = blocks_text(content)
            m = re.search(r"<task-id>([^<]+)</task-id>", text)
            st = re.search(r"<status>([^<]+)</status>", text)
            if m:
                self.bg_shells.pop(m.group(1).strip(), None)
            a = self.agent_by_id(m.group(1).strip()) if m else None
            if a and (not st or st.group(1).strip().lower() not in ("running", "started")):
                a.update(state="done" if not st or st.group(1).strip().lower() == "completed" else st.group(1).strip().lower(), endedAt=ts)
            return

        if kind == "human":
            if not o.get("queued"):    # (uno que se cuela a mitad de turno no interrumpe nada)
                self.inflight.clear()  # un prompt nuevo: lo que quedara a medias se interrumpió
                self.turn_out = {}     # y empieza un turno nuevo
            text = blocks_text(content).strip()
            if not text or text.startswith("<command-") or text.startswith("<local-command"):
                return
            self.emit({"kind": "prompt", "ts": ts, "text": clip(text, 8000)})
            return

        # resultados de herramientas: estado de los SendMessage / ids de subagentes
        if isinstance(content, list):
            for b in content:
                if not isinstance(b, dict) or b.get("type") != "tool_result":
                    continue
                tid = b.get("tool_use_id")
                if tid in self.pending_asks:
                    self.pending_asks.discard(tid)
                    self.emit({"kind": "answer", "ts": ts, "toolId": tid, "isError": bool(b.get("is_error")),
                               "text": clip(blocks_text(b.get("content")), 4000)})
                item = self.inflight.pop(tid, None)
                if item and b.get("is_error") and item.get("name") != "AskUserQuestion":
                    self.err_at = ts
                if item:
                    # solo la respuesta de un Bash lanzado en segundo plano, que empieza así (no una salida que lo mencione)
                    bm = re.match(r"\s*Command running in background with ID:\s*([A-Za-z0-9_-]+)", blocks_text(b.get("content")) or "")
                    if bm:
                        self.bg_shells[bm.group(1)] = {**item, "name": item["name"] + " · 2º plano", "background": True}
                if tid in self.pending_sends:
                    self.pending_sends.pop(tid, None)
                    pr = self.pending_resume.pop(tid, None)
                    if pr:
                        a, sts = pr
                        rtext = blocks_text(b.get("content")) or ""
                        if '"success":true' in rtext.replace(" ", "") and not b.get("is_error"):
                            if a["state"] != "running":
                                a.update(state="running", endedAt=None, resumedAt=sts)
                            a["lastActivity"] = sts
                        elif "stopped" in rtext and a["state"] == "running":
                            a.update(state="stopped", endedAt=sts)
                    self.emit({
                        "kind": "send_result", "ts": ts, "toolId": tid,
                        "isError": bool(b.get("is_error")),
                        "text": clip(blocks_text(b.get("content")), 2000),
                    })
                elif tid in self.pending_spawns:
                    self.pending_spawns.pop(tid, None)
                    rtext = blocks_text(b.get("content")) or ""
                    a = self.agents.get(tid)
                    am = AGENT_ID_RE.search(rtext)
                    if a:
                        if am:
                            a["id"] = am.group(1)
                            self.agent_key[am.group(1)] = tid
                        if "Async agent launched" in rtext and not b.get("is_error"):
                            a["background"] = True
                        else:  # agente en primer plano: su resultado marca el final
                            a.update(state="error" if b.get("is_error") else "done", endedAt=ts)
                    m = am
                    if m:
                        self.emit({"kind": "spawn_result", "ts": ts, "toolId": tid, "agentId": m.group(1)})


# ---------------------------------------------------------------------------
# Puente con tmux: ver la pantalla real de la sesión y escribirle
# ---------------------------------------------------------------------------
# ---- menús de la terminal (permisos, preguntas, confianza en la carpeta…) ----
# Se leen de la pantalla, no del transcript: así los botones del visor coinciden siempre con lo que muestra la
# terminal. El menú es el último bloque de la pantalla: la línea con «❯» y sus hermanas alineadas en la misma
# columna. Solo se buscan cuando el registro dice que la sesión espera respuesta (o está arrancando), porque
# fuera de un menú también hay «❯» (tus mensajes, la caja de texto, sugerencias).
MENU_SEP_RE = re.compile(r"^[\s─━╌┄]+$")
# sin distinguir mayúsculas: Claude Code reciente escribe «enter to confirm · esc to cancel»
MENU_FOOT_RE = re.compile(r"Esc to cancel|Enter to (select|confirm)|to navigate", re.I)
MENU_NUM_RE = re.compile(r"^(\d{1,2})\.\s+(.*)$")
MENU_BOX_RE = re.compile(r"^\[(.)\]\s*(.*)$")
# opción de respuesta libre de las preguntas: no se elige con Enter, se escribe encima (Enter vacío rechaza la pregunta)
# (en versiones recientes de Claude Code se llama «Type something else»)
MENU_FREE_RE = re.compile(r"^Type something(?: else)?\.?$", re.I)
# botón final de las preguntas de casillas: «Submit» o, en los formularios de varias preguntas con pestañas
# de Claude Code reciente, «Next». Va más metido que las opciones y sin número
MENU_ACTION_RE = re.compile(r"^(Submit|Next)$")


def parse_menu(text):
    lines = text.rstrip("\n").split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    lines = lines[-60:]
    k = next((i for i in range(len(lines) - 1, max(-1, len(lines) - 30), -1) if lines[i].lstrip().startswith("❯")), None)
    if k is None:
        return None
    ind = lambda l: len(l) - len(l.lstrip())
    cur = lines[k]
    pos = cur.index("❯")
    col = pos + 1 + ind(cur[pos + 1:])
    if MENU_ACTION_RE.match(cur[col:].strip()):  # en las de casillas, «Submit»/«Next» va más metido: la columna es la de las opciones
        col = next((ind(l) for l in reversed(lines[:k]) if MENU_NUM_RE.match(l.strip())), col)

    def kind(i):
        l = lines[i]
        if i == k:
            return "opt"
        if not l.strip():
            return "blank"
        if MENU_SEP_RE.match(l):
            return "sep"
        if MENU_FOOT_RE.search(l):
            return "foot"
        if ind(l) == col or MENU_ACTION_RE.match(l.strip()):
            return "opt"
        return "desc" if ind(l) > col else "out"

    top = k
    for i in range(k - 1, -1, -1):  # hacia arriba: hasta el título (menos sangrado) o un separador
        t = kind(i)
        if t in ("sep", "out", "foot"):
            break
        if t == "opt":
            top = i
    bottom, hint = k, ""
    for i in range(k + 1, len(lines)):  # hacia abajo: hasta la línea de ayuda; se salta separadores
        t = kind(i)
        if t == "foot":
            hint = lines[i].strip()
            break
        if t == "out":
            return None  # hay algo debajo que no es del menú: no es el último bloque
        if t == "opt":
            bottom = i
    opts, cursor = [], None
    for i in range(top, bottom + 1):
        t = kind(i)
        raw = lines[i][col:].strip() if i == k else lines[i].strip()
        if t == "opt":
            m = MENU_NUM_RE.match(raw)
            label = m.group(2) if m else raw
            b = MENU_BOX_RE.match(label)
            opts.append({"label": (b.group(2) if b else label).strip(), "checked": (b.group(1).strip() != "") if b else None, "desc": ""})
            if i == k:
                cursor = len(opts) - 1
        elif t == "desc" and opts:
            opts[-1]["desc"] = (opts[-1]["desc"] + " " + raw).strip()
    if len(opts) < 2 or cursor is None or not all(o["label"] for o in opts):  # (la caja de texto vacía no es un menú)
        return None
    ctx = []  # lo que hay encima del menú (pregunta, comando…), hasta un separador continuo
    for l in reversed(lines[max(0, top - 14):top]):
        if l.strip() and set(l.strip()) <= set("─━"):
            break
        if l.strip() and not MENU_SEP_RE.match(l):
            ctx.insert(0, l.strip())
    ctx = ctx[-8:]
    return {"options": opts, "cursor": cursor, "title": ctx[-1] if ctx else "", "context": ctx[:-1],
            "multi": any(o["checked"] is not None for o in opts), "hint": hint,
            "sig": "\n".join(o["label"] for o in opts)}


# «✻ Transfiguring… (5m 9s · ↓ 29.6k tokens · esc to interrupt)»: símbolo animado, verbo con «…» y datos entre paréntesis
SPINNER_RE = re.compile(r"^\s*([·✢✳✶✻✽*])\s+(\S[^()]{0,60}?…)\s*\((.{1,120})\)\s*$")
TMUX_SOCKETS = ["clawgraph", None]  # servidor propio de ClawGraph y el tmux por defecto del usuario
ALLOWED_KEYS = {
    "Enter", "Escape", "C-c", "Up", "Down", "Left", "Right", "Tab", "BTab", "Space", "BSpace",
    "1", "2", "3", "4", "5", "6", "7", "8", "9",
    *"abcdefghijklmnopqrstuvwxyz",  # atajos de una letra de los diálogos («s to use this session only»)
}


# Diálogos de Claude Code que no son una lista con «❯» (el deslizador de /effort, por ejemplo): con la sesión
# esperando y sin menú, se muestra al navegador el último bloque de la pantalla (desde la última raya
# horizontal hasta su pie, «… · Enter to save · Esc to cancel») con las teclas que nombra ese pie.
DIALOG_FOOT_RE = re.compile(r"\b(Esc|Enter) to (?!interrupt\b)\w+", re.I)  # «esc to interrupt» es el aviso de que trabaja
DIALOG_RULE_RE = re.compile(r"^\s*[─━▔▁═]{8,}\s*$")
DIALOG_LETTER_RE = re.compile(r"(?:^|·)\s*([a-z])\s+to\s+([^·]+)")


def parse_dialog(text):
    lines = [l.rstrip() for l in text.rstrip("\n").split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    lines = lines[-50:]
    f = next((i for i in range(len(lines) - 1, max(-1, len(lines) - 12), -1) if DIALOG_FOOT_RE.search(lines[i])), None)
    if f is None:
        return None
    top = next((i for i in range(f - 1, max(-1, f - 25), -1) if DIALOG_RULE_RE.match(lines[i])), max(0, f - 14))
    body = [l for l in lines[top + 1 if DIALOG_RULE_RE.match(lines[top]) else top:f]]
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    if not body:
        return None
    ind = lambda l: len(l) - len(l.lstrip())
    title = ""
    rest = [l for l in body[1:] if l.strip()]
    # título a la izquierda y el contenido muy a la derecha («Effort» y su deslizador): se separan
    if rest and len(body[0].strip()) < 50 and min(map(ind, rest)) > ind(body[0]) + 8:
        title, body = body[0].strip(), body[1:]
        while body and not body[0].strip():
            body.pop(0)
    pad = min(ind(l) for l in body if l.strip())
    foot = lines[f].strip()
    keys = []
    for k, pat in (("Left", r"←"), ("Right", r"→"), ("Up", r"↑"), ("Down", r"↓"), ("Tab", r"\bTab\b"), ("Space", r"\b[Ss]pace\b")):
        if re.search(pat, foot) or (k == "Tab" and any(re.search(pat, l) for l in body)):
            keys.append(k)
    letters = [(m.group(1), m.group(2).strip()) for m in DIALOG_LETTER_RE.finditer(foot)]
    return {"title": title, "lines": [l[pad:] for l in body][-20:], "foot": foot, "keys": keys,
            "letters": [{"key": k, "label": v} for k, v in letters][:6], "sig": "\n".join(l.strip() for l in body)[:400]}


# ---- /effort y /model con interfaz propia ----
# Pantallas reales (Claude Code 2.1.339):
#   /effort:  «Effort» / «Faster … Smarter» / «──────▲──────  Ultracode  off» / «low  medium  high  xhigh  max  Tab to toggle»
#             / notas («~1.5x the estimated cost…») / pie «←/→ to adjust · s to use this session only · Enter to save · Esc to cancel»
#             (con Ultracode on el pie pasa a «Enter to use this session only» y desaparece la «s»)
#   /model:   «Select model» / subtítulo / «❯ 2.  Opus 5.5 ✔   For complex work…» … «▸   More models» (▾ desplegado)
#             / «● High effort ←/→ to adjust» (solo con el cursor en un modelo) / pie como el de /effort con «↑/↓ to navigate»
EFFORT_LEVELS = ["low", "medium", "high", "xhigh", "max"]
EFFORT_ROW_RE = re.compile(r"\b(low)\s+(medium)\s+(high)\s+(xhigh)\s+(max)\b")
MODEL_OPT_RE = re.compile(r"^\s*(❯)?\s*(?:(\d{1,2})\.|([▸▾]))\s+(.*?)\s*$")
MODEL_EFFORT_RE = re.compile(r"^\s*\S?\s*([A-Za-z-]+) effort( \(default\))?\s+←/→ to adjust", re.I)


def _dialog_foot(lines):
    f = next((i for i in range(len(lines) - 1, max(-1, len(lines) - 6), -1) if DIALOG_FOOT_RE.search(lines[i])), None)
    if f is None:
        return None, None
    foot = lines[f].strip()
    m = re.search(r"Enter to ([^·]+)", foot, re.I)
    return f, {"foot": foot, "enter": m.group(1).strip() if m else "", "sKey": bool(re.search(r"(?:^|·)\s*s to ", foot))}


def _screen_lines(text, n=50):
    lines = [l.rstrip() for l in text.rstrip("\n").split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    return lines[-n:]


def parse_effort(text):
    lines = _screen_lines(text, 30)
    f, foot = _dialog_foot(lines)
    if f is None:
        return None
    row = next((i for i in range(f - 1, max(0, f - 10), -1) if EFFORT_ROW_RE.search(lines[i])), None)
    if row is None or "▲" not in lines[row - 1]:
        return None
    m = EFFORT_ROW_RE.search(lines[row])
    centers = [(m.start(g) + m.end(g) - 1) / 2 for g in range(1, 6)]
    col = lines[row - 1].index("▲")
    cur = min(range(5), key=lambda i: abs(centers[i] - col))
    uc = re.search(r"Ultracode\s+(on|off)", lines[row - 1])
    notes = [l.strip() for l in lines[row + 1:f] if l.strip()]
    return {"kind": "effort", "title": "Effort", "levels": EFFORT_LEVELS, "current": cur,
            "ultracode": (uc.group(1) == "on") if uc else None, "notes": notes, **foot,
            "sig": "effort"}


def parse_model(text):
    lines = _screen_lines(text, 45)
    t = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].strip() == "Select model"), None)
    if t is None:
        return None
    f, foot = _dialog_foot(lines)
    if f is None or f < t:
        return None
    opts, cursor, effort, sub, expanded = [], None, None, [], False
    for l in lines[t + 1:f]:
        if not l.strip():
            continue
        mo = MODEL_OPT_RE.match(l)
        me = MODEL_EFFORT_RE.match(l)
        if me:
            name = me.group(1).lower().replace("-", "")
            effort = {"level": EFFORT_LEVELS.index(name) if name in EFFORT_LEVELS else None,
                      "name": me.group(1), "default": bool(me.group(2)), "note": ""}
        elif mo and (mo.group(2) or mo.group(3)):
            rest = mo.group(4)
            parts = re.split(r"\s{2,}", rest, maxsplit=1)
            label = parts[0].strip()
            if mo.group(1):
                cursor = len(opts)
            if mo.group(3):
                expanded = mo.group(3) == "▾"
                opts.append({"num": None, "label": label, "desc": "", "current": False, "more": True})
            else:
                opts.append({"num": int(mo.group(2)), "label": label.replace("✔", "").strip(), "current": "✔" in label,
                             "desc": parts[1].strip() if len(parts) > 1 else "", "more": False})
        elif effort and not effort["note"]:
            effort["note"] = l.strip()
        elif not opts:
            sub.append(l.strip())
    if len(opts) < 2 or cursor is None:
        return None
    return {"kind": "model", "title": "Select model", "subtitle": " ".join(sub), "options": opts, "cursor": cursor,
            "expanded": expanded, "effort": effort, **foot, "sig": "model"}


# /usage (y /status, /config, /stats): el panel «Settings» de Claude Code con pestañas Status · Config · Usage
# · Stats (←/→ cambia, en círculo). La pestaña activa solo se distingue por el color de fondo, así que se lee la
# pantalla con colores (capture-pane -e). En Stats, ↓ baja a las subpestañas Overview · Models (allí ←/→ cambia
# entre ellas y ↑ vuelve arriba) y «r» cambia el periodo (All time · Last 7 days · Last 30 days, en negrita el activo).
SETTINGS_HEAD_RE = re.compile(r"^\s*Settings\s{2,}(\S.*?)\s*$")
SGR_BG_RE = re.compile(r"\x1b\[48;5;\d+m\s*([^\x1b]+?)\s*\x1b\[0m")
SGR_BOLD_RE = re.compile(r"\x1b\[1m\x1b\[38;5;\d+m([^\x1b]+?)\x1b\[0m")
SETTINGS_RANGES = ["All time", "Last 7 days", "Last 30 days"]


def strip_ansi(text):
    return ANSI_RE.sub("", text)


def parse_settings(raw):
    rlines = raw.rstrip("\n").split("\n")
    plines = [strip_ansi(l).rstrip() for l in rlines]
    while plines and not plines[-1].strip():
        plines.pop()
    n = len(plines)
    h = next((i for i in range(n - 1, max(-1, n - 60), -1) if SETTINGS_HEAD_RE.match(plines[i])), None)
    if h is None:
        return None
    tabs = re.split(r"\s{2,}", SETTINGS_HEAD_RE.match(plines[h]).group(1).strip())
    if "Usage" not in tabs or "Status" not in tabs:
        return None
    f, foot = _dialog_foot(plines)
    if f is None or f <= h:
        return None
    hl = SGR_BG_RE.search(rlines[h])
    tab = hl.group(1).strip() if hl and hl.group(1).strip() in tabs else None
    body = plines[h + 1:f]
    rbody = rlines[h + 1:f]
    txt = "\n".join(body)
    if tab is None:  # sin colores: por el contenido
        tab = ("Config" if "⌕ Search settings" in txt else "Status" if re.search(r"^\s*Version:", txt, re.M)
               else "Stats" if re.search(r"Overview\s+Models", txt) else "Usage" if "% used" in txt else None)
    sub = rng = None
    subtabs = []
    for i, l in enumerate(body):
        if re.match(r"^\s*Overview\s+Models\s*$", l):
            subtabs = ["Overview", "Models"]
            m = SGR_BG_RE.search(rbody[i])
            sub = m.group(1).strip() if m else None
        elif l.strip() == " · ".join(SETTINGS_RANGES):
            m = SGR_BOLD_RE.search(rbody[i])
            rng = m.group(1).strip() if m and m.group(1).strip() in SETTINGS_RANGES else None
    if subtabs and sub is None:  # con el foco arriba la subpestaña no se colorea: por el contenido
        sub = "Models" if "Tokens per day" in txt or re.search(r"of \d+ models", txt) else "Overview"
    while body and not body[0].strip():
        body.pop(0)
    pad = min((len(l) - len(l.lstrip()) for l in body if l.strip()), default=0)
    letters = [{"key": m.group(1), "label": m.group(2).strip()} for m in DIALOG_LETTER_RE.finditer(foot["foot"])]
    return {"kind": "settings", "tabs": tabs, "tab": tab, "subtabs": subtabs, "subtab": sub, "ranges": SETTINGS_RANGES if rng else [],
            "range": rng, "focus": "sub" if "↑ to navigate" in foot["foot"] else "main",
            "lines": [l[pad:] for l in body], "foot": foot["foot"], "letters": letters, "sig": "settings"}


def parse_special(raw):
    """Las pantallas con interfaz propia: inconfundibles, se pueden buscar aunque el registro aún no diga «en espera»."""
    plain = strip_ansi(raw)
    return parse_effort(plain) or parse_model(plain) or parse_settings(raw)


def parse_screen(raw):
    """(menú, diálogo) de la pantalla (con colores) de una sesión que espera: primero las interfaces propias
    (/effort, /model, /usage), luego los menús con «❯» y, si no, el diálogo genérico."""
    dg = parse_special(raw)
    if dg:
        return None, dg
    text = strip_ansi(raw)
    m = parse_menu(text)
    return m, (None if m else parse_dialog(text))


def run(cmd, data=None, timeout=5):
    import subprocess
    return subprocess.run(cmd, input=data, capture_output=True, timeout=timeout)


# Cambios sin commitear de cada carpeta (el número de «Source Control» de VS Code). git status en /mnt/c
# tarda segundos, así que lo hace su propio hilo (git_loop) cada GIT_STATUS_EVERY s, nunca el tick.
# --no-optional-locks: no toma index.lock (no estorba un commit de la sesión); core.fsmonitor=false: que la
# configuración del repo no pueda hacer que el visor ejecute nada.
GIT_STATUS_EVERY = 10.0


def git_changes(cwd):
    """{total, modified, added, deleted, renamed, conflicts, staged} o None si no es un repo git."""
    try:
        r = run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", cwd,
                 "status", "--porcelain=v1", "-z", "-uall"], timeout=20)
    except Exception:
        return None
    if r.returncode != 0:
        return None
    c = {"total": 0, "modified": 0, "added": 0, "deleted": 0, "renamed": 0, "conflicts": 0, "staged": 0}
    parts = r.stdout.decode("utf-8", "replace").split("\0")
    i = 0
    while i < len(parts):
        e = parts[i]
        i += 1
        if len(e) < 4:
            continue
        x, y = e[0], e[1]
        if x in "RC":
            i += 1  # el renombrado lleva detrás la ruta de origen
        c["total"] += 1
        if x == "U" or y == "U" or (x == y and x in "AD"):
            c["conflicts"] += 1
        elif x == "?" or x == "A":
            c["added"] += 1
        elif "D" in (x, y):
            c["deleted"] += 1
        elif x in "RC":
            c["renamed"] += 1
        else:
            c["modified"] += 1
        if x not in " ?":
            c["staged"] += 1
    return c


GIT_SAFE = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false"]
CHANGES_MAX = 2000         # ficheros como mucho en la lista de cambios
CHANGES_COUNT_MAX = 1 << 20  # los nuevos (sin seguimiento) se cuentan las líneas si no pasan de 1 MB


def git_files(cwd):
    """Los ficheros cambiados sin commitear de la carpeta, para el modal del contador: [{path, orig, kind, staged,
    add, del}] con kind = modified | added | deleted | renamed | conflict y las líneas (+/−; None si es binario o
    no se ha podido contar). Igual que git_changes, más un git diff --numstat contra HEAD (sin diff ni textconv
    externos: la configuración del repo no puede hacer que el visor ejecute nada)."""
    r = run(GIT_SAFE + ["-C", cwd, "status", "--porcelain=v1", "-z", "-uall"], timeout=30)
    if r.returncode != 0:
        return None
    files, parts, i = [], r.stdout.decode("utf-8", "replace").split("\0"), 0
    while i < len(parts):
        e = parts[i]
        i += 1
        if len(e) < 4:
            continue
        x, y, path, orig = e[0], e[1], e[3:], None
        if x in "RC":
            orig = parts[i] if i < len(parts) else None
            i += 1
        if x == "U" or y == "U" or (x == y and x in "AD"):
            kind = "conflict"
        elif x == "?" or x == "A":
            kind = "added"
        elif "D" in (x, y):
            kind = "deleted"
        elif x in "RC":
            kind = "renamed"
        else:
            kind = "modified"
        files.append({"path": path, "orig": orig, "kind": kind, "staged": x not in " ?", "untracked": x == "?",
                      "add": None, "del": None})
    truncated = len(files) > CHANGES_MAX
    files = files[:CHANGES_MAX]
    stats = {}
    try:  # sin HEAD (repo recién creado) falla: se quedan sin líneas
        r = run(GIT_SAFE + ["-C", cwd, "diff", "HEAD", "--numstat", "-z", "--no-ext-diff", "--no-textconv", "--no-color"], timeout=30)
        if r.returncode == 0:
            parts, i = r.stdout.decode("utf-8", "replace").split("\0"), 0
            while i < len(parts):
                f = parts[i].split("\t")
                i += 1
                if len(f) < 3:
                    continue
                a, d, path = f[0], f[1], f[2]
                if not path:  # renombrado: detrás van el origen y el destino
                    path = parts[i + 1] if i + 1 < len(parts) else ""
                    i += 2
                stats[path] = (None if a == "-" else int(a), None if d == "-" else int(d))
    except Exception:
        pass
    root = cwd
    try:
        r = run(GIT_SAFE + ["-C", cwd, "rev-parse", "--show-toplevel"], timeout=10)
        if r.returncode == 0:
            root = r.stdout.decode("utf-8", "replace").strip() or cwd
    except Exception:
        pass
    for f in files:
        if f["path"] in stats:
            f["add"], f["del"] = stats[f["path"]]
        elif f["untracked"]:  # nuevo sin seguimiento: sus líneas, si es texto y no muy grande
            try:
                full = os.path.join(root, f["path"])
                if os.path.isfile(full) and not os.path.islink(full) and os.path.getsize(full) <= CHANGES_COUNT_MAX:
                    with open(full, "rb") as fh:
                        data = fh.read()
                    if b"\0" not in data:
                        f["add"], f["del"] = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0), 0
            except OSError:
                pass
    return {"files": files, "truncated": truncated}


def tmux_cmd(sock, *args):
    base = ["tmux"] + (["-L", sock] if sock else [])
    return base + list(args)


def proc_ancestors(pid):
    out = []
    for _ in range(30):
        try:
            with open(f"/proc/{pid}/stat") as f:
                stat = f.read()
            ppid = int(stat.rsplit(")", 1)[1].split()[1])
        except Exception:
            break
        if ppid <= 1:
            break
        out.append(ppid)
        pid = ppid
    return out


def tmux_panes():
    """Lista [(socket, pane_id, pane_pid, session_name)] de todos los servidores tmux conocidos."""
    panes = []
    if not sys.platform.startswith("linux"):
        return panes
    for sock in TMUX_SOCKETS:
        try:
            r = run(tmux_cmd(sock, "list-panes", "-a", "-F", "#{pane_id}\t#{pane_pid}\t#{session_name}"))
        except Exception:
            continue
        if r.returncode != 0:
            continue
        for line in r.stdout.decode("utf-8", "replace").splitlines():
            parts = line.split("\t")
            if len(parts) == 3 and parts[1].isdigit():
                panes.append((sock, parts[0], int(parts[1]), parts[2]))
    return panes


# ---------------------------------------------------------------------------
# GitHub (gh CLI): PRs abiertas de los repos de las sesiones y merge
# ---------------------------------------------------------------------------
PR_REFRESH_SECONDS = 60
PR_FIELDS = ("number,title,url,author,headRefName,baseRefName,headRefOid,isDraft,reviewDecision,"
             "mergeable,mergeStateStatus,statusCheckRollup,updatedAt,createdAt,labels,additions,deletions,changedFiles")
REPO_FIELDS = "mergeCommitAllowed,squashMergeAllowed,rebaseMergeAllowed,deleteBranchOnMerge,viewerPermission,defaultBranchRef"
MERGE_METHODS = {"merge": "--merge", "squash": "--squash", "rebase": "--rebase"}


def gh(*args, timeout=40):
    env = dict(os.environ, GH_PROMPT_DISABLED="1", NO_COLOR="1", GH_NO_UPDATE_NOTIFIER="1")
    import subprocess
    # cwd = carpeta de ClawGraph (no es un repo): gh nunca toca los working trees de las sesiones
    return subprocess.run(["gh", *args], capture_output=True, timeout=timeout, cwd=HERE, env=env)


def summarize_checks(rollup):
    ok = fail = pend = skip = 0
    failing, pending = [], []
    for c in rollup or []:
        name = c.get("name") or c.get("context") or "?"
        if c.get("__typename") == "StatusContext":
            st = (c.get("state") or "").upper()
            res = {"SUCCESS": "ok", "FAILURE": "fail", "ERROR": "fail"}.get(st, "pend")
        else:
            if (c.get("status") or "").upper() != "COMPLETED":
                res = "pend"
            else:
                concl = (c.get("conclusion") or "").upper()
                res = "ok" if concl in ("SUCCESS", "NEUTRAL") else "skip" if concl == "SKIPPED" else "fail"
        if res == "ok":
            ok += 1
        elif res == "fail":
            fail += 1
            failing.append(name)
        elif res == "skip":
            skip += 1
        else:
            pend += 1
            pending.append(name)
    return {"ok": ok, "fail": fail, "pending": pend, "skipped": skip, "failing": failing[:12], "pendingNames": pending[:12]}


def fetch_repo(repo):
    """Devuelve {'prs': [...], 'settings': {...}} o {'error': ...}."""
    try:
        r = gh("pr", "list", "-R", repo, "--state", "open", "--limit", "50", "--json", PR_FIELDS)
        if r.returncode != 0:
            return {"error": r.stderr.decode("utf-8", "replace").strip()[:500]}
        prs = json.loads(r.stdout or b"[]")
        s = gh("repo", "view", repo, "--json", REPO_FIELDS)
        settings = json.loads(s.stdout) if s.returncode == 0 else {}
    except Exception as e:
        return {"error": str(e)}
    out = []
    for p in prs:
        out.append({
            "number": p.get("number"), "title": p.get("title"), "url": p.get("url"),
            "author": (p.get("author") or {}).get("login"),
            "head": p.get("headRefName"), "base": p.get("baseRefName"), "headOid": p.get("headRefOid"),
            "draft": p.get("isDraft"), "review": p.get("reviewDecision") or "",
            "mergeable": p.get("mergeable"), "mergeState": p.get("mergeStateStatus"),
            "checks": summarize_checks(p.get("statusCheckRollup")),
            "updatedAt": iso_to_ms(p.get("updatedAt")), "createdAt": iso_to_ms(p.get("createdAt")),
            "labels": [l.get("name") for l in p.get("labels") or []],
            "additions": p.get("additions"), "deletions": p.get("deletions"), "files": p.get("changedFiles"),
        })
    return {"prs": out, "settings": {
        "merge": settings.get("mergeCommitAllowed", True),
        "squash": settings.get("squashMergeAllowed", True),
        "rebase": settings.get("rebaseMergeAllowed", True),
        "deleteBranchOnMerge": settings.get("deleteBranchOnMerge", False),
        "permission": settings.get("viewerPermission", ""),
        "defaultBranch": (settings.get("defaultBranchRef") or {}).get("name", ""),
    }}


# ---------------------------------------------------------------------------
# Arrancar sesiones nuevas desde el navegador (dentro de tmux "clawgraph")
# ---------------------------------------------------------------------------
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def read_head_tail(path, head=65536, tail=131072):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        h = f.read(min(size, head))
        if size > head:
            f.seek(max(head, size - tail))
            t = f.read()
        else:
            t = h
    return h, t


def transcript_summary(path):
    """(cwd, título) de un transcript leyendo solo su principio y su final."""
    h, t = read_head_tail(path)
    cwd = None
    for raw in h.split(b"\n"):
        if b'"cwd"' in raw:
            try:
                cwd = json.loads(raw).get("cwd")
            except Exception:
                continue
            if cwd:
                break
    titles = {}
    for raw in t.split(b"\n"):
        for key, field in ((b'"custom-title"', "customTitle"), (b'"ai-title"', "aiTitle"), (b'"last-prompt"', "lastPrompt")):
            if raw.startswith(b'{"type":' + key):
                try:
                    titles[field] = json.loads(raw).get(field)
                except Exception:
                    pass
    title = titles.get("customTitle") or titles.get("aiTitle") or titles.get("lastPrompt") or ""
    return cwd, " ".join(str(title).split())[:140]


def is_claude_proc(pid):
    """¿El proceso es Claude Code? (el ejecutable «claude», o node con el script «claude» como primer argumento)."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            argv = f.read().split(b"\0")[:2]
    except OSError:
        return False
    return any(os.path.basename(a.decode("utf-8", "replace")) == "claude" for a in argv)


class Store:
    def __init__(self, roots):
        self.roots = roots
        self.lock = threading.Lock()
        self.events = []
        self.seq = 0
        self.sessions = {}     # sid -> info
        self.transcripts = {}  # sid -> Transcript
        self.ready = False
        self.last_tmux = 0
        self.repos = {}        # "owner/repo" -> {prs, settings, fetchedAt, error, loading}
        self.repo_lock = threading.Lock()
        self.refresh_now = threading.Event()
        self.summary_cache = {}  # ruta -> (mtime, cwd, título)
        self.launch_cache = (0, None)
        self.index_cache = (0, None)
        self.shutdown_pending = None  # {client, at, sessions}: al cerrar la ventana de la app (con margen)
        self.clients = {}        # id de ventana -> última consulta (para no apagar el servidor con otra ventana abierta)
        self.screen_at = {}      # sid -> momento de la última lectura de pantalla hecha tras una acción (screen_now)
        self.launched = {}       # sesión tmux -> {cwd, ts}: arrancadas desde el visor y aún sin registrar
        self.gitchg = {}         # carpeta -> cambios sin commitear (git_loop)
        self.cmd_cache = {}      # carpeta -> {at, busy, list, error}: comandos «/» (probe_commands)
        self.cmd_lock = threading.Lock()

    def add_event(self, ev):
        with self.lock:
            self.seq += 1
            ev["seq"] = self.seq
            self.events.append(ev)

    # ---- descubrimiento de sesiones -------------------------------------
    def scan_registry(self):
        seen = set()
        for root in self.roots:
            for path in glob.glob(os.path.join(root, "sessions", "*.json")):
                try:
                    with open(path, encoding="utf-8") as f:
                        info = json.load(f)
                except Exception:
                    continue
                sid = info.get("sessionId")
                if not sid:
                    continue
                alive = self.pid_alive(info)
                if alive is False:
                    continue
                seen.add(sid)
                prev = self.sessions.get(sid, {})
                # una sesión nueva mientras hay alguna «arrancando»: scan_tmux en esta misma vuelta (y no a los 3 s), para
                # que la provisional tmux:<nombre> desaparezca a la vez que aparece la real y no salgan dos nodos
                if not prev and self.launched:
                    self.last_tmux = 0
                sock = info.get("messagingSocketPath") or ""
                socks = set(prev.get("sockets", []))
                if sock:
                    socks.add(sock)
                names = set(prev.get("names", []))
                if info.get("name"):
                    names.add(info["name"])
                self.sessions[sid] = {
                    **prev,
                    "id": sid,
                    "name": info.get("name") or prev.get("name") or sid[:8],
                    "names": sorted(names),
                    "cwd": info.get("cwd", ""),
                    "pid": info.get("pid"),
                    "status": info.get("status", "unknown"),
                    "statusSince": info.get("statusUpdatedAt"),
                    "waitingFor": info.get("waitingFor") if info.get("status") == "waiting" else None,
                    "startedAt": info.get("startedAt"),
                    "entrypoint": info.get("entrypoint", ""),
                    "kind": info.get("kind", ""),
                    "sockets": sorted(socks),
                    "live": True,
                    "root": root,
                }
                if sid not in self.transcripts:
                    t = self.find_transcript(root, sid)
                    if t:
                        self.transcripts[sid] = Transcript(t, sid, self)
        for sid, s in self.sessions.items():
            if sid not in seen and s.get("live") and not sid.startswith("tmux:"):
                s["live"] = False
                s["status"] = "ended"
                s["pane"] = None

    def scan_git(self):
        for sid, s in self.sessions.items():
            t = self.transcripts.get(sid)
            cwd = (t.cwd if t and t.cwd else None) or s.get("cwd")
            s["curCwd"] = cwd
            live_branch = read_git_branch(cwd) if s.get("live") else None
            s["branch"] = live_branch or (t.branch if t else None)
            s["transcriptBranch"] = t.branch if t else None
            if t and t.context:
                w = context_window(t.context["model"], t.context["used"])
                s["context"] = {**t.context, "window": w, "pct": round(100 * t.context["used"] / w, 1)}
            else:
                s["context"] = None
            s["cost"] = t.cost if t else None
            s["llm"] = t.llm if t else None
            s["toolErrAt"] = t.err_at if t else None
            s["textAt"] = t.text_at if t else None
            # tiempos de la ejecución actual de la sesión (desde que se abrió o se retomó)
            run_start = s.get("startedAt") or 0
            worked = sum(d for ts_, d in (t.turns if t else []) if ts_ >= run_start)
            if s.get("live") and s.get("status") == "busy" and s.get("statusSince"):
                worked += max(0, now_ms() - s["statusSince"])  # turno en curso
            s["times"] = {"openSince": run_start or None, "workedMs": worked,
                          "turnSince": s.get("statusSince") if s.get("status") == "busy" else None}
            s["turnTokens"] = sum(t.turn_out.values()) if t and s.get("status") in ("busy", "shell") else None
            busy = s.get("live") and s.get("status") in ("busy", "shell", "waiting")
            # lo lanzado antes del arranque actual del proceso (p. ej. antes de un `claude -r`) ya no existe
            since = (s.get("startedAt") or 0) - 60_000
            s["running"] = sorted([x for x in [*t.inflight.values(), *t.bg_shells.values()] if (x["ts"] or 0) >= since],
                                  key=lambda x: x["ts"] or 0) if (t and busy) else []
            s["changes"] = self.gitchg.get(cwd) if s.get("live") and cwd else None
            s["repo"] = read_github_repo(cwd)
            if s["repo"] and s.get("live"):
                with self.repo_lock:
                    self.repos.setdefault(s["repo"], {"prs": [], "settings": {}, "fetchedAt": 0, "error": None, "loading": False})

    # ---- PRs -------------------------------------------------------------
    def known_repos(self):
        return {s["repo"] for s in self.sessions.values() if s.get("repo") and s.get("live")}

    def refresh_repo(self, repo):
        with self.repo_lock:
            ent = self.repos.setdefault(repo, {"prs": [], "settings": {}, "fetchedAt": 0, "error": None})
            ent["loading"] = True
        res = fetch_repo(repo)
        with self.repo_lock:
            ent["loading"] = False
            ent["fetchedAt"] = now_ms()
            if "error" in res:
                ent["error"] = res["error"]
            else:
                ent.update(prs=res["prs"], settings=res["settings"], error=None)

    def git_loop(self):
        """Cuenta los cambios sin commitear de las carpetas de las sesiones abiertas (ver git_changes)."""
        while True:
            try:
                cwds = {s.get("curCwd") for s in list(self.sessions.values()) if s.get("live") and s.get("curCwd")}
                for cwd in cwds:
                    if os.path.isdir(cwd):
                        self.gitchg[cwd] = git_changes(cwd)
                for k in [k for k in self.gitchg if k not in cwds]:
                    self.gitchg.pop(k, None)
            except Exception as e:  # que un repo raro no pare el hilo
                print(f"[git] {e}", flush=True)
            time.sleep(GIT_STATUS_EVERY)

    def pr_loop(self):
        while True:
            for repo in sorted(self.known_repos()):
                ent = self.repos.get(repo) or {}
                if now_ms() - (ent.get("fetchedAt") or 0) >= PR_REFRESH_SECONDS * 1000 or ent.get("force"):
                    ent.pop("force", None)
                    try:
                        self.refresh_repo(repo)
                    except Exception as e:
                        print(f"[warn] PRs {repo}: {e}", file=sys.stderr)
            self.refresh_now.wait(5)
            self.refresh_now.clear()

    def request_refresh(self, repo=None):
        with self.repo_lock:
            for r, ent in self.repos.items():
                if repo is None or r == repo:
                    ent["force"] = True
        self.refresh_now.set()

    def merge(self, body):
        repo = str(body.get("repo") or "")
        if repo not in self.known_repos():
            return {"ok": False, "error": "Repositorio desconocido: solo se puede mergear en repos de las sesiones abiertas."}
        try:
            number = int(body.get("number"))
        except Exception:
            return {"ok": False, "error": "Número de PR inválido."}
        method = body.get("method")
        if method not in MERGE_METHODS:
            return {"ok": False, "error": "Método de merge inválido."}
        settings = (self.repos.get(repo) or {}).get("settings") or {}
        if settings and not settings.get(method, False):
            return {"ok": False, "error": f"El repositorio no permite '{method}'."}
        oid = str(body.get("headOid") or "")
        if not re.fullmatch(r"[0-9a-f]{40}", oid):
            return {"ok": False, "error": "Falta el commit HEAD de la PR."}
        args = ["pr", "merge", str(number), "-R", repo, MERGE_METHODS[method], "--match-head-commit", oid]
        if body.get("deleteBranch"):
            args.append("--delete-branch")
        try:
            r = gh(*args, timeout=90)
        except Exception as e:
            return {"ok": False, "error": str(e)}
        out = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
        print(f"[merge] {repo}#{number} {method} -> rc={r.returncode} {out[:200]}", flush=True)
        self.request_refresh(repo)
        return {"ok": r.returncode == 0, "output": out[:2000], "error": "" if r.returncode == 0 else out[:2000]}

    def scan_agents(self):
        """Enlaza los subagentes con sus ficheros subagents/agent-<id>.jsonl y expone los activos/recientes."""
        now = now_ms()
        for sid, s in self.sessions.items():
            t = self.transcripts.get(sid)
            if not t:
                s["agents"] = []
                continue
            d = os.path.join(os.path.dirname(t.path), sid, "subagents")
            try:
                names = os.listdir(d)
            except OSError:
                names = []
            for n in names:
                if n.endswith(".meta.json") and n not in t.meta_seen:
                    t.meta_seen.add(n)
                    try:
                        with open(os.path.join(d, n), encoding="utf-8") as f:
                            meta = json.load(f)
                    except Exception:
                        continue
                    a = t.agents.get(meta.get("toolUseId"))
                    if a:
                        aid = n[len("agent-"):-len(".meta.json")]
                        a["id"] = a["id"] or aid
                        t.agent_key[aid] = a["key"]
                        a["type"] = meta.get("agentType") or a["type"]
                        a["background"] = meta.get("requestShape") == "background" or a["background"]
            out = []
            start = s.get("startedAt") or 0
            for a in t.agents.values():
                if a["id"]:
                    try:
                        a["lastActivity"] = max(a["lastActivity"] or 0, int(os.path.getmtime(os.path.join(d, f"agent-{a['id']}.jsonl")) * 1000))
                    except OSError:
                        pass
                running = a["state"] == "running"
                a["current"] = self.agent_current(d, a) if running and a["id"] else None
                pub = {k: v for k, v in a.items() if not k.startswith("_")}
                if running and s.get("live") and (a["resumedAt"] if a.get("resumedAt") else a["startedAt"] or 0) >= start - 60_000:
                    out.append(pub)
                elif not running and a.get("endedAt") and now - a["endedAt"] < 10 * 60_000:
                    out.append(pub)
            out.sort(key=lambda a: (a["state"] != "running", -(a["startedAt"] or 0)))
            s["agents"] = out[:12]

    def agent_current(self, d, a):
        """Herramienta que está ejecutando ahora un subagente (última tool_use sin resultado)."""
        path = os.path.join(d, f"agent-{a['id']}.jsonl")
        try:
            mt = os.path.getmtime(path)
            if a.get("_cur_mtime") == mt:
                return a.get("current")
            size = os.path.getsize(path)
            with open(path, "rb") as f:
                f.seek(max(0, size - 262144))
                data = f.read()
        except OSError:
            return None
        pending = {}
        for raw in data.split(b"\n")[1:]:
            if b'"tool_use"' not in raw and b'"tool_result"' not in raw:
                continue
            try:
                o = json.loads(raw)
            except Exception:
                continue
            c = (o.get("message") or {}).get("content")
            if not isinstance(c, list):
                continue
            for b in c:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    pending[b.get("id")] = {"name": b.get("name"), "text": tool_brief(b.get("name"), b.get("input") or {}),
                                            "ts": iso_to_ms(o.get("timestamp"))}
                elif b.get("type") == "tool_result":
                    pending.pop(b.get("tool_use_id"), None)
        cur = list(pending.values())[-1] if pending else None
        a["_cur_mtime"] = mt
        return cur

    def agent_feed(self, sid, aid, offset):
        """Actividad de un subagente leída de subagents/agent-<id>.jsonl a partir de un offset en bytes."""
        if not UUID_RE.match(sid or "") or not AGENT_FILE_ID_RE.match(aid or ""):
            return {"ok": False, "error": "Subagente no válido."}
        meta, path = None, None
        with self.lock:
            t = self.transcripts.get(sid)
            if t:
                path = os.path.join(os.path.dirname(t.path), sid, "subagents", f"agent-{aid}.jsonl")
                a = t.agent_by_id(aid)
                if a:
                    meta = {k: v for k, v in a.items() if not k.startswith("_")}
        if not path or not os.path.isfile(path):
            hits = [h for r in self.roots for h in glob.glob(os.path.join(r, "projects", "*", sid, "subagents", f"agent-{aid}.jsonl"))]
            path = hits[0] if hits else None
        if not path:
            return {"ok": False, "error": "No encuentro el transcript de este subagente (puede que aún no haya escrito nada)."}
        try:
            size = os.path.getsize(path)
            reset = offset > size  # el fichero se ha reescrito: se empieza de nuevo
            if reset:
                offset = 0
            start, skipped = offset, False
            if offset == 0 and size > AGENT_FEED_MAX:  # muy largo: solo el final
                start, skipped = size - AGENT_FEED_MAX, True
            with open(path, "rb") as f:
                f.seek(start)
                data = f.read(min(AGENT_FEED_MAX, size - start))
        except OSError as e:
            return {"ok": False, "error": str(e)}
        if skipped:  # la primera línea estará cortada
            nl = data.find(b"\n")
            start, data = (start + nl + 1, data[nl + 1:]) if nl >= 0 else (start, b"")
        last = data.rfind(b"\n")
        complete = data[:last + 1] if last >= 0 else b""
        items, model, used = agent_feed_items(complete.split(b"\n"))
        nxt = start + len(complete)
        if last < 0 and len(data) >= AGENT_FEED_MAX:  # una sola línea gigante: se salta hasta el siguiente salto
            nxt = self.skip_line(path, start + len(data), size)
            items.append({"k": "note", "ts": None, "text": "(se ha omitido un registro demasiado grande)"})
            last = 0
        return {"ok": True, "items": items, "next": nxt, "more": nxt < size and last >= 0,
                "reset": reset or offset == 0, "skipped": skipped, "meta": meta,
                "model": model, "used": used, "window": context_window(model, used or 0) if model else None,
                "mtime": int(os.path.getmtime(path) * 1000)}

    @staticmethod
    def skip_line(path, pos, size):
        """Posición justo después del siguiente salto de línea a partir de pos (o pos si no lo hay aún)."""
        try:
            with open(path, "rb") as f:
                f.seek(pos)
                while pos < size:
                    chunk = f.read(1 << 20)
                    if not chunk:
                        break
                    nl = chunk.find(b"\n")
                    if nl >= 0:
                        return pos + nl + 1
                    pos += len(chunk)
        except OSError:
            pass
        return pos

    def scan_tmux(self):
        panes = tmux_panes()
        for s in self.sessions.values():
            s["pane"] = None
            pid = s.get("pid")
            if not s.get("live") or not pid:
                continue
            chain = {int(pid), *proc_ancestors(int(pid))}
            for sock, pane_id, pane_pid, sess_name in panes:
                if pane_pid in chain:
                    s["pane"] = {"socket": sock or "default", "id": pane_id, "tmuxSession": sess_name}
                    break
        # Claude no se registra hasta pasar la pregunta de confianza de la carpeta: mientras tanto
        # mostramos la sesión tmux como "arrancando" para poder ver su pantalla y contestar desde aquí.
        registered = {s["pane"]["tmuxSession"] for k, s in self.sessions.items() if s.get("pane") and not k.startswith("tmux:")}
        # también las que no arrancó este servidor (cgclaude en una carpeta nueva, o el visor reiniciado mientras
        # esperaban): en nuestro tmux, un «claude» que aún no está en el registro
        for sock, _pid, ppid, sn in panes:
            if sock == "clawgraph" and sn not in registered and sn not in self.launched and is_claude_proc(ppid):
                try:
                    cwd = os.readlink(f"/proc/{ppid}/cwd")
                except OSError:
                    continue
                self.launched[sn] = {"cwd": cwd, "ts": now_ms(), "found": True}
        for name, info in list(self.launched.items()):
            key = "tmux:" + name
            pane = next(((sock, pid_, ppid) for sock, pid_, ppid, sn in panes if sn == name and sock == "clawgraph"), None)
            if name in registered or not pane or (not info.get("found") and now_ms() - info["ts"] > 30 * 60_000):
                self.launched.pop(name, None)
                self.sessions.pop(key, None)
                continue
            prev = self.sessions.get(key) or {}
            self.sessions[key] = {
                "menu": prev.get("menu"), "dialog": prev.get("dialog"),  # el último leído de su pantalla (scan_spinners lo actualiza), para que no parpadee
                "id": key, "name": f"{os.path.basename(info['cwd'].rstrip('/')) or 'claude'} (arrancando)", "names": [],
                "cwd": info["cwd"], "curCwd": info["cwd"], "pid": pane[2], "status": "starting", "statusSince": info["ts"],
                "startedAt": info["ts"], "live": True, "sockets": [], "agents": [], "running": [], "context": None,
                "branch": read_git_branch(info["cwd"]), "repo": None, "launching": True,
                "pane": {"socket": "clawgraph", "id": pane[1], "tmuxSession": name},
            }

    @staticmethod
    def pid_alive(info):
        dom = info.get("pidDomain") or ""
        pid = info.get("pid")
        if dom.startswith("linux") and sys.platform.startswith("linux") and pid:
            try:
                with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
                    stat = f.read()
            except OSError:
                return False
            # Tras reiniciar, el PID de un registro antiguo puede ser ya de otro proceso: se compara también
            # la hora de arranque del proceso (campo 22 de /proc/<pid>/stat, que Claude guarda como procStart).
            ps = str(info.get("procStart") or "")
            if ps:
                fields = stat[stat.rfind(")") + 2:].split()  # tras "(comm) " empieza el campo 3
                return len(fields) > 19 and fields[19] == ps
            return True
        return None  # no se puede comprobar: nos fiamos del fichero

    @staticmethod
    def find_transcript(root, sid):
        hits = glob.glob(os.path.join(root, "projects", "*", f"{sid}.jsonl"))
        if not hits:
            return None
        return max(hits, key=lambda p: os.path.getmtime(p))

    def check_shutdown(self):
        p = self.shutdown_pending
        if p and time.time() >= p["at"]:
            self.shutdown_pending = None
            if p["sessions"]:
                self.kill_sessions()
            self.exit_server(p["client"])

    def seen_client(self, client):
        if client and re.match(r"^[A-Za-z0-9_-]{8,64}$", client):
            now = time.time()
            self.clients[client] = now
            if len(self.clients) > 200:
                self.clients = {c: t for c, t in self.clients.items() if now - t < 60}

    def exit_server(self, client):
        """Cerrada la ventana de la app, el servidor se apaga, salvo en modo remoto o con otra ventana abierta."""
        if REMOTE_KEY:
            print("[salir] modo remoto: el servidor sigue en marcha para los otros dispositivos", flush=True)
            return
        now = time.time()
        if any(c != client and now - t < CLIENT_ALIVE for c, t in self.clients.items()):
            print("[salir] hay otra ventana abierta: el servidor sigue en marcha", flush=True)
            return
        print("[salir] ventana de la app cerrada: se apaga el servidor", flush=True)
        os._exit(0)

    def tick(self):
        self.check_shutdown()
        self.scan_registry()
        for t in list(self.transcripts.values()):
            t.poll()
        self.scan_git()
        self.scan_agents()
        if time.time() - self.last_tmux > 3:
            self.scan_tmux()
            self.last_tmux = time.time()
        self.scan_spinners()
        self.ready = True

    def scan_spinners(self):
        """Línea de estado de Claude mientras trabaja («· Transfiguring… (5m 9s · ↓ 29.6k tokens)»), leída de la
        pantalla de las sesiones que corren en tmux. Sin tmux, el navegador la compone con turnSince y turnTokens."""
        for s in list(self.sessions.values()):
            p = s.get("pane")
            asks = bool(s.get("live") and p and (s.get("status") == "waiting" or s.get("launching")))
            # (lo leído hace nada tras una acción se respeta: el registro tarda en marcar «en espera»)
            if not asks and time.time() - self.screen_at.get(s.get("id"), 0) > 3:
                s["menu"] = s["dialog"] = None
            if not (s.get("live") and p and (s.get("status") in ("busy", "shell") or asks)):
                s["spinner"] = None
                continue
            t_cap = time.time()
            try:
                r = run(tmux_cmd(None if p["socket"] == "default" else p["socket"], "capture-pane", "-p", "-e", "-t", p["id"]), timeout=2)
            except Exception:
                s["spinner"] = None
                continue
            raw = r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""
            screen = strip_ansi(raw)
            if asks:
                # si mientras tanto una acción (screen_now) leyó la pantalla después, esta lectura es más vieja
                if self.screen_at.get(s.get("id"), 0) < t_cap:
                    (s["menu"], s["dialog"]) = parse_screen(raw)
                s["spinner"] = None
                continue
            m = next((m for m in map(SPINNER_RE.match, reversed(screen.splitlines()[-40:])) if m), None)
            s["spinner"] = {"glyph": m.group(1), "verb": m.group(2).strip(), "info": m.group(3).strip()} if m else None

    def loop(self):
        while True:
            try:
                self.tick()
            except Exception as e:
                print(f"[warn] tick: {e}", file=sys.stderr)
            time.sleep(POLL_SECONDS)

    def snapshot(self, since):
        with self.lock, self.repo_lock:
            evs = [e for e in self.events if e["seq"] > since] if since else list(self.events)
            return {
                "now": now_ms(),
                "seq": self.seq,
                "ready": self.ready,
                "roots": self.roots,
                "launcher": os.path.join(HERE, "cgclaude.sh"),
                # versión del frontal: si cambia, las pestañas abiertas proponen recargar
                "uiVersion": int(os.path.getmtime(os.path.join(HERE, "index.html"))),
                "repos": {k: {kk: vv for kk, vv in v.items() if kk != "force"} for k, v in self.repos.items()},
                "sessions": [{**v, "alias": ALIASES[k]} if k in ALIASES else v for k, v in self.sessions.items()],
                "archived": self.archive_list(),
                "library": LIBRARY,
                "gtabs": GTABS,
                "events": evs,
            }

    # ---- cerrar las sesiones al salir de la app ----------------------------
    # «⏻ Salir» (o cerrar la ventana de la app tras el aviso del navegador) cierra las sesiones abiertas con SIGTERM:
    # Claude Code sale limpio, con la conversación guardada (se puede reabrir desde «Sesiones»).
    @staticmethod
    def is_claude_pid(pid):
        try:
            with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
                return b"claude" in f.read()
        except (OSError, ValueError):
            return False

    def kill_sessions(self, sids=None):
        import signal
        targets, closed = [], []
        for sid, s in list(self.sessions.items()):
            if not s.get("live") or (sids is not None and sid not in sids):
                continue
            p = s.get("pane")
            if s.get("launching"):  # aún arrancando (tmux:<nombre>): se cierra su sesión de tmux
                if p and p.get("tmuxSession"):
                    run(tmux_cmd(None if p["socket"] == "default" else p["socket"], "kill-session", "-t", p["tmuxSession"]))
                    closed.append(sid)
                continue
            if s.get("pid") and self.is_claude_pid(s["pid"]):
                targets.append((sid, s, int(s["pid"])))
        for sid, s, pid in targets:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except OSError as e:
                print(f"[salir] {sid[:8]}: {e}", file=sys.stderr)
        pending, deadline = {pid for _, _, pid in targets}, time.time() + 4
        while pending and time.time() < deadline:
            time.sleep(0.1)
            pending = {pid for pid in pending if self.is_claude_pid(pid)}
        for pid in pending:  # no ha salido en 4 s
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        for sid, s, pid in targets:
            closed.append(sid)
            s["live"] = False
        print(f"[salir] {len(closed)} sesiones cerradas", flush=True)
        return closed

    def shutdown_action(self, body):
        action, client = body.get("action"), str(body.get("client") or "")
        if action == "now":
            sids = body.get("sids")
            if sids is not None and (not isinstance(sids, list) or not all(isinstance(x, str) for x in sids)):
                return {"ok": False, "error": "Petición no válida."}
            return {"ok": True, "closed": len(self.kill_sessions(set(sids) if sids is not None else None))}
        if not re.match(r"^[A-Za-z0-9_-]{8,64}$", client):
            return {"ok": False, "error": "Cliente no válido."}
        if action == "schedule":
            sessions = body.get("sessions", True) is not False
            self.shutdown_pending = {"client": client, "at": time.time() + SHUTDOWN_GRACE, "sessions": sessions}
            print(f"[salir] ventana cerrada: en {SHUTDOWN_GRACE:.0f} s, si no vuelve, "
                  f"{'cierro las sesiones y ' if sessions else ''}apago el servidor", flush=True)
            return {"ok": True}
        if action == "cancel":
            self.cancel_shutdown(client)
            return {"ok": True}
        return {"ok": False, "error": "Acción no válida."}

    def terminal_action(self, body):
        sid = str(body.get("sid") or "")
        s = self.sessions.get(sid) if UUID_RE.match(sid) else None
        if not s:
            return {"ok": False, "error": "Sesión no encontrada."}
        path = s.get("curCwd") or s.get("cwd") or ""
        if not path or not os.path.isdir(path):
            return {"ok": False, "error": "La carpeta de la sesión ya no existe."}
        return open_terminal(path)

    # ---- comandos «/» para autocompletar en la caja de envío ----------------------------
    def changes(self, sid):
        """Los ficheros cambiados sin commitear de la carpeta de una sesión abierta (ver git_files). La carpeta es la
        del servidor, nunca una ruta del cliente."""
        s = self.sessions.get(sid) if UUID_RE.match(sid or "") else None
        cwd = s and (s.get("curCwd") or s.get("cwd"))
        if not cwd or not os.path.isdir(cwd):
            return {"ok": False, "error": "Sesión no encontrada."}
        try:
            res = git_files(cwd)
        except Exception as e:
            return {"ok": False, "error": f"No se ha podido leer el estado de git: {e}"}
        if res is None:
            return {"ok": False, "error": "La carpeta de la sesión no es un repositorio git."}
        return {"ok": True, "cwd": cwd, "branch": s.get("branch"), **res}

    def commands(self, sid):
        """Lista de comandos de la sesión (los de su carpeta: integrados, skills, plugins y .claude/commands)."""
        s = self.sessions.get(sid) if UUID_RE.match(sid or "") else None
        if not s:
            return {"ok": False, "error": "Sesión no encontrada."}
        cwd = s.get("curCwd") or s.get("cwd") or ""
        if not cwd or not os.path.isdir(cwd):
            return {"ok": True, "commands": terminal_only_commands(), "loading": False}
        with self.cmd_lock:
            ent = self.cmd_cache.get(cwd)
            fresh = ent and time.time() - ent["at"] < COMMANDS_TTL
            if not fresh and not (ent and ent.get("busy")):
                ent = self.cmd_cache[cwd] = {**(ent or {"list": None, "error": ""}), "at": (ent or {}).get("at", 0), "busy": True}
                threading.Thread(target=self._probe_commands, args=(cwd,), daemon=True).start()
            lst, busy, err = ent.get("list"), ent.get("busy"), ent.get("error")
        return {"ok": True, "commands": lst if lst is not None else terminal_only_commands(), "loading": bool(busy and lst is None), "error": err}

    def _probe_commands(self, cwd):
        try:
            lst, err = probe_commands(cwd), ""
        except Exception as e:
            lst, err = None, f"No se ha podido leer la lista de comandos: {e}"
            print(f"[comandos] {cwd}: {e}", flush=True)
        with self.cmd_lock:
            old = self.cmd_cache.get(cwd) or {}
            self.cmd_cache[cwd] = {"at": time.time(), "busy": False, "error": err,
                                   "list": lst if lst is not None else old.get("list")}

    def cancel_shutdown(self, client):
        p = self.shutdown_pending
        if p and client and p["client"] == client:
            self.shutdown_pending = None
            print("[salir] la ventana ha vuelto (recarga): no se cierra nada", flush=True)

    def archive_action(self, body):
        sid = str(body.get("sid") or "")
        if not UUID_RE.match(sid):
            return {"ok": False, "error": "Sesión no válida."}
        if not body.get("archived"):
            unarchive(sid)
            print(f"[archivo] {sid[:8]} desarchivada", flush=True)
            return {"ok": True}
        s = self.sessions.get(sid) or {}
        if s.get("live"):
            return {"ok": False, "error": "Solo se pueden archivar las sesiones cerradas."}
        t = self.transcripts.get(sid)
        path = t.path if t else next((p for p in (self.find_transcript(r, sid) for r in self.roots) if p), None)
        if not s and not path:
            return {"ok": False, "error": "No encuentro esa conversación."}
        try:
            cwd, title = transcript_summary(path) if path else (None, None)
        except OSError:
            cwd, title = None, None
        entry = {"at": now_ms(), "name": ALIASES.get(sid) or s.get("name") or (title or "")[:40] or sid[:8],
                 "cwd": s.get("cwd") or cwd or "", "title": title, "endedAt": s.get("statusSince")}
        with ARCHIVE_LOCK:
            err = save_archive({**ARCHIVE, sid: entry})
        if err:
            return {"ok": False, "error": err}
        print(f"[archivo] {sid[:8]} archivada", flush=True)
        return {"ok": True}

    def archive_list(self):
        return [{"id": sid, **e, "name": ALIASES.get(sid) or e.get("name") or sid[:8],
                 "branch": read_git_branch(e["cwd"]) if os.path.isdir(e["cwd"]) else None,
                 "live": bool(self.sessions.get(sid, {}).get("live"))}
                for sid, e in sorted(ARCHIVE.items(), key=lambda x: -(x[1].get("at") or 0))]

    def summary(self, f, mt):
        """(cwd, título) de un transcript, con caché por mtime."""
        c = self.summary_cache.get(f)
        if not c or c[0] != mt:
            cwd, title = transcript_summary(f)
            c = (mt, cwd, title)
            self.summary_cache[f] = c
        return c[1], c[2]

    def sessions_index(self):
        """Conversaciones para «Sesiones»: las INDEX_MAX más recientes y, aunque sean más antiguas, las favoritas,
        las que están en una carpeta y las archivadas. Lo que depende del momento (abierta, nombre, favorita…)
        se añade en cada petición; la lista de ficheros se cachea unos segundos."""
        ts, cached = self.index_cache
        if cached is None or time.time() - ts > 8:
            files = {}
            for root in self.roots:
                for f in glob.glob(os.path.join(root, "projects", "*", "*.jsonl")):
                    sid = os.path.basename(f)[:-6]
                    if not UUID_RE.match(sid):
                        continue
                    try:
                        mt = os.path.getmtime(f)
                    except OSError:
                        continue
                    if sid not in files or mt > files[sid][1]:
                        files[sid] = (f, mt)
            order = sorted(files.items(), key=lambda x: -x[1][1])
            keep = set(LIBRARY["favorites"]) | set(LIBRARY["placement"]) | set(ARCHIVE)
            chosen = order[:INDEX_MAX] + [x for x in order[INDEX_MAX:] if x[0] in keep]
            git = {}
            rows = []
            for sid, (f, mt) in chosen:
                try:
                    cwd, title = self.summary(f, mt)
                except OSError:
                    continue
                cwd = cwd or ""
                if cwd not in git:
                    ok = bool(cwd) and os.path.isdir(cwd)
                    git[cwd] = (read_git_branch(cwd) if ok else None, read_github_repo(cwd) if ok else None, ok)
                br, repo, ok = git[cwd]
                rows.append({"id": sid, "cwd": cwd, "title": title, "mtime": int(mt * 1000),
                             "branch": br, "repo": repo, "missing": not ok})
            cached = {"rows": rows, "total": len(files)}
            self.index_cache = (time.time(), cached)
        seen = {r["id"] for r in cached["rows"]}
        rows = [dict(r) for r in cached["rows"]]
        for sid, e in ARCHIVE.items():  # archivadas cuyo transcript ya no está
            if sid not in seen:
                rows.append({"id": sid, "cwd": e.get("cwd") or "", "title": e.get("title") or "",
                             "mtime": e.get("endedAt") or e.get("at") or 0, "branch": None, "repo": None, "missing": True})
        for r in rows:
            s = self.sessions.get(r["id"]) or {}
            r["live"] = bool(s.get("live"))
            r["name"] = s.get("name") or (ARCHIVE.get(r["id"]) or {}).get("name")
            r["alias"] = ALIASES.get(r["id"])
            r["archived"] = r["id"] in ARCHIVE
            if s.get("live") and s.get("cwd"):
                r["cwd"] = s.get("curCwd") or s["cwd"]
        return {"sessions": rows, "total": cached["total"], "max": INDEX_MAX, "library": LIBRARY}

    def launchables(self):
        """Carpetas donde has usado Claude, con sus conversaciones recientes (para arrancar o retomar)."""
        ts, cached = self.launch_cache
        if cached is not None and time.time() - ts < 20:
            return cached
        live = {sid for sid, s in self.sessions.items() if s.get("live")}
        files = []
        for root in self.roots:
            files += glob.glob(os.path.join(root, "projects", "*", "*.jsonl"))
        files = [(f, os.path.getmtime(f)) for f in files if UUID_RE.match(os.path.basename(f)[:-6])]
        files.sort(key=lambda x: -x[1])
        dirs = {}
        for f, mt in files[:300]:
            c = self.summary_cache.get(f)
            if not c or c[0] != mt:
                try:
                    cwd, title = transcript_summary(f)
                except OSError:
                    continue
                c = (mt, cwd, title)
                self.summary_cache[f] = c
            _, cwd, title = c
            if not cwd or not os.path.isdir(cwd):
                continue
            d = dirs.setdefault(cwd, {"cwd": cwd, "lastUsed": int(mt * 1000), "sessions": []})
            if len(d["sessions"]) < 12:
                sid = os.path.basename(f)[:-6]
                d["sessions"].append({"id": sid, "title": title, "mtime": int(mt * 1000), "live": sid in live})
        out = sorted(dirs.values(), key=lambda d: -d["lastUsed"])[:40]
        for d in out:
            d["branch"] = read_git_branch(d["cwd"])
            d["repo"] = read_github_repo(d["cwd"])
        self.launch_cache = (time.time(), out)
        return out

    def launch(self, body):
        if not sys.platform.startswith("linux"):
            return {"ok": False, "error": "Arrancar sesiones solo está disponible con el servidor en Linux/WSL."}
        import shutil
        if not shutil.which("tmux"):
            return {"ok": False, "error": "Falta tmux. Instálalo con: sudo apt install tmux"}
        cwd = os.path.expanduser(str(body.get("cwd") or "").strip())
        if not cwd or not os.path.isabs(cwd) or not os.path.isdir(cwd):
            return {"ok": False, "error": "La carpeta no existe (usa una ruta absoluta, p. ej. ~/proyectos/mi-repo o /mnt/c/... en WSL)."}
        mode = body.get("mode") or "new"
        args = []
        if mode == "continue":
            args = ["--continue"]
        elif mode == "resume":
            sid = str(body.get("sessionId") or "")
            if not UUID_RE.match(sid):
                return {"ok": False, "error": "Conversación no válida."}
            if self.sessions.get(sid, {}).get("live"):
                return {"ok": False, "error": "Esa conversación ya está abierta en otra sesión."}
            if not any(glob.glob(os.path.join(r, "projects", "*", f"{sid}.jsonl")) for r in self.roots):
                return {"ok": False, "error": "No encuentro esa conversación."}
            args = ["--resume", sid]
        elif mode != "new":
            return {"ok": False, "error": "Modo no válido."}
        prompt = body.get("prompt")
        if prompt:
            if not isinstance(prompt, str) or len(prompt) > 20000:
                return {"ok": False, "error": "Primer mensaje no válido."}
            args.append(prompt)
        import secrets as _secrets
        name = (re.sub(r"[^A-Za-z0-9_-]", "_", os.path.basename(cwd.rstrip("/")) or "claude")[:30]) + "-" + _secrets.token_hex(2)
        # shell de login interactiva: así claude se encuentra igual que en tu terminal (~/.local/bin, nvm...)
        cmd = tmux_cmd("clawgraph", "-f", os.path.join(HERE, "tmux.conf"), "new-session", "-d", "-s", name,
                       "-c", cwd, "-x", "200", "-y", "50", "bash", "-lic", 'exec claude "$@"', "claude", *args)
        import subprocess
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=10, env=env)
        except Exception as e:
            return {"ok": False, "error": str(e)}
        if r.returncode != 0:
            return {"ok": False, "error": r.stderr.decode("utf-8", "replace").strip() or "tmux falló"}
        print(f"[launch] {name} en {cwd} ({mode})", flush=True)
        if mode == "resume":
            unarchive(sid)
        self.launched[name] = {"cwd": cwd, "ts": now_ms()}
        self.last_tmux = 0  # que la próxima vuelta busque el panel nuevo
        return {"ok": True, "tmuxSession": name, "attach": f"tmux -L clawgraph attach -t {name}"}

    def pane_of(self, sid):
        s = self.sessions.get(sid)
        if not s or not s.get("live"):
            return None
        self.scan_tmux()  # siempre fresco antes de leer o escribir
        s = self.sessions.get(sid) or s
        p = s.get("pane")
        if not p:
            return None
        return (None if p["socket"] == "default" else p["socket"], p["id"])

    def capture(self, sid, lines=400):
        p = self.pane_of(sid)
        if not p:
            return {"ok": False, "error": "La sesión no corre dentro de tmux."}
        sock, pane = p
        r = run(tmux_cmd(sock, "capture-pane", "-p", "-e", "-t", pane, "-S", f"-{int(lines)}"))
        info = run(tmux_cmd(sock, "display-message", "-p", "-t", pane, "#{pane_width}x#{pane_height}"))
        return {"ok": r.returncode == 0, "text": r.stdout.decode("utf-8", "replace"),
                "size": info.stdout.decode().strip(), "error": r.stderr.decode("utf-8", "replace")}

    def menu_action(self, body):
        """Elige una opción del menú que muestra la terminal (o lo cancela con Esc). Antes comprueba que el menú
        sigue siendo el mismo que vio el navegador; mueve la selección con ↑/↓, comprueba que ha llegado a la
        opción pedida y solo entonces pulsa Enter."""
        sid = str(body.get("sid") or "")
        p = self.pane_of(sid)
        if not p:
            return {"ok": False, "error": "La sesión no corre dentro de tmux."}
        sock, pane = p

        def screen_menu():
            r = run(tmux_cmd(sock, "capture-pane", "-p", "-t", pane), timeout=3)
            return parse_menu(r.stdout.decode("utf-8", "replace")) if r.returncode == 0 else None

        m = screen_menu()
        if not m or m["sig"] != body.get("sig"):
            return {"ok": False, "error": "El menú ya no es el mismo (puede que ya se haya contestado). Míralo de nuevo."}
        if body.get("cancel"):
            run(tmux_cmd(sock, "send-keys", "-t", pane, "Escape"))
            print(f"[menú] {sid[:8]}: cancelado (Esc)", flush=True)
            return {"ok": True, **self.screen_now(sid, sock, pane, wait=lambda mm, d: not mm or mm["sig"] != m["sig"])}
        try:
            idx = int(body.get("index"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "Opción no válida."}
        if not 0 <= idx < len(m["options"]):
            return {"ok": False, "error": "Opción no válida."}
        free = bool(MENU_FREE_RE.match(m["options"][idx]["label"]))
        text = " ".join(str(body.get("text") or "").split())[:2000]  # una sola línea
        if free and not text:
            return {"ok": False, "error": "Escribe tu respuesta: esta opción no se puede elegir vacía (rechazaría la pregunta)."}
        if text and not free:
            return {"ok": False, "error": "Esa opción no admite texto."}
        for _ in range(3):  # normalmente basta una vuelta; si la terminal tarda en repintar, se reintenta
            delta = idx - m["cursor"]
            if delta:  # todas las flechas en un solo send-keys
                run(tmux_cmd(sock, "send-keys", "-t", pane, *(["Down" if delta > 0 else "Up"] * abs(delta))))
            for _ in range(8):
                time.sleep(0.06)
                m = screen_menu()
                if not m or m["sig"] != body.get("sig") or m["cursor"] == idx:
                    break
            if not m or m["sig"] != body.get("sig"):
                return {"ok": False, "error": "El menú ha cambiado mientras se elegía la opción: revísalo en la vista Terminal."}
            if m["cursor"] == idx:
                break
        else:
            return {"ok": False, "error": "No se ha podido colocar la selección en esa opción: elígela en la vista Terminal."}
        if free:
            # con el cursor encima se escribe directamente (pegado, como la caja de texto) y se comprueba que ha
            # llegado. En las de una respuesta, Enter la envía; en las de casillas, escribir ya la marca y un
            # Enter la desmarcaría, así que no se pulsa.
            import secrets
            buf = "cgmenu-" + secrets.token_hex(4)
            run(tmux_cmd(sock, "load-buffer", "-b", buf, "-"), data=text.encode("utf-8"))
            run(tmux_cmd(sock, "paste-buffer", "-p", "-r", "-d", "-b", buf, "-t", pane))
            time.sleep(0.25)
            m2 = screen_menu()
            if not m2 or text[:30] not in m2["options"][m2["cursor"]]["label"]:
                return {"ok": False, "error": "No se ve tu respuesta en la terminal: revísala en la vista Terminal antes de seguir."}
            if not m["multi"]:
                run(tmux_cmd(sock, "send-keys", "-t", pane, "Enter"))
            print(f"[menú] {sid[:8]}: respuesta libre «{text[:60]}»", flush=True)
            return {"ok": True}
        run(tmux_cmd(sock, "send-keys", "-t", pane, "Enter"))
        print(f"[menú] {sid[:8]}: «{m['options'][idx]['label'][:60]}»", flush=True)
        return {"ok": True, **self.screen_now(sid, sock, pane, wait=lambda mm, d: not mm or mm["sig"] != m["sig"])}

    def screen_now(self, sid, sock, pane, wait=None, tries=8):
        """Relee al momento la pantalla de una sesión y actualiza su menú/diálogo, sin esperar al siguiente tick.
        Con `wait` (función de (menú, diálogo) → bool) se reintenta cada 60 ms hasta que se cumpla."""
        state = (None, None)
        for i in range(tries):
            time.sleep(0.06 if i else 0.05)
            self.screen_at[sid] = time.time()
            r = run(tmux_cmd(sock, "capture-pane", "-p", "-e", "-t", pane), timeout=2)
            state = parse_screen(r.stdout.decode("utf-8", "replace")) if r.returncode == 0 else (None, None)
            if not wait or wait(*state):
                break
        s = self.sessions.get(sid)
        if s is not None:
            s["menu"], s["dialog"] = state
        return {"menu": state[0], "dialog": state[1]}

    def dialog_action(self, body):
        """Acciones sobre los diálogos con interfaz propia y teclas sueltas, devolviendo la pantalla ya cambiada:
        {op: key, key} · {op: effort, level} (mueve el deslizador) · {op: model, index} (mueve el cursor; con
        expand, además Enter, solo sobre «More models»). Guardar o cancelar son teclas (Enter, s, Escape)."""
        sid = str(body.get("sid") or "")
        p = self.pane_of(sid)
        if not p:
            return {"ok": False, "error": "La sesión no corre dentro de tmux."}
        sock, pane = p
        op = body.get("op")
        before = self.screen_now(sid, sock, pane, tries=1)
        dg = before["dialog"]
        keys_cmd = lambda *ks: run(tmux_cmd(sock, "send-keys", "-t", pane, *ks))
        if op == "key":
            key = body.get("key")
            if key not in ALLOWED_KEYS:
                return {"ok": False, "error": f"Tecla no permitida: {key}"}
            keys_cmd(key)
            old = json.dumps(before, sort_keys=True)
            res = self.screen_now(sid, sock, pane, wait=lambda m, d: json.dumps({"menu": m, "dialog": d}, sort_keys=True) != old)
            print(f"[diálogo] {sid[:8]}: tecla {key}", flush=True)
            return {"ok": True, **res}
        if op == "effort":
            try:
                lvl = int(body.get("level"))
            except (TypeError, ValueError):
                return {"ok": False, "error": "Nivel no válido."}
            if not 0 <= lvl < len(EFFORT_LEVELS):
                return {"ok": False, "error": "Nivel no válido."}
            cur_of = lambda d: d and (d["current"] if d["kind"] == "effort" else (d.get("effort") or {}).get("level"))
            cur = cur_of(dg)
            if cur is None:
                return {"ok": False, "error": "No veo el selector de esfuerzo en la terminal.", **before}
            if lvl != cur:
                keys_cmd(*(["Right" if lvl > cur else "Left"] * abs(lvl - cur)))
            res = self.screen_now(sid, sock, pane, wait=lambda m, d: cur_of(d) == lvl)
            return {"ok": cur_of(res["dialog"]) == lvl, "error": "El deslizador no ha llegado a ese nivel." if cur_of(res["dialog"]) != lvl else "", **res}
        if op == "model":
            if not dg or dg["kind"] != "model":
                return {"ok": False, "error": "No veo el selector de modelo en la terminal.", **before}
            try:
                idx = int(body.get("index"))
            except (TypeError, ValueError):
                return {"ok": False, "error": "Opción no válida."}
            if not 0 <= idx < len(dg["options"]):
                return {"ok": False, "error": "Opción no válida."}
            delta = idx - dg["cursor"]
            if delta:
                keys_cmd(*(["Down" if delta > 0 else "Up"] * abs(delta)))
            res = self.screen_now(sid, sock, pane, wait=lambda m, d: bool(d and d["kind"] == "model" and d["cursor"] == idx))
            d2 = res["dialog"]
            if not (d2 and d2["kind"] == "model" and d2["cursor"] == idx):
                return {"ok": False, "error": "No se ha podido mover la selección: revísalo en la vista Terminal.", **res}
            if body.get("expand") and d2["options"][idx]["more"]:
                keys_cmd("Enter")
                was = d2["expanded"]
                res = self.screen_now(sid, sock, pane, wait=lambda m, d: bool(d and d["kind"] == "model" and d["expanded"] != was))
            return {"ok": True, **res}
        if op in ("tab", "subtab", "range"):
            if not dg or dg["kind"] != "settings":
                return {"ok": False, "error": "No veo el panel de /usage en la terminal.", **before}
            want = body.get("name")
            if op == "tab":
                if want not in dg["tabs"] or dg["tab"] not in dg["tabs"]:
                    return {"ok": False, "error": "Pestaña no válida.", **before}
                ks = ["Up"] if dg["focus"] == "sub" else []   # en las subpestañas de Stats, ←/→ no cambia de pestaña
                ks += ["Right"] * ((dg["tabs"].index(want) - dg["tabs"].index(dg["tab"])) % len(dg["tabs"]))
                ok = lambda d: bool(d and d["kind"] == "settings" and d["tab"] == want)
            elif op == "subtab":
                if want not in dg["subtabs"] or dg["subtab"] not in dg["subtabs"]:
                    return {"ok": False, "error": "Subpestaña no válida.", **before}
                ks = ["Down"] if dg["focus"] == "main" else []
                ks += ["Right"] * ((dg["subtabs"].index(want) - dg["subtabs"].index(dg["subtab"])) % len(dg["subtabs"]))
                ok = lambda d: bool(d and d["kind"] == "settings" and d["subtab"] == want)
            else:
                if want not in dg["ranges"] or dg["range"] not in dg["ranges"]:
                    return {"ok": False, "error": "Periodo no válido.", **before}
                ks = ["Down"] if dg["focus"] == "main" else []   # «r» solo funciona con el foco en las subpestañas
                ks += ["r"] * ((dg["ranges"].index(want) - dg["ranges"].index(dg["range"])) % len(dg["ranges"]))
                ok = lambda d: bool(d and d["kind"] == "settings" and d["range"] == want)
            if ks:
                keys_cmd(*ks)
            res = self.screen_now(sid, sock, pane, wait=lambda m, d: ok(d), tries=12)
            return {"ok": ok(res["dialog"]), "error": "" if ok(res["dialog"]) else "La terminal no ha cambiado de pestaña: revísalo en la vista Terminal.", **res}
        return {"ok": False, "error": "Acción no válida."}

    def send(self, sid, text=None, key=None, submit=True, interrupt=False):
        p = self.pane_of(sid)
        if not p:
            return {"ok": False, "error": "La sesión no corre dentro de tmux."}
        sock, pane = p
        if interrupt:
            # Botón «Detener»: un Esc, solo si está trabajando. Con la sesión libre, un Esc de más (o dos seguidos)
            # abriría el menú para volver atrás en la conversación. Lo que tuvieras en cola se envía después.
            if (self.sessions.get(sid) or {}).get("status") not in ("busy", "shell"):
                return {"ok": False, "error": "La sesión ya no está trabajando."}
            key = "Escape"
        if key is not None:
            if key not in ALLOWED_KEYS:
                return {"ok": False, "error": f"Tecla no permitida: {key}"}
            r = run(tmux_cmd(sock, "send-keys", "-t", pane, key))
            return {"ok": r.returncode == 0, "error": r.stderr.decode("utf-8", "replace")}
        text = (text or "").replace("\r\n", "\n")
        if not text.strip():
            return {"ok": False, "error": "Mensaje vacío."}
        # Con un selector o un menú abierto, el texto caería dentro y el Enter final elegiría o guardaría lo que
        # estuviera marcado (p. ej. un modelo en /model). Se mira la pantalla de ahora, no la del último tick.
        cap = run(tmux_cmd(sock, "capture-pane", "-p", "-e", "-t", pane), timeout=2)
        raw = cap.stdout.decode("utf-8", "replace") if cap.returncode == 0 else ""
        scr = strip_ansi(raw)
        st = (self.sessions.get(sid) or {}).get("status")
        if parse_special(raw) or (st == "waiting" and (parse_menu(scr) or parse_dialog(scr))):
            return {"ok": False, "error": "Hay un menú o un diálogo abierto en la terminal: contéstalo o cancélalo (Esc) antes de escribir."}
        if text.startswith("/") and "\n" not in text.strip() and len(text) < 200:
            r = run(tmux_cmd(sock, "send-keys", "-t", pane, "-l", text.strip()))
            if r.returncode != 0:
                return {"ok": False, "error": r.stderr.decode("utf-8", "replace")}
            if submit:
                time.sleep(0.4)
                r = run(tmux_cmd(sock, "send-keys", "-t", pane, "Enter"))
                # /effort, /model…: si abre uno de los selectores con interfaz propia, se devuelve ya (sin esperar a
                # que el registro diga «en espera» y al siguiente tick). Solo esos: son inconfundibles en pantalla.
                for _ in range(10):
                    time.sleep(0.08)
                    self.screen_at[sid] = time.time()
                    cap = run(tmux_cmd(sock, "capture-pane", "-p", "-e", "-t", pane), timeout=2)
                    dg = parse_special(cap.stdout.decode("utf-8", "replace")) if cap.returncode == 0 else None
                    if dg:
                        if sid in self.sessions:
                            self.sessions[sid]["menu"], self.sessions[sid]["dialog"] = None, dg
                        return {"ok": r.returncode == 0, "error": "", "menu": None, "dialog": dg}
            return {"ok": r.returncode == 0, "error": r.stderr.decode("utf-8", "replace")}
        buf = f"cg{os.getpid()}"
        # pegado entre corchetes (bracketed paste): el texto multilínea no se envía a medias
        r = run(tmux_cmd(sock, "load-buffer", "-b", buf, "-"), data=text.encode("utf-8"))
        if r.returncode != 0:
            return {"ok": False, "error": r.stderr.decode("utf-8", "replace")}
        r = run(tmux_cmd(sock, "paste-buffer", "-p", "-r", "-d", "-b", buf, "-t", pane))
        if r.returncode != 0:
            return {"ok": False, "error": r.stderr.decode("utf-8", "replace")}
        if submit:
            time.sleep(0.3)
            r = run(tmux_cmd(sock, "send-keys", "-t", pane, "Enter"))
        return {"ok": r.returncode == 0, "error": r.stderr.decode("utf-8", "replace")}


STORE = None
TOKEN = None
PORT = None
REMOTE_KEY = None  # modo remoto (--remote): clave que deben presentar los accesos que no vienen de este PC
DENIED_HTML = """<!DOCTYPE html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>ClawGraph</title><body style="font:15px/1.5 system-ui,sans-serif;background:#0e1016;color:#e7e9ef;padding:28px;max-width:520px;margin:auto">
<h2 style="margin-top:0">ClawGraph: acceso denegado</h2>
<p>Para entrar desde otro dispositivo, abre la dirección con la clave que muestra
<code style="background:#1b202b;padding:2px 6px;border-radius:5px">./clawgraph.sh --remoto</code> en el PC (o escanea su código QR).</p>
<p style="color:#8a93a8">La clave se guarda en este navegador y no hace falta volver a ponerla.</p></body></html>""".encode("utf-8")


def config_dir():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "clawgraph")


def default_key_file():
    return os.path.join(config_dir(), "remote-key")


# Nombres que les pones a las sesiones desde ClawGraph (sessionId -> nombre). Solo cambian cómo se ven
# aquí: el nombre real (el de ~/.claude/sessions, con el que se dirigen los SendMessage) no se toca.
ALIASES = {}
ALIASES_LOCK = threading.Lock()
ALIAS_MAX = 40


def aliases_file():
    return os.path.join(config_dir(), "aliases.json")


# Sesiones cerradas que archivas desde el visor (sessionId -> {at, name, cwd, title}): no salen en las tarjetas
# ni en el grafo, y se pueden reabrir o desarchivar desde «Archivadas». Al reabrir una, deja de estar archivada.
ARCHIVE = {}
ARCHIVE_LOCK = threading.Lock()


def archive_file():
    return os.path.join(config_dir(), "archived.json")


def load_archive():
    global ARCHIVE
    try:
        with open(archive_file(), encoding="utf-8") as f:
            d = json.load(f)
        ARCHIVE = {k: v for k, v in d.items() if UUID_RE.match(k) and isinstance(v, dict) and isinstance(v.get("cwd"), str)}
    except (OSError, ValueError, AttributeError):
        ARCHIVE = {}


def save_archive(new):
    """Guarda el archivo completo (llamar con ARCHIVE_LOCK). Devuelve un error o None."""
    path = archive_file()
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except OSError as e:
        return f"No se ha podido guardar: {e}"
    globals()["ARCHIVE"] = new
    return None


def unarchive(sid):
    with ARCHIVE_LOCK:
        if sid in ARCHIVE:
            new = dict(ARCHIVE)
            new.pop(sid)
            save_archive(new)


# Organización desde «Sesiones» (como los nombres, solo existe en el visor):
#   favorites: [sessionId]; folders: [{id, name}]; placement: {sessionId: id de carpeta} (una carpeta por sesión)
LIBRARY = {"favorites": [], "folders": [], "placement": {}}
LIBRARY_LOCK = threading.Lock()
FOLDER_MAX = 100
FOLDER_NAME_MAX = 40
FOLDER_ID_RE = re.compile(r"^f[0-9a-f]{8}$")
INDEX_MAX = 300  # conversaciones recientes que lista «Sesiones» (más las favoritas, en carpetas o archivadas)


def library_file():
    return os.path.join(config_dir(), "library.json")


def load_library():
    global LIBRARY
    try:
        with open(library_file(), encoding="utf-8") as f:
            d = json.load(f)
        folders = [{"id": x["id"], "name": str(x["name"])[:FOLDER_NAME_MAX]} for x in d.get("folders") or []
                   if isinstance(x, dict) and FOLDER_ID_RE.match(str(x.get("id"))) and str(x.get("name") or "").strip()][:FOLDER_MAX]
        ids = {x["id"] for x in folders}
        LIBRARY = {
            "favorites": list(dict.fromkeys(x for x in d.get("favorites") or [] if isinstance(x, str) and UUID_RE.match(x))),
            "folders": folders,
            "placement": {k: v for k, v in (d.get("placement") or {}).items() if UUID_RE.match(k) and v in ids},
        }
    except (OSError, ValueError, AttributeError, TypeError):
        LIBRARY = {"favorites": [], "folders": [], "placement": {}}


def clean_name(name, maxlen):
    """Nombre de una línea, sin caracteres de control. (nombre, error)."""
    if not isinstance(name, str):
        return None, "Nombre no válido."
    name = " ".join("".join(ch for ch in name if ch.isprintable()).split())
    if not name:
        return None, "Ponle un nombre."
    if len(name) > maxlen:
        return None, f"Máximo {maxlen} caracteres."
    return name, None


def library_action(body):
    import secrets as _secrets
    action = body.get("action")
    sid = str(body.get("sid") or "")
    with LIBRARY_LOCK:
        lib = {"favorites": list(LIBRARY["favorites"]), "folders": [dict(x) for x in LIBRARY["folders"]],
               "placement": dict(LIBRARY["placement"])}
        ids = {x["id"] for x in lib["folders"]}
        out = {}
        if action in ("fav", "move") and not UUID_RE.match(sid):
            return {"ok": False, "error": "Sesión no válida."}
        if action == "fav":
            if body.get("on"):
                if sid not in lib["favorites"]:
                    lib["favorites"].append(sid)
            elif sid in lib["favorites"]:
                lib["favorites"].remove(sid)
        elif action == "move":
            folder = body.get("folder")
            if folder in (None, ""):
                lib["placement"].pop(sid, None)
            elif folder in ids:
                lib["placement"][sid] = folder
            else:
                return {"ok": False, "error": "Esa carpeta ya no existe."}
        elif action == "mkdir":
            name, err = clean_name(body.get("name"), FOLDER_NAME_MAX)
            if err:
                return {"ok": False, "error": err}
            if len(lib["folders"]) >= FOLDER_MAX:
                return {"ok": False, "error": f"Como mucho {FOLDER_MAX} carpetas."}
            if any(x["name"].lower() == name.lower() for x in lib["folders"]):
                return {"ok": False, "error": "Ya hay una carpeta con ese nombre."}
            fid = "f" + _secrets.token_hex(4)
            lib["folders"].append({"id": fid, "name": name})
            out["id"] = fid
        elif action == "rnfolder":
            name, err = clean_name(body.get("name"), FOLDER_NAME_MAX)
            if err:
                return {"ok": False, "error": err}
            f = next((x for x in lib["folders"] if x["id"] == body.get("id")), None)
            if not f:
                return {"ok": False, "error": "Esa carpeta ya no existe."}
            if any(x["name"].lower() == name.lower() and x is not f for x in lib["folders"]):
                return {"ok": False, "error": "Ya hay una carpeta con ese nombre."}
            f["name"] = name
        elif action == "rmfolder":
            fid = body.get("id")
            if fid not in ids:
                return {"ok": False, "error": "Esa carpeta ya no existe."}
            lib["folders"] = [x for x in lib["folders"] if x["id"] != fid]
            out["moved"] = sum(1 for v in lib["placement"].values() if v == fid)
            lib["placement"] = {k: v for k, v in lib["placement"].items() if v != fid}
        else:
            return {"ok": False, "error": "Acción no válida."}
        path = library_file()
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(lib, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except OSError as e:
            return {"ok": False, "error": f"No se ha podido guardar: {e}"}
        globals()["LIBRARY"] = lib
    print(f"[sesiones] {action}{' ' + sid[:8] if sid else ''}", flush=True)
    return {"ok": True, "library": lib, **out}


# Pestañas del grafo (solo existen en el visor): tabs: [{id, name}]; assign: {sessionId: id de pestaña}
# (una pestaña por sesión; sin pestaña solo sale en «Todas»); pos: {"all" | id de pestaña: {nodo: [x, y]}}
# con la colocación que el usuario ha hecho arrastrando los nodos (nodo = id de sesión o «ext:<nombre>»).
GTABS = {"tabs": [], "assign": {}, "pos": {}}
GTABS_LOCK = threading.Lock()
GTAB_MAX = 30
GTAB_NAME_MAX = 40
GTAB_ID_RE = re.compile(r"^t[0-9a-f]{8}$")
GPOS_MAX = 400          # posiciones guardadas por pestaña (se olvidan las más antiguas)
GPOS_LIM = 20000        # |x|, |y| máximos


def gtabs_file():
    return os.path.join(config_dir(), "grafo.json")


def gnode_ok(k):
    return isinstance(k, str) and (bool(UUID_RE.match(k)) or (k.startswith("ext:") and 4 < len(k) <= 120 and k.isprintable()))


def gpoint(v):
    """[x, y] numérico y acotado, o None."""
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        return None
    try:
        x, y = float(v[0]), float(v[1])
    except (TypeError, ValueError):
        return None
    if not (abs(x) <= GPOS_LIM and abs(y) <= GPOS_LIM):  # también descarta NaN
        return None
    return [round(x, 1), round(y, 1)]


def gclean_pos(d):
    out = {}
    for k, v in (d.items() if isinstance(d, dict) else ()):
        p = gpoint(v)
        if gnode_ok(k) and p:
            out[k] = p
    return dict(list(out.items())[-GPOS_MAX:])


# Colores del tema en uso ({theme, lang, bg, panel, border, text, muted, accent}, colores en #rrggbb), que manda la página al pintar
# y al cambiar de tema. El lanzador de Windows los copia para su página de carga (cargando.html), que se abre antes
# de que el servidor esté en marcha y por eso no puede preguntarle. Se guardan porque el servidor se apaga al
# cerrar la ventana: así el siguiente arranque ve el último tema elegido.
LOOK = None
LOOK_KEYS = ("bg", "panel", "border", "text", "muted", "accent")
HEX_COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")


def look_file():
    return os.path.join(config_dir(), "aspecto.json")


def parse_look(d):
    if not isinstance(d, dict) or not re.match(r"^[a-z0-9-]{1,20}$", str(d.get("theme", ""))):
        return None
    if not all(isinstance(d.get(k), str) and HEX_COLOR_RE.match(d[k]) for k in LOOK_KEYS):
        return None
    lang = d.get("lang") if re.match(r"^[a-z]{2}$", str(d.get("lang", ""))) else "es"
    return {"theme": d["theme"], "lang": lang, **{k: d[k] for k in LOOK_KEYS}}


def load_look():
    global LOOK
    try:
        with open(look_file(), encoding="utf-8") as f:
            LOOK = parse_look(json.load(f))
    except (OSError, ValueError):
        LOOK = None


def set_look(raw):
    global LOOK
    try:
        new = parse_look(json.loads(raw)) if len(raw) <= 600 else None
    except ValueError:
        new = None
    if not new or new == LOOK:
        return
    LOOK = new
    path = look_file()
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        tmp = path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(new, f)
        os.replace(tmp, path)
    except OSError as e:
        print(f"[aspecto] no se ha podido guardar: {e}", flush=True)


# La primera vez: el idioma elegido en el selector inicial y si ya se ha visto el recorrido guiado. Se guarda en el
# servidor (primera-vez.json) y no en el navegador para que valga igual en la ventana propia, en Chrome, en el
# lanzador de Windows y en el móvil: una ventana nueva adopta el idioma de aquí en lugar de volver a preguntar.
FIRST_LANGS = ("es", "en", "fr", "de")
FIRST = {"idioma": None, "recorrido": False}


def first_file():
    return os.path.join(config_dir(), "primera-vez.json")


def load_first():
    global FIRST
    try:
        with open(first_file(), encoding="utf-8") as f:
            d = json.load(f)
        FIRST = {"idioma": d.get("idioma") if d.get("idioma") in FIRST_LANGS else None,
                 "recorrido": d.get("recorrido") is True}
    except (OSError, ValueError, AttributeError):
        FIRST = {"idioma": None, "recorrido": False}


def set_first(body):
    """POST /api/firstrun: {lang: "es"|"en"|"fr"|"de"} y/o {tour: true|false}."""
    global FIRST
    new = dict(FIRST)
    if "lang" in body:
        if body["lang"] not in FIRST_LANGS:
            return {"ok": False, "error": "Idioma desconocido."}
        new["idioma"] = body["lang"]
    if "tour" in body:
        if not isinstance(body["tour"], bool):
            return {"ok": False, "error": "«tour» debe ser true o false."}
        new["recorrido"] = body["tour"]
    if new == FIRST and os.path.exists(first_file()):
        return {"ok": True, **new}
    path = first_file()
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        tmp = path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(new, f)
        os.replace(tmp, path)
    except OSError as e:
        return {"ok": False, "error": f"No se ha podido guardar: {e}"}
    FIRST = new
    return {"ok": True, **new}


def load_gtabs():
    global GTABS
    try:
        with open(gtabs_file(), encoding="utf-8") as f:
            d = json.load(f)
        tabs = [{"id": x["id"], "name": str(x["name"])[:GTAB_NAME_MAX]} for x in d.get("tabs") or []
                if isinstance(x, dict) and GTAB_ID_RE.match(str(x.get("id"))) and str(x.get("name") or "").strip()][:GTAB_MAX]
        ids = {x["id"] for x in tabs}
        GTABS = {
            "tabs": tabs,
            "assign": {k: v for k, v in (d.get("assign") or {}).items() if UUID_RE.match(k) and v in ids},
            "pos": {k: gclean_pos(v) for k, v in (d.get("pos") or {}).items() if k == "all" or k in ids},
        }
    except (OSError, ValueError, AttributeError, TypeError):
        GTABS = {"tabs": [], "assign": {}, "pos": {}}


# ---------- comandos «/» de Claude Code (autocompletar en la caja de envío) ----------
# La lista la da el propio Claude Code: se arranca en la carpeta de la sesión en modo SDK (stream-json) y se le
# manda solo el «initialize» del protocolo, que devuelve los comandos con descripción y argumentos sin llamar al
# modelo. Sin guardar sesión, sin servidores MCP y sin hooks; se corta en cuanto responde. Los comandos que solo
# existen en la terminal interactiva no salen ahí: van en TERMINAL_COMMANDS (textos de Claude Code 2.1).
COMMANDS_TTL = 600
COMMANDS_TIMEOUT = 25
TERMINAL_COMMANDS = [
    ("help", "Show help and available commands", "", []),
    ("exit", "Exit the REPL", "", ["quit"]),
    ("resume", "Resume a conversation by session ID or name, or pick from a list", "[conversation id or search term]", ["continue"]),
    ("memory", "Edit CLAUDE.md files and memory settings", "", []),
    ("permissions", "Manage tool permission rules (allow / ask / deny)", "", ["allowed-tools"]),
    ("hooks", "View hook configurations for tool events", "", []),
    ("rewind", "Restore earlier code, conversation, or both", "", ["checkpoint"]),
    ("copy", "Copy the last response to clipboard (/copy 2 for the one before)", "[n]", []),
    ("branch", "Create a branch of the current conversation at this point", "", []),
    ("tasks", "View and manage this session's background work", "", ["bashes"]),
    ("add-dir", "Add a working directory", "<path>", []),
    ("plugin", "Manage Claude Code plugins", "", ["plugins"]),
    ("statusline", "Set up the status line", "", []),
    ("ide", "Manage IDE integrations and show status", "", []),
    ("login", "Sign in with your Anthropic account", "", []),
    ("logout", "Sign out from your Anthropic account", "", []),
    ("release-notes", "View release notes", "", []),
    ("privacy-settings", "View and update your privacy settings", "", []),
    ("install-github-app", "Set up Claude GitHub Actions for a repository", "", []),
    ("feedback", "Submit feedback / bug report", "", ["bug"]),
]


def terminal_only_commands():
    return [{"name": n, "description": d, "argumentHint": h, "aliases": a, "src": "terminal"} for n, d, h, a in TERMINAL_COMMANDS]


def claude_bin():
    import shutil
    for c in (shutil.which("claude"), os.path.expanduser("~/.local/bin/claude"), os.path.expanduser("~/.claude/local/claude")):
        if c and os.access(c, os.X_OK):
            return c
    raise RuntimeError("no encuentro el programa claude")


def probe_commands(cwd):
    import select
    import subprocess
    args = [claude_bin(), "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--no-session-persistence", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--settings", '{"disableAllHooks":true}']
    p = subprocess.Popen(args, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    try:
        p.stdin.write(b'{"type":"control_request","request_id":"cg","request":{"subtype":"initialize"}}\n')
        p.stdin.flush()
        end, buf = time.time() + COMMANDS_TIMEOUT, b""
        while time.time() < end:
            r, _, _ = select.select([p.stdout], [], [], 1)
            if not r:
                if p.poll() is not None:
                    break
                continue
            chunk = os.read(p.stdout.fileno(), 1 << 16)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("type") != "control_response":
                    continue
                resp = d.get("response") or {}
                if resp.get("subtype") != "success":
                    raise RuntimeError(str(resp.get("error") or "respuesta de error"))
                return clean_commands((resp.get("response") or {}).get("commands") or [])
        raise RuntimeError("claude no ha respondido a tiempo")
    finally:
        try:
            p.kill()
        except OSError:
            pass
        p.wait()


def clean_commands(raw):
    out, seen = [], set()
    for c in raw:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip().lstrip("/")
        if not re.match(r"^[A-Za-z0-9][\w:.-]{0,80}$", name) or name.startswith("_") or name in seen:
            continue
        seen.add(name)
        desc, end = str(c.get("description") or ""), str(c.get("descriptionEnding") or "")
        if end and desc.endswith(end):
            desc = desc[: -len(end)]
        src = "builtin" if c.get("builtin") else end.strip(" ()") or ("plugin" if ":" in name else "")
        desc = " ".join(str(c.get("menuDescription") or desc).split())
        out.append({"name": name, "description": desc if len(desc) <= 300 else desc[:299] + "…",
                    "argumentHint": str(c.get("argumentHint") or "")[:200],
                    "aliases": [str(a) for a in (c.get("aliases") or []) if isinstance(a, str)][:6], "src": src})
    names = {x["name"] for x in out} | {a for x in out for a in x["aliases"]}
    out += [t for t in terminal_only_commands() if t["name"] not in names]
    return out


# ---------- vista «Equipo»: actividad en GitHub de cada persona del equipo ----------
# La recogida es build_team_activity.py (también se puede ejecutar suelto). Se hace una vez al arrancar el servidor
# y después solo al pulsar «Actualizar ahora», y tarda 15–25 min. El equipo (logins y repos que se revisan rama a rama) está en ~/.config/clawgraph/equipo.json; el
# resultado, en ~/.cache/clawgraph/equipo.json. Un cerrojo (equipo.lock) evita que dos instancias lo hagan a la vez.
TEAM_USERS_MAX = 50
TEAM_REPOS_MAX = 300
SEEN_MAX = 1000          # alertas marcadas como vistas que se recuerdan (las más antiguas se olvidan)
SEEN_DAYS = 120          # y como mucho este tiempo
SEEN_ID_RE = re.compile(r"^[A-Za-z0-9:#._/@|,+-]{1,400}$")


def team_cfg_file():
    return os.path.join(config_dir(), "equipo.json")


def seen_file():
    return os.path.join(config_dir(), "alertas-vistas.json")


def team_cache_dir():
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "clawgraph")


class Team:
    def __init__(self):
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.manual = True     # al arrancar se actualiza una vez (si los datos son viejos); luego, solo con «Actualizar ahora»
        self.startup = True
        self.running = False
        self.progress = ""
        self.error = ""
        self.data = None       # {"snapshot", "team"}
        self.mtime = 0
        self.follows = self.load_follows()
        self.seen = self.load_seen()  # alertas de la vista «Equipo» marcadas como vistas: id -> momento (ms)

    @staticmethod
    def data_file():
        return os.path.join(team_cache_dir(), "equipo.json")

    def data_age(self):
        try:
            return time.time() - os.path.getmtime(self.data_file())
        except OSError:
            return float("inf")

    @staticmethod
    def load_follows():
        import build_team_activity as bta
        try:
            with open(team_cfg_file(), encoding="utf-8") as f:
                d = json.load(f)
            return {"repos": [str(r) for r in d.get("repos") or [] if bta.REPO_RE.match(str(r))],
                    "users": [str(u) for u in d.get("users") or [] if bta.LOGIN_RE.match(str(u))][:TEAM_USERS_MAX]}
        except (OSError, ValueError, AttributeError, TypeError):
            return json.loads(json.dumps(bta.DEFAULT_FOLLOWS))

    @staticmethod
    def load_seen():
        try:
            with open(seen_file(), encoding="utf-8") as f:
                d = json.load(f)
            return {str(k): int(v) for k, v in (d.get("seen") or {}).items() if SEEN_ID_RE.match(str(k))}
        except (OSError, ValueError, AttributeError, TypeError):
            return {}

    def seen_action(self, op, aid):
        if not SEEN_ID_RE.match(aid):
            return {"ok": False, "error": "Alerta no válida."}
        with self.lock:
            seen = dict(self.seen)
            if op == "seen":
                seen[aid] = now_ms()
            else:
                seen.pop(aid, None)
            limit = now_ms() - SEEN_DAYS * 86400000
            seen = dict(sorted(((k, v) for k, v in seen.items() if v >= limit), key=lambda kv: kv[1])[-SEEN_MAX:])
            path = seen_file()
            try:
                os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump({"seen": seen}, fh, ensure_ascii=False, indent=1)
                os.replace(tmp, path)
            except OSError as e:
                return {"ok": False, "error": f"No se ha podido guardar: {e}"}
            self.seen = seen
        return {"ok": True, "seen": seen}

    def reload_data(self):
        try:
            m = os.path.getmtime(self.data_file())
        except OSError:
            return
        if m == self.mtime:
            return
        try:
            with open(self.data_file(), encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get("snapshot"), dict) and isinstance(d.get("team"), list):
                with self.lock:
                    self.data, self.mtime = d, m
        except (OSError, ValueError):
            pass

    def status(self):
        snap = (self.data or {}).get("snapshot") or {}
        return {"ver": self.mtime, "running": self.running, "progress": self.progress, "error": self.error,
                "at": f"{snap.get('date')} {snap.get('time')}" if snap else None}

    def get(self):
        self.reload_data()
        with self.lock:
            return {"ok": True, "data": self.data, "follows": self.follows, "seen": self.seen, **self.status()}

    def action(self, body):
        import build_team_activity as bta
        op = body.get("op")
        if op == "refresh":
            if self.running:
                return {"ok": False, "error": "Ya se está actualizando."}
            if not self.follows["users"]:
                return {"ok": False, "error": "Añade antes a alguien al equipo."}
            self.manual = True
            self.wake.set()
            return {"ok": True, **self.status(), "running": True}
        if op in ("seen", "unseen"):
            return self.seen_action(op, str(body.get("id") or ""))
        if op in ("addrepo", "rmrepo"):
            return self.repo_action(op, str(body.get("repo") or ""))
        login = str(body.get("login") or "").strip().lstrip("@")
        if not bta.LOGIN_RE.match(login):
            return {"ok": False, "error": "Login de GitHub no válido."}
        with self.lock:
            f = {"repos": list(self.follows["repos"]), "users": list(self.follows["users"])}
            low = [u.lower() for u in f["users"]]
            if op == "add":
                if login.lower() in low:
                    return {"ok": False, "error": f"{login} ya está en el equipo."}
                if len(f["users"]) >= TEAM_USERS_MAX:
                    return {"ok": False, "error": f"Como mucho {TEAM_USERS_MAX} personas."}
                f["users"].append(login)
            elif op == "remove":
                if login.lower() not in low:
                    return {"ok": False, "error": f"{login} no está en el equipo."}
                del f["users"][low.index(login.lower())]
            else:
                return {"ok": False, "error": "Acción no válida."}
            err = self.save_follows(f)
            if err:
                return {"ok": False, "error": err}
        print(f"[equipo] {op} {login}", flush=True)
        return {"ok": True, "follows": f}

    def save_follows(self, f):
        """Guarda personas y repos (con self.lock tomado). Devuelve el error, o None."""
        path = team_cfg_file()
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(f, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except OSError as e:
            return f"No se ha podido guardar: {e}"
        self.follows = f
        return None

    def repo_action(self, op, raw):
        """Repos que se revisan rama a rama. Vale «dueño/nombre» o su URL de GitHub; al añadir se comprueba en
        GitHub que existe (y se guarda con su nombre exacto)."""
        import build_team_activity as bta
        name = re.sub(r"^(?:https?://github\.com/)", "", raw.strip(), flags=re.I)
        name = re.sub(r"\.git$", "", name.strip("/"))
        if not bta.REPO_RE.match(name):
            return {"ok": False, "error": "Escribe el repo como dueño/nombre (por ejemplo octocat/hello-world) o pega su URL."}
        low = [r.lower() for r in self.follows["repos"]]
        if op == "rmrepo":
            if name.lower() not in low:
                return {"ok": False, "error": f"{name} no está en la lista."}
        else:
            if name.lower() in low:
                return {"ok": False, "error": f"{name} ya está en la lista."}
            if len(low) >= TEAM_REPOS_MAX:
                return {"ok": False, "error": f"Como mucho {TEAM_REPOS_MAX} repos."}
            try:
                p = gh("api", f"repos/{name}", "--jq", ".full_name", timeout=20)
            except Exception as e:
                return {"ok": False, "error": f"No se ha podido consultar GitHub: {e}"}
            real = p.stdout.decode("utf-8", "replace").strip()
            if p.returncode != 0 or not bta.REPO_RE.match(real):
                return {"ok": False, "error": f"No encuentro {name} en GitHub (o tu gh no tiene acceso)."}
            name = real
        with self.lock:
            f = {"repos": list(self.follows["repos"]), "users": list(self.follows["users"])}
            low = [r.lower() for r in f["repos"]]
            if op == "rmrepo":
                if name.lower() in low:
                    del f["repos"][low.index(name.lower())]
            elif name.lower() not in low:
                f["repos"].append(name)
            err = self.save_follows(f)
            if err:
                return {"ok": False, "error": err}
        print(f"[equipo] {op} {name}", flush=True)
        return {"ok": True, "follows": f, "repo": name}

    def loop(self):
        while True:
            try:
                self.reload_data()
                if self.manual:
                    self.manual = False
                    # al arrancar, solo si los datos son viejos: el servidor se apaga al cerrar la ventana y se
                    # vuelve a arrancar al abrirla, y la recogida es larga y gasta el límite de la API de GitHub
                    fresh = self.startup and self.data_age() < TEAM_STARTUP_FRESH
                    self.startup = False
                    if self.follows["users"] and not fresh:  # lienzo en blanco: sin nadie no se consulta GitHub
                        self.run()
            except Exception as e:  # el hilo no debe morir
                print(f"[equipo] {e}", flush=True)
                self.running = False
            self.wake.wait(60)
            self.wake.clear()

    def run(self):
        import fcntl
        import build_team_activity as bta
        os.makedirs(team_cache_dir(), mode=0o700, exist_ok=True)
        lockf = open(os.path.join(team_cache_dir(), "equipo.lock"), "w")
        try:
            try:
                fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self.error = "Otra instancia de ClawGraph lo está actualizando; sus datos aparecerán aquí al acabar."
                return
            self.running, self.error, self.progress = True, "", "empezando…"
            t0 = time.time()
            print("[equipo] actualizando desde GitHub…", flush=True)

            def log(msg):
                m = msg.strip()
                if not m.startswith(("gh:", "graphql:")):
                    self.progress = m
                print(f"[equipo] {m}", flush=True)
            with self.lock:
                follows = json.loads(json.dumps(self.follows))
            try:
                res = bta.collect(follows, log=log)
            except bta.TeamError as e:
                self.error = f"No se ha podido actualizar: {e}"
                print(f"[equipo] ERROR: {e}", flush=True)
                return
            except Exception as e:
                self.error = f"No se ha podido actualizar: {e}"
                print(f"[equipo] ERROR: {e!r}", flush=True)
                return
            path = self.data_file()
            tmp = path + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"snapshot": res["snapshot"], "team": res["team"]}, fh, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, path)
            print(f"[equipo] {res['ok']} ({int(time.time() - t0)} s)", flush=True)
        finally:
            self.running, self.progress = False, ""
            lockf.close()
            self.reload_data()


TEAM = None


# ---------- abrir una terminal en la carpeta de una sesión (solo desde este PC) ----------
_TERM = []  # caché: [(tipo, programa)]


def is_wsl():
    if os.environ.get("WSL_DISTRO_NAME"):
        return True
    try:
        with open("/proc/sys/kernel/osrelease", encoding="utf-8") as f:
            return "microsoft" in f.read().lower()
    except OSError:
        return False


def terminal_kind():
    """('wsl', wt.exe o None) dentro de WSL; ('linux', programa) con una terminal de escritorio; o (None, None)."""
    if not _TERM:
        import shutil
        if is_wsl():
            wt = shutil.which("wt.exe") or next(iter(sorted(glob.glob("/mnt/c/Users/*/AppData/Local/Microsoft/WindowsApps/wt.exe"))), None)
            _TERM.append(("wsl", wt) if wt or shutil.which("cmd.exe") else (None, None))
        else:
            for t in ("x-terminal-emulator", "gnome-terminal", "konsole", "xfce4-terminal", "kitty", "alacritty", "xterm"):
                if shutil.which(t):
                    _TERM.append(("linux", t))
                    break
            else:
                _TERM.append((None, None))
    return _TERM[0]


def open_terminal(path):
    """Abre una terminal nueva en `path`. En WSL, una pestaña de Windows Terminal con esta misma distribución
    (sin él, la consola de Windows); en Linux, la terminal del escritorio heredando la carpeta."""
    import subprocess
    kind, prog = terminal_kind()
    distro = os.environ.get("WSL_DISTRO_NAME")
    wsl = ["wsl.exe", *(["-d", distro] if distro else []), "--cd", path]
    if kind == "wsl":
        # wt.exe separa subórdenes con «;»: con un «;» en la ruta se usa la consola de Windows
        cmd = [prog, "new-tab", *wsl] if prog and ";" not in path else ["cmd.exe", "/c", "start", *wsl]
        cwd = HERE  # un programa de Windows no puede arrancar en una carpeta solo de Linux
    elif kind == "linux":
        cmd, cwd = [prog], path
    else:
        return {"ok": False, "error": "No encuentro ninguna terminal que abrir en este equipo."}
    try:
        subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        return {"ok": False, "error": f"No se ha podido abrir la terminal: {e}"}
    print(f"[terminal] {path}", flush=True)
    return {"ok": True}


# ---------- explorar carpetas: «Nueva sesión» → «Elegir carpeta…» (solo desde este PC) ----------
# El selector lo pinta la página, con el estilo de la app; el servidor solo da los nombres de las subcarpetas de una
# carpeta (nunca ficheros ni su contenido) y si son repos git. Desde WSL, Windows se ve en /mnt/<unidad>.
DIRS_MAX = 2000      # subcarpetas como mucho por carpeta
GIT_MARK_MAX = 400   # a cuántas se les mira si son repo (en /mnt/c cada comprobación cuesta)
WIN_SKIP_USERS = {"Public", "Default", "Default User", "All Users"}


def dir_places():
    """Accesos rápidos del selector: carpeta personal, la de Windows y sus unidades (en WSL) y la raíz."""
    out = [{"id": "home", "path": os.path.expanduser("~")}]
    if is_wsl():
        try:
            for n in sorted(os.listdir("/mnt/c/Users")):
                p = os.path.join("/mnt/c/Users", n)
                if n not in WIN_SKIP_USERS and os.path.isdir(os.path.join(p, "Desktop")):
                    out.append({"id": "winhome", "path": p, "name": n})
        except OSError:
            pass
        try:
            drives = sorted(n for n in os.listdir("/mnt") if len(n) == 1 and n.isalpha() and os.path.isdir("/mnt/" + n))
        except OSError:
            drives = []
        out += [{"id": "drive", "path": "/mnt/" + d, "name": d.upper() + ":"} for d in drives]
    out.append({"id": "root", "path": "/"})
    return out


def list_dirs(path, hidden=False):
    path = os.path.expanduser(str(path or "").strip() or "~")
    if not os.path.isabs(path):
        return {"ok": False, "error": "La ruta tiene que ser absoluta (vale ~/…)."}
    path = os.path.normpath(path)
    if not os.path.isdir(path):
        return {"ok": False, "error": f"{path} no existe o no es una carpeta."}
    names, truncated = [], False
    try:
        with os.scandir(path) as it:
            for e in it:
                if not hidden and e.name.startswith((".", "$")):  # ocultas de Linux y de sistema de Windows ($Recycle.Bin…)
                    continue
                try:
                    if not e.is_dir():
                        continue
                except OSError:
                    continue
                if len(names) >= DIRS_MAX:
                    truncated = True
                    break
                names.append(e.name)
    except PermissionError:
        return {"ok": False, "error": f"No tienes permiso para ver {path}."}
    except OSError as e:
        return {"ok": False, "error": f"No se puede leer {path}: {e.strerror or e}"}
    names.sort(key=str.casefold)
    dirs = []
    for i, n in enumerate(names):
        d = {"name": n}
        full = os.path.join(path, n)
        if i < GIT_MARK_MAX and os.path.exists(os.path.join(full, ".git")):
            d["branch"] = read_git_branch(full) or ""
        dirs.append(d)
    return {"ok": True, "path": path, "parent": os.path.dirname(path) if path != "/" else None,
            "dirs": dirs, "truncated": truncated, "places": dir_places()}


URL_OPEN_RE = re.compile(r"^https?://[^\s\x00-\x1f\x7f\"<>]{1,2000}$")


def open_url(url):
    """Abre un enlace (http/https) en el navegador predeterminado de este PC: en WSL, el de Windows
    (explorer.exe <url>); en Linux, xdg-open. La ventana del visor usa un perfil de navegador aparte,
    sin las sesiones iniciadas del usuario (GitHub…), así que no se abre ahí."""
    import shutil
    import subprocess
    url = str(url or "")
    if not URL_OPEN_RE.match(url):
        return {"ok": False, "error": "Enlace no válido."}
    if is_wsl():
        prog = shutil.which("wslview") or shutil.which("explorer.exe") or (os.path.exists("/mnt/c/Windows/explorer.exe") and "/mnt/c/Windows/explorer.exe")
    else:
        prog = shutil.which("xdg-open")
    if not prog:
        return {"ok": False, "error": "No encuentro con qué abrir el enlace."}
    try:
        subprocess.Popen([prog, url], cwd=HERE, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        return {"ok": False, "error": f"No se ha podido abrir: {e}"}
    return {"ok": True}


def gtabs_action(body):
    import secrets as _secrets
    action = body.get("action")
    with GTABS_LOCK:
        g = {"tabs": [dict(x) for x in GTABS["tabs"]], "assign": dict(GTABS["assign"]),
             "pos": {k: dict(v) for k, v in GTABS["pos"].items()}}
        ids = {x["id"] for x in g["tabs"]}
        out = {}
        if action == "mktab":
            name, err = clean_name(body.get("name"), GTAB_NAME_MAX)
            if err:
                return {"ok": False, "error": err}
            if len(g["tabs"]) >= GTAB_MAX:
                return {"ok": False, "error": f"Como mucho {GTAB_MAX} pestañas."}
            tid = "t" + _secrets.token_hex(4)
            g["tabs"].append({"id": tid, "name": name})
            out["id"] = tid
        elif action == "rntab":
            name, err = clean_name(body.get("name"), GTAB_NAME_MAX)
            if err:
                return {"ok": False, "error": err}
            t = next((x for x in g["tabs"] if x["id"] == body.get("id")), None)
            if not t:
                return {"ok": False, "error": "Esa pestaña ya no existe."}
            t["name"] = name
        elif action == "rmtab":
            tid = body.get("id")
            if tid not in ids:
                return {"ok": False, "error": "Esa pestaña ya no existe."}
            g["tabs"] = [x for x in g["tabs"] if x["id"] != tid]
            out["moved"] = sum(1 for v in g["assign"].values() if v == tid)
            g["assign"] = {k: v for k, v in g["assign"].items() if v != tid}
            g["pos"].pop(tid, None)
        elif action == "assign":
            sid, tid = str(body.get("sid") or ""), body.get("tab")
            if not UUID_RE.match(sid):
                return {"ok": False, "error": "Sesión no válida."}
            if tid in (None, "", "all"):
                g["assign"].pop(sid, None)
            elif tid in ids:
                g["assign"][sid] = tid
            else:
                return {"ok": False, "error": "Esa pestaña ya no existe."}
        elif action == "pos":
            # pos: {nodo: [x, y] | null} — se mezcla con lo guardado; null olvida la posición de ese nodo
            tid = body.get("tab")
            if tid != "all" and tid not in ids:
                return {"ok": False, "error": "Esa pestaña ya no existe."}
            cur = g["pos"].get(tid, {})
            for k, v in (body.get("pos") or {}).items() if isinstance(body.get("pos"), dict) else ():
                if not gnode_ok(k):
                    continue
                cur.pop(k, None)
                p = gpoint(v)
                if p:
                    cur[k] = p
            g["pos"][tid] = dict(list(cur.items())[-GPOS_MAX:])
        elif action == "resetpos":
            tid = body.get("tab")
            if tid != "all" and tid not in ids:
                return {"ok": False, "error": "Esa pestaña ya no existe."}
            g["pos"].pop(tid, None)
        else:
            return {"ok": False, "error": "Acción no válida."}
        path = gtabs_file()
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(g, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except OSError as e:
            return {"ok": False, "error": f"No se ha podido guardar: {e}"}
        globals()["GTABS"] = g
    if action != "pos":
        print(f"[grafo] {action}", flush=True)
    return {"ok": True, "gtabs": g, **out}


TEAM_STARTUP_FRESH = 12 * 3600    # «Equipo»: al arrancar no se recoge de nuevo si los datos tienen menos de esto
CLIENT_ALIVE = 75.0               # otra ventana que ha consultado hace menos de esto sigue abierta (en segundo plano,
                                  # Chrome puede espaciar sus consultas hasta una por minuto)
SHUTDOWN_GRACE = 5.0              # margen tras cerrar la ventana de la app: si vuelve a conectar (recarga), no se cierra nada


def load_aliases():
    global ALIASES
    try:
        with open(aliases_file(), encoding="utf-8") as f:
            d = json.load(f)
        ALIASES = {k: str(v)[:ALIAS_MAX] for k, v in d.items() if UUID_RE.match(k) and str(v).strip()}
    except (OSError, ValueError, AttributeError):
        ALIASES = {}


def set_alias(sid, name):
    """Pone (o quita, con nombre vacío) el nombre de una sesión y lo guarda en disco."""
    if not UUID_RE.match(str(sid or "")):
        return {"ok": False, "error": "Sesión no válida."}
    if name is not None and not isinstance(name, str):
        return {"ok": False, "error": "Nombre no válido."}
    name = " ".join("".join(ch for ch in (name or "") if ch.isprintable()).split())
    if len(name) > ALIAS_MAX:
        return {"ok": False, "error": f"Máximo {ALIAS_MAX} caracteres."}
    with ALIASES_LOCK:
        new = dict(ALIASES)
        if name:
            new[sid] = name
        else:
            new.pop(sid, None)
        path = aliases_file()
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(new, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except OSError as e:
            return {"ok": False, "error": f"No se ha podido guardar: {e}"}
        globals()["ALIASES"] = new
    print(f"[nombre] {sid[:8]} → {name or '(nombre original)'}", flush=True)
    return {"ok": True, "alias": name or None}


# Imágenes pegadas en la caja de la conversación: se guardan aquí y el mensaje lleva su ruta, para que Claude
# la abra. Solo se aceptan imágenes reconocidas por su cabecera (no por lo que diga el navegador).
IMAGE_MAX = 10 * 1024 * 1024
IMAGE_KEEP_DAYS = 30
IMAGE_NAME_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}\.(png|jpg|gif|webp)$")
# animaciones de la pantalla de carga (Clawd 400, CC BY 4.0): una por línea, con su número en "n"; se lee una vez
BOOT_ANIMS = None


def boot_anim(want=""):
    """Una animación de clawd-carga.jsonl como JSON para incrustar en un <script>: la número `want` si existe (la que
    ya mostraba la página de carga del lanzador), si no una al azar. "null" si falta el fichero."""
    global BOOT_ANIMS
    if BOOT_ANIMS is None:
        try:
            with open(os.path.join(HERE, "clawd-carga.jsonl"), "rb") as f:
                BOOT_ANIMS = [l.strip() for l in f if l.strip()]
        except OSError:
            BOOT_ANIMS = []
    if not BOOT_ANIMS:
        return b"null"
    line = next((l for l in BOOT_ANIMS if re.fullmatch(r"\d{3}", want) and l.startswith(b'{"n":"%s"' % want.encode())), None)
    return (line or random.choice(BOOT_ANIMS)).replace(b"</", b"<\\/")


FONT_FILES = ("/fuentes/VT323-Regular.ttf", "/fuentes/PressStart2P-Regular.ttf")  # lista cerrada: nada de rutas del cliente
IMAGE_MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}


def images_dir():
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "clawgraph", "imagenes")


def image_ext(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def save_image(data):
    import secrets
    ext = image_ext(data)
    if not ext:
        return {"ok": False, "error": "Solo se pueden adjuntar imágenes PNG, JPEG, GIF o WebP."}
    d = images_dir()
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
        cutoff = time.time() - IMAGE_KEEP_DAYS * 86400  # de paso, se borran las de hace más de un mes
        for f in os.listdir(d):
            if IMAGE_NAME_RE.match(f) and os.path.getmtime(os.path.join(d, f)) < cutoff:
                os.remove(os.path.join(d, f))
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}.{ext}"
        path = os.path.join(d, name)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
    except OSError as e:
        return {"ok": False, "error": f"No se ha podido guardar la imagen: {e}"}
    print(f"[imagen] {name} ({len(data) // 1024} KB)", flush=True)
    return {"ok": True, "path": path, "name": name}


def load_remote_key(path):
    """Lee la clave del modo remoto o la crea (solo legible por tu usuario). Borrar el fichero la invalida."""
    import secrets
    try:
        with open(path, encoding="utf-8") as f:
            k = f.read().strip()
        if len(k) >= 16:
            return k
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    k = secrets.token_urlsafe(18)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(k + "\n")
    return k


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_bytes(self, code, body, ctype, cache=False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "max-age=86400" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code, obj):
        self.send_bytes(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def host_ok(self):
        # protección frente a DNS rebinding: solo se aceptan peticiones dirigidas a localhost
        host = (self.headers.get("Host") or "").lower()
        return host in (f"localhost:{PORT}", f"127.0.0.1:{PORT}", f"[::1]:{PORT}")

    def cookie_name(self):
        return f"cg_key_{PORT}"

    def key_ok(self):
        if not REMOTE_KEY:
            return False
        import hmac
        from http.cookies import SimpleCookie
        try:
            c = SimpleCookie(self.headers.get("Cookie") or "").get(self.cookie_name())
        except Exception:
            return False
        return bool(c) and hmac.compare_digest(c.value, REMOTE_KEY)

    def access(self):
        """'local' (este PC, dirigido a localhost), 'remote' (con la clave del modo remoto) o None."""
        ip = self.client_address[0]
        if (ip in ("127.0.0.1", "::1") or ip.startswith("::ffff:127.")) and self.host_ok():
            return "local"
        # Con clave se acepta cualquier Host (IP de la red, nombre de Tailscale…): una página ajena que
        # intentara DNS rebinding no tiene la cookie de este origen, así que no pasa de aquí.
        if self.key_ok():
            return "remote"
        return None

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        acc = self.access()
        if not acc:
            import hmac
            k = (q.get("k") or [""])[0]
            if REMOTE_KEY and k and u.path in ("/", "/index.html") and hmac.compare_digest(k, REMOTE_KEY):
                # clave correcta: se guarda en una cookie y se quita de la URL (que no quede en el historial)
                self.send_response(303)
                self.send_header("Location", "/")
                self.send_header("Set-Cookie", f"{self.cookie_name()}={REMOTE_KEY}; Max-Age=31536000; Path=/; HttpOnly; SameSite=Lax")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", "0")
                self.end_headers()
                print(f"[remoto] nuevo dispositivo autorizado desde {self.client_address[0]}", flush=True)
                return
            if REMOTE_KEY and u.path in ("/", "/index.html"):
                return self.send_bytes(403, DENIED_HTML, "text/html; charset=utf-8")
            return self.send_bytes(403, b"forbidden", "text/plain")
        if u.path == "/api/state":
            since = int((q.get("since") or ["0"])[0] or 0)
            client = (q.get("client") or [""])[0]
            STORE.cancel_shutdown(client)  # la ventana sigue (o ha vuelto tras recargar)
            STORE.seen_client(client)
            if q.get("look") and acc == "local":
                set_look(q["look"][0])
            # exitOnClose: este servidor entiende schedule con «sessions» y se apaga al cerrar la ventana de la app
            return self.send_json(200, {**STORE.snapshot(since), "remote": bool(REMOTE_KEY), "exitOnClose": True, "uiLook": LOOK, "firstRun": FIRST,
                                          "terminal": terminal_kind()[0] if acc == "local" else None,
                                          "local": acc == "local", "team": TEAM.status()})
        if u.path == "/api/sessions":
            return self.send_json(200, STORE.sessions_index())
        if u.path == "/api/team":
            return self.send_json(200, TEAM.get())
        if u.path == "/api/commands":
            return self.send_json(200, STORE.commands((q.get("sid") or [""])[0]))
        if u.path == "/api/changes":  # ficheros cambiados sin commitear de una sesión (el modal del contador)
            res = STORE.changes((q.get("sid") or [""])[0])
            return self.send_json(200 if res.get("ok") else 404, res)
        if u.path == "/api/launchables":
            return self.send_json(200, {"dirs": STORE.launchables()})
        if u.path == "/api/dirs":  # subcarpetas para el selector de «Nueva sesión»: solo nombres y solo desde este PC
            if acc != "local":
                return self.send_json(403, {"ok": False, "error": "Solo desde este equipo."})
            return self.send_json(200, list_dirs((q.get("path") or [""])[0], (q.get("hidden") or [""])[0] == "1"))
        if u.path == "/api/agent":
            try:
                off = max(0, int((q.get("from") or ["0"])[0] or 0))
            except ValueError:
                off = 0
            res = STORE.agent_feed((q.get("sid") or [""])[0], (q.get("aid") or [""])[0], off)
            return self.send_json(200 if res.get("ok") else 404, res)
        if u.path == "/api/image":  # miniaturas de las imágenes adjuntas (solo las guardadas por el visor)
            name = (q.get("name") or [""])[0]
            if not IMAGE_NAME_RE.match(name):
                return self.send_bytes(404, b"not found", "text/plain")
            try:
                with open(os.path.join(images_dir(), name), "rb") as f:
                    data = f.read()
            except OSError:
                return self.send_bytes(404, b"not found", "text/plain")
            return self.send_bytes(200, data, IMAGE_MIME[name.rsplit(".", 1)[1]])
        if u.path == "/api/pane":
            sid = (q.get("sid") or [""])[0]
            return self.send_json(200, STORE.capture(sid))
        if u.path in FONT_FILES:  # fuentes del tema «Retro» (SIL OFL 1.1): ver «Créditos» del README
            with open(os.path.join(HERE, u.path.lstrip("/")), "rb") as f:
                return self.send_bytes(200, f.read(), "font/ttf", cache=True)
        if u.path == "/idiomas.json":  # traducciones de la interfaz (clave = el texto en español)
            with open(os.path.join(HERE, "idiomas.json"), "rb") as f:
                return self.send_bytes(200, f.read(), "application/json")
        if u.path == "/clawd.json":  # animaciones del muñeco (Clawd 400, CC BY 4.0): ver «Créditos» del README
            with open(os.path.join(HERE, "clawd.json"), "rb") as f:
                return self.send_bytes(200, f.read(), "application/json")
        if u.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                html = f.read().replace(b"__CG_TOKEN__", TOKEN.encode())
            want = (parse_qs(u.query).get("anim") or [""])[0]
            html = html.replace(b"/*__CG_BOOT_ANIM__*/null", boot_anim(want), 1)
            return self.send_bytes(200, html, "text/html; charset=utf-8")
        self.send_bytes(404, b"not found", "text/plain")

    def do_POST(self):
        acc = self.access()
        if not acc:
            return self.send_bytes(403, b"forbidden", "text/plain")
        origin = (self.headers.get("Origin") or "").lower()
        allowed = {f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}"}
        if acc == "remote":  # misma página servida a otro dispositivo: su origen es el Host con el que llegó
            host = (self.headers.get("Host") or "").lower()
            allowed |= {f"http://{host}", f"https://{host}"}
        if origin and origin not in allowed:
            return self.send_bytes(403, b"forbidden origin", "text/plain")
        import hmac
        if not hmac.compare_digest(self.headers.get("X-CG-Token", ""), TOKEN):
            return self.send_bytes(403, b"bad token", "text/plain")
        u = urlparse(self.path)
        if u.path not in ("/api/send", "/api/merge", "/api/refresh-prs", "/api/launch", "/api/rename", "/api/upload", "/api/menu", "/api/archive", "/api/library", "/api/gtabs", "/api/dialog", "/api/shutdown", "/api/terminal", "/api/open", "/api/team", "/api/firstrun"):
            return self.send_bytes(404, b"not found", "text/plain")
        if u.path == "/api/upload":  # el cuerpo es la imagen tal cual
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n <= 0 or n > IMAGE_MAX:
                self.close_connection = True
                return self.send_json(413, {"ok": False, "error": f"La imagen debe ocupar menos de {IMAGE_MAX // 1048576} MB."})
            res = save_image(self.rfile.read(n))
            return self.send_json(200 if res["ok"] else 400, res)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(n, 1_000_000)) or b"{}")
        except Exception:
            return self.send_json(400, {"ok": False, "error": "JSON inválido"})
        if u.path == "/api/refresh-prs":
            STORE.request_refresh(body.get("repo"))
            return self.send_json(200, {"ok": True})
        if u.path == "/api/rename":
            res = set_alias(body.get("sid"), body.get("name"))
            return self.send_json(200 if res.get("ok") else 400, res)
        if u.path == "/api/library":
            res = library_action(body)
            return self.send_json(200 if res.get("ok") else 409, res)
        if u.path == "/api/gtabs":
            res = gtabs_action(body)
            return self.send_json(200 if res.get("ok") else 409, res)
        if u.path == "/api/team":
            res = TEAM.action(body)
            return self.send_json(200 if res.get("ok") else 409, res)
        if u.path == "/api/firstrun":  # idioma elegido la primera vez y recorrido guiado ya visto
            res = set_first(body)
            return self.send_json(200 if res.get("ok") else 400, res)
        if u.path == "/api/archive":
            res = STORE.archive_action(body)
            return self.send_json(200 if res.get("ok") else 409, res)
        if u.path == "/api/shutdown":
            res = STORE.shutdown_action(body)
            return self.send_json(200 if res.get("ok") else 400, res)
        if u.path == "/api/open":  # igual: abre el navegador de este PC
            res = open_url(body.get("url")) if acc == "local" else {"ok": False, "error": "Solo desde este equipo."}
            return self.send_json(200 if res.get("ok") else 409, res)
        if u.path == "/api/terminal":  # abre una ventana en este PC: nunca a petición de otro dispositivo
            res = STORE.terminal_action(body) if acc == "local" else {"ok": False, "error": "Solo desde este equipo."}
            return self.send_json(200 if res.get("ok") else 409, res)
        if u.path == "/api/dialog":
            res = STORE.dialog_action(body)
            return self.send_json(200 if res.get("ok") else 409, res)
        if u.path == "/api/menu":
            res = STORE.menu_action(body)
            return self.send_json(200 if res.get("ok") else 409, res)
        if u.path == "/api/launch":
            res = STORE.launch(body)
            return self.send_json(200 if res.get("ok") else 409, res)
        if u.path == "/api/merge":
            res = STORE.merge(body)
            return self.send_json(200 if res.get("ok") else 409, res)
        res = STORE.send(body.get("sid", ""), text=body.get("text"), key=body.get("key"),
                         submit=body.get("submit", True), interrupt=bool(body.get("interrupt")))
        return self.send_json(200 if res.get("ok") else 409, res)


def main():
    ap = argparse.ArgumentParser(description="Visor local de interacciones entre sesiones de Claude Code")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", help="Dirección en la que escuchar (por defecto 127.0.0.1; con --remote, 0.0.0.0)")
    ap.add_argument("--remote", action="store_true",
                    help="Modo remoto: escucha en la red y deja entrar a otros dispositivos que presenten la clave")
    ap.add_argument("--key-file", help="Fichero de la clave del modo remoto (por defecto ~/.config/clawgraph/remote-key)")
    ap.add_argument("--context-window", type=int, help="Tamaño de la ventana de contexto en tokens (por defecto se deduce del modelo)")
    ap.add_argument("--root", action="append", help="Directorio .claude a vigilar (repetible). Por defecto ~/.claude")
    ap.add_argument("--log", help="Escribir la salida en este fichero (para arrancarlo en segundo plano)")
    args = ap.parse_args()
    roots = [os.path.expanduser(r) for r in (args.root or ["~/.claude"])]
    if args.log:
        f = open(os.path.expanduser(args.log), "a", buffering=1, encoding="utf-8")
        sys.stdout = sys.stderr = f
        print(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} arranque ---", flush=True)

    import secrets
    global STORE, TOKEN, PORT, CONTEXT_WINDOW_OVERRIDE, REMOTE_KEY, TEAM
    if args.remote:
        kf = os.path.expanduser(args.key_file or default_key_file())
        REMOTE_KEY = load_remote_key(kf)
        print(f"Modo remoto: se aceptan otros dispositivos con la clave guardada en {kf}", flush=True)
    host = args.host or ("0.0.0.0" if args.remote else "127.0.0.1")
    CONTEXT_WINDOW_OVERRIDE = args.context_window
    TOKEN = secrets.token_urlsafe(24)
    PORT = args.port
    load_aliases()
    load_archive()
    load_library()
    load_gtabs()
    load_look()
    load_first()
    TEAM = Team()
    STORE = Store(roots)
    print("Leyendo transcripts...", flush=True)
    STORE.tick()
    threading.Thread(target=STORE.loop, daemon=True).start()
    threading.Thread(target=STORE.pr_loop, daemon=True).start()
    threading.Thread(target=STORE.git_loop, daemon=True).start()
    threading.Thread(target=TEAM.loop, daemon=True).start()
    srv = ThreadingHTTPServer((host, args.port), Handler)
    print(f"ClawGraph en http://localhost:{args.port}  (vigilando: {', '.join(roots)})", flush=True)
    print(f"{len(STORE.sessions)} sesiones vivas, {len(STORE.events)} eventos", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
