# LPU

![test](https://github.com/akivajp/lpu/actions/workflows/test.yml/badge.svg)
![version](https://img.shields.io/pypi/v/lpu.svg)
![python](https://img.shields.io/pypi/pyversions/lpu.svg)
![license](https://img.shields.io/pypi/l/lpu.svg)

`LPU` (Language Processing Utilities) は、言語処理向けのユーティリティ
クラス・関数を集めたパッケージです。

English documentation is available in [README.md](README.md).

## 動作要件

- Python 3.11 以降

コア機能は標準ライブラリのみに依存します。
[オプション機能](#オプション機能) に挙げた機能のみ `smt` / `trie`
エクストラを追加で必要とします。

## インストール

### PyPI から

```shell
$ pip install lpu
```

単語アライメントモデルも利用する場合:

```shell
$ pip install 'lpu[smt]'
```

Double-Array Trie も利用する場合:

```shell
$ pip install 'lpu[smt,trie]'
```

### GitHub の master から

```shell
$ pip install 'lpu[smt,trie] @ git+https://github.com/akivajp/lpu.git'
```

## モジュール

### lpu.common.config

値を継承でき、JSON に書き出せる設定クラス。引数の多い関数を
呼び出すときに便利です。

```python
from lpu.common.config import Config

conf = Config({'threshold': 0.5, 'nested': {'depth': 3}})
conf.update(threshold=0.8)
print(conf.data.threshold)   # 0.8
print(conf['nested.depth'])  # 3
print(conf.to_json())        # {"threshold": 0.8, "nested": {"depth": 3}}
```

`Config` は 2 層構造を持ちます。位置引数で渡した値は継承層 (base) に入り、
その後に代入した値は上書き層 (main) に入ります。`to_dict()` は上書き層
のみを返すため、継承層も含めるには `upstream=True` を指定します
(`to_json()` は既定で含めます)。

### lpu.common.environ

環境変数をスタックとして扱うモジュール。デバッグモードのような
グローバル設定を一時的に変更して元に戻す用途に使えます。

```python
import os
from lpu.common import environ

with environ.push(LPU_DEBUG='1') as layer:
    layer.set('MY_SETTING', 'temporary')
    ...
# ここで両方の変数が復元される
```

復元の対象になるのは `set()` 経由 (または `push()` の引数) で設定した
変数のみです。

### lpu.common.files

ファイル入出力の補助関数。gzip ファイルへの透過的なアクセスを含みます。

```python
from lpu.common import files

# 拡張子とマジックナンバーで判定し、非圧縮/gzip を同じように開く
with files.open('corpus.txt.gz', 'rt') as f:
    for line in f:
        ...

files.getContentSize('corpus.txt.gz')  # 展開後のサイズ
files.wait_file('lockfile', timeout=60)

# safe_* 系は、対象が存在しないことをエラーとせず戻り値で伝え、
# それ以外の OSError はそのまま送出します
files.safe_remove('workdir/*.tmp')        # 削除した件数を返す
files.safe_copy('model.bin', 'model.bak')
files.safe_link('model.bin', 'latest')    # ハードリンク、不可ならシンボリックリンク
files.safe_rename('model.tmp', 'model.bin')  # 改名先が存在しても置き換える
```

### lpu.common.logging

標準 `logging` を拡張したロガー。色付き出力と、環境変数による制御に
対応します。

```python
from lpu.common import logging

logger = logging.getColorLogger(__name__)
with logging.using_config(__name__, debug=True):
    some_variable = 42
    logger.debug_print(some_variable)   # some_variable => int(42)
```

`debug_print` は呼び出し元のソース行を解析し、値の前に元の式を付けて
出力します。ログレベルは環境変数
`LPU_DEBUG` / `DEBUG` および `LPU_QUIET` / `QUIET` に従います。

### lpu.common.progress

ファイルオブジェクトやイテレータに対する進捗表示 (プログレスバー)。

```python
from lpu.common import files, progress

# gzip ファイルの進捗は圧縮ストリーム上の位置で測るため、
# 事前に全体を展開しなくても進捗率が分かる
for line in progress.view(files.open('corpus.txt.gz', 'rb'), 'loading'):
    ...

for item in progress.view(iter(range(1000)), 'processing'):
    ...
```

### lpu.common.text

`bytes` と `str` の相互変換。`to_str` (不正なバイト列を許容)、
`to_unicode` (厳密)、`to_bytes` を提供します。

### lpu.common.numbers

`toNumber` は整数に十分近い値を `int` に変換します。
`intToBytes` / `intFromBytes` も含みます。

### lpu.common.colors

`put_color` はテキストを ANSI エスケープシーケンスで囲みます。

### lpu.common.validation

`check_argument_type` は引数の型を調べ、合わなければ、期待する型を並べた
読みやすいメッセージを付けて `TypeError` を送出します。

### lpu.common.vocab

`StringEnumerator` は文字列と連番 ID を相互変換します。
フレーズ単位の補助関数 (`phrase2id`, `id2phrase`, `phraseMap`) は
Double-Array Trie を用いるため `trie` エクストラが必要ですが、
`StringEnumerator` 自体には不要です。

`IDMap` は同じ考え方をより高機能にした語彙クラスです。特殊記号
`<pad>` / `<s>` / `</s>` / `<unk>` を予約し、各トークンの出現頻度を数え、
高頻度語だけを残したり、テキストファイルに保存・読み込みしたりできます。

```python
from lpu.common.vocab import IDMap, LabelMap

idmap = IDMap()
idmap.feed_corpus('train.tsv', 0)   # 0 列目を 1 行ずつ投入する
idmap.truncate(32000)               # 特殊記号 + 高頻度語のみ残す
idmap.save('vocab.txt')

ids = idmap.encode('the cat', add_symbols=True)  # bos / eos で囲む
idmap.decode(ids)                               # 'the cat'
```

`LabelMap` はラベルフィールド向けの `IDMap` で、1 つのフィールドに重み付きの
複数ラベル (`positive:3 negative:1`) を書けます。`str2dist()` はこれを
正規化した確率分布に、`str2score()` は数値ラベルの期待値に変換します。

```python
labels = LabelMap()
labels.feed_field('positive negative')
labels.str2dist('positive:3 negative:1')  # [0.75, 0.25]
```

### lpu.data_structs.trees

木構造の表現と操作。`TreeNode`、`parseSExpression`、
`calcEditDistance` (系列の編集距離)、`calcTreeEditDistance` を提供します。

```python
from lpu.data_structs import trees

tree = trees.TreeNode.fromS('(S (NP the cat) (VP sat))')
trees.calcEditDistance('kitten', 'sitting')                       # 3
trees.calcTreeEditDistance('(S (NP a))', '(S (NP b))')            # 1
```

### lpu.metrics

機械翻訳の評価指標 (`bleu`, `ribes`) とランキングの評価指標 (`ranking`)。

```python
from lpu.metrics import bleu, ribes

ref = 'the cat sat on the mat'.split()
hyp = 'the cat sat on a mat'.split()
bleu.eval_bleu(ref, hyp, 4)
ribes.eval_ribes(ref, hyp)
```

`bleu` は文単位の簡易実装で、独自のトークナイズは行いません。
論文等に載せる比較可能なスコアには
[sacrebleu](https://github.com/mjpost/sacrebleu) を使ってください。
`ribes` は Isozaki et al. (2010) に従い
`NKT * P**alpha * BP**beta` を計算します。

`ranking` は正解アイテムの順位列からランカーを評価します。順位は 1 始まりで、
`None` は「ランキングに現れなかった」ことを表します。

```python
from lpu.metrics import ranking

ranks = [1, 2, None, 4]
ranking.calc_precision_at_k(ranks, 1)      # 0.25
ranking.calc_mean_reciprocal_rank(ranks)   # 0.4375
```

## オプション機能

以下は `smt` エクストラ (`pip install 'lpu[smt]'`) と、コンパイル済み
ビルドを必要とします。エクストラにより `numpy` が入ります。
Double-Array Trie はさらに `pycedar` を必要とし、`trie` エクストラ
(`pip install 'lpu[smt,trie]'`) で導入されます。Windows では、Windows 向けの
wheel を提供している版の `pycedar` (0.6.3 など) が必要です。

### lpu.data_structs.trie

Double-Array Trie による辞書と ID マップ。`IDMap`、`TwoWayIDMap`、
`Dict` を提供します。

### lpu.smt.align.ibm_models

IBM モデル (Model 1 / Model 2) に基づく単語アライメントの学習と推定。

### lpu.smt.trans_models

Moses / Travatar 形式のフレーズテーブル・ルールテーブルに対する
レコード、テーブル、各種操作。ピボット翻訳のためのフレーズテーブル
三角測量 (triangulation) を含みます。

これらは統計的機械翻訳 (SMT) 時代の研究成果であり、参照用として
維持しています。現在の単語アライメント用途では `fast_align` /
`awesome-align` / `SimAlign` などが一般的な選択肢です。

## コマンド

LPU をインストールすると、次のコマンドも使えるようになります。

### lpu-abspath

```shell
$ lpu-abspath [-h] filepath [filepath ...]
```

指定したファイル・ディレクトリの絶対パスを取得します。

### lpu-clean-parallel

```shell
$ lpu-clean-parallel [-h] [--min min_length] [--max max_length] \
    [--ratio ratio] [--target-directory directory_path] [--escape] \
    [--normalize] [--keep-invalid] filepath [filepath ...] output_tag
```

対訳コーパスから、長さや長さの比が範囲を外れる文の組を取り除きます。言語間の
行の対応は保たれます。既定では、どれかの言語が空か 80 語を超える組を取り除きます
(`--min` と `--max` で変えられます)。長さの比は `--ratio` を指定したときだけ調べます。
`--escape` は `--normalize` と一緒に指定したときに働きます。

不正な UTF-8 を含む行は、全言語から取り除き、警告を出します。`--keep-invalid` を
付けると、不正なバイトを `\xff` のような文字列に置き換えて残します。

### lpu-dialog

```shell
$ lpu-dialog [-h] [--exist filepath] [--continue] [--yes] [--no]
```

条件に応じてメッセージを表示し、ユーザーの応答を待ちます。

### lpu-exec-parallel

```shell
$ lpu-exec-parallel [-h] [--input filepath] [--output filepath] \
    [--splitsize num_lines] [--chunks num_files] [--threads num_threads] \
    [--tmpdir directory_path] [--verbose] [--interval seconds] \
    [--retry-failed] command
```

対象ファイルを分割して、コマンドを複数プロセスで実行します。コマンドは
担当分を標準入力から読み、結果を標準出力に書きます。コマンドが 0 以外の
終了コードで終わると、警告を出し、出力は結合したうえで、`lpu-exec-parallel` も
終了コード 1 で終わります。

作業ディレクトリ (既定は `./tmp-出力ファイル名`) は実行後も残り、同じ場所で
もう一度実行すると、処理済みの部分は飛ばされます。最初からやり直すときや、
強制終了した後の実行が待ち続けて進まないときは、削除してください。

前回の実行が終わっていて、出力ファイルが無いときや、出力先が別のファイルか
標準出力のときは、前回の結果から出力を書きます。このとき、入力かコマンドが前回と
違うと、エラーで止まります。

コマンドが失敗した部分も飛ばします。`--retry-failed` を付けると、その部分だけを
やり直し、出力全体を書き直します。入力・分割のしかた・コマンドが前回と違うと、
エラーで止まります。コマンドから呼び出すスクリプトの中身の変更には気づけません。

### lpu-guess-langcode

```shell
$ lpu-guess-langcode [-h] filepath [filepath ...]
```

ファイル名から言語コードを推測します。

### lpu-progress

```shell
$ lpu-progress [-h] [--lines] [--refresh seconds] [--header string] \
    [filepath [filepath ...]]
```

ファイルや標準入力の内容をそのまま標準出力に流しながら、進捗を表示します。

### lpu-random-split

```shell
$ lpu-random-split [-h] --input filepath [filepath ...] \
    [--prefixes prefix [prefix ...]] [--suffixes suffix [suffix ...]] \
    --tags tag [tag ...] --split-sizes size [size ...] [--ignore-empty] \
    [--quiet] [--debug] [--random-seed seed] [--ids [suffix]]
```

対訳コーパスをランダムに複数へ分割します。言語間の行の対応は
保たれます。`--prefixes` か `--suffixes` のいずれかが必要です。

`--split-sizes` には、行数、1 未満の割合 (`0.1` など)、残りのすべてを表す `*` を
指定できます。`*` は、シェルに展開されないように `'*'` と書いてください。

### lpu-wait-files

```shell
$ lpu-wait-files [-h] [--quiet] [--debug] [--delay seconds] \
    [--interval seconds] [--timeout seconds] filepath [filepath ...]
```

指定したファイルが見つかるまで待機します。1つでも時間切れになると、終了コードは
1 になります。

### 単語アライメント系コマンド

```shell
$ lpu-word-align-train [-h] [--save-scores filepath] \
    [--decode-align filepath] [--iteration-limit num_iterations] \
    [--threshold min_probability] [--nbest integer] [--character] \
    [--debug] [--quiet] src_path trg_path save_trans_path [save_align_path]

$ lpu-word-align-score [-h] [--save-scores filepath] \
    [--decode-align filepath] [--character] [--debug] [--quiet] \
    src_path trg_path trans_path [align_path]
```

対訳コーパスで IBM 単語アライメントモデルを学習し、学習済みモデルで
アライメントのスコア計算やデコードを行います。`smt` エクストラが必要です。
`--quiet` は進捗を隠しますが、エラーは表示します。

スコアは目的言語の1語あたりの交差エントロピーで、低いほど良い対訳です。
`align_path` を渡すと、`lpu-word-align-score` のスコアは、学習時の
`--save-scores` とほぼ同じになります。学習は `--threshold` を超え `--nbest` に
入る要素だけを書き出すため、完全には一致しません。残りの確率は、書き出されて
いない要素に等分します。`align_path` が無いと、位置の対応をすべて同じ確率と
みなすので、スコアは高くなります。

学習に使うメモリーは、最も長い文の語数の 4 乗に比例して増えます。両言語とも 80 語
なら約 1 GB、160 語ならその 16 倍です。長い文が 1 つあるだけでこの量になるので、
先に `lpu-clean-parallel --max` で取り除いてください。

### フレーズ/ルールテーブル系コマンド

```shell
$ lpu-smt-convert-extract [-h] ...
$ lpu-smt-filter [-h] ...
$ lpu-smt-make-glue-rules [-h] ...
$ lpu-smt-normalize [-h] ...
$ lpu-smt-triangulate [-h] ...
```

Moses / Travatar 形式のフレーズテーブル・ルールテーブルに対する操作です。
`lpu-smt-triangulate` はピボット言語を共有する 2 つのテーブルから
ピボットフレーズテーブルを構築します。`smt` エクストラが必要です。
`lpu-smt-normalize` と `lpu-smt-triangulate` には `trie` エクストラも必要です。
各コマンドのオプションは `--help` を参照してください。

## 開発

```shell
$ uv sync
$ uv run pytest
```

テストは editable ビルドに対して実行されるため、C 拡張も実際に動作
検証されます。拡張・`numpy`・`pycedar` を必要とするテストは、それらが
利用できない場合は自動的にスキップされます。

C 拡張を一切ビルドせずにインストールする場合:

```shell
$ LPU_NO_EXTENSIONS=1 pip install .
```

## ライセンス

MIT。[LICENSE](LICENSE) を参照してください。
