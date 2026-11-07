"""核对独立向量参考、失败隔离和数据合并。"""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest

import encode


class EncodeTests(unittest.TestCase):
    def test_reference_error_uses_independent_values(self):
        expected = {'selected_token_ids': [101, 3, 102], 'cls_embedding': [1.0, -2.0]}
        actual = {'selected_token_ids': [101, 3, 102], 'cls_embedding': [1.01, -2.005]}
        self.assertAlmostEqual(encode.verify(actual, expected), 0.01)
        actual['cls_embedding'][0] = 1.1
        with self.assertRaisesRegex(ValueError, 'CLS'):
            encode.verify(actual, expected)
        actual['selected_token_ids'][1] = 4
        with self.assertRaisesRegex(ValueError, '分词'):
            encode.verify(actual, expected)

    def test_native_failure_keeps_next_attempt_and_blocks_join(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if self.path == '/tokenize':
                    result = {'tokens': [3]}
                else:
                    result = {'data': [{'embedding': [0.0] * 256}]}
                data = json.dumps(result).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                head = {'format': 1, 'labels': ['code', 'qa', 'text', 'document'],
                        'max_tokens': 256, 'hidden_size': 256, 'vocab_size': 256,
                        'cls_token_id': 101, 'sep_token_id': 102, 'pad_token_id': 0,
                        'weights': [[0.0] * 256 for _ in range(4)],
                        'bias': [0.0] * 4, 'min_score': 0.65}
                encode.save(root / 'head.json', head)
                refs = [{'id': name, 'text': name, 'selected_token_ids': [101, 3, 102],
                         'cls_embedding': [value] * 256} for name, value in [('bad', 1.0), ('good', 0.0)]]
                encode.save(root / 'reference.json', refs)
                args = SimpleNamespace(reference=root / 'reference.json', head=root / 'head.json',
                                       output=root / 'native', url=f'http://127.0.0.1:{server.server_port}')
                self.assertEqual(encode.native(args), 2)
                summary = json.loads((args.output / 'summary.json').read_text())
                self.assertEqual([r['status'] for r in summary['attempts']], ['failed', 'passed'])
                self.assertFalse(summary['batch_success'])
                pairs = root / 'pairs.jsonl'
                pairs.write_text(json.dumps({'text': 'good'}) + '\n')
                with self.assertRaisesRegex(ValueError, '未全部通过'):
                    encode.join(SimpleNamespace(pairs=pairs, native=args.output, output=root / 'rows.jsonl'))
                self.assertFalse((root / 'rows.jsonl').exists())
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_invalid_reference_vector_fails_at_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = [{'id': 'invalid', 'text': 'source', 'selected_token_ids': [101, 3, 102],
                     'cls_embedding': [float('nan')] + [0.0] * 255}]
            (root / 'reference.json').write_text(json.dumps(refs))
            with self.assertRaisesRegex(ValueError, '有限数'):
                encode.native(SimpleNamespace(reference=root / 'reference.json', head=root / 'head.json',
                    output=root / 'native', url='http://127.0.0.1:18141'))
            self.assertFalse((root / 'native/batch').exists())

    def test_join_preserves_quality_and_actual_classifier_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            native = root / 'native'
            attempt = native / 'batch' / 'attempts' / 'one'
            attempt.mkdir(parents=True)
            encode.save(native / 'summary.json', {'batch_success': True})
            encode.save(attempt / 'vector.json', {'text': 'source', 'classifier_ms': 81.25,
                                                 'prediction': {'cls_embedding': [0.5] * 256}})
            pairs = root / 'pairs.jsonl'
            pairs.write_text(json.dumps({'text': 'source', 'mtp_quality': False, 'direct_ms': 1200}) + '\n')
            out = root / 'rows.jsonl'
            self.assertEqual(encode.join(SimpleNamespace(pairs=pairs, native=native, output=out)), 0)
            row = json.loads(out.read_text())
            self.assertEqual(row['classifier_ms'], 81.25)
            self.assertEqual(row['direct_ms'], 1200)
            self.assertEqual(row['embedding'], [0.5] * 256)
            self.assertIs(row['mtp_quality'], False)
            with self.assertRaises(FileExistsError):
                encode.join(SimpleNamespace(pairs=pairs, native=native, output=out))


if __name__ == '__main__':
    unittest.main()
