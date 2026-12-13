"""A draft KOMPAS answers «valid» for is refused when the body lost material beyond the reach of the drafted faces
(replay of lesson 05, 03.12.2026: the hub cylinder R100 with two lofted blades through it, drafted about XY at 10° —
KOMPAS left ONE blade of the body, 12 426 831 → 1 768 533 mm3, and the call answered ok). The numbers are the ones
measured live: the hub, and the legitimate drafts of the probe matrix."""
import math

from kompas_mcp.backends.com_part_pattern import draft_reach, lost_beyond_reach

T10 = math.tan(math.radians(10))
XY = ([0.0, 0.0, 0.0], [0.0, 0.0, 1.0])


def test_the_hub_of_lesson_05_lost_the_far_side_of_the_body():
    hub = [-100.0, -100.0, -20.0, 100.0, 100.0, 220.0]
    reach = draft_reach(hub, *XY, 10)
    assert abs(reach - 220 * T10) < 1e-9                          # 38.79 mm: the far end of the face is 220 away
    before = [-250.0, -250.0, -20.0, 249.236412, 250.0, 220.0]
    after = [-249.236412, 0.0, 90.678038, 249.236412, 250.0, 209.321962]
    lost = lost_beyond_reach(before, after, hub, reach)
    # the blade that went made −Y (250 mm) and the last 0.76 mm of −X; ±Z are the face's own ends: no claim there
    assert lost == ["−X by 0.763588 mm", "−Y by 250 mm"], lost


def test_a_side_the_drafted_faces_make_themselves_may_move():
    """An inward draft about a plane away from the faces moves the whole face: the body's side there is the
    face's own. A sharp neighbour slides the corner further than the reach (a 20° wedge: 1.72 of it) — from the
    face's own edge, so no claim either."""
    wedge_face = [0.0, 0.0, 0.0, 100.0, 0.0, 30.0]
    reach = draft_reach(wedge_face, [0.0, 0.0, -50.0], [0.0, 0.0, 1.0], 10)
    assert abs(reach - 80 * T10) < 1e-9
    before = [0.0, 0.0, 0.0, 100.0, 36.397, 30.0]
    after = [24.2, 8.8, 0.0, 100.0, 36.397, 30.0]
    assert lost_beyond_reach(before, after, wedge_face, reach) == []


def test_material_near_the_faces_is_the_drafts_to_take():
    """Within the reach of the faces the body may shrink (the draft's own doing); only beyond it is it a loss."""
    face = [0.0, 0.0, 0.0, 0.0, 60.0, 30.0]                       # the −X side of a box, drafted about XY at 10°
    reach = draft_reach(face, *XY, 10)                            # 5.29 mm
    before = [-4.0, 0.0, 0.0, 100.0, 60.0, 30.0]                  # a lip 4 mm beyond the face: inside the reach
    assert lost_beyond_reach(before, [0.0, 0.0, 0.0, 100.0, 60.0, 30.0], face, reach) == []
    before = [-6.0, 0.0, 0.0, 100.0, 60.0, 30.0]                  # 6 mm beyond: not the draft's
    assert lost_beyond_reach(before, [0.0, 0.0, 0.0, 100.0, 60.0, 30.0], face, reach) == ["−X by 6 mm"]
    assert lost_beyond_reach(before, before, face, reach) == []


def test_the_reach_is_measured_from_the_neutral_plane_whatever_side_the_faces_lie_on():
    assert abs(draft_reach([0, 0, -20, 10, 10, 0], *XY, 45) - 20) < 1e-9
    assert abs(draft_reach([0, 0, 5, 10, 10, 30], [0, 0, 30], [0, 0, -1], 45) - 25) < 1e-9
