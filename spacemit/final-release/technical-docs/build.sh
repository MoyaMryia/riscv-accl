#!/usr/bin/env bash
# 生成技术文档槽位的三份 PDF：转换与部署说明、性能测试报告、设计说明。
# 性能测试报告直接取综合报告的中文 PDF，其余两份由本目录的 LaTeX 源码编译。
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
reports=$(cd "$here/../../reports" && pwd)

for name in 01-model-conversion-and-deployment 03-design; do
    for run in 1 2; do
        (cd "$here" && xelatex -interaction=nonstopmode -halt-on-error "$name.tex" >/dev/null)
    done
    grep -qE '^!|Overfull \\hbox|Missing character' "$here/$name.log" &&
        { echo "LaTeX 输出有错误或越界：$name.log" >&2; exit 1; }
done

cp -p "$reports/SUBMISSION-ZH.pdf" "$here/02-performance-report.pdf"
rm -f "$here"/*.aux "$here"/*.log "$here"/*.out "$here"/*.toc
ls -l "$here"/*.pdf
