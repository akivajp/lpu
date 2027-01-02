
'''Tests for the command line entry points

Each command is invoked in a subprocess through its main() function, so
that the tests work both from an installed package and from an uncompiled
source checkout.

コマンドラインのエントリポイントのテスト。
インストール済みパッケージでも未コンパイルのソースツリーでも動くよう、
各コマンドを main() 経由で別プロセスとして起動する。
'''

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import ClassVar

import pytest

from conftest import requires_smt
from conftest import requires_trans_models

from lpu.commands import random_split
from lpu.commands.clean_parallel import cleanParallel


def run_command(module, args, cwd=None, input_bytes=None, entry='main'):
    '''Invoke a command module's entry function in a subprocess

    コマンドモジュールのエントリ関数を別プロセスで起動する。

    Args:
        module: Module path, e.g. "lpu.commands.abspath". モジュールパス。
        args: Command line arguments. コマンドライン引数。
        cwd: Working directory. 作業ディレクトリ。
        input_bytes: Data to feed to stdin. 標準入力に渡すデータ。
        entry: Name of the entry function. エントリ関数名。

    Returns:
        The CompletedProcess. 実行結果。
    '''
    code = (
        'import sys;'
        'sys.argv = [{!r}] + sys.argv[1:];'
        'from {} import {};'
        '{}()'.format(module.rsplit('.', 1)[-1], module, entry, entry)
    )
    kwargs = {}
    # When pytest-cov (--cov) is measuring this process, make the child
    # measure itself too: point its auto-measurement hook at the coverage
    # config and pin the data file to the repository root, regardless of
    # the child's cwd. The config's parallel = true keeps the data files
    # distinct until pytest-cov combines them.
    # (pytest-cov (--cov) 計測中は子プロセスも自身を計測させる。自動計測
    #  フック用の設定ファイルを指し、データファイルを子の cwd にかかわらず
    #  リポジトリルートに固定する。設定の parallel = true により
    #  combine まで各データファイルが分離保存される。)
    if _cov_active():
        repo_root = Path(__file__).resolve().parent.parent
        kwargs['env'] = {
            **os.environ,
            'COVERAGE_PROCESS_START': str(repo_root / 'pyproject.toml'),
            'COVERAGE_FILE': str(repo_root / '.coverage'),
        }
    return subprocess.run(
        [sys.executable, '-c', code, *args],
        cwd=cwd, input=input_bytes, capture_output=True, **kwargs,
    )


def _cov_active():
    '''Report whether coverage measurement is running in this process

    自プロセスでカバレッジ計測が有効かどうかを返す (pytest-cov が --cov
    付きで起動している場合のみ真)。
    '''
    try:
        import coverage
    except ImportError:
        return False
    return coverage.Coverage.current() is not None


# Commands that need no compiled extension / コンパイル拡張が不要なコマンド
PURE_COMMANDS = [
    'lpu.commands.abspath',
    'lpu.commands.clean_parallel',
    'lpu.commands.dialog',
    'lpu.commands.exec_parallel',
    'lpu.commands.guess_langcode',
    'lpu.commands.progress',
    'lpu.commands.random_split',
    'lpu.commands.wait_files',
]

# Phrase/rule table tools, registered as entry points in 0.3.0
# 0.3.0 で entry point に登録したフレーズ/ルールテーブル操作ツール
TRANS_MODELS_COMMANDS = [
    'lpu.smt.trans_models.convert_extract',
    'lpu.smt.trans_models.filter',
    'lpu.smt.trans_models.make_glue_rules',
    'lpu.smt.trans_models.normalize',
    'lpu.smt.trans_models.triangulate',
]

# Word alignment entry points / 単語アライメントのエントリポイント
SMT_ALIGN_ENTRIES = ['main_train', 'main_score']


@pytest.mark.parametrize('module', PURE_COMMANDS)
def test_every_command_provides_help(module):
    '''--help must succeed for every command

    全コマンドが --help に成功すること。
    '''
    result = run_command(module, ['--help'])
    assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
    assert b'usage' in result.stdout.lower()


@requires_trans_models
@pytest.mark.parametrize('module', TRANS_MODELS_COMMANDS)
def test_every_trans_models_command_provides_help(module):
    '''The newly registered SMT tools must be reachable and offer --help

    0.3.0 で登録した SMT ツールが到達可能で --help を提供すること。
    '''
    result = run_command(module, ['--help'])
    assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
    assert b'usage' in result.stdout.lower()


@requires_smt
@pytest.mark.parametrize('entry', SMT_ALIGN_ENTRIES)
def test_word_align_commands_provide_help(entry):
    result = run_command('lpu.smt.align.ibm_models', ['--help'], entry=entry)
    assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
    assert b'usage' in result.stdout.lower()


class TestAbspath:
    def test_prints_the_absolute_path(self, tmp_path):
        target = tmp_path / 'file.txt'
        target.write_text('x', encoding='utf-8')
        result = run_command('lpu.commands.abspath', ['file.txt'],
                             cwd=str(tmp_path))
        assert result.returncode == 0
        assert result.stdout.decode().strip() == str(target)


class TestGuessLangcode:
    def test_guesses_from_the_file_name(self):
        result = run_command('lpu.commands.guess_langcode',
                             ['corpus.en.txt', 'corpus.fr.txt'])
        assert result.stdout.decode().strip() == 'en fr'

    def test_skips_compression_extensions_and_numbers(self):
        result = run_command('lpu.commands.guess_langcode', [
            'corpus.en.gz', 'a.fr.xz', 'train.JA.01', 'b.de.7z', 'corpus.gz'])
        assert result.stdout.decode().split() == ['en', 'fr', 'ja', 'de', 'UNK']

    def test_reports_unknown_without_a_language_field(self):
        result = run_command('lpu.commands.guess_langcode', ['corpus.txt'])
        assert result.stdout.decode().strip() == 'UNK'


class TestProgress:
    def test_passes_stdin_through_to_stdout(self):
        payload = b''.join(b'%d\n' % i for i in range(100))
        result = run_command('lpu.commands.progress', ['--lines'],
                             input_bytes=payload)
        assert result.returncode == 0
        assert result.stdout == payload


class TestExecParallel:
    def test_runs_a_command_over_split_chunks(self, tmp_path):
        '''The output must equal the result of running the command once

        分割実行の結果が一括実行の結果と一致すること。
        '''
        source = tmp_path / 'input.txt'
        source.write_text('alpha\nbeta\ngamma\ndelta\n', encoding='utf-8')
        output = tmp_path / 'output.txt'
        result = run_command('lpu.commands.exec_parallel', [
            '--input', str(source), '--output', str(output),
            '--threads', '2', '--chunks', '2', 'tr a-z A-Z',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert output.read_text(encoding='utf-8') == 'ALPHA\nBETA\nGAMMA\nDELTA\n'

    def test_handles_a_partial_last_chunk(self, tmp_path):
        '''A chunk shorter than the split size stops at the file end

        最終チャンクが分割サイズに満たない場合、入力の終わりで
        書き出しを止めること。
        '''
        source = tmp_path / 'input.txt'
        # 5 lines over 2 chunks: the split size is 3, so the last chunk
        # is shorter and hits the end of the buffer
        # (5行を2分割。splitSize は3になり、最後のチャンクは
        #  バッファの終端に当たる)
        source.write_text('l1\nl2\nl3\nl4\nl5\n', encoding='utf-8')
        output = tmp_path / 'output.txt'
        result = run_command('lpu.commands.exec_parallel', [
            '--input', str(source), '--output', str(output),
            '--threads', '1', '--chunks', '2', '--interval', '0.01',
            'tr a-z A-Z',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert output.read_text(encoding='utf-8') == 'L1\nL2\nL3\nL4\nL5\n'

    def test_a_failing_command_is_reported_and_does_not_hang(self, tmp_path):
        '''A command that fails must leave a warning and still terminate

        Up to 0.6.2 the failure was not reported at all, and where the shell
        created no output file (a missing cat on Windows) the concatenation
        waited for it forever.

        コマンドが失敗したら警告を出し、止まらずに終了すること。
        0.6.2 までは失敗がどこにも報告されず、シェルが出力ファイルを
        作らない環境 (cat の無い Windows) では結合処理が永久に待っていた。
        '''
        source = tmp_path / 'input.txt'
        source.write_text('a\nb\n', encoding='utf-8')
        output = tmp_path / 'output.txt'
        result = run_command('lpu.commands.exec_parallel', [
            '--input', str(source), '--output', str(output),
            '--threads', '1', '--chunks', '2', '--interval', '0.01',
            'no-such-command-for-lpu',
        ], cwd=str(tmp_path))
        assert result.returncode == 1
        assert result.stderr.count(b'Command exited with status') == 2
        assert output.read_text(encoding='utf-8') == ''

    def test_handles_an_empty_input(self, tmp_path):
        '''An empty input must finish cleanly with an empty output

        空の入力はエラーにならず、空の出力で終了すること。
        '''
        source = tmp_path / 'input.txt'
        source.write_text('', encoding='utf-8')
        output = tmp_path / 'output.txt'
        result = run_command('lpu.commands.exec_parallel', [
            '--input', str(source), '--output', str(output),
            '--threads', '2', '--chunks', '2', '--interval', '0.01',
            'tr a-z A-Z',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert output.read_text(encoding='utf-8') == ''

    def test_rejects_a_non_positive_chunk_count(self, tmp_path):
        '''--chunks 0 must abort instead of crashing on the split math

        --chunks 0 は分割サイズの計算でクラッシュする前に中断すること。
        '''
        source = tmp_path / 'input.txt'
        source.write_text('a\nb\n', encoding='utf-8')
        output = tmp_path / 'output.txt'
        result = run_command('lpu.commands.exec_parallel', [
            '--input', str(source), '--output', str(output),
            '--chunks', '0', 'tr a-z A-Z',
        ], cwd=str(tmp_path))
        assert result.returncode == 1, result.stderr.decode('utf-8', 'replace')
        assert b'should be positive integer' in result.stderr
        assert not output.exists()

    def test_skips_chunks_reported_by_another_worker(self, tmp_path):
        '''A chunk whose phase was taken over by another worker is skipped

        他のワーカーが完了報告済みのチャンクはスキップされ、
        その出力が連結されること。
        '''
        source = tmp_path / 'input.txt'
        source.write_text('ignored\n', encoding='utf-8')
        output = tmp_path / 'output.txt'
        workdir = tmp_path / 'wd'
        workdir.mkdir()
        # the phase files pretend another worker already finished chunk 1
        # (フェーズファイルにより、チャンク1を他のワーカーが完了した
        #  ことにする)
        (workdir / 'report.cmd.1.begin').write_text('other-host:1',
                                                    encoding='utf-8')
        (workdir / 'report.cmd.1.done').write_text('other-host:1',
                                                   encoding='utf-8')
        (workdir / 'split.1.out').write_text('PRE\n', encoding='utf-8')
        result = run_command('lpu.commands.exec_parallel', [
            '--input', str(source), '--output', str(output),
            '--tmpdir', str(workdir),
            '--threads', '1', '--chunks', '1', '--interval', '0.01',
            'tr a-z A-Z',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert output.read_text(encoding='utf-8') == 'PRE\n'

    def test_adopts_the_config_saved_by_another_splitter(self, tmp_path):
        '''When the split phase was taken over, its saved config is loaded

        分割フェーズを他のワーカーに譲った場合、保存済みの
        設定ファイルが採用されること。
        '''
        import json
        source = tmp_path / 'input.txt'
        source.write_text('ignored\n', encoding='utf-8')
        output = tmp_path / 'output.txt'
        workdir = tmp_path / 'wd'
        workdir.mkdir()
        (workdir / 'report.split.begin').write_text('other-host:1',
                                                    encoding='utf-8')
        (workdir / 'report.split.done').write_text('other-host:1',
                                                   encoding='utf-8')
        # the other worker already split the input into this chunk
        # (他のワーカーが既に入力をこのチャンクへ分割済み)
        (workdir / 'split.1.in').write_text('two\nlines\n', encoding='utf-8')
        config = {
            'numChunks': 1,
            'digits': 1,
            'lineCount': 2,
            'threads': 1,
            'interval': 0.01,
            'command': 'tr a-z A-Z',
        }
        (workdir / 'config.json').write_text(json.dumps(config),
                                             encoding='utf-8')
        result = run_command('lpu.commands.exec_parallel', [
            '--input', str(source), '--output', str(output),
            '--tmpdir', str(workdir),
            '--threads', '1', '--chunks', '1', '--interval', '0.01',
            'tr a-z A-Z',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert output.read_text(encoding='utf-8') == 'TWO\nLINES\n'

    def test_leaves_the_finalization_to_a_running_worker(self, tmp_path):
        '''When another worker is finalizing, this one just reports and exits

        連結フェーズを他のワーカーが実行中の場合、このプロセスは
        出力を書かずに終了すること。
        '''
        source = tmp_path / 'input.txt'
        source.write_text('a\nb\n', encoding='utf-8')
        output = tmp_path / 'output.txt'
        workdir = tmp_path / 'wd'
        workdir.mkdir()
        (workdir / 'report.concat.begin').write_text('other-host:1',
                                                     encoding='utf-8')
        (workdir / 'report.concat.done').write_text('other-host:1',
                                                    encoding='utf-8')
        result = run_command('lpu.commands.exec_parallel', [
            '--input', str(source), '--output', str(output),
            '--tmpdir', str(workdir),
            '--threads', '1', '--chunks', '1', '--interval', '0.01',
            'tr a-z A-Z',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        # the finalization belongs to the other worker, so nothing is
        # written to the output here
        # (連結は他のワーカーの担当のため、ここでは出力が書かれない)
        assert not output.exists()


class TestExecParallelHelpers:
    '''Unit tests for the module-level coordination helpers

    分散実行の調停を行うモジュールレベル関数のテスト。
    '''

    def test_report_writes_once_per_path(self, tmp_path):
        from lpu.commands import exec_parallel
        path = tmp_path / 'report.txt'
        assert exec_parallel.report(str(path), 'first') is True
        assert path.read_text(encoding='utf-8') == 'first'
        # an existing file is never overwritten
        # (既存のファイルは上書きされない)
        assert exec_parallel.report(str(path), 'second') is False
        assert path.read_text(encoding='utf-8') == 'first'

    def test_remove_accepts_a_path_string(self, tmp_path):
        from lpu.commands import exec_parallel
        path = tmp_path / 'buffer.txt'
        path.write_text('data', encoding='utf-8')
        exec_parallel.remove(str(path))
        assert not path.exists()

    def test_check_phase_reports_progression(self, tmp_path):
        from lpu.commands import exec_parallel
        from lpu.common.config import Config
        conf = Config(tmpdir=str(tmp_path))
        assert exec_parallel.checkPhase(conf, 'split') == 'none'
        (tmp_path / 'report.split.begin').write_text('worker',
                                                     encoding='utf-8')
        assert exec_parallel.checkPhase(conf, 'split') == 'started'
        (tmp_path / 'report.split.done').write_text('worker',
                                                    encoding='utf-8')
        # checkPhase() consults the begin file first, so the finished
        # state is only reported while the begin file is absent
        # (checkPhase() は begin ファイルを先に見るため、finished の
        #  判定は begin ファイルが無い場合にのみ行われる)
        (tmp_path / 'report.split.begin').unlink()
        assert exec_parallel.checkPhase(conf, 'split') == 'finished'

    def test_check_phase_charge_rejects_a_foreign_worker(self, tmp_path):
        from lpu.commands import exec_parallel
        from lpu.common.config import Config
        conf = Config(tmpdir=str(tmp_path))
        begin = tmp_path / 'report.split.begin'
        begin.write_text('other-host:1', encoding='utf-8')
        assert exec_parallel.checkPhaseCharge(conf, 'split') is False
        begin.write_text(exec_parallel.getCurrentWorkerID(),
                         encoding='utf-8')
        assert exec_parallel.checkPhaseCharge(conf, 'split') is True

    def test_int2str_zero_pads_the_file_number(self):
        from lpu.commands import exec_parallel
        assert exec_parallel.int2str(3, 3, '0') == '003'
        assert exec_parallel.int2str(123, 3, '0') == '123'


class TestExecParallelWorkerID:
    def test_worker_id_is_available_on_every_platform(self):
        '''getCurrentWorkerID must not depend on os.uname()

        0.2.x used os.uname(), which does not exist on Windows, so
        lpu-exec-parallel raised AttributeError there.

        getCurrentWorkerID が os.uname() に依存しないこと。
        0.2.x は Windows に存在しない os.uname() を使っていたため、
        lpu-exec-parallel がその環境で AttributeError になっていた。
        '''
        from lpu.commands.exec_parallel import getCurrentWorkerID
        worker_id = getCurrentWorkerID()
        assert ':' in worker_id
        host, pid = worker_id.rsplit(':', 1)
        assert host
        assert int(pid) == os.getpid()


class TestRandomSplit:
    def test_keeps_parallel_lines_aligned(self, tmp_path):
        '''Splitting a parallel corpus must preserve line correspondence

        対訳コーパスの分割で行の対応が保たれること。
        '''
        src = tmp_path / 'corpus.en'
        trg = tmp_path / 'corpus.fr'
        pairs = [(f'en{i}', f'fr{i}') for i in range(10)]
        src.write_text(''.join(f'{a}\n' for a, _ in pairs), encoding='utf-8')
        trg.write_text(''.join(f'{b}\n' for _, b in pairs), encoding='utf-8')
        result = run_command('lpu.commands.random_split', [
            '--input', str(src), str(trg),
            '--suffixes', 'en', 'fr',
            '--tags', 'train', 'test',
            '--split-sizes', '7', '3',
            '--random-seed', '42', '--quiet',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')

        expected = dict(pairs)
        total = 0
        for tag, size in [('train', 7), ('test', 3)]:
            en_lines = (tmp_path / (f'{tag}.en')).read_text(
                encoding='utf-8').split()
            fr_lines = (tmp_path / (f'{tag}.fr')).read_text(
                encoding='utf-8').split()
            assert len(en_lines) == size
            assert len(fr_lines) == size
            # 直前で両側の行数一致を検証済み
            for en_line, fr_line in zip(en_lines, fr_lines, strict=True):
                assert expected[en_line] == fr_line
            total += size
        assert total == len(pairs)

    def test_writes_line_ids_with_the_ids_flag(self, tmp_path):
        '''--ids records the original (1-based) line numbers per tag

        --ids を付けると各タグの元の行番号 (1 起点) が出力されること。
        '''
        src = tmp_path / 'corpus.en'
        src.write_text(''.join(f'en{i}\n' for i in range(5)),
                       encoding='utf-8')
        result = run_command('lpu.commands.random_split', [
            '--input', str(src),
            '--prefixes', 'out',
            '--suffixes', 'en',
            '--tags', 'a', 'b',
            '--split-sizes', '2', '3',
            '--random-seed', '7', '--ids', '--quiet',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        ids = []
        for tag in ['a', 'b']:
            # the prefix is concatenated without a separator
            # (prefix はセパレータ無しで結合される)
            lines = (tmp_path / (f'out{tag}.ids')).read_text(
                encoding='utf-8').split()
            assert len(lines) == (2 if tag == 'a' else 3)
            ids.extend(int(line) for line in lines)
        # every original line is reported exactly once
        # (全元行が正確に1回ずつ報告される)
        assert sorted(ids) == list(range(1, 6))

    def test_ignores_empty_lines_only_with_the_flag(self, tmp_path):
        '''--ignore-empty keeps the flag out of the split entirely

        --ignore-empty を付けると空行が分割から除外されること。
        '''
        src = tmp_path / 'corpus.en'
        trg = tmp_path / 'corpus.fr'
        # line 1 is empty on both sides
        # (1行目は両側とも空行)
        src.write_text('en0\n\nen1\nen2\n', encoding='utf-8')
        trg.write_text('fr0\n\nfr1\nfr2\n', encoding='utf-8')
        result = run_command('lpu.commands.random_split', [
            '--input', str(src), str(trg),
            '--suffixes', 'en', 'fr',
            '--tags', 'a', 'b',
            '--split-sizes', '3', '0',
            '--ignore-empty', '--random-seed', '1', '--quiet',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        en_lines = (tmp_path / 'a.en').read_text(encoding='utf-8').split()
        # the empty line never appears and only 3 valid lines exist
        # (空行は出現せず、有効行3行のみ)
        assert en_lines == ['en0', 'en1', 'en2']

    def test_rejects_a_config_without_prefixes_and_suffixes(self, tmp_path):
        '''Without prefixes/suffixes the split must not write anything

        prefixes / suffixes のどちらも無い設定では何も出力しないこと。
        '''
        src = tmp_path / 'corpus.en'
        src.write_text('a\nb\n', encoding='utf-8')
        result = run_command('lpu.commands.random_split', [
            '--input', str(src),
            '--tags', 'a', 'b',
            '--split-sizes', '1', '1', '--quiet',
        ], cwd=str(tmp_path))
        assert result.returncode == 1
        assert not list(tmp_path.glob('a.*'))

    def test_star_split_size_takes_the_remainder(self, tmp_path):
        '''A '*' split size is filled with the lines left over

        '*' を指定した分割サイズには、残りの行が割り当てられること。
        '''
        src = tmp_path / 'corpus.en'
        trg = tmp_path / 'corpus.fr'
        src.write_text(''.join(f'en{i}\n' for i in range(6)),
                       encoding='utf-8')
        trg.write_text(''.join(f'fr{i}\n' for i in range(6)),
                       encoding='utf-8')
        result = run_command('lpu.commands.random_split', [
            '--input', str(src), str(trg),
            '--suffixes', 'en', 'fr',
            '--tags', 'a', 'b',
            '--split-sizes', '2', '*',
            '--random-seed', '3', '--quiet',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        a_lines = (tmp_path / 'a.en').read_text(encoding='utf-8').split()
        b_lines = (tmp_path / 'b.en').read_text(encoding='utf-8').split()
        # the fixed part takes exactly 2 lines, the rest go to '*'
        # (固定サイズ側は丁度2行、残りは '*' 側へ)
        assert len(a_lines) == 2
        assert len(b_lines) == 4
        assert sorted(a_lines + b_lines) == [f'en{i}' for i in range(6)]

    def test_suffixes_with_a_leading_dot_are_stripped(self, tmp_path):
        '''A leading dot of a suffix is not doubled in the output name

        suffixes の先頭ドットは出力ファイル名で二重にならないこと。
        '''
        src = tmp_path / 'corpus.en'
        trg = tmp_path / 'corpus.fr'
        src.write_text('en0\nen1\nen2\n', encoding='utf-8')
        trg.write_text('fr0\nfr1\nfr2\n', encoding='utf-8')
        result = run_command('lpu.commands.random_split', [
            '--input', str(src), str(trg),
            '--suffixes', '.en', '.fr',
            '--tags', 'a', 'b',
            '--split-sizes', '1', '2',
            '--random-seed', '5', '--quiet',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        # the outputs keep a single extension
        # (出力には拡張子が1つだけ付く)
        assert (tmp_path / 'a.en').exists()
        assert (tmp_path / 'b.fr').exists()

    def test_empty_suffixes_name_outputs_with_the_tag_only(self, tmp_path):
        '''An empty suffix names the outputs with the tag alone

        空の suffixes ではタグ名のみで出力ファイルが作られること。
        '''
        src = tmp_path / 'corpus.en'
        src.write_text('en0\nen1\n', encoding='utf-8')
        result = run_command('lpu.commands.random_split', [
            '--input', str(src),
            '--suffixes', '',
            '--tags', 'a', 'b',
            '--split-sizes', '1', '1',
            '--random-seed', '5', '--quiet',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert (tmp_path / 'a').exists()
        assert (tmp_path / 'b').exists()

    def test_invalid_and_negative_split_sizes_are_reported(self, tmp_path):
        '''Non-numeric sizes abort; non-positive sizes only log a warning

        数値化できない split sizes は中断し、正でない値は警告のみで
        処理継続すること。
        '''
        src = tmp_path / 'corpus.en'
        trg = tmp_path / 'corpus.fr'
        src.write_text('en0\nen1\nen2\n', encoding='utf-8')
        trg.write_text('fr0\nfr1\nfr2\n', encoding='utf-8')
        base = ['--input', str(src), str(trg),
                '--suffixes', 'en', 'fr',
                '--tags', 'a', 'b']
        # a non-numeric size aborts the whole split
        # (数値化できないサイズでは分割全体が中断される)
        result = run_command('lpu.commands.random_split', [
            *base, '--split-sizes', 'abc', '*', '--random-seed', '1', '--quiet',
        ], cwd=str(tmp_path))
        assert result.returncode == 1, result.stderr.decode('utf-8', 'replace')
        # nothing is written for a rejected configuration
        # (拒否された設定では何も書き出されない)
        assert not (tmp_path / 'a.en').exists()
        # a negative size is reported as non-positive and processing goes on
        # (負のサイズは正でない値として報告され、処理は継続する)
        result = run_command('lpu.commands.random_split', [
            *base, '--split-sizes', '-1', '*', '--random-seed', '1',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        stderr = result.stderr.decode('utf-8', 'replace')
        assert 'split size should be positive' in stderr

    def test_count_mismatches_are_rejected_without_output(self, tmp_path):
        '''Wrong element counts for prefixes/suffixes/sizes abort cleanly

        prefixes / suffixes / split sizes の要素数不一致では
        出力無しで中断すること。
        '''
        src = tmp_path / 'corpus.en'
        trg = tmp_path / 'corpus.fr'
        src.write_text('a\nb\n', encoding='utf-8')
        trg.write_text('x\ny\n', encoding='utf-8')
        base = ['--input', str(src), str(trg), '--tags', 'a', 'b', '--quiet']
        cases = [
            ['--prefixes', 'p1', 'p2', 'p3'],
            ['--suffixes', 's1', 's2', 's3'],
            ['--split-sizes', '1', '1', '1'],
        ]
        for extra in cases:
            # the later option of each pair wins, so the last group gets
            # the wrong element count (最後のオプションが優先され要素数が合わない)
            result = run_command('lpu.commands.random_split', [
                *base, '--suffixes', 'en', 'fr', '--split-sizes', '1', '1',
                *extra,
            ], cwd=str(tmp_path))
            assert result.returncode == 1, (
                result.stderr.decode('utf-8', 'replace'))
            # nothing is written for a rejected configuration
            # (拒否された設定では何も書き出されない)
            assert not list(tmp_path.glob('a.*'))

    def test_missing_suffixes_default_to_empty_names(self, tmp_path):
        '''Given only prefixes, the suffix list defaults to empty strings

        prefixes のみ指定した場合、suffixes は空文字列のリストに
        フォールバックすること。
        '''
        src = tmp_path / 'corpus.en'
        src.write_text('a\nb\n', encoding='utf-8')
        result = run_command('lpu.commands.random_split', [
            '--input', str(src),
            '--prefixes', 'out',
            '--tags', 'a', 'b',
            '--split-sizes', '1', '1', '--quiet',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        # outputs are named prefix + tag without any extension
        # (出力は拡張子無しの prefix + tag 名)
        assert (tmp_path / 'outa').exists()
        assert (tmp_path / 'outb').exists()

    def test_debug_flag_runs_to_completion(self, tmp_path):
        '''--debug only makes the logging verbose

        --debug はログを冗長にするだけで処理は完遂すること。
        '''
        src = tmp_path / 'corpus.en'
        trg = tmp_path / 'corpus.fr'
        src.write_text('a\nb\n', encoding='utf-8')
        trg.write_text('x\ny\n', encoding='utf-8')
        result = run_command('lpu.commands.random_split', [
            '--input', str(src), str(trg),
            '--suffixes', 'en', 'fr',
            '--tags', 'a', 'b',
            '--split-sizes', '1', '1', '--random-seed', '1', '--debug',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert (tmp_path / 'a.en').exists()


class TestCleanParallel:
    def test_drops_empty_lines_from_both_sides(self, tmp_path):
        src = tmp_path / 'corpus.en.txt'
        trg = tmp_path / 'corpus.fr.txt'
        src.write_text('a b\n\nc d\n', encoding='utf-8')
        trg.write_text('x y\n\nz w\n', encoding='utf-8')
        result = run_command('lpu.commands.clean_parallel', [
            '--min', '1', '--max', '10', str(src), str(trg), 'cleaned',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        en_lines = (tmp_path / 'corpus.en.txt.cleaned').read_text(
            encoding='utf-8').splitlines()
        fr_lines = (tmp_path / 'corpus.fr.txt.cleaned').read_text(
            encoding='utf-8').splitlines()
        assert en_lines == ['a b', 'c d']
        assert fr_lines == ['x y', 'z w']

    def test_length_bounds_drop_long_and_short_lines(self, tmp_path):
        src = tmp_path / 'corpus.en.txt'
        trg = tmp_path / 'corpus.fr.txt'
        # line 1 is too short (1 word), line 3 too long (4 words)
        # (1行目は短すぎ (1語)、3行目は長すぎ (4語))
        src.write_text('one\none two\nw1 w2 w3 w4\n', encoding='utf-8')
        trg.write_text('e1\ne1 e2\ne1 e2 e3 e4\n', encoding='utf-8')
        result = run_command('lpu.commands.clean_parallel', [
            '--min', '2', '--max', '3', str(src), str(trg), 'cleaned',
        ], cwd=str(tmp_path))
        assert result.returncode == 0
        en_lines = (tmp_path / 'corpus.en.txt.cleaned').read_text(
            encoding='utf-8').splitlines()
        fr_lines = (tmp_path / 'corpus.fr.txt.cleaned').read_text(
            encoding='utf-8').splitlines()
        assert en_lines == ['one two']
        assert fr_lines == ['e1 e2']

    def test_normalize_escapes_special_characters(self, tmp_path):
        src = tmp_path / 'corpus.en.txt'
        trg = tmp_path / 'corpus.fr.txt'
        src.write_text('a <b>&(c)\t d\n', encoding='utf-8')
        trg.write_text('x <y>&(z)\t w\n', encoding='utf-8')
        result = run_command('lpu.commands.clean_parallel', [
            '--normalize', '--escape', '--min', '1', '--max', '20',
            str(src), str(trg), 'cleaned',
        ], cwd=str(tmp_path))
        assert result.returncode == 0
        en_lines = (tmp_path / 'corpus.en.txt.cleaned').read_text(
            encoding='utf-8').splitlines()
        fr_lines = (tmp_path / 'corpus.fr.txt.cleaned').read_text(
            encoding='utf-8').splitlines()
        # every Moses delimiter is escaped and the tab became a space
        # (Moses 系の区切り記号がエスケープされ、タブは空白化される)
        assert en_lines == ['a -LT-b-GT--AMP--LRB-c-RRB- d']
        assert fr_lines == ['x -LT-y-GT--AMP--LRB-z-RRB- w']

    def test_target_directory_option(self, tmp_path):
        src = tmp_path / 'corpus.en.txt'
        trg = tmp_path / 'corpus.fr.txt'
        src.write_text('a\n', encoding='utf-8')
        trg.write_text('x\n', encoding='utf-8')
        target = tmp_path / 'out'
        # relative source paths so that target-directory is respected
        # (target-directory が有効になるよう入力は相対パスで渡す)
        result = run_command('lpu.commands.clean_parallel', [
            '--target-directory', str(target),
            'corpus.en.txt', 'corpus.fr.txt', 'cleaned',
        ], cwd=str(tmp_path))
        assert result.returncode == 0
        # the directory is created and the cleaned files land inside
        # (ディレクトリが作成され、その中にクリーニング結果が出る)
        assert (target / 'corpus.en.txt.cleaned').read_text(
            encoding='utf-8') == 'a\n'
        assert (target / 'corpus.fr.txt.cleaned').read_text(
            encoding='utf-8') == 'x\n'

    def test_names_without_a_common_suffix_use_the_diff_naming(self, tmp_path):
        '''When basenames share no common suffix, tag + diff naming applies

        basename に共通 suffix が無い場合は tag + 差分の命名になること。
        '''
        src = tmp_path / 'doc'
        trg = tmp_path / 'doc.src'
        src.write_text('a b\n', encoding='utf-8')
        trg.write_text('x y\n', encoding='utf-8')
        result = run_command('lpu.commands.clean_parallel', [
            '--min', '1', '--max', '10', 'doc', 'doc.src', 'cleaned',
        ], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        # commonPrefix is "doc", so each output is tag + '.' + diff part
        # (commonPrefix は "doc" のため、出力は tag + '.' + 差分部分)
        assert (tmp_path / 'doc.cleaned').read_text(
            encoding='utf-8') == 'a b\n'
        assert (tmp_path / 'doc.cleaned.src').read_text(
            encoding='utf-8') == 'x y\n'

    def test_decode_failures_are_reported_and_dropped(self, monkeypatch,
                                                      tmp_path, caplog):
        '''A line failing to convert is dropped with a warning

        変換に失敗した行は警告と共に除外されること。
        '''
        def raise_error(data):
            raise UnicodeDecodeError('utf-8', b'\xff', 0, 1,
                                     'invalid start byte')
        from lpu.common import text as text_module
        monkeypatch.setattr(text_module, 'to_unicode', raise_error)
        src = tmp_path / 'corpus.en.txt'
        trg = tmp_path / 'corpus.fr.txt'
        src.write_text('valid line\nother line\n', encoding='utf-8')
        trg.write_text('x1\nx2\n', encoding='utf-8')
        caplog.clear()
        cleanParallel(srcFilePaths=[str(src), str(trg)], outTag='cleaned',
                      min=1, max=10, target_directory=str(tmp_path))
        # the failing row is reported with its line number and dropped
        # (失敗した行は行番号付きで報告され、出力から除外される)
        assert any('(Line 0)' in record.message for record in caplog.records)
        en_lines = (tmp_path / 'corpus.en.txt.cleaned').read_text(
            encoding='utf-8').splitlines()
        fr_lines = (tmp_path / 'corpus.fr.txt.cleaned').read_text(
            encoding='utf-8').splitlines()
        assert en_lines == []
        assert fr_lines == []

    @pytest.mark.parametrize('broken', ['en', 'fr'])
    @pytest.mark.parametrize('keep', [False, True])
    def test_invalid_utf8_is_handled_alike_in_every_file(self, tmp_path,
                                                         broken, keep):
        '''Lines with invalid UTF-8 are dropped, or escaped by --keep-invalid

        不正な UTF-8 の行は、どのファイルにあっても、両方のファイルから
        除かれること。--keep-invalid では、エスケープして残ること。
        '''
        data = {'en': b'a\nb\nc\n', 'fr': b'x\ny\nz\n'}
        data[broken] = data[broken].replace(b'\n', b' \xff\n', 1)
        for lang, content in data.items():
            (tmp_path / f'corpus.{lang}').write_bytes(content)
        result = run_command('lpu.commands.clean_parallel', [
            *(['--keep-invalid'] if keep else []),
            'corpus.en', 'corpus.fr', 'cleaned',
        ], cwd=str(tmp_path))
        stderr = result.stderr.decode('utf-8', 'replace')
        assert result.returncode == 0, stderr
        # The file and the total are reported either way
        # (どちらの場合も、該当のファイルと合計の件数を知らせる)
        assert f'corpus.{broken}: ' in stderr
        assert 'lines with invalid UTF-8: 1 ' in stderr
        for lang, content in data.items():
            expected = content.replace(b'\xff', b'\\xff').split(b'\n')[:-1]
            output = (tmp_path / f'corpus.cleaned.{lang}').read_bytes()
            assert output.splitlines() == (expected if keep else expected[1:])

    def test_valid_lines_are_stripped_as_before(self, tmp_path):
        '''Reading the first file as bytes does not change its output

        1番目のファイルの行末・行頭の扱いが変わっていないこと。
        '''
        for lang in ['en', 'fr']:
            (tmp_path / f'corpus.{lang}').write_text(
                '\u3000a b \n', encoding='utf-8')
        result = run_command('lpu.commands.clean_parallel', [
            'corpus.en', 'corpus.fr', 'cleaned'], cwd=str(tmp_path))
        assert b'invalid UTF-8' not in result.stderr
        assert (tmp_path / 'corpus.cleaned.en').read_text(
            encoding='utf-8') == 'a b\n'

    def test_get_diff_with_a_non_empty_suffix(self):
        '''getDiff removes both the common prefix and suffix

        getDiff は共通 prefix と suffix の両方を取り除くこと。
        '''
        from lpu.commands.clean_parallel import getDiff
        assert getDiff('doc.cleaned.src', 'doc.cleaned', '.src') == ''
        assert getDiff('doc.cleaned.body', 'doc', '') == '.cleaned.body'


class TestDialog:
    def test_continue_with_an_empty_yes_default(self):
        result = run_command('lpu.commands.dialog',
                             ['--continue', '--yes'], input_bytes=b'\n')
        assert result.returncode == 0

    def test_continue_with_a_no_answer_exits_nonzero(self):
        result = run_command('lpu.commands.dialog',
                             ['--continue', '--no'], input_bytes=b'\n')
        assert result.returncode == 1

    def test_continue_loops_until_a_valid_answer(self, tmp_path):
        result = run_command('lpu.commands.dialog',
                             ['--continue', '--yes'],
                             input_bytes=b'maybe\nno\n')
        # an invalid first answer is asked again, then "no" aborts
        # (最初の無効な回答は再度問われ、"no" で中断される)
        assert result.returncode == 1
        stderr = result.stderr.decode('utf-8', 'replace')
        assert stderr.count('Do you want to continue?') == 2

    def test_exist_asks_only_when_the_file_exists(self, tmp_path):
        missing = tmp_path / 'missing.txt'
        result = run_command('lpu.commands.dialog', ['--exist', str(missing),
                                                    '--no'],
                             input_bytes=b'n\n')
        # no prompt happened, so stdin was left unread
        # (問い合わせは行われず、そのまま終了する)
        assert result.returncode == 0
        target = tmp_path / 'target.txt'
        target.write_text('x', encoding='utf-8')
        result = run_command('lpu.commands.dialog', ['--exist', str(target),
                                                    '--no'],
                             input_bytes=b'n\n')
        assert result.returncode == 1

    def test_without_flags_exits_nonzero(self):
        result = run_command('lpu.commands.dialog', [])
        assert result.returncode == 1


class TestWaitFiles:
    def test_returns_immediately_for_an_existing_file(self, tmp_path):
        target = tmp_path / 'exists.txt'
        target.write_text('x', encoding='utf-8')
        result = run_command('lpu.commands.wait_files',
                             ['--quiet', str(target)])
        assert result.returncode == 0

    def test_times_out_for_a_missing_file(self, tmp_path):
        missing = tmp_path / 'missing.txt'
        result = run_command('lpu.commands.wait_files', [
            '--quiet', '--interval', '1', '--timeout', '1', str(missing),
        ])
        # The command must terminate rather than wait forever
        # 無限に待たずに終了すること
        assert result.returncode == 1

    def test_a_timeout_is_reported_even_if_another_file_exists(self, tmp_path):
        target = tmp_path / 'exists.txt'
        target.write_text('x', encoding='utf-8')
        result = run_command('lpu.commands.wait_files', [
            '--interval', '0.01', '--timeout', '0.02',
            str(tmp_path / 'missing.txt'), str(target)])
        assert result.returncode == 1
        assert b'file exists' in result.stderr

    def test_debug_flag_runs_without_quiet(self, tmp_path):
        target = tmp_path / 'exists.txt'
        target.write_text('x', encoding='utf-8')
        result = run_command('lpu.commands.wait_files',
                             ['--debug', '--interval', '1', str(target)])
        assert result.returncode == 0


@requires_smt
class TestWordAlign:
    '''End-to-end training and scoring of the IBM models

    IBM モデルの学習とスコアリングの end-to-end テスト。
    '''

    # 参照のみの定数のため、ミュータブルな既定値の誤検出 (RUF012) を除く
    EXPECTED_ALIGNMENT: ClassVar[dict[str, str]] = {
        'the': 'le', 'cat': 'chat', 'dog': 'chien',
        'sat': 'assis', 'ran': 'couru', 'a': 'un',
    }

    def _train_and_read_best(self, tmp_path, corpus, tag):
        '''Train on the corpus and return the best translation of each word

        コーパスで学習し、各語の最も確率の高い訳語を返す。
        '''
        src_path, trg_path = corpus
        trans_path = tmp_path / (f'trans_{tag}.txt')
        align_path = tmp_path / (f'align_{tag}.txt')
        result = run_command('lpu.smt.align.ibm_models', [
            '--iteration-limit', '10', '--quiet',
            str(src_path), str(trg_path), str(trans_path), str(align_path),
        ], cwd=str(tmp_path), entry='main_train')
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')

        best = {}
        for line in trans_path.read_text(encoding='utf-8').splitlines():
            fields = line.split('\t')
            if len(fields) < 3:
                continue
            source, target, probability = fields[0], fields[1], float(fields[2])
            if source not in best or probability > best[source][1]:
                best[source] = (target, probability)
        return best

    def test_train_learns_the_expected_alignment(self, tmp_path,
                                                 parallel_corpus):
        best = self._train_and_read_best(tmp_path, parallel_corpus, 'lf')
        for source, target in self.EXPECTED_ALIGNMENT.items():
            assert source in best, f'missing source word: {source}'
            assert best[source][0] == target, (
                f'expected {source} -> {target}, got {best[source][0]}')

    def test_train_handles_a_crlf_corpus(self, tmp_path, crlf_parallel_corpus):
        '''A CRLF corpus must give the same alignment as an LF one

        progress.FileReader reads bytes and decodes them itself, so it
        applies no newline translation. 0.2.x stripped only LF, which left a
        stray CR in the last word of every source line and produced a
        corrupted vocabulary.

        CRLF のコーパスでも LF と同じアライメントが得られること。
        progress.FileReader はバイトで読んで自前でデコードするため改行変換を
        行わない。0.2.x は LF のみを除去していたため、原言語側の各行末の語に
        CR が残り、語彙が壊れていた。
        '''
        best = self._train_and_read_best(tmp_path, crlf_parallel_corpus, 'crlf')
        assert '' not in best, 'an empty source word was registered'
        for source, target in self.EXPECTED_ALIGNMENT.items():
            assert source in best, f'missing source word: {source}'
            assert best[source][0] == target, (
                f'expected {source} -> {target}, got {best[source][0]}')

    def test_score_requires_an_output_option(self, tmp_path, parallel_corpus):
        src_path, trg_path = parallel_corpus
        trans_path = tmp_path / 'trans.txt'
        trans_path.write_text('the\tle\t1.0\t1.0\n', encoding='utf-8')
        result = run_command('lpu.smt.align.ibm_models', [
            str(src_path), str(trg_path), str(trans_path),
        ], cwd=str(tmp_path), entry='main_score')
        # Without --save-scores or --decode-align the command must not
        # silently produce nothing
        # --save-scores も --decode-align も無い場合は無言で終わらないこと
        output = (result.stdout + result.stderr).decode('utf-8', 'replace')
        assert 'necessary' in output
        assert result.returncode == 1


    @pytest.mark.parametrize('by_env', [False, True])
    def test_quiet_training_shows_only_problems(self, tmp_path, monkeypatch,
                                                by_env):
        '''--quiet hides the training steps, but neither warnings nor errors

        --quiet は学習の経過だけを隠し、警告とエラーは表示すること。
        '''
        if by_env:
            monkeypatch.setenv('LPU_QUIET', '1')
        quiet = [] if by_env else ['--quiet']
        (tmp_path / 's').write_bytes(b'a b\na\n')
        (tmp_path / 't').write_bytes(b'x y\nx\n')
        result = run_command('lpu.smt.align.ibm_models',
                             [*quiet, 's', 't', 'trans', 'align'],
                             cwd=str(tmp_path), entry='main_train')
        assert result.returncode == 0
        assert result.stderr == b''
        assert (tmp_path / 'trans').stat().st_size > 0
        if by_env:
            # LPU_QUIET hides the warnings of every module
            # (LPU_QUIET は全モジュールの警告も隠す)
            return
        (tmp_path / 't').write_bytes(b'x y\n')
        result = run_command('lpu.smt.align.ibm_models',
                             [*quiet, 's', 't', 'trans'],
                             cwd=str(tmp_path), entry='main_train')
        assert b'numbers of lines differ' in result.stderr
        result = run_command('lpu.smt.align.ibm_models',
                             [*quiet, 's', 'missing', 'trans'],
                             cwd=str(tmp_path), entry='main_train')
        assert result.returncode != 0
        assert b'missing' in result.stderr


class TestExecParallelRecovery:
    '''Reruns in the same working directory, and data other than UTF-8 text

    同じ作業ディレクトリでの再実行と、UTF-8 テキスト以外の入力。
    '''

    def _run(self, tmp_path, *args):
        return run_command('lpu.commands.exec_parallel', [
            '--input', 'input.txt', '--output', 'output.txt',
            '--interval', '0.01', *args], cwd=str(tmp_path))

    # Print stdin unchanged, on every platform
    # (標準入力をそのまま出力する。どのプラットフォームでも動く)
    CAT = (f'"{sys.executable}" -c "import sys;'
           'sys.stdout.buffer.write(sys.stdin.buffer.read())"')

    def test_runs_again_after_a_failure(self, tmp_path):
        assert self._run(tmp_path, self.CAT).returncode != 0
        (tmp_path / 'input.txt').write_bytes(b'a\nb\n')
        # It used to wait forever for the failed run
        # (以前は、失敗した実行を永久に待っていた)
        result = self._run(tmp_path, self.CAT)
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert (tmp_path / 'output.txt').read_bytes() == b'a\nb\n'

    def test_a_failed_chunk_changes_the_exit_status(self, tmp_path):
        # Fails only on the chunk having b (b を含む分割だけで失敗する)
        script = ('import sys; data = sys.stdin.read(); print(data, end=str());'
                  'sys.exit(3 if chr(98) in data else 0)')
        command = f'"{sys.executable}" -c "{script}"'
        (tmp_path / 'input.txt').write_bytes(b'a\nb\nc\n')
        result = self._run(tmp_path, '--chunks', '3', command)
        assert result.returncode == 1
        assert b'failed on 1 of 3 chunks' in result.stderr
        # The outputs are still joined (出力の結合は従来どおり行う)
        assert (tmp_path / 'output.txt').read_bytes().split() == [
            b'a', b'b', b'c']
        # The next run skips the chunks, but must not look successful
        # (次の実行は処理を飛ばすが、成功したように見せない)
        result = self._run(tmp_path, '--chunks', '3', command)
        assert result.returncode == 1

    # Fails on the chunk having b until the file "fixed" is made, and records
    # every chunk it receives
    # (ファイル fixed ができるまで、b を含む分割で失敗する。受け取った分割は
    #  すべて記録する)
    FLAKY = (f'"{sys.executable}" -c "import sys, os; data = sys.stdin.read();'
             "open('log', 'a').write(data); fixed = os.path.exists('fixed');"
             "print(data.upper() if fixed else data, end='');"
             "sys.exit(3 if 'b' in data and not fixed else 0)\"")

    def _fail_once(self, tmp_path, *args):
        (tmp_path / 'input.txt').write_bytes(b'a\nb\nc\n')
        result = self._run(tmp_path, *(args or ['--chunks', '3']), self.FLAKY)
        assert result.returncode == 1
        assert b'--retry-failed' in result.stderr
        (tmp_path / 'fixed').write_bytes(b'')
        (tmp_path / 'log').unlink()

    def _snapshot(self, tmp_path):
        return {path: path.read_bytes() for path in tmp_path.rglob('*')
                if path.is_file()}

    def test_retries_only_the_failed_chunk(self, tmp_path):
        self._fail_once(tmp_path)
        args = ['--chunks', '3', '--retry-failed', self.FLAKY]
        result = self._run(tmp_path, *args)
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert (tmp_path / 'log').read_bytes().split() == [b'b']
        assert (tmp_path / 'output.txt').read_bytes().split() == [
            b'a', b'B', b'c']
        # Nothing is left to retry (やり直すものは残っていない)
        assert self._run(tmp_path, *args).returncode == 0
        assert (tmp_path / 'log').read_bytes().split() == [b'b']

    def test_retry_can_fail_again(self, tmp_path):
        self._fail_once(tmp_path)
        (tmp_path / 'fixed').unlink()
        args = ['--chunks', '3', '--retry-failed', self.FLAKY]
        assert self._run(tmp_path, *args).returncode == 1
        (tmp_path / 'fixed').write_bytes(b'')
        assert self._run(tmp_path, *args).returncode == 0

    def test_rerun_warns_about_another_input_or_command(self, tmp_path):
        source = tmp_path / 'input.txt'
        source.write_bytes(b'a\nb\n')
        assert self._run(tmp_path, self.CAT).returncode == 0
        # Nothing has changed (何も変わっていなければ、警告しない)
        assert b'previous run' not in self._run(tmp_path, self.CAT).stderr
        result = self._run(tmp_path, self.CAT + ' ')
        assert b'the command was: ' in result.stderr
        # The same size, but written later (大きさは同じで、後から書かれた)
        source.write_bytes(b'x\ny\n')
        later = os.path.getmtime(source) + 10
        os.utime(source, (later, later))
        result = self._run(tmp_path, self.CAT)
        assert b'the input was modified later' in result.stderr
        source.write_bytes(b'a\nb\nc\n')
        result = self._run(tmp_path, self.CAT)
        assert b'the input is different' in result.stderr
        # The results are still reused, as before (結果は従来どおり使われる)
        assert result.returncode == 0
        assert (tmp_path / 'output.txt').read_bytes() == b'a\nb\n'

    def test_retry_failed_works_for_the_first_run(self, tmp_path):
        (tmp_path / 'input.txt').write_bytes(b'a\n')
        assert self._run(tmp_path, '--retry-failed', self.CAT).returncode == 0
        assert (tmp_path / 'output.txt').read_bytes() == b'a\n'

    @pytest.mark.parametrize('data', [
        b'a\nB\nc\n', b'a\nb\nc\nd\n', b'a\nb\n', b''])
    def test_retry_refuses_another_input(self, tmp_path, data):
        self._fail_once(tmp_path)
        (tmp_path / 'input.txt').write_bytes(data)
        before = self._snapshot(tmp_path)
        result = self._run(tmp_path, '--chunks', '3', '--retry-failed',
                           self.FLAKY)
        assert result.returncode == 1
        assert b'the input is different' in result.stderr
        assert self._snapshot(tmp_path) == before

    @pytest.mark.parametrize('split', [
        ['--chunks', '2'], ['--splitsize', '2'], ['--threads', '1']])
    def test_retry_refuses_another_split(self, tmp_path, split):
        self._fail_once(tmp_path)
        before = self._snapshot(tmp_path)
        result = self._run(tmp_path, *split, '--retry-failed', self.FLAKY)
        assert result.returncode == 1
        assert b'--splitsize 1 gives the same split' in result.stderr
        assert self._snapshot(tmp_path) == before
        # The number of processes alone may change
        # (プロセス数だけなら変えてよい)
        result = self._run(tmp_path, '--splitsize', '1', '--threads', '1',
                           '--retry-failed', self.FLAKY)
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')

    def test_retry_refuses_another_command(self, tmp_path):
        self._fail_once(tmp_path)
        before = self._snapshot(tmp_path)
        result = self._run(tmp_path, '--chunks', '3', '--retry-failed',
                           self.CAT)
        assert result.returncode == 1
        assert b'the command is different' in result.stderr
        assert self._snapshot(tmp_path) == before

    def test_retry_notices_a_chunk_of_another_command(self, tmp_path):
        '''A run without --retry-failed may have used another command

        --retry-failed を付けない実行が、別のコマンドで一部を処理していても
        気づくこと。
        '''
        self._fail_once(tmp_path)
        # As if the run had been interrupted at the 3rd chunk
        # (3 番目の分割で中断された状態を作る)
        for state in ['begin', 'done']:
            (tmp_path / 'tmp-output.txt' / f'report.cmd.3.{state}').unlink()
        self._run(tmp_path, '--chunks', '3', self.CAT)
        result = self._run(tmp_path, '--chunks', '3', '--retry-failed',
                           self.FLAKY)
        assert result.returncode == 1
        assert b'the command is different' in result.stderr

    def test_retry_accepts_another_command_if_all_chunks_failed(self, tmp_path):
        self._fail_once(tmp_path, '--chunks', '1')
        result = self._run(tmp_path, '--chunks', '1', '--retry-failed',
                           self.CAT)
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert (tmp_path / 'output.txt').read_bytes() == b'a\nb\nc\n'

    @pytest.mark.parametrize('phase', ['split', 'cmd.3', 'concat'])
    def test_retry_refuses_while_another_worker_runs(self, tmp_path, phase):
        self._fail_once(tmp_path)
        (tmp_path / 'tmp-output.txt' / f'report.{phase}.done').unlink()
        before = self._snapshot(tmp_path)
        result = self._run(tmp_path, '--chunks', '3', '--retry-failed',
                           self.FLAKY)
        assert result.returncode == 1
        assert b'another worker' in result.stderr
        assert self._snapshot(tmp_path) == before

    def test_a_wrong_option_is_an_error(self, tmp_path):
        (tmp_path / 'input.txt').write_bytes(b'a\n')
        assert self._run(tmp_path, '--chunks', '0', self.CAT).returncode == 1

    def test_runs_again_after_an_empty_input(self, tmp_path):
        (tmp_path / 'input.txt').write_bytes(b'')
        for _ in range(2):
            assert self._run(tmp_path, self.CAT).returncode == 0

    @pytest.mark.skipif(os.name == 'nt', reason='requires POSIX signals')
    def test_processes_an_interrupted_chunk_again(self, tmp_path):
        import signal
        import time
        (tmp_path / 'input.txt').write_bytes(b'a\nb\n')
        args = ['--input', 'input.txt', '--output', 'output.txt',
                '--interval', '0.01', '--threads', '1', '--chunks', '1']
        code = ('import sys; from lpu.commands.exec_parallel import main;'
                'main()')
        proc = subprocess.Popen(
            [sys.executable, '-c', code, *args, 'echo partial; sleep 30'],
            cwd=str(tmp_path), stderr=subprocess.DEVNULL)
        out = tmp_path / 'tmp-output.txt' / 'split.1.out'
        limit = time.time() + 20
        while not (out.exists() and out.read_bytes()) and time.time() < limit:
            time.sleep(0.05)
        proc.send_signal(signal.SIGINT)
        assert proc.wait(timeout=20) != 0
        result = self._run(tmp_path, '--threads', '1', '--chunks', '1', self.CAT)
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert (tmp_path / 'output.txt').read_bytes() == b'a\nb\n'

    def test_waits_for_the_end_of_the_chunk_of_another_worker(self, tmp_path):
        import threading
        workdir = tmp_path / 'tmp-output.txt'
        workdir.mkdir()
        (tmp_path / 'input.txt').write_bytes(b'ignored\n')
        # Another worker has started to write the chunk but not finished
        # (ほかのワーカーが書き込みを始めたが、まだ終わっていない)
        (workdir / 'report.cmd.1.begin').write_text('other:1', encoding='utf-8')
        (workdir / 'split.1.out').write_bytes(b'one\n')

        def finish():
            (workdir / 'split.1.out').write_bytes(b'one\ntwo\n')
            (workdir / 'report.cmd.1.done').write_text('other:1',
                                                       encoding='utf-8')
        timer = threading.Timer(2, finish)
        timer.start()
        result = self._run(tmp_path, '--chunks', '1', self.CAT)
        timer.join()
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert (tmp_path / 'output.txt').read_bytes() == b'one\ntwo\n'

    def _run_to(self, tmp_path, *args, **kwargs):
        return run_command('lpu.commands.exec_parallel', [
            '--interval', '0.01', '--threads', '2', *args],
            cwd=str(tmp_path), **kwargs)

    def test_writes_a_missing_output_again(self, tmp_path):
        '''It used to exit with 0 without writing anything

        以前は、何も書かずに終了コード 0 で終わっていた。
        '''
        (tmp_path / 'input.txt').write_bytes(b'a\nb\nc\n')
        output = tmp_path / 'output.txt'
        assert self._run(tmp_path, self.CAT).returncode == 0
        output.unlink()
        result = self._run(tmp_path, self.CAT)
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert output.read_bytes() == b'a\nb\nc\n'

    def test_writes_another_output_with_the_same_tmpdir(self, tmp_path):
        (tmp_path / 'input.txt').write_bytes(b'a\nb\nc\n')
        # An old file must not be taken for the output of this run
        # (古いファイルを、今回の出力とみなさないこと)
        (tmp_path / 'q.txt').write_bytes(b'old\n')
        for name in ['p.txt', 'q.txt']:
            result = self._run_to(tmp_path, '-I', 'input.txt', '-O', name,
                                  '-t', 'work', self.CAT)
            assert result.returncode == 0
            assert (tmp_path / name).read_bytes() == b'a\nb\nc\n'

    @pytest.mark.skipif(not os.path.exists('/dev/stdin'),
                        reason='requires /dev/stdin')
    @pytest.mark.parametrize('retry', [[], ['--retry-failed']])
    def test_writes_to_stdout_every_time(self, tmp_path, retry):
        for _ in range(3):
            result = self._run_to(tmp_path, *retry, self.CAT,
                                  input_bytes=b'a\nb\nc\n')
            assert result.returncode == 0
            assert result.stdout == b'a\nb\nc\n'
            assert b'not compared' not in result.stderr

    @pytest.mark.skipif(not os.path.exists('/dev/stdin'),
                        reason='requires /dev/stdin')
    def test_does_not_write_the_results_of_something_else(self, tmp_path):
        first = self._run_to(tmp_path, self.CAT, input_bytes=b'a\nb\nc\n')
        assert first.stdout == b'a\nb\nc\n'
        for command, data, reason in [
                (self.CAT, b'x\ny\nz\n', b'the input is different'),
                (self.CAT, b'', b'the input is different'),
                (self.CAT + ' ', b'a\nb\nc\n', b'the command was: ')]:
            result = self._run_to(tmp_path, command, input_bytes=data)
            assert result.returncode == 1
            assert result.stdout == b''
            assert reason in result.stderr
            assert b'remove the working directory' in result.stderr

    def test_reports_the_failure_when_writing_again(self, tmp_path):
        self._fail_once(tmp_path)
        (tmp_path / 'output.txt').unlink()
        result = self._run(tmp_path, '--chunks', '3', self.FLAKY)
        assert result.returncode == 1
        assert (tmp_path / 'output.txt').read_bytes().split() == [
            b'a', b'b', b'c']

    @pytest.mark.skipif(not os.path.exists('/dev/stdin'),
                        reason='requires /dev/stdin')
    def test_warns_about_a_piped_input_that_is_not_compared(self, tmp_path):
        args = ['-O', 'output.txt', self.CAT]
        first = self._run_to(tmp_path, *args, input_bytes=b'a\n')
        assert b'not compared' not in first.stderr
        result = self._run_to(tmp_path, *args, input_bytes=b'b\n')
        assert b'not compared' in result.stderr
        # The existing output is left as it is, as before
        # (既にある出力は、従来どおりそのまま残す)
        assert result.returncode == 0
        assert (tmp_path / 'output.txt').read_bytes() == b'a\n'

    def test_uses_the_actual_number_of_chunks(self, tmp_path):
        (tmp_path / 'input.txt').write_bytes(b'a\nb\n')
        for _ in range(2):
            result = self._run(tmp_path, '--chunks', '12', self.CAT)
            assert result.returncode == 0, (
                result.stderr.decode('utf-8', 'replace'))

    def test_passes_the_bytes_through(self, tmp_path):
        data = b'a\r\n\xff\xfe\nb\rc\nlast'
        (tmp_path / 'input.txt').write_bytes(data)
        result = self._run(tmp_path, '--chunks', '3', self.CAT)
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert (tmp_path / 'output.txt').read_bytes() == data

    @pytest.mark.parametrize('option', ['--splitsize', '--threads'])
    def test_rejects_non_positive_numbers(self, tmp_path, option):
        (tmp_path / 'input.txt').write_bytes(b'a\nb\n')
        result = self._run(tmp_path, f'{option}=-1', self.CAT)
        assert b'should be positive integer' in result.stderr
        assert not (tmp_path / 'output.txt').exists()


class TestWaitFilesOptions:
    def test_delay_and_quiet_are_passed_to_wait_files(self, monkeypatch):
        from lpu.commands import wait_files
        from lpu.common import files
        slept = []
        monkeypatch.setattr(files.time, 'sleep', slept.append)
        wait_files.cmd_wait_files(['--delay', '3', __file__])
        assert slept == [3]
        slept.clear()
        wait_files.cmd_wait_files(['--quiet', __file__])
        assert slept == []

    def test_quiet_prints_nothing(self):
        result = run_command('lpu.commands.wait_files', ['--quiet', __file__])
        assert result.stderr == b''


class TestDialogEndOfInput:
    def test_continue_without_a_default_ends_as_a_refusal(self):
        # It used to print the question endlessly
        # (以前は質問を際限なく表示し続けていた)
        result = run_command('lpu.commands.dialog', ['--continue'],
                             input_bytes=b'')
        assert result.returncode == 1
        assert result.stderr.count(b'Do you want to continue?') == 1

    def test_continue_follows_the_default(self):
        result = run_command('lpu.commands.dialog', ['--continue', '--yes'],
                             input_bytes=b'')
        assert result.returncode == 0


class TestProgressPipe:
    @pytest.mark.skipif(os.name == 'nt', reason='requires POSIX pipes')
    def test_a_closed_pipe_leaves_no_traceback(self, tmp_path):
        source = tmp_path / 'big.txt'
        source.write_bytes(b'line\n' * 1000000)
        code = 'from lpu.commands.progress import main; main()'
        proc = subprocess.Popen([sys.executable, '-c', code, str(source)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        proc.stdout.read(1)
        proc.stdout.close()
        stderr = proc.stderr.read()
        proc.stderr.close()
        assert proc.wait() == 1
        assert stderr == b''

    def test_slow_input_is_passed_on_as_it_arrives(self):
        '''A line must come out before the input ends

        入力が終わる前でも、届いた行が出力されること。
        '''
        code = 'from lpu.commands.progress import main; main()'
        proc = subprocess.Popen([sys.executable, '-c', code],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        # Ends the input if nothing comes out, so that the test cannot hang
        # (何も出力されない場合は入力を終わらせ、テストが止まらないようにする)
        timer = threading.Timer(10, proc.stdin.close)
        timer.start()
        start = time.monotonic()
        try:
            for line in [b'first\n', b'second\n']:
                proc.stdin.write(line)
                proc.stdin.flush()
                assert proc.stdout.readline() == line
            assert time.monotonic() - start < 10
        finally:
            timer.cancel()
            proc.stdin.close()
            proc.stdout.close()
            proc.wait()

    def test_the_position_in_gzip_files_stays_within_the_size(
            self, monkeypatch, tmp_path):
        import gzip
        from lpu.common import progress
        paths = []
        for name in ['a.gz', 'b.gz']:
            with gzip.open(tmp_path / name, 'wb') as fobj:
                fobj.write(b'line\n' * 10000)
            paths.append(str(tmp_path / name))
        positions = []
        monkeypatch.setattr(progress.SpeedCounter, 'set_position',
                            lambda self, pos, view=False: positions.append(pos))
        progress.pipe_view(paths, outfunc=lambda buf: None)
        assert positions[-1] == sum(map(os.path.getsize, paths))


class TestCleanParallelOptions:
    def _write(self, tmp_path, src, trg):
        (tmp_path / 'c.en').write_bytes(src)
        (tmp_path / 'c.fr').write_bytes(trg)

    def test_ratio_drops_unbalanced_pairs(self, tmp_path):
        self._write(tmp_path, b'a b c d\na b\n', b'x\nx\n')
        for args, expected in [(['--ratio', '2'], b'a b\n'),
                               ([], b'a b c d\na b\n')]:
            result = run_command('lpu.commands.clean_parallel',
                                 [*args, 'c.en', 'c.fr', 'clean'],
                                 cwd=str(tmp_path))
            assert result.returncode == 0
            output = (tmp_path / 'c.clean.en').read_bytes()
            assert output.replace(b'\r\n', b'\n') == expected

    def test_reads_gzip_files(self, tmp_path):
        import gzip
        for name in ['en.gz', 'fr.gz']:
            with gzip.open(tmp_path / name, 'wb') as fobj:
                fobj.write(b'a b\n')
        result = run_command('lpu.commands.clean_parallel',
                             ['en.gz', 'fr.gz', 'clean'], cwd=str(tmp_path))
        assert result.returncode == 0
        assert (tmp_path / 'en.gz.clean').read_bytes().split() == [b'a', b'b']

    @pytest.mark.parametrize('absolute', [True, False])
    def test_target_directory_with_paths(self, tmp_path, absolute):
        data = tmp_path / 'data'
        data.mkdir()
        paths = []
        for name in ['en.txt', 'fr.txt']:
            (data / name).write_bytes(b'a\n')
            paths.append(str(data / name) if absolute else f'data/{name}')
        result = run_command('lpu.commands.clean_parallel',
                             ['-D', 'out', *paths, 'clean'], cwd=str(tmp_path))
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert len(list((tmp_path / 'out').rglob('*.clean'))) == 2
        assert not list(data.glob('*.clean'))

    @pytest.mark.skipif(not os.path.exists('/dev/full'),
                        reason='requires /dev/full')
    @pytest.mark.parametrize('lines', [1, 10000])
    def test_a_write_failure_is_not_ignored(self, tmp_path, lines):
        self._write(tmp_path, b'a b\n' * lines, b'x y\n' * lines)
        (tmp_path / 'c.clean.en').symlink_to('/dev/full')
        result = run_command('lpu.commands.clean_parallel',
                             ['c.en', 'c.fr', 'clean'], cwd=str(tmp_path))
        assert result.returncode != 0


class TestRandomSplitSizes:
    def _split(self, tmp_path, *args):
        return run_command('lpu.commands.random_split', [
            '--input', 'c.en', '--prefixes', 'out.', '--random-seed', '1',
            '--quiet', *args], cwd=str(tmp_path))

    @pytest.mark.parametrize('sizes', [
        ['8', '*', '8'], ['*', '8', '8'], ['-3', '8', '*']])
    def test_no_line_goes_into_two_splits(self, tmp_path, sizes):
        (tmp_path / 'c.en').write_bytes(
            b''.join(b'%d\n' % i for i in range(10)))
        random_split.random_split({
            'input': [str(tmp_path / 'c.en')],
            'prefixes': [str(tmp_path / 'out.')], 'suffixes': [],
            'tags': ['a', 'b', 'c'], 'split_sizes': list(sizes),
            'random_seed': 1, 'ignore_empty': False, 'ids': 0})
        lines = []
        for tag in 'abc':
            lines += (tmp_path / f'out.{tag}').read_bytes().split()
        assert len(lines) == len(set(lines)) == 10

    @pytest.mark.parametrize('quiet', [[], ['--quiet']])
    @pytest.mark.parametrize('broken', ['en', 'fr'])
    def test_keeps_invalid_utf8_lines(self, tmp_path, broken, quiet):
        '''The same lines are taken whichever file has the invalid bytes

        不正なバイト列がどのファイルにあっても、同じ行を残すこと。
        '''
        data = {'en': b'a\nb\n\n', 'fr': b'x\ny\nz\n'}
        data[broken] = data[broken].replace(b'\n', b' \xff\n', 1)
        for lang, content in data.items():
            (tmp_path / f'c.{lang}').write_bytes(content)
        result = run_command('lpu.commands.random_split', [
            '--input', 'c.en', 'c.fr', '--suffixes', 'en', 'fr',
            '--tags', 'out', '--split-sizes', '*', '--ignore-empty', *quiet,
        ], cwd=str(tmp_path))
        assert result.returncode == 0
        # The empty 3rd line is ignored, and the bytes are unchanged
        # (空の 3 行目は除かれ、バイト列はそのまま残る)
        for lang, content in data.items():
            assert (tmp_path / f'out.{lang}').read_bytes().splitlines() == (
                content.splitlines()[:2])

    def test_ignores_empty_crlf_lines(self, tmp_path):
        (tmp_path / 'c.en').write_bytes(b'a\r\n\r\nb\r\n')
        self._split(tmp_path, '--tags', 'a', '--split-sizes', '*',
                    '--ignore-empty')
        assert (tmp_path / 'out.a').read_bytes() == b'a\r\nb\r\n'

    @pytest.mark.skipif(not os.path.exists('/dev/full'),
                        reason='requires /dev/full')
    def test_a_write_failure_is_not_ignored(self, tmp_path):
        (tmp_path / 'c.en').write_bytes(b'a\nb\n')
        (tmp_path / 'out.a').symlink_to('/dev/full')
        result = self._split(tmp_path, '--tags', 'a', '--split-sizes', '*')
        assert result.returncode != 0


class TestRandomSplitInput:
    def test_refuses_to_overwrite_the_input(self, tmp_path):
        source = tmp_path / 'train.en'
        source.write_bytes(b'a\nb\n')
        result = run_command('lpu.commands.random_split', [
            '--input', 'train.en', '--suffixes', 'en', '--tags', 'train',
            'test', '--split-sizes', '1', '1'], cwd=str(tmp_path))
        assert result.returncode != 0
        assert b'same as input' in result.stderr
        assert source.read_bytes() == b'a\nb\n'


class TestRandomSplitOutputs:
    @pytest.mark.parametrize('args', [
        ['--prefixes', 'out.', 'out.', '--tags', 'a', 'b'],
        ['--prefixes', 'out.', './out.', '--tags', 'a', 'b'],
        ['--suffixes', 'en', 'ja', '--tags', 'a', 'a'],
        ['--suffixes', 'en', 'ids', '--tags', 'a', 'b', '--ids'],
    ])
    def test_refuses_to_save_two_parts_into_the_same_path(self, tmp_path, args):
        '''Only the last one was left, with the exit status 0

        最後に書いたものだけが残り、終了コードは 0 だった。
        '''
        for name in ['in.en', 'in.ja']:
            (tmp_path / name).write_bytes(b'1\n2\n3\n')
        result = run_command('lpu.commands.random_split', [
            '--input', 'in.en', 'in.ja', '--split-sizes', '1', '*', '--quiet',
            *args], cwd=str(tmp_path))
        assert result.returncode == 1
        assert b'into the same path' in result.stderr
        assert sorted(os.listdir(tmp_path)) == ['in.en', 'in.ja']

    def test_refuses_to_overwrite_the_input_with_the_ids(self, tmp_path):
        source = tmp_path / 'a.ids'
        source.write_bytes(b'1\n2\n')
        result = run_command('lpu.commands.random_split', [
            '--input', 'a.ids', '--suffixes', 'en', '--tags', 'a',
            '--split-sizes', '*', '--ids'], cwd=str(tmp_path))
        assert result.returncode != 0
        assert source.read_bytes() == b'1\n2\n'


@requires_smt
class TestWordAlignTrain:
    def _train(self, tmp_path, src, trg, *args):
        return run_command('lpu.smt.align.ibm_models', [
            *args, src, trg, 'trans', 'align'], cwd=str(tmp_path),
            entry='main_train')

    def test_a_long_target_sentence_in_the_middle(self, tmp_path):
        (tmp_path / 's').write_bytes(b'a b\na c\nd b\n')
        (tmp_path / 't').write_bytes(b'x y\nx z z z z z\nw y\n')
        result = self._train(tmp_path, 's', 't', '--decode-align', 'decoded')
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert b'Traceback' not in result.stderr
        decoded = (tmp_path / 'decoded').read_text(encoding='utf-8')
        assert [len(line.split()) for line in decoded.splitlines()] == [2, 6, 2]

    def test_gzip_and_a_bare_cr_on_the_target_side(self, tmp_path):
        import gzip
        (tmp_path / 's').write_bytes(b'a\nb\n')
        with gzip.open(tmp_path / 't.gz', 'wb') as fobj:
            fobj.write(b'x\ry\nz\n')
        result = self._train(tmp_path, 's', 't.gz')
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert b'b\tz\t' in (tmp_path / 'trans').read_bytes()

    def test_an_error_after_loading_is_reported(self, tmp_path):
        (tmp_path / 's').write_bytes(b'')
        (tmp_path / 't').write_bytes(b'')
        # Without the alignment file, whose saving would fail as well
        # (アライメントのファイルは、保存でも失敗するので指定しない)
        result = run_command('lpu.smt.align.ibm_models', ['s', 't', 'trans'],
                             cwd=str(tmp_path), entry='main_train')
        assert result.returncode == 1

    def test_a_missing_corpus_keeps_the_existing_outputs(self, tmp_path):
        (tmp_path / 't').write_bytes(b'x\n')
        (tmp_path / 'trans').write_bytes(b'old')
        assert self._train(tmp_path, 'missing', 't').returncode != 0
        assert (tmp_path / 'trans').read_bytes() == b'old'

    def test_a_too_long_sentence_is_explained(self, tmp_path):
        # 3000 words would take hundreds of TiB, more than any machine has
        # (3000 語では数百 TiB になり、どの環境でも確保できない)
        for name in ['s', 't']:
            (tmp_path / name).write_bytes(b'a b\n' + b'a ' * 2999 + b'b\n')
        for name in ['trans', 'align']:
            (tmp_path / name).write_bytes(b'old')
        result = self._train(tmp_path, 's', 't')
        assert result.returncode == 1
        assert b'3000 source and 3000 target words' in result.stderr
        assert b'lpu-clean-parallel --max' in result.stderr
        # Another error used to follow, after emptying the file
        # (以前は、ファイルを空にしてから別のエラーで終わっていた)
        assert b'NoneType' not in result.stderr
        for name in ['trans', 'align']:
            assert (tmp_path / name).read_bytes() == b'old'


@requires_smt
class TestWordAlignScore:
    def _run(self, tmp_path, entry, *args):
        result = run_command('lpu.smt.align.ibm_models', args,
                             cwd=str(tmp_path), entry=entry)
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert b'Traceback' not in result.stderr
        return result

    @pytest.mark.parametrize('args', [
        ['-s', 'out', 'missing', 't', 'trans'],
        ['-s', 'out', 's', 't', 'missing'],
        ['-s', 'out', 's', 't', 'broken'],
        ['-s', 'missing/out', 's', 't', 'trans']])
    def test_a_failure_is_reported(self, tmp_path, args):
        (tmp_path / 's').write_bytes(b'a\n')
        (tmp_path / 't').write_bytes(b'x\n')
        (tmp_path / 'trans').write_bytes(b'a\tx\t1.0\t1\n')
        (tmp_path / 'broken').write_bytes(b'a\tx\tone\t1\n')
        result = run_command('lpu.smt.align.ibm_models', args,
                             cwd=str(tmp_path), entry='main_score')
        assert result.returncode == 1

    def test_decode_alone_reads_every_trained_file(self, tmp_path):
        (tmp_path / 's').write_bytes(b'a b\nc d e f\n')
        (tmp_path / 't').write_bytes(b'x y\nz w v u\n')
        self._run(tmp_path, 'main_train', 's', 't', 'trans', 'align')
        # Shorter than the training data, whose entries must be skipped
        # (学習時より短い文だけなので、範囲外の行は読み飛ばされる)
        (tmp_path / 's2').write_bytes(b'a b\n')
        (tmp_path / 't2').write_bytes(b'x y\n')
        self._run(tmp_path, 'main_score', '--quiet', '-d', 'decoded',
                  's2', 't2', 'trans', 'align')
        assert (tmp_path / 'decoded').read_text(encoding='utf-8')

    def test_the_alignment_file_has_an_effect(self, tmp_path):
        (tmp_path / 's').write_bytes(b'a b\n')
        (tmp_path / 't').write_bytes(b'x y\n')
        (tmp_path / 'trans').write_bytes(b'a\tx\t0.5\t1\n')
        # The 6 columns written by lpu-word-align-train
        # (lpu-word-align-train が書き出す 6 列の形式)
        (tmp_path / 'align').write_bytes(
            b'2\t2\t1\t2\t0.99\t1\n2\t2\t2\t1\t0.99\t1\n')
        self._run(tmp_path, 'main_score', '-d', 'decoded',
                  's', 't', 'trans', 'align')
        assert (tmp_path / 'decoded').read_text(
            encoding='utf-8').split() == ['1-2', '2-1']

    @pytest.mark.parametrize('options', [[], ['--threshold', '0.1']])
    def test_scores_agree_with_the_training(self, tmp_path, options):
        '''Entries dropped from the files must not get extra probability

        They kept the initial uniform probability, so that the scores differed
        from the training and even became negative.

        ファイルから省かれた要素に、余分な確率を与えないこと。
        初期値の一様な確率が残り、スコアが学習時と食い違い、負にもなっていた。
        '''
        (tmp_path / 's').write_bytes(
            b'the cat sat\nthe dog sat\na cat ran\nthe dog ran\n')
        (tmp_path / 't').write_bytes(
            b'le chat assis\nle chien assis\nun chat couru\nle chien couru\n')
        self._run(tmp_path, 'main_train', *options, '-s', 'trained',
                  's', 't', 'trans', 'align')
        self._run(tmp_path, 'main_score', '-s', 'scored',
                  's', 't', 'trans', 'align')
        trained, scored = (
            [float(line) for line in (tmp_path / name).read_text().split()]
            for name in ('trained', 'scored'))
        assert min(scored) >= 0
        assert scored == pytest.approx(trained, abs=0.05)

    def test_the_rest_of_a_row_is_shared(self, tmp_path):
        import math
        (tmp_path / 's').write_bytes(b'a\n')
        (tmp_path / 't').write_bytes(b'z\n')
        # y and z share the remaining 0.4 of a. NULL is not listed, and stays
        # uniform over the 3 words.
        # (a の残り 0.4 を y と z で分ける。NULL は載っていないので、3 語の
        #  一様分布のまま)
        (tmp_path / 'trans').write_bytes(b'a\tx\t0.6\t1\nb\ty\t1.0\t1\n')
        self._run(tmp_path, 'main_score', '-s', 'scored', 's', 't', 'trans')
        assert float((tmp_path / 'scored').read_text()) == pytest.approx(
            -math.log((0.2 + 1 / 3) / 2))

    def test_words_made_of_spaces(self, tmp_path):
        (tmp_path / 's').write_bytes(b'a b\n')
        (tmp_path / 't').write_bytes(b'x\n')
        (tmp_path / 'trans').write_bytes(b' \tx\t0.9\t1\n')
        self._run(tmp_path, 'main_score', '--character', '-d', 'decoded',
                  's', 't', 'trans')
        # The space is the 2nd character of the source
        # (空白は原言語側の 2 文字目)
        assert (tmp_path / 'decoded').read_text(
            encoding='utf-8').split() == ['1-0']


class TestDifferentNumbersOfLines:
    '''Dropping the rest of the longer file must not go unnoticed

    長いほうの残りを、黙って捨てないこと。
    '''

    COMMANDS: ClassVar = {
        'clean': ('lpu.commands.clean_parallel', ['c.en', 'c.fr', 'out'], 'main'),
        'split': ('lpu.commands.random_split', [
            '--input', 'c.en', 'c.fr', '--suffixes', 'en', 'fr',
            '--tags', 'out', '--split-sizes', '*'], 'main'),
        'align': ('lpu.smt.align.ibm_models', ['c.en', 'c.fr', 'out'], 'main_train'),
    }

    @pytest.mark.parametrize('name', [
        'clean', 'split', pytest.param('align', marks=requires_smt)])
    @pytest.mark.parametrize('numbers', [(2, 3), (3, 2), (2, 2)])
    def test_a_warning_is_shown(self, tmp_path, name, numbers):
        for lang, number in zip(['en', 'fr'], numbers, strict=True):
            (tmp_path / f'c.{lang}').write_bytes(b'a b\n' * number)
        module, args, entry = self.COMMANDS[name]
        result = run_command(module, args, cwd=str(tmp_path), entry=entry)
        stderr = result.stderr.decode('utf-8', 'replace')
        assert result.returncode == 0, stderr
        if numbers == (2, 2):
            assert 'numbers of lines differ' not in stderr
        else:
            shorter = 'c.en' if numbers[0] == 2 else 'c.fr'
            assert f'{shorter} ended after 2 lines' in stderr
        if name != 'align':
            assert (tmp_path / ('c.out.en' if name == 'clean' else 'out.en')
                    ).read_bytes().count(b'\n') == 2
