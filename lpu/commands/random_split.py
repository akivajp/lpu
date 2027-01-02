#!/usr/bin/env python

# Standard libraries
from __future__ import annotations

import argparse
import os
import random
import sys
from typing import Any

# Local libraries
from lpu.common import files
from lpu.common import logging
from lpu.common import progress
from lpu.common import text
from lpu.common.config import Config

logger = logging.getColorLogger(__name__)

def get_valid_indices(conf: Config) -> list[int]:
    #indices = set()
    indices = []
    infiles = [files.open(path,'rb') for path in conf.data.inpaths]
    infiles[0] = progress.view(infiles[0], 'loading')
    #for i, lines in enumerate(progress.view(compat.zip(*infiles), 'loading')):
    # 対訳の片側だけ行数が多い場合、警告したうえで、従来動作どおり短い側で打ち切る
    for i, raw_lines in enumerate(files.zip_lines(infiles, conf.data.inpaths)):
        if conf.data.ignore_empty:
            # Invalid UTF-8 is no reason to drop a line, since the lines are
            # written as the original bytes. It used to be dropped depending
            # on which file had it and on --quiet.
            # (行は元のバイト列のまま書き出すので、不正な UTF-8 を理由に捨て
            #  ない。以前は、どのファイルの行か、--quiet の有無で変わっていた)
            lines = map(text.to_str, raw_lines)
            if all(line.rstrip("\r\n") for line in lines):
                indices.append(i)
        else:
            indices.append(i)
    return indices

def random_split(conf: Config | dict[str, Any], **others: Any) -> bool:
    conf = Config(conf, **others)
    if not check_config(conf):
        return False

    inpaths = conf.data.inpaths
    prefixes = conf.data.prefixes
    suffixes = conf.data.suffixes
    tags = conf.data.tags
    split_sizes = conf.data.split_sizes

    for i, suffix in enumerate(suffixes):
        if suffix[0:1] == '.':
            suffixes[i] = suffix[1:]

    # Every output path, including those of --ids
    # (--ids のファイルも含めた、すべての出力先)
    outpaths = []
    for prefix, suffix in zip(prefixes, suffixes, strict=True):
        for tag in tags:
            outpaths.append(f"{prefix}{tag}.{suffix}" if suffix else f"{prefix}{tag}")
    if conf.data.ids:
        # The IDs are written with the last prefix (最後の接頭辞を付けて書き出す)
        outpaths += [f"{prefixes[-1]}{tag}.{conf.data.ids}" for tag in tags]
    realpaths = [os.path.normcase(os.path.realpath(path)) for path in outpaths]
    if len(set(realpaths)) != len(realpaths):
        # Only the last one written would be left
        # (最後に書き出したものしか残らない)
        logger.error(f"several parts would be saved into the same path: {outpaths}")
        return False

    for path in inpaths:
        files.testFile(path)
    logger.info('building sequence')
    indices = get_valid_indices(conf)
    logger.info(f'loaded: {len(indices)} lines')
    if conf.data.seed >= 0:
        random.seed(conf.data.seed)
    logger.info("randomizing sequence")
    random.shuffle(indices)
    split_indices = []
    total_size = 0
    total_factor = 0
    for i, size in enumerate(split_sizes):
        if size == '*':
            total_factor += 1
        else:
            size = float(size)
            if size < 1:
                size = int(len(indices) * size)
            # a non-positive size, warned by check_config(), takes no line
            # (正でないサイズは check_config() が警告済み。0 行として扱う)
            size = max(size, 0)
            split_sizes[i] = size
            total_size += size
    start = 0
    for size in split_sizes:
        if size == '*':
            # Never negative: that would move the start backwards and put the
            # same lines into several splits.
            # (負にしない。開始位置が戻り、同じ行が複数の分割に入ってしまう)
            size = max(0, int( float(len(indices) - total_size) / total_factor ))
        else:
            size = int(size)
        split_indices.append( set(indices[start:start+size]) )
        start += size
    split_sizes = list( map(len, split_indices) )
    for outpath in outpaths:
        files.check_not_input(outpath, inpaths)
    # check_config() が3要素の長さ一致を保証する
    for inpath, prefix, suffix in zip(inpaths, prefixes, suffixes, strict=True):
        infile = files.open(inpath, 'rb')
        outpaths = []
        for tag in tags:
            if suffix:
                outpath = f"{prefix}{tag}.{suffix}"
            else:
                outpath = f"{prefix}{tag}"
            outpaths.append(outpath)
        logger.info(f"writing lines into split files: {outpaths}")
        logger.info(f"split sizes: {split_sizes}")
        outfiles = [files.open(outpath,'wb') for outpath in outpaths]
        reader = progress.FileReader(infile, 'processing').read_byte_lines()
        #for line_index, line in enumerate(progress.view(infile, 'processing')):
        for line_index, line in enumerate(reader):
            for file_index, outfile in enumerate(outfiles):
                if line_index in split_indices[file_index]:
                    outfile.write(line)
        # An error at the last flush is ignored without an explicit close
        # (明示的に閉じないと、最後の書き出しの失敗が無視される)
        for outfile in outfiles:
            outfile.close()
    if conf.data.ids:
        for file_index, tag in enumerate(tags):
            outpath = f"{tag}.{conf.data.ids}"
            if prefix:
                outpath = prefix + outpath
            genIDs = iter(sorted(split_indices[file_index]))
            if progress:
                genIDs = progress.view(genIDs, f"Writing IDs into '{outpath}'")
            outfile = files.open(outpath, 'wt')
            for line_index in genIDs:
                # line index is zero origin, line id should be +1
                outfile.write(f"{line_index + 1}\n")
            outfile.close()
    return True

def check_config(conf: Config) -> bool:
    numInput = len(conf.data.input)
    numTags  = len(conf.data.tags)
    conf.data.inpaths = conf.data.input
    conf.data.seed        = conf.data.random_seed
    conf.data.split_sizes = conf.data.split_sizes
    if not conf.data.prefixes and not conf.data.suffixes:
        logger.warning('at least one of prefixes or suffixes should be given')
        return False
    if not conf.data.prefixes:
        conf.data.prefixes = [''] * numInput
    elif len(conf.data.prefixes) != numInput:
        msg="Number of prefixes should be same with input files (expected %d, but given %d)"
        logger.warning(msg % (numInput, len(conf.data.prefixes)))
        return False
    if not conf.data.suffixes:
        conf.data.suffixes = [''] * numInput
    elif len(conf.data.suffixes) != numInput:
        msg="Number of suffixes should be same with input files (expected %d, but given %d)"
        logger.warning(msg % (numInput, len(conf.data.suffixes)))
        return False
    if len(conf.data.split_sizes) != numTags:
        msg="Number of split sizes should be same with input files (expected %d, but given %d)"
        logger.warning(msg % (numTags, len(conf.data.split_sizes)))
        return False
    for i, size in enumerate(conf.data.split_sizes):
        if size == '*':
            pass
        else:
            try:
                n = float(size)
                conf.data.split_sizes[i] = n
            except Exception:
                msg = "string '%s' cannnot be converted to number (given invalid split sizes: %s)"
                logger.warning(msg % (size, conf.data.split_sizes))
                # 数値化できないサイズは後段の float() で確実にクラッシュ
                # するため、他の設定エラーと同様に処理を中断する
                return False
            if n <= 0:
                msg = "split size should be positive, but given negative: %s (given invalid split sizes: %s)"
                logger.warning(msg % (n, conf.data.split_sizes))
    logger.debug(conf)
    return True

def main() -> None:
    parser = argparse.ArgumentParser(
        description='Split a parallel corpus at random into several parts, '
                    'keeping the line correspondence between the sides.'
    )
    parser.add_argument('--input', '-I', help='input files', type=str, required=True, nargs='+')
    parser.add_argument('--prefixes', '-P', help='prefixes of split files (should be same number with INPUT)', type=str, default=[], nargs='+')
    parser.add_argument('--suffixes', '-S', help='suffixes of split files (should be same number with INPUT)', type=str, default=[], nargs='+')
    parser.add_argument('--tags', '-T', help='base names of split files', type=str, required=True, nargs='+')
    parser.add_argument('--split-sizes', '-s', help='size of each part: a number of lines, a fraction below 1, or * for the rest (should be same number with TAGS)', type=str, required=True, nargs='+')
    parser.add_argument('--ignore-empty', '-E', help='preventing empty lines to output', action='store_true')
    parser.add_argument('--quiet', '-q', help='hide the progress log', action='store_true')
    parser.add_argument('--debug', '-D', help='verbose mode (including debug info)', action='store_true')
    parser.add_argument('--random-seed', '-R', help='random seed', default=-1, type=int)
    parser.add_argument('--ids', metavar='SUFFIX', help='write original line numbers for each tags', default=0, nargs='?', const='ids')
    args = parser.parse_args()
    conf = Config()
    conf.update(vars(args))
    with logging.using_config(logger) as c:
        if conf.data.debug:
            c.set_debug(True)
            c.set_quiet(False)
        if conf.data.quiet:
            c.set_quiet(True)
            c.set_debug(False)
        logger.debug(conf)
        if not random_split(conf):
            # The reason has been logged by check_config()
            # (理由は check_config() が表示済み)
            sys.exit(1)

if __name__ == '__main__':
    main()

