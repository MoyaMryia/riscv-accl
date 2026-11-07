#!/usr/bin/env python3
"""冻结 BERT 编码器时的解码收益线性预测。

本模块读取已含 CLS256 向量的数据行，编码提取由上游完成。
训练两个岭回归输出：direct_ms 和 saving_ms = direct_ms - mtp_ms。
预测头保存特征定义、编码器摘要、标准化参数、权重、校准分类成本和开发集安全余量。
运行时只使用标准库；训练入口使用 numpy。
阈值只由开发集选择。独立测试集门禁决定是否可采用。
采集报告与冻结计划在入口核对；没有冻结计划时只生成候选头。
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
import unicodedata

FORMAT = 2
KIND = 'bert-gain-ridge'
NAME = 'bert-gain-ridge-v1'
EMBEDDING_SIZE = 256
SCALAR_FEATURES = (
    ('length_chars', '文本的 Unicode 字符数'),
    ('has_code', '文本含代码标记时为 1'),
    ('has_chinese', '文本含中日韩统一表意文字时为 1'),
    ('output_tokens', '请求的输出词元预算'),
    ('model_4b', '4B 模型为 1，2B 模型为 0'),
)
DIMENSIONS = EMBEDDING_SIZE + len(SCALAR_FEATURES)
MODELS = ('2B', '4B')
SPLITS = ('train', 'dev', 'test')
ARMS = ('direct', 'mtp')
RIDGE_ALPHA = 100.0
# 256 维 CLS 向量加 5 个请求特征，样本少时使用强岭回归正则。
OUTPUTS = ('direct_ms', 'saving_ms')
REQUIRED_FIELDS = frozenset((
    'id', 'group', 'split', 'text', 'model', 'output_tokens', 'embedding',
    'direct_ms', 'mtp_ms', 'classifier_ms', 'direct_quality', 'mtp_quality',
))
HEAD_FIELDS = frozenset((
    'format', 'kind', 'name', 'encoder', 'features', 'standardization',
    'weights', 'bias', 'ridge', 'classifier_ms', 'margin_ms', 'training',
))
PLAN_FIELDS = frozenset(('id', 'pair_id', 'group', 'split', 'text', 'model', 'arm'))
REPORT_FIELDS = frozenset((
    'batch_success', 'planned_attempts', 'settled_attempts', 'pairs', 'protocol',
    'attempts',
))
CODE_MARKERS = ('```', 'def ', 'class ', 'import ', '#include', 'function ',
                'select ', 'insert ', 'update ', 'public ', 'private ',
                'return ', '=>', '();', '{}')
HEAD_FILE = 'gain-head.json'
CANDIDATE_FILE = 'candidate-head.json'
REPORT_FILE = 'report.json'
DIGEST_LENGTH = 64
DIGEST_CHARS = frozenset('0123456789abcdef')


def _is_finite(value):
    """返回数值是否为有限数；布尔值不算数值。"""
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _has_code(text):
    """返回文本是否含固定代码标记。"""
    lowered = text.lower()
    return any(marker in lowered for marker in CODE_MARKERS)


def _has_chinese(text):
    """返回文本是否含中日韩统一表意文字。"""
    return any(0x3400 <= ord(char) <= 0x9FFF or 0xF900 <= ord(char) <= 0xFAFF
               for char in text)


def _feature_vector(text, model, output_tokens, embedding):
    """用已检查的值生成固定顺序的特征向量。"""
    scalars = (
        float(len(text)),
        1.0 if _has_code(text) else 0.0,
        1.0 if _has_chinese(text) else 0.0,
        float(output_tokens),
        1.0 if model == '4B' else 0.0,
    )
    return [float(value) for value in embedding] + list(scalars)


def features(text, model, output_tokens, embedding):
    """生成固定顺序的特征向量：CLS256 在前，5 个请求特征在后。

    文本长度按 Unicode 字符数计算。
    model 只取 2B 或 4B；output_tokens 只取正整数。
    本函数是运行时输入的检查入口，后续投影直接使用已检查的向量。
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError('text 必须为非空字符串')
    if model not in MODELS:
        raise ValueError('model 必须为 2B 或 4B')
    if type(output_tokens) is not int or output_tokens <= 0 or not _is_finite(output_tokens):
        raise ValueError('output_tokens 必须为正整数')
    if not isinstance(embedding, (list, tuple)) or len(embedding) != EMBEDDING_SIZE:
        raise ValueError(f'embedding 必须为 {EMBEDDING_SIZE} 维向量')
    if not all(_is_finite(value) for value in embedding):
        raise ValueError('embedding 必须为有限数')
    return _feature_vector(text, model, output_tokens, embedding)


def feature_metadata():
    """返回写入头的特征定义。"""
    return {
        'embedding_size': EMBEDDING_SIZE,
        'scalars': [{'name': name, 'description': description}
                    for name, description in SCALAR_FEATURES],
        'dimensions': DIMENSIONS,
    }


def _check_number(value, label, minimum=None, strict=False):
    """检查一个有限数；minimum 给出下界，strict 要求严格大于下界。"""
    if not _is_finite(value):
        raise ValueError(f'{label} 必须为有限数')
    if minimum is not None:
        if strict and value <= minimum:
            raise ValueError(f'{label} 必须大于 {minimum}')
        if not strict and value < minimum:
            raise ValueError(f'{label} 必须大于或等于 {minimum}')
    return float(value)


def _sum_finite(values, label):
    """求有限数之和；溢出时停止训练。"""
    try:
        total = math.fsum(values)
    except (OverflowError, ValueError) as error:
        raise ValueError(f'{label}溢出') from error
    return _check_number(total, label)


def _check_list(values, size, label, positive=False):
    """检查数值列表的长度、有限数和可选正数条件。"""
    if not isinstance(values, list) or len(values) != size:
        raise ValueError(f'{label} 维度必须为 {size}')
    for value in values:
        _check_number(value, label, minimum=0.0 if positive else None, strict=positive)


def _check_count(value, label):
    """检查非负整数计数；布尔值不算整数。"""
    if type(value) is not int or value < 0:
        raise ValueError(f'{label} 必须为非负整数')
    return value


def _check_digest(value, label):
    """检查 SHA-256 十六进制摘要。"""
    if not isinstance(value, str) or len(value) != DIGEST_LENGTH \
            or any(char not in DIGEST_CHARS for char in value):
        raise ValueError(f'{label} 必须为 SHA-256 十六进制摘要')
    return value


def _encoder_binding(path):
    """读取一次编码器头文件，返回运行时绑定的名称、维度和 SHA-256。"""
    try:
        digest = hashlib.sha256()
        with Path(path).open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
    except OSError as error:
        raise ValueError('编码器头文件无法读取') from error
    return {'name': 'bert-router-v1', 'hidden_size': EMBEDDING_SIZE,
            'sha256': digest.hexdigest()}


def _check_feature_metadata(metadata):
    """检查头中的特征定义与模块布局一致。"""
    if not isinstance(metadata, dict) or set(metadata) != {'embedding_size', 'scalars', 'dimensions'}:
        raise ValueError('features 字段无效')
    if type(metadata['embedding_size']) is not int or metadata['embedding_size'] != EMBEDDING_SIZE:
        raise ValueError(f"features.embedding_size 必须为 {EMBEDDING_SIZE}")
    scalars = metadata['scalars']
    if not isinstance(scalars, list) or len(scalars) != len(SCALAR_FEATURES):
        raise ValueError('features.scalars 数量无效')
    for item, (name, _) in zip(scalars, SCALAR_FEATURES):
        if not isinstance(item, dict) or set(item) != {'name', 'description'} \
                or item['name'] != name or not isinstance(item['description'], str):
            raise ValueError('features.scalars 名称或说明无效')
    if type(metadata['dimensions']) is not int or metadata['dimensions'] != DIMENSIONS:
        raise ValueError(f"features.dimensions 必须为 {DIMENSIONS}")


def load_head(path):
    """载入收益头，并在此入口校验一次形状与有限数。

    投影和选路直接读取已校验的头，内部不再重复检查。
    """
    try:
        text = Path(path).read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError('头文件无法读取') from error
    try:
        head = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError('头文件 JSON 解析失败') from error
    if not isinstance(head, dict):
        raise ValueError('头必须是 JSON 对象')
    if set(head) != HEAD_FIELDS:
        raise ValueError('头字段集合无效')
    if type(head['format']) is not int or head['format'] != FORMAT:
        raise ValueError(f'头 format 必须为 {FORMAT}')
    if head['kind'] != KIND:
        raise ValueError(f'头 kind 必须为 {KIND}')
    if not isinstance(head['name'], str) or not head['name']:
        raise ValueError('头 name 必须为非空字符串')
    encoder = head['encoder']
    if not isinstance(encoder, dict) or set(encoder) != {'name', 'hidden_size', 'sha256'}:
        raise ValueError('encoder 字段无效')
    if not isinstance(encoder['name'], str) or not encoder['name']:
        raise ValueError('encoder.name 必须为非空字符串')
    if type(encoder['hidden_size']) is not int or encoder['hidden_size'] != EMBEDDING_SIZE:
        raise ValueError(f'encoder.hidden_size 必须为 {EMBEDDING_SIZE}')
    _check_digest(encoder['sha256'], 'encoder.sha256')
    _check_feature_metadata(head['features'])
    standardization = head['standardization']
    if not isinstance(standardization, dict) or set(standardization) != {'mean', 'scale'}:
        raise ValueError('standardization 字段无效')
    _check_list(standardization['mean'], DIMENSIONS, 'standardization.mean')
    _check_list(standardization['scale'], DIMENSIONS, 'standardization.scale', positive=True)
    weights = head['weights']
    if not isinstance(weights, dict) or set(weights) != set(OUTPUTS):
        raise ValueError('weights 字段无效')
    for name in OUTPUTS:
        _check_list(weights[name], DIMENSIONS, f'weights.{name}')
    bias = head['bias']
    if not isinstance(bias, dict) or set(bias) != set(OUTPUTS):
        raise ValueError('bias 字段无效')
    for name in OUTPUTS:
        _check_number(bias[name], f'bias.{name}')
    if head['ridge'] != RIDGE_ALPHA:
        raise ValueError(f'ridge 必须为 {RIDGE_ALPHA}')
    _check_number(head['classifier_ms'], 'classifier_ms', minimum=0.0)
    _check_number(head['margin_ms'], 'margin_ms', minimum=0.0)
    training = head['training']
    if not isinstance(training, dict):
        raise ValueError('training 字段无效')
    _check_count(training.get('rows'), 'training.rows')
    return head


def _standardized(head, vector):
    """按头中的参数标准化向量；调用方提供已校验的向量。"""
    mean = head['standardization']['mean']
    scale = head['standardization']['scale']
    return [(vector[index] - mean[index]) / scale[index]
            for index in range(head['features']['dimensions'])]


def predict(head, feature_vector):
    """用已校验的头预测 direct_ms 和 saving_ms。

    投影内部不再检查形状与有限数。
    """
    vector = _standardized(head, feature_vector)
    result = {}
    for name in OUTPUTS:
        weights = head['weights'][name]
        try:
            value = math.fsum(weights[index] * vector[index]
                              for index in range(len(weights))) + head['bias'][name]
        except OverflowError as error:
            raise ValueError('预测数值运算溢出') from error
        result[name] = _check_number(value, f'预测 {name}')
    return result


def _classifier_cost(head, elapsed_ms):
    """返回本次分类成本：实际耗时与校准值的较大者。"""
    return max(float(elapsed_ms), float(head['classifier_ms']))


def _decide_with_cost(prediction, cost, margin_ms):
    """比较预测收益与分类成本加安全余量。"""
    if prediction['direct_ms'] <= 0:
        return {'route': 'direct', 'reason': 'direct_nonpositive'}
    if prediction['saving_ms'] <= cost + margin_ms:
        return {'route': 'direct', 'reason': 'saving_below_cost'}
    return {'route': 'mtp', 'reason': 'saving_above_cost'}


def decide(head, prediction, elapsed_ms):
    """选择解码路径，并返回路线与原因。

    分类成本取实际已耗时间与校准分类成本的较大者。
    预测直连时间为非正数时选择直连。
    saving_ms 必须严格大于分类成本加安全余量才选择 MTP。
    """
    if not _is_finite(elapsed_ms) or elapsed_ms < 0:
        raise ValueError('elapsed_ms 必须为非负有限数')
    cost = _classifier_cost(head, elapsed_ms)
    return _decide_with_cost(prediction, cost, head['margin_ms'])


def _qualifies(row):
    """返回该行是否同时通过直连和 MTP 质量检查。"""
    return row['direct_quality'] and row['mtp_quality']


def _normalized_text(text):
    """返回用于去重的文本：兼容等价归一、空白折叠、大小写折叠。"""
    return ' '.join(unicodedata.normalize('NFKC', text).split()).casefold()


def validate_rows(rows):
    """校验外部数据行的字段、有限数、分组隔离和文本去重。

    同一分组只能出现在一个拆分中。
    同一文本只能出现在一个拆分中；同一拆分的不同模型行可以复用文本。
    同一拆分的同一文本和同一模型只允许一行。
    """
    if not isinstance(rows, list) or not rows:
        raise ValueError('数据行必须为非空列表')
    ids = set()
    group_split = {}
    text_split = {}
    text_model = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('数据行必须是 JSON 对象')
        if set(row) != REQUIRED_FIELDS:
            raise ValueError(f'数据行字段必须为：{sorted(REQUIRED_FIELDS)}')
        if not isinstance(row['id'], str) or not row['id'].strip():
            raise ValueError('id 必须为非空字符串')
        if row['id'] in ids:
            raise ValueError(f"id 重复：{row['id']}")
        ids.add(row['id'])
        if not isinstance(row['group'], str) or not row['group'].strip():
            raise ValueError('group 必须为非空字符串')
        if row['split'] not in SPLITS:
            raise ValueError('split 必须为 train、dev 或 test')
        if not isinstance(row['text'], str) or not row['text'].strip():
            raise ValueError('text 必须为非空字符串')
        if row['model'] not in MODELS:
            raise ValueError('model 必须为 2B 或 4B')
        if type(row['output_tokens']) is not int or row['output_tokens'] <= 0 \
                or not _is_finite(row['output_tokens']):
            raise ValueError('output_tokens 必须为正整数')
        embedding = row['embedding']
        if not isinstance(embedding, list) or len(embedding) != EMBEDDING_SIZE:
            raise ValueError(f'embedding 必须为 {EMBEDDING_SIZE} 维列表')
        if not all(_is_finite(value) for value in embedding):
            raise ValueError('embedding 必须为有限数')
        for name, strict in (('direct_ms', True), ('mtp_ms', True), ('classifier_ms', False)):
            _check_number(row[name], name, minimum=0.0, strict=strict)
        if type(row['direct_quality']) is not bool or type(row['mtp_quality']) is not bool:
            raise ValueError('direct_quality 与 mtp_quality 必须为布尔值')
        previous = group_split.setdefault(row['group'], row['split'])
        if previous != row['split']:
            raise ValueError(f"group 跨拆分：{row['group']}")
        key = _normalized_text(row['text'])
        previous = text_split.setdefault(key, row['split'])
        if previous != row['split']:
            raise ValueError('同一 text 跨拆分')
        pair = (key, row['model'])
        if pair in text_model:
            raise ValueError('同一拆分的 text 与 model 重复')
        text_model.add(pair)
    return rows


def split_rows(rows):
    """按 train、dev、test 分组返回数据行。"""
    return {name: [row for row in rows if row['split'] == name] for name in SPLITS}


def fit(rows, encoder):
    """用双质量合格的训练行拟合两个岭回归输出。

    行必须已通过 validate_rows，且两个质量字段均为 true。
    encoder 是训练入口已绑定的编码器摘要。
    拟合前对每维特征做总体标准化，方差为零的维使用单位尺度。
    截距不参与正则化。返回的头包含特征定义、标准化参数、权重和偏置。
    分类成本与安全余量由 train 写入。
    """
    import numpy

    try:
        with numpy.errstate(over='raise', invalid='raise', divide='raise'):
            vectors = [_feature_vector(row['text'], row['model'], row['output_tokens'],
                                       row['embedding']) for row in rows]
            matrix = numpy.asarray(vectors, dtype=numpy.float64)
            mean = matrix.mean(axis=0)
            scale = matrix.std(axis=0)
            scale = numpy.where(scale > 0.0, scale, 1.0)
            standardized = (matrix - mean) / scale
            gram = standardized.T @ standardized + RIDGE_ALPHA * numpy.eye(DIMENSIONS)
            weights = {}
            bias = {}
            for name in OUTPUTS:
                target = numpy.asarray(
                    [row['direct_ms'] - row['mtp_ms'] if name == 'saving_ms'
                     else row['direct_ms'] for row in rows], dtype=numpy.float64)
                center = float(target.mean())
                weights[name] = numpy.linalg.solve(
                    gram, standardized.T @ (target - center)).tolist()
                bias[name] = center
    except FloatingPointError as error:
        raise ValueError('训练数值运算溢出') from error
    if not numpy.isfinite(mean).all() or not numpy.isfinite(scale).all() \
            or not numpy.isfinite(standardized).all() or not numpy.isfinite(gram).all():
        raise ValueError('训练数值运算溢出')
    for name in OUTPUTS:
        if not numpy.isfinite(numpy.asarray(weights[name])).all():
            raise ValueError('训练数值运算溢出')
        _check_number(bias[name], f'bias.{name}')
    return {
        'format': FORMAT,
        'kind': KIND,
        'name': NAME,
        'encoder': dict(encoder),
        'features': feature_metadata(),
        'standardization': {'mean': mean.tolist(), 'scale': scale.tolist()},
        'weights': weights,
        'bias': bias,
        'ridge': RIDGE_ALPHA,
        'classifier_ms': 0.0,
        'margin_ms': 0.0,
        'training': {'rows': len(rows), 'outputs': list(OUTPUTS)},
    }


def calibrate_classifier(rows):
    """用全部训练行和开发行的分类耗时中位数校准分类成本。

    本函数不看质量字段，也不使用测试行。
    """
    return _check_number(
        statistics.median(float(row['classifier_ms']) for row in rows),
        'classifier_ms', minimum=0.0)


def select_margin(head, dev_rows):
    """在全部开发行上选择安全余量，返回余量和选择记录。

    候选值由 0、开发集预测正净收益值和全部直连边界组成。
    每个候选值检查选中 MTP 的实际收益是否高于分类成本。
    选中 MTP 且 MTP 质量失败的行计为不安全。
    质量失败的行保留在开发集中，不按质量字段过滤。
    安全候选按开发集净收益最大选择；净收益相同时取较大余量。
    开发集净收益为非正数时选择全部直连边界。
    行必须已通过 validate_rows。
    """
    entries = []
    for row in dev_rows:
        prediction = predict(head, _feature_vector(
            row['text'], row['model'], row['output_tokens'], row['embedding']))
        cost = _classifier_cost(head, row['classifier_ms'])
        actual_saving = _check_number(row['direct_ms'] - row['mtp_ms'], '实际节省时间')
        entries.append((prediction, cost, actual_saving, row))
    thresholds = sorted({prediction['saving_ms'] - cost for prediction, cost, _, _ in entries
                         if prediction['saving_ms'] - cost > 0})
    all_direct = thresholds[-1] + 1.0 if thresholds else 1.0
    candidates = sorted(set([0.0, *thresholds, all_direct]))
    best = None
    for margin in candidates:
        gains = []
        selected_mtp = 0
        unsafe = 0
        for prediction, cost, actual_saving, row in entries:
            decision = _decide_with_cost(prediction, cost, margin)
            if decision['route'] == 'mtp':
                selected_mtp += 1
                if not row['mtp_quality'] or actual_saving <= cost:
                    unsafe += 1
                gains.append(_check_number(actual_saving - cost, '开发集单行收益'))
            else:
                gains.append(-cost)
        if unsafe:
            continue
        net = _sum_finite(gains, '开发集净收益')
        candidate = {'margin_ms': margin, 'net_gain_ms': net,
                     'selected_mtp': selected_mtp, 'unsafe': unsafe}
        if best is None or net > best['net_gain_ms'] \
                or (net == best['net_gain_ms'] and margin > best['margin_ms']):
            best = candidate
    if best is None or best['net_gain_ms'] <= 0:
        margin = all_direct
        net = _sum_finite([-cost for _, cost, _, _ in entries], '开发集净收益')
        best = {'margin_ms': margin, 'net_gain_ms': net,
                'selected_mtp': 0, 'unsafe': 0}
    return {
        **best,
        'candidates': len(candidates),
        'candidate_ms': candidates,
        'dev_rows': len(entries),
        'dev_quality_fail': sum(1 for row in dev_rows if not _qualifies(row)),
        'all_direct_ms': _sum_finite([row['direct_ms'] for row in dev_rows],
                                     '开发集全直连总耗时'),
    }


def _coverage(rows, expected_pairs):
    """比较数据行与冻结计划的配对集合。没有计划时 complete 为 false。"""
    if expected_pairs is None:
        return {'expected': None, 'evaluated': len(rows), 'missing': None,
                'extra': None, 'mismatched': None, 'complete': False}
    expected_ids = set(expected_pairs)
    seen = set()
    extra = set()
    mismatched = []
    for row in rows:
        spec = expected_pairs.get(row['id'])
        if spec is None:
            extra.add(row['id'])
            continue
        seen.add(row['id'])
        if any(key in spec and row[key] != spec[key]
               for key in ('group', 'split', 'text', 'model', 'output_tokens')):
            mismatched.append(row['id'])
    missing = sorted(expected_ids - seen)
    return {
        'expected': len(expected_ids),
        'evaluated': len(rows),
        'missing': missing,
        'extra': sorted(extra),
        'mismatched': sorted(set(mismatched)),
        'complete': not missing and not extra and not mismatched,
    }


def evaluate(head, rows, expected_pairs=None):
    """统计每条请求的选路、分类成本、净收益和质量失败。

    净收益以全直连总耗时为基线，路由总耗时包含每条请求的分类成本。
    直连和 MTP 路线都扣除分类成本。MTP 质量失败时仍保留实际 MTP 耗时。
    有效净收益不给质量失败行记收益。
    行必须已通过 validate_rows。
    """
    coverage = _coverage(rows, expected_pairs)
    planned = len(rows) if expected_pairs is None else len(expected_pairs)
    direct_values = []
    routed_values = []
    cost_values = []
    useful_values = []
    selected_direct = 0
    selected_mtp = 0
    mtp_error_selected = 0
    unsafe = 0
    pairs = 0
    direct_quality_fail = 0
    mtp_quality_fail = 0
    for row in rows:
        prediction = predict(head, _feature_vector(
            row['text'], row['model'], row['output_tokens'], row['embedding']))
        cost = _classifier_cost(head, row['classifier_ms'])
        decision = _decide_with_cost(prediction, cost, head['margin_ms'])
        if _qualifies(row):
            pairs += 1
        if not row['direct_quality']:
            direct_quality_fail += 1
        if not row['mtp_quality']:
            mtp_quality_fail += 1
        direct_values.append(row['direct_ms'])
        cost_values.append(cost)
        if decision['route'] == 'mtp':
            selected_mtp += 1
            backend = row['mtp_ms']
            if not row['mtp_quality']:
                mtp_error_selected += 1
                unsafe += 1
                useful_values.append(-cost)
            else:
                if row['direct_ms'] - backend <= cost:
                    unsafe += 1
                useful_values.append(_check_number(
                    row['direct_ms'] - backend - cost, '单行有效净收益'))
        else:
            selected_direct += 1
            backend = row['direct_ms']
            useful_values.append(-cost)
        routed_values.append(_check_number(backend + cost, '单行路由耗时'))
    all_direct = _sum_finite(direct_values, '全直连总耗时')
    routed = _sum_finite(routed_values, '路由总耗时')
    classifier_total = _sum_finite(cost_values, '分类总成本')
    useful_net = _sum_finite(useful_values, '有效净收益')
    net = _check_number(all_direct - routed, '净收益')
    percent = 100.0 * net / all_direct if all_direct > 0 else 0.0
    percent = _check_number(percent, '净收益百分比')
    quality_fail = planned - pairs if expected_pairs is None else coverage['evaluated'] - pairs
    reasons = []
    if expected_pairs is None:
        reasons.append('no_frozen_plan')
    if not coverage['complete']:
        reasons.append('incomplete_coverage')
    if not rows:
        reasons.append('no_rows')
    if planned == 0:
        reasons.append('no_planned_pairs')
    if quality_fail:
        reasons.append('quality_fail')
    if unsafe:
        reasons.append('unsafe_selection')
    if useful_net <= 0:
        reasons.append('useful_net_gain_not_positive')
    return {
        'planned': planned,
        'evaluated': len(rows),
        'complete': coverage['complete'],
        'missing': coverage['missing'],
        'extra': coverage['extra'],
        'mismatched': coverage['mismatched'],
        'pairs': pairs,
        'quality_fail': quality_fail,
        'direct_quality_fail': direct_quality_fail,
        'mtp_quality_fail': mtp_quality_fail,
        'selected_direct': selected_direct,
        'selected_mtp': selected_mtp,
        'mtp_error_selected': mtp_error_selected,
        'unsafe_selections': unsafe,
        'all_direct_ms': all_direct,
        'routed_ms': routed,
        'classifier_cost_ms': classifier_total,
        'net_gain_ms': net,
        'net_gain_pct': percent,
        'useful_net_gain_ms': useful_net,
        'reasons': reasons,
        'recommends_adopt': not reasons,
    }


def _r2(actual, predicted):
    """返回决定系数；目标为常数时返回 None。"""
    mean = _sum_finite(actual, '目标均值') / len(actual)
    sst = _sum_finite([(value - mean) * (value - mean) for value in actual],
                      '目标离差平方和')
    sse = _sum_finite([(actual[index] - predicted[index])
                       * (actual[index] - predicted[index])
                       for index in range(len(actual))], '预测误差平方和')
    if sst == 0.0:
        return None
    return _check_number(1.0 - sse / sst, '决定系数')


def prediction_metrics(head, rows):
    """返回 heldout 预测的绝对误差、均方根误差和决定系数。

    目标为常数时决定系数为 None。本函数不设置样本数或精度阈值。
    """
    actual = {name: [] for name in OUTPUTS}
    predicted = {name: [] for name in OUTPUTS}
    for row in rows:
        prediction = predict(head, _feature_vector(
            row['text'], row['model'], row['output_tokens'], row['embedding']))
        for name in OUTPUTS:
            value = row['direct_ms'] - row['mtp_ms'] if name == 'saving_ms' \
                else row['direct_ms']
            actual[name].append(_check_number(value, f'{name} 目标'))
            predicted[name].append(prediction[name])
    result = {'rows': len(rows), 'outputs': {}}
    for name in OUTPUTS:
        if not rows:
            result['outputs'][name] = {'mae_ms': None, 'rmse_ms': None, 'r2': None}
            continue
        errors = [predicted[name][index] - actual[name][index]
                  for index in range(len(rows))]
        mae = _sum_finite([abs(error) for error in errors], '平均绝对误差') / len(rows)
        mse = _sum_finite([error * error for error in errors], '均方误差') / len(rows)
        result['outputs'][name] = {
            'mae_ms': _check_number(mae, '平均绝对误差'),
            'rmse_ms': _check_number(math.sqrt(mse), '均方根误差'),
            'r2': _r2(actual[name], predicted[name]),
        }
    return result


def read_rows(path):
    """读取 JSONL 数据行；空行跳过。"""
    try:
        lines = Path(path).read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError('数据文件无法读取') from error
    rows = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f'第 {number} 行 JSON 解析失败') from error
        rows.append(row)
    return rows


def _read_json_object(path, label):
    """读取一个 JSON 对象；格式偏差停止运行。"""
    try:
        text = Path(path).read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f'{label}无法读取') from error
    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f'{label} JSON 解析失败') from error
    if not isinstance(value, dict):
        raise ValueError(f'{label}必须为 JSON 对象')
    return value


def _read_plan_pairs(path):
    """读取冻结计划，返回配对规格和尝试 id 集合。"""
    try:
        lines = Path(path).read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError('冻结计划无法读取') from error
    rows = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f'冻结计划第 {number} 行 JSON 解析失败') from error
        rows.append(row)
    if not rows:
        raise ValueError('冻结计划为空')
    pairs = {}
    attempts = set()
    for row in rows:
        if not isinstance(row, dict) or not PLAN_FIELDS <= set(row):
            raise ValueError('冻结计划字段无效')
        if not isinstance(row['id'], str) or not row['id']:
            raise ValueError('冻结计划 id 无效')
        if row['id'] in attempts:
            raise ValueError(f"冻结计划尝试 id 重复：{row['id']}")
        attempts.add(row['id'])
        if row['split'] not in SPLITS:
            raise ValueError('冻结计划 split 无效')
        if row['model'] not in MODELS:
            raise ValueError('冻结计划 model 无效')
        if row['arm'] not in ARMS:
            raise ValueError('冻结计划 arm 无效')
        if not isinstance(row['group'], str) or not row['group'].strip():
            raise ValueError('冻结计划 group 无效')
        if not isinstance(row['text'], str) or not row['text'].strip():
            raise ValueError('冻结计划 text 无效')
        if not isinstance(row['pair_id'], str) or not row['pair_id']:
            raise ValueError('冻结计划 pair_id 无效')
        spec = {'group': row['group'], 'split': row['split'],
                'text': row['text'], 'model': row['model'], 'arms': set()}
        previous = pairs.setdefault(row['pair_id'], spec)
        for key in ('group', 'split', 'text', 'model'):
            if previous[key] != spec[key]:
                raise ValueError(f"冻结计划配对字段不一致：{row['pair_id']}")
        previous['arms'].add(row['arm'])
    for pair_id, spec in pairs.items():
        if spec['arms'] != set(ARMS):
            raise ValueError(f"冻结计划配对臂不完整：{pair_id}")
        del spec['arms']
    return pairs, attempts


def load_expectations(plan_path, collection_report):
    """核对冻结计划与采集报告，返回期望配对集合和采集状态。

    采集报告必须给出与计划一致的尝试数和计划配对数。
    报告缺少 split 计数时，使用冻结计划的 split。
    """
    pairs, attempt_ids = _read_plan_pairs(plan_path)
    report = _read_json_object(collection_report, '采集报告')
    if not REPORT_FIELDS <= set(report):
        raise ValueError('采集报告字段无效')
    batch_success = report['batch_success']
    if type(batch_success) is not bool:
        raise ValueError('采集报告 batch_success 必须为布尔值')
    planned = _check_count(report['planned_attempts'], '采集报告 planned_attempts')
    settled = _check_count(report['settled_attempts'], '采集报告 settled_attempts')
    if planned != len(attempt_ids):
        raise ValueError('采集报告计划数与冻结计划不一致')
    attempts = report['attempts']
    if not isinstance(attempts, list) or len(attempts) != planned:
        raise ValueError('采集报告尝试记录数与计划数不一致')
    reported_ids = set()
    for entry in attempts:
        if not isinstance(entry, dict) or not isinstance(entry.get('id'), str):
            raise ValueError('采集报告尝试记录无效')
        if entry['id'] in reported_ids:
            raise ValueError(f"采集报告尝试 id 重复：{entry['id']}")
        reported_ids.add(entry['id'])
    if reported_ids != attempt_ids:
        raise ValueError('采集报告尝试集合与冻结计划不一致')
    if batch_success and settled != planned:
        raise ValueError('采集报告成功但结算尝试数不等于计划数')
    pair_info = report['pairs']
    if not isinstance(pair_info, dict):
        raise ValueError('采集报告 pairs 字段无效')
    planned_pairs = _check_count(pair_info.get('planned'), '采集报告 pairs.planned')
    exported = _check_count(pair_info.get('exported'), '采集报告 pairs.exported')
    excluded = pair_info.get('excluded')
    if not isinstance(excluded, list):
        raise ValueError('采集报告 pairs.excluded 必须为列表')
    if planned_pairs != len(pairs):
        raise ValueError('采集报告配对计划数与冻结计划不一致')
    if batch_success and (exported != len(pairs) or excluded):
        raise ValueError('采集报告成功但配对不完整')
    split_counts = {split: sum(1 for spec in pairs.values() if spec['split'] == split)
                    for split in SPLITS}
    if 'split_pairs' in report:
        reported_splits = report['split_pairs']
        if not isinstance(reported_splits, dict):
            raise ValueError('采集报告 split_pairs 字段无效')
        reported_total = 0
        for split in SPLITS:
            value = reported_splits.get(split, 0)
            if type(value) is not int or value < 0 or value > split_counts[split]:
                raise ValueError(f'采集报告 {split} 配对数超出冻结计划')
            if batch_success and value != split_counts[split]:
                raise ValueError(f'采集报告 {split} 配对数与冻结计划不一致')
            reported_total += value
        if reported_total != exported:
            raise ValueError('采集报告 split_pairs 总数与导出的配对数不一致')
    protocol = report['protocol']
    if not isinstance(protocol, dict):
        raise ValueError('采集报告 protocol 字段无效')
    output_tokens = protocol.get('output_tokens')
    if type(output_tokens) is not int or output_tokens <= 0:
        raise ValueError('采集报告 protocol.output_tokens 必须为正整数')
    for spec in pairs.values():
        spec['output_tokens'] = output_tokens
    return {
        'pairs': pairs,
        'split_pairs': split_counts,
        'attempts': attempt_ids,
        'planned_attempts': planned,
        'batch_success': batch_success,
        'collection_ok': batch_success and exported == len(pairs) and not excluded,
        'output_tokens': output_tokens,
    }


def _split_expected(expected_pairs, split, rows):
    """按 split 过滤期望集合；ID-only 集合使用本 split 的实际行。"""
    if expected_pairs is None:
        return None
    if all('split' in spec for spec in expected_pairs.values()):
        return {pair_id: spec for pair_id, spec in expected_pairs.items()
                if spec['split'] == split}
    return {row['id']: expected_pairs[row['id']] for row in rows
            if row['id'] in expected_pairs}


def _normalize_expectations(expectations):
    """把 API 的期望集合规范为配对映射、采集状态和报告字段。"""
    empty = {'pairs': None, 'collection_ok': False, 'batch_success': None,
             'planned_attempts': None, 'split_pairs': None}
    if expectations is None:
        return empty
    if isinstance(expectations, dict) and 'collection_ok' in expectations \
            and isinstance(expectations.get('pairs'), dict):
        return {**empty, **expectations}
    if isinstance(expectations, dict):
        return {**empty, 'pairs': expectations, 'collection_ok': True}
    if isinstance(expectations, (set, frozenset, list, tuple)) \
            and all(isinstance(identifier, str) for identifier in expectations):
        return {**empty, 'pairs': {identifier: {} for identifier in expectations},
                'collection_ok': True}
    raise ValueError('期望集合必须为配对映射或 load_expectations 结果')


def train(rows_path, output_path, encoder_head, expectations=None):
    """读取数据、拟合候选头、选择余量并执行独立测试门禁。

    expectations 为 load_expectations 的返回值。
    没有 expectations 时只写候选头，绝不写可采用头，也绝不采用。
    输出目录必须为新目录。
    训练集或开发集没有数据时停止，且不创建输出目录。
    """
    output = Path(output_path)
    if output.exists():
        raise ValueError('输出目录必须为新目录')
    encoder = _encoder_binding(encoder_head)
    rows = validate_rows(read_rows(rows_path))
    parts = split_rows(rows)
    train_rows = [row for row in parts['train'] if _qualifies(row)]
    dev_rows = parts['dev']
    if not train_rows:
        raise ValueError('训练集没有双质量合格行')
    if not dev_rows:
        raise ValueError('开发集没有数据行')
    normalized = _normalize_expectations(expectations)
    expected_pairs = normalized['pairs']
    coverage = _coverage(rows, expected_pairs)
    head = fit(train_rows, encoder)
    head['classifier_ms'] = calibrate_classifier(parts['train'] + parts['dev'])
    margin = select_margin(head, dev_rows)
    head['margin_ms'] = margin['margin_ms']
    head['training'] = {
        'rows': len(train_rows),
        'outputs': list(OUTPUTS),
        'splits': {'train': len(parts['train']), 'dev': len(parts['dev'])},
        'qualified': {'train': len(train_rows)},
    }
    evaluations = {}
    for name in SPLITS:
        expected_subset = _split_expected(expected_pairs, name, parts[name])
        evaluations[name] = evaluate(head, parts[name], expected_subset)
        evaluations[name]['in_sample'] = name == 'train'
    test = evaluations['test']
    collection_ok = normalized['collection_ok']
    reasons = list(test['reasons'])
    if expected_pairs is None:
        reasons.append('no_frozen_plan')
    elif not collection_ok:
        reasons.append('collection_not_successful')
    if not coverage['complete']:
        reasons.append('incomplete_coverage')
    reasons = list(dict.fromkeys(reasons))
    adopt = (expected_pairs is not None and collection_ok
             and coverage['complete'] and test['recommends_adopt'])
    recommendation = {
        'adopt': adopt,
        'test_rows': test['planned'],
        'evaluated': test['evaluated'],
        'complete': test['complete'],
        'net_gain_ms': test['net_gain_ms'],
        'useful_net_gain_ms': test['useful_net_gain_ms'],
        'quality_fail': test['quality_fail'],
        'unsafe_selections': test['unsafe_selections'],
        'reasons': reasons,
    }
    report = {
        'rows': len(rows),
        'splits': {name: len(parts[name]) for name in SPLITS},
        'coverage': coverage,
        'collection': {
            'checked': expected_pairs is not None,
            'batch_success': normalized['batch_success'],
            'collection_ok': collection_ok,
            'planned_attempts': normalized['planned_attempts'],
            'split_pairs': normalized['split_pairs'],
        },
        'fit_rows': len(train_rows),
        'dev_rows': len(dev_rows),
        'dev_qualified': sum(1 for row in dev_rows if _qualifies(row)),
        'classifier_ms': head['classifier_ms'],
        'classifier_calibration': {'rows': len(parts['train']) + len(parts['dev']),
                                   'statistic': 'median'},
        'margin': margin,
        'heldout': {
            'dev': prediction_metrics(head, parts['dev']),
            'test': prediction_metrics(head, parts['test']),
        },
        'evaluations': evaluations,
        'recommendation': recommendation,
    }
    output.mkdir(parents=True, exist_ok=False)
    (output / CANDIDATE_FILE).write_text(
        json.dumps(head, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
        encoding='utf-8')
    if adopt:
        (output / HEAD_FILE).write_text(
            json.dumps(head, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
            encoding='utf-8')
    (output / REPORT_FILE).write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
        encoding='utf-8')
    return report


def main(argv=None):
    """训练命令行入口。采用失败时返回非零状态。"""
    parser = argparse.ArgumentParser(description='训练 BERT 解码收益预测头。')
    parser.add_argument('--rows', type=Path, required=True, help='JSONL 数据文件')
    parser.add_argument('--output', type=Path, required=True, help='新输出目录')
    parser.add_argument('--encoder-head', type=Path, required=True,
                        help='编码器头文件，用于绑定 SHA-256')
    parser.add_argument('--plan', type=Path, help='冻结的 plan.jsonl')
    parser.add_argument('--collection-report', type=Path,
                        help='采集工具生成的 batch/report.json')
    args = parser.parse_args(argv)
    try:
        if (args.plan is None) != (args.collection_report is None):
            raise ValueError('--plan 与 --collection-report 必须同时提供')
        expectations = None
        if args.plan is not None:
            expectations = load_expectations(args.plan, args.collection_report)
        report = train(args.rows, args.output, args.encoder_head, expectations)
    except (ImportError, ValueError) as error:
        print(f'训练失败：{error}', file=sys.stderr)
        return 2
    print(json.dumps(report['recommendation'], ensure_ascii=False, allow_nan=False))
    return 0 if report['recommendation']['adopt'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
