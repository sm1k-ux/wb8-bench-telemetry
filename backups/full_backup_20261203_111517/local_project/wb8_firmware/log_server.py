import os, glob
from http.server import HTTPServer, BaseHTTPRequestHandler

LOG_DIR = "/root/bench_logs"
os.makedirs(LOG_DIR, exist_ok=True)

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        files = sorted(glob.glob(os.path.join(LOG_DIR, "*.csv")), key=os.path.getmtime, reverse=True)
        if self.path.startswith("/last"):
            if not files:
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"No CSV logs found yet")
                return
            latest = files.pop(0)
            fname = os.path.basename(latest)
            with open(latest, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f"attachment; filename=\"{fname}\"")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            html = "<h2>Arhiv logov stenda</h2><p><a href=\"/last\"><b>[ Skachat posledniy log ]</b></a></p><ul>"
            for fp in files:
                fn = os.path.basename(fp)
                html += f"<li><a href=\"/file/{fn}\">{fn}</a></li>"
            html += "</ul>"
            if self.path.startswith("/file/"):
                req_fn = os.path.basename(self.path)
                target = os.path.join(LOG_DIR, req_fn)
                if os.path.isfile(target):
                    with open(target, "rb") as f:
                        data = f.read()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/csv; charset=utf-8")
                    self.send_header("Content-Disposition", f"attachment; filename=\"{req_fn}\"")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
            self.wfile.write(html.encode("utf-8"))

    def log_message(self, format, *args):
        pass

HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
