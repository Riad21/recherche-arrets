"""Petit serveur de test : sert un dossier et envoie stops.json lentement (pour voir la progression)."""
import http.server, os, sys, time
ROOT = sys.argv[1]
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=ROOT, **k)
    def log_message(self, *a): pass
    def copyfile(self, src, dst):
        if self.path.split("?")[0].endswith("stops.json"):
            while True:
                b = src.read(96 * 1024)
                if not b: break
                dst.write(b); dst.flush(); time.sleep(0.06)
        else:
            super().copyfile(src, dst)
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2]) if len(sys.argv) > 2 else 8768), H).serve_forever()
