"""言語の判定と、英語の文の扱い（モデルを使わない）。

日本語と英語で、文の区切り方・語の数え方が違う。ここでは「その文章が英語中心か」を判定し、
英語の文分割・語の切り出し（語幹）を提供する。呼び出し側は、文章ごとに判定して処理を切り替える
（日本語の資料に英語の段落が混ざっても、その段落だけ英語として扱える）。
"""
from __future__ import annotations

import re
import unicodedata

_JA = re.compile(r"[぀-ヿ㐀-䶿一-鿿々]")
_LATIN = re.compile(r"[A-Za-z]")


def is_latin(text: str) -> bool:
    """英語（ラテン文字）が中心の文章か。「AWSのIAMポリシー」のような、英単語が混ざる日本語は False。"""
    ja = len(_JA.findall(text))
    lat = len(_LATIN.findall(text))
    return lat >= 8 and lat > 4 * ja


def detect_language(texts) -> str:
    """文章の集まり全体の言語。"ja" か "en"。文字数で判断し、拮抗するときは日本語（既定の動作）にする。"""
    ja = lat = 0
    for t in texts:
        ja += len(_JA.findall(t))
        lat += len(_LATIN.findall(t))
    if lat >= 60 and lat > 3 * ja:
        return "en"
    return "ja"


# ---------------------------------------------------------------- 英語の語

STOPWORDS_EN = frozenset("""
a an the and or but nor so yet for of to in on at by from with without within into onto over under about above below
between among through during before after as than then that this these those there here it its it's he she they them
their his her we our us you your i me my is am are was were be been being do does did done have has had having will would
shall should can could may might must not no yes if else when while where which who whom whose what why how also very
more most much many some any each every both either neither other another such only own same too just still even
such per via etc i.e e.g
""".split())

_TOKEN_EN = re.compile(r"[a-z0-9]+(?:['’][a-z]+)?")


def stem_en(word: str) -> str:
    """ごく簡単な語幹化（security/securing/secured を同じ語に近づける）。完全ではなく、照合を少し緩めるためのもの。"""
    w = word.lower().replace("’", "'")
    if w.endswith("'s"):
        w = w[:-2]
    if len(w) <= 3 or w.isdigit():
        return w
    for suf, rep in (("ies", "y"), ("sses", "ss"), ("ness", ""), ("ments", "ment"), ("ing", ""), ("ly", ""), ("ed", ""), ("es", ""), ("s", "")):
        if w.endswith(suf) and len(w) - len(suf) + len(rep) >= 3:
            if suf == "s" and w.endswith(("ss", "us", "is")):
                continue
            if suf == "es" and not w.endswith(("ses", "xes", "zes", "ches", "shes")):
                continue
            return w[: len(w) - len(suf)] + rep
    return w


def tokens_en(text: str) -> list[str]:
    """内容語の語幹の並び（ストップワードと1文字を除く）。"""
    t = unicodedata.normalize("NFKC", text).lower()
    out = []
    for m in _TOKEN_EN.finditer(t):
        w = m.group(0)
        if w in STOPWORDS_EN or len(w) < 2:
            continue
        out.append(stem_en(w))
    return out


# ---------------------------------------------------------------- 英語の文分割

_ABBR = frozenset("""
e.g i.e vs etc fig figs eq eqs al no nos dr mr mrs ms prof inc ltd co corp approx cf sec secs ref refs vol vols pp st
jr sr u.s u.k ph.d a.m p.m
""".split())
_BOUNDARY = re.compile(r"""([.!?]["')\]”’]*)\s+(?=["'(\[“‘]*[A-Z0-9])""")
_BULLET_HEAD = re.compile(r"^\s*(?:[•●◦■□▪▫◆◇▶▸►‣∙·\-–—*]|\(?\d{1,2}[.)]|\(?[a-zA-Z][.)])\s+")
_LEAD_GLYPH = re.compile(r"^\s*[•●◦■□▪▫◆◇▶▸►‣∙·*]\s*")


def _join_lines_en(text: str) -> list[str]:
    """PDFの改行を整理して、箇条書きの1項目＝1行にする。小文字で始まる行や、読点・接続語で終わる行は前の行の続き。"""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    out: list[str] = []
    for ln in lines:
        if out:
            prev = out[-1]
            cont = (ln[:1].islower() or prev.endswith((",", ";", "-", "–", "—", "(", " and", " or", " of", " to", " the", " a", " an")))
            if cont and not _BULLET_HEAD.match(ln):
                out[-1] = (prev[:-1] + ln) if prev.endswith("-") and prev[-2:-1].isalpha() and ln[:1].islower() else prev + " " + ln
                continue
        out.append(ln)
    return out


def split_sentences_en(text: str) -> list[str]:
    """英語の文に分ける（略語 e.g. / Fig. / et al. / 小数点では分けない）。原文の文字は変えない（先頭の箇条書き記号だけ外す）。"""
    sents: list[str] = []
    for line in _join_lines_en(text):
        line = _LEAD_GLYPH.sub("", line)
        start = 0
        for m in _BOUNDARY.finditer(line):
            before = line[start:m.start() + 1]
            last = re.findall(r"([A-Za-z.]+)\.$", before.rstrip('"\')]”’'))
            token = last[-1].lower().rstrip(".") if last else ""
            if m.group(1).startswith(".") and (token in _ABBR or (len(token) == 1 and token.isalpha())):
                continue
            sents.append(line[start:m.end(1)].strip())
            start = m.end()
        tail = line[start:].strip()
        if tail:
            sents.append(tail)
    return [s for s in sents if s]
