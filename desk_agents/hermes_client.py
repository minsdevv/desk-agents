"""Hermes Gateway API client (/v1/runs, SSE streaming, tool progress, approvals).

Zero third-party dependencies (pure Python stdlib http.client — saves ~29 MB RAM vs requests).
Connects directly to the already-running Hermes Gateway HTTP API on localhost.
"""

from __future__ import annotations

import http.client
import json
import threading
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from desk_agents.config import HermesConfig


@dataclass
class HermesEvent:
    kind: str
    run_id: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)

    @property
    def delta(self) -> str:
        return str(self.raw.get("delta") or "")

    @property
    def text(self) -> str:
        return str(self.raw.get("text") or self.raw.get("output") or "")

    @property
    def tool(self) -> str:
        return str(self.raw.get("tool") or "")

    @property
    def preview(self) -> str:
        return str(self.raw.get("preview") or "")

    @property
    def error(self) -> str:
        return str(self.raw.get("error") or "")

    @property
    def command(self) -> str:
        return str(self.raw.get("command") or "")

    @property
    def reason(self) -> str:
        return str(self.raw.get("reason") or self.raw.get("description") or "")

    @property
    def request_id(self) -> str:
        return str(self.raw.get("request_id") or "")

    @property
    def choices(self) -> List[str]:
        raw_c = self.raw.get("choices")
        if isinstance(raw_c, list) and raw_c:
            return [str(c) for c in raw_c]
        return ["once", "session", "deny"]


def parse_sse_lines(lines) -> List[HermesEvent]:
    """Parse SSE text lines into structured HermesEvent objects (pure helper for testing)."""
    events: List[HermesEvent] = []
    data_buf: List[str] = []
    event_name = ""
    for raw_line in lines:
        line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, (bytes, bytearray)) else str(raw_line)
        line = line.rstrip("\r\n")
        if not line:
            if data_buf:
                payload_str = "\n".join(data_buf).strip()
                data_buf.clear()
                ev = _decode_sse_payload(payload_str, event_name)
                if ev is not None:
                    events.append(ev)
                event_name = ""
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_buf.append(line[5:].lstrip())
    if data_buf:
        ev = _decode_sse_payload("\n".join(data_buf).strip(), event_name)
        if ev is not None:
            events.append(ev)
    return events


def _decode_sse_payload(payload_str: str, fallback_event: str = "") -> Optional[HermesEvent]:
    if not payload_str or payload_str == "[DONE]":
        return None
    try:
        obj = json.loads(payload_str)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    kind = str(obj.get("event") or obj.get("type") or fallback_event or "unknown")
    run_id = str(obj.get("run_id") or "")
    return HermesEvent(kind=kind, run_id=run_id, raw=obj)


class HermesClient:
    """Thread-safe pure-stdlib HTTP + SSE client for Hermes Gateway api_server."""

    def __init__(self, cfg: HermesConfig) -> None:
        self.cfg = cfg
        parsed = urllib.parse.urlparse(cfg.base_url)
        self._scheme = parsed.scheme or "http"
        self._host = parsed.hostname or "127.0.0.1"
        self._port = parsed.port or (443 if self._scheme == "https" else 80)
        self._base_path = parsed.path.rstrip("/")

    def _connect(self, timeout: float) -> http.client.HTTPConnection:
        if self._scheme == "https":
            return http.client.HTTPSConnection(self._host, self._port, timeout=timeout)
        return http.client.HTTPConnection(self._host, self._port, timeout=timeout)

    def _headers(self, session_id: Optional[str] = None) -> Dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.cfg.api_key:
            h["Authorization"] = f"Bearer {self.cfg.api_key}"
        if session_id:
            h["X-Hermes-Session-Id"] = session_id
        return h

    def _request_json(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 8.0,
    ) -> Tuple[int, bytes]:
        conn = self._connect(timeout=timeout)
        try:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
            conn.request(method, f"{self._base_path}{path}", body=payload, headers=headers or {})
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, raw
        finally:
            conn.close()

    def health(self, timeout: float = 3.0) -> Tuple[bool, Dict[str, Any]]:
        try:
            status, raw = self._request_json("GET", "/health", timeout=timeout)
            data = json.loads(raw.decode("utf-8", errors="replace")) if raw else {}
            return status == 200, (data if isinstance(data, dict) else {})
        except Exception as exc:
            return False, {"error": str(exc)}

    def create_session(self, title: str = "Desk Agents") -> Optional[str]:
        try:
            status, raw = self._request_json(
                "POST",
                "/api/sessions",
                body={"title": title},
                headers=self._headers(),
                timeout=8.0,
            )
            if status in (200, 201) and raw:
                data = json.loads(raw.decode("utf-8", errors="replace"))
                sess = data.get("session") if isinstance(data, dict) else None
                sid = (
                    (sess.get("id") if isinstance(sess, dict) else None)
                    or (data.get("session_id") if isinstance(data, dict) else None)
                    or (data.get("id") if isinstance(data, dict) else None)
                )
                return str(sid or "") or None
        except Exception:
            return None
        return None

    def start_run(self, prompt: str, session_id: Optional[str] = None) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """Start an asynchronous Hermes agent run.

        Returns ``(run_id, resolved_session_id, error_message)``.
        """
        try:
            body: Dict[str, Any] = {"input": prompt}
            if session_id:
                body["session_id"] = session_id
            status, raw = self._request_json(
                "POST",
                "/v1/runs",
                body=body,
                headers=self._headers(session_id=session_id),
                timeout=15.0,
            )
            text = raw.decode("utf-8", errors="replace")
            if status not in (200, 201, 202):
                try:
                    err = json.loads(text).get("error", {})
                    msg = err.get("message") if isinstance(err, dict) else str(err)
                except Exception:
                    msg = text[:240]
                return None, session_id, f"HTTP {status}: {msg}"
            data = json.loads(text) if text else {}
            run_id = str(data.get("run_id") or data.get("id") or "")
            new_sid = str(data.get("session_id") or session_id or "") or None
            if not run_id:
                return None, new_sid, "Hermes API did not return a run_id"
            return run_id, new_sid, None
        except Exception as exc:
            return None, session_id, str(exc)

    def stream_run_async(
        self,
        run_id: str,
        on_event: Callable[[HermesEvent], None],
        on_done: Optional[Callable[[Optional[str]], None]] = None,
    ) -> threading.Event:
        """Subscribe to GET /v1/runs/{run_id}/events on a daemon thread using stdlib http.client."""
        cancel = threading.Event()

        def _worker() -> None:
            err_msg: Optional[str] = None
            data_buf: List[str] = []
            event_name = ""
            conn = self._connect(timeout=120.0)
            try:
                headers = {"Accept": "text/event-stream"}
                if self.cfg.api_key:
                    headers["Authorization"] = f"Bearer {self.cfg.api_key}"
                conn.request("GET", f"{self._base_path}/v1/runs/{run_id}/events", headers=headers)
                resp = conn.getresponse()
                if resp.status != 200:
                    err_msg = f"SSE HTTP {resp.status}: {resp.read(200).decode('utf-8', errors='replace')}"
                    return
                while not cancel.is_set():
                    raw_line = resp.fp.readline()
                    if not raw_line:
                        break
                    line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                    if not line:
                        if data_buf:
                            ev = _decode_sse_payload("\n".join(data_buf).strip(), event_name)
                            data_buf.clear()
                            event_name = ""
                            if ev is not None:
                                on_event(ev)
                                if ev.kind in ("run.completed", "run.failed", "run.cancelled", "run.interrupted"):
                                    break
                        continue
                    if line.startswith(":"):
                        continue
                    if line.startswith("event:"):
                        event_name = line[6:].strip()
                    elif line.startswith("data:"):
                        data_buf.append(line[5:].lstrip())
            except Exception as exc:
                if not cancel.is_set():
                    err_msg = str(exc)
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
                if on_done is not None:
                    on_done(err_msg)

        threading.Thread(target=_worker, name=f"hermes-sse-{run_id[:8]}", daemon=True).start()
        return cancel

    def resolve_approval(self, run_id: str, choice: str, request_id: Optional[str] = None) -> Tuple[bool, str]:
        payload: Dict[str, Any] = {"choice": choice}
        if request_id:
            payload["request_id"] = request_id
        try:
            status, raw = self._request_json(
                "POST",
                f"/v1/runs/{run_id}/approval",
                body=payload,
                headers=self._headers(),
                timeout=10.0,
            )
            if status == 200:
                return True, "ok"
            return False, f"HTTP {status}: {raw[:200].decode('utf-8', errors='replace')}"
        except Exception as exc:
            return False, str(exc)

    def stop_run(self, run_id: str) -> Tuple[bool, str]:
        try:
            status, raw = self._request_json(
                "POST",
                f"/v1/runs/{run_id}/stop",
                body={},
                headers=self._headers(),
                timeout=8.0,
            )
            return status in (200, 202), raw[:160].decode("utf-8", errors="replace")
        except Exception as exc:
            return False, str(exc)
