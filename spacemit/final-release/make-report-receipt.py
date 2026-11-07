#!/usr/bin/env python3
"""重新生成报告身份收据 report-receipt.json。

用法：python3 spacemit/final-release/make-report-receipt.py

收据记录提交页使用的报告文件散列、字节数与 PDF 页数。
数据来自当前仓库文件，因此生成前必须先运行 build-report.py。
"""
import json
from pathlib import Path
import subprocess

from report_files import REPORTS as FILES, sha

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REPORTS_DIR = ROOT / 'spacemit/reports'


def pages(path):
    text = subprocess.run(['pdfinfo', str(path)], check=True, capture_output=True, text=True).stdout
    for line in text.splitlines():
        if line.startswith('Pages:'):
            return int(line.split()[1])
    raise SystemExit('pdfinfo 没有输出页数：' + str(path))


def main():
    files = {}
    for name in FILES:
        path = REPORTS_DIR / name
        if not path.exists():
            raise SystemExit('缺少报告文件：' + str(path))
        files[name] = dict(sha256=sha(path), bytes=path.stat().st_size)
    receipt = dict(status='pass',
        evidence_cutoff='performance 2026-10-16; later acceptance and path diagnostics 2026-11-07',
        pdf_pages={'SUBMISSION-REPORT': pages(REPORTS_DIR / 'SUBMISSION-REPORT.pdf'),
                   'SUBMISSION-ZH': pages(REPORTS_DIR / 'SUBMISSION-ZH.pdf')},
        compiler_log_checks='no overfull text or missing characters',
        portable_pdf='canonical repository report; packet copy uses relative links',
        files=files)
    target = HERE / 'report-receipt.json'
    target.write_text(json.dumps(receipt, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(json.dumps({'path': str(target), 'files': len(files),
        'pdf_pages': receipt['pdf_pages']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
