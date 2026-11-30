"""原文の重要な文を、章・節ごとに、書き換えずに抜き出す機能（モデルを使わない）。"""
from __future__ import annotations

import re
import unicodedata

from helpers import blk

from app.summary.keysentences import budget_chars, extract_key_sentences


def flat(t: str) -> str:
    return re.sub(r"[\s\-‐–]+", "", unicodedata.normalize("NFKC", t))


_KANJI = "雲基盤責任範囲認証権限監視記録保存復旧脆弱攻撃防御暗号鍵契約委託運用設計評価障害影響通信遮断更新履歴端末教育訓練分析報告統制規程"


def prose(n: int, seed: int = 0) -> str:
    """互いに似ていない、日本語の文を n 文（実際の論文の段落くらいの長さ）。語は漢字の組み合わせで毎回変える。"""
    import random
    rng = random.Random(seed)

    def w() -> str:
        return "".join(rng.choice(_KANJI) for _ in range(rng.choice((2, 3, 4))))

    return "".join(f"{w()}は、{w()}を{w()}するために、{w()}と{w()}を組み合わせて行う必要がある。" for _ in range(n))


def all_claims(res):
    return [c for g in res.groups for c in g.claims]


def paper():
    return [
        blk(1, 1, "クラウドの責任共有", heading=True, size=16),
        blk(2, 1, "クラウドを使っても、利用者の責任はなくならない。事業者は設備を守るが、データの管理は利用者の責任である。" + prose(8, 1)),
        blk(3, 1, "1. 責任の分け方"),
        blk(4, 1, "サービスの種類によって、利用者が管理する範囲は異なる。SaaSでは利用者が管理するのはデータと設定が中心である。" + prose(8, 2)),
        blk(5, 2, "2. アクセス制御"),
        blk(6, 2, "認証は本人であることを確認し、認可は許可された操作だけを実行させる。多要素認証は自動化された攻撃の多くを防ぐ。" + prose(8, 3)),
        blk(7, 2, "アカウントは四半期ごとに見直す。使われないアカウントは不正利用の入口になる。" + prose(8, 4)),
    ]


# ------------------------------------------------------------ 書き換えない

def test_every_extracted_sentence_is_a_verbatim_part_of_a_source_block():
    bl = paper()
    by = {b.id: b for b in bl}
    res = extract_key_sentences(bl)
    claims = all_claims(res)
    assert len(claims) >= 15
    for c in claims:
        src = "".join(flat(by[i].text) for i in c.block_ids)
        assert flat(c.text) in src, c.text


def test_sentences_are_grouped_by_heading_in_document_order_with_blocks_and_pages():
    res = extract_key_sentences(paper())
    assert [g.heading for g in res.groups] == ["クラウドの責任共有", "1. 責任の分け方", "2. アクセス制御"]
    assert {i for c in res.groups[2].claims for i in c.block_ids} == {6, 7}
    assert any(c.text.startswith("認証は本人であることを確認し") for c in res.groups[2].claims)


def test_a_numbered_line_in_body_size_text_is_recognized_as_a_section_heading():
    bl = [blk(1, 1, "1. 問題意識"), blk(2, 1, "働き方改革の進展により、近年多くの企業で仕事と生活の調和を推進する施策が実施されている。" + prose(10, 1)),
          blk(3, 1, "2 つのモデルを比べる"), blk(4, 2, "2. 先行研究の課題"),
          blk(5, 2, "既存の研究は、制度の利用に関する規範を中心に検討してきたという課題がある。" + prose(10, 2))]
    res = extract_key_sentences(bl)
    assert [g.heading for g in res.groups] == ["1. 問題意識", "2. 先行研究の課題"]


# ------------------------------------------------------------ 中身の無い文は載せない

def test_directives_commands_questions_urls_and_page_furniture_are_not_extracted():
    bl = [
        blk(1, 1, "手順", heading=True),
        blk(2, 1, "次のコマンドを実行しなさい。"),
        blk(3, 1, "[root@host]# systemctl restart httpd"),
        blk(4, 1, "クラウドは本当に安全なのだろうか？"),
        blk(5, 1, "詳しくは https://example.com/guide を参照"),
        blk(6, 1, "情報処理学会論文誌 Vol.58 No.3 pp.1-12 (2017)"),
        blk(7, 1, "ログは、何が起きたかを確認するための記録であり、保存期間を決めて運用する。"),
    ]
    got = [c.text for c in all_claims(extract_key_sentences(bl))]
    assert got == ["ログは、何が起きたかを確認するための記録であり、保存期間を決めて運用する。"]


def test_lines_without_a_period_are_dropped_in_prose_but_kept_in_slides():
    doc = [blk(1, 1, "概要", heading=True, size=16), blk(2, 1, "大矢 隆紀 神戸大学経営学研究科 博士課程"),
           blk(3, 1, "本研究は、規範の性質の違いが多元的無知の解消に与える影響を調べた。" + prose(12, 5)),
           blk(4, 1, "図の注：縦軸は総数に対する割合である")]
    texts = [c.text for c in all_claims(extract_key_sentences(doc))]
    assert len(texts) >= 10 and not any("神戸大学" in t or "図の注" in t for t in texts)


def test_a_sentence_split_across_blocks_or_pages_is_joined_into_one():
    bl = [blk(1, 1, "分析", heading=True, size=16), blk(2, 1, prose(16, 8)), blk(5, 1, "結果", heading=True, size=16),
          blk(3, 1, "分布を見ると、Sの大小によって多元的無知の発生度合いが異なっていることが読み取れるが、さらに態度の分布は"),
          blk(4, 2, "二極化する傾向があり、部分的に多元的無知が維持されていることが分かる。" + prose(10, 9))]
    bl.sort(key=lambda b: (b.page, b.id if b.id != 5 else 2.5))
    res = extract_key_sentences(bl)
    joined = ("分布を見ると、Sの大小によって多元的無知の発生度合いが異なっていることが読み取れるが、さらに態度の分布は"
              "二極化する傾向があり、部分的に多元的無知が維持されていることが分かる。")
    hit = [c for c in all_claims(res) if c.text == joined]
    assert len(hit) == 1 and hit[0].block_ids == [3, 4]
    assert not any(c.text.endswith("態度の分布は") for c in all_claims(res))


# ------------------------------------------------------------ スライド

def deck():
    bl, i = [], 0
    topics = [("クラウドサービスとは", "ブラウザやアプリから利用する"), ("認証と認可", "利用者が本人であることを確認する"),
              ("バックアップ", "取得ではなく復元できることが目的"), ("ログの役割", "問題発生後に何が起きたかを確認する記録")]
    for page, (title, line) in enumerate(topics, start=3):
        i += 1
        bl.append(blk(i, page, title, heading=True, size=24))
        i += 1
        bl.append(blk(i, page, line))
    return bl


def test_in_a_slide_deck_each_page_is_a_group_and_short_bullets_are_kept():
    res = extract_key_sentences(deck())
    assert [g.heading for g in res.groups] == ["クラウドサービスとは", "認証と認可", "バックアップ", "ログの役割"]
    assert all_claims(res)[0].text == "ブラウザやアプリから利用する"


def test_a_heading_that_is_itself_a_statement_is_extracted_as_a_sentence_not_as_a_title():
    bl = [blk(1, 5, "パスワードを2回入力しても「多要素」にはならない", heading=True, size=24),
          blk(2, 5, "知識・所持・生体のうち、異なる種類の要素を組み合わせる")]
    res = extract_key_sentences(bl)
    texts = [c.text for c in all_claims(res)]
    assert "パスワードを2回入力しても「多要素」にはならない" in texts
    assert res.groups[0].heading == "p.5"


def test_speaker_and_company_intro_pages_are_left_out_with_a_note():
    bl = [blk(1, 3, "講師紹介", heading=True, size=24), blk(2, 3, "職歴：セキュリティベンダー勤務、技術サポートを担当"),
          blk(3, 4, "会社について", heading=True, size=24), blk(4, 4, "1985年創業の、英国発のセキュリティ企業です"),
          blk(5, 6, "責任共有モデル", heading=True, size=24), blk(6, 6, "クラウドを使っても、責任はゼロにならない")]
    res = extract_key_sentences(bl)
    assert [c.text for c in all_claims(res)] == ["クラウドを使っても、責任はゼロにならない"]
    assert any("p.3-4" in n and "紹介" in n for n in res.notes)


def test_a_table_of_contents_group_is_skipped():
    bl = [blk(1, 5, "第10講目次", heading=True, size=24), blk(2, 5, "責任共有モデルとアクセス制御とログとバックアップを順に学ぶ。"),
          blk(3, 6, "責任共有モデル", heading=True, size=24), blk(4, 6, "クラウドを使っても、責任はゼロにならない")]
    assert [c.text for c in all_claims(extract_key_sentences(bl))] == ["クラウドを使っても、責任はゼロにならない"]


# ------------------------------------------------------------ 量

def test_budget_is_everything_for_thin_documents_a_share_for_long_ones_and_capped():
    assert budget_chars(1500) == 1500
    assert 2550 < budget_chars(6000) < 6000
    assert budget_chars(10 ** 6) == 9000
    assert budget_chars(6000, 2.0) > budget_chars(6000)


def test_a_long_document_gets_a_selection_that_spreads_over_all_sections():
    bl, n = [], 0
    for sec in range(12):
        n += 1
        bl.append(blk(n, sec + 1, f"{sec + 1}. 第{sec + 1}節のテーマ{sec}", heading=True))
        for k in range(10):
            n += 1
            bl.append(blk(n, sec + 1, prose(7, sec * 10 + k + 1)))
    res = extract_key_sentences(bl)
    assert len(res.groups) == 12                                  # どの節からも、少なくとも1文は載る
    assert sum(len(c.text) for c in all_claims(res)) <= 9000


def test_duplicate_sentences_are_listed_once():
    bl = [blk(1, 1, "概要", heading=True), blk(2, 1, "クラウドを使っても、責任はゼロにならない。"), blk(3, 2, "概要", heading=True),
          blk(4, 2, "クラウドを使っても、責任はゼロにならない。")]
    assert len(all_claims(extract_key_sentences(bl))) == 1


def test_empty_input_gives_nothing():
    assert extract_key_sentences([]).groups == []


# ------------------------------------------------------------ スライドの短い項目名

def _slide_pages():
    bl = []
    for pg in range(1, 7):
        bl.append(blk(pg * 10, pg, f"第{pg}章 クラウドの基礎知識", heading=True, size=24))
        bl.append(blk(pg * 10 + 1, pg, "クラウドを使っても、利用者の責任はなくならない"))
    bl.append(blk(90, 3, "氏名\n学籍番号\nメールアドレス\n提出レポート"))
    return bl


def test_short_slide_labels_are_listed_per_slide_verbatim():
    bl = _slide_pages()
    by = {b.id: b for b in bl}
    res = extract_key_sentences(bl)
    labelled = [g for g in res.groups if g.labels]
    assert len(labelled) == 1
    assert [c.text for c in labelled[0].labels] == ["氏名", "学籍番号", "メールアドレス", "提出レポート"]
    for c in labelled[0].labels:
        assert flat(c.text) in flat(by[c.block_ids[0]].text)
    assert 90 in labelled[0].block_ids()


def test_labels_are_not_collected_for_prose_documents_or_fragments():
    res = extract_key_sentences(paper())
    assert not any(g.labels for g in res.groups)
    bl = _slide_pages()
    bl[-1] = blk(90, 3, "これまで演習では\n詳細は（続き）")
    assert not any(g.labels for g in extract_key_sentences(bl).groups)


def test_a_single_orphan_label_is_not_shown_alone():
    bl = _slide_pages()
    bl[-1] = blk(90, 3, "氏名")
    res = extract_key_sentences(bl)
    # 文の無い節に、項目名が1つだけ載ることはない（意味が分からないため）
    assert all(g.claims or len(g.labels) >= 2 for g in res.groups)


def test_labels_appear_in_text_html_and_json():
    from app.gui.html import result_to_html
    from app.summary.schemas import Claim, Section, SummaryResult, STATUS_OK
    bl = _slide_pages()
    res = extract_key_sentences(bl)
    r = SummaryResult(mode="fast", doc_kind="slide", source_name="a.pdf", page_count=6,
                      sections=[Section("概要", [Claim("要約", [], STATUS_OK)])], key_groups=res.groups, evidence={b.id: b for b in bl})
    assert "項目: 氏名 ／ 学籍番号 ／ メールアドレス ／ 提出レポート" in r.render_text()
    assert "氏名 ／ 学籍番号" in result_to_html(r)
    labels = [g["labels"] for g in r.to_dict()["key_sentences"] if g["labels"]]
    assert labels and labels[0][0]["text"] == "氏名"


def test_bare_headings_are_not_main_points_but_statements_are():
    from app.summary.summarizer import _is_bare_label
    for t in ("03アクセス制御。", "多要素認証（MFA）。", "第10講クラウド提供とセキュリティ。"):
        assert _is_bare_label(t), t
    for t in ("ログの取得だけでは不十分である", "バックアップの目的は復元である", "情報の重要度に応じて対策を変える",
              "クラウドコンピューティングは後期開講科目", "Zero Trust architecture overview"):
        assert not _is_bare_label(t), t


def test_a_command_with_only_a_japanese_label_in_front_is_a_code_echo_not_a_point():
    from app.summary.summarizer import _is_code_echo
    assert _is_code_echo("ゲストOSコンソールfromコマンドプロンプト[tduser@iot]$ ip a。")
    assert not _is_code_echo("ゲストOSのIPアドレスは、[tduser@iot]$ ip a を実行して確認する")
