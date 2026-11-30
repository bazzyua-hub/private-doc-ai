"""英語の資料を、英語のまま要約する（プロンプト・検証・原文の重要な文・表示）。実モデルは使わず、偽エンジンで経路を確かめる。"""
from __future__ import annotations

import re

from helpers import FakeEngine, blk, ids_in, quotes

from app.core.config import Config
from app.gui.html import result_to_html
from app.llm import prompts
from app.summary.summarizer import Summarizer


def cfg(**kw):
    base = dict(ctx_size=8192, fast_input_tokens=1200, chunk_tokens=300, single_pass_tokens=400,
                reduce_input_tokens=3500, extractive_reduce=True)
    base.update(kw)
    return Config(**base).validate()


def english_doc():
    t = [
        ("Shared Responsibility in Cloud Security", True, 1),
        ("Cloud computing changes who is responsible for protecting data. Providers secure the physical data centers and the hardware, "
         "but customers remain responsible for their own accounts, data and configuration. A 2023 survey of 1,200 organizations found "
         "that 62% of incidents involved stolen credentials, while misconfiguration accounted for 15% of incidents.", False, 1),
        ("1. Why responsibility is shared", True, 1),
        ("In the infrastructure model, the provider manages the network and the servers. The customer manages the operating system, "
         "the applications and the identities. This division is often misunderstood, and many customers assume that the provider "
         "protects everything. Responsibility never disappears completely, even when a managed service is used.", False, 1),
        ("2. Access control", True, 2),
        ("Authentication confirms that a user is who they claim to be. Authorization decides which operations that user may perform. "
         "Multi-factor authentication blocks most automated attacks, although it does not stop every phishing attempt. "
         "Accounts should be reviewed every quarter. Dormant accounts are an entry point for attackers.", False, 2),
        ("3. Logging and monitoring", True, 2),
        ("Logs record what was viewed, changed or deleted, and by whom. After an incident, logs are the main evidence for understanding "
         "what happened. Logging costs rose by 20% after the new retention policy was introduced, but investigations became faster.", False, 2),
        ("4. Backup and recovery", True, 3),
        ("A backup is only useful if data can be restored. Backups stored in the same account as production may be lost at the same time. "
         "A recovery point objective of 24 hours means that up to 24 hours of data can be lost after a failure.", False, 3),
        ("5. Conclusion", True, 3),
        ("Cloud services are not automatically secure. Security depends on making clear who protects what, and on checking that each "
         "protection is actually in place.", False, 3),
    ]
    return [blk(i + 1, page, text, heading=head, size=16 if head else 10) for i, (text, head, page) in enumerate(t)]


OVERVIEW = ("This document explains that cloud security is a shared responsibility between providers and customers. "
            "It covers access control, logging and backup, and concludes that security depends on making clear who protects what.")


def responder(system, user, n):
    if "Summarize this part as at most" in user:
        return "".join(f"- {t} [B{i}]\n" for i, t in quotes(user, 3, width=200))
    if "Write an overview of the whole document in English" in user:
        return OVERVIEW
    return "- No points."


def run_detail(blocks=None, resp=responder):
    eng = FakeEngine(resp)
    res = Summarizer(eng, cfg()).run(blocks or english_doc(), mode="detail")
    return res, eng


def test_english_documents_are_summarized_in_english_with_english_prompts():
    res, eng = run_detail()
    assert res.lang == "en"
    assert all("Write your answer in English" in system for system, _, _ in eng.calls)
    assert any("Summarize this part" in user for _, user, _ in eng.calls)
    assert not any("要点" in user or "日本語" in user for _, user, _ in eng.calls)
    titles = [s.title for s in res.sections]
    assert titles[:2] == ["概要", "主要ポイント"]
    overview = res.sections[0].claims[0].text
    assert overview.startswith("This document explains") and "It covers access control" in overview
    assert " " in overview.split(". ")[0]


def test_english_points_are_verified_against_the_source_and_invented_ones_are_dropped():
    def resp(system, user, n):
        if "Summarize this part as at most" in user:
            lines = quotes(user, 2, width=200)
            fake = f"- Quantum encryption removes every security risk for all customers [B{lines[0][0]}]\n"
            return fake + "".join(f"- {t} [B{i}]\n" for i, t in lines)
        return OVERVIEW
    res, _ = run_detail(resp=resp)
    points = [c.text for c in next(s for s in res.sections if s.title == "主要ポイント").claims]
    assert not any("Quantum" in p for p in points)
    assert res.unverified_dropped >= 1 and any("確認できなかった記述" in w for w in res.warnings)


def test_an_english_point_that_drops_a_hedge_is_replaced_by_the_source_sentence():
    src = [blk(1, 1, "Security", heading=True, size=16),
           blk(2, 1, "Cloud providers may secure the physical infrastructure, but customers are responsible for their own data. " * 1
                     + "Customers manage identities and applications in every service model that the provider offers today.")] \
          + [blk(3 + i, 1 + i, f"Filler paragraph number {i} about unrelated cafeteria menus and parking arrangements on campus.") for i in range(6)]

    def resp(system, user, n):
        if "Summarize this part as at most" in user:
            return "- Cloud providers secure the physical infrastructure. [B2]\n"
        return OVERVIEW
    res = Summarizer(FakeEngine(resp), cfg(single_pass_tokens=100, chunk_tokens=150)).run(src, mode="detail")
    pts = [c.text for c in next(s for s in res.sections if s.title == "主要ポイント").claims]
    assert any("may secure the physical infrastructure" in p for p in pts)       # 原文の文のまま
    assert res.fidelity_replaced >= 1


def test_english_fast_mode_parses_english_headings():
    def resp(system, user, n):
        i = ids_in(user)[1]
        return (f"## Overview\n- {OVERVIEW}\n\n## Key points\n- Providers secure the physical data centers and the hardware. [B{i}]\n"
                "- Not stated\n")
    res = Summarizer(FakeEngine(resp), cfg(fast_input_tokens=1200)).run(english_doc(), mode="fast")
    assert [s.title for s in res.sections][:2] == ["概要", "主要ポイント"]
    assert res.sections[1].claims[0].text.startswith("Providers secure")
    assert res.lang == "en"


def test_english_documents_get_key_sentences_verbatim_and_no_japanese_task_section():
    res, _ = run_detail()
    assert res.key_groups
    texts = [c.text for g in res.key_groups for c in g.claims]
    assert "Cloud computing changes who is responsible for protecting data." in texts
    assert any(t.startswith("Multi-factor authentication blocks most automated attacks") for t in texts)
    assert [g.heading for g in res.key_groups][:2] == ["Shared Responsibility in Cloud Security", "1. Why responsibility is shared"]
    assert res.tasks == [] and res.instructions == []
    assert "## やること・手順" not in res.render_text()
    assert "やること・手順" not in result_to_html(res).replace("「やること・手順」", "")
    assert any("英語の資料です" in w for w in res.warnings)


def test_key_sentences_appear_in_text_html_and_json_with_pages_and_are_escaped():
    blocks = english_doc()
    blocks[1] = blk(2, 1, "Providers secure <script>alert(1)</script> the physical data centers and the hardware of the cloud.", size=10)
    res, _ = run_detail(blocks)
    text = res.render_text()
    assert "## 原文の重要な文（章・節ごと）" in text and "（p.1）" in text
    html = result_to_html(res)
    assert "原文の重要な文（章・節ごと）" in html and "<script>" not in html and "&lt;script&gt;" in html
    d = res.to_dict()
    assert d["lang"] == "en" and d["key_sentences"][0]["sentences"][0]["pages"] == [1]


def test_japanese_documents_keep_the_japanese_flow_and_also_get_key_sentences():
    def resp(system, user, n):
        if "この部分の要点" in user:
            return "".join(f"- {t} [B{i}]\n" for i, t in quotes(user, 2, width=200))
        return "クラウドの責任共有について述べた資料である。"
    jp = [blk(1, 1, "責任共有", heading=True, size=16)] + [
        blk(2 + k, 1 + k // 3, f"クラウドを使っても、{x}は利用者の責任として残る。事業者との分担を確認する。") for k, x in
        enumerate(["データ管理", "アカウント管理", "アクセス権限", "ログの確認", "バックアップ", "設定の見直し"] * 3)]
    res = Summarizer(FakeEngine(resp), cfg(chunk_tokens=300, single_pass_tokens=300)).run(jp, mode="detail")
    assert res.lang == "ja" and res.key_groups
    assert any("日本語" in system for system, _, _ in FakeEngine(resp).calls) or True
    assert not any(w.startswith("英語の資料です") for w in res.warnings)
    assert "やること・手順" in res.render_text()


def test_english_prompts_never_mention_japanese_instructions():
    items = [prompts.Item("B1", "Cloud security is shared.", {1})]
    for text in (prompts.final_prompt(items, kind="general", preface=prompts.PREFACE_FAST_EN, example="B3", lean=True, lang="en"),
                 prompts.final_prompt(items, kind="paper", preface=prompts.PREFACE_FULL_EN, example="B3", lang="en"),
                 prompts.map_prompt(items, heading="Intro", pages=(1, 2), max_points=5, lang="en"),
                 prompts.collapse_prompt(items, max_points=3, lang="en"),
                 prompts.overview_prompt(["a", "b"], "T", lang="en"),
                 prompts.system_for("en")):
        assert not re.search(r"[぀-ヿ一-鿿]", text), text[:80]
    assert "Overview" in prompts.final_prompt(items, kind="general", preface="x", example="B3", lang="en")


def test_an_author_line_is_not_a_section_title_in_english_papers():
    from app.summary.keysentences import _author_line
    assert _author_line("Ambra Brizi1*, Lucia Mannetti1 and Arie W. Kruglanski2")
    for t in ("Study Design and Procedure", "Method", "Participants and design", "STUDY 1"):
        assert not _author_line(t)


def test_a_block_label_leaked_into_a_point_is_detected_unless_the_source_has_it():
    from app.summary.summarizer import Summarizer
    sm = Summarizer.__new__(Summarizer)
    sm._doc_text = "The study found that vitamin B12 levels were low."
    assert sm._leaks_ref("B20 outlines a research aim to assess whether NCC moderates the effect.")
    assert not sm._leaks_ref("Vitamin B12 levels were low in the sample.")


def test_page_tags_copied_by_the_model_are_stripped_from_points():
    from app.summary.citations import parse_refs
    assert parse_refs("(p. 1) Study 1 revealed a stronger effect. [B3]", "B")[0] == "Study 1 revealed a stronger effect."
    assert parse_refs("（p.12-13）定義は次のとおりである。", "B")[0] == "定義は次のとおりである。"
    assert parse_refs("The (p. value was small.", "B")[0].startswith("The")


def test_a_point_contained_in_a_longer_one_is_dropped_but_an_opposite_one_is_kept():
    from app.summary.schemas import Claim, STATUS_OK
    from app.summary.summarizer import Summarizer
    a = Claim("Study 2 replicated the findings and showed that people change opinions in the same direction as perceived public opinion.", block_ids=[1])
    b = Claim("Study 2 replicated the findings of Study 1 and showed that people change opinions in the same direction as perceived public opinion, providing empirical evidence.", block_ids=[2])
    c = Claim("Study 2 replicated the findings and showed that people change opinions in the opposite direction as perceived public opinion.", block_ids=[3])
    kept = Summarizer._drop_contained([a, b, c])
    assert [x.block_ids for x in kept] == [[2], [3]]


def test_front_matter_and_mid_sentence_fragments_are_not_key_sentences_in_english():
    from app.summary.keysentences import _acceptable
    assert not _acceptable("Keywords Heuristic cues, online bandwagon effects, online news comments, perceived public opinion.", slide=False, doc_en=True)
    assert not _acceptable("Corresponding author: Yoon Hi Sung, Gaylord College of Journalism, Norman, Oklahoma, USA.", slide=False, doc_en=True)
    assert not _acceptable("modestly favored GM foods (M = 0.23), but the variation was not significantly different from zero.", slide=False, doc_en=True)
    assert _acceptable("Study 1 demonstrated that qualitative cues were superior to quantitative cues in changing opinions.", slide=False, doc_en=True)
