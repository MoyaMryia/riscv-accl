"""提交报告与成果包共用的文件列表和文件身份计算。"""
import hashlib
def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


REPORTS = (
    'SUBMISSION-REPORT.md', 'SUBMISSION-EVIDENCE.md', 'SUBMISSION-REPORT.tex',
    'SUBMISSION-REPORT.pdf', 'SUBMISSION-ZH.md', 'SUBMISSION-ZH.tex', 'SUBMISSION-ZH.pdf',
    '2026-10-14-final-default-comparison.md', '2026-10-16-ultralong-final-comparison.md',
    '2026-10-16-final-release-tcm.md', '2026-10-21-official-conversion.md',
    '2026-10-21-fixed-multi-turn-results.md', '2026-10-21-fixed-multi-turn-v2-results.md',
    '2026-10-21-2b-mtp-docstring-rule-validation.md', '2026-10-21-routing-version-clarification.md',
    '2026-10-22-long-context-natural-results.md', '2026-11-06-repeat-stability-results.md',
    '2026-11-06-long-state-results.md', '2026-11-06-official-load-results.md',
    '2026-11-07-long-prefill-profile-results.md', '2026-11-07-ablation-results.md',
    '2026-11-27-wide-fa-tail-prefix-reuse-results.md', '2026-11-28-r1-results.md',
)
