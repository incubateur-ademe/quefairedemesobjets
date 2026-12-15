"""HTTP entry point of the private manage container (Serverless Containers
run HTTP servers). See infrastructure/modules/webapp_container/manage.tf.

GET /     answers REGISTRY_IMAGE, the image it runs: the CI waits for the one
          it has just applied.
POST /run runs bin/post_deploy and answers once it is over: 200 if it
          succeeded, 500 otherwise, with its stdout only. Errors can quote a
          row: stderr stays in the container logs (Cockpit).
One run at a time: a second POST during a run gets 409.
"""

import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

POST_DEPLOY = "/app/bin/post_deploy"
running = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def _answer(self, status: int, body: str) -> None:
        payload = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        self._answer(200, os.environ.get("REGISTRY_IMAGE", "unknown"))

    def do_POST(self) -> None:
        if self.path != "/run":
            self._answer(404, "POST /run\n")
            return
        if not running.acquire(blocking=False):
            self._answer(409, "bin/post_deploy is already running.\n")
            return
        try:
            result = subprocess.run(
                ["bash", POST_DEPLOY], stdout=subprocess.PIPE, text=True
            )
        finally:
            running.release()
        if result.returncode == 0:
            self._answer(200, result.stdout)
        else:
            self._answer(
                500, result.stdout + "Failed: see the container logs (Cockpit).\n"
            )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    ThreadingHTTPServer(("", port), Handler).serve_forever()
