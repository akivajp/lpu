# Changelog

日本語版は [CHANGELOG.ja.md](CHANGELOG.ja.md) にあります。

## 0.7.2 (2027-01-03)

### Fixed

- `lpu-exec-parallel` exited with 0 without writing the output when the
  previous run had finished in the same working directory: after the output was
  removed, for another `--output` with the same `--tmpdir`, and for every second
  run that writes to stdout. It writes the output from the previous results now.
  If the input or the command is different, it stops with an error instead,
  since the results are not those of this run.
- `lpu-exec-parallel` warns that it did not compare the input when it reuses the
  results of a previous run for an input from a pipe.
- `lpu-random-split` exited with 0 and left only one of the parts when several
  of them had the same output path, such as with the same prefix for every input
  or a repeated tag. It stops with an error before writing anything now, and
  also when a file of `--ids` is the same as an input.
- `lpu-word-align-train` emptied the existing output files and ended in an
  unrelated `TypeError` when a long sentence took more memory than available. It
  keeps the files, and tells the length of the sentence and the memory needed.
- `lpu-smt-normalize` divided the features of the first `|COL|` target, `0egfp`
  and `0fgep`, by the totals of `egfp` and `fgep`.
- `lpu-guess-langcode` took `gz`, `xz` and numbers for a language code, as in
  `corpus.en.gz` and `train.en.01`.
- `copy.deepcopy()` and `pickle` failed for `Config` on Python 3.13, and could
  crash the process.
- `IDMap`, `TwoWayIDMap` and `Dict` of `lpu.data_structs.trie` could give two
  keys the same ID, after a key was removed and another one was rejected (with
  NUL or a lone surrogate). In `Dict`, the value of one key replaced that of the
  other.
- `parseSExpression()`, `TreeNode.fromS()` and `calcTreeEditDistance()` read
  another tree without an error when there was no space between parentheses, as
  in `(S (NP a)(VP b))`, when the tree was indented with line breaks or tabs, or
  when it began with a space. `calcTreeEditDistance()` failed for an empty
  string.
- `eval_ribes()` gave a lower score when only one of the sentences was a tuple.

## 0.7.1 (2027-01-03)

0.7.0 was tagged but never published, because its 32-bit Windows wheels failed
to build. This release contains all of its changes.

### Fixed

- The 32-bit Windows wheels are built again. numpy 2.6.0 has no wheels for that
  platform, so install the extra there with
  `pip install --prefer-binary "lpu[smt]"`.

## 0.7.0 (2027-01-03)

### Changed

- **Python 3.11 or later is required.** Support for Python 3.10 ended in
  October 2026. On Python 3.10, pip keeps installing 0.6.4.

## 0.6.4 (2026-12-27)

### Fixed

- Data was lost when the output was the same file as the input:
  `lpu-random-split`, `lpu-smt-filter`, `lpu-smt-normalize`,
  `lpu-smt-convert-extract`, `lpu-smt-make-glue-rules` and
  `files.concat_into()` emptied it. They stop with an error now.
  `safe_copy()` and `safe_link()` do nothing in that case, and `safe_copy()`
  keeps the old output when it fails.
- `lpu-random-split` with `*` could put the same lines into several splits,
  when the other sizes exceeded the number of lines.
- `lpu-random-split --ignore-empty` dropped the lines having invalid UTF-8 in
  the 2nd file or later, or in any file with `--quiet`. They are kept as they
  are now.
- `lpu-exec-parallel` waited forever when run again after a wrong input path,
  an empty input or an interruption, and joined unfinished outputs when several
  workers shared a directory. It passes the bytes of the input unchanged now,
  whatever their encoding and line endings are. It still waits forever on a
  working directory left by a killed process or by an interrupted 0.6.3: remove
  the directory before running it again.
- `lpu-clean-parallel` ignored `--ratio`, exited with 0 on a full disk with the
  sides no longer aligned, ignored `-D` for absolute paths, and dropped every
  line of a gzip file. `--ratio` has no default: the documented 9.0 was never
  applied.
- Behavior change: `lpu-clean-parallel` drops the lines with invalid UTF-8
  from every file, whichever file has them, and warns with their number. Those
  in the 1st file used to be kept, silently rewritten with escapes such as
  `\xff`. `--keep-invalid` keeps them in that form.
- `lpu-word-align-train` crashed on a target sentence longer than all the
  source sentences, and could not read a gzip file on the target side.
- `lpu-word-align-score` ignored the alignment file written by
  `lpu-word-align-train`, and rejected `--decode-align` alone.
- `lpu-word-align-score` gave scores different from the training, even negative
  ones. The entries that the training does not write had kept the initial
  uniform probability, so the probabilities summed up to more than 1. They
  share the probability left over now. Scores change from those of 0.6.3, and
  get much higher for sentences with words unseen in the training.
- `lpu-smt-filter` and others rewrote features such as `glue=1` into
  `glue=2.718281828459045`.
- Some commands exited with 0 after a failure. They exit with 1 now:
  `lpu-wait-files` on a timeout, `lpu-random-split` for wrong options,
  `lpu-exec-parallel` for wrong options and when the command failed on any part
  (the outputs are still joined), `lpu-word-align-score` for any error, and
  `lpu-word-align-train` for an error during the training.
- `lpu-wait-files` ignored `--delay` and `--quiet`.
- Behavior change: `lpu-word-align-train --quiet` hides the steps of the
  training and the progress of loading too. Warnings about the input and errors
  are still shown. `LPU_QUIET=1` works as well now. Leave out `--quiet` to see
  the steps as before.
- `lpu-dialog` printed the question endlessly at the end of the input. That
  counts as a refusal now.
- `lpu-progress` ended in a traceback with `| head`, and showed more than 100%
  for gzip files.
- `lpu-progress` showed and passed on nothing until 10 MB had arrived, or the
  input ended. Slow input is passed on as it arrives now.
- `lpu-clean-parallel`, `lpu-random-split` and the word alignment commands warn
  when the files have different numbers of lines. The rest of the longer ones is
  ignored, as before.
- With `LPU_QUIET=1` or `--quiet`, commands that show a progress read the path
  itself instead of the file.
- `TwoWayIDMap.id2str()` crashed the process for an ID out of range. It raises
  an `IndexError` now. Looking up a key in `Dict` no longer scans all of them.
- The edit distance between trees whose leaves have parentheses was always 0,
  and `eval_bleu()` failed for an empty hypothesis.
- gzip text is read as UTF-8 like plain text, not in the encoding of the locale.

### Added

- `lpu-exec-parallel --retry-failed` runs the command again only on the parts
  where it failed in the previous run. It stops with an error if the input, the
  split, or the command of the other parts has changed. Without the option,
  nothing changes: the failed parts are still skipped.
- `lpu-exec-parallel` warns when it reuses the results of a previous run
  although the input or the command has changed.

## 0.6.3 (2026-12-23)

### Fixed

- `lpu-exec-parallel` no longer needs `cat`. Where it is missing, as on a
  plain Windows, the output files were never created and the command waited
  for them forever.
- `lpu-exec-parallel` logs a warning when the command exits with a non-zero
  status. A failure used to go unreported. The exit status of
  `lpu-exec-parallel` itself is unchanged.
- The `--help` of `lpu-smt-normalize` showed the description of
  `lpu-smt-triangulate`, and that of `lpu-exec-parallel` described `%1` and
  `%2` placeholders that do not exist. Several typos are fixed as well.
- `lpu-smt-normalize`, `lpu-smt-triangulate` and the phrase/rule tables failed
  with an `OverflowError` on 32-bit Windows, where the node ids of `pycedar`
  did not fit in the type that received them.
- The annotation of `makeRecord` in `lpu.common.logging` follows the current
  typeshed, which mypy 2.5 reports otherwise.

### Changed

- The `trie` extra is now tested on Windows, since `pycedar` publishes
  Windows wheels. The README no longer lists it as unavailable there.
- The README states that `lpu-smt-normalize` and `lpu-smt-triangulate` need
  the `trie` extra.

## 0.6.2 (2026-10-16)

### Added

- Python 3.15 support: wheels for CPython 3.15 on every platform, and 3.15
  in the Linux and macOS test matrix and the classifiers. pycedar 0.6.3
  publishes 3.15 wheels as well, so the `trie` extra installs without a
  compiler.

## 0.6.1 (2026-10-16)

### Changed

- The release wheels are built with cibuildwheel 4.3.1 (was 4.2.1). The
  set of target interpreters is unchanged (CPython 3.10 to 3.14); the
  library code is identical to 0.6.0.

## 0.6.0 (2026-09-20)

### Added

- `lpu.common.vocab` gained `IDMap` and `LabelMap`, ported from an
  unpublished PyTorch research codebase of the author. `IDMap` is a
  vocabulary that reserves the special symbols `<pad>` / `<s>` / `</s>` /
  `<unk>`, counts token frequencies, can be truncated to the most frequent
  tokens and can be saved to / loaded from a text file; `LabelMap`
  specializes it for label fields carrying several weighted labels
  (`positive:3 negative:1`), which it converts into a probability
  distribution or into the expected value of the numeric labels. Both
  depend on the standard library alone, and the existing
  `StringEnumerator` / `word2id` helpers are untouched.
  Several defects of the original implementation were fixed on the way:
  `encode()` returned an implicit `None` instead of the IDs it had just
  built, `decode()` ignored its `remove_symbols` argument, `feed_field()`
  registered both the whole field and its whitespace-split tokens when the
  separator was `None`, `str2dist()` indexed a distribution vector it had
  sized before growing the vocabulary (an `IndexError` on the first unseen
  label) and skipped every unweighted label that followed a weighted one,
  and the vocabulary files were read and written with the platform default
  encoding (which corrupts non-ASCII tokens on Windows).
- `lpu.common.files` gained `safe_remove`, `safe_copy`, `safe_link` and
  `safe_rename` from the same codebase. They share one contract: a missing
  source is reported by the return value rather than raised, while any
  other `OSError` propagates, so a permission problem cannot turn into
  silent data loss. `safe_rename` uses `os.replace`, so an existing
  destination is replaced on Windows as well; `safe_link` falls back to a
  symbolic link when a hard link cannot be made.
- `lpu.metrics.ranking` evaluates a ranker with `calc_precision_at_k` and
  `calc_mean_reciprocal_rank`. A rank of `None` (the item was not
  retrieved) counts as a miss instead of raising, and an empty rank
  sequence or a non-positive rank is rejected explicitly rather than
  dividing by zero.

### Fixed

- The coverage job used `actions/upload-artifact@v4` while every other
  step used `v7`; it is now unified on `v7`.
- `indexTree` returned an implicit `None` for an empty list node, which
  made the caller crash with a `TypeError`; it now reports the
  unvisited left range `-1` like the other degenerate inputs.

### Changed

- `mypy` now also checks the bodies of untyped functions
  (`check_untyped_defs`, `disallow_untyped_defs`), reports returning
  `Any` from typed functions (`warn_return_any`) and enables stricter
  equality and directive checks (`strict_equality`,
  `warn_unused_ignores`). The few remaining unannotated functions got
  their annotations, and the paths returning `Any` are cast to their
  declared types.
- The CI runners are pinned to `ubuntu-24.04` ahead of the automatic
  migration of `ubuntu-latest` to Ubuntu 26 (2026-10-19), so the
  migration will be a deliberate change later.
- ruff's flake8-comprehensions (`C4`) and ruff-specific (`RUF`) rules
  are enabled, and the 22 reported findings were fixed: redundant
  `list()` / `dict()` calls, redundant `int()` wrappers around
  `math.ceil()` / `round()`, list-comprehension arguments passed to
  `all()`, list concatenations rewritten to unpacking, an unused
  unpacked variable and a read-only class attribute annotated as
  `ClassVar`. No behavior change.

## 0.5.2 (2026-09-18)

### Fixed

- `lpu-random-split` crashed with `UnboundLocalError` (and, after
  surviving that, later in `float()`) when a split size was not a
  number; it now aborts the configuration like the other validation
  failures.
- `lpu-exec-parallel` crashed with `AttributeError` on an empty input,
  because `numChunks` was left unset; it now records zero chunks and
  finishes with an empty output. `--chunks 0` passed the validation
  and crashed later with `ZeroDivisionError`; it is now rejected like
  the other invalid values.

### Added

- Type annotations for `lpu.common.logging`, the remaining large
  `lpu.commands` modules (`exec_parallel`, `clean_parallel`,
  `random_split`) and the pure Python `lpu.smt.trans_models` modules
  (`convert_extract`, `filter`, `make_glue_rules`, `normalize` and
  `triangulate`); `mypy` now checks 27 modules.
- Tests for the quiet / debug initialization of the package (including
  the report of unavailable C extensions), the failure branches of
  `lpu.common.environ` and `colors`, the coordination paths of
  `lpu-exec-parallel` (module coverage 84% to 99%), the multi-target
  and tree matching paths of triangulation, the multi-target path of
  `lpu-smt-normalize`, and further branches of `lpu-random-split` and
  `lpu-clean-parallel`. The suite grew from 476 to 497 tests and its
  coverage rose from 85% to 91%.

### Changed

- The codebase is modernized with ruff's pyupgrade rules (`UP`):
  printf-style and `.format()` string formatting became f-strings,
  `super()` calls dropped their redundant arguments, `# -*- coding:
  utf-8 -*-` declarations and trivial `object` inheritance were removed,
  and abstract types are imported from `collections.abc`. The dead
  Python 2 branches in `lpu.common.logging` are gone with them.
- The test workflow skips the word-align usage tests where the compiled
  EM extension is unavailable, like the SMT commands already do, and
  the lint job now covers `setup.py`.

## 0.5.1 (2026-09-18)

### Fixed

- `lpu-smt-triangulate` and the phrase/rule table tools were broken on
  Python 3 by leftovers from the 2.x era: subscripted `map` objects,
  `dict.values()[0]`, features accessed by item index instead of name,
  the pre-rename `co` count attribute and the `co=` keyword argument, a
  `cdef` `round()` method invisible from Python, and `Record.getSymbols()`
  missing the `hiero` keyword that `Table.find_src()` always passes.
  Record loading and rule triangulation work again.
- A `LoggingConfig` built without loggers crashed in
  `_reconfigureLogger()` with `AttributeError`; it now defaults to an
  empty logger set.
- `assert False` guards were replaced with explicit `AssertionError`
  raises, so they also fire under `python -O`. The exception raised by
  `lpu-smt-normalize` when a record fails now carries a message and the
  original exception as its cause.
- `files.is_mode()` crashed with `AttributeError` on file objects whose
  `.mode` is an int (e.g. `gzip.GzipFile` on Python 3.12 or earlier),
  which broke the wheel test runs on CI.
- `progress.SpeedCounter` could raise `ZeroDivisionError` when the
  elapsed time between updates was 0.0, and `reset()` missed the trailing
  newline after activity, both because of the coarse `time.time()`
  resolution on Windows. The activity is now tracked with an explicit
  output flag instead of the clock.

### Added

- Tests for the record parsing and triangulation (34 tests), the
  internals of `lpu.common.logging`, the `--ids` / `--ignore-empty`
  options of `lpu-random-split`, the length bounds / normalization /
  `--target-directory` paths of `lpu-clean-parallel`, the dialog
  helpers and the exception branches of `lpu.common.config` (100%
  coverage). Suite coverage rose from 67% to 85%.
- Type annotations for `lpu.common.config`, `files`, `environ`,
  `dialog`, `progress` and the small `lpu.commands` modules; `mypy` now
  checks 18 modules.
- `ruff` bugbear (`B`) rules, with the 18 reported defects fixed.

### Changed

- The parallel-corpus loops keep truncating uneven input; the `zip()`
  calls now state this with `strict=False` where the tolerance is
  intended, and `strict=True` where the lengths are guaranteed.

## 0.5.0 (2026-09-18)

### Added

- Windows wheels, built by the release workflow. `pycedar` publishes no
  Windows wheel, so the `lpu[smt]` extra no longer pulls it in.
- Coverage measurement of the test suite: the command tests measure
  their subprocesses too, and a CI job runs the suite with coverage and
  uploads the combined data. Suite coverage is measured at 67%.
- Docstring examples (doctests) in `lpu.common.numbers`, `text`,
  `colors`, `validation`, `lpu.data_structs.trees`, `lpu.metrics.bleu`
  and `ribes`, executed by `tests/test_doctests.py`.
- End-to-end tests for `lpu-smt-filter`, `lpu-smt-normalize`,
  `lpu-smt-make-glue-rules` and `lpu-smt-convert-extract`, which
  previously had none.

### Breaking changes

- The `lpu[smt]` extra now installs `numpy` only. `pycedar`, which backs
  the Double-Array Trie (`lpu.data_structs.trie`), moved to the new
  `lpu[trie]` extra. Install `lpu[smt,trie]` for the previous set.
  On Windows, `lpu[smt]` now installs successfully.

## 0.4.0 (2026-09-18)

### Added

- `lpu/py.typed`, marking the package as typed (PEP 561), so downstream
  type checkers now recognize the annotations.
- Type annotations for `lpu.common.numbers`, `lpu.common.validation`,
  `lpu.common.colors`, `lpu.common.vocab`, `lpu.metrics.bleu`,
  `lpu.metrics.ribes` and `lpu.data_structs.trees`.
- `ruff` and `mypy` checks: the CI runs a lint job, and the annotated
  modules are type-checked (gradually; see `[tool.mypy]` in
  `pyproject.toml`).
- End-to-end tests for `lpu-smt-triangulate`, which previously had only
  a `--help` smoke test: rule triangulation, the `prodprob` probability
  multiplication, alignment merging through the pivot and the gzip
  output.

### Fixed

- The error-path logging calls raised `AttributeError` instead of
  logging: `lpu.common.logging` never had module-level `warn`, `debug`
  or `log` functions, but the exception handlers of
  `lpu-clean-parallel`, `lpu-smt-normalize`, `lpu-smt-triangulate` and
  the compiled `records` / `tables` modules called them. They now use
  per-module loggers.
- `Table.find` / `Table.find_src` always raised
  `TypeError: find_keys() got an unexpected keyword argument 'force'`,
  because the nonexistent `force` kwarg was forwarded to every released
  version of `pycedar` (0.2.0 - 0.4.0). The `force` parameter is kept in
  the method signatures for compatibility but is no longer forwarded.
- Bare `except:` clauses were made explicit (`except Exception`, and
  `except OSError` in `safeMakeDirs`).
- Raw `open()` calls now pass `encoding='utf-8'` in text mode, instead
  of depending on the locale, and file handles are closed properly
  (`lpu/__init__.py`, `lpu-clean-parallel`, `lpu-exec-parallel`,
  `lpu-smt-triangulate`, `lpu-smt-make-glue-rules`).
- `lpu-random-split` now shows a description in its `--help` output,
  like every other command.

## 0.3.0 (2026-09-17)

This release makes the package installable and usable again on current
Python versions. Version 0.2.10 (2020-03) shipped wheels for CPython
3.5-3.7 only, and building from the sdist always failed because `setup.py`
imported `numpy` without declaring it as a build dependency, so `pip
install lpu` could not succeed on Python 3.8 or later. Of the ten CLI
commands, six failed on import even when a build was forced.

### Breaking changes

- **Python 3.10 or later is required.** Python 2 support and the
  compatibility layer are gone.
- `lpu.common.compat` is deprecated. It remains as a thin alias that warns
  on import; use `lpu.common.text` and the standard library instead. The
  Python-2-only helpers (`py2_*`, `convert_struct`) were removed.
- The `lpu.backends` package (`safe_cython`, `safe_logging`) was removed.
- `lpu.data_structs.trie.TwoWayIDMap.items()` now yields `(key, ID)`,
  matching `IDMap.items()` in the parent class; it used to yield
  `(ID, key)`.
- `lpu.data_structs.trie` raises `ImportError` when `pycedar` is missing.
  It used to call `sys.exit(1)`, terminating the host process.
- The `.pxd` files of the pure Python modules were removed, so those
  modules can no longer be `cimport`ed from Cython code.
- `lpu.common.numbers` no longer exposes the Python 2 variants of
  `intToBytes` / `intFromBytes`.

### Packaging

- Added `pyproject.toml`, declaring the build requirements
  (setuptools / Cython / numpy), the project metadata and the entry points.
  `pip install lpu` now works under build isolation.
- `setup.py` is reduced to the extension build definition and no longer
  uses `distutils`, which was removed in Python 3.12.
- Only the modules that genuinely need Cython are compiled:
  `data_structs/trie` (C++ `std::deque<std::string>`), `smt/align/*`
  (numpy typed EM loops) and `smt/trans_models/{records,tables}` (cdef
  classes on the hot path). The rest of the package is pure Python.
- The extensions are marked `optional`, and `LPU_NO_EXTENSIONS=1` skips
  them entirely, so installation succeeds without a toolchain.
- The SMT dependencies are declared as the `smt` extra (`numpy`,
  `pycedar>=0.2.0`).
- Added the missing `LICENSE` file (MIT was already declared in
  `setup.py`).

### Added

- `lpu.common.text` with `to_str`, `to_unicode` and `to_bytes`.
- `lpu.metrics.ribes.eval_ribes`, which actually computes RIBES
  (`NKT * P**alpha * BP**beta`, Isozaki et al. 2010). The module
  previously provided only the word order correlation, so RIBES itself
  could not be computed. Also added `calc_brevity_penalty`,
  `calc_normalized_kendalls_tau` and `calc_word_orders`.
- `lpu.data_structs.trees.TreeNode.fromS` now parses an S-expression; it
  used to ignore its argument and return an empty node.
- Five commands for the phrase and rule table tools, which had a `main()`
  but were never registered and so were unreachable:
  `lpu-smt-convert-extract`, `lpu-smt-filter`, `lpu-smt-make-glue-rules`,
  `lpu-smt-normalize` and `lpu-smt-triangulate`.
- A pytest suite under `tests/`, replacing the four assertion-free scripts
  under `test/`, and GitHub Actions workflows for tests and releases.
- `README.ja.md` and this changelog.

### Fixed

Bugs that were independent of the Python version and had been present in
0.2.x:

- `common.config`: `Config.update(**kwargs)` always raised, because
  `_update_data` rejected `_conf=None`. This made `lpu-word-align-train`
  unusable on every Python version. The error message of the same function
  was missing its `.format()` call, and updating from a `ConfigData`
  instance failed because `__main` was looked up as a class attribute.
- `common.files`: `getContentSize()` called `gzip.read32()`, which no
  longer exists, so it always returned `-1` and silently disabled progress
  reporting over gzip files. `rawsize()` returned a size one byte too
  small. `is_gzipped()` decompressed a line instead of checking the magic
  number.
- `common.environ`: `get_env()` returned the `default` only when
  `system=False`, so a missing key returned `None` with the default
  arguments. `StackHolder.unset()` discarded the records of every other
  variable in the layer. Layers were pushed onto the shared `env_stack`
  and never removed.
- `common.logging`: `using_config()` passed `debug` where `quiet` was
  meant, and `get_quiet_status()` read `QUIET` while `set_quiet()` writes
  `LPU_QUIET`, so quiet mode could never be enabled. `LoggingConfig`
  defined `unset_debug` twice, the second shadowing the first; the second
  is now `unset_quiet`.
- `common.progress`: `pipe_view()` never called `outfunc`, using it only as
  a flag to suppress the stdout write, so the content was discarded.
- `data_structs.trees`: `TreeNode.checkValid(deep=True)` reported any node
  with children as invalid, because the recursive condition was commented
  out while its `return False` was left behind. A stray debug `print()` in
  the recursive body of `calcTreeEditDistance` was removed.
- `data_structs.trie`: `TwoWayIDMap.ids/items/keys` typed the C++
  `std::string` elements as Python objects, so all three raised
  `AttributeError`. The module was migrated to the dict-compatible API of
  `pycedar` 0.2 (`num_keys()`, `predict()` and `erase()` were removed
  there); verified against `pycedar` 0.3.1 as well.
- `metrics.ribes`: in the word alignment, a context window match was
  compared against 2 occurrences instead of 1, and a word absent from the
  reference fell through a no-op `pass` instead of being skipped.
- Python 3 incompatibilities: `from collections import Iterable` (removed
  in 3.10), the bare `long` type names left over from Python 2, string
  comparison by identity and invalid escape sequences.

### Removed

- 418 lines of commented-out code (about 10% of the tree): Cython
  declaration comments duplicating the `.pxd` declarations, commented
  `@cython` decorators, commented-out debug output and imports, and
  comments duplicating an existing line of real code.

## 0.2.10 (2020-03-02)

See the git history for earlier releases.
