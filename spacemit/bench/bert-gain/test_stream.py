"""验证超时前的可用输出保留在原始流文件中。"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest

import collect


class StreamTests(unittest.TestCase):
    def test_timeout_keeps_received_stream_bytes(self):
        release = threading.Event()
        chunk = b'data: {"choices":[{"delta":{"content":"partial answer"}}]}\n\n'

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                self.wfile.write(chunk)
                self.wfile.flush()
                release.wait(3)

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            source = Path(__file__).resolve().parents[2] / 'serve' / 'cached-document-chat.py'
            chat = collect.load_file('chat_timeout_reference', source)
            with tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / 'response.sse'
                with self.assertRaises(TimeoutError):
                    chat.complete(f'http://127.0.0.1:{server.server_port}', {}, 0.2,
                                  display=False, stream_path=output)
                self.assertEqual(output.read_bytes(), chunk)
        finally:
            release.set()
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main()
