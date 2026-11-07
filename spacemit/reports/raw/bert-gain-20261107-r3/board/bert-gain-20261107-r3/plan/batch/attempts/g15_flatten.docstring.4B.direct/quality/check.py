"""比对生成函数与冻结的 gold 输出。"""
import json
import resource
import signal
from pathlib import Path

resource.setrlimit(resource.RLIMIT_CPU, (2, 4))
resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
resource.setrlimit(resource.RLIMIT_FSIZE, (1024 * 1024, 1024 * 1024))


def stop(signum, frame):
    """把资源限制信号转为普通异常。"""
    raise RuntimeError('quality resource limit')


signal.signal(signal.SIGALRM, stop)
signal.signal(signal.SIGXCPU, stop)
signal.alarm(3)


def normalize(value):
    """把元组和列表视为同一种序列。"""
    if isinstance(value, (list, tuple)):
        return [normalize(item) for item in value]
    if isinstance(value, dict):
        return {str(key): normalize(item) for key, item in value.items()}
    return value


def apply(test, namespace, number):
    """执行一项 gold 检查。"""
    key = 'call' if 'call' in test else 'raises'
    name, *args = test[key]
    function = namespace.get(name)
    if not callable(function):
        raise AssertionError('函数缺失：' + name)
    if key == 'call':
        before = json.dumps(args, ensure_ascii=False, sort_keys=True)
        actual = function(*args)
        if json.dumps(args, ensure_ascii=False, sort_keys=True) != before:
            raise AssertionError('第 ' + str(number) + ' 项修改了输入')
        if normalize(actual) != normalize(test['expect']):
            raise AssertionError('第 ' + str(number) + ' 项输出不同')
        return
    try:
        function(*args)
    except ValueError:
        return
    raise AssertionError('第 ' + str(number) + ' 项没有抛出 ValueError')


def main():
    """运行全部检查，并把判定结果写入独立结果文件。"""
    tests = json.loads(Path('tests.json').read_text(encoding='utf-8'))
    source = Path('answer.py').read_text(encoding='utf-8')
    namespace = {'__name__': 'answer', '__file__': 'answer.py'}
    checks = 0
    # 只有生成代码与检查调用在 try 内。读取 tests.json 与写 result.json 在 try 外。
    try:
        exec(compile(source, 'answer.py', 'exec'), namespace)
        for number, test in enumerate(tests, 1):
            apply(test, namespace, number)
            checks = number
    except Exception as error:
        result = {'stage': 'model', 'passed': False, 'checks': checks,
                  'reason': type(error).__name__ + ': ' + str(error)[:160]}
        Path('result.json').write_text(json.dumps(result), encoding='utf-8')
        return 1
    result = {'stage': 'model', 'passed': True, 'checks': checks}
    Path('result.json').write_text(json.dumps(result), encoding='utf-8')
    return 0


raise SystemExit(main())
