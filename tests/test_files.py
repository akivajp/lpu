
'''Tests for lpu.common.files

lpu.common.files のテスト。
'''

import gzip
import io
import os
import types

import pytest

from lpu.common import files


@pytest.fixture
def corpus_text():
    '''A body large enough that gzip actually compresses it

    gzip が実際に圧縮されるだけの分量の本文。
    '''
    return ''.join(f'line{i}\n' for i in range(1000))


@pytest.fixture
def gz_path(tmp_path, corpus_text):
    # Written as bytes so that the content is identical on every platform
    # (text mode would translate "\n" into "\r\n" on Windows).
    # どのプラットフォームでも内容が同一になるようバイトで書き出す
    # (テキストモードでは Windows で "\n" が "\r\n" に変換される)。
    path = tmp_path / 'corpus.txt.gz'
    with gzip.open(str(path), 'wb') as f:
        f.write(corpus_text.encode('utf-8'))
    return path


@pytest.fixture
def plain_path(tmp_path, corpus_text):
    path = tmp_path / 'corpus.txt'
    path.write_bytes(corpus_text.encode('utf-8'))
    return path


class TestIsGzipped:
    def test_detects_gzip(self, gz_path):
        assert files.is_gzipped(str(gz_path))

    def test_rejects_plain_text(self, plain_path):
        assert not files.is_gzipped(str(plain_path))

    def test_rejects_missing_file(self, tmp_path):
        assert not files.is_gzipped(str(tmp_path / 'missing'))


class TestOpen:
    '''Transparent access to gzip files / gzip ファイルの透過アクセス'''

    def test_reads_gzip_transparently(self, gz_path, corpus_text):
        with files.open(str(gz_path), 'rt') as f:
            assert f.read() == corpus_text

    def test_reads_gzip_as_bytes(self, gz_path, corpus_text):
        with files.open(str(gz_path), 'rb') as f:
            assert f.read() == corpus_text.encode('utf-8')

    def test_reads_plain_text(self, plain_path, corpus_text):
        with files.open(str(plain_path), 'rt') as f:
            assert f.read() == corpus_text

    def test_writes_gzip_by_extension(self, tmp_path):
        path = tmp_path / 'out.gz'
        with files.open(str(path), 'wt') as f:
            f.write('hello\n')
        # The result must be readable as gzip / gzip として読めること
        with gzip.open(str(path), 'rt') as f:
            assert f.read() == 'hello\n'

    def test_detects_gzip_by_magic_number(self, tmp_path, gz_path,
                                          corpus_text):
        # a gzip file whose name does not end with .gz is still opened
        # transparently by checking the magic number
        # (拡張子が .gz でなくてもマジックナンバーにより
        #  透過的に gzip として開かれる)
        renamed = tmp_path / 'corpus.bin'
        renamed.write_bytes(gz_path.read_bytes())
        with files.open(str(renamed)) as f_in:
            # without a text mode flag the transparent open returns bytes
            # (テキストモード指定が無い場合、透過オープンはバイト列を返す)
            assert f_in.read() == corpus_text.encode('utf-8')


class TestGetContentSize:
    '''Regression tests for the uncompressed size / 展開後サイズの回帰テスト'''

    def test_returns_uncompressed_size_for_gzip(self, gz_path, corpus_text):
        '''The uncompressed size is read from the gzip ISIZE trailer

        0.2.x used gzip.read32(), which no longer exists, so this always
        returned -1 and silently disabled progress reporting over gzip.

        gzip の ISIZE フィールドから展開後サイズを読むこと。
        0.2.x は既に存在しない gzip.read32() を使っていたため常に -1 を返し、
        gzip に対する進捗表示が無言で無効化されていた。
        '''
        assert files.getContentSize(str(gz_path)) == len(corpus_text)

    def test_returns_file_size_for_plain_text(self, plain_path):
        expected = os.path.getsize(str(plain_path))
        assert files.getContentSize(str(plain_path)) == expected

    def test_returns_minus_one_for_missing_file(self, tmp_path):
        assert files.getContentSize(str(tmp_path / 'missing')) == -1


class TestRawSize:
    def test_returns_the_compressed_file_size(self, gz_path):
        '''rawsize reports the size on disk, not the expanded size

        0.2.x used seek(-1, 2) and was one byte short.

        rawsize は展開後ではなくディスク上のサイズを返すこと。
        0.2.x は seek(-1, 2) を使っており 1 バイト少なかった。
        '''
        expected = os.path.getsize(str(gz_path))
        f = files.open(str(gz_path), 'rb')
        try:
            assert files.rawsize(f) == expected
        finally:
            f.close()

    def test_does_not_disturb_the_read_position(self, plain_path):
        f = files.open(str(plain_path), 'rb')
        try:
            f.read(10)
            position = f.tell()
            files.rawsize(f)
            assert f.tell() == position
        finally:
            f.close()


class TestMisc:
    def test_get_ext(self):
        assert files.get_ext('a/b/c.txt') == '.txt'
        assert files.get_ext('a/b/c') == ''

    def test_test_file_raises_for_missing(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            files.testFile(str(tmp_path / 'missing'))

    def test_safe_make_dirs_is_idempotent(self, tmp_path):
        target = str(tmp_path / 'x' / 'y')
        files.safeMakeDirs(target)
        files.safeMakeDirs(target)
        assert os.path.isdir(target)

    def test_concat_into_expands_compressed_inputs(self, tmp_path, gz_path,
                                                   plain_path, corpus_text):
        out = tmp_path / 'merged.txt'
        files.concat_into([str(gz_path), str(plain_path)], str(out),
                          progress=False)
        assert out.read_text(encoding='utf-8') == corpus_text * 2

    def test_wait_file_returns_true_for_existing_file(self, plain_path):
        assert files.wait_file(str(plain_path), quiet=True)

    def test_wait_file_times_out(self, tmp_path):
        missing = str(tmp_path / 'missing')
        assert not files.wait_file(missing, interval=1, timeout=1, quiet=True)


class TestConcatInto:
    def test_accepts_a_single_path_string(self, tmp_path, plain_path,
                                          corpus_text):
        out = tmp_path / 'single.txt'
        files.concat_into(str(plain_path), str(out), progress=False)
        assert out.read_text(encoding='utf-8') == corpus_text

    def test_shows_progress(self, tmp_path, gz_path, plain_path,
                            corpus_text):
        out = tmp_path / 'merged_progress.txt'
        files.concat_into([str(gz_path), str(plain_path)], str(out),
                          progress=True)
        assert out.read_text(encoding='utf-8') == corpus_text * 2


class TestCastFile:
    def test_returns_the_given_file_object_itself(self, plain_path):
        with open(str(plain_path), encoding='utf-8') as f_in:
            assert files.castFile(f_in) is f_in

    def test_opens_a_path_string(self, plain_path, corpus_text):
        f_in = files.castFile(str(plain_path))
        try:
            assert f_in.read() == corpus_text
        finally:
            f_in.close()


class TestIsMode:
    def test_text_file_modes(self, plain_path):
        with open(str(plain_path), encoding='utf-8') as f_in:
            assert files.is_mode(f_in, 'r')
            assert files.is_mode(f_in, 'read')
            assert not files.is_mode(f_in, 'w')
            assert not files.is_mode(f_in, 'b')
            assert files.is_mode(f_in, 't')

    def test_binary_file_modes(self, gz_path):
        with files.open(str(gz_path)) as f_in:
            # GzipFile keeps a .mode attribute ('rb' on Python 3.13+, an
            # int (READ=1) on 3.12 or earlier)
            # (GzipFile は .mode 属性を持つ。Python 3.13 以降は 'rb' の
            #  文字列、3.12 以前は int (READ=1) になる)
            assert files.is_mode(f_in, 'b')
            assert not files.is_mode(f_in, 't')

    def test_int_mode_objects(self):
        # GzipFile on Python <= 3.12 reports .mode as an int
        # (Python 3.12 以前の GzipFile と同じく .mode が int のオブジェクト)
        reader = types.SimpleNamespace(mode=1)
        assert files.is_mode(reader, 'r')
        assert files.is_mode(reader, 'b')
        assert not files.is_mode(reader, 't')
        writer = types.SimpleNamespace(mode=2)
        assert files.is_mode(writer, 'w')
        assert files.is_mode(writer, 'b')

    def test_unknown_mode_returns_none(self, plain_path):
        with open(str(plain_path), encoding='utf-8') as f_in:
            assert files.is_mode(f_in, 'x') is None


class TestLoad:
    def test_loads_a_plain_file_into_a_buffer(self, plain_path, corpus_text):
        out = io.BytesIO()
        result = files.load(str(plain_path), out, progress=False)
        assert result is out
        assert out.tell() == 0
        assert out.read() == corpus_text.encode('utf-8')

    def test_loads_from_a_file_object(self, plain_path, corpus_text):
        with open(str(plain_path), 'rb') as f_in:
            out = files.load(f_in, io.BytesIO(), progress=False)
        assert out.read() == corpus_text.encode('utf-8')

    def test_expands_a_gzip_file(self, gz_path, corpus_text):
        out = io.BytesIO()
        result = files.load(str(gz_path), out, progress=False)
        assert isinstance(result, gzip.GzipFile)
        assert result.myfileobj is out
        assert result.read() == corpus_text.encode('utf-8')

    def test_load_to_buffer(self, plain_path, corpus_text, gz_path):
        buf = files.load_to_buffer(str(plain_path), progress=False)
        assert buf.read() == corpus_text.encode('utf-8')
        buf = files.load_to_buffer(str(gz_path), progress=False)
        assert isinstance(buf, gzip.GzipFile)
        assert buf.read() == corpus_text.encode('utf-8')

    def test_load_to_temp_named(self, plain_path, corpus_text):
        temp = files.load_to_temp(str(plain_path), progress=False)
        try:
            assert temp.read() == corpus_text.encode('utf-8')
        finally:
            temp.close()

    def test_load_to_temp_unnamed(self, plain_path, corpus_text):
        temp = files.load_to_temp(str(plain_path), progress=False,
                                  named=False)
        try:
            assert temp.read() == corpus_text.encode('utf-8')
        finally:
            temp.close()

    def test_load_with_progress(self, plain_path, corpus_text):
        out = io.BytesIO()
        files.load(str(plain_path), out, progress=True)
        assert out.read() == corpus_text.encode('utf-8')


class TestRawPosition:
    def test_rawfile_of_gzip_returns_the_underlying_file(self, gz_path):
        with files.open(str(gz_path)) as f_in:
            raw = files.rawfile(f_in)
            # gzip.open() opens the file through the builtins, so the raw
            # stream of a GzipFile is its BufferedReader
            # (gzip.open() は組み込みの open 経由で開くため、GzipFile の
            #  raw ストリームは BufferedReader になる)
            assert raw is f_in.myfileobj
            assert isinstance(raw, io.BufferedReader)

    def test_rawfile_of_a_text_file_returns_the_binary_stream(
            self, plain_path):
        with open(str(plain_path), encoding='utf-8') as f_in:
            raw = files.rawfile(f_in)
            # the .buffer chain of a TextIOWrapper ends at its BufferedReader
            # (TextIOWrapper の .buffer 辿りの終点は BufferedReader)
            assert isinstance(raw, io.BufferedReader)

    def test_rawsize_returns_minus_one_for_unsupported_objects(self):
        # a plain object without a .buffer chain and no IOBase interface
        # raises inside rawfile, which is caught and reported as -1
        # (myfileobj / buffer / IOBase のいずれでも無いオブジェクトは
        #  rawfile 内で例外となり、rawsize は -1 を返す)
        assert files.rawsize(object()) == -1

    def test_rawtell_tracks_the_raw_position(self, plain_path):
        size = os.path.getsize(str(plain_path))
        with files.open(str(plain_path), 'rb') as f_in:
            assert files.rawtell(f_in) == 0
            assert files.rawremain(f_in) == size
            f_in.read(10)
            assert files.rawtell(f_in) == 10
            assert files.rawremain(f_in) == size - 10


class TestSafeMakeDirs:
    def test_does_not_raise_when_a_file_exists(self, tmp_path):
        conflict = tmp_path / 'conflict'
        conflict.write_text('x')
        files.safeMakeDirs(str(conflict))
        assert conflict.is_file()


class TestWaitFiles:
    def test_treats_a_negative_interval_as_one(self, plain_path):
        assert files.wait_file(str(plain_path), interval=-1, quiet=True)

    def test_accepts_a_single_path_string(self, plain_path):
        files.wait_files(str(plain_path), interval=1, quiet=True)

    def test_accepts_a_list_of_paths(self, tmp_path):
        paths = []
        for i in range(2):
            path = tmp_path / f'file{i}'
            path.write_text('x')
            paths.append(str(path))
        files.wait_files(paths, interval=1, quiet=True)


def _symlinks_available(tmp_path):
    '''Report whether this platform lets the test process create a symlink

    このプラットフォームでテストプロセスがシンボリックリンクを作れるか
    を返す。Windows では既定で特権が必要なため作れないことがある。
    '''
    target = tmp_path / '_symlink_probe_target'
    target.write_text('x')
    link = tmp_path / '_symlink_probe_link'
    try:
        os.symlink(str(target), str(link))
    except OSError:
        return False
    os.remove(str(link))
    os.remove(str(target))
    return True


class TestSafeRemove:
    def test_removes_an_existing_file(self, tmp_path):
        path = tmp_path / 'victim'
        path.write_text('x')
        assert files.safe_remove(str(path)) == 1
        assert not path.exists()

    def test_reports_zero_for_a_missing_file(self, tmp_path):
        # 存在しないことはエラーではなく「0 件削除」として返すこと
        assert files.safe_remove(str(tmp_path / 'missing')) == 0

    def test_expands_a_wildcard(self, tmp_path):
        for i in range(3):
            (tmp_path / f'part{i}.txt').write_text('x')
        (tmp_path / 'keep.dat').write_text('x')
        assert files.safe_remove(str(tmp_path / '*.txt')) == 3
        assert (tmp_path / 'keep.dat').exists()

    def test_a_wildcard_matching_nothing_removes_nothing(self, tmp_path):
        assert files.safe_remove(str(tmp_path / '*.absent')) == 0


class TestSafeCopy:
    def test_copies_the_content(self, tmp_path):
        src = tmp_path / 'src'
        src.write_text('content')
        dst = tmp_path / 'dst'
        assert files.safe_copy(str(src), str(dst))
        assert dst.read_text() == 'content'

    def test_reports_false_for_a_missing_source(self, tmp_path):
        assert files.safe_copy(str(tmp_path / 'missing'), str(tmp_path / 'dst')) is False
        assert not (tmp_path / 'dst').exists()

    def test_replaces_an_existing_destination(self, tmp_path):
        src = tmp_path / 'src'
        src.write_text('new')
        dst = tmp_path / 'dst'
        dst.write_text('old')
        assert files.safe_copy(str(src), str(dst))
        assert dst.read_text() == 'new'

    def test_replaces_a_symlink_destination_without_following_it(self, tmp_path):
        # コピー先がシンボリックリンクのとき、リンク先を書き換えてしまわず
        # リンク自体を実体で置き換えること
        if not _symlinks_available(tmp_path):
            pytest.skip('symbolic links are not available on this platform')
        src = tmp_path / 'src'
        src.write_text('new')
        victim = tmp_path / 'victim'
        victim.write_text('must not change')
        dst = tmp_path / 'dst'
        os.symlink(str(victim), str(dst))
        assert files.safe_copy(str(src), str(dst))
        assert dst.read_text() == 'new'
        assert not os.path.islink(str(dst))
        assert victim.read_text() == 'must not change'


class TestSafeLink:
    def test_links_to_the_same_content(self, tmp_path):
        src = tmp_path / 'src'
        src.write_text('content')
        dst = tmp_path / 'dst'
        assert files.safe_link(str(src), str(dst))
        assert dst.read_text() == 'content'

    def test_reports_false_for_a_missing_source(self, tmp_path):
        assert files.safe_link(str(tmp_path / 'missing'), str(tmp_path / 'dst')) is False

    def test_falls_back_to_a_symbolic_link(self, tmp_path, monkeypatch):
        # ハードリンクを作れない環境 (ファイルシステムを跨ぐ場合など) では
        # シンボリックリンクに切り替わること
        if not _symlinks_available(tmp_path):
            pytest.skip('symbolic links are not available on this platform')

        def refuse(*args, **kwargs):
            raise OSError('cross-device link')

        monkeypatch.setattr(os, 'link', refuse)
        src = tmp_path / 'src'
        src.write_text('content')
        dst = tmp_path / 'dst'
        assert files.safe_link(str(src), str(dst))
        assert os.path.islink(str(dst))
        assert dst.read_text() == 'content'

    def test_propagates_when_neither_link_kind_works(self, tmp_path, monkeypatch):
        # 両方失敗する場合は握り潰さず送出すること
        def refuse(*args, **kwargs):
            raise OSError('refused')

        monkeypatch.setattr(os, 'link', refuse)
        monkeypatch.setattr(os, 'symlink', refuse)
        src = tmp_path / 'src'
        src.write_text('content')
        with pytest.raises(OSError):
            files.safe_link(str(src), str(tmp_path / 'dst'))


class TestSafeRename:
    def test_renames_the_file(self, tmp_path):
        src = tmp_path / 'src'
        src.write_text('content')
        dst = tmp_path / 'dst'
        assert files.safe_rename(str(src), str(dst))
        assert not src.exists()
        assert dst.read_text() == 'content'

    def test_replaces_an_existing_destination(self, tmp_path):
        # os.rename と違い、改名先が存在しても全プラットフォームで成功すること
        src = tmp_path / 'src'
        src.write_text('new')
        dst = tmp_path / 'dst'
        dst.write_text('old')
        assert files.safe_rename(str(src), str(dst))
        assert dst.read_text() == 'new'
        assert not src.exists()

    def test_reports_false_for_a_missing_source(self, tmp_path):
        assert files.safe_rename(str(tmp_path / 'missing'), str(tmp_path / 'dst')) is False
        assert not (tmp_path / 'dst').exists()


class TestQuietMode:
    def test_a_path_is_opened_in_quiet_mode(self, monkeypatch, tmp_path):
        from lpu.common import progress
        monkeypatch.setenv('LPU_QUIET', '1')
        source = tmp_path / 'source.txt'
        source.write_bytes(b'l1\nl2\n')
        assert list(progress.view(str(source))) == ['l1\n', 'l2\n']
        target = tmp_path / 'target.txt'
        files.concat_into([str(source)], str(target))
        assert target.read_bytes() == b'l1\nl2\n'


class TestSafeCopyKeepsTheData:
    @pytest.mark.parametrize('func', [files.safe_copy, files.safe_link])
    def test_the_same_path(self, tmp_path, func):
        path = tmp_path / 'data'
        path.write_bytes(b'data')
        assert func(str(path), str(path))
        assert path.read_bytes() == b'data'

    @pytest.mark.skipif(os.name == 'nt', reason='requires symbolic links')
    @pytest.mark.parametrize('func', [files.safe_copy, files.safe_link])
    def test_a_symbolic_link_to_the_destination(self, tmp_path, func):
        path = tmp_path / 'data'
        path.write_bytes(b'data')
        (tmp_path / 'link').symlink_to(path)
        assert func(str(tmp_path / 'link'), str(path))
        assert path.read_bytes() == b'data'

    def test_a_failed_copy_keeps_the_destination(self, tmp_path, monkeypatch):
        def fail(src, dst):
            raise OSError('No space left on device')
        monkeypatch.setattr(files.shutil, 'copy2', fail)
        (tmp_path / 'src').write_bytes(b'new')
        (tmp_path / 'dst').write_bytes(b'old')
        with pytest.raises(OSError, match='No space'):
            files.safe_copy(str(tmp_path / 'src'), str(tmp_path / 'dst'))
        assert (tmp_path / 'dst').read_bytes() == b'old'
        assert sorted(os.listdir(tmp_path)) == ['dst', 'src']

    @pytest.mark.skipif(os.name == 'nt', reason='requires symbolic links')
    def test_the_fallback_link_reaches_a_relative_source(self, tmp_path,
                                                         monkeypatch):
        def fail(src, dst):
            raise OSError('Invalid cross-device link')
        monkeypatch.setattr(files.os, 'link', fail)
        monkeypatch.chdir(tmp_path)
        (tmp_path / 'src').write_bytes(b'data')
        (tmp_path / 'sub').mkdir()
        assert files.safe_link('src', 'sub/link')
        assert (tmp_path / 'sub' / 'link').read_bytes() == b'data'


def test_gzip_text_is_decoded_like_plain_text(tmp_path):
    '''非圧縮と gzip で、不正なバイト列を含むテキストが同じ結果になること。'''
    data = '日本語'.encode() + b'\xff\n'
    (tmp_path / 'plain').write_bytes(data)
    with gzip.open(tmp_path / 'text.gz', 'wb') as fobj:
        fobj.write(data)
    contents = []
    for name in ['plain', 'text.gz']:
        with files.open(str(tmp_path / name), 'rt') as fobj:
            contents.append(fobj.read())
    assert contents == ['日本語\\xff\n'] * 2
