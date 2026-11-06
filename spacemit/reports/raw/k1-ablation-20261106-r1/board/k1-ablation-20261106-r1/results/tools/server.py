"""K1 板端单服务器运行器：启动、采样、健康检查与收尾。

本模块只做一件事：为一次或多次请求提供同一服务器进程。
请求的构造与判定由调用方负责。
"""
import contextlib
import json
import subprocess
import threading
import time
import traceback
import urllib.request
from pathlib import Path

import harness as common

GIB_KIB = 1024 * 1024
RSS_LIMIT_KIB = 12 * GIB_KIB
AVAILABLE_FLOOR_KIB = GIB_KIB
STARTUP_AVAILABLE_KIB = 8 * GIB_KIB


def save(path, data):
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(data, indent=2) + '\n')
    temp.replace(path)


def mem_available():
    for line in Path('/proc/meminfo').read_text().splitlines():
        if line.startswith('MemAvailable:'):
            return int(line.split()[1])
    raise RuntimeError('MemAvailable is absent')


class Server:
    """在 with 块内运行一个 llama-server，并每秒采样内存。"""

    def __init__(self, folder, binary, model, context, port, spert, tcm, env_extra=None):
        self.folder = Path(folder)
        self.binary = Path(binary)
        self.model = Path(model)
        self.context = context
        self.port = port
        self.spert = spert
        self.tcm = tcm
        self.env_extra = dict(env_extra or {})
        self.url = 'http://127.0.0.1:' + str(port)
        self.samples = []
        self.violation = None
        self.deadline = None
        self.props = None
        self.proc = None
        self._stopped = threading.Event()
        self._monitor = None

    def _sample(self):
        proc = self.proc
        loaded_at = time.monotonic()
        try:
            while not self._stopped.wait(1):
                if proc.poll() is not None:
                    break
                rss = common.life.vmrss_kib(proc.pid)
                available = mem_available()
                row = dict(elapsed_s=time.monotonic() - loaded_at, rss_kib=rss, mem_available_kib=available)
                self.samples.append(row)
                reason = None
                if available < AVAILABLE_FLOOR_KIB:
                    reason = 'available memory below 1 GiB'
                elif rss is None:
                    reason = 'server RSS is unavailable'
                elif rss > RSS_LIMIT_KIB:
                    reason = 'server RSS above 12 GiB'
                elif self.deadline and time.monotonic() > self.deadline:
                    reason = 'request wall-time limit'
                if reason:
                    self.violation = reason
                    proc.terminate()
                    break
                if len(self.samples) % 30 == 0:
                    save(self.folder / 'progress.json', dict(pid=proc.pid, **row))
        except Exception as exc:
            self.violation = f'monitor failure: {type(exc).__name__}: {exc}'
            if proc.poll() is None:
                proc.terminate()
            raise

    def start(self, extra=()):
        common.require(subprocess.run(['pgrep', '-x', 'llama-server'],
            stdout=subprocess.DEVNULL).returncode == 1, 'another server is active')
        common.require(mem_available() >= STARTUP_AVAILABLE_KIB, 'less than 8 GiB available before launch')
        env = common.environment(self.binary.parent, self.spert, self.tcm)
        env.update(self.env_extra)
        argv = [str(self.binary), '-m', str(self.model), '--alias', 'local',
            '--host', '127.0.0.1', '--port', str(self.port), '-c', str(self.context), *extra]
        self.folder.mkdir(parents=True, exist_ok=True)
        save(self.folder / 'launch.json', dict(argv=argv,
            environment={'LD_LIBRARY_PATH': env['LD_LIBRARY_PATH']},
            optimization_environment=dict(sorted(self.env_extra.items()))))
        log = (self.folder / 'server.log').open('w')
        self.proc = subprocess.Popen(argv, env=env, stdout=log, stderr=subprocess.STDOUT, pass_fds=(9,))
        self._monitor = threading.Thread(target=self._sample, daemon=True)
        self._monitor.start()
        common.life.wait_healthy(self.proc, self.url, 300)
        with urllib.request.urlopen(self.url + '/props', timeout=30) as response:
            self.props = json.load(response)
        save(self.folder / 'properties.json', self.props)
        common.require(self.props['default_generation_settings']['n_ctx'] == self.context, 'actual capacity differs')
        common.require(self.props['total_slots'] == 1, 'slots differ')
        common.require(self.props['default_generation_settings']['params']['speculative.types'] == 'none',
            'draft decode enabled')
        save(self.folder / 'effective-defaults.json',
            common.effective((self.folder / 'server.log').read_text(), self.context))
        return self

    def stop(self):
        self._stopped.set()
        if self._monitor:
            self._monitor.join(timeout=3)
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            (self.folder / 'server-exit-status').write_text(str(self.proc.returncode) + '\n')
        rss = [s['rss_kib'] for s in self.samples if s['rss_kib'] is not None]
        save(self.folder / 'memory-samples.json', self.samples)
        return dict(rss_kib=common.life.stats(rss),
            min_available_kib=min((s['mem_available_kib'] for s in self.samples), default=None),
            monitor_violation=self.violation, samples=len(self.samples))

    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb):
        return False


@contextlib.contextmanager
def running(**kwargs):
    """启动服务器；退出时必定收尾，并把内存记录写入目录。"""
    server = Server(**kwargs)
    try:
        server.start()
        yield server
    finally:
        record = server.stop()
        save(server.folder / 'resources.json', record)
