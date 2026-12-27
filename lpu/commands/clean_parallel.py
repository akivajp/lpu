#!/usr/bin/env python

# Standard libraries
from __future__ import annotations

import argparse
from collections.abc import Iterator
import os
import re
import unicodedata
from functools import reduce
from typing import Any

# Local libraries
from lpu.common import files
from lpu.common import logging
from lpu.common import progress
from lpu.common import text

logger = logging.getColorLogger(__name__)

# Escape table for characters that Moses/Travatar style tools use as
# field delimiters.
# Moses/Travatar 系ツールがフィールド区切りに用いる記号のエスケープ表
REPLACE_MAP = {
    '<': '-LT-',
    '>': '-GT-',
    '(': '-LRB-',
    ')': '-RRB-',
    '{': '-LCB-',
    '}': '-RCB-',
    '[': '-LSB-',
    ']': '-RSB-',
    '|': '-BAR-',
    '&': '-AMP-',
    '\t': ' ',
    unicodedata.lookup('ZERO WIDTH SPACE'): ' ',
    unicodedata.lookup('ZERO WIDTH NO-BREAK SPACE'): ' ',
}

def getLongestCommonPrefix(s1: str, s2: str) -> str:
    index = 0
    f1 = s1.split('.')
    f2 = s2.split('.')
    while True:
        if len(f1) <= index or len(f2) <= index:
            break
        if f1[index] != f2[index]:
            break
        index += 1
    return str.join('.', f1[0:index])

def getLongestCommonSuffix(s1: str, s2: str) -> str:
    return getLongestCommonPrefix(s1[::-1],s2[::-1])[::-1]

def replaceChar(c: str) -> str:
    if c in REPLACE_MAP:
        #logging.log("Replacing '%s' -> '%s'" % (c, REPLACE_MAP[c]))
        return REPLACE_MAP[c]
    else:
        return c

def normalize(line: str, escape: bool = False) -> str:
    line = unicodedata.normalize('NFKD', line)
    if escape:
        line = ''.join(map(replaceChar, line))
    line = unicodedata.normalize('NFC', line)
    line = re.sub(r'\s+', ' ', line)
    return line

def checkLength(lines: list[str], minLength: int, maxLength: int) -> bool:
    for line in lines:
        words = line.split()
        if len(words) < minLength: return False
        if len(words) > maxLength: return False
    return True

def checkRatio(lines: list[str], maxRatio: float) -> bool:
    '''check that no line has more than maxRatio times the words of another

    語数が他の行の maxRatio 倍を超える行が無いことを確認する。
    '''
    lengths = [len(line.split()) for line in lines]
    return max(lengths) <= min(lengths) * maxRatio

def getDiff(s: str, prefix: str, suffix: str) -> str:
    if len(suffix) == 0:
        return s[len(prefix):None]
    else:
        return s[len(prefix):-len(suffix)]

def decodeLines(reader: progress.FileReader) -> Iterator[str | bytes]:
    '''yield the lines of the reader, leaving the invalid ones as bytes

    Iterating over the reader itself escapes invalid UTF-8 silently, so the
    caller could not notice it.

    reader の行を返す。不正な UTF-8 の行は、バイト列のまま返す。
    reader をそのまま反復すると、不正な UTF-8 が黙ってエスケープされ、
    呼び出し側が気づけない。
    '''
    for line in reader.read_byte_lines():
        try:
            yield text.to_unicode(line)
        except UnicodeDecodeError:
            yield line

def cleanParallel(**args: Any) -> None:
    # デフォルト値は main() の argparse と同一のため、CLI 経由では動作不変。
    # .get() の None を排除し、型チェッカー上も実行時上も後段を安全にする
    srcFilePaths = args.get('srcFilePaths', [])
    #outPrefix = args.get('outfileprefix')
    outTag = args.get('outTag', '')
    minLength = args.get('min', 1)
    maxLength = args.get('max', 80)
    maxRatio = args.get('ratio', None)
    keepInvalid = args.get('keep_invalid', False)
    out_dir    = args.get('target_directory', './')

    if not os.path.isdir(out_dir):
        logger.info(f"Making directory: {out_dir}")
        os.makedirs(out_dir)

    srcBaseNames = list( map(os.path.basename, srcFilePaths) )
    commonPrefix = reduce(getLongestCommonPrefix, srcBaseNames)
    commonSuffix = reduce(getLongestCommonSuffix, srcBaseNames)
    logger.info(f"common prefix: '{commonPrefix}'")
    logger.info(f"common suffix: '{commonSuffix}'")
    outPaths = []
    for i, path in enumerate(srcFilePaths):
        if outTag[0:1] != '.':
            outTag = '.' + outTag
        if commonSuffix:
            outPath = path + outTag
            if os.path.isabs(path) and out_dir != './':
                # os.path.join() would discard out_dir for an absolute path
                # (絶対パスのままだと os.path.join() が out_dir を捨てる)
                outPath = os.path.basename(path) + outTag
        else:
            diff = getDiff(os.path.basename(path), commonPrefix, commonSuffix)
            logger.info(f"suffix {i+1}: {diff}")
            outPath = commonPrefix + outTag + diff
        outPaths.append(os.path.join(out_dir, outPath))
    if len(set(outPaths)) != len(outPaths):
        raise ValueError(f"input files would be saved into the same path: {outPaths}")
    for path in outPaths:
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    logger.info("writing cleaned corpora into: {} ...".format(str.join(' ',outPaths)))
    # Read as binary and decode each line strictly as UTF-8.
    # バイナリで読み込み、行ごとに UTF-8 として厳密にデコードする
    infiles: list[Any] = [files.open(path,'rb') for path in srcFilePaths]
    outfiles = [open(path, 'w', encoding='utf-8') for path in outPaths]
    infiles[0] = progress.view(infiles[0], header='processing')
    if isinstance(infiles[0], progress.FileReader):
        infiles[0] = decodeLines(infiles[0])
    invalidCount = 0
    # 対訳の片側だけ行数が多い場合、警告したうえで、従来動作どおり短い側で打ち切る
    for i, raw_lines in enumerate(files.zip_lines(infiles, srcFilePaths)):
        # A line with invalid UTF-8 is dropped from every file, whichever file
        # has it, so that the sides stay aligned and the output is valid.
        # (不正な UTF-8 の行は、どのファイルにあっても全ファイルから除く。
        #  行の対応を保ち、出力を正しい UTF-8 にするため)
        lines = []
        invalid = False
        for path, line in zip(srcFilePaths, raw_lines, strict=True):
            try:
                lines.append(text.to_unicode(line.strip()))
            except UnicodeDecodeError as e:
                logger.warning(f"{path}: {e} (Line {i})")
                invalid = True
                lines.append(text.to_str(line.strip()))
        if invalid:
            invalidCount += 1
            if not keepInvalid:
                continue
        if args.get('normalize', False):
            escape = args.get('escape', False)
            #lines = list( map(normalize, lines) )
            lines = [normalize(line, escape=escape) for line in lines]
        if not checkLength(lines, minLength, maxLength):
            continue
        if maxRatio is not None and not checkRatio(lines, maxRatio):
            continue
        # Outside of the try block above: a write failure (e.g. a full disk)
        # must not be taken for a broken line and skipped.
        # (上の try の外で書く。書き込みの失敗 (ディスクの空き不足など) を
        #  不正な行とみなして読み飛ばしてはならない)
        for outfile, line in zip(outfiles, lines, strict=True):
            outfile.write(line)
            outfile.write("\n")
    # Close explicitly, since an error at the last flush is otherwise ignored
    # (明示的に閉じる。そうしないと最後の書き出しの失敗が無視される)
    for outfile in outfiles:
        outfile.close()
    if invalidCount:
        if keepInvalid:
            result = r'their invalid bytes were escaped like "\xff"'
        else:
            result = 'they were dropped from every file'
        logger.warning(f"lines with invalid UTF-8: {invalidCount} ({result})")

def main() -> None:
    DEFAULT_MIN_LENGTH = 1
    DEFAULT_MAX_LENGTH = 80
    parser = argparse.ArgumentParser(description='Clean parallel corpus by length and normalize Unicode chars')
    parser.add_argument('srcFilePaths', metavar="filepath", nargs="+", type=str, help='path of file to clean')
    parser.add_argument('outTag', metavar="output_tag", type=str, help='tag added in name of file to save')
    parser.add_argument('--min', default=DEFAULT_MIN_LENGTH, type=int, help='minimum #words per line (default: %(default)s)')
    parser.add_argument('--max', default=DEFAULT_MAX_LENGTH, type=int, help='maximum #words per line (default: %(default)s)')
    parser.add_argument('--ratio', default=None, type=float, help='upper bound of maximal ratio of #words between each 2 lines (default: no limit)')
    parser.add_argument('--target-directory', '-D', default='./', type=str, help='directory to save the cleaned texts (default: %(default)s)')
    parser.add_argument('--escape', action='store_true', help='escape special characters, together with --normalize (default: %(default)s)')
    parser.add_argument('--normalize', action='store_true', help='perform unicode normalization (default: %(default)s)')
    parser.add_argument('--keep-invalid', action='store_true', help='keep the lines with invalid UTF-8, with the invalid bytes escaped like "\\xff", instead of dropping them (default: %(default)s)')
    #parsed = parser.parse_args(args)
    parsed = parser.parse_args()
    logger.debug(parsed)
    cleanParallel(**vars(parsed))

if __name__ == '__main__':
    main()

