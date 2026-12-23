"""A sparse week's quality pick (#2048) becomes its carrier, through the real admission.

`read_story` chooses a week's best picture once, over its whole pool, and marks the week
`funded_by="quality"` with that choice. `CarrierAdmission` must surface exactly that
picture as the week's carrier without asking the reader a fresh question — and must
never force a picture the standing gate has refused into the primary slot just because
`read_story`'s own hard filters did not see that refusal coming (#2048 review, point B).
A film that would be empty without the week is told by the week's other pictures instead.
"""

from immich_memories.analysis.selection.carriers import CarrierAdmission
from immich_memories.analysis.selection.lookalike import LookAlikeCheck
from immich_memories.analysis.selection.standing import StandingGate
from immich_memories.analysis.stories.shortlist import DepictedChoice
from immich_memories.analysis.stories.slots import PartitionedSlots


def _unit(asset, *, taken, favourite=False, moment="m1"):
    return (
        "F01",
        {
            "asset_id": asset,
            "moment": moment,
            "taken": taken,
            "favourite": favourite,
            "kind": "still",
            "seconds": 4.0,
        },
    )


def _run(unit_by_asset, score_of, quality_asset_id, choices=None, *, life=True, slots=1, beside=()):
    story = {
        "key": "S001",
        "title": "A quiet week",
        "weight": "glimpse",
        "gate": "background",
        "seen": {"favourites": 0},
        "purpose": "",
        "funded_by": "quality",
        "quality_asset_id": quality_asset_id,
    }
    choice = DepictedChoice(
        "m1:cg",
        "S001",
        next(iter(unit_by_asset.values()))[1]["taken"],
        "capture group",
        primary=next(iter(unit_by_asset)),
        alternatives=[a for a in unit_by_asset if a != next(iter(unit_by_asset))],
    )
    admission = CarrierAdmission(
        None,
        stories=[story, *(b[0] for b in beside)],
        choices_of={
            "S001": choices if choices is not None else [choice],
            **{b[0]["key"]: b[1] for b in beside},
        },
        unit_by_asset=unit_by_asset,
        anchor_label={"F01": "A quiet week"},
        parts=PartitionedSlots(unit_by_asset),
        gate=StandingGate(
            score_of,
            line_of=lambda a: f"line for {a}",
            life=lambda _a: life,
            unit_by_asset=unit_by_asset,
            pictures_of={"S001": len(unit_by_asset), **{b[0]["key"]: 1 for b in beside}},
        ),
        line_of=lambda a: f"line for {a}",
        life=lambda _a: life,
        excluded={},
        kind_marker=lambda _c: "",
        motion_line=None,
        contract="A quiet week",
        record=lambda *_a, **_kw: None,
        slots=slots,
        calls={"pick_calls": 0},
        mechanical_picks=True,
        lookalike=LookAlikeCheck(lambda _a, _b: False, slots=slots),
    )
    admission.run()
    return admission.carriers


def test_the_quality_pick_becomes_the_carrier_over_the_ordinary_favourite_first_order():
    unit_by_asset = {
        "obvious": _unit("obvious", taken="2024-06-01T10:00:00", favourite=True),
        "quality_pick": _unit("quality_pick", taken="2024-06-01T10:01:00"),
    }

    carriers = _run(unit_by_asset, score_of=lambda _a: 2, quality_asset_id="quality_pick")

    assert [c["asset_id"] for c in carriers] == ["quality_pick"]


def _refused_week():
    return {
        "obvious": _unit("obvious", taken="2024-06-01T10:00:00", favourite=True),
        "refused": _unit("refused", taken="2024-06-01T10:01:00"),
    }


def test_the_week_goes_short_when_the_quality_pick_fails_the_standing_gate():
    """The hard filters `read_story` ran (sharpness, standing, never a screenshot) are not
    the carrier gate: if the gate refuses the chosen asset for a reason of its own (an
    owner-cleared hold, a missing context), the week goes short beside the film's other
    stories rather than forcing a gate-failed picture into the primary slot."""
    week = {
        "obvious": _unit("obvious", taken="2024-06-01T10:00:00"),
        "refused": _unit("refused", taken="2024-06-01T10:01:00"),
    }
    choice = DepictedChoice(
        "m1:cg", "S001", "2024-06-01T10:00:00", "capture group", "obvious", ["refused"]
    )
    party = {
        "key": "S002",
        "title": "A party",
        "weight": "glimpse",
        "gate": "maybe",
        "seen": {"favourites": 1},
        "purpose": "",
    }
    party_choice = DepictedChoice(
        "m2:cg", "S002", "2024-06-09T10:00:00", "capture group", primary="party"
    )

    carriers = _run(
        week | {"party": _unit("party", taken="2024-06-09T10:00:00", favourite=True, moment="m2")},
        score_of=lambda a: 0 if a == "refused" else 2,
        quality_asset_id="refused",
        choices=[choice],
        life=False,
        slots=2,
        beside=[(party, [party_choice])],
    )

    assert [c["asset_id"] for c in carriers] == ["party"]


def test_an_otherwise_empty_film_takes_another_picture_of_the_week():
    carriers = _run(
        _refused_week(),
        score_of=lambda a: 0 if a == "refused" else 2,
        quality_asset_id="refused",
    )

    assert [c["asset_id"] for c in carriers] == ["obvious"]


def test_a_week_with_no_favourites_and_no_faces_still_makes_a_film():
    """32 pictures over two days, nobody in them and none starred: every one lacks the
    context a glimpse asks for, which used to cancel the film."""
    unit_by_asset, choices = {}, []
    for i in range(32):
        asset = f"a{i:02d}"
        taken = f"2026-12-{7 if i < 4 else 13:02d}T{9 + i // 4:02d}:{i % 4 * 15:02d}:00"
        unit_by_asset[asset] = _unit(asset, taken=taken, moment=f"m{i}")
        choices.append(DepictedChoice(f"m{i}:cg", "S001", taken, "capture group", primary=asset))

    carriers = _run(
        unit_by_asset,
        score_of=lambda _a: 2,
        quality_asset_id="a20",
        choices=choices,
        life=False,
        slots=8,
    )

    assert "a20" in [c["asset_id"] for c in carriers]
    assert len(carriers) == 8


def test_an_empty_film_stays_empty_when_no_picture_stands():
    unit_by_asset = {"a": _unit("a", taken="2026-12-13T10:00:00")}

    carriers = _run(unit_by_asset, score_of=lambda _a: 0, quality_asset_id="a", life=False)

    assert carriers == []


def test_a_quality_pick_outside_the_shortlist_is_still_the_carrier():
    """A grant of one shortlists a handful of moments; the week's quality pick may sit in
    none of them. It must still be weighed and admitted, or the week gets no picture."""
    unit_by_asset = {}
    choices = []
    for i in range(10):
        asset = f"a{i}"
        taken = f"2024-06-01T10:{i:02d}:00"
        unit_by_asset[asset] = _unit(asset, taken=taken, favourite=i < 5)
        choices.append(DepictedChoice(f"m{i}:cg", "S001", taken, "capture group", primary=asset))

    carriers = _run(
        unit_by_asset,
        score_of=lambda _a: 2,
        quality_asset_id="a9",
        choices=choices,
    )

    assert [c["asset_id"] for c in carriers] == ["a9"]
