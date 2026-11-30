"""要約の1文に対する、根拠ブロックの推定（モデルが参照番号を付けなかった場合の補助）。

小型モデルは、統合の段階で参照番号を付けないことが実測で確認された。そこでモデルには番号を
「思い出させず」、プログラムが文字2-gramの重なりで原文ブロックを探す。

- 稀な2-gramほど重く数える（「する」「ある」のような頻出語に引きずられない）
- 1文が複数ブロックにまたがることが多いので、被覆が増える限り最大4ブロックまで貪欲に選ぶ
- 文の2-gram（重みつき）の4割以上を説明できなければ「特定できない」とする（原文に無い内容を作った文を弾く）

結果は推定であり、利用者には「本文との照合による推定」と明示して表示する。
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict
from typing import Iterable

from app.core.lang import STOPWORDS_EN, is_latin, stem_en, tokens_en
from app.pdf.extractor import Block


# 専門用語・固有名詞に当たる語（3文字以上の漢字の連続・カタカナ・英数字）。言い換えで作られにくく、作り話で現れやすい
_TERM = re.compile(r"[一-鿿々]{3,}|[ァ-ヶー]{3,}|[A-Za-z][A-Za-z0-9\-]{2,}")


_TERM_EN = re.compile(r"[A-Za-z][A-Za-z\-]{3,}")

# 英語の資料でどこにでも出る一般語・要約の決まり文句の語。専門用語としては数えない（概要は「〜を扱う」「〜と結論づける」のように、
# 要点の一覧に無い、要約のための動詞・名詞を使うため）
_COMMON_EN = frozenset("""
use used using make made get got give given take taken need needed show shown work works way ways thing things time times
also well good new one two three first second third example case cases include includes including provide provides
different important various several often like help helps based
cover explain describe discuss present argue highlight emphasize emphasise note outline introduce examine report address focus
conclude suggest indicate demonstrate summarize summarise review analyze analyse propose state mention depend explore consider
document article paper study section overview chapter part text slide slides lecture author authors reader readers
background content result results conclusion conclusions finding findings point points topic topics issue issues role
""".split())
_COMMON_EN_STEMS = frozenset(stem_en(w) for w in _COMMON_EN)


def _bigrams(text: str, *, latin: bool | None = None) -> set[str]:
    """文章の「照合用の断片」の集合。日本語は文字2-gram。英語は、字の2-gramだと誰の文とも重なってしまう
    （26字の組み合わせしかない）ので、内容語の語幹（ストップワードを除く）にする。"""
    if is_latin(text) if latin is None else latin:
        return set(tokens_en(text))
    t = "".join(ch for ch in unicodedata.normalize("NFKC", text).lower() if ch.isalnum())
    return {t[i:i + 2] for i in range(len(t) - 1)}


def _too_short(claim: set[str], text: str) -> bool:
    """断片が少なすぎて、照合の判断ができない文か（英語は内容語の語幹なので、日本語の2-gramより数が少ない）。"""
    return len(claim) < (3 if is_latin(text) else 6)


def terms_of(text: str) -> list[str]:
    """専門用語・固有名詞に当たる語（言い換えで作られにくく、作り話で現れやすい）。英語は、ありふれた語・要約の決まり文句の語を除く。"""
    if is_latin(text):
        return [w for w in _TERM_EN.findall(text)
                if w.lower() not in STOPWORDS_EN and w.lower() not in _COMMON_EN and stem_en(w) not in _COMMON_EN_STEMS]
    return _TERM.findall(text)


class Attributor:
    def __init__(self, blocks: Iterable[Block]) -> None:
        self._index: dict[str, list[int]] = defaultdict(list)
        self._n = 0
        self._page: dict[int, int] = {}
        self._by_page: dict[int, set[int]] = defaultdict(set)
        for b in blocks:
            self._n += 1
            self._page[b.id] = b.page
            self._by_page[b.page].add(b.id)
            grams = _bigrams(b.text)
            if is_latin(b.text):
                grams |= _bigrams(b.text, latin=False)     # コマンド例・英語の用語を、日本語の文から探せるように、字の2-gramも持つ
            for bg in grams:
                self._index[bg].append(b.id)

    def _weight(self, bg: str) -> float:
        df = len(self._index.get(bg, ()))
        return math.log(1.0 + self._n / (1.0 + df))

    def attribute(self, text: str, *, max_blocks: int = 4, min_cover: float = 0.4, min_gain: float = 0.12) -> list[int]:
        claim = _bigrams(text)
        if _too_short(claim, text):
            return []
        weights = {bg: self._weight(bg) for bg in claim}
        total = sum(weights.values())
        remaining = set(claim)
        chosen: list[int] = []
        covered = 0.0
        for _ in range(max_blocks):
            gain: dict[int, float] = defaultdict(float)
            for bg in remaining:
                for bid in self._index.get(bg, ()):
                    gain[bid] += weights[bg]
            if not gain:
                break
            best = max(gain, key=lambda b: (gain[b], -b))
            if gain[best] < min_gain * total:
                break
            chosen.append(best)
            covered += gain[best]
            remaining = {bg for bg in remaining if best not in self._index.get(bg, ())}
        if not chosen or covered / total < min_cover:
            return []
        return sorted(chosen)

    def support(self, text: str, block_ids: Iterable[int]) -> float:
        """主張の2-gramのうち、引用された箇所（と同じページ）の本文で説明できる割合（0〜1、重みつき）。

        モデルが書いた参照番号が、実際にその文の根拠かどうかの検算に使う。同じページの隣のブロックを
        引用するずれは許容するため、ページ単位で見る。
        """
        claim = _bigrams(text)
        if _too_short(claim, text):
            return 1.0                                  # 短すぎて判断できない文は疑わない
        pages = {self._page[i] for i in block_ids if i in self._page}
        ids = set().union(*(self._by_page[p] for p in pages)) if pages else set()
        total = covered = 0.0
        for bg in claim:
            w = self._weight(bg)
            total += w
            if ids.intersection(self._index.get(bg, ())):
                covered += w
        return covered / total if total else 1.0

    def coverage_in(self, text: str, sources: Iterable[str]) -> float:
        """文の2-gram（重みつき）のうち、与えた文章の集まりで説明できる割合（0〜1）。

        概要は、モデルに渡した要点の一覧からだけ作るべきものなので、一覧にない内容を足した文を見つける検算に使う。
        """
        claim = _bigrams(text)
        if _too_short(claim, text):
            return 1.0
        have: set[str] = set()
        for t in sources:
            have |= _bigrams(t)
        total = sum(self._weight(bg) for bg in claim)
        covered = sum(self._weight(bg) for bg in claim if bg in have)
        return covered / total if total else 1.0

    def term_support(self, text: str, sources: Iterable[str], *, min_overlap: float = 0.6) -> tuple[float | None, list[str]]:
        """文中の専門用語・固有名詞のうち、与えた文章の集まりに見つかる割合と、見つからなかった語。

        見つかるとは、語の2-gramの6割以上が文章の2-gramにあること（「情報認知率」と「情報の認知率」のような
        言い換えは許す）。語が1つも無ければ (None, [])。
        """
        terms = terms_of(text)
        if not terms:
            return None, []
        latin = is_latin(text)
        have: set[str] = set()
        for t in sources:
            have |= _bigrams(t)
        missing: list[str] = []
        for t in terms:
            bg = _bigrams(t, latin=latin)
            if bg and len(bg & have) / len(bg) < min_overlap:
                missing.append(t)
        return 1.0 - len(missing) / len(terms), missing
