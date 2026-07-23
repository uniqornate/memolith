#!/usr/bin/env python3
"""
Memolith sidecar: a long-lived local HTTP server that wraps mempalace's
Python search/data API so the Rust/Tauri app never pays the ChromaDB+ONNX
cold-load cost more than once per app launch.

Mirrors the ThreadingHTTPServer-on-localhost pattern already used by
mempalace/daemon.py. Release builds run as an application-managed executable;
development runs use the project-local runtime.
"""

import json
import errno
import socket
import sys
import threading
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import mempalace_compat

PORT = 27412

# Populated from Chroma's SQLite metadata without opening the heavy vector index.
_warm_lock = threading.Lock()
_state = {
    "warm": False,
    "drawer_count": None,
    "wing_rooms": None,
    "mempalace_version": mempalace_compat.installed_version(),
    "compatible": False,
    "error": None,
}
_search_cache_lock = threading.Lock()
_search_cache = OrderedDict()
_SEARCH_CACHE_SIZE = 24
_finalized_sync_tasks = set()


class SidecarHTTPServer(ThreadingHTTPServer):
    # Request threads must not keep a replaced/restarted sidecar process alive.
    daemon_threads = True
    # SO_REUSEADDR on Windows lets multiple processes bind the same localhost
    # port. That turned transient health failures into several live sidecars.
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_EXCLUSIVEADDRUSE,
                1,
            )
        super().server_bind()


def _try_warm_up():
    """Best-effort warm-up: cache lightweight index counts for the UI."""
    try:
        current_version = mempalace_compat.ensure_compatible()
        target_palace = mempalace_compat.palace_path()
        counts = mempalace_compat.wing_room_counts(target_palace)
        if counts is not None:
            total, wing_rooms = counts
            with _warm_lock:
                _state["warm"] = True
                _state["drawer_count"] = total
                _state["wing_rooms"] = wing_rooms
                _state["mempalace_version"] = current_version
                _state["compatible"] = True
                _state["error"] = None
    except Exception as e:
        with _warm_lock:
            _state["error"] = str(e)
        print(f"[warm-up] failed (will retry on first request): {e}", file=sys.stderr)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def _send_json(self, payload: dict, status: int = 200):
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(body)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            # The UI can cancel/replace an in-flight request. The completed
            # result remains valid even if that client no longer needs it.
            pass

    def log_message(self, fmt, *args):
        print(f"[sidecar] {self.address_string()} {fmt % args}", file=sys.stderr)

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)

        if parsed.path == "/health":
            with _warm_lock:
                self._send_json(
                    {
                        "status": "ok" if _state["compatible"] else "incompatible",
                        "warm": _state["warm"],
                        "drawer_count": _state["drawer_count"],
                        "mempalace_version": _state["mempalace_version"],
                        "required_mempalace_version": mempalace_compat.REQUIRED_VERSION,
                        "compatible": _state["compatible"],
                        "error": _state["error"],
                    }
                )
            return

        if parsed.path == "/wing-tree":
            self._handle_wing_tree()
            return

        if parsed.path == "/search":
            self._handle_search(qs)
            return

        if parsed.path == "/room-graph":
            self._handle_room_graph(qs)
            return

        if parsed.path == "/drawer-neighbors":
            self._handle_drawer_neighbors(qs)
            return

        if parsed.path == "/usage-stats":
            self._handle_usage_stats(qs)
            return

        if parsed.path == "/conversation":
            self._handle_conversation(qs)
            return

        if parsed.path == "/conversation-preview":
            self._handle_conversation_preview(qs)
            return

        if parsed.path == "/sources":
            self._handle_sources()
            return

        if parsed.path == "/sync/status":
            self._handle_sync_status(qs)
            return

        if parsed.path == "/recent-chats":
            self._handle_recent_chats(qs)
            return

        if parsed.path == "/maintenance/plan":
            self._handle_maintenance_plan()
            return

        self._send_json({"error": f"unknown route: {parsed.path}"}, status=404)

    def _handle_wing_tree(self):
        try:
            with _warm_lock:
                total = _state["drawer_count"]
                wing_rooms = _state["wing_rooms"]
            if total is not None and wing_rooms is not None:
                self._send_json({"total": total, "wings": wing_rooms})
                return

            target_palace = mempalace_compat.palace_path()
            counts = mempalace_compat.wing_room_counts(target_palace)
            if counts is None:
                self._send_json({"error": "wing-tree unavailable (sqlite read failed)"}, status=503)
                return
            total, wing_rooms = counts
            with _warm_lock:
                _state["warm"] = True
                _state["drawer_count"] = total
                _state["wing_rooms"] = wing_rooms
            self._send_json({"total": total, "wings": wing_rooms})
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_search(self, qs: dict):
        query = qs.get("q", [""])[0].strip()
        if not query:
            self._send_json({"error": "missing required query param 'q'"}, status=400)
            return
        try:
            from retrieval import search_memories_adaptive

            n_results = max(1, min(50, int(qs.get("n", ["20"])[0])))
            cache_key = (
                query.casefold(),
                qs.get("wing", [None])[0],
                qs.get("room", [None])[0],
                qs.get("source_file", [None])[0],
                n_results,
            )
            with _search_cache_lock:
                cached = _search_cache.get(cache_key)
                if cached is not None:
                    _search_cache.move_to_end(cache_key)
                    self._send_json(cached)
                    return

            started_at = time.perf_counter()
            palace_path = mempalace_compat.palace_path()
            result = search_memories_adaptive(
                query=query,
                palace_path=palace_path,
                wing=qs.get("wing", [None])[0],
                room=qs.get("room", [None])[0],
                source_file=qs.get("source_file", [None])[0],
                n_results=n_results,
            )
            # Drop any mempalace-internal fields (leading underscore) before
            # they reach the frontend -- keeps the wire contract stable even
            # if mempalace adds internal bookkeeping fields in a future version.
            clean_results = [
                {k: v for k, v in r.items() if not k.startswith("_")}
                for r in result.get("results", [])
            ]
            import source_metadata

            for search_result in clean_results:
                search_result.update(
                    source_metadata.get_source_metadata(search_result.get("source_path", ""))
                )
            payload = {
                "query": query,
                "results": clean_results,
                "retrieval_mode": result.get("retrieval_mode", "semantic"),
            }
            with _search_cache_lock:
                _search_cache[cache_key] = payload
                _search_cache.move_to_end(cache_key)
                while len(_search_cache) > _SEARCH_CACHE_SIZE:
                    _search_cache.popitem(last=False)
            elapsed = time.perf_counter() - started_at
            print(f"[search] {query!r} -> {len(clean_results)} results in {elapsed:.2f}s", file=sys.stderr)
            self._send_json(payload)
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_room_graph(self, qs: dict):
        try:
            import graph_builder

            palace_path = mempalace_compat.palace_path()
            with _warm_lock:
                wing_rooms = _state["wing_rooms"]
            if wing_rooms is None:
                counts = mempalace_compat.wing_room_counts(palace_path)
                if counts is None:
                    self._send_json({"error": "wing-tree unavailable (sqlite read failed)"}, status=503)
                    return
                _total, wing_rooms = counts
                with _warm_lock:
                    _state["warm"] = True
                    _state["drawer_count"] = _total
                    _state["wing_rooms"] = wing_rooms

            wing = qs.get("wing", [None])[0]
            if not wing:
                # Root level: nodes = wings, edges = wing-centroid similarity.
                graph = graph_builder.get_wing_graph(palace_path, wing_rooms)
            else:
                room_counts = wing_rooms.get(wing)
                if room_counts is None:
                    self._send_json({"error": f"unknown wing: {wing}"}, status=404)
                    return
                # Room level within one wing: nodes = rooms, edges = room-centroid similarity.
                graph = graph_builder.get_room_graph(palace_path, wing, room_counts)

            self._send_json(graph)
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_drawer_neighbors(self, qs: dict):
        wing = qs.get("wing", [None])[0]
        room = qs.get("room", [None])[0]
        if not wing or not room:
            self._send_json({"error": "missing required query params 'wing' and 'room'"}, status=400)
            return
        try:
            import graph_builder

            palace_path = mempalace_compat.palace_path()
            graph = graph_builder.get_drawer_graph(palace_path, wing, room)
            self._send_json(graph)
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_rebuild_graph_cache(self, body: dict):
        try:
            import graph_builder

            scope = body.get("scope", "all")
            removed = graph_builder.invalidate_cache(scope)
            self._send_json({"status": "invalidated", "scope": scope, "removed": removed})
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_usage_stats(self, qs: dict):
        try:
            import stats_builder

            force = qs.get("force", ["0"])[0] == "1"
            stats = stats_builder.get_usage_stats(force=force)
            self._send_json(stats)
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_rebuild_stats_cache(self):
        try:
            import cache_utils

            removed = cache_utils.invalidate_cache("stats")
            self._send_json({"status": "invalidated", "scope": "stats", "removed": removed})
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_conversation(self, qs: dict):
        source_path = qs.get("source_path", [None])[0]
        if not source_path:
            self._send_json({"error": "missing required query param 'source_path'"}, status=400)
            return
        try:
            import conversation_reader

            result = conversation_reader.get_conversation(source_path)
            self._send_json(result)
        except FileNotFoundError:
            self._send_json({"error": f"source file not found: {source_path}"}, status=404)
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_conversation_preview(self, qs: dict):
        source_path = qs.get("source_path", [None])[0]
        if not source_path:
            self._send_json({"error": "missing required query param 'source_path'"}, status=400)
            return
        try:
            import conversation_reader

            result = conversation_reader.get_conversation_preview(source_path)
            self._send_json(result)
        except FileNotFoundError:
            self._send_json({"error": f"source file not found: {source_path}"}, status=404)
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_sources(self):
        try:
            import sync_manager

            self._send_json({"sources": sync_manager.list_sources()})
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_sync_status(self, qs: dict):
        task_id = qs.get("task_id", [None])[0]
        if not task_id:
            self._send_json({"error": "missing required query param 'task_id'"}, status=400)
            return
        try:
            import sync_manager

            task = sync_manager.get_sync_status(task_id)
            if task["status"] in {"complete", "error"} and task_id not in _finalized_sync_tasks:
                _finalized_sync_tasks.add(task_id)
                _refresh_after_sync()
            self._send_json(task)
        except KeyError:
            self._send_json({"error": f"unknown sync task: {task_id}"}, status=404)
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_recent_chats(self, qs: dict):
        try:
            import sync_manager

            limit = max(1, min(20, int(qs.get("limit", ["10"])[0])))
            self._send_json({"chats": sync_manager.get_recent_chats(limit)})
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def _handle_maintenance_plan(self):
        try:
            import maintenance

            self._send_json(maintenance.plan())
        except Exception as e:
            self._send_json({"error": str(e)}, status=500)

    def do_POST(self):
        parsed = urlparse(self.path)

        if parsed.path == "/shutdown":
            self._send_json({"status": "shutting down"})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        if parsed.path == "/rebuild-graph-cache":
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b"{}"
            try:
                body = json.loads(raw) if raw else {}
            except Exception:
                body = {}
            self._handle_rebuild_graph_cache(body)
            return

        if parsed.path == "/rebuild-stats-cache":
            self._handle_rebuild_stats_cache()
            return

        if parsed.path == "/sources/add":
            body = self._read_json_body()
            path = body.get("path") if isinstance(body, dict) else None
            if not path:
                self._send_json({"error": "missing source path"}, status=400)
                return
            try:
                import sync_manager

                self._send_json(sync_manager.add_source(path))
            except sync_manager.SourceRecognitionError as e:
                self._send_json(
                    {
                        "error": str(e),
                        "diagnostic_prompt": e.prompt,
                        "samples": e.samples,
                    },
                    status=422,
                )
            except Exception as e:
                self._send_json({"error": str(e)}, status=500)
            return

        if parsed.path == "/sync/start":
            body = self._read_json_body()
            try:
                import sync_manager

                source_ids = body.get("source_ids") if isinstance(body, dict) else None
                self._send_json(sync_manager.start_sync(source_ids))
            except Exception as e:
                self._send_json({"error": str(e)}, status=500)
            return

        if parsed.path == "/maintenance/apply":
            body = self._read_json_body()
            try:
                import maintenance

                actions = body.get("actions", []) if isinstance(body, dict) else []
                confirmed = body.get("confirmed") is True if isinstance(body, dict) else False
                result = maintenance.apply(actions, confirmed=confirmed)
                _refresh_after_sync()
                self._send_json(result)
            except ValueError as e:
                self._send_json({"error": str(e)}, status=400)
            except Exception as e:
                self._send_json({"error": str(e)}, status=500)
            return

        self._send_json({"error": f"unknown route: {parsed.path}"}, status=404)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            value = json.loads(raw) if raw else {}
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}


def _refresh_after_sync():
    with _search_cache_lock:
        _search_cache.clear()
    try:
        counts = mempalace_compat.wing_room_counts(mempalace_compat.palace_path())
        if counts is not None:
            total, wing_rooms = counts
            with _warm_lock:
                _state["warm"] = True
                _state["drawer_count"] = total
                _state["wing_rooms"] = wing_rooms
    except Exception:
        pass


def main():
    # Claim the port before warming the index so a second process fails fast
    # without consuming memory or racing the healthy owner.
    try:
        server = SidecarHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as error:
        # A healthy process already owns the fixed local endpoint. In a
        # windowed PyInstaller build an uncaught error would otherwise create
        # a modal "Unhandled exception" dialog and keep the duplicate alive.
        if error.errno in {errno.EADDRINUSE, 10048} or getattr(
            error, "winerror", None
        ) == 10048:
            return
        raise
    threading.Thread(target=_try_warm_up, daemon=True).start()
    print(f"[sidecar] listening on http://127.0.0.1:{PORT}", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
