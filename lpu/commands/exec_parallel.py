#!/usr/bin/env python

# Standard libraries
from __future__ import annotations

import argparse
import io
import json
import math
import multiprocessing
import os
import platform
import subprocess
import sys
import time
from typing import Any

# Local libraries
from lpu.common import files
from lpu.common import progress
from lpu.common import logging
from lpu.common.config import Config

logger = logging.getColorLogger(__name__)

numCPUs = multiprocessing.cpu_count()
SLEEP_DURATION = 1.0
COMPARE_SIZE = 1024 ** 2

def getCurrentWorkerID() -> str:
    '''return an identifier unique to this host and process

    0.2.x used os.uname(), which does not exist on Windows.

    ホストとプロセスに対して一意な識別子を返す。
    0.2.x は Windows に存在しない os.uname() を使っていた。
    '''
    return f"{platform.node()}:{os.getpid()}"

def report(filepath: str, message: str) -> bool:
    if os.path.exists(filepath):
        logger.info(f'Exists file or directory: {filepath}')
        return False
    else:
        logger.info(f'Reporting into file: {filepath}')
        with open(filepath, 'w', encoding='utf-8') as fobj:
            fobj.write(message)
        return True

# files.FileType は type[io.IOBase] の変数エイリアスであり型注釈には
# 使えないため、実利用時の型 (open() が返すファイルオブジェクト) を使う
def remove(f: str | io.TextIOWrapper | io.BufferedRandom) -> None:
    if type(f) == str:
        logger.info(f'Removing file: {f}')
        os.remove(f)
    elif isinstance(f, files.FileType):
        logger.info(f'Removing file: {f.name}')
        f.close()
        os.remove(f.name)

def checkFile(filepath: str) -> bool:
    if os.path.exists(filepath):
        logger.info(f'File already exists: {filepath}')
        return True
    else:
        return False

#def checkStage(tmpdir, basename, stage):
#def checkPhase(tmpdir, phase):
def checkPhase(conf: Config, phase: str) -> str:
    tmpdir = conf.data.tmpdir
#    if checkFile('%s/__INIT__.%s.%s' % (tmpdir,stage,basename)):
    if checkFile(f'{tmpdir}/report.{phase}.begin'):
        return 'started'
#    elif checkFile('%s/__DONE__.%s.%s' % (tmpdir,stage,basename)):
    elif checkFile(f'{tmpdir}/report.{phase}.done'):
        return 'finished'
    else:
        return 'none'

def getPhaseCharge(conf: Config, phase: str) -> str:
    tmpdir = conf.data.tmpdir
    #basename = conf.data.basename
    #path = '%(tmpdir)s/__INIT__.%(stage)s.%(basename)s' % locals()
    path = '{tmpdir}/report.{phase}.begin'.format(**locals())
    #return open(path, 'r').read()
    with open(path, encoding='utf-8') as fobj_charge:
        chargeID = fobj_charge.read()
    return chargeID

def checkPhaseCharge(conf: Config, phase: str) -> bool:
    if getPhaseCharge(conf,phase) != getCurrentWorkerID():
        logger.warning(f'Failed to confirm the responsible process of the phase: "{phase}"')
        return False
    return True

def reportInit(conf: Config, phase: str) -> bool:
    tmpdir = conf.data.tmpdir
    #basename = conf.data.basename
    #path = '%(tmpdir)s/__INIT__.%(stage)s.%(basename)s' % locals()
    path = '{tmpdir}/report.{phase}.begin'.format(**locals())
    #if not report(path, conf.data.hostproc):
    if not report(path, getCurrentWorkerID()):
        return False
    logger.info(f'Waiting {conf.data.interval} second to confirm the responsible process of the phase')
    try:
        time.sleep(conf.data.interval)
    except BaseException:
        releasePhase(conf, phase)
        raise
    return checkPhaseCharge(conf, phase)

def reportDone(conf: Config, phase: str) -> bool:
    tmpdir = conf.data.tmpdir
    #basename = conf.data.basename
    #return report('%(tmpdir)s/__DONE__.%(stage)s.%(basename)s'%locals(), conf.data.hostproc)
    return report('{tmpdir}/report.{phase}.done'.format(**locals()), getCurrentWorkerID())

def releasePhase(conf: Config, phase: str) -> None:
    '''withdraw the begin report of a phase that this process could not finish

    A begin report without a done report makes every later run wait for a
    worker that no longer exists.

    このプロセスが完了できなかったフェーズの開始報告を取り下げる。
    完了報告の無い開始報告が残ると、以後の実行は、もう存在しない
    ワーカーを待ち続けてしまう。
    '''
    path = f'{conf.data.tmpdir}/report.{phase}.begin'
    if os.path.exists(path) and getPhaseCharge(conf, phase) == getCurrentWorkerID():
        failed = f'{conf.data.tmpdir}/report.{phase}.failed'
        if os.path.exists(failed):
            remove(failed)
        remove(path)

def reportFailure(conf: Config, phase: str, status: int) -> None:
    '''leave the exit status of a failed command in the working directory

    The other workers and later runs do not start this command again, so they
    could not notice the failure otherwise.

    失敗したコマンドの終了コードを作業ディレクトリに残す。
    ほかのワーカーや後の実行は、このコマンドを実行し直さないため、
    記録が無いと失敗に気づけない。
    '''
    path = f'{conf.data.tmpdir}/report.{phase}.failed'
    with open(path, 'w', encoding='utf-8') as fobj:
        fobj.write(str(status))

def countFailures(conf: Config) -> int:
    '''return the number of chunks whose command failed

    コマンドが失敗した分割の数を返す。
    '''
    numChunks = conf.data.numChunks
    digits = len(str(numChunks))
    return sum(
        os.path.exists(f"{conf.data.tmpdir}/report.cmd.{int2str(number, digits)}.failed")
        for number in range(1, numChunks+1))

def planSplit(conf: Config, lineCount: int) -> tuple[int, int]:
    '''return the number of lines per chunk, and the number of chunks

    1つの分割あたりの行数と、分割の数を返す。
    '''
    splitSize = conf.get('splitSize', None)
    if not splitSize:
        numChunks = conf.get('numChunks', conf.data.threads)
        splitSize = math.ceil(float(lineCount) / numChunks)
    return splitSize, math.ceil(float(lineCount) / splitSize)

def hasSameInput(conf: Config, numChunks: int) -> bool:
    '''compare the current input with the chunks made from the previous one

    現在の入力を、前回の入力から作った分割と比べる。
    '''
    prefix = getSplitPrefix(conf)
    digits = len(str(numChunks))
    with open(conf.data.inPath, 'rb') as inFile:
        for number in range(1, numChunks+1):
            with open(f'{prefix}.{int2str(number, digits)}.in', 'rb') as chunk:
                while True:
                    data = chunk.read(COMPARE_SIZE)
                    if not data:
                        break
                    if inFile.read(len(data)) != data:
                        return False
        return not inFile.read(1)

def prepareRetry(conf: Config) -> bool:
    '''make the failed chunks of the previous run be processed again

    Returns False, leaving everything as it is, unless the results of the
    other chunks are certain to be those of the same input, command and split.

    前回の実行で失敗した分割を、処理し直せる状態に戻す。
    ほかの分割の結果が、同じ入力・コマンド・分割によるものだと確認できない
    ときは、何も変えずに False を返す。
    '''
    tmpdir = conf.data.tmpdir
    def refuse(reason: str) -> bool:
        logger.error(
            f"Cannot retry the failed chunks: {reason}. "
            f"To start over, remove the working directory: {tmpdir}")
        return False
    def isReported(phase: str, state: str) -> bool:
        return os.path.exists(f'{tmpdir}/report.{phase}.{state}')
    def isUnfinished(phase: str) -> bool:
        return isReported(phase, 'begin') and not isReported(phase, 'done')

    if isUnfinished('split'):
        return refuse("another worker is splitting the input, or was killed")
    if not isReported('split', 'done'):
        # Nothing has been processed yet (まだ何も処理されていない)
        return True
    try:
        with open(f'{tmpdir}/config.json', encoding='utf-8') as fobj:
            saved = json.load(fobj)
        lineCount, numChunks = saved['lineCount'], saved['numChunks']
        if lineCount and planSplit(conf, lineCount) != (saved['splitSize'], numChunks):
            return refuse(
                "the input would be split differently from the previous run "
                f"(--splitsize {saved['splitSize']} gives the same split)")
        if not hasSameInput(conf, numChunks):
            return refuse("the input is different from that of the previous run")
        conf.data.inputCompared = True
    except (OSError, ValueError, KeyError) as e:
        return refuse(f"the previous run or the input cannot be read ({e!r})")

    digits = len(str(numChunks))
    phases = [f'cmd.{int2str(number, digits)}' for number in range(1, numChunks+1)]
    failed = [phase for phase in phases if isReported(phase, 'failed')]
    for phase in phases:
        # The failed chunks are processed again, so their command may differ
        # (失敗した分割は処理し直すので、コマンドが前回と違ってもよい)
        if phase in failed or not isReported(phase, 'begin'):
            continue
        try:
            with open(f'{tmpdir}/report.{phase}.command', encoding='utf-8') as fobj:
                command = json.load(fobj)
        except (OSError, ValueError):
            return refuse(f"the command of a finished chunk is unknown: {phase}")
        if command != conf.data.command:
            return refuse(f"the command is different from that of a finished chunk: {command}")
    if not failed:
        logger.info('There are no failed chunks')
        return True
    if any(map(isUnfinished, [*phases, 'concat'])):
        return refuse("another worker is still running, or was killed")
    logger.info(f"Retrying the failed chunks: {len(failed)} / {numChunks}")
    # The begin report comes first and the failure last, so that the chunk is
    # still known to have failed if this is interrupted halfway.
    # (途中で中断されても失敗した分割だと分かるように、開始報告を最初に、
    #  失敗の記録を最後に消す)
    for phase in ['concat', *failed]:
        for state in ['begin', 'done', 'failed']:
            if isReported(phase, state):
                remove(f'{tmpdir}/report.{phase}.{state}')
    return True

def findOtherCommand(conf: Config, numChunks: int) -> str | None:
    '''return the command of a finished chunk if it is not the current one

    完了した分割のうち、現在と違うコマンドで処理したものがあれば、その
    コマンドを返す。
    '''
    tmpdir = conf.data.tmpdir
    digits = len(str(numChunks))
    for number in range(1, numChunks+1):
        phase = f'cmd.{int2str(number, digits)}'
        if not os.path.exists(f'{tmpdir}/report.{phase}.done'):
            continue
        try:
            with open(f'{tmpdir}/report.{phase}.command', encoding='utf-8') as fobj:
                command = json.load(fobj)
        except (OSError, ValueError):
            # Made by an earlier version (以前の版で作られたもの)
            continue
        if command != conf.data.command:
            return str(command)
    return None

def lacksOutput(conf: Config) -> bool:
    '''check if the previous run has finished without writing this output

    False while the work is still in progress: the worker in charge of the
    concatenation writes the output then.

    前回の実行が最後まで終わっていて、今回の出力先にはまだ書かれて
    いないかを調べる。処理の途中であれば、結合を担当するワーカーが
    出力を書くので False を返す。
    '''
    tmpdir, outPath = conf.data.tmpdir, conf.data.outPath
    for phase in ['split', 'concat']:
        if not os.path.exists(f'{tmpdir}/report.{phase}.done'):
            return False
    # /dev/stdout is also a regular file when it is redirected into a file
    # (/dev/stdout も、ファイルにリダイレクトされていると通常のファイルになる)
    if outPath.startswith('/dev/') or not os.path.isfile(outPath):
        return True
    with open(f'{tmpdir}/config.json', encoding='utf-8') as fobj:
        return bool(json.load(fobj).get('outPath', outPath) != outPath)

def canJoinAgain(conf: Config) -> bool:
    '''check if the previous results are those of the same input and command

    Otherwise the results of something else would be written as if they were
    those of this run.

    前回の結果が、同じ入力とコマンドによるものかを調べる。違うまま結合
    すると、別の結果を今回の結果として書き出してしまう。
    '''
    reason = ''
    try:
        with open(f'{conf.data.tmpdir}/config.json', encoding='utf-8') as fobj:
            numChunks = json.load(fobj)['numChunks']
        command = findOtherCommand(conf, numChunks)
        if command is not None:
            reason = f"the command was: {command}"
        elif not conf.get('inputCompared', False) and not hasSameInput(conf, numChunks):
            # --retry-failed has already read the input, perhaps from a pipe
            # (--retry-failed は入力を読み終えている。パイプなら二度は読めない)
            reason = "the input is different from that of the previous run"
    except (OSError, ValueError, KeyError) as e:
        reason = f"the previous run or the input cannot be read ({e!r})"
    if reason:
        logger.error(
            f"Cannot write the output from the results of the previous run: {reason}. "
            f"To start over, remove the working directory: {conf.data.tmpdir}")
        return False
    conf.data.inputCompared = True
    return True

def warnIfChanged(conf: Config) -> None:
    '''warn when the results to be reused may be those of something else

    Only cheap checks are made here, since this also runs for every worker
    that joins a run in progress. They are skipped for an input that is not a
    regular file, which can be read only once; the warning says so.

    再利用する結果が、別の入力やコマンドのものかもしれないときに警告する。
    実行中の処理に加わるワーカーでも毎回動くので、軽い確認だけを行う。
    通常のファイルでない入力は、一度しか読めないため調べず、そのことを
    警告で伝える。
    '''
    tmpdir = conf.data.tmpdir
    prefix = getSplitPrefix(conf)
    numChunks = conf.data.numChunks
    digits = len(str(numChunks))
    names = [int2str(number, digits) for number in range(1, numChunks+1)]
    changes: list[str] = []
    try:
        if os.path.isfile(conf.data.inPath):
            size = sum(os.path.getsize(f'{prefix}.{name}.in') for name in names)
            if os.path.getsize(conf.data.inPath) != size:
                changes.append('the input is different')
            elif os.path.getmtime(conf.data.inPath) > os.path.getmtime(f'{tmpdir}/config.json'):
                changes.append('the input was modified later')
        elif not conf.get('inputCompared', False):
            changes.append('the input is not a regular file and was not compared')
    except OSError as e:
        logger.debug(f"The input could not be compared: {e!r}")
    command = findOtherCommand(conf, numChunks)
    if command is not None:
        changes.append(f'the command was: {command}')
    if changes:
        logger.warning(
            "The results of the previous run are used, although "
            f"{' and '.join(changes)}. "
            f"To start over, remove the working directory: {tmpdir}")

def waitPhaseDone(conf: Config, phase: str) -> bool:
    tmpdir = conf.data.tmpdir
    #basename = conf.data.basename
    #return waitFile('%(tmpdir)s/__DONE__.%(stage)s.%(basename)s'%locals())
    #return wait_file('%(tmpdir)s/report.%(phase)s.done' % locals())
    return files.wait_file('{tmpdir}/report.{phase}.done'.format(**locals()))

def getInBuffer(conf: Config) -> io.BufferedRandom:
    #bufname = '%s/__BUFFER__%s' % (tmpdir,hostproc)
    #bufname = '%(tmpdir)s/__BUFFER__%(hostproc)s' % conf
    # Config は ** 展開 (keys()) を持たないため、直接参照する
    bufname = f"{conf['tmpdir']}/tmp.buffer"
    #progCounter = progress.ProgressCounter(1, "buffering", force=True)
    # The lines are handled as bytes, since the command must receive exactly
    # what the input has, whatever its encoding and line endings are.
    # (コマンドには入力をそのまま渡すべきなので、文字コードや改行コードに
    #  依存しないよう、行はバイト列のまま扱う)
    with open(conf.data.inPath, 'rb') as inFile:
        inbuf = open(bufname, 'w+b')
        logger.info(f"Buffering into file: \"{inbuf.name}\"")
        lineCount = 0
        for line in progress.FileReader(inFile, 'buffering').read_byte_lines():
            lineCount += 1
            inbuf.write(line)
    conf.data.lineCount = lineCount
    #progCounter.flush()
    logger.info(f"Lines: {lineCount}")
    inbuf.seek(0)
    return inbuf

def int2str(number: int, digits: int, suppress: str = '0') -> str:
    strNumber = str(number)
    lenNumber = len(strNumber)
    return suppress*(digits-lenNumber) + strNumber

def getSplitPrefix(conf: Config) -> str:
    #return "%(tmpdir)s/%(basename)s" % conf
    # Config は ** 展開 (keys()) を持たないため、直接参照する
    return f"{conf['tmpdir']}/split"

def splitFile(conf: Config) -> bool | None:
    configFile = f"{conf.data.tmpdir}/config.json"
    if not reportInit(conf, 'split'):
        waitPhaseDone(conf, 'split')
        logger.debug(conf)
        logger.info(f"Updating the configuration with: {configFile}")
        with open(configFile, encoding='utf-8') as fobj:
            strConfig = fobj.read()
        conf.load_json(strConfig, False)
        # The actual number of chunks can be smaller than --chunks, so the
        # saved one takes priority.
        # (実際の分割数は --chunks より少ないことがあるため、保存された値を
        #  優先する)
        conf.data.numChunks = json.loads(strConfig)['numChunks']
        logger.debug(conf)
        warnIfChanged(conf)
        return True
    try:
        return splitIntoChunks(conf, configFile)
    except BaseException:
        releasePhase(conf, 'split')
        raise

def saveConfig(conf: Config, configFile: str) -> None:
    logger.info(f'Saving configuration into: {configFile}')
    with open(configFile, 'w', encoding='utf-8') as fobj:
        fobj.write(conf.to_json(indent=4))

def splitIntoChunks(conf: Config, configFile: str) -> bool | None:
    #threads = conf.require('threads')
    inbuf = getInBuffer(conf)
    lineCount = conf.data.lineCount
    if lineCount == 0:
        logger.info('Nothing to do')
        # runWorkers / concatFiles が参照するため、分割が無いことを記録する
        conf.data.numChunks = 0
        remove(inbuf)
        saveConfig(conf, configFile)
        reportDone(conf, 'split')
        return None
    #prefix = getPrefix(conf)
    #strSplitPrefix = conf.data.tmpdir + "/split"
    prefix = getSplitPrefix(conf)
    splitSize, numChunks = planSplit(conf, lineCount)
    logger.info(f'Split size: {splitSize}')
    conf.data.splitSize = splitSize
    conf.data.numChunks = numChunks
    #digits = conf.data.digits = len(str(splitCount))
    digits = conf.data.digits = len(str(numChunks))
    logger.info(f'Splitting into: "{prefix}.*"')
    #progCounter = progress.ProgressCounter(1, "splitting", force=True, maxCount=lineCount)
    progInbuf = progress.FileReader(inbuf, "splitting")
    with inbuf:
        for fileNumber in range(1, numChunks+1):
            path = "{}.{}.in".format(prefix, int2str(fileNumber,digits,'0'))
            with open(path,'wb') as outFile:
                for _ in range(0, splitSize):
                    line = progInbuf.read_byte_line()
                    #line = inbuf.readline()
                    if line:
                        outFile.write(line)
                    else:
                        break
    progInbuf.close()
    #progCounter.flush()
    logger.info('Finished to split')
    remove(inbuf)
    saveConfig(conf, configFile)
    reportDone(conf, 'split')
    return True

#def getFileNumberDigits(conf):
#    MAX_DIGITS=20
#    #prefix = getPrefix(conf)
#    for digits in range(1, MAX_DIGITS+1):
#        path = "%s.%s.in" % (prefix,int2str(1, digits, '0'))
#        if os.path.exists(path):
#            return digits
#    logging.alert("Failed to get file number digits")

def waitAvailableWorker(
        conf: Config, workers: list[list[Any]], flush: bool = False
) -> None:
    threads = min(conf.data.threads, numCPUs)
    if flush:
        threads = 1
    if len(workers) == 0:
        return
    while True:
        for i, (proc,phase) in enumerate(workers):
            if proc.poll() != None:
                conf.data.processed += 1
                if proc.returncode != 0:
                    logger.warning(f'Command exited with status {proc.returncode}: {phase}')
                    reportFailure(conf, phase, proc.returncode)
                reportDone(conf,phase)
                workers.pop(i)
                break
        else:
            time.sleep(conf.data.interval)
        if len(workers) < threads:
            break
    processed = conf.data.processed
    numChunks = conf.data.numChunks
    ratio = float(processed) / numChunks
    strTemplate = "Processed files: %s / %s (%2.2f%%), Active processes: %s / %s"
    strMessage = strTemplate % (processed,numChunks,ratio*100,len(workers),threads)
    logger.info(strMessage)

def runWorkers(conf: Config) -> None:
    #fileNumber = 1
    #prefix = getPrefix(conf)
    prefix = getSplitPrefix(conf)
    #digits = getFileNumberDigits(conf)
    numChunks = conf.data.numChunks
    conf.data.digits = len(str(numChunks))
    #threads = min(conf.data.threads,numCPUs)
    workers: list[list[Any]] = []
    try:
        startWorkers(conf, prefix, workers)
        waitAvailableWorker(conf, workers, flush=True)
    except BaseException:
        # Interrupted: the unfinished chunks must be processed again by the
        # next run instead of being skipped with a partial output.
        # (中断された場合、未完了の部分は次の実行で処理し直す必要がある。
        #  途中までの出力のまま飛ばされてはならない)
        for proc, phase in workers:
            proc.terminate()
            proc.wait()
            releasePhase(conf, phase)
        raise

def startWorkers(conf: Config, prefix: str, workers: list[list[Any]]) -> None:
    numChunks = conf.data.numChunks
    digits = conf.data.digits
    conf.data.processed = 0
    for fileNumber in range(1, numChunks+1):
        strFileNumber = int2str(fileNumber, digits, '0')
        strPhase = f'cmd.{strFileNumber}'
        inPath = f"{prefix}.{strFileNumber}.in"
        outPath = f"{prefix}.{strFileNumber}.out"
        waitAvailableWorker(conf, workers)
        if not reportInit(conf, strPhase):
            logger.info(f"Skipping processing: {inPath}")
            #if checkPhase(conf.data.tmpdir, strPhase) == 'finished':
            if checkPhase(conf, strPhase) == 'finished':
                conf.data.processed += 1
            continue
        # The files are connected here rather than by "cat in | command > out"
        # in the shell. Without cat (as on Windows) the output file was never
        # created, and concatFiles() waited for it forever.
        # (シェルの "cat 入力 | コマンド > 出力" ではなく、ここで入出力を
        #  つなぐ。cat の無い環境 (Windows など) では出力ファイルが作られず、
        #  concatFiles() が永久に待ち続けていた)
        try:
            # For --retry-failed: a later run may be given another command
            # (--retry-failed のための記録。後の実行ではコマンドが変わりうる)
            with open(f'{conf.data.tmpdir}/report.{strPhase}.command', 'w', encoding='utf-8') as fobj:
                json.dump(conf.data.command, fobj)
            with open(inPath, 'rb') as chunkIn, open(outPath, 'wb') as chunkOut:
                proc = subprocess.Popen(conf.data.command, shell=True, stdin=chunkIn, stdout=chunkOut)
        except BaseException:
            releasePhase(conf, strPhase)
            raise
        workers.append([proc,strPhase])
        logger.info(f'Executing: {conf.data.command} < "{inPath}" > "{outPath}"')
        #logging.debug(p)
        #reportInit(conf, 'cmd.%s' % strFileNumber)
        fileNumber += 1

# reportInit が False のとき return True、正常終了時は値を返さないため
def concatFiles(conf: Config) -> bool | None:
    if not reportInit(conf, 'concat'):
        waitPhaseDone(conf, 'concat')
        chargeID = getPhaseCharge(conf, 'concat')
        logger.info(f"Finalizing (concatenation) process is running: {chargeID}")
        return True
    try:
        concatChunks(conf)
    except BaseException:
        releasePhase(conf, 'concat')
        raise
    return None

def concatChunks(conf: Config) -> None:
    prefix = getSplitPrefix(conf)
    numChunks = conf.data.numChunks
    lineCount = conf.data.lineCount
    digits = conf.data.digits = len(str(numChunks))
    #outPath = "%s.out" % (prefix)
    outPath = conf.data.outPath
    conf.data.processed = 0
    #progCounter = progress.ProgressCounter(1, "concat", force=True, maxCount=lineCount)
    progCounter = progress.SpeedCounter(header="concat", max_count=lineCount)
    for fileNumber in range(1, numChunks+1):
        strFileNumber = int2str(fileNumber, digits, '0')
        # The output file exists as soon as the command starts, so wait for
        # the report of its end; another worker may still be writing.
        # (出力ファイルはコマンドの開始時点で作られるため、完了報告の方を
        #  待つ。ほかのワーカーがまだ書き込んでいることがある)
        waitPhaseDone(conf, f'cmd.{strFileNumber}')
        conf.data.processed += 1
    logger.info(f'Concatenating: "{prefix}.*" -> "{outPath}"')
    with open(outPath, 'wb') as outFile:
        for fileNumber in range(1, numChunks+1):
            strFileNumber = int2str(fileNumber, digits, '0')
            inPath = f"{prefix}.{strFileNumber}.out"
            with open(inPath, 'rb') as inFile:
                for line in inFile:
                    outFile.write(line)
                    progCounter.add(1, view=True)
    progCounter.reset()
    reportDone(conf, 'concat')

def checkConfig(conf: Config) -> bool:
    conf.setdefault('inPath',  '/dev/stdin')
    conf.data.inPath = os.path.abspath(conf.data.inPath)
    conf.setdefault('outPath', '/dev/stdout')
    conf.data.outPath = os.path.abspath(conf.data.outPath)
    #conf.setdefault('splitSize', None)
    conf.setdefault('interval', SLEEP_DURATION)
    conf.setdefault('threads', numCPUs)
    #conf.setdefault('numChunks', conf.data.threads)
    # 0 も検証対象にするため、真偽値ではなく None との比較で判定する
    if conf.get('numChunks', None) is not None:
        if conf.data.numChunks <= 0:
            strTemplate = "--chunks (number of splitted files) should be positive integer: %s"
            strMessage = strTemplate % (conf.data.numChunks)
            logger.error(strMessage)
            # 続行すると分割サイズの計算で ZeroDivisionError になるため中断する
            return False
    for key, option in [('splitSize', '--splitsize'), ('threads', '--threads')]:
        value = conf.get(key, None)
        if value is not None and value <= 0:
            logger.error(f"{option} should be positive integer: {value}")
            return False
    #conf.setdefault('basename', os.path.basename(conf.data.inPath))
    conf.setdefault('basename', os.path.basename(conf.data.outPath))
    conf.setdefault('tmpdir', f'./tmp-{conf.data.basename}')
    conf.data.tmpdir = os.path.abspath(conf.data.tmpdir)
    #if conf.data.threads > numCPUs:
    #    strTemplate = "Number of worker processes is limited to number of available threads: %s -> %s"
    #    strMessage = strTemplate % (conf.data.threads, numCPUs)
    #    logging.warn(strMessage)
    #    conf.data.threads = numCPUs
    return True

def execParallel(conf: Config | dict[str, Any] | None = None,
                 **others: Any) -> bool:
    '''run the command on every chunk and join the outputs

    Returns False for a wrong configuration, or when the command failed on
    any chunk. The outputs are joined even in the latter case.

    分割ごとにコマンドを実行し、出力を結合する。
    設定の誤りか、いずれかの分割でコマンドが失敗したときに False を返す。
    後者の場合も、出力の結合は行う。
    '''
    conf = Config(conf, **others)
    if not checkConfig(conf):
        return False
    logger.debug(conf)
    #hostproc = conf.data.hostproc = getHostProcID()
    workerID = getCurrentWorkerID()
    if conf.get('retryFailed', False) and not prepareRetry(conf):
        return False
    files.safeMakeDirs(conf.data.tmpdir)
    logger.info(f"Worker ID (Host+Proc): \"{workerID}\"")
    joinAgain = lacksOutput(conf)
    if joinAgain and not canJoinAgain(conf):
        return False
    splitFile(conf)
    runWorkers(conf)
    if joinAgain:
        concatChunks(conf)
    else:
        concatFiles(conf)
    failures = countFailures(conf)
    if failures:
        logger.error(
            f"The command failed on {failures} of {conf.data.numChunks} chunks. "
            "To run it again only on them, add --retry-failed. "
            f"To start over, remove the working directory: {conf.data.tmpdir}")
        return False
    return True

def cmdExecParallel(args: list[str]) -> None:
    parser = argparse.ArgumentParser(description='Execute command in multiple processes by splitting the target file')
    #parser.add_argument('inFile', type=str, help='input file name for execution')
    #parser.add_argument('outFile', type=str, help='output file name for execution')
    parser.add_argument('command', type=str, help='command line string for execution, reading a part of the input from stdin and writing its result to stdout')
    parser.add_argument('--input',  '-I', dest='inPath', type=str, default='/dev/stdin',  help='path to input file for execution (default: /dev/stdin)')
    parser.add_argument('--output', '-O', dest='outPath', type=str, default='/dev/stdout', help='path to output file for execution (default: /dev/stdout)')
    #parser.add_argument('--digitsize', '-d', type=int, default=6, help='assign the number of digits in suffix of splitted files')
    parser.add_argument('--splitsize', '-s', dest='splitSize', type=int, default=None, help='assign the size (number of lines) of each split file')
    parser.add_argument('--chunks', '-c', dest='numChunks', type=int, default=None, help='assign the number of split files (default: same as --threads parameter)')
    parser.add_argument('--threads', '-n', type=int, default=None, help=f'assign the maximum number of worker processes (default: {numCPUs} in your computer)')
    #parser.add_argument('--tmpdir', '-t', type=str, default='./tmp', help='assign the path of working directory')
    parser.add_argument('--tmpdir', '-t', type=str, default=None, help='assign the path of working directory (default: "./tmp-[basename]")')
    parser.add_argument('--verbose', '-v', action='store_true', help='verbosely print progressive messages')
    parser.add_argument('--interval', '-i', type=float, default=SLEEP_DURATION, help='sleep time duration for each confirmation (default: %(default)s)')
    parser.add_argument('--retry-failed', dest='retryFailed', action='store_true', help='run the command again on the parts where it failed in the previous run, and join the outputs again; stops with an error if the input, the split, or the command of the other parts is different')
    parsed = parser.parse_args(args)
    #conf = Config(vars(parsed))
    conf = Config()
    conf.update(vars(parsed))
    logger.debug(conf)
    #execParallel(**vars(parsed))
    if not execParallel(conf):
        sys.exit(1)

def main() -> None:
    cmdExecParallel(sys.argv[1:])

if __name__ == '__main__':
    main()

