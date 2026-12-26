from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from taller_ledger import AmbiguousApprovalError, approved, decisions, record_id

if TYPE_CHECKING:
    from collections.abc import Callable

    Make = Callable[..., Any]


def test_nothing_is_approved_without_a_passed_decision(
    artifact: Make, decision: Make, memory: Make
) -> None:
    a = artifact()
    assert approved(memory([]), "a") is None
    assert approved(memory([a]), "a") is None
    assert approved(memory([a, decision(record_id(a), "refused")]), "a") is None
    assert approved(memory([a, decision(record_id(a))]), "a") == record_id(a)
    assert approved(memory([a, decision(record_id(a))]), "b") is None


def test_the_latest_decision_counts(artifact: Make, decision: Make, memory: Make) -> None:
    a = artifact()
    key = record_id(a)
    early, late = decision(key, "passed", 9), decision(key, "refused", 11)
    assert approved(memory([a, early, late]), "a") is None
    again = decision(key, "passed", 12)
    assert approved(memory([a, early, late, again]), "a") == key


def test_a_disagreement_at_the_latest_time_is_not_approval(
    artifact: Make, decision: Make, memory: Make
) -> None:
    a = artifact()
    key = record_id(a)
    split = [decision(key, "passed", 11), decision(key, "refused", 11)]
    assert approved(memory([a, *split]), "a") is None
    agreed = [decision(key, "passed", 11), decision(key, "passed", 11, "other")]
    assert approved(memory([a, decision(key, "refused", 9), *agreed]), "a") == key


def test_an_approved_replacement_takes_over_until_it_is_refused(
    artifact: Make, decision: Make, memory: Make
) -> None:
    old = artifact()
    new = artifact("a", "2", [record_id(old)])
    first = [old, new, decision(record_id(old), "passed", 9)]
    assert approved(memory(first), "a") == record_id(old)
    second = [*first, decision(record_id(new), "passed", 8)]
    assert approved(memory(second), "a") == record_id(new)
    third = [*second, decision(record_id(new), "refused", 12)]
    assert approved(memory(third), "a") == record_id(old)


def test_a_chain_through_unapproved_versions_still_replaces(
    artifact: Make, decision: Make, memory: Make
) -> None:
    one = artifact()
    two = artifact("a", "2", [record_id(one)])
    three = artifact("a", "3", [record_id(two)])
    records = [one, two, three, decision(record_id(one)), decision(record_id(three))]
    assert approved(memory(records), "a") == record_id(three)
    assert approved(memory([*records, decision(record_id(two), "refused")]), "a") == record_id(
        three
    )


def test_two_unrelated_approvals_are_reported(artifact: Make, decision: Make, memory: Make) -> None:
    one, two = artifact(), artifact("a", "2")
    records = [one, two, decision(record_id(one)), decision(record_id(two))]
    with pytest.raises(AmbiguousApprovalError) as caught:
        approved(memory(records), "a")
    assert isinstance(caught.value, ValueError)
    assert record_id(one) in str(caught.value)
    assert record_id(two) in str(caught.value)
    merged = artifact("a", "3", [record_id(one), record_id(two)])
    settled = [*records, merged, decision(record_id(merged))]
    assert approved(memory(settled), "a") == record_id(merged)


def test_a_very_long_chain_is_followed_to_its_end(
    artifact: Make, decision: Make, memory: Make
) -> None:
    chain = [artifact()]
    for n in range(3000):
        chain.append(artifact("a", f"next {n}", [record_id(chain[-1])]))
    records = [*chain, *(decision(record_id(chain[n])) for n in (0, 1500, 3000))]
    assert approved(memory(records), "a") == record_id(chain[-1])
    everything = [*chain, *(decision(record_id(a)) for a in chain)]
    assert approved(memory(everything), "a") == record_id(chain[-1])


def test_a_version_added_while_the_records_are_read_is_no_error(
    artifact: Make, decision: Make, memory: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = artifact()
    new = artifact("a", "2", [record_id(old)])
    store = memory([old, new, decision(record_id(old)), decision(record_id(new))])
    # The listing passed the folder of the new version just before it was added.
    listed = [key for key in store.ids() if key != record_id(new)]
    monkeypatch.setattr(store, "ids", lambda: listed)
    assert approved(store, "a") == record_id(new)
    assert len(decisions(store, "a")) == 2


def test_decisions_are_listed_oldest_first(artifact: Make, decision: Make, memory: Make) -> None:
    a, b = artifact(), artifact("b")
    key = record_id(a)
    late = decision(key, "refused", 12)
    ties = sorted((decision(key, "passed", 9, r) for r in "xyz"), key=record_id)
    records = [a, b, late, *ties, decision(record_id(b))]
    assert decisions(memory(records), "a") == tuple(map(record_id, [*ties, late]))
    assert decisions(memory(records), "c") == ()
