"""
Apex Metronome Studio - Offline Desktop Launcher
Runs a zero-dependency local HTTP server and opens the offline Metronome App in your browser.
Automatically syncs completed tempos to GitHub when exiting the script.
"""

import os
import sys
import webbrowser
import http.server
import socketserver
import threading
import json
import subprocess
from urllib.parse import unquote

PORT = 8520
DIRECTORY = os.path.dirname(os.path.abspath(__file__))
MAX_BODY = 64 * 1024
BATCH_KEYS = ('eighths', 'triplets', 'sixteenths')
MAX_BATCH_NUMBER = 3641
PROGRESS_FILES = ('completed_tempos.json', 'completed_batches.json')

class QuietHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=DIRECTORY, **kwargs)

    def log_message(self, format, *args):
        # Suppress standard HTTP request logging
        pass

    def _refused_dot_path(self):
        # Never serve .git, .env or any other dot-entry that lives in the folder.
        path = unquote(self.path.split('?', 1)[0])
        if any(segment.startswith('.') for segment in path.split('/')):
            self.send_error(404, 'not found')
            return True
        return False

    def do_GET(self):
        if not self._refused_dot_path():
            super().do_GET()

    def do_POST(self):
        route, _, query = self.path.partition('?')
        if route != '/api/save-progress':
            self.send_error(501, 'only POST /api/save-progress is supported')
            return
        batches = query == 'file=batches'
        try:
            content_length = int(self.headers.get('Content-Length', 0))
        except ValueError:
            self.send_error(400, 'Content-Length must be an integer')
            return
        if content_length > MAX_BODY:
            self.send_error(413, 'progress body exceeds 64 KB')
            return
        try:
            payload = json.loads(self.rfile.read(content_length))
        except ValueError:
            self.send_error(400, 'body is not valid JSON')
            return
        if batches:
            if (not isinstance(payload, dict) or set(payload) != set(BATCH_KEYS)
                    or not all(isinstance(v, list) and all(type(b) is int and 1 <= b <= MAX_BATCH_NUMBER for b in v)
                               for v in payload.values())):
                self.send_error(400, 'expected {"eighths": [...], "triplets": [...], "sixteenths": [...]} with integers in 1..3641')
                return
            json_path = os.path.join(DIRECTORY, 'completed_batches.json')
        else:
            if not isinstance(payload, list) or not all(type(t) is int and 20 <= t <= 400 for t in payload):
                self.send_error(400, 'expected a JSON list of integers in 20..400')
                return
            json_path = os.path.join(DIRECTORY, 'completed_tempos.json')
        tmp_path = json_path + '.tmp'
        try:
            # Temp file in the same directory + os.replace: a bad request can never truncate the real file.
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(payload, f)
            os.replace(tmp_path, json_path)
        except OSError as e:
            self.send_error(500, f'could not write progress: {e}')
            return
        body = b'{"status":"success"}'
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

def sync_to_github():
    def git(*args):
        return subprocess.run(['git', *args], cwd=DIRECTORY, capture_output=True, text=True, check=False)

    # Only the files that actually differ from HEAD are staged, so a no-op session commits nothing.
    changed = [f for f in PROGRESS_FILES
               if os.path.exists(os.path.join(DIRECTORY, f))
               and git('status', '--porcelain', '--', f).stdout.strip()]
    if not changed:
        print("\nNothing to sync: progress files are unchanged.")
        return
    print(f"\n🔄 Syncing {', '.join(changed)} to GitHub...")
    for args in (['add', *changed],
                 ['commit', '-m', 'Auto-sync practice progress: ' + ', '.join(changed)],
                 ['pull', '--rebase'],
                 ['push']):
        result = git(*args)
        if result.returncode != 0:
            print(f"⚠️ GitHub sync stopped at 'git {' '.join(args)}':")
            print((result.stderr or result.stdout).strip())
            return
    print("✅ GitHub Sync Complete!")

class Server(socketserver.ThreadingTCPServer):
    # One thread per connection: a stalled client can no longer freeze the app.
    daemon_threads = True
    allow_reuse_address = True

def start_server():
    # Loopback only: nothing on the Wi-Fi may read this folder.
    with Server(("127.0.0.1", PORT), QuietHTTPRequestHandler) as httpd:
        httpd.serve_forever()

if __name__ == '__main__':
    print("=" * 60)
    print("  APEX METRONOME STUDIO - OFFLINE PC LAUNCHER")
    print("=" * 60)
    print(f"Launching Metronome App at: http://localhost:{PORT}/metronome.html")
    print("Press Ctrl+C in this console to exit & auto-sync to GitHub.")
    print("=" * 60)

    # Start background local web server
    server_thread = threading.Thread(target=start_server, daemon=True)
    server_thread.start()

    # Open local app in browser
    webbrowser.open(f"http://localhost:{PORT}/metronome.html")

    try:
        server_thread.join()
    except KeyboardInterrupt:
        print("\nMetronome Studio closing...")
        sync_to_github()
        sys.exit(0)
