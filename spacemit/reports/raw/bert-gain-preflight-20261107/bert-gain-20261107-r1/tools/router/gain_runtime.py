"""通过已绑定编码器执行意图分类和解码收益预测。

本模块只在显式实验模式下使用。默认 ngram 和 BERT 分类模式不经过本模块。
一次预测读取词元和 CLS 向量，同时返回分类结果和收益预测。
编码器头摘要和隐藏维度在启动时核对一次。
"""
from pathlib import Path

import bert_common
import bert_gain
import bert_runtime


def check_head_file(path, experimental):
    """核对可选用的头文件名称，返回是否为候选头。

    采用头必须是 gain-head.json。
    候选头 candidate-head.json 只在显式实验参数下允许。
    """
    name = Path(path).name
    if name == bert_gain.CANDIDATE_FILE:
        if not experimental:
            raise ValueError('candidate gain head requires --gain-experimental-candidate')
        return True
    if name != bert_gain.HEAD_FILE:
        raise ValueError('gain head must be gain-head.json or candidate-head.json')
    return False


class Client(bert_runtime.Client):
    """把 BERT 编码器、意图头和收益头组合为一个显式实验客户端。"""

    def __init__(self, head_path, encoder_path, url, timeout, model_class,
                 experimental=False):
        self.candidate = check_head_file(head_path, experimental)
        super().__init__(encoder_path, url, timeout)
        self.gain = bert_gain.load_head(head_path)
        if model_class not in bert_gain.MODELS:
            raise ValueError('gain model must be 2B or 4B')
        self.model_class = model_class
        self.name = self.gain['name']
        binding = bert_gain._encoder_binding(encoder_path)
        if self.gain['encoder']['sha256'] != binding['sha256']:
            raise ValueError('gain head encoder digest differs')
        if self.head['hidden_size'] != bert_gain.EMBEDDING_SIZE:
            raise ValueError('encoder hidden size must be 256')

    def predict(self, text, max_tokens):
        """一次编码同时返回意图和收益预测。

        text、model_class 和 max_tokens 已由请求入口检查。
        特征向量直接使用已检查的 CLS 向量，不再次检查 embedding。
        """
        selected, embedding = self.encode(text)
        result = bert_common.classify_embedding(
            self.head['weights'], self.head['bias'], embedding)
        vector = bert_gain._feature_vector(
            text, self.model_class, max_tokens, embedding)
        result.update(bert_gain.predict(self.gain, vector))
        return {**result, 'selected_token_ids': selected, 'cls_embedding': embedding}

    def decide(self, prediction, elapsed_ms):
        """选择解码路径，并把 mtp 映射为 prefix。

        分类成本取实际耗时与头校准分类成本的较大者。
        elapsed_ms 只在 bert_gain.decide 中检查一次。
        """
        decision = bert_gain.decide(self.gain, prediction, elapsed_ms)
        return {
            'route': 'prefix' if decision['route'] == 'mtp' else 'direct',
            'reason': decision['reason'],
            'cost_ms': bert_gain._classifier_cost(self.gain, elapsed_ms),
            'margin_ms': self.gain['margin_ms'],
        }
