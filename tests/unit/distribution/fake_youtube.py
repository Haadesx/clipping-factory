"""A local stand-in for the two Google addresses. Like the real thing, a video exists only when every byte arrived.

``plan`` is a list of faults, used up one per PUT that carries bytes (or per named request).
"""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


class FakeYouTube:
    def __init__(self):
        self.videos, self.sessions, self.log, self.puts, self.opens, self.asks, self.tokens = [], {}, [], [], [], [], ["good"]
        self.refreshes, self.token_ok, self.force_privacy, self.location = 0, True, None, None
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def reply(self, code, body=None, **headers):
                data = json.dumps(body).encode() if body is not None else b""
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k.replace("_", "-"), v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def error(self, code, reason, **headers):
                self.reply(code, {"error": {"code": code, "errors": [{"reason": reason}], "message": "SENSITIVE echo"}}, **headers)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                url = urlsplit(self.path)
                if url.path == "/token":
                    fake.refreshes += 1
                    fake.log.append(("token", parse_qs(body.decode())))
                    if not fake.token_ok:
                        return self.error(400, "invalid_grant")
                    return self.reply(200, {"access_token": fake.tokens[min(fake.refreshes, len(fake.tokens)) - 1]})
                meta = json.loads(body)
                fake.log.append(("open", meta, parse_qs(url.query), dict(self.headers)))
                if self.headers["Authorization"] == "Bearer stale":
                    return self.error(401, "authTokenExpired")
                if fake.opens:
                    fault = fake.opens.pop(0)
                    return self.error(*fault)
                sid = f"s{len(fake.sessions) + 1}"
                fake.sessions[sid] = {"meta": meta, "size": int(self.headers["X-Upload-Content-Length"]), "data": b"", "video": None}
                here = f"http://127.0.0.1:{self.server.server_port}"
                self.reply(200, Location=fake.location or f"{here}/session?upload_id={sid}")

            def do_PUT(self):
                sid = parse_qs(urlsplit(self.path).query)["upload_id"][0]
                length = int(self.headers.get("Content-Length", 0))
                m = re.fullmatch(r"bytes (\*|(\d+)-(\d+))/(\d+)", self.headers.get("Content-Range", ""))
                asking = bool(m and m[1] == "*")
                fake.log.append(("ask" if asking else "put", sid, self.headers.get("Content-Range"), length))
                fault = (fake.asks if asking else fake.puts).pop(0) if (fake.asks if asking else fake.puts) else None
                s = fake.sessions.get(sid)
                if fault == "gone" or s is None:
                    self.rfile.read(length)
                    fake.sessions.pop(sid, None)
                    return self.error(404, "notFound")
                if isinstance(fault, tuple):
                    self.rfile.read(length)
                    return self.error(*fault)
                if not asking:
                    start = int(m[2]) if m else 0
                    assert start == len(s["data"]) or s["video"], f"bytes out of order: {start} after {len(s['data'])}"
                    want = length if fault in (None, "lost_answer", "gone_after") else length // 2
                    s["data"] += self.rfile.read(want)
                    if len(s["data"]) == s["size"] and not s["video"]:
                        s["video"] = {"id": f"vid{len(fake.videos) + 1:08d}", "status": {
                            "uploadStatus": "uploaded", "privacyStatus": fake.force_privacy or s["meta"]["status"].get("privacyStatus", "public")}}
                        fake.videos.append(s)
                    if fault == "gone_after":
                        fake.sessions.pop(sid)
                    if fault:                            # hang up without an answer
                        self.close_connection = True
                        self.connection.close()
                        return
                if s["video"]:
                    return self.reply(201, s["video"])
                got = len(s["data"])
                self.reply(308, **({"Range": f"bytes=0-{got - 1}"} if got else {}))

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, client_address):
                pass

        self.server = Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def kinds(self):
        return [x[0] for x in self.log if x[0] != "token"]
