# distutils: language=c++
# -*- coding: utf-8 -*-

# C++ set-up
from libcpp cimport bool

# Standard libraries
import argparse
import sys

# 3-rd party library
import numpy as np
cimport numpy as np
from numpy cimport ndarray
from numpy cimport float64_t
from numpy cimport int64_t

# Local libraries

from lpu.common import text
from lpu.common import environ
from lpu.common import files
from lpu.common import progress

from lpu.common.config import Config
from lpu.common.vocab import StringEnumerator
from lpu.common import logging

logger = logging.getColorLogger(__name__)
dprint = logger.debug_print

from . ibm_model1 cimport Model1, Model1Trainer
from . ibm_model2 cimport Model2, Model2Trainer

ITERATION_LIMIT = 5
THRESHOLD = 0.001
NBEST = 100

NULL_SYMBOL = '__NULL__'

cdef tuple grid_indices(list x_indices, list y_indices):
    cdef ndarray[int64_t,ndim=2] indices1, indices2
    # np.meshgrid of plain ints uses np.int_, which follows C `long` and is
    # only 32 bits on Win64; the typed buffer access above requires int64.
    # (素の int の np.meshgrid は C long に追従する np.int_ を使うため
    #  Win64 では 32 ビットになり、上記の型付きバッファアクセスと不整合
    #  を起こす。明示的に int64 へキャストする)
    indices1, indices2 = np.meshgrid(
        np.asarray(x_indices, dtype=np.int64),
        np.asarray(y_indices, dtype=np.int64),
        sparse=True)
    return indices1.T, indices2.T

cdef ndarray[float64_t,ndim=2] sub_matrix(ndarray[float64_t,ndim=2] matrix, list x_indices, list y_indices):
    return matrix[grid_indices(x_indices, y_indices)]

cdef ndarray normalize(ndarray tensor, int axis, ndarray target):
    cdef ndarray positive_indices
    cdef ndarray denom = tensor.sum(axis=axis)
    denom = np.expand_dims(denom, axis=axis)
    denom = np.broadcast_to(denom, tensor[:].shape)
    positive_indices = (denom > 0)
    target[positive_indices] = tensor[positive_indices] / denom[positive_indices]
    return target

# Marks a cell which the file does not list
# (ファイルに載っていない要素の印)
UNLISTED = -1.0
# The files have 8 decimal places, so a smaller remainder is not reliable.
# It also keeps the logarithm finite.
# (ファイルの確率は小数点以下 8 桁なので、これより小さい残りは信用できない。
#  対数が無限大になることも防ぐ)
MIN_REMAINDER = 1e-8

def fill_unlisted(row):
    '''share the remaining probability of a row among the unlisted cells

    lpu-word-align-train does not write the entries at the threshold or below.
    Leaving the initial uniform probability there made the row sum up to more
    than 1, and the scores differ from those of the training.

    1行の残りの確率を、ファイルに載っていない要素に等分する。

    lpu-word-align-train は閾値以下の要素を書き出さない。そこに初期値の
    一様な確率を残すと、行の合計が 1 を超え、スコアが学習時と食い違う。
    '''
    unlisted = (row == UNLISTED)
    count = np.count_nonzero(unlisted)
    if count > 0:
        row[unlisted] = max(1.0 - row[~unlisted].sum(), MIN_REMAINDER) / count

cdef class Vocab:
    # Attributes and cdef methods are declared in ibm_models.pxd
    # 属性と cdef メソッドは ibm_models.pxd で宣言されている

    def __cinit__(self):
        self.init()
    cdef void init(self):
        self.src = StringEnumerator()
        self.trg = StringEnumerator()

    cdef tuple ids_pair_to_str_pair(self, src_ids, trg_ids, bool character_based):
        cdef src_str, trg_str
        if character_based:
            src_str = str.join('', [self.src.id2str(i) for i in src_ids[:-1]])
            trg_str = str.join('', [self.trg.id2str(i) for i in trg_ids])
        else:
            src_str = str.join(' ', [self.src.id2str(i) for i in src_ids[:-1]])
            trg_str = str.join(' ', [self.trg.id2str(i) for i in trg_ids])
        return src_str, trg_str

    cdef list load_sent_pairs(self, str src_path, str trg_path, bool character_based):
        cdef str src_line, trg_line
        cdef list src_words, trg_words
        cdef list src_ids, trg_ids
        cdef list sent_pairs
        cdef str word
        logger.info("loading files: %s %s" % (src_path,trg_path))
        self.src.append(NULL_SYMBOL)
        # view() hides the progress in the quiet mode
        # (view() は、quiet モードでは進捗を表示しない)
        src_file = progress.view(src_path, 'loading')
        # Read as bytes like FileReader does. The text mode also breaks lines
        # at a bare CR, which shifted the pairs, and does not suit gzip files.
        # (FileReader と同じくバイトで読む。テキストモードは単独の CR でも
        #  改行するため対応がずれ、gzip ファイルも扱えない)
        trg_file = files.open(trg_path, 'rb')
        sent_pairs = []
        for src_line, trg_bytes in files.zip_lines([src_file, trg_file], [src_path, trg_path]):
            trg_line = text.to_str(trg_bytes)
            if character_based:
                # Strip CR as well as LF. progress.FileReader reads bytes and
                # decodes them itself, so it performs no newline translation,
                # while files.open() in text mode does; a CRLF corpus therefore
                # left a stray CR in the last word of every source line.
                # LF だけでなく CR も除去する。progress.FileReader はバイトで
                # 読んで自前でデコードするため改行変換を行わないが、
                # files.open() のテキストモードは行うため、CRLF のコーパスでは
                # 原言語側の各行末の語に CR が残っていた。
                src_words = list( text.to_unicode(src_line.strip("\r\n")) )
                trg_words = list( text.to_unicode(trg_line.strip("\r\n")) )
                src_words = list( map(text.to_str, src_words) )
                trg_words = list( map(text.to_str, trg_words) )
            else:
                src_words = src_line.strip("\r\n").split(' ')
                trg_words = trg_line.strip("\r\n").split(' ')
            src_words = [NULL_SYMBOL] + src_words
            src_ids = [self.src.str2id(word) for word in src_words]
            trg_ids = [self.trg.str2id(word) for word in trg_words]
            sent_pairs.append( (src_ids, trg_ids) )
            self.max_len_src = max(self.max_len_src, len(src_ids))
            self.max_len_trg = max(self.max_len_trg, len(trg_ids))
        return sent_pairs

cdef class Model:
    # Attributes and cdef methods are declared in ibm_models.pxd
    # 属性と cdef メソッドは ibm_models.pxd で宣言されている

    def __cinit__(self):
        dprint("base model cinit")
        self.init()
    cdef inline void init(self):
        self.vocab = Vocab()

    cdef double calc_pair_entropy(self, list src_sent, list trg_sent, bool normalize) except *:
        raise NotImplementedError()

    cdef double calc_entropy(self, list sent_pairs) except *:
        cdef float total_entropy = 0
        logger.info('calculating entropy')
        for i, (src_sent, trg_sent) in enumerate(progress.view(sent_pairs, 'progress')):
            total_entropy += self.calc_pair_entropy(src_sent, trg_sent, True)
        return total_entropy / len(sent_pairs)

    cdef void calc_and_save_scores(self, out_path, list sent_pairs, bool character_based):
        cdef double entropy = 0
        cdef str src_string, trg_string
        cdef list src_ids, trg_ids
        cdef str record
        cdef int i
        logger.info("calculating and storing alignment scores into file: %s"  % (out_path))
        with files.open(out_path, 'wt') as fobj:
            for i, (src_ids, trg_ids) in enumerate(progress.view(sent_pairs, 'progress')):
                entropy = self.calc_pair_entropy(src_ids, trg_ids, True)
                src_string, trg_string = self.vocab.ids_pair_to_str_pair(src_ids, trg_ids, character_based)
                #record = "%s\t%s\t%s\n" % (entropy, src_string, trg_string)
                record = "{}\n".format(entropy)
                fobj.write(record)

    cdef void decode_and_save_align(self, out_path, list sent_pairs, bool character_based):
        cdef double entropy = 0
        cdef str src_string, trg_string
        cdef list src_ids, trg_ids
        cdef str record
        cdef int i
        cdef ndarray trans_matrix
        logger.info("decoding and storing alignment into file: %s"  % (out_path))
        with files.open(out_path, 'wt') as fobj:
            for i, (src_ids, trg_ids) in enumerate(progress.view(sent_pairs, 'progress')):
                len_src = len(src_ids)
                len_trg = len(trg_ids)
                src_range = list(range(len_src))
                trg_range = list(range(len_trg))
                trans_matrix = sub_matrix(self.trans_dist, src_ids, trg_ids)
                align_matrix = self.align_dist[len_src-2,len_trg-1][:len_trg,:len_src].T
                align_trans_matrix = align_matrix * trans_matrix
                align = []
                #indices = np.where(align_trans_matrix > 0)
                #for index_src, index_trg in zip(*indices):
                #    if prob > 0.01:
                #        align.append('{}-{}'.format(index_src,index_trg+1))
                for index_trg in range(len_trg):
                    index_src = np.argpartition(-align_trans_matrix[:,index_trg], 1)[0]
                    prob = align_trans_matrix[index_src, index_trg]
                    #if prob > 0.01:
                    #    align.append('{}-{}'.format(index_src,index_trg+1))
                    align.append('{}-{}'.format(index_trg+1,index_src))
                record = "{}\n".format(str.join(' ', align))
                fobj.write(record)

    cdef void save_align_dist(self, out_path, threshold):
        cdef tuple indices
        cdef int len_src, len_trg
        cdef int src, trg
        cdef float prob
        cdef str record
        cdef ndarray[float64_t, ndim=3] max_prob = self.align_dist.max(axis=3)
        cdef ndarray[float64_t, ndim=3] min_prob = self.align_dist.min(axis=3)
        cdef ndarray trained = (max_prob != min_prob)
        with files.open(out_path, 'wt') as fobj:
            logger.info("storing alignment probabilities into file: %s" % (out_path,))
            indices = np.where(np.broadcast_to(trained[:,:,:,None], self.align_dist[:].shape))
            for len_src, len_trg, trg, src in progress.view(zip(*indices), 'storing', max_count=len(indices[0])):
                prob = self.align_dist[len_src, len_trg, trg, src]
                if prob > threshold:
                    record = "%s\t%s\t%s\t%s\t%s\n" % (len_src+1, len_trg+1, trg+1, src, prob)
                    fobj.write(record)

    cdef void save_trans_dist(self, out_path, threshold, nbest):
        cdef int src, trg
        cdef float prob
        cdef str record
        cdef list src_indices = list(range(len(self.vocab.src)))
        cdef list trg_indices = list(range(len(self.vocab.trg)))
        with files.open(out_path, 'wt') as fobj:
            logger.info("storing translation probabilities into file (threshold=%s): %s" % (threshold,out_path))
            for src in progress.view(src_indices, 'storing'):
                sorted_trg_prob = sorted(enumerate(self.trans_dist[src]), key = lambda r: -r[1])
                #if nbest is not None:
                #    nbest = min(nbest, len(self.vocab.trg))
                #    trg_indices = list(np.argpartition(-self.trans_dist[src], nbest)[:nbest])
                #for trg in trg_indices:
                #    prob = self.trans_dist[src,trg]
                for trg, prob in sorted_trg_prob[:nbest]:
                    if prob > threshold:
                        record = "%s\t%s\t%s\n" % (self.vocab.src.id2str(src), self.vocab.trg.id2str(trg), prob)
                        fobj.write(record)

cdef class Trainer:
    # Attributes and cdef methods are declared in ibm_models.pxd
    # 属性と cdef メソッドは ibm_models.pxd で宣言されている

    def __init__(self, conf, **others):
        dprint("base trainer __init__")
        self.init()
        conf = Config(conf)
        conf.update(**others)
        if conf.has(['src_path', 'trg_path']):
            self.src_path = conf.data.src_path
            self.trg_path = conf.data.trg_path
        self.character_based = conf.get('character', False)
    cdef void init(self) except *:
        raise NotImplementedError()

    cdef void init_trans_dist(self) except *:
        raise NotImplementedError()

    cdef void init_align_dist(self) except *:
        raise NotImplementedError()

    cdef void expect_step(self) except *:
        raise NotImplementedError()

    cdef void maximize_step(self) except *:
        raise NotImplementedError()

    cdef void save_align_dist(self, out_path, threshold) except *:
        cdef tuple indices
        cdef int len_src, len_trg
        cdef int src, trg
        cdef float prob
        cdef str record
        cdef Model model = self.model
        cdef ndarray[float64_t, ndim=3] max_prob = model.align_dist.max(axis=3)
        cdef ndarray[float64_t, ndim=3] min_prob = model.align_dist.min(axis=3)
        cdef ndarray trained = (max_prob != min_prob)
        with files.open(out_path, 'wt') as fobj:
            logger.info("storing alignment probabilities into file: %s" % (out_path,))
            indices = np.where(np.broadcast_to(trained[:,:,:,None], model.align_dist[:].shape))
            for len_src, len_trg, trg, src in progress.view(zip(*indices), 'storing', max_count=len(indices[0])):
                prob = model.align_dist[len_src, len_trg, trg, src]
                count = self.count_align_trg2src[len_src, len_trg, trg, src]
                if prob > threshold:
                    record = "%s\t%s\t%s\t%s\t%.8f\t%.2f\n" % (len_src+1, len_trg+1, trg+1, src, prob, count)
                    fobj.write(record)

    cdef void save_trans_dist(self, out_path, threshold, nbest) except *:
        cdef int src, trg
        cdef float prob
        cdef str record
        cdef Model model = self.model
        cdef list src_indices = list(range(len(model.vocab.src)))
        cdef list trg_indices = list(range(len(model.vocab.trg)))
        with files.open(out_path, 'wt') as fobj:
            logger.info("storing translation probabilities into file (threshold=%s): %s" % (threshold,out_path))
            for src in progress.view(src_indices, 'storing'):
                sorted_trg_prob = sorted(enumerate(model.trans_dist[src]), key = lambda r: -r[1])
                #if nbest is not None:
                #    nbest = min(nbest, len(model.vocab.trg))
                #    trg_indices = list(np.argpartition(- model.trans_dist[src], nbest)[:nbest])
                #for trg in trg_indices:
                #    prob = model.trans_dist[src,trg]
                for trg, prob in sorted_trg_prob[:nbest]:
                    if prob > threshold:
                        count = self.count_cooc_src2trg[src,trg]
                        record = "%s\t%s\t%.8f\t%.2f\n" % (model.vocab.src.id2str(src), model.vocab.trg.id2str(trg), prob, count)
                        fobj.write(record)

    cdef void setup(self) except *:
        if self.sent_pairs is None:
            logger.info("----")
            logger.info("setting up to train/score IBM Models")
            #logger.debug("self => %r"%self)
            self.sent_pairs = self.model.vocab.load_sent_pairs(self.src_path, self.trg_path, self.character_based)
            logger.info("source vocabulary size: {:,d}".format(len(self.model.vocab.src)))
            logger.info("target vocabulary size: {:,d}".format(len(self.model.vocab.trg)))
            logger.info("max source length: {:,d}".format(self.model.vocab.max_len_src))
            logger.info("max target length: {:,d}".format(self.model.vocab.max_len_trg))

    cdef void train(self, int iteration_limit) except *:
        raise NotImplementedError()

    cdef void train_step(self) except *:
        if len(self.model.trans_dist) == 0:
            self.setup()
        else:
            self.expect_step()
            self.maximize_step()

def check_train_config(conf):
    logger.debug("conf => %r"%(conf,))
    #save_trans_path = conf.get('save_trans_path', None)
    #save_align_path = conf.get('save_align_path', None)
    #if not any [save_trans_path, save_align_path]:
    #    logger.error("At least one of arguments is necessary: --save-trans-path/--save_align_path")
    return True

def check_test_config(conf):
    logger.debug("conf => %r"%(conf,))
    save_score_path = conf.get('save_scores', None)
    decode_align_path = conf.get('decode_align', None)
    if not any([save_score_path, decode_align_path]):
        logger.error("At least one of following arguments is necessary:")
        logger.error("* --save-scores | --scores | -s")
        logger.error("* --decode-align | --decode | -d")
        return False
    return True

cdef HMMTrainer(Trainer):
    pass

def train_ibm_models(conf, **others):
    conf = Config(conf)
    conf.update(others)
    if not check_train_config(conf):
        return False
    #trainer = Trainer(conf, **others)
    #trainer = Model1Trainer(conf, **others)
    trainer = Model2Trainer(conf, **others)
    character_based = conf.get('character_based', False)
    succeeded = True
    try:
        #with np.errstate(all='raise'):
        #    trainer.train(conf.data.iteration_limit)
        Model1Trainer.train(trainer, conf.data.iteration_limit)
        Model2Trainer.train(trainer, conf.data.iteration_limit)
    except KeyboardInterrupt as k:
        logger.warning('interuppted by keyboard')
        if trainer.count_cooc_src2trg is None:
            return False
        logger.info("forcing to dump alignments and scores")
    except Exception as e:
        if trainer.count_cooc_src2trg is None:
            # Nothing has been learned yet, because the corpus could not be
            # read or the memory was not enough. Opening the outputs would
            # only empty the existing files.
            # (コーパスを読めないか、メモリーが足りず、まだ何も学習して
            #  いない。出力を開くと、既存のファイルを空にするだけになる)
            raise
        logger.exception(e)
        # Save what has been learned so far, but report the failure
        # (そこまでの学習結果は保存するが、失敗したことは伝える)
        succeeded = False
    logger.info("----")
    #trainer.model.save_trans_dist(conf.data.save_trans_path, conf.data.threshold, conf.data.nbest)
    trainer.save_trans_dist(conf.data.save_trans_path, conf.data.threshold, conf.data.nbest)
    if conf.data.save_align_path:
        #trainer.model.save_align_dist(conf.data.save_align_path, conf.data.threshold)
        trainer.save_align_dist(conf.data.save_align_path, conf.data.threshold)
    if conf.data.save_scores:
        trainer.model.calc_and_save_scores(conf.data.save_scores, trainer.sent_pairs, character_based)
    if conf.data.decode_align:
        trainer.model.decode_and_save_align(conf.data.decode_align, trainer.sent_pairs, character_based)
    logger.info("----")
    return succeeded

def score_ibm_model(conf, **others):
    conf = Config(conf)
    conf.update(others)
    if not check_test_config(conf):
        return False
    #trainer = Trainer(conf, **others)
    trainer = Model2Trainer(conf, **others)
    character_based = conf.get('character', False)
    try:
        sent_pairs = trainer.model.vocab.load_sent_pairs(conf.data.src_path, conf.data.trg_path, character_based)
        with files.open(conf.data.trans_path, 'rb') as fobj:
            for line in fobj:
                # A word can be a space itself (--character) or empty, so
                # only the line ending is stripped.
                # (語が空白そのもの (--character) や空のことがあるため、
                #  改行だけを除去する)
                fields = text.to_str(line).strip('\r\n').split('\t')
                if len(fields) == 3:
                    src, trg, prob = fields
                    trainer.model.vocab.src.str2id(src)
                    trainer.model.vocab.trg.str2id(trg)
                elif len(fields) == 4:
                    src, trg, prob, count = fields
                    trainer.model.vocab.src.str2id(src)
                    trainer.model.vocab.trg.str2id(trg)
        #trainer.model.trans_dist = trainer.init_trans_dist()
        trainer.setup()
        logger.info("loading word translation distribution file: {}".format(conf.data.trans_path))
        # The words absent from the file keep the uniform distribution
        # (ファイルに無い語は、一様分布のままにする)
        listed_src = set()
        with progress.view(conf.data.trans_path) as fobj:
            for line in fobj:
                fields = line.strip('\r\n').split('\t')
                if len(fields) == 3:
                    src, trg, prob = fields
                    src = trainer.model.vocab.src.str2id(src)
                    trg = trainer.model.vocab.trg.str2id(trg)
                    prob = float(prob)
                    if src not in listed_src:
                        listed_src.add(src)
                        trainer.model.trans_dist[src] = UNLISTED
                    trainer.model.trans_dist[src,trg] = prob
                elif len(fields) == 4:
                    src, trg, prob, count = fields
                    src = trainer.model.vocab.src.str2id(src)
                    trg = trainer.model.vocab.trg.str2id(trg)
                    prob = float(prob)
                    if src not in listed_src:
                        listed_src.add(src)
                        trainer.model.trans_dist[src] = UNLISTED
                    trainer.model.trans_dist[src,trg] = prob
        for src in listed_src:
            fill_unlisted(trainer.model.trans_dist[src])
        if conf.data.align_path is not None:
            logger.info("loading alignment distribution file: {}".format(conf.data.align_path))
            max_len_src = trainer.model.vocab.max_len_src
            max_len_trg = trainer.model.vocab.max_len_trg
            listed_rows = set()
            with progress.view(conf.data.align_path) as fobj:
                for line in fobj:
                    fields = line.strip().split('\t')
                    # lpu-word-align-train appends the count as the 6th field
                    # (lpu-word-align-train は 6 列目に頻度を付ける)
                    if len(fields) in (5, 6):
                        len_src, len_trg, pos_trg, pos_src = [int(index) for index in fields[0:4]]
                        prob = float(fields[4])
                        if len_src >= max_len_src or len_trg > max_len_trg:
                            # longer than any sentence to be scored
                            # (対象のどの文よりも長い)
                            continue
                        row = (len_src-1, len_trg-1, pos_trg-1)
                        if row not in listed_rows:
                            listed_rows.add(row)
                            # Position 0 is NULL, so there are len_src+1
                            # (位置 0 は NULL なので、要素は len_src+1 個)
                            trainer.model.align_dist[row][:len_src+1] = UNLISTED
                        trainer.model.align_dist[row][pos_src] = prob
            for row in listed_rows:
                fill_unlisted(trainer.model.align_dist[row])
        if conf.data.save_scores:
            trainer.model.calc_and_save_scores(conf.data.save_scores, sent_pairs, character_based)
        if conf.data.decode_align:
            trainer.model.decode_and_save_align(conf.data.decode_align, sent_pairs, character_based)
    except KeyboardInterrupt as k:
        logger.exception(k)
        return False
    except Exception as e:
        logger.exception(e)
        return False
    return True

def create_train_parser():
    parser = argparse.ArgumentParser()
    parser.add_argument('src_path', metavar='src_path (in)', help='file containing source-side lines of parallel text', type=str)
    parser.add_argument('trg_path', help='file containing target-side lines of parallel text', type=str)
    parser.add_argument('save_trans_path', help='output file to save translation probabilities', type=str)
    parser.add_argument('save_align_path', help='output file to save alignment probabilities', type=str, nargs='?')
    #parser.add_argument('save_align_path', help='output file to save alignment probabilities', type=str, nargs='?', default=None)
    #parser.add_argument('--save-trans-path', help='output file to save translation distribution', type=str)
    #parser.add_argument('--save-align-path', help='output file to save alignment probabilities', type=str)
    parser.add_argument('--save-scores', '--scores', '-s', help='output file to save entropy of each alignment', type=str, default=None)
    parser.add_argument('--decode-align', '--decode', '-d', help='output file to save decoded alignments', type=str, default=None)
    parser.add_argument('--iteration-limit', '-I', help='maximum iteration number of EM algorithm (default: %(default)s)', type=int, default=ITERATION_LIMIT)
    parser.add_argument('--threshold', '-t', help='threshold of translation distribution to save', type=float, default=THRESHOLD)
    parser.add_argument('--nbest', '-n', help='limit number of records to save, taking top-n of "p(trg|src)"', type=int, default=NBEST)
    parser.add_argument('--character', '-c', help='character based alignment mode', action='store_true')
    parser.add_argument('--debug', '-D', help='debug mode', action='store_true')
    parser.add_argument('--quiet', '-q', help='not showing staging log', action='store_true')
    return parser

def create_score_parser():
    parser = argparse.ArgumentParser()
    parser.add_argument('src_path', metavar='src_path (in)', help='file containing source-side lines of parallel text', type=str)
    parser.add_argument('trg_path', help='file containing target-side lines of parallel text', type=str)
    parser.add_argument('trans_path', help='path to load trained translation probabilities', type=str)
    parser.add_argument('align_path', help='path to load trained alignment probabilities', type=str, nargs='?')
    #parser.add_argument('score_path', help='output file to save entropy of each each alignment', type=str)
    parser.add_argument('--save-scores', '--scores', '-s', help='output file to save entropy of each alignment', type=str, default=None)
    parser.add_argument('--decode-align', '--decode', '-d', help='output file to save decoded alignments', type=str, default=None)
    parser.add_argument('--character', '-c', help='character based alignment mode', action='store_true')
    parser.add_argument('--debug', '-D', help='debug mode', action='store_true')
    parser.add_argument('--quiet', '-q', help='not showing staging log', action='store_true')
    return parser

def train_model(parser, train_func):
    args = parser.parse_args()
    conf = Config(vars(args))
    #with logging.using_config(logger) as c:
    # The training steps are logged by the modules of the models. The other
    # loggers, such as that of lpu.common.files, are left alone, so that their
    # warnings are shown even with --quiet, as in the other commands.
    # (学習の経過は各モデルのモジュールが出力する。lpu.common.files などの
    #  ロガーは変えず、ほかのコマンドと同じく --quiet でも警告を表示する)
    loggers = [__name__, Model1Trainer.__module__, Model2Trainer.__module__, '__main__']
    with logging.using_config(loggers) as c:
        if args.debug:
            c.set_debug(True)
            c.set_quiet(False)
        if args.quiet:
            c.set_quiet(True)
            c.set_debug(False)
        dprint(args)
        dprint(conf)
        if not train_func(conf):
            sys.exit(1)

def score_model(parser, score_func):
    args = parser.parse_args()
    conf = Config(vars(args))
    #with logging.using_config(logger) as c:
    with logging.using_config(['lpu', '__main__']) as c:
        if conf.data.debug:
            c.set_debug(True)
            c.set_quiet(False)
        if conf.data.quiet:
            c.set_quiet(True)
            c.set_debug(False)
        logger.debug(conf)
        if not score_func(conf):
            sys.exit(1)

def main_train():
    return train_model(create_train_parser(), train_ibm_models)

def main_score():
    return score_model(create_score_parser(), score_ibm_model)

if __name__ == '__main__':
    main_train()

