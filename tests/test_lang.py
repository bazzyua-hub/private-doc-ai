"""言語の判定・英語の文分割・語幹化（英語の資料を英語のまま扱うための土台）。"""
from __future__ import annotations

from app.core.lang import detect_language, is_latin, split_sentences_en, stem_en, tokens_en
from app.summary.attribution import Attributor, _bigrams, terms_of

from helpers import blk


def test_english_text_is_latin_but_japanese_with_english_terms_is_not():
    assert is_latin("Cloud security is a shared responsibility between providers and customers.")
    assert not is_latin("AWSのIAMポリシーを設定する")
    assert not is_latin("クラウドでは、責任は利用者にもある。")
    assert detect_language(["Cloud security is shared.", "Providers secure the data center and the hardware."]) == "en"
    assert detect_language(["クラウドの責任共有モデル", "AWS", "Azure"]) == "ja"
    assert detect_language([]) == "ja"


def test_english_sentences_are_not_split_at_abbreviations_or_decimals():
    text = ("Cloud providers (e.g. AWS) secure the infrastructure. See Fig. 3 for details. "
            "Dr. Smith et al. found a 3.5% drop in 2021! Is it safe? Yes, when MFA is enabled.")
    assert split_sentences_en(text) == [
        "Cloud providers (e.g. AWS) secure the infrastructure.",
        "See Fig. 3 for details.",
        "Dr. Smith et al. found a 3.5% drop in 2021!",
        "Is it safe?",
        "Yes, when MFA is enabled.",
    ]


def test_wrapped_english_bullets_are_joined_but_separate_items_stay_apart():
    got = split_sentences_en("• Use strong passwords and\nenable MFA everywhere\n• Back up data\n• Monitor logs")
    assert got == ["Use strong passwords and enable MFA everywhere", "Back up data", "Monitor logs"]


def test_stems_match_inflections_and_stopwords_are_dropped():
    assert stem_en("secured") == stem_en("securing") == "secur"
    assert stem_en("policies") == "policy"
    assert tokens_en("The providers secured the networks") == ["provider", "secur", "network"]


def test_english_overlap_is_word_based_so_unrelated_sentences_do_not_look_alike():
    a = _bigrams("Providers secure the physical data centers and the hardware.")
    b = _bigrams("Students should submit the report before the deadline on Friday.")
    assert len(a & b) / min(len(a), len(b)) < 0.2          # 字の2-gramだと、英語は無関係な文どうしでも重なってしまう
    assert terms_of("The Providers secured the infrastructure with MFA") == ["Providers", "secured", "infrastructure"]


def test_attributor_finds_the_source_block_of_an_english_claim():
    blocks = [blk(1, 1, "Providers secure the physical data centers and the hardware."),
              blk(2, 1, "Customers manage their own accounts, identities and configuration."),
              blk(3, 2, "Backups should be stored in a separate account with restricted permissions.")]
    att = Attributor(blocks)
    assert att.attribute("Customers are responsible for managing accounts and identities.") == [2]
    assert att.support("Backups are kept in a separate account.", [3]) > 0.5
    assert att.support("Backups are kept in a separate account.", [1]) < 0.5
