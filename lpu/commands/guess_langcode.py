#!/usr/bin/env python

import argparse
import sys

# Two-letter extensions of compressed files, which are not language codes
# (圧縮ファイルの拡張子のうち 2 文字のもの。言語コードではない)
COMPRESSION_EXTENSIONS = {'gz', 'lz', 'xz'}

def guessLangCodeFromFileName(filepath: str) -> str:
    fields = filepath.split('.')
    fields.reverse()
    for field in fields:
        code = field.lower()
        if len(code) == 2 and code.isascii() and code.isalpha() \
                and code not in COMPRESSION_EXTENSIONS:
            return code
    return "UNK"

def printLangCodeList(filepaths: list[str]) -> None:
    print(str.join(' ', map(guessLangCodeFromFileName, filepaths)))

def cmdGuessLangCode(args: list[str]) -> None:
    parser = argparse.ArgumentParser(description='Guess the language codes from given files')
    parser.add_argument('filepaths', metavar="filepath", nargs="+", type=str, help='path of file to guess the language code')
    #parser.add_argument('--from-filename', '-n', action='store_true', help='guess from the file name (default)')
    parsed = parser.parse_args(args)
    printLangCodeList(parsed.filepaths)

def main() -> None:
    cmdGuessLangCode(sys.argv[1:])

if __name__ == '__main__':
    main()

