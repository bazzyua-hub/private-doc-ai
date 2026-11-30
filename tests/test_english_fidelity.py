"""英語の資料の、意味のずれの検査（限定・否定・方向・全称・数値の対象）と、原文の文への置き換え。"""
from __future__ import annotations

from helpers import blk

from app.summary.attribution import Attributor
from app.summary.fidelity import FidelityChecker


def _fc():
    src = [
        "Cloud providers may secure the physical infrastructure, but customers are responsible for their own data.",
        "Multi-factor authentication blocks most automated attacks, though it does not stop every phishing attempt.",
        "About 62% of breaches involved stolen credentials, while misconfiguration accounted for 15% of incidents.",
        "Backups should be stored in a separate account. Restore tests are run every quarter.",
        "Logging costs rose by 20% after the new retention policy was introduced.",
        "Unrelated filler about the weather and the holiday schedule for next year.",
        "More filler text about cafeteria menus and parking arrangements on campus.",
        "Another paragraph describing the history of the organization and its mission statement.",
    ]
    bl = [blk(i + 1, 1 + i // 3, t) for i, t in enumerate(src)]
    att = Attributor(bl)
    return FidelityChecker(bl, att)


def kinds(fc, claim, ids):
    return [i.kind for i in fc.check(claim, ids)]


def test_a_dropped_negation_is_detected_in_english():
    assert "否定が落ちている" in kinds(_fc(), "Multi-factor authentication stops every phishing attempt.", [2])


def test_a_dropped_hedge_is_detected_in_english():
    assert "断定に変わっている" in kinds(_fc(), "Cloud providers secure the physical infrastructure.", [1])


def test_some_becoming_all_is_detected_in_english():
    bl = [blk(1, 1, "Most customers enable multi-factor authentication for administrator accounts."),
          blk(2, 1, "Filler about parking arrangements."), blk(3, 2, "Filler about cafeteria menus.")]
    fc = FidelityChecker(bl, Attributor(bl))
    assert any("すべて" in k for k in kinds(fc, "All customers enable multi-factor authentication for administrator accounts.", [1]))
    assert kinds(fc, "Most customers enable multi-factor authentication for administrator accounts.", [1]) == []


def test_a_flipped_direction_is_detected_in_english():
    assert "方向が逆" in kinds(_fc(), "Logging costs fell by 20% after the new retention policy.", [5])


def test_a_number_attached_to_the_wrong_subject_is_detected_in_english():
    fc = _fc()
    assert any("数値の対象" in k for k in kinds(fc, "62% of incidents involved stolen credentials.", [3]))
    assert kinds(fc, "62% of breaches involved stolen credentials.", [3]) == []


def test_restore_returns_the_source_sentence_word_for_word():
    fc = _fc()
    got = fc.restore("Cloud providers secure the physical infrastructure.", [1])
    assert got == "Cloud providers may secure the physical infrastructure, but customers are responsible for their own data."
    assert fc.restore("62% of incidents involved stolen credentials.", [3]).startswith("About 62% of breaches")


def test_a_hypothesis_stated_as_a_result_is_detected_in_english():
    bl = [blk(1, 1, "Rather, uncertainty salience should induce a conservative shift in both low and high-NCC people."),
          blk(2, 1, "Filler about parking arrangements."), blk(3, 2, "Filler about cafeteria menus.")]
    fc = FidelityChecker(bl, Attributor(bl))
    claim = "The results suggest that uncertainty salience induces a conservative shift in both low and high-NCC individuals."
    assert "仮説・予想が、結果として述べられている" in kinds(fc, claim, [1])
    assert "仮説・予想が、結果として述べられている" not in kinds(
        fc, "Uncertainty salience should induce a conservative shift in both low and high-NCC people.", [1])
