from walkie_programmer.core import plans
from walkie_programmer.lab import make_plans

def rows(plan):
    return [(c.slot, c.name, c.rx_hz, c.rx_tone.label() if c.rx_tone else None,
             c.tx_tone.label() if c.tx_tone else None) for c in plan.channels]

def check_plain(plan):
    assert all(c.power == "low" and c.narrow is True and c.skip is False and c.tx_inhibit is False
               for c in plan.channels)

TONES_2_10 = ["D047N", "110.9", "D074N", "103.5", "D132N", "94.8", "D134N", "79.7", "D053N"]
TONES_11_16 = ["107.2", "D116N", "114.8", "D152N", "151.4", "D172N"]
TONES = TONES_2_10 + TONES_11_16

GROUP = (
    [(1, "Com-1", 446_006_250, None, None)]
    + [(n, f"Com-{n}", hz, None, t) for n, hz, t in zip(
        range(2, 11),
        [446_018_750, 446_031_250, 446_043_750, 446_056_250, 446_068_750, 446_081_250, 446_093_750,
         446_106_250, 446_118_750], TONES_2_10)]
    + [(n, f"Com-{n}", hz, None, t) for n, hz, t in zip(
        range(11, 17), [446_131_250, 446_143_750, 446_156_250, 446_168_750, 446_181_250, 446_193_750],
        TONES_11_16)]
    + [(17, "Vertel-1", 446_000_000, None, "82.5")]
)

VERTEL = (
    [(1, "Vertel-1", 446_000_000, "82.5", "82.5")]
    + [(n, f"Vertel-{n}", 446_018_750 + (n - 2) * 12_500, t, t) for n, t in zip(range(2, 17), TONES)]
)

PMR = [(n, f"PMR {n}", 446_006_250 + (n - 1) * 12_500, None, None) for n in range(1, 17)]

def test_group_plan_content():
    g = make_plans.build()["group-default"]
    assert g.id == "group-default" and g.featured is True
    assert rows(g) == GROUP
    check_plain(g)

def test_vertel_plan_content():
    v = make_plans.build()["vertel-team-talky"]
    assert rows(v) == VERTEL
    check_plain(v)
    assert all(c.note == "" for c in v.channels)

def test_pmr_plan_content():
    p = make_plans.build()["pmr446"]
    assert rows(p) == PMR
    check_plain(p)

def test_shipped_plans_match_the_tables():
    shipped = {p.id: p for p in plans.builtin_plans()}
    assert rows(shipped["group-default"]) == GROUP and rows(shipped["vertel-team-talky"]) == VERTEL
    assert rows(shipped["pmr446"]) == PMR

def test_committed_files_match_generator():
    built = {p.id: plans.dumps(p) for p in make_plans.build().values()}
    shipped = {p.id: plans.dumps(p) for p in plans.builtin_plans()}   # dumps leaves `builtin` out
    assert shipped == built


def test_shipped_revisions():
    assert {p.id: p.revision for p in plans.builtin_plans()} == {"group-default": 2, "pmr446": 1, "vertel-team-talky": 1}
