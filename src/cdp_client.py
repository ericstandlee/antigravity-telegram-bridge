"""
Chrome DevTools Protocol (CDP) WebSocket Engine v3.1 (Multi-Instance)
======================================================================
Manages multi-instance target discovery, concurrent WebSocket connections across
all active Antigravity IDE windows & ports, telemetry stream extraction,
Risk Engine evaluation, and bidirectional remote control.
"""

import os
import sys
import json
import asyncio
import logging
import subprocess
from typing import Dict, Any, Optional, List, Callable, Awaitable, Set

import aiohttp
import websockets
from websockets.exceptions import ConnectionClosed

from src.security import SecretRedactor
from src.risk_engine import RiskEngine
from src.telemetry import TelemetryStreamer

logger = logging.getLogger("AntigravityBridge.CDPClient")


class TargetConnection:
    def __init__(
        self,
        ws_url: str,
        title: str,
        port: int,
        target_url: str,
        project_name: str = "",
        active_view: str = "",
        workspace_path: str = "",
    ):
        self.ws_url = ws_url
        self.port = port
        self.target_url = target_url
        self.raw_title = title
        self.ws: Optional[websockets.WebSocketClientProtocol] = None
        self.connected = False
        self.task: Optional[asyncio.Task] = None
        self.notified_dom_ids: Set[str] = set()
        self.active_prompt_fingerprint: Optional[str] = None

        p_name, a_view, clean_title = parse_and_clean_title(title, port, target_url)
        self.project_name = project_name or p_name
        self.active_view = active_view or a_view
        self.title = clean_title
        self.workspace_path = workspace_path

    def update_metadata(
        self,
        raw_title: str = "",
        project_name: str = "",
        active_view: str = "",
        clean_title: str = "",
        workspace_path: str = "",
    ):
        if raw_title and (not self.raw_title or "vscode-file:" in self.raw_title or raw_title != self.raw_title):
            self.raw_title = raw_title
            p_name, a_view, c_title = parse_and_clean_title(raw_title, self.port, self.target_url)
            self.project_name = project_name or p_name
            self.active_view = active_view or a_view
            self.title = clean_title or c_title

        if workspace_path and not self.workspace_path:
            self.workspace_path = workspace_path


def parse_and_clean_title(raw_title: str, port: int = 0, target_url: str = "") -> tuple[str, str, str]:
    """
    Parses a raw CDP target / window title into:
      - project_name: Clean workspace or project name (e.g. 'Suno_Copyright_Export')
      - active_view: Currently focused file or sub-view (e.g. 'Implementation Plan', 'Review')
      - display_title: User-facing title string (e.g. 'Suno_Copyright_Export (Implementation Plan)')
    """
    raw = (raw_title or "").strip()

    # If title is empty, default string, or raw electron URL
    if not raw or raw.startswith("vscode-file:") or raw.startswith("http:") or raw.startswith("https:") or raw.startswith("file:"):
        return f"Antigravity Workspace (Port {port})" if port else "Antigravity Workspace", "", f"Antigravity Workspace (Port {port})" if port else "Antigravity Workspace"

    # Pattern 1: '<Project> - Antigravity IDE - <View>' or '<Project> - Antigravity IDE'
    if " - Antigravity IDE" in raw:
        parts = [p.strip() for p in raw.split(" - Antigravity IDE") if p.strip()]
        if len(parts) == 1:
            left = parts[0]
            if " - " in left:
                sub_parts = [s.strip() for s in left.split(" - ") if s.strip()]
                project_name = sub_parts[0]
                active_view = " - ".join(sub_parts[1:])
                return project_name, active_view, f"{project_name} ({active_view})"
            else:
                return left, "", left
        elif len(parts) >= 2:
            project_name = parts[0]
            active_view = parts[1].lstrip(" -").strip()
            display_title = f"{project_name} ({active_view})" if active_view else project_name
            return project_name, active_view, display_title

    # Pattern 2: '<Project> - Visual Studio Code' or '<Project> - <View> - Visual Studio Code'
    if " - Visual Studio Code" in raw:
        cleaned = raw.replace(" - Visual Studio Code", "").strip()
        parts = [p.strip() for p in cleaned.split(" - ") if p.strip()]
        if len(parts) >= 2:
            return parts[0], parts[1], f"{parts[0]} ({parts[1]})"
        elif len(parts) == 1:
            return parts[0], "", parts[0]

    # Pattern 3: '<File/View> - <Project>'
    if " - " in raw:
        parts = [p.strip() for p in raw.split(" - ") if p.strip()]
        if len(parts) >= 2:
            return parts[0], parts[1], f"{parts[0]} ({parts[1]})"

    return raw, "", raw


def is_meaningful_agent_thought(text: str) -> bool:
    """Strict allowlist for genuine AI Agent thoughts from console.
    Rejects 100% of generic browser, Electron, Node, and VS Code logs."""
    if not text or len(text.strip()) < 3:
        return False

    t_clean = text.strip()
    t_lower = t_clean.lower()

    # Reject any stack trace, multi-line, or formatting tags
    if "\n" in t_clean or "\r" in t_clean or "%c" in t_clean:
        return False

    # Positive allowlist of explicit agent markers
    agent_prefixes = (
        "[agent]", "[thought]", "[plan]", "[action]", "[gemini]",
        "[antigravity]", "[step]", "🧠", "💡", "🎯", "⚡",
        "agent thought:", "agent action:", "agent plan:"
    )

    if any(t_lower.startswith(prefix) for prefix in agent_prefixes):
        # Even with prefix, ensure it's not an internal error
        if not any(err in t_lower for err in ["connecterror", "typeerror", "referenceerror", "syntaxerror", " at "]):
            return True

    return False


class AntigravityCDPClient:
    """Async client managing concurrent multi-instance CDP WebSocket connections."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 9333,
        redactor: Optional[SecretRedactor] = None,
        risk_engine: Optional[RiskEngine] = None,
        telemetry_streamer: Optional[TelemetryStreamer] = None,
    ):
        self.host = host
        self.port = port
        self.redactor = redactor or SecretRedactor()
        self.risk_engine = risk_engine or RiskEngine()
        self.telemetry_streamer = telemetry_streamer
        self.connections: Dict[str, TargetConnection] = {}
        self.cmd_counter = 1
        self._pending_requests: Dict[int, asyncio.Future] = {}
        self.event_callbacks: List[Callable[[Dict[str, Any], Dict[str, Any]], Awaitable[None]]] = []
        self._running = False

    @property
    def connected(self) -> bool:
        """Returns True if at least one IDE instance connection is active."""
        return any(conn.connected for conn in self.connections.values())

    @property
    def active_target_title(self) -> str:
        """Returns active target titles summary."""
        active_titles = [f"{conn.project_name or conn.title} (Port {conn.port})" for conn in self.connections.values() if conn.connected]
        return ", ".join(active_titles) if active_titles else ""

    def get_all_projects_info(self) -> List[Dict[str, Any]]:
        """Return list of all discovered/connected Antigravity IDE target projects."""
        projects = []
        for conn in self.connections.values():
            projects.append({
                "title": conn.title,
                "project_name": conn.project_name or conn.title,
                "active_view": conn.active_view,
                "workspace_path": conn.workspace_path,
                "port": conn.port,
                "connected": conn.connected,
                "target_url": conn.target_url,
                "ws_url": conn.ws_url,
            })
        return projects

    def register_approval_handler(self, callback: Callable[[Dict[str, Any], Dict[str, Any]], Awaitable[None]]):
        """Register async handler triggered when an approval prompt is detected."""
        self.event_callbacks.append(callback)

    def _load_registry_data(self) -> Dict[str, Any]:
        """Load CDP registry data from disk."""
        registry_path = os.path.expanduser(r"~\.gemini\config\skills\cdp-port-management\cdp_registry.json")
        if os.path.exists(registry_path):
            try:
                with open(registry_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _load_registry_ports(self) -> List[int]:
        """Load all registered project ports directly from CDP registry."""
        data = self._load_registry_data()
        ports = []
        for info in data.get("projects", {}).values():
            p = info.get("port")
            if p and isinstance(p, int):
                ports.append(p)
        return ports

    def resolve_workspace_path(self, project_name: str, port: int) -> str:
        """Resolve workspace folder filesystem path from CDP registry, port registry, or directory matching."""
        data = self._load_registry_data()
        projects = data.get("projects", {})

        # 1. Match by project folder name
        p_clean = (project_name or "").lower().replace("_", "").replace("-", "").replace(" ", "")
        if p_clean:
            for path_key, info in projects.items():
                folder = info.get("folder_name", "")
                f_clean = folder.lower().replace("_", "").replace("-", "").replace(" ", "")
                if f_clean and (f_clean == p_clean or f_clean in p_clean or p_clean in f_clean):
                    return info.get("workspace_path", "")

        # 2. Match by port in CDP registry
        for path_key, info in projects.items():
            if info.get("port") == port:
                return info.get("workspace_path", "")

        # 3. Check central port_registry.json
        port_reg_path = os.path.expanduser(r"~\.gemini\config\skills\port-registry\port_registry.json")
        if os.path.exists(port_reg_path):
            try:
                with open(port_reg_path, "r", encoding="utf-8") as f:
                    pdata = json.load(f)
                for s in pdata.get("servers", []):
                    if s.get("port") == port or (p_clean and p_clean in s.get("name", "").lower().replace(" ", "")):
                        ppath = s.get("projectPath", "")
                        if ppath and os.path.isdir(ppath):
                            return ppath
            except Exception:
                pass

        # 4. Check known scratch workspace directories
        scratch_base = os.path.expanduser(r"~\.gemini\antigravity-ide\scratch")
        if os.path.exists(scratch_base):
            try:
                for entry in os.listdir(scratch_base):
                    full_p = os.path.join(scratch_base, entry)
                    if os.path.isdir(full_p):
                        e_clean = entry.lower().replace("_", "").replace("-", "").replace(" ", "")
                        if p_clean and (e_clean == p_clean or e_clean in p_clean or p_clean in e_clean):
                            return full_p
            except Exception:
                pass

        return ""

    def is_antigravity_target(self, t: Dict[str, Any], port: int) -> bool:
        """Filter out non-Antigravity targets like random Chrome browser tabs, workers, and extensions."""
        t_type = t.get("type", "")
        if t_type not in ("page", "app"):
            return False

        t_url = t.get("url", "").lower()
        t_title = t.get("title", "")

        # Explicit Antigravity / Electron workbench URL markers
        if "vscode-file:" in t_url or "vscode-webview:" in t_url or "workbench.html" in t_url:
            return True

        # Explicit Antigravity title markers
        if "antigravity" in t_title.lower():
            return True

        # Reject standard web pages, extensions, and worker blobs
        if any(t_url.startswith(prefix) for prefix in ("http://", "https://", "chrome://", "chrome-extension://", "blob:")):
            return False

        # If port is in CDP registry or standard Antigravity port range (9333-9499)
        registry_ports = self._load_registry_ports()
        if port in registry_ports or (9333 <= port <= 9499):
            return True

        return False

    async def _check_port_for_targets(self, session: aiohttp.ClientSession, port: int) -> List[Dict[str, Any]]:
        json_url = f"http://{self.host}:{port}/json"
        found = []
        try:
            async with session.get(json_url, timeout=1.0) as resp:
                if resp.status == 200:
                    targets = await resp.json()
                    for t in targets:
                        ws_url = t.get("webSocketDebuggerUrl")
                        if ws_url and self.is_antigravity_target(t, port):
                            raw_title = t.get("title", "")
                            t_url = t.get("url", "")
                            project_name, active_view, clean_title = parse_and_clean_title(raw_title, port, t_url)
                            workspace_path = self.resolve_workspace_path(project_name, port)
                            found.append({
                                "ws_url": ws_url,
                                "raw_title": raw_title,
                                "title": clean_title,
                                "project_name": project_name,
                                "active_view": active_view,
                                "workspace_path": workspace_path,
                                "port": port,
                                "target_url": t_url,
                            })
        except Exception:
            pass
        return found

    def _probe_open_ports_sync(self, ports: List[int]) -> List[int]:
        """Synchronously probe candidate ports with fast socket timeouts."""
        import socket
        open_ports = []
        for p in ports:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(0.015)
                    if s.connect_ex((self.host, p)) == 0:
                        open_ports.append(p)
            except Exception:
                pass
        return open_ports

    async def _find_listening_ports(self) -> List[int]:
        """Scan candidate Antigravity CDP ports using lightweight socket probing."""
        candidate_scan = [9222, 9333, self.port]
        for p in self._load_registry_ports():
            if p not in candidate_scan:
                candidate_scan.append(p)
        for p in range(9333, 9500):
            if p not in candidate_scan:
                candidate_scan.append(p)

        try:
            return await asyncio.to_thread(self._probe_open_ports_sync, candidate_scan)
        except Exception:
            return [self.port, 9333]

    async def discover_all_targets(self) -> List[Dict[str, Any]]:
        """Fetch active CDP debugging target endpoints concurrently across all listening ports and instances."""
        candidate_ports = [self.port]
        if 9333 not in candidate_ports:
            candidate_ports.append(9333)

        for p in self._load_registry_ports():
            if p not in candidate_ports:
                candidate_ports.append(p)

        listening_ports = await self._find_listening_ports()
        for p in listening_ports:
            if p not in candidate_ports:
                candidate_ports.append(p)

        discovered = []
        async with aiohttp.ClientSession() as session:
            tasks = [self._check_port_for_targets(session, p) for p in candidate_ports]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for res in results:
                if isinstance(res, list):
                    discovered.extend(res)

        return discovered

    async def listen_loop(self):
        """Maintain connections to ALL active Antigravity IDE instances simultaneously."""
        self._running = True
        logger.info(f"Starting Multi-Instance CDP Discovery Engine for host {self.host}...")

        while self._running:
            try:
                discovered_targets = await self.discover_all_targets()
                discovered_urls: Set[str] = set()

                for t in discovered_targets:
                    ws_url = t["ws_url"]
                    discovered_urls.add(ws_url)

                    # Spawn worker task for new targets
                    if ws_url not in self.connections or not self.connections[ws_url].connected:
                        conn = TargetConnection(
                            ws_url=ws_url,
                            title=t["title"],
                            port=t["port"],
                            target_url=t["target_url"],
                            project_name=t.get("project_name", ""),
                            active_view=t.get("active_view", ""),
                            workspace_path=t.get("workspace_path", ""),
                        )
                        self.connections[ws_url] = conn
                        conn.task = asyncio.create_task(self._target_listener_worker(conn))
                        logger.info(f"Connected worker to Antigravity IDE Target: '{conn.title}' (Port {conn.port})")
                    else:
                        # Update title and metadata if changed or improved
                        conn = self.connections[ws_url]
                        conn.update_metadata(
                            raw_title=t.get("raw_title", ""),
                            project_name=t.get("project_name", ""),
                            active_view=t.get("active_view", ""),
                            clean_title=t.get("title", ""),
                            workspace_path=t.get("workspace_path", ""),
                        )

                # Clean up inactive connections
                for url in list(self.connections.keys()):
                    if url not in discovered_urls and not self.connections[url].connected:
                        del self.connections[url]

            except Exception as e:
                logger.error(f"Error in multi-instance CDP discovery loop: {e}")

            await asyncio.sleep(5)

    async def _target_listener_worker(self, conn: TargetConnection):
        """Dedicated listener loop for a single IDE instance target WebSocket."""
        try:
            async with websockets.connect(conn.ws_url, max_size=None, ping_interval=20, ping_timeout=10) as ws:
                conn.ws = ws
                conn.connected = True
                logger.info(f"✅ Active WebSocket connected: '{conn.title}' on Port {conn.port}")

                # Enable debugging domains for this instance
                await self._send_command_ws(ws, "Runtime.enable")
                await self._send_command_ws(ws, "Page.enable")
                await self._send_command_ws(ws, "Target.setAutoAttach", {
                    "autoAttach": True,
                    "waitForDebuggerOnStart": False,
                    "flatten": True
                })

                # Initial title evaluation
                await self._send_command_ws(ws, "Runtime.evaluate", {
                    "expression": "document.title || ''",
                    "returnByValue": True
                })

                # Spawn background DOM Prompt Poller
                dom_task = asyncio.create_task(self._dom_prompt_poller(conn))

                try:
                    async for raw_msg in ws:
                        await self._process_raw_message(raw_msg, conn)
                finally:
                    dom_task.cancel()

        except ConnectionClosed:
            logger.warning(f"Target WebSocket closed for '{conn.title}' (Port {conn.port})")
        except Exception as e:
            logger.error(f"Target listener error for '{conn.title}': {e}")
        finally:
            conn.connected = False
            conn.ws = None

    async def _dom_prompt_poller(self, conn: TargetConnection):
        """Periodically evaluate DOM & Shadow DOM state to detect visual approval buttons, File Review prompts & multi-choice options."""
        js_code = """
        (() => {
            function getAllElements(root = document) {
                let elements = Array.from(root.querySelectorAll('*'));
                elements.forEach(el => {
                    if (el.shadowRoot) {
                        elements = elements.concat(getAllElements(el.shadowRoot));
                    }
                    if (el.tagName === 'IFRAME' || el.tagName === 'WEBVIEW') {
                        try {
                            if (el.contentDocument) {
                                elements = elements.concat(getAllElements(el.contentDocument));
                            }
                        } catch (e) {}
                    }
                });
                return elements;
            }
            
            const findText = (el) => (el.innerText || el.textContent || '').trim();
            const all = getAllElements();
            // 1. Check for Standard Interactive Submit Dialogs with Choice Labels
            const submitButtons = all.filter(b => {
                if (b.dataset && b.dataset.teleClicked === 'true') return false;
                if (b.getAttribute && b.getAttribute('data-tele-clicked') === 'true') return false;
                if (b.disabled || b.getAttribute('aria-disabled') === 'true') return false;
                const testId = b.getAttribute ? b.getAttribute('data-testid') : '';
                if (testId === 'interaction-continue-button' || testId === 'proceed-button') return true;
                const txt = findText(b);
                const tag = b.tagName;
                const isBtn = tag === 'BUTTON' || b.getAttribute('role') === 'button' || (b.className || '').toString().includes('cursor-pointer');
                if (/^(reject|deny|skip|cancel|no|decline)/i.test(txt)) return false;
                return isBtn && (/^(submit|proceed|allow|approve|confirm|yes|accept|continue|ok)/i.test(txt) && !txt.includes('feedback'));
            });
            const submitBtn = submitButtons.length ? submitButtons[submitButtons.length - 1] : null;
            
            const skipButtons = all.filter(b => {
                const testId = b.getAttribute ? b.getAttribute('data-testid') : '';
                if (testId === 'interaction-skip-button') return true;
                const txt = findText(b);
                const tag = b.tagName;
                const isBtn = tag === 'BUTTON' || b.getAttribute('role') === 'button' || (b.className || '').toString().includes('cursor-pointer');
                if (/^(allow|proceed|approve|submit|confirm|yes|accept)/i.test(txt)) return false;
                return isBtn && /^(skip|deny|reject|cancel|decline|no)$/i.test(txt);
            });
            const skipBtn = skipButtons.length ? skipButtons[skipButtons.length - 1] : null;

            // 2. Check for File Review Acceptance Spans/Buttons (Accept all / Reject all or Review Changes)
            const acceptAllEls = all.filter(el => {
                const txt = findText(el).toLowerCase();
                return (txt === 'accept all' || txt === 'accept all files' || txt === 'review changes' || txt === 'apply changes') && el.children.length === 0;
            });
            const acceptAllEl = acceptAllEls.length ? acceptAllEls[acceptAllEls.length - 1] : null;
            
            const rejectAllEls = all.filter(el => {
                const txt = findText(el).toLowerCase();
                return (txt === 'reject all' || txt === 'reject all files' || txt === 'discard all') && el.children.length === 0;
            });
            const rejectAllEl = rejectAllEls.length ? rejectAllEls[rejectAllEls.length - 1] : null;

            let allowEl = null;
            let denyEl = null;
            let isFileReview = false;
            let isArtifactProposal = false;
            let options = [];
            let contextText = "";

            if (submitBtn) {
                allowEl = submitBtn;
                denyEl = skipBtn;

                const btnTestId = submitBtn.getAttribute ? (submitBtn.getAttribute('data-testid') || '') : '';
                const btnTxt = findText(submitBtn).toLowerCase();
                if (btnTestId === 'proceed-button' || btnTxt === 'proceed' || btnTxt.includes('proceed with plan')) {
                    isArtifactProposal = true;
                }
                
                // Find prompt card / dialog container by stepping up until finding container with choices or modal root
                let container = allowEl.parentElement;
                while (container && container.parentElement && container.parentElement.tagName !== 'BODY') {
                    const cInfo = (container.className || '') + ' ' + (container.getAttribute('data-testid') || '');
                    if (/artifact|proposal|plan/i.test(cInfo)) {
                        isArtifactProposal = true;
                    }
                    const foundChoices = container.querySelectorAll('label, [role="radio"], [role="checkbox"], [role="option"], input[type="radio"], input[type="checkbox"], [class*="choice"], [class*="option"]');
                    if (foundChoices.length >= 2) break;
                    container = container.parentElement;
                }
                
                const searchRoot = container || document;
                const candidateNodes = Array.from(searchRoot.querySelectorAll(
                    'label, [role="radio"], [role="checkbox"], [role="option"], [role="listitem"], input[type="radio"], input[type="checkbox"], [class*="choice"], [class*="option"], [class*="radio"], [class*="checkbox"], .cursor-pointer'
                ));

                const seenTexts = new Set();
                const choiceNodes = [];

                for (const el of candidateNodes) {
                    const tag = el.tagName;
                    if (tag === 'BUTTON' || tag === 'INPUT') continue;
                    if (el.getAttribute('data-testid')?.includes('button') || el.getAttribute('role') === 'button') continue;
                    
                    const txt = findText(el);
                    if (!txt || txt.length < 1 || txt.length > 400) continue;
                    
                    const txtLower = txt.toLowerCase();
                    if (/^(submit|skip|cancel|proceed|allow|deny|close)$/i.test(txtLower)) continue;
                    
                    // Reject parent containers that enclose multiple sub-labels/radios to avoid duplicates
                    const innerLabels = el.querySelectorAll('label, [role="radio"], [role="checkbox"], [role="option"]');
                    if (innerLabels.length > 0) continue;

                    let cleanTxt = txt.replace(/^(Option\\s*)?[0-9]+[\\.\\:\\)\\-]\\s*/i, '').replace(/^[\\•\\*\\-\\–]\\s*/, '').trim();
                    if (!cleanTxt) cleanTxt = txt;

                    if (!seenTexts.has(cleanTxt)) {
                        seenTexts.add(cleanTxt);
                        choiceNodes.push({ el: el, text: cleanTxt });
                    }
                }

                choiceNodes.forEach((item, idx) => {
                    const el = item.el;
                    const cleanTxt = item.text;
                    if (!el.dataset.teleId) {
                        el.dataset.teleId = 'opt_' + (options.length + 1) + '_' + Math.random().toString(36).substr(2, 6);
                    }
                    options.push({
                        index: options.length + 1,
                        text: cleanTxt,
                        teleId: el.dataset.teleId,
                        isAcceptAll: /accept all|always allow|all files|in this conversation/i.test(cleanTxt)
                    });
                });
                
                let rawCtx = container ? findText(container) : findText(document.body);
                if (/learning_proposal|learning proposal|implementation_plan|implementation plan|comments on artifact/i.test(rawCtx)) {
                    isArtifactProposal = true;
                }
                let cleanCtx = rawCtx
                    .replace(/Allow this time|Allow in this conversation|Allow always in workspace|Allow always|Always allow|Reject all files|Reject all|Reject|Deny|Skip|Submit|Proceed/gi, '')
                    .replace(/\\s+/g, ' ')
                    .trim();
                contextText = cleanCtx.slice(0, 500) || "Action Approval Required";
            } else if (acceptAllEl) {
                isFileReview = true;
                allowEl = acceptAllEl;
                denyEl = rejectAllEl;
                if (!allowEl.dataset.teleId) allowEl.dataset.teleId = 'allow_' + Math.random().toString(36).substr(2, 6);
                if (denyEl && !denyEl.dataset.teleId) denyEl.dataset.teleId = 'deny_' + Math.random().toString(36).substr(2, 6);
                options = [
                    { index: 1, text: "Accept All Files", teleId: allowEl.dataset.teleId, isAcceptAll: true }
                ];
                contextText = "Review and apply file modifications in workspace.";
            }

            if (allowEl) {
                if (!allowEl.dataset.teleId) allowEl.dataset.teleId = 'allow_' + Math.random().toString(36).substr(2, 6);
                if (denyEl && !denyEl.dataset.teleId) denyEl.dataset.teleId = 'deny_' + Math.random().toString(36).substr(2, 6);
                
                return {
                    found: true,
                    isFileReview: isFileReview,
                    isArtifactProposal: isArtifactProposal,
                    allowId: allowEl.dataset.teleId,
                    denyId: denyEl ? denyEl.dataset.teleId : null,
                    options: options,
                    contextText: contextText,
                    title: isArtifactProposal ? "Plan / Learning Proposal Review (Proceed)" : (isFileReview ? "Workspace File Modifications Pending Review" : "Interactive Action Authorization"),
                    url: window.location.href,
                    timestamp: new Date().toISOString()
                };
            }
            return { found: false };
        })()
        """
        while conn.connected and conn.ws:
            try:
                await self._send_command_ws(conn.ws, "Runtime.evaluate", {
                    "expression": js_code,
                    "returnByValue": True
                })
                await asyncio.sleep(1.2)
            except Exception:
                await asyncio.sleep(3)

    async def click_remote_element(self, element_id: str, target_ws_url: Optional[str] = None) -> bool:
        """Click a specific DOM button element by teleId or smart text match on target or all connected projects."""
        js_code = f"""
        (() => {{
            function getAllElements(root = document) {{
                let elements = Array.from(root.querySelectorAll('*'));
                elements.forEach(el => {{
                    if (el.shadowRoot) {{
                        elements = elements.concat(getAllElements(el.shadowRoot));
                    }}
                    if (el.tagName === 'IFRAME' || el.tagName === 'WEBVIEW') {{
                        try {{
                            if (el.contentDocument) {{
                                elements = elements.concat(getAllElements(el.contentDocument));
                            }}
                        }} catch (e) {{}}
                    }}
                }});
                return elements;
            }}
            
            function triggerFullClick(el) {{
                if (!el) return false;
                try {{
                    el.dataset.teleClicked = 'true';
                    el.setAttribute('data-tele-clicked', 'true');
                    const card = el.closest('[data-testid*="artifact"], [class*="artifact"], [class*="plan"], [class*="proposal"]');
                    if (card) {{
                        card.dataset.teleProcessed = 'true';
                        card.setAttribute('data-tele-processed', 'true');
                    }}
                }} catch (e) {{}}

                const rect = el.getBoundingClientRect();
                const x = rect.left + (rect.width ? rect.width / 2 : 10);
                const y = rect.top + (rect.height ? rect.height / 2 : 10);
                const opts = {{ bubbles: true, cancelable: true, view: window, clientX: x, clientY: y, pointerId: 1, isPrimary: true }};
                
                try {{ el.focus(); }} catch (e) {{}}
                try {{ el.dispatchEvent(new PointerEvent('pointerdown', opts)); }} catch (e) {{}}
                try {{ el.dispatchEvent(new MouseEvent('mousedown', opts)); }} catch (e) {{}}
                try {{ el.dispatchEvent(new PointerEvent('pointerup', opts)); }} catch (e) {{}}
                try {{ el.dispatchEvent(new MouseEvent('mouseup', opts)); }} catch (e) {{}}
                try {{ el.dispatchEvent(new MouseEvent('click', opts)); }} catch (e) {{}}
                try {{ el.click(); }} catch (e) {{}}
                return true;
            }}
            
            const all = getAllElements();
            const findText = (el) => (el.innerText || el.textContent || '').trim();
            
            // 1. Match by exact teleId
            let el = all.find(e => (e.getAttribute && e.getAttribute('data-tele-id') === "{element_id}") || (e.dataset && e.dataset.teleId === "{element_id}"));
            
            // 2. Fallback: match LAST active allow/accept element
            if (!el && "{element_id}".startsWith('allow')) {{
                const acceptAllEls = all.filter(e => {{
                    const txt = findText(e).toLowerCase();
                    if (/^(reject|deny|skip|cancel|no)/i.test(txt)) return false;
                    return (txt === 'accept all' || txt === 'accept all files' || txt === 'review changes' || txt === 'review' || txt.includes('always') || txt.includes('conversation') || /^(allow|approve|proceed|yes)/i.test(txt));
                }});
                if (acceptAllEls.length) {{
                    const sorted = acceptAllEls.sort((a, b) => findText(a).length - findText(b).length);
                    el = sorted[0].closest('button, [role="button"], label, div') || sorted[0];
                }}
                if (!el) {{
                    const submitButtons = all.filter(e => {{
                        const testId = e.getAttribute ? e.getAttribute('data-testid') : '';
                        return testId === 'interaction-continue-button' || testId === 'proceed-button';
                    }});
                    if (submitButtons.length) el = submitButtons[submitButtons.length - 1];
                }}
            }}
            
            // 3. Fallback: match LAST active deny/skip element
            if (!el && "{element_id}".startsWith('deny')) {{
                const rejectAllEls = all.filter(e => {{
                    const txt = findText(e).toLowerCase();
                    return (txt === 'reject all' || txt === 'reject all files' || txt === 'skip') && e.children.length === 0;
                }});
                if (rejectAllEls.length) {{
                    el = rejectAllEls[rejectAllEls.length - 1].closest('button, span, div') || rejectAllEls[rejectAllEls.length - 1];
                }}
            }}
            
            if (el) {{
                triggerFullClick(el);
                if (findText(el).toLowerCase().includes('review')) {{
                    setTimeout(() => {{
                        const freshAll = getAllElements();
                        const freshAccept = freshAll.find(e => findText(e).toLowerCase() === 'accept all' && e.children.length === 0);
                        if (freshAccept) triggerFullClick(freshAccept);
                    }}, 150);
                }}
                return true;
            }}
            return false;
        }})()
        """
        if target_ws_url and target_ws_url in self.connections:
            conn = self.connections[target_ws_url]
            if conn.ws and conn.connected:
                await self._send_command_ws(conn.ws, "Runtime.evaluate", {"expression": js_code})
                logger.info(f"Targeted remote element click '{element_id}' dispatched to instance '{conn.title}'")
                return True

        await self.send_command_all("Runtime.evaluate", {"expression": js_code})
        return True

    async def click_remote_option(self, option_id: str, submit_id: Optional[str] = None, target_ws_url: Optional[str] = None) -> bool:
        """Click a specific multi-choice option (e.g. Always Allow / Option), then click Submit with state settlement."""
        js_code = f"""
        (() => {{
            function getAllElements(root = document) {{
                let elements = Array.from(root.querySelectorAll('*'));
                elements.forEach(el => {{
                    if (el.shadowRoot) {{
                        elements = elements.concat(getAllElements(el.shadowRoot));
                    }}
                    if (el.tagName === 'IFRAME' || el.tagName === 'WEBVIEW') {{
                        try {{
                            if (el.contentDocument) {{
                                elements = elements.concat(getAllElements(el.contentDocument));
                            }}
                        }} catch (e) {{}}
                    }}
                }});
                return elements;
            }}
            
            function triggerFullClick(el) {{
                if (!el) return false;
                try {{
                    el.dataset.teleClicked = 'true';
                    el.setAttribute('data-tele-clicked', 'true');
                    const card = el.closest('[data-testid*="artifact"], [class*="artifact"], [class*="plan"], [class*="proposal"]');
                    if (card) {{
                        card.dataset.teleProcessed = 'true';
                        card.setAttribute('data-tele-processed', 'true');
                    }}
                }} catch (e) {{}}

                const rect = el.getBoundingClientRect();
                const x = rect.left + (rect.width ? rect.width / 2 : 10);
                const y = rect.top + (rect.height ? rect.height / 2 : 10);
                const opts = {{ bubbles: true, cancelable: true, view: window, clientX: x, clientY: y, pointerId: 1, isPrimary: true }};
                
                try {{ el.focus(); }} catch (e) {{}}
                try {{ el.dispatchEvent(new PointerEvent('pointerdown', opts)); }} catch (e) {{}}
                try {{ el.dispatchEvent(new MouseEvent('mousedown', opts)); }} catch (e) {{}}
                try {{ el.dispatchEvent(new PointerEvent('pointerup', opts)); }} catch (e) {{}}
                try {{ el.dispatchEvent(new MouseEvent('mouseup', opts)); }} catch (e) {{}}
                try {{ el.dispatchEvent(new MouseEvent('click', opts)); }} catch (e) {{}}
                try {{ el.click(); }} catch (e) {{}}
                
                const input = el.querySelector('input') || (el.tagName === 'LABEL' ? el.querySelector('input') : null) || (el.closest('label') ? el.closest('label').querySelector('input') : null);
                if (input) {{
                    try {{ input.checked = true; }} catch (e) {{}}
                    try {{ input.dispatchEvent(new Event('change', {{ bubbles: true }})); }} catch (e) {{}}
                    try {{ input.dispatchEvent(new Event('input', {{ bubbles: true }})); }} catch (e) {{}}
                }}
                return true;
            }}
            
            const all = getAllElements();
            const findText = (el) => (el.innerText || el.textContent || '').trim();
            
            // 1. Locate option element by teleId or matching conversation/always text
            let optEl = null;
            if ("{option_id}" && "{option_id}" !== "opt_always") {{
                optEl = all.find(e => (e.getAttribute && e.getAttribute('data-tele-id') === "{option_id}") || (e.dataset && e.dataset.teleId === "{option_id}"));
            }}
            
            // If option_id is opt_always or optEl not found, find the ALWAYS / CONVERSATION option
            if (!optEl) {{
                const candidateNodes = all.filter(e => {{
                    const txt = findText(e).toLowerCase();
                    // Never match rejection keywords!
                    if (/^(reject|deny|skip|cancel|no)/i.test(txt)) return false;
                    return txt.includes('conversation') || txt.includes('always') || txt.includes('workspace') || txt === 'accept all' || txt === 'accept all files';
                }});
                if (candidateNodes.length) {{
                    const sorted = candidateNodes.sort((a, b) => findText(a).length - findText(b).length);
                    const best = sorted[0];
                    optEl = best.closest('label, [role="radio"], [role="option"], [role="listitem"], .monaco-list-row, button') || best;
                }}
            }}
            
            // If still no optEl, find any ALLOW option (first positive option)
            if (!optEl) {{
                const allowNodes = all.filter(e => {{
                    const txt = findText(e).toLowerCase();
                    if (/^(reject|deny|skip|cancel|no)/i.test(txt)) return false;
                    return /^(allow|approve|proceed|yes|accept)/i.test(txt);
                }});
                if (allowNodes.length) {{
                    const sorted = allowNodes.sort((a, b) => findText(a).length - findText(b).length);
                    const best = sorted[0];
                    optEl = best.closest('label, [role="radio"], [role="option"], [role="listitem"], .monaco-list-row, button') || best;
                }}
            }}
            
            if (optEl) {{
                try {{ optEl.focus(); }} catch (e) {{}}
                const radioInput = optEl.querySelector('input[type="radio"], input[type="checkbox"]') || 
                                   (optEl.tagName === 'INPUT' ? optEl : null) ||
                                   (optEl.closest('label') ? optEl.closest('label').querySelector('input') : null);
                if (radioInput) {{
                    try {{ radioInput.checked = true; }} catch (e) {{}}
                    try {{ radioInput.dispatchEvent(new Event('change', {{ bubbles: true }})); }} catch (e) {{}}
                    try {{ radioInput.dispatchEvent(new Event('input', {{ bubbles: true }})); }} catch (e) {{}}
                }}
                triggerFullClick(optEl);
                const labelParent = optEl.closest('label, [role="radio"], [role="listitem"]');
                if (labelParent && labelParent !== optEl) {{
                    triggerFullClick(labelParent);
                }}
            }}
            
            // 2. Locate active submit button (must NOT be a choice option or reject button!)
            let submitEl = null;
            if ("{submit_id}") {{
                const candidate = all.find(e => (e.getAttribute && e.getAttribute('data-tele-id') === "{submit_id}") || (e.dataset && e.dataset.teleId === "{submit_id}"));
                if (candidate && candidate !== optEl) {{
                    const txt = findText(candidate).toLowerCase();
                    if (!/^(reject|deny|skip|cancel|no)/i.test(txt) && !txt.includes('conversation') && !txt.includes('always')) {{
                        submitEl = candidate;
                    }}
                }}
            }}
            
            if (!submitEl) {{
                const submitButtons = all.filter(e => {{
                    if (e === optEl) return false;
                    const testId = e.getAttribute ? e.getAttribute('data-testid') : '';
                    if (testId === 'interaction-continue-button' || testId === 'proceed-button') return true;
                    const txt = findText(e).toLowerCase();
                    const tag = e.tagName;
                    const isBtn = tag === 'BUTTON' || e.getAttribute('role') === 'button';
                    return isBtn && /^(submit|continue|confirm|ok|proceed)$/i.test(txt);
                }});
                submitEl = submitButtons.length ? submitButtons[submitButtons.length - 1] : null;
            }}
            
            if (submitEl) {{
                setTimeout(() => {{
                    triggerFullClick(submitEl);
                }}, 60);
                return true;
            }} else if (optEl) {{
                setTimeout(() => {{
                    try {{
                        const enterEvt = new KeyboardEvent('keydown', {{ key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true }});
                        optEl.dispatchEvent(enterEvt);
                    }} catch (e) {{}}
                }}, 60);
                return true;
            }}
            return false;
        }})()
        """
        if target_ws_url and target_ws_url in self.connections:
            conn = self.connections[target_ws_url]
            if conn.ws and conn.connected:
                await self._send_command_ws(conn.ws, "Runtime.evaluate", {"expression": js_code})
                logger.info(f"Targeted remote option click '{option_id}' dispatched to instance '{conn.title}'")
                return True

        await self.send_command_all("Runtime.evaluate", {"expression": js_code})
        return True

    async def _send_command_ws(self, ws: websockets.WebSocketClientProtocol, method: str, params: Optional[Dict[str, Any]] = None) -> int:
        msg_id = self.cmd_counter
        self.cmd_counter += 1
        payload = {"id": msg_id, "method": method}
        if params:
            payload["params"] = params
        await ws.send(json.dumps(payload))
        return msg_id

    async def _send_command_ws_with_response(self, ws: websockets.WebSocketClientProtocol, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 6.0) -> Optional[Dict[str, Any]]:
        """Send a CDP command and asynchronously await its result payload."""
        msg_id = self.cmd_counter
        self.cmd_counter += 1
        payload = {"id": msg_id, "method": method}
        if params:
            payload["params"] = params

        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._pending_requests[msg_id] = fut

        try:
            await ws.send(json.dumps(payload))
            return await asyncio.wait_for(fut, timeout=timeout)
        except Exception as e:
            logger.warning(f"CDP command '{method}' timed out or failed: {e}")
            return None
        finally:
            self._pending_requests.pop(msg_id, None)

    async def capture_screenshot(self, target_filter: Optional[str] = None) -> Optional[tuple[bytes, str]]:
        """Capture high-resolution PNG viewport screenshot from matching Antigravity IDE instance."""
        import base64
        filter_str = (target_filter or "").strip().lower()

        for conn in list(self.connections.values()):
            if conn.ws and conn.connected:
                if filter_str and filter_str != "all":
                    p_name = (conn.project_name or "").lower()
                    t_name = (conn.title or "").lower()
                    port_str = str(conn.port)
                    if filter_str not in p_name and filter_str not in t_name and filter_str != port_str:
                        continue

                try:
                    resp = await self._send_command_ws_with_response(
                        conn.ws, "Page.captureScreenshot", {"format": "png", "quality": 90}, timeout=5.0
                    )
                    if resp and "result" in resp:
                        b64_data = resp["result"].get("data")
                        if b64_data:
                            png_bytes = base64.b64decode(b64_data)
                            title = conn.project_name or conn.title or f"Workspace (Port {conn.port})"
                            logger.info(f"Captured screenshot for '{title}' ({len(png_bytes)} bytes)")
                            return png_bytes, title
                except Exception as e:
                    logger.error(f"Error capturing screenshot for '{conn.title}': {e}")
        return None

    async def send_command_all(self, method: str, params: Optional[Dict[str, Any]] = None, target_filter: Optional[str] = None) -> int:
        """Send command to matching or all connected IDE instances, returning count of dispatched instances."""
        dispatched_count = 0
        filter_str = (target_filter or "").strip().lower()

        for conn in list(self.connections.values()):
            if conn.ws and conn.connected:
                # If target filter specified, verify match against project_name, title, or port
                if filter_str and filter_str != "all":
                    p_name = (conn.project_name or "").lower()
                    t_name = (conn.title or "").lower()
                    port_str = str(conn.port)
                    if filter_str not in p_name and filter_str not in t_name and filter_str != port_str:
                        continue

                try:
                    await self._send_command_ws(conn.ws, method, params)
                    dispatched_count += 1
                except Exception as e:
                    logger.error(f"Failed to send command to '{conn.title}': {e}")
        return dispatched_count

    async def send_approval_response(self, cdp_id: int, approved: bool, feedback: Optional[str] = None, target_ws_url: Optional[str] = None) -> bool:
        """Send authorization decision back to the specific or all connected CDP sockets."""
        payload = {
            "id": cdp_id or 100,
            "result": {
                "approved": approved,
                "action": "allow" if approved else "deny",
                "user_feedback": feedback,
            }
        }
        json_payload = json.dumps(payload)
        dispatched = False

        if target_ws_url and target_ws_url in self.connections:
            conn = self.connections[target_ws_url]
            if conn.ws and conn.connected:
                try:
                    await conn.ws.send(json_payload)
                    dispatched = True
                    logger.info(f"Dispatched approval response to specific instance '{conn.title}' [Port {conn.port}]")
                except Exception as e:
                    logger.error(f"Error sending approval payload to '{conn.title}': {e}")
                return dispatched

        for conn in list(self.connections.values()):
            if conn.ws and conn.connected:
                try:
                    await conn.ws.send(json_payload)
                    dispatched = True
                    logger.info(f"Dispatched approval response to instance '{conn.title}' [Port {conn.port}]")
                except Exception as e:
                    logger.error(f"Error sending approval payload to '{conn.title}': {e}")

        if self.telemetry_streamer:
            action_txt = "Approved ✅" if approved else "Denied 🚫"
            self.telemetry_streamer.set_agent_state("🟢 Active" if approved else "⏸ Blocked")
            self.telemetry_streamer.add_thought_line(f"Decision: {action_txt} (CDP #{cdp_id})")
            asyncio.create_task(self.telemetry_streamer.update_live_message())

        return dispatched

    async def send_steering_prompt(self, prompt: str, target_filter: Optional[str] = None) -> bool:
        """Inject steering instructions into matching or all connected Antigravity IDE instances."""
        clean_prompt = self.redactor.sanitize(prompt)
        js_code = f"window.antigravityAgent && window.antigravityAgent.injectInstruction({json.dumps(clean_prompt)});"
        count = await self.send_command_all("Runtime.evaluate", {"expression": js_code}, target_filter=target_filter)
        logger.info(f"Dispatched steering prompt across {count} instance(s) [Filter: {target_filter or 'ALL'}]: {clean_prompt}")

        if self.telemetry_streamer:
            self.telemetry_streamer.set_agent_state("🎯 Steering Injected")
            self.telemetry_streamer.add_thought_line(f"🎯 Steering: {clean_prompt[:50]}")
            asyncio.create_task(self.telemetry_streamer.update_live_message())

        return count > 0

    async def execute_shell_command(
        self,
        command: str,
        target_filter: Optional[str] = None,
        timeout: float = 25.0
    ) -> tuple[bool, str, str, str, int]:
        """
        Executes a shell command in the resolved working directory of the target project.
        Returns: (success: bool, output: str, project_name: str, workspace_path: str, port: int)
        """
        clean_cmd = (command or "").strip()
        if not clean_cmd:
            return False, "Empty command string provided.", "N/A", "", 0

        projects = self.get_all_projects_info()
        p_name = ""
        port = self.port
        cwd = ""
        filter_str = (target_filter or "").strip().lower()

        # 1. Match by Index if numeric (1..N)
        if filter_str and filter_str.isdigit():
            idx = int(filter_str)
            if 1 <= idx <= len(projects):
                p_info = projects[idx - 1]
                p_name = p_info.get("project_name") or p_info.get("title") or f"Workspace (Port {p_info.get('port')})"
                port = p_info.get("port", self.port)
                cwd = p_info.get("workspace_path") or self.resolve_workspace_path(p_name, port)

        # 2. Match by Name or Port across projects
        if not cwd and filter_str and filter_str != "all":
            for p_info in projects:
                pn = (p_info.get("project_name") or "").lower()
                pt = (p_info.get("title") or "").lower()
                ps = str(p_info.get("port", ""))
                if filter_str in pn or filter_str in pt or filter_str == ps:
                    p_name = p_info.get("project_name") or p_info.get("title") or f"Workspace (Port {p_info.get('port')})"
                    port = p_info.get("port", self.port)
                    cwd = p_info.get("workspace_path") or self.resolve_workspace_path(p_name, port)
                    break

        # 3. Default to first connected or primary instance
        if not cwd and projects:
            p_info = next((p for p in projects if p.get("connected")), projects[0])
            p_name = p_info.get("project_name") or p_info.get("title") or f"Workspace (Port {p_info.get('port')})"
            port = p_info.get("port", self.port)
            cwd = p_info.get("workspace_path") or self.resolve_workspace_path(p_name, port)

        if not p_name:
            p_name = "Default Project"
        if not cwd or not os.path.isdir(cwd):
            cwd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

        # Also dispatch to in-window JS if listening
        try:
            await self.send_remote_command(clean_cmd, target_filter=target_filter)
        except Exception:
            pass

        # Execute host OS shell subprocess
        env = os.environ.copy()
        env["PAGER"] = "cat"
        env["PYTHONUNBUFFERED"] = "1"

        try:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0
            
            proc = await asyncio.create_subprocess_shell(
                clean_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=cwd,
                env=env,
                creationflags=creationflags
            )

            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            raw_output = stdout.decode("utf-8", errors="replace").strip() if stdout else ""
            success = (proc.returncode == 0)

            sanitized_output = self.redactor.sanitize(raw_output)
            
            if self.telemetry_streamer:
                self.telemetry_streamer.add_thought_line(f"Exec: {clean_cmd[:40]} [{p_name}] -> rc={proc.returncode}")
                asyncio.create_task(self.telemetry_streamer.update_live_message())

            return success, sanitized_output, p_name, cwd, port
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except Exception:
                pass
            return False, f"⚠️ Command timed out after {timeout} seconds.", p_name, cwd, port
        except Exception as e:
            logger.error(f"Error executing remote command '{clean_cmd}': {e}")
            return False, f"Execution error: {e}", p_name, cwd, port

    async def send_remote_command(self, command: str, target_filter: Optional[str] = None) -> bool:
        """Execute remote command across matching or all connected Antigravity IDE instances."""
        clean_cmd = self.redactor.sanitize(command)
        js_code = f"window.antigravityAgent && window.antigravityAgent.executeCommand({json.dumps(clean_cmd)});"
        count = await self.send_command_all("Runtime.evaluate", {"expression": js_code}, target_filter=target_filter)
        logger.info(f"Dispatched remote execution command across {count} instance(s) [Filter: {target_filter or 'ALL'}]: {clean_cmd}")
        return count > 0

    async def send_agent_control(self, action: str) -> bool:
        """Interrupt/Pause/Resume/Cancel execution across all connected IDE instances."""
        js_code = f"window.antigravityAgent && window.antigravityAgent.setExecutionState({json.dumps(action)});"
        count = await self.send_command_all("Runtime.evaluate", {"expression": js_code})
        logger.info(f"Broadcast agent control action '{action}' across {count} instances")

        if self.telemetry_streamer:
            state_emoji = "🟢 Active" if action == "resume" else ("⏸ Paused" if action == "pause" else "🚫 Cancelled")
            self.telemetry_streamer.set_agent_state(state_emoji)
            self.telemetry_streamer.add_thought_line(f"Agent Control: {action.upper()}")
            asyncio.create_task(self.telemetry_streamer.update_live_message())

        return count > 0

    async def _process_raw_message(self, raw_msg: str, conn: TargetConnection):
        """Process incoming CDP message from a specific target instance."""
        try:
            msg = json.loads(raw_msg)
        except Exception:
            return

        # Fulfill pending synchronous response futures
        msg_id = msg.get("id")
        if msg_id is not None and msg_id in self._pending_requests:
            fut = self._pending_requests.get(msg_id)
            if fut and not fut.done():
                fut.set_result(msg)

        method = msg.get("method", "")
        params = msg.get("params", {})

        # Dynamic title and metadata update from CDP events
        if method == "Target.targetInfoChanged":
            target_info = params.get("targetInfo", {})
            new_title = target_info.get("title", "")
            if new_title:
                proj, view, clean = parse_and_clean_title(new_title, conn.port, conn.target_url)
                ws_path = self.resolve_workspace_path(proj, conn.port)
                conn.update_metadata(new_title, proj, view, clean, ws_path)

        # Stream genuine agent thoughts from console logs
        if method == "Runtime.consoleAPICalled":
            args = params.get("args", [])
            for arg in args:
                val = str(arg.get("value", ""))
                if is_meaningful_agent_thought(val):
                    inst_tag = conn.project_name or "IDE"
                    if self.telemetry_streamer:
                        self.telemetry_streamer.add_thought_line(f"[{inst_tag}] {val.strip()}")
                        asyncio.create_task(self.telemetry_streamer.update_live_message())

        result = msg.get("result", {})
        if isinstance(result, dict) and "result" in result:
            eval_res = result.get("result", {})
            if isinstance(eval_res, dict):
                # 1. String evaluation (e.g. document.title)
                if eval_res.get("type") == "string":
                    val = eval_res.get("value", "")
                    if val and not val.startswith("vscode-file:"):
                        proj, view, clean = parse_and_clean_title(val, conn.port, conn.target_url)
                        ws_path = self.resolve_workspace_path(proj, conn.port)
                        conn.update_metadata(val, proj, view, clean, ws_path)

                # 2. Object evaluation (DOM visual prompt poller result)
                elif eval_res.get("type") == "object":
                    val = eval_res.get("value")
                    if isinstance(val, dict):
                        if val.get("found"):
                            allow_id = val.get("allowId")
                            is_artifact_proposal = val.get("isArtifactProposal", False)
                            prompt_fp = f"{val.get('title')}|{val.get('isFileReview')}|{is_artifact_proposal}|{len(val.get('options', []))}|{val.get('contextText', '')[:100]}"
                            if allow_id not in conn.notified_dom_ids and prompt_fp != conn.active_prompt_fingerprint:
                                conn.active_prompt_fingerprint = prompt_fp
                                if allow_id:
                                    conn.notified_dom_ids.add(allow_id)
                                dom_msg = {
                                    "id": msg.get("id"),
                                    "method": "Antigravity.DOMApprovalPrompt",
                                    "params": {
                                        "allow_id": allow_id,
                                        "deny_id": val.get("denyId"),
                                        "options": val.get("options", []),
                                        "is_file_review": val.get("isFileReview", False),
                                        "is_artifact_proposal": is_artifact_proposal,
                                        "context_text": val.get("contextText", ""),
                                        "title": val.get("title", ""),
                                    }
                                }
                                details = self.parse_event_details(dom_msg, conn)
                                details["allow_id"] = allow_id
                                details["deny_id"] = val.get("denyId")
                                details["options"] = val.get("options", [])
                                details["is_file_review"] = val.get("isFileReview", False)
                                details["is_artifact_proposal"] = is_artifact_proposal

                                if self.telemetry_streamer:
                                    inst_tag = conn.project_name or "IDE"
                                    self.telemetry_streamer.set_activity("UI Action Approval")
                                    self.telemetry_streamer.set_agent_state("🚨 Approval Required")
                                    self.telemetry_streamer.add_thought_line(f"[{inst_tag}] 🛡️ UI Prompt: {val.get('contextText', '')[:50]}")
                                    asyncio.create_task(self.telemetry_streamer.update_live_message())

                                for cb in self.event_callbacks:
                                    try:
                                        await cb(dom_msg, details)
                                    except Exception as e:
                                        logger.error(f"Error executing DOM approval callback: {e}")
                        else:
                            conn.active_prompt_fingerprint = None

        if self.is_approval_prompt_event(msg):
            details = self.parse_event_details(msg, conn)

            # Update live telemetry card with structured agent operations
            if self.telemetry_streamer:
                inst_tag = conn.project_name or "IDE"
                if "command" in details["event_type"].lower():
                    raw_cmd = details.get("raw_cmd", "")
                    self.telemetry_streamer.set_activity(f"Running: {raw_cmd[:35]}")
                    self.telemetry_streamer.add_thought_line(f"[{inst_tag}] 💻 Executing: {raw_cmd[:60]}")
                elif "file" in details["event_type"].lower():
                    raw_cmd = details.get("raw_cmd", "")
                    self.telemetry_streamer.set_activity("Editing file")
                    self.telemetry_streamer.add_thought_line(f"[{inst_tag}] 📝 File: {raw_cmd[:60]}")
                else:
                    self.telemetry_streamer.set_activity(details["event_type"][:35])
                    self.telemetry_streamer.add_thought_line(f"[{inst_tag}] ⚙️ {details['event_type']}")

                self.telemetry_streamer.set_agent_state("🚨 Approval Required")
                asyncio.create_task(self.telemetry_streamer.update_live_message())

            for cb in self.event_callbacks:
                try:
                    await cb(msg, details)
                except Exception as e:
                    logger.error(f"Error executing approval handler callback: {e}")

    def is_approval_prompt_event(self, msg: Dict[str, Any]) -> bool:
        """Evaluate whether message payload corresponds to an agent approval prompt."""
        method = msg.get("method", "")
        params = msg.get("params", {})

        if any(k in method.lower() for k in ["approval", "prompt", "permission", "authorization", "run_command", "write_file", "replace_file", "domapproval"]):
            return True

        if params.get("allow_id"):
            return True

        if method == "Runtime.consoleAPICalled":
            args = params.get("args", [])
            for arg in args:
                val = str(arg.get("value", ""))
                if "APPROVAL_REQUIRED" in val or "PENDING_APPROVAL" in val:
                    return True

        result = msg.get("result", {})
        if isinstance(result, dict) and (result.get("requiresApproval") or result.get("pendingApproval")):
            return True

        return False

    def parse_event_details(self, msg: Dict[str, Any], conn: Optional[TargetConnection] = None) -> Dict[str, Any]:
        """Extract structured context details, tagging origin IDE instance, applying secret redaction & risk scoring."""
        params = msg.get("params", {})
        method = msg.get("method", "")
        
        raw_param_str = json.dumps(params)
        raw_cmd = ""

        instance_name = conn.project_name or conn.title if conn else "Antigravity IDE"
        instance_badge = f"<b>IDE Instance:</b> <code>{instance_name}</code> (Port {conn.port if conn else self.port})\n"

        event_type = "⚙️ Agent Tool Confirmation"
        context_details = f"{instance_badge}Authorization requested for Antigravity AI Agent operation."

        if "command" in method.lower() or "run_command" in raw_param_str.lower() or "shell" in method.lower():
            event_type = "💻 Terminal Command Execution"
            cmd_raw = params.get("command") or params.get("CommandLine") or ""
            if not cmd_raw and params.get("args"):
                cmd_raw = str(params.get("args", [{}])[0].get("value", ""))
            
            raw_cmd = str(cmd_raw)
            cwd_raw = params.get("cwd") or params.get("Cwd", "Workspace Root")
            
            cmd_clean = self.redactor.sanitize(str(cmd_raw))
            cwd_clean = self.redactor.sanitize(str(cwd_raw))

            context_details = f"{instance_badge}<b>Command:</b> <code>{cmd_clean}</code>\n<b>Directory:</b> <code>{cwd_clean}</code>"

        elif "file" in method.lower() or "replace" in raw_param_str.lower() or "write" in raw_param_str.lower():
            event_type = "📝 File Modification Request"
            filepath = params.get("file") or params.get("TargetFile") or params.get("path", "Unknown path")
            action = params.get("action", "Edit file contents")
            raw_cmd = f"modify_file {filepath}"
            
            path_clean = self.redactor.sanitize(str(filepath))
            context_details = f"{instance_badge}<b>File:</b> <code>{path_clean}</code>\n<b>Action:</b> {action}"

        elif "dom" in method.lower() or params.get("allow_id"):
            if params.get("is_artifact_proposal") or "proposal" in str(params.get("title", "")).lower() or "plan" in str(params.get("title", "")).lower():
                event_type = "📋 Learning Proposal / Plan Review"
            elif params.get("is_file_review") or "review" in str(params.get("title", "")).lower() or "file" in str(params.get("context_text", "")).lower():
                event_type = "📝 File Modification Review (Accept All)"
            else:
                event_type = "🛡️ UI Action Approval"
            ctx_text = self.redactor.sanitize(str(params.get("context_text") or params.get("title") or "UI Action Confirmation"))
            context_details = f"{instance_badge}<b>Prompt Context:</b>\n<i>{ctx_text[:600]}</i>"
            raw_cmd = ctx_text

        else:
            event_type = f"⚙️ Tool Call ({method or 'Antigravity Agent'})"
            clean_params = self.redactor.sanitize(json.dumps(params, indent=2))
            context_details = f"{instance_badge}<b>Details:</b> <pre>{clean_params[:500]}</pre>"

        # AI Risk Evaluation
        risk_level, risk_badge, risk_reason = self.risk_engine.evaluate_event({
            "event_type": event_type,
            "raw_cmd": raw_cmd,
            "params": params,
        })

        res = {
            "event_type": event_type,
            "context_details": context_details,
            "raw_cmd": raw_cmd,
            "risk_level": risk_level.value,
            "risk_badge": risk_badge,
            "risk_reason": risk_reason,
            "raw_msg": msg,
            "instance_title": instance_name,
            "instance_port": conn.port if conn else self.port,
            "ws_url": conn.ws_url if conn else None,
            "target_ws_url": conn.ws_url if conn else None,
            "project_name": conn.project_name if conn else None,
        }
        if params.get("allow_id"):
            res["allow_id"] = params.get("allow_id")
        if params.get("deny_id"):
            res["deny_id"] = params.get("deny_id")

        # Multi-Choice Options Extractor (supports questions[], choices[], items[], options[])
        options_raw = params.get("options")
        if not options_raw and isinstance(params.get("questions"), list) and len(params.get("questions")) > 0:
            options_raw = params.get("questions")[0].get("options")
        if not options_raw and params.get("choices"):
            options_raw = params.get("choices")
        if not options_raw and params.get("items"):
            options_raw = params.get("items")

        if options_raw:
            norm_opts = []
            for i, opt in enumerate(options_raw):
                if isinstance(opt, dict):
                    txt = opt.get("text") or opt.get("label") or opt.get("value") or str(opt)
                    t_id = opt.get("teleId") or f"opt_{i+1}"
                    is_all = opt.get("isAcceptAll", bool("always" in txt.lower() or "all" in txt.lower()))
                    norm_opts.append({"index": i + 1, "text": txt, "teleId": t_id, "isAcceptAll": is_all})
                else:
                    txt = str(opt).strip()
                    is_all = bool("always" in txt.lower() or "all" in txt.lower())
                    norm_opts.append({"index": i + 1, "text": txt, "teleId": f"opt_{i+1}", "isAcceptAll": is_all})
            res["options"] = norm_opts

        return res
