"""スライドPDF（教材・講義資料）で、実PDFの読み合わせで見つかった不具合の回帰テスト。

- 正誤問題の「誤った文」を、資料の主張として要点にしてしまった（答えは「正しくない」）
- 資料の取り扱い・免責の注意書きが、「やること」や概要に入った
- 行の折り返しで別ブロックになった文が、「利用すること」のような断片になった
- 「責任共有の具体例が示されている」のような、中身の無い要点
"""
from __future__ import annotations

from helpers import blk

from app.pdf.text_processor import clean_blocks
from app.summary.citations import is_vacuous
from app.summary.tasks import extract_instructions


def _quiz_deck():
    return [
        blk(1, 1, "第10講 クラウド提供とセキュリティ", heading=True),
        blk(2, 2, "クラウドとは、インターネット経由で計算資源を使うサービスである。責任共有モデルでは利用者にも責任がある。"),
        blk(3, 7, "クラウドサービスは安全か", heading=True),
        blk(4, 7, "大手クラウド事業者を利用すれば、利用者側のセキュリティ対策は不要である。"),
        blk(5, 7, "A 正しい", heading=True),
        blk(6, 7, "クラウド事業者にすべて任せられる"),
        blk(7, 7, "B 正しくない", heading=True),
        blk(8, 7, "利用者にも守るべき範囲がある"),
        blk(9, 8, "責任共有モデルでは、データセンターの入退室は事業者、アカウントの管理は利用者が担う。"),
    ]


def test_true_false_quiz_pages_are_not_treated_as_claims_of_the_document():
    res = clean_blocks(_quiz_deck())
    pages = {b.page for b in res.blocks}
    assert 7 not in pages and {1, 2, 8} <= pages
    assert not any("対策は不要である" in b.text for b in res.blocks)
    assert any("正誤問題のページ（p.7）" in w for w in res.warnings)


def test_a_normal_page_with_a_short_option_like_line_is_not_taken_for_a_quiz():
    bl = [blk(1, 1, "手順の選び方", heading=True),
          blk(2, 1, "A 正しい手順を選ぶには、次の3点を確認する。"),
          blk(3, 1, "確認の結果は、必ず記録に残す。")]
    assert {b.page for b in clean_blocks(bl).blocks} == {1}


def test_usage_notice_and_disclaimer_page_is_left_out():
    bl = [blk(1, 1, "クラウドコンピューティング 担当：寺田", heading=True),
          blk(2, 2, "本教材の取り扱いについて＜注意＞", heading=True),
          blk(3, 2, "1. 本教材は、受講者の個人での学習のためだけに"),
          blk(4, 2, "利用すること"),
          blk(5, 2, "担当講師は、以下のことに対する責任を負いません。"),
          blk(6, 2, "転載禁止\n転送禁止\n共有禁止\n複製禁止"),
          blk(7, 3, "クラウドは、責任共有モデルで運用される。利用者にも守る範囲がある。")]
    res = clean_blocks(bl)
    assert {b.page for b in res.blocks} == {1, 3}
    assert any("取り扱い・免責" in w for w in res.warnings)
    # 「責任を負いません」を含むだけの普通のページは残す（注意書きの見出しが無い）
    keep = clean_blocks([blk(1, 1, "契約の責任", heading=True), blk(2, 1, "事業者は、間接損害について責任を負いません。ただし故意の場合は除く。")])
    assert {b.page for b in keep.blocks} == {1}


def test_a_sentence_wrapped_into_two_blocks_is_joined_for_the_instruction():
    bl = [blk(1, 2, "1. 本教材は、受講者の個人での学習のためだけに"),
          blk(2, 2, "利用すること"),
          blk(3, 2, "2. 本教材を適切に管理し、第三者への転送や譲渡、"),
          blk(4, 2, "SNSサイト等への投稿・アップロードを行わないこ\nと、および不正アクセスから保護すること")]
    got = [c.text for c in extract_instructions(bl)]
    assert got == ["本教材は、受講者の個人での学習のためだけに利用すること",
                   "本教材を適切に管理し、第三者への転送や譲渡、SNSサイト等への投稿・アップロードを行わないこと、および不正アクセスから保護すること"]


def test_label_only_instructions_are_not_listed_but_short_full_directives_are():
    bl = [blk(1, 1, "事前に確認すること"),                       # リストの見出し（何を確認するのか、書いていない）
          blk(2, 1, "• 障害をどう検知するか\n• 事業者からどう通知されるか"),
          blk(3, 2, "次の問いに答えなさい。"),
          blk(4, 2, "レポートを提出すること。")]
    got = [c.text for c in extract_instructions(bl)]
    assert got == ["次の問いに答えなさい。", "レポートを提出すること。"]


def test_content_free_points_about_what_the_slide_shows_are_vacuous():
    assert is_vacuous("責任共有の具体例が示されている")
    assert is_vacuous("規格の一覧が紹介されている")
    assert not is_vacuous("入退室は事業者、アカウントの登録・削除は利用者が担う")
