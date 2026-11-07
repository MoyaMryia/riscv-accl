#!/usr/bin/env bash
# 按赛题提交页的要求生成上传压缩包，每个槽位一个压缩包。
# 大小上限由 max_bytes 定义。槽位内容见 submission/PORTAL-UPLOAD.md。
set -euo pipefail
export LC_ALL=C

script=$(readlink -f "${BASH_SOURCE[0]}")
cd "$(dirname "$script")/../.."
repo=$PWD
package=$repo/final-release
output=${1:?用法：spacemit/final-release/pack-portal.sh <相对仓库根的新输出目录>}
max_bytes=$(cd "$(dirname "$script")" && python3 -c 'import portal_context; print(portal_context.MAX_UPLOAD_BYTES)')
# 目录时间取包级清单的时间，重复运行生成相同字节。
stamp=$(stat -c %Y "$package/SHA256SUMS")

output=$(realpath -m -- "$output")
case $output in
    "$repo"/*) ;;
    *) echo "输出目录必须在仓库内：$output" >&2; exit 1 ;;
esac
if [ -e "$output" ]; then
    echo "输出目录已存在，禁止覆盖：$output" >&2
    exit 1
fi
staging=$output/staging
mkdir -p "$staging"

cleanup() {
    local status=$?
    if [ "$status" -ne 0 ]; then
        rm -rf "$output"
        echo "已删除输出目录：$output" >&2
    fi
    exit "$status"
}
trap cleanup EXIT

# 相关证明材料：可运行代码、一键部署脚本、转换与量化脚本。
stage_code() {
    local dir=$1
    mkdir -p "$dir"
    cp -a "$package"/runtime "$package"/converter-source "$package"/model-materials \
        "$package"/tools "$package"/deploy.sh "$package"/deploy.py "$package"/rss-watch.py \
        "$package"/README.md "$package"/SUBMISSION-CHECKLIST.md "$dir"/
}

# 技术文档：只放三份 PDF，即转换与部署说明、性能测试报告、设计说明。
# Markdown 源文、其他报告与历史快照属于技术文档的附件，进入证据槽位。
stage_docs() {
    local dir=$1
    mkdir -p "$dir"
    cp -a "$package"/technical-docs/*.pdf "$dir"/
}

# 其他材料附件：清单、核验收据与补充归档。
# 原 r3 归档由 original-r3-archive-receipt.json 记录身份，不进入上传包。
stage_evidence() {
    local dir=$1
    mkdir -p "$dir"
    cp -a "$package"/manifest.json "$package"/reports "$dir"/
    tar cf - -C "$package" --exclude 'evidence/k1-final-20261013-r3.tar.gz' evidence |
        tar xf - -C "$dir"
}

seal() {
    local name=$1 dir=$2 source=${3:-} bytes
    find "$dir" -name '__pycache__' -type d -prune -exec rm -rf {} +
    (
        cd "$dir"
        find . -type f ! -path './SHA256SUMS' -printf '%P\0' |
            sort -z | xargs -0 sha256sum > SHA256SUMS
        find . -mindepth 1 -type l -printf '%P -> %l\n' | sort > SYMLINKS
    )
    # 清单写入会改动目录时间，最后统一目录与清单的时间。
    find "$dir" -type d -exec touch -h -d "@$stamp" {} +
    touch -h -d "@$stamp" "$dir/SHA256SUMS" "$dir/SYMLINKS"
    # 内容以包级清单为独立参照。技术文档槽位的内容来自另一个子目录，
    # 因此按声明的前缀与包内文件逐字节比较。
    if [ -n "$source" ]; then
        (cd "$dir" && find . -type f ! -path './SHA256SUMS' ! -path './SYMLINKS' -printf '%P\0' | sort -z |
            while IFS= read -r -d '' item; do
                cmp -s "$item" "$package/$source$item" ||
                    { echo "内容不同：$name/$item" >&2; exit 1; }
            done)
    else
        (cd "$dir" && sha256sum -c --quiet --ignore-missing "$package/SHA256SUMS")
    fi
    (
        cd "$dir"
        find . -type f ! -path './SHA256SUMS' ! -path './SYMLINKS' -printf '%P\n' |
            sort
    ) > "$output/packed-files.txt"
    if [ -n "$source" ]; then
        uncovered=0
    else
        awk '{print $2}' "$package/SHA256SUMS" | sort > "$output/package-files.txt"
        comm -23 "$output/packed-files.txt" "$output/package-files.txt" > "$output/uncovered.txt"
        uncovered=$(wc -l < "$output/uncovered.txt")
    fi
    rm -f "$output/packed-files.txt" "$output/package-files.txt" "$output/uncovered.txt"
    # -X 去掉额外属性，-y 保存符号链接。目录项保留，条目顺序固定。
    (
        cd "$dir"
        find . -mindepth 1 -printf "$name/%P\n" | sort
    ) > "$output/entries.txt"
    (cd "$staging" && zip -X -y -q "$output/$name.zip" -@ < "$output/entries.txt")
    rm -f "$output/entries.txt"
    bytes=$(stat -c %s "$output/$name.zip")
    printf '%-24s %12s 字节  上限 %s 字节  %6s 个文件  清单外 %s\n' \
        "$name.zip" "$bytes" "$max_bytes" "$(wc -l <"$dir/SHA256SUMS")" "$uncovered"
    if [ "$bytes" -gt "$max_bytes" ]; then
        echo "压缩包超过上限：$name.zip 为 $bytes 字节。" >&2
        exit 1
    fi
    python3 "$(dirname "$script")/portal_context.py" --archive "$output/$name.zip"
}

stage_code "$staging/code-and-scripts"
stage_docs "$staging/technical-docs"
stage_evidence "$staging/evidence"
# 代码与证据槽位保留文档上下文，并在实际暂存目录检查所有可达引用。
# 技术文档槽位只放三份 PDF，不带上下文。
for component in code-and-scripts evidence; do
    python3 "$(dirname "$script")/portal_context.py" \
        --package "$package" --destination "$staging/$component"
done
seal code-and-scripts "$staging/code-and-scripts"
seal technical-docs "$staging/technical-docs" technical-docs/
seal evidence "$staging/evidence"
rm -rf "$staging"
(cd "$output" && sha256sum ./*.zip > SHA256SUMS)
cat "$output/SHA256SUMS"
