#!/usr/bin/env python3
"""把文本请求转发到已配置的解码后端。"""
import argparse
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import sys
import threading
import time
import urllib.error
import urllib.request

import classifier
import policy

MAX_BODY_BYTES = 1024 * 1024
RELAY_BYTES = 64 * 1024
BODY_TIMEOUT_S = 10
DEFAULT_UPSTREAM_TIMEOUT_S = 1800


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        return None


def response_length(value):
    if value is None:
        return None
    try:
        length = int(value)
    except ValueError as error:
        raise http.client.HTTPException('invalid upstream Content-Length') from error
    if length < 0:
        raise http.client.HTTPException('negative upstream Content-Length')
    return length


def request_budget(payload):
    """读取收益模式要求的显式输出预算。

    收益模式不根据请求内容猜测输出上限。
    缺少预算或预算无效时在请求入口返回 400。
    """
    value = payload.get('max_tokens')
    if type(value) is not int or value <= 0:
        raise ValueError('gain mode requires a positive integer max_tokens')
    try:
        float(value)
    except OverflowError as error:
        raise ValueError('gain mode requires a positive integer max_tokens') from error
    return value


def prediction_fields(prediction, decision):
    """返回收益预测的日志字段。

    分类成本对直连和 MTP 路线都计入。
    """
    return {'intent': prediction['category'],
            'pred_direct_ms': prediction['direct_ms'],
            'pred_saving_ms': prediction['saving_ms'],
            'margin_ms': decision['margin_ms'],
            'cost_ms': decision['cost_ms']}


class RoutingServer(ThreadingHTTPServer):
    """记录内部请求失败，并让失败的处理器停止。"""

    def handle_error(self, request, client_address):
        event = {'status': 'internal_failure', 'event': 'request_handler_failed'}
        print(json.dumps(event), file=sys.stderr, flush=True)
        super().handle_error(request, client_address)


def make_server(address, model, backends, upstream_timeout, score_guard=False, *,
                predictor=None, classifier_name='ngram', gain=None,
                gain_candidate=False, gain_model=None):
    if gain is not None and score_guard:
        raise ValueError('--score-guard is not compatible with gain mode')
    if gain is None and (gain_candidate or gain_model is not None):
        raise ValueError('gain candidate and model require gain mode')
    gate = threading.Lock()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    if gain is not None:
        classifier_name = gain.name

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def json_response(self, status, value):
            data = json.dumps(value, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.write(data)
            self.close_connection = True

        def do_GET(self):
            if self.path == '/health':
                health = {'gateway': 'ready', 'routes': list(backends), 'score_guard': score_guard}
                if classifier_name != 'ngram':
                    health['classifier'] = classifier_name
                if gain is not None:
                    health['gain_candidate'] = gain_candidate
                    health['gain_model'] = gain_model
                self.json_response(200, health)
            else:
                self.json_response(404, {'error': 'unknown endpoint'})

        def do_POST(self):
            if self.path != '/v1/chat/completions':
                self.json_response(404, {'error': 'unknown endpoint'})
                return
            if self.headers.get('Content-Type', '').split(';')[0].strip().lower() != 'application/json':
                self.json_response(415, {'error': 'use application/json'})
                return
            length = self.headers.get('Content-Length')
            if length is None:
                self.json_response(411, {'error': 'Content-Length is required'})
                return
            try:
                count = int(length)
            except ValueError:
                self.json_response(400, {'error': 'Content-Length must be an integer'})
                return
            if count > MAX_BODY_BYTES:
                self.json_response(413, {'error': 'request body exceeds the limit'})
                return
            if count <= 0:
                self.json_response(400, {'error': 'request body is empty'})
                return
            self.connection.settimeout(BODY_TIMEOUT_S)
            try:
                data = self.rfile.read(count)
                if len(data) != count:
                    raise ValueError('request body is truncated')
                payload = json.loads(data)
                text = policy.request_text(payload)
                mode = policy.check_mode(self.headers.get('X-Decode-Mode', 'auto').strip(), backends)
                budget = request_budget(payload) if mode == 'auto' and gain is not None else None
            except TimeoutError:
                self.json_response(408, {'error': 'request body timeout'})
                return
            except ValueError as error:
                self.json_response(400, {'error': str(error)})
                return
            prediction = None
            classify_ms = 0.0
            gain_fields = {}
            if mode == 'auto':
                begin = time.perf_counter()
                try:
                    if gain is not None:
                        prediction = gain.predict(text, budget)
                        elapsed_ms = (time.perf_counter() - begin) * 1000
                        decision = gain.decide(prediction, elapsed_ms)
                        classify_ms = elapsed_ms
                        gain_fields = prediction_fields(prediction, decision)
                    else:
                        prediction = predictor(text) if predictor is not None else classifier.predict(model, text)
                        decision = policy.choose(model, prediction, backends, score_guard=score_guard)
                        classify_ms = (time.perf_counter() - begin) * 1000
                except urllib.error.HTTPError as error:
                    error.close()
                    self.json_response(502, {'error': 'classifier unavailable', 'type': type(error).__name__})
                    print(json.dumps({'route': None, 'reason': 'classifier_error', 'classifier': classifier_name,
                        'score_guard': score_guard, 'category': None, 'score': None,
                        'classify_ms': (time.perf_counter() - begin) * 1000, 'queue_ms': 0.0,
                        'status': 'classifier_error'}), flush=True)
                    return
                except (OSError, http.client.HTTPException) as error:
                    self.json_response(502, {'error': 'classifier unavailable', 'type': type(error).__name__})
                    print(json.dumps({'route': None, 'reason': 'classifier_error', 'classifier': classifier_name,
                        'score_guard': score_guard, 'category': None, 'score': None,
                        'classify_ms': (time.perf_counter() - begin) * 1000, 'queue_ms': 0.0,
                        'status': 'classifier_error'}), flush=True)
                    return
            else:
                decision = {'route': mode, 'reason': 'manual'}
            route = decision['route']
            request = urllib.request.Request(backends[route] + '/v1/chat/completions', data=data,
                                              headers={'Content-Type': 'application/json'}, method='POST')
            started = False
            status = 'upstream_error'
            queued = time.monotonic()
            with gate:
                wait_ms = (time.monotonic() - queued) * 1000
                try:
                    with opener.open(request, timeout=upstream_timeout) as response:
                        expected = response_length(response.headers.get('Content-Length'))
                        if expected is None and not response.chunked:
                            raise http.client.HTTPException('upstream response requires explicit framing')
                        transferred = 0
                        self.send_response(response.status)
                        self.send_header('Content-Type', response.headers.get('Content-Type', 'application/json'))
                        for name in ('Content-Encoding', 'Content-Language', 'Cache-Control'):
                            value = response.headers.get(name)
                            if value is not None:
                                self.send_header(name, value)
                        self.send_header('X-Decode-Route', route)
                        self.send_header('X-Classifier', classifier_name)
                        self.send_header('X-Route-Reason', decision['reason'])
                        self.send_header('X-Classify-Ms', f'{classify_ms:.6f}')
                        self.send_header('Connection', 'close')
                        self.send_header('Transfer-Encoding', 'chunked')
                        self.end_headers()
                        started = True
                        while True:
                            chunk = response.read1(RELAY_BYTES)
                            if not chunk:
                                break
                            transferred += len(chunk)
                            self.wfile.write(f'{len(chunk):x}\r\n'.encode('ascii') + chunk + b'\r\n')
                            self.wfile.flush()
                        if expected is not None and transferred != expected:
                            raise http.client.IncompleteRead(b'', expected - transferred)
                        self.wfile.write(b'0\r\n\r\n')
                        self.wfile.flush()
                        status = 'relayed'
                except urllib.error.HTTPError as error:
                    error.close()
                    self.json_response(error.code, {'error': 'upstream rejected the request', 'upstream_status': error.code})
                except BrokenPipeError:
                    status = 'connection_closed'
                except (OSError, http.client.HTTPException) as error:
                    if not started:
                        self.json_response(502, {'error': 'upstream unavailable', 'type': type(error).__name__})
                    else:
                        self.log_error('relay transport failed: %s', type(error).__name__)
                finally:
                    self.close_connection = True
                    record = {'route': route, 'reason': decision['reason'], 'classifier': classifier_name,
                        'score_guard': score_guard,
                        'category': prediction['category'] if prediction else None,
                        'score': prediction['score'] if prediction else None,
                        'classify_ms': classify_ms, 'queue_ms': wait_ms, 'status': status}
                    if gain is not None:
                        record['gain_candidate'] = gain_candidate
                        record['gain_model'] = gain_model
                    record.update(gain_fields)
                    print(json.dumps(record), flush=True)

    return RoutingServer(address, Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    model_group = parser.add_mutually_exclusive_group(required=True)
    model_group.add_argument('--model')
    model_group.add_argument('--bert-head')
    parser.add_argument('--bert-url')
    parser.add_argument('--bert-timeout', type=float, default=30)
    parser.add_argument('--gain-head')
    parser.add_argument('--gain-model', metavar='2B|4B')
    parser.add_argument('--gain-experimental-candidate', action='store_true')
    parser.add_argument('--direct', required=True)
    parser.add_argument('--prefix', required=True)
    parser.add_argument('--full')
    parser.add_argument('--score-guard', action='store_true')
    parser.add_argument('--port', type=int, default=18090)
    parser.add_argument('--request-lock', type=Path)
    parser.add_argument('--upstream-timeout', type=float, default=DEFAULT_UPSTREAM_TIMEOUT_S)
    args = parser.parse_args(argv)
    if not 0 < args.port < 65536 or not math.isfinite(args.upstream_timeout) or args.upstream_timeout <= 0:
        parser.error('use a valid port and a positive timeout')
    if (args.bert_head is not None) != (args.bert_url is not None):
        parser.error('--bert-url must be used with --bert-head')
    if args.gain_head is not None:
        if args.bert_head is None:
            parser.error('--gain-head requires --bert-head and --bert-url')
        if args.gain_model is None:
            parser.error('--gain-model is required with --gain-head')
        if args.score_guard:
            parser.error('--score-guard is not compatible with gain mode')
    elif args.gain_model is not None:
        parser.error('--gain-model requires --gain-head')
    elif args.gain_experimental_candidate:
        parser.error('--gain-experimental-candidate requires --gain-head')
    backends = policy.check_backends({name: getattr(args, name) for name in policy.ROUTES if getattr(args, name)})
    predictor = None
    gain = None
    gain_candidate = False
    classifier_name = 'ngram'
    if args.gain_head is not None:
        import gain_runtime
        try:
            gain = gain_runtime.Client(args.gain_head, args.bert_head, args.bert_url,
                                       args.bert_timeout, args.gain_model,
                                       args.gain_experimental_candidate)
        except ValueError as error:
            parser.error(str(error))
        model = gain.head
        gain_candidate = gain.candidate
    elif args.bert_head is not None:
        import bert_runtime
        client = bert_runtime.Client(args.bert_head, args.bert_url, args.bert_timeout)
        model = client.head
        predictor = client.predict
        classifier_name = 'bert'
    else:
        model = classifier.load_model(args.model)
    if args.request_lock:
        args.request_lock.touch(exist_ok=True)
    server = make_server(('127.0.0.1', args.port), model, backends, args.upstream_timeout,
                         args.score_guard, predictor=predictor, classifier_name=classifier_name,
                         gain=gain, gain_candidate=gain_candidate,
                         gain_model=args.gain_model)
    if args.request_lock:
        import request_lease
        request_lease.install(server, args.request_lock)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
