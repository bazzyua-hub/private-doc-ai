"""原文の重要な文を、章・節ごとに、そのまま抜き出す（モデルを使わない）。

AIの要約は、言い換えるために、書き換えの誤りと、原文と照合できず捨てられる記述が出る。ここは逆に、
**原文の文を1文も書き換えずに並べる**。言い換えが無いので誤りが入らず、モデルを呼ばないので速い。

1. 文書を、見出しごとの「章・節」に分ける（見出しが無ければページのまとまり）
2. 各ブロックを文に分け、中身の無い文（作業指示・コマンド・ページ番号・目次の断片・疑問文・短い見出し語）を除く
3. 文ごとに重要度をつける（節の冒頭・定義・結果や結論を表す語・数値・文書全体で繰り返し出てくる語・長さ）
4. 同じ内容の文を重ねず、すべての節から少なくとも1文は選ぶように、文字数の予算まで重要な順に選ぶ
5. 文書の順に、節ごとに並べて返す（各文にページと、元のブロックを付ける）

選ぶのはプログラムで、文の中身は一字も変えない（PDFの行送りの空白・箇条書きの記号を整えるだけ）。
どの文を載せるかは「重要そうか」の推定で、載らなかった文が重要でないとは限らない。
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field, replace

from app.core.lang import detect_language, is_latin, split_sentences_en, tokens_en
from app.pdf.extractor import Block
from app.pdf.text_processor import _PROMPT_LINE, block_priority, is_code_block, is_directive_sentence, section_key

from .attribution import _bigrams
from .citations import is_vacuous
from .fidelity import tidy_pdf_spaces
from .schemas import STATUS_OK, Claim, KeyGroup

# ---------------------------------------------------------------- 予算

_FULL_BELOW = 2550          # 抜き出せる文の合計がこの文字数までなら、ほぼ全部載せる
_RATIO_ABOVE = 0.45         # それを超えた分は、この割合だけ載せる
_BUDGET_CAP = 9000          # 長い資料でも、載せる文字数の上限
_MAX_PER_GROUP = 30         # 1つの節から載せる文の上限（節ごとの偏りは、選ぶたびの減点でも抑える）

# ---------------------------------------------------------------- 文の判定

_TERMINAL = ("。", "．", ".", "！", "？", "!", "?", "」", "）", ")")
_JA_CONTINUE = re.compile(r"^(?:が|を|に|の|で|と|も|へ|や|は|から|まで|より|って|、|，)")
_URL = re.compile(r"https?://|www\.|[\w.\-]+@[\w.\-]+\.\w+")
_QUESTION_END = re.compile(r"[？?]\s*[」）)]?$")
_PAGE_FURNITURE = re.compile(r"(?:pp\.?\s?\d|Vol\.?\s?\d|Transactions|No\.\s?\d|©|\(c\)|copyright|all rights reserved|"
                             r"禁無断|無断転載|転載禁止)", re.I)
_PROFILE_HEAD = re.compile(r"^\s*(?:\d+[.)．\s]*)?(?:自己紹介|プロフィール|講師紹介|登壇者|会社概要|会社紹介|職歴|経歴|About (?:me|us)|Speaker|Biography|"
                           r"Agenda|Outline|Contents|目次|アジェンダ|謝辞|Acknowledg|Thank you|ご清聴)|目次\s*$", re.I)
_PERSON_LINE = re.compile(r"^(?:担当|講師|氏名|所属|連絡先|開講|曜日|時限|場所|教室|職歴|メール|e-?mail|tel|電話|住所)\s*[:：・]", re.I)

# 重要度の手がかり
_DEFINITION = re.compile(r"(?:とは[、,，]|を意味する|を指す|を表す|と定義|と呼ばれ|のことである|のことを)")
_DEFINITION_EN = re.compile(r"\b(?:is defined as|are defined as|refers? to|is called|are called|is known as|are known as|stands? for|"
                            r"is a type of|is a form of|means)\b", re.I)
_FINDING = re.compile(r"結果|示唆|明らか|確認[さで]|分かる|わかる|読み取れ|判明|貢献|結論|提案|指摘|必要である|必要が|重要|大切|ポイント|目的|"
                      r"特徴|問題|課題|原因|対策|リスク|メリット|デメリット|責任|守る|防ぐ|影響|可能性|注意|基本|原則|役割")
_FINDING_EN = re.compile(r"\b(?:we (?:show|find|found|propose|conclude|demonstrate|present|argue)|results? (?:show|indicate|suggest)|"
                         r"in (?:summary|conclusion)|conclusion|key|important|essential|critical|must|should|need to|"
                         r"risk|threat|benefit|advantage|disadvantage|responsib\w+|purpose|goal|aim|principle|"
                         r"because|therefore|as a result|significant\w*|main|major|primary)\b", re.I)

_JA_TERM = re.compile(r"[一-鿿々]{2,}|[ァ-ヶー]{2,}|[A-Za-z][A-Za-z0-9\-]{2,}")
_JA_GENERIC = frozenset("こと もの ため これ それ ここ 場合 以下 以上 資料 説明 内容 部分 全体 今回 次の ところ".split())
_MIN_UTILITY = -9.0            # 重要度が低くても、中身のある文（_acceptable を通ったもの）は予算まで載せる


@dataclass
class _Sent:
    text: str
    block_ids: list[int]
    page: int
    group: int
    order: int
    first_after_heading: bool = False
    first_in_block: bool = False
    headline: bool = False             # 見出しが、そのまま要点の文になっているもの
    prior: float = 0.0
    score: float = 0.0
    grams: set[str] = field(default_factory=set)
    terms: frozenset = frozenset()

    @property
    def chars(self) -> int:
        return len(self.text)


# ---------------------------------------------------------------- 文への分割

_NON_TERMINAL_END = re.compile(r"[、，,にをはがのでともやへてしくりず]$")      # 文の途中で切れた行の終わり（折り返し）
_GLYPH_HEAD = re.compile(r"^\s*[•●◦■□▪▫◆◇▶▸►‣∙·⚫*]+\s*")
_NUM_LABEL = re.compile(r"^\s*[0-9０-９]{1,2}\s*$")


_LIST_MARK = re.compile(r"^\s*(?:[•●◦■□▪▫◆◇▶▸►‣∙·⚫*]|[①-⑳]|[0-9０-９]{1,2}[.)．）]|[(（][0-9０-９]{1,2}[)）])")


def _split_ja(text: str) -> list[str]:
    """日本語の文に分ける。PDFで整形済みの段落は句点で、箇条書き・スライドは行ごとに分ける。
    折り返しで切れた行（助詞・読点で終わる、1〜4文字だけ次の行に出た、行幅いっぱいで文が終わっていない）は、次の行につなぐ。"""
    raw_lines = [ln for ln in text.split("\n") if ln.strip()]
    maxlen = max((len(_GLYPH_HEAD.sub("", ln).strip()) for ln in raw_lines), default=0)
    items: list[str] = []
    new_item = False                                            # 記号だけの行（「⚫」）の次は、新しい項目
    for ln_raw in raw_lines:
        ln = _GLYPH_HEAD.sub("", ln_raw).strip()
        if not ln:
            new_item = True
            continue
        if _NUM_LABEL.match(ln):
            continue                                            # 「01」のような番号だけの行
        prev = items[-1] if items else ""
        wrapped = bool(prev) and not new_item and not prev.endswith(_TERMINAL) and not _LIST_MARK.match(ln_raw) and (
            bool(_NON_TERMINAL_END.search(prev)) or (len(ln) <= 4 and len(prev) >= 10)
            or (maxlen >= 20 and len(prev) >= 0.8 * maxlen))
        if wrapped:
            items[-1] = prev + ln
        else:
            items.append(ln)
        new_item = False
    out: list[str] = []
    for it in items:
        out.extend(p.strip() for p in re.split(r"(?<=[。．！？!?])", it) if p.strip())
    return out


def _split(text: str) -> list[str]:
    if is_latin(text):
        return split_sentences_en(text)
    return _split_ja(text)


def _flat_len(s: str) -> int:
    return len(re.sub(r"\s+", "", s))


def _words(s: str) -> int:
    return len(re.findall(r"[A-Za-z0-9]+", s))


def _dangling(sent: str) -> bool:
    """文の途中で終わっている（句点などで終わっていない）か。"""
    return not sent.rstrip().endswith(_TERMINAL)


def _continues(sent: str) -> bool:
    """前のブロックの文の続きとして始まっているか（助詞・小文字で始まる）。"""
    if is_latin(sent):
        return sent[:1].islower()
    return bool(_JA_CONTINUE.match(sent.strip()))


# ---------------------------------------------------------------- グループ（章・節）

_MSG_PARTICLE = re.compile(r"[はがをも]")
_MSG_EN = re.compile(r"\b(?:is|are|was|were|can|could|should|must|may|might|will|would|does|do|has|have|need|needs|requires?|means?|"
                     r"depends?|helps?|makes?|allows?|ensures?|provides?|remains?|stays?)\b", re.I)
_COMPANY_MARK = re.compile(r"創業|設立|本社|代表取締役|従業員数|上場|社以上|拠点|職歴|経歴|アカウント\s*マネージャー|登壇|founded|headquarter", re.I)


def _message_like(title: str) -> bool:
    """見出しだが、それ自体が伝えたいこと（文）になっているか。スライドは、題が要点の文になっていることが多い。"""
    t = re.sub(r"\s+", "", _GLYPH_HEAD.sub("", title))
    if is_latin(title):
        return _words(title) >= 6 and (bool(_MSG_EN.search(title)) or title.rstrip().endswith("."))
    if len(t) < 14 or _PROFILE_HEAD.search(title) or re.search(r"(?:とは|について|の流れ|の例|まとめ)[？?]?$", t):
        return False
    return bool(_MSG_PARTICLE.search(t))


@dataclass
class _Group:
    heading: str = ""
    pages: list[int] = field(default_factory=list)
    skip: bool = False


_NUMBERED = re.compile(r"^\s*(?:第\s*[0-9一二三四五六七八九十]+\s*[章節]|[0-9]+[.．)）]\s*[^\d\s.．)）]|[0-9]+(?:\.[0-9]+)+\s*\S|[IVX]+[.．]\s+\S)")


_NUMBERED_HEAD = re.compile(r"^\s*(?:[0-9]+(?:\.[0-9]+)*[.．)）]?|[IVX]+[.．]|第\s*[0-9一二三四五六七八九十]+\s*[章節])\s*")


def _is_section_label(b: Block) -> bool:
    """「1. 問題意識」「3.2 Method」のような章・節の見出し（本文と同じ大きさの文字で、見出しとして検出されなかったもの）。"""
    t = b.text.strip()
    if "\n" in t or len(t) > 40 or t.endswith(_TERMINAL) or _dangling_sentence_like(t):
        return False
    return bool(_NUMBERED.match(t)) or section_key(t) is not None


def _dangling_sentence_like(t: str) -> bool:
    """見出しにしては長い文（句点を含む）か。"""
    body = _NUMBERED_HEAD.sub("", t)
    return "。" in t or ". " in body


def _clean_title(text: str) -> str:
    return re.sub(r"\s+", " ", _GLYPH_HEAD.sub("", text.replace("\n", " "))).strip()


_AUTHOR_MARK = re.compile(r"[A-Za-z]{2,}\d?\*|[A-Za-z]{3,}\d(?=[,\s]|$)")


def _author_line(title: str) -> bool:
    """英語の論文の著者名の行か（名前に所属の番号・アスタリスクが付く。例: Ambra Brizi1*, Lucia Mannetti1 and Arie W. Kruglanski2）。"""
    return is_latin(title) and len(_AUTHOR_MARK.findall(title)) >= 2


def _build_groups(blocks: list[Block], *, per_page: bool) -> tuple[list[_Group], dict[int, tuple[int, bool]], set[int]]:
    """見出しごと（スライドはページごと）に節に分ける。返すのは 節・ブロックID→(節の番号, 見出し直後か)・それ自体が文の見出しのID。

    連続する見出しは1つの節の題にまとめる。見出しが要点の文になっている場合は、題ではなく抜き出す文の候補にする。
    """
    groups: list[_Group] = [_Group()]
    where: dict[int, tuple[int, bool]] = {}
    msg_ids: set[int] = set()
    prev_heading = False
    after_heading = False
    last_page = None
    for b in blocks:
        new_page = per_page and last_page is not None and b.page != last_page
        last_page = b.page
        if new_page and (groups[-1].heading or groups[-1].pages or msg_ids):
            groups.append(_Group())
            prev_heading = False
        if b.is_heading and _author_line(_clean_title(b.text)):
            continue                                            # 著者名の行（Brizi1*, Mannetti1 and Kruglanski2）は、節の題にも文にもしない
        if b.is_heading:
            title = _clean_title(b.text)
            if not prev_heading and not per_page and (groups[-1].heading or groups[-1].pages):
                groups.append(_Group())
            g = groups[-1]
            if _PROFILE_HEAD.search(title):
                g.skip = True
            if _message_like(title):
                where[b.id] = (len(groups) - 1, True)
                msg_ids.add(b.id)
                g.pages.append(b.page)
            elif g.heading and len(g.heading) + len(title) < 90:
                g.heading += " / " + title
            elif not g.heading:
                g.heading = title[:90]
            prev_heading, after_heading = True, True
            continue
        gi = len(groups) - 1
        where[b.id] = (gi, after_heading)
        groups[gi].pages.append(b.page)
        prev_heading, after_heading = False, False
    return groups, where, msg_ids


def _label_pages(groups: list[_Group]) -> None:
    """題の無い節は、ページを題にする。"""
    for g in groups:
        if not g.heading and g.pages:
            a, b = min(g.pages), max(g.pages)
            g.heading = f"p.{a}" if a == b else f"p.{a}–{b}"


# ---------------------------------------------------------------- 候補の文

def _is_slide_like(blocks: list[Block]) -> bool:
    """スライド・箇条書き中心の資料か（1ページあたりの文字が少なく、句点で終わる文が少ない）。"""
    pages = max((b.page for b in blocks), default=1)
    chars = sum(len(b.text) for b in blocks)
    sents = [s for b in blocks if not b.is_heading for s in _split(b.text)]
    if not sents:
        return True
    ended = sum(1 for s in sents if not _dangling(s)) / len(sents)
    per_page = chars / pages
    return per_page < 450 or (per_page < 800 and ended < 0.5)


def _acceptable(sent: str, *, slide: bool, doc_en: bool = False) -> bool:
    """抜き出す文として使えるか。内容を伝えない断片・作業指示・コマンド・疑問文などを除く。"""
    flat = re.sub(r"\s+", "", sent)
    latin = is_latin(sent)
    if _PROMPT_LINE.search(sent):
        return False                                            # コマンドの実行例
    if sent.rstrip().endswith(("、", "，", ",", "：", ":", "≠", "＝", "=", "→", "＋", "+", "/", "・")):
        return False                                            # 途中で切れた行
    if latin and not doc_en and not (_words(sent) >= 10 and sent.rstrip().endswith((".", "!"))):
        return False                                            # 日本語の資料の中の、英字だけの行（設定・コマンド・URL・用語）
    if latin:
        n = _words(sent)
        if n < (4 if slide else 6) or n > 70:
            return False
        if sent.lstrip()[:1].islower() or _FRONT_EN.search(sent):
            return False                                        # 文の途中から始まる断片、表紙の情報（Keywords・Corresponding author・メールアドレス）
    else:
        if len(flat) < (12 if slide else 18) or len(flat) > 260:
            return False
        if is_directive_sentence(sent) or is_vacuous(sent):
            return False
    if _URL.search(sent) or _PAGE_FURNITURE.search(sent) or _PERSON_LINE.match(sent.strip()):
        return False
    if is_code_block(sent) and not _has_prose(sent):
        return False
    if _QUESTION_END.search(sent.strip()):
        return False
    digits = len(re.findall(r"\d", flat))
    if digits and digits / max(1, len(flat)) > 0.45:
        return False                                            # 表の数値の列
    if not slide and _dangling(sent):
        return False                                            # 句点の無い行（見出し・著者名・図の注・途中で切れた文）。本文の文章は句点で終わる
    return True


_FRONT_EN = re.compile(r"^\s*(?:keywords?|corresponding author|correspondence|received|accepted|published|e-?mail)\b|\bcorresponding author\b|@[\w.\-]+\.\w{2,}", re.I)
_CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿々]")
_MAX_LABELS = 24                    # 1つの節（スライド1枚）に並べる項目名の上限


def _label_ok(t: str) -> bool:
    """スライドの短い項目名（「氏名」「クラウド基盤」「機密性（Confidentiality）」）として載せてよいか。文ではないが、スライドの内容そのもの。"""
    flat = re.sub(r"\s+", "", t)
    if not 2 <= len(flat) <= 30 or len(_CJK.findall(flat)) < 2:
        return False
    if _PROMPT_LINE.search(t) or _URL.search(t) or _PAGE_FURNITURE.search(t) or _PERSON_LINE.match(t.strip()):
        return False
    if t.rstrip().endswith(("、", "，", ",", "：", ":", "≠", "＝", "=", "→", "＋", "+", "/", "・")) or _QUESTION_END.search(t.strip()):
        return False
    if is_directive_sentence(t) or is_vacuous(t) or is_code_block(t):
        return False
    if re.search(r"[はがをにでとのもへて]$", flat) or re.search(r"[（(]続き[）)]", flat):
        return False                                            # 文の途中で切れた断片・「（続き）」
    digits = len(re.findall(r"\d", flat))
    return not (digits and digits / len(flat) > 0.3)


def _collect_labels(blocks: list[Block], groups: list[_Group], where: dict[int, tuple[int, bool]],
                    skip_ids: set[int], msg_ids: set[int], taken: set[str]) -> dict[int, list[Claim]]:
    """文として載せなかった短い項目名を、節（スライド）ごとに集める。原文のまま・出てきた順。"""
    out: dict[int, list[Claim]] = {}
    seen = set(taken)
    for b in blocks:
        if (b.is_heading and b.id not in msg_ids) or b.id in skip_ids or b.id not in where:
            continue
        gi, _ = where[b.id]
        if groups[gi].skip:
            continue
        for raw in _split(b.text):
            text = tidy_pdf_spaces(re.sub(r"\s+", " ", raw).strip()).lstrip("・ ")      # 行頭の「・」だけ外す（原文の部分文字列のまま）
            key = _norm_key(text)
            if not text or key in seen or key == _norm_key(groups[gi].heading) or not _label_ok(text):
                continue
            seen.add(key)
            if len(out.setdefault(gi, [])) < _MAX_LABELS:
                out[gi].append(Claim(text=text, block_ids=[b.id], status=STATUS_OK))
    return out


def _has_prose(sent: str) -> bool:
    return bool(re.search(r"[぀-ヿ一-鿿]", sent)) or _words(sent) >= 6


def _norm_key(s: str) -> str:
    return re.sub(r"[\s。．.、,]+", "", unicodedata.normalize("NFKC", s)).lower()


def _candidates(blocks: list[Block], groups: list[_Group], where: dict[int, tuple[int, bool]],
                prior: dict[int, float], skip_ids: set[int], slide: bool, msg_ids: set[int], doc_en: bool) -> list[_Sent]:
    out: list[_Sent] = []
    last: _Sent | None = None            # 直前のブロックの末尾の文（ページ・段をまたぐ文をつなぐため）
    last_block: Block | None = None
    order = 0
    for b in blocks:
        if (b.is_heading and b.id not in msg_ids) or b.id in skip_ids or b.id not in where:
            last, last_block = None, None
            continue
        gi, after = where[b.id]
        if groups[gi].skip:
            last, last_block = None, None
            continue
        sents = _split(b.text)
        merged = False
        para_like = not slide and last_block is not None and len(last_block.text) >= 40 and len(last.text if last else "") >= 12
        if (sents and last is not None and last_block is not None and 0 <= b.page - last_block.page <= 1
                and last.group == gi and _dangling(last.text) and (_continues(sents[0]) or para_like)):
            sep = " " if is_latin(sents[0]) else ""
            last.text = tidy_pdf_spaces(re.sub(r"\s+", " ", last.text.rstrip() + sep + sents[0].lstrip()))   # 原文の2つのブロックにまたがる1文
            last.block_ids = sorted(set(last.block_ids) | {b.id})
            sents = sents[1:]
            merged = True
        created: list[_Sent] = []
        for k, raw in enumerate(sents):
            text = tidy_pdf_spaces(re.sub(r"\s+", " ", raw).strip())
            if not text:
                continue
            c = _Sent(text, [b.id], b.page, gi, order, first_after_heading=(after and k == 0 and not merged),
                      first_in_block=(k == 0 and not merged), prior=prior.get(b.id, 0.0), headline=b.id in msg_ids)
            order += 1
            out.append(c)
            created.append(c)
        if created:
            last, last_block = created[-1], b
        elif merged:
            last_block = b                                                  # 続きの文だけのブロック。つないだ文が末尾のまま
        else:
            last, last_block = None, None
    final: list[_Sent] = []
    seen: set[str] = set()
    for c in out:
        if not _acceptable(c.text, slide=slide, doc_en=doc_en):
            continue
        key = _norm_key(c.text)
        if key in seen:
            continue
        seen.add(key)
        c.grams = _bigrams(c.text)
        final.append(c)
    return final


# ---------------------------------------------------------------- 重要度

def _terms(text: str) -> frozenset:
    if is_latin(text):
        return frozenset(tokens_en(text))
    return frozenset(t for t in _JA_TERM.findall(unicodedata.normalize("NFKC", text)) if t not in _JA_GENERIC)


def _score_all(cands: list[_Sent]) -> None:
    # 文書全体で、いくつの文に出てくる語か（2文以上に出る語が、文書の主題）
    df: dict[str, int] = {}
    for c in cands:
        c.terms = _terms(c.text)
        for t in c.terms:
            df[t] = df.get(t, 0) + 1
    central: list[float] = []
    for c in cands:
        w = sum(math.log(df[t]) for t in c.terms if df[t] >= 2 and df[t] <= max(3, len(cands) * 0.5))
        central.append(w / (math.sqrt(len(c.terms)) + 1.0))
    top = max(central, default=0.0) or 1.0
    for c, cen in zip(cands, central):
        s = 0.3 * max(-3.0, min(5.0, c.prior))
        if c.headline:
            s += 1.3
        elif c.first_after_heading:
            s += 1.0
        elif c.first_in_block:
            s += 0.35
        latin = is_latin(c.text)
        if (_DEFINITION_EN if latin else _DEFINITION).search(c.text):
            s += 1.2
        if (_FINDING_EN if latin else _FINDING).search(c.text):
            s += 0.9
        if re.search(r"\d", c.text) and not re.fullmatch(r"[\d\s.,%\-–—:/]+", c.text):
            s += 0.5
        s += 1.4 * (cen / top)
        n = _words(c.text) if latin else _flat_len(c.text)
        lo, hi = (8, 40) if latin else (22, 130)
        if n < lo:
            s -= 0.5
        elif n > hi * 1.5:
            s -= 0.6
        elif n > hi:
            s -= 0.25
        c.score = s


# ---------------------------------------------------------------- 選ぶ

def budget_chars(pool_chars: int, scale: float = 1.0) -> int:
    """載せる文字数の予算。文が少ない資料はほぼ全部、多い資料は一部（上限あり）。"""
    base = min(pool_chars, _FULL_BELOW + _RATIO_ABOVE * max(0, pool_chars - _FULL_BELOW))
    return int(min(_BUDGET_CAP, base * scale))


def _similar(a: _Sent, b: _Sent) -> bool:
    if not a.grams or not b.grams:
        return False
    return len(a.grams & b.grams) / min(len(a.grams), len(b.grams)) >= 0.7


@dataclass
class KeyResult:
    groups: list[KeyGroup]
    notes: list[str] = field(default_factory=list)      # 利用者に知らせること（除外したページなど）


def _company_pages(blocks: list[Block]) -> list[int]:
    """スライドの冒頭の、講師・会社の紹介と思われるページ（資料の内容ではない）。"""
    pages: set[int] = set()
    for b in blocks:
        if b.page <= 5 and _COMPANY_MARK.search(b.text):
            pages.add(b.page)
    return sorted(pages)


def extract_key_sentences(blocks: list[Block], *, exclude_ids: set[int] | frozenset[int] = frozenset(),
                          scale: float = 1.0) -> KeyResult:
    """原文の重要な文を、節ごとにそのまま返す。文は一字も書き換えない。"""
    if not blocks:
        return KeyResult([])
    blocks = [b if (b.is_heading or not _is_section_label(b)) else replace(b, is_heading=True) for b in blocks]   # 「1. 問題意識」も見出しとして扱う
    slide = _is_slide_like(blocks)
    notes: list[str] = []
    skip = set(exclude_ids)
    if slide:
        intro = _company_pages(blocks)
        if intro:
            skip |= {b.id for b in blocks if b.page in intro}
            from .schemas import format_pages
            notes.append(f"{format_pages(intro)} は、講師・会社の紹介と思われるため、「原文の重要な文」の対象から除きました。")
    groups, where, msg_ids = _build_groups(blocks, per_page=slide or not any(b.is_heading for b in blocks))
    _label_pages(groups)
    prior = block_priority(blocks)
    cands = _candidates(blocks, groups, where, prior, skip, slide, msg_ids, detect_language(b.text for b in blocks) == "en")
    if not cands:
        return KeyResult([], notes)
    _score_all(cands)
    budget = budget_chars(sum(c.chars for c in cands), scale)

    chosen: list[_Sent] = []
    per_group: dict[int, int] = {}
    used = 0
    remaining = list(cands)
    while remaining and used < budget:
        def utility(c: _Sent) -> float:
            n = per_group.get(c.group, 0)
            return c.score + (0.9 if n == 0 else -0.25 * n)
        best = max(remaining, key=lambda c: (utility(c), -c.order))
        remaining.remove(best)
        if per_group.get(best.group, 0) >= _MAX_PER_GROUP:
            continue
        if utility(best) < _MIN_UTILITY and chosen:
            break
        if any(_similar(best, c) for c in chosen):
            continue
        if used + best.chars > budget and used > 0.8 * budget:
            continue
        chosen.append(best)
        per_group[best.group] = per_group.get(best.group, 0) + 1
        used += best.chars

    by_group: dict[int, list[_Sent]] = {}
    for c in chosen:
        by_group.setdefault(c.group, []).append(c)
    labels: dict[int, list[Claim]] = {}
    if slide:                                                   # スライドは、短い項目名が内容そのもの（文で選ばれなかったものを、並べて載せる）
        labels = _collect_labels(blocks, groups, where, skip, msg_ids, {_norm_key(c.text) for c in cands})
        for gi, items in list(labels.items()):
            inside = " ".join(_norm_key(c.text) for c in by_group.get(gi, []))
            labels[gi] = [c for c in items if _norm_key(c.text) not in inside]
            if len(labels[gi]) < 2 and gi not in by_group:       # 1つだけ孤立した項目は、読んでも意味が分からない
                del labels[gi]
    out: list[KeyGroup] = []
    for gi in sorted(set(by_group) | set(labels)):
        sents = sorted(by_group.get(gi, []), key=lambda c: c.order)
        out.append(KeyGroup(
            heading=groups[gi].heading,
            claims=[Claim(text=c.text, block_ids=list(c.block_ids), status=STATUS_OK) for c in sents],
            labels=labels.get(gi, []),
        ))
    return KeyResult(out, notes)
