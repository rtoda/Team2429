"""The crew rotation, assignments, and checking scouters against TBA."""
from collections import Counter

from conftest import ADMIN, EVENT, make_event
from scout_web import crew, scoring

NAMES = ["Ana", "Bo", "Cy", "Di"]


def _rot(names=NAMES, **kw):
    te, ms = make_event()
    prof = scoring.build_profiles(te, ms, {}, [], [], [])
    return crew.rotation(ms, {"names": names, "block": 4, "overlap_every": 10, **kw}, prof, [], 1012), prof


def test_every_match_has_red_blue_one_follower_and_one_break():
    rot, _ = _rot()
    assert len(rot) == 48                                           # 80% of 60 quals
    for x in rot:
        slots = Counter(a["slot"] for a in x["assign"].values())
        assert slots["red"] == slots["blue"] == slots["break"] == 1
        assert slots["target"] + slots["check"] == 1


def test_slots_rotate_by_block_so_everyone_works_both_colours_and_rests():
    rot, _ = _rot()
    ana = [rot[i]["assign"]["Ana"]["slot"] for i in range(0, 16, 4)]
    assert ana[0] == "red" and ana[1] == "blue" and ana[3] == "break"
    assert ana[2] in ("target", "check")
    for n in NAMES:                                                 # over the window everyone gets each kind of slot equally
        c = Counter(x["assign"][n]["slot"] for x in rot)
        assert c["red"] == c["blue"] == c["break"] == 12


def test_double_checks_every_tenth_match_and_targets_skip_us():
    rot, prof = _rot()
    for i, x in enumerate(rot):
        a = next(a for a in x["assign"].values() if a["slot"] in ("target", "check"))
        if (i + 1) % 10 == 0:
            assert a["slot"] == "check" and a["color"] in ("red", "blue")
        else:
            assert a["slot"] == "target" and a["team"] != 1012
            assert a["team"] in x[a["color"]]


def test_targets_spread_instead_of_following_one_star_all_day():
    rot, _ = _rot()
    picks = Counter(a["team"] for x in rot for a in x["assign"].values() if a["slot"] == "target")
    assert len(picks) >= 12 and max(picks.values()) <= 5


def test_small_crews():
    assert crew.slots_for(1) == ["red"] and crew.slots_for(2) == ["red", "blue"] and crew.slots_for(3) == ["red", "blue", "break"]
    assert crew.slots_for(5) == ["red", "blue", "target", "target", "break"]
    rot, _ = _rot(names=["Solo"])
    assert {x["assign"]["Solo"]["color"] for x in rot} == {"red", "blue"}       # alternates colour by block


def test_weight_rewards_accuracy_and_starts_neutral():
    assert crew.weight_of(0, 0) == 0.75
    assert crew.weight_of(20, 20) == 1.0
    assert crew.weight_of(10, 20) < 0.5
    assert crew.weight_of(2, 2) > crew.weight_of(1, 2)


def test_weighted_bradley_terry_trusts_the_accurate_scouter():
    orders = [[1, 2, 3]] * 4 + [[3, 2, 1]] * 4
    even = scoring.bradley_terry(orders)
    assert abs(even[1] - even[3]) < 1e-6
    tilted = scoring.bradley_terry(orders, weights=[1.0] * 4 + [0.25] * 4)
    assert tilted[1] > tilted[2] > tilted[3]


# ------------------------------------------------------------------------------------------------------------------------- the API
def _submit(c, m, color, who, climb_of, mode="alliance", ranks=None):
    body = {"event": EVENT, "match_key": m["key"], "scouter": who, "mode": mode,
            "entries": [{"team": t, "data": {"climb": climb_of(t), "role": 0}} for t in m[color]], "ranks": ranks or {}}
    assert c.post("/api/scout", json=body).status_code == 200


def test_accuracy_against_tba_and_its_effect(tba_client):
    c = tba_client
    ms = [m for m in c.get(f"/api/event/{EVENT}/matches").json()["matches"] if m["status"] == "Completed"]
    truth = lambda t: t % 4                                          # noqa: E731 - what the fake TBA says
    for m in ms[:6]:
        _submit(c, m, "red", "Good", truth)
        _submit(c, m, "red", "Sloppy", lambda t: (t + 1) % 4)        # always one level off
    d = c.get(f"/api/event/{EVENT}/crew").json()
    assert d["accuracy"]["Good"]["climb"] == [18, 18] and d["accuracy"]["Good"]["weight"] == 1.0
    assert d["accuracy"]["Sloppy"]["climb"][0] == 0 and d["accuracy"]["Sloppy"]["weight"] == 0.25
    assert d["misses"] and all(x["scouter"] == "Sloppy" for x in d["misses"])
    assert d["agreement"]["pairs"][0]["agree"] < 1.0
    # the team's scouted climb average leans toward the trusted scouter (the truth)
    t = ms[0]["red"][0]
    s = c.get(f"/api/event/{EVENT}/team/{t}").json()["profile"]["scout"]
    assert abs(s["climb"] - truth(t)) < abs(s["climb"] - (t + 1) % 4)


def test_failed_climb_counts_as_no_climb_and_untouched_auto_is_not_checked(tba_client):
    c = tba_client
    m = next(x for x in c.get(f"/api/event/{EVENT}/matches").json()["matches"] if x["status"] == "Completed")
    zero = next((t for t in m["red"] if t % 4 == 0), None)
    _submit(c, m, "red", "Ana", lambda t: 4 if t == zero else t % 4)
    a = c.get(f"/api/event/{EVENT}/crew").json()["accuracy"]["Ana"]
    assert a["climb"] == [3, 3] and a["auto"] == [0, 0]


def test_roster_needs_admin_and_drives_my_assignments(client):
    body = {"names": NAMES, "start": 1, "end": 60, "block": 4, "overlap_every": 10}
    assert client.put(f"/api/event/{EVENT}/roster", json=body).status_code == 403
    assert client.put(f"/api/event/{EVENT}/roster", json={**body, "names": ["Ana", "ana"]}, headers=ADMIN).status_code == 400
    assert client.put(f"/api/event/{EVENT}/roster", json=body, headers=ADMIN).status_code == 200
    my = client.get(f"/api/event/{EVENT}/my?name=bo").json()          # names match regardless of case
    assert my["on_roster"] and my["name"] == "Bo" and sum(a["slot"] != "break" for a in my["next"]) == 4
    first = my["next"][0]
    assert first["match"] == f"{EVENT}_qm49"                             # quals 1-48 are played in the fake event
    assert client.get(f"/api/event/{EVENT}/my?name=Zed").json() == {"on_roster": False, "next": []}
    crew_view = client.get(f"/api/event/{EVENT}/crew").json()
    assert crew_view["quals"] == 60 and crew_view["default_end"] == 48 and len(crew_view["rotation"]) == 60


def test_submitted_matches_drop_off_my_list_and_mode_is_stored(client):
    client.put(f"/api/event/{EVENT}/roster", json={"names": NAMES, "start": 1, "end": 48, "block": 4}, headers=ADMIN)
    nxt = client.get(f"/api/event/{EVENT}/my?name=Ana").json()["next"]     # all 48 played: starts from the first unsubmitted
    a = next(x for x in nxt if x["slot"] != "break")
    m = next(x for x in client.get(f"/api/event/{EVENT}/matches").json()["matches"] if x["key"] == a["match"])
    _submit(client, m, a["color"], "Ana", lambda t: 0, mode="robot" if a["slot"] == "target" else "alliance")
    after = client.get(f"/api/event/{EVENT}/my?name=Ana").json()["next"]
    assert a["match"] not in [x["match"] for x in after]
    assert all(x["number"] > m["number"] for x in after)             # past breaks do not come back on an all-played event
    rows = client.get(f"/api/event/{EVENT}/export.json").json()["scout"]
    assert {r["data"]["mode"] for r in rows} <= {"alliance", "robot"} and rows
