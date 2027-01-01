import pytest

import overlay
from graph import neighbor
from picker import AWAY_SECONDS, MAX_HEIGHT, Area, Chin, Picker, wrap
from targets import Target, spots

SCREEN = (1512, 982)


def box(name, x, y, width=24, height=24):
    return Target(name, "AXButton", x, y, width, height)


GRID = [box((column, row), 100 + 30 * column, 100 + 30 * row) for column in range(12) for row in range(6)]


class Person:
    """Feeds gaze and head positions to a Picker at 30 frames per second."""

    def __init__(self, targets):
        self.targets, self.picker, self.now = targets, Picker(*SCREEN), 0.0
        self.ready_at = 0

    def hold(self, gaze, head=(0, 0), seconds=0.5):
        for _ in range(round(seconds * 30)):
            self.now += 1 / 30
            scan = self.picker.scan
            self.picker.look(*gaze, self.now, head)
            if self.picker.scan != scan:
                self.ready_at = self.now + 0.15  # lookups take a moment
            found = [t for t in self.targets if self.picker.scan.distance(*t.center) < 50]
            self.picker.pick(found if self.now >= self.ready_at else None, gaze, head, self.now)
            if self.picker.scan != scan:
                self.ready_at = max(self.ready_at, self.now + 0.15)
        return self.picker.choice and self.picker.choice.element


CENTER = (100 + 30 * 5 + 12, 100 + 30 * 3 + 12)  # the middle of button (5, 3)


def test_choice_starts_nearest_your_gaze():
    assert Person(GRID).hold(CENTER) == (5, 3)


def test_choice_follows_your_eyes_inside_the_area_but_not_a_quick_look():
    person = Person(GRID)
    first = person.hold(CENTER, seconds=1)
    beside = CENTER[0] + 60, CENTER[1]
    assert person.hold(beside, seconds=0.2) == first and person.hold(CENTER, seconds=1) == first
    assert person.hold(beside, seconds=1) == (7, 3)


@pytest.mark.parametrize("push, expected", [
    ((4, 0), (6, 3)), ((-4, 0), (4, 3)), ((0, -4), (5, 2)), ((0, 4), (5, 4)),
])
def test_a_chin_push_moves_one_step(push, expected):
    person = Person(GRID)
    person.hold(CENTER, seconds=1)
    person.hold(CENTER, push, 0.3)
    assert person.hold(CENTER, (0, 0), 1) == expected


def test_a_push_steps_as_the_head_comes_back_but_staying_turned_does_not():
    person = Person(GRID)
    person.hold(CENTER, seconds=1)
    assert person.hold(CENTER, (4, 0), 0.3) == (5, 3)
    assert person.hold(CENTER, (0, 0), 0.5) == (6, 3)
    person.hold(CENTER, (0, 0), 1)
    assert person.hold(CENTER, (4, 0), 2.0) == (6, 3)
    assert person.hold(CENTER, (0, 0), 1) == (6, 3)


def test_steering_past_the_edge_takes_the_area_along():
    person = Person(GRID)
    person.hold(CENTER, seconds=1)
    for _ in range(6):
        person.hold(CENTER, (4, 0), 0.4)
        person.hold(CENTER, (0, 0), 0.4)
    assert person.picker.choice.element == (11, 3)
    assert person.picker.area.holds(person.picker.choice)


def test_natural_head_wobble_does_nothing():
    person = Person(GRID)
    first = person.hold(CENTER, seconds=1)
    for head in ((0.5, -0.4), (-0.6, 0.5), (2.2, 0.3), (0, -2)):
        assert person.hold(CENTER, head, 0.4) == first


def test_slow_slouching_does_nothing():
    person = Person(GRID)
    first = person.hold(CENTER, seconds=1)
    for i in range(100):
        assert person.hold(CENTER, (0, 0.05 * i), 0.3) == first


def test_a_new_posture_stops_stepping():
    chin = Chin()
    steps = [chin.update(0 if i < 30 else 5, 0, i / 30) for i in range(300)]
    assert not any(steps[150:])


def test_area_waits_before_following_your_eyes():
    person = Person([*GRID, box("far", 1000, 700)])
    first = person.hold(CENTER, seconds=1)
    assert person.hold((1012, 712), seconds=AWAY_SECONDS - 0.2) == first
    assert person.hold((1012, 712), seconds=0.6) == "far"


def test_a_quick_glance_away_changes_nothing():
    person = Person([*GRID, box("far", 1000, 700)])
    first = person.hold(CENTER, seconds=1)
    for _ in range(5):
        person.hold((1012, 712), seconds=0.7)
        assert person.hold(CENTER, seconds=0.3) == first


def test_area_holds_still_when_the_chin_disturbs_the_gaze():
    person = Person(GRID)
    person.hold(CENTER, seconds=1)
    area = person.picker.area
    person.hold((CENTER[0], CENTER[1] + 220), (0, 4), 1.5)
    assert person.picker.choice.element[0] == 5
    assert abs(person.picker.area.y - area.y) <= 180


def test_turning_your_head_to_look_elsewhere_moves_the_area():
    person = Person([*GRID, box("far", 1000, 700)])
    person.hold(CENTER, seconds=1)
    assert person.hold((1012, 712), (6, 3), 2.5) == "far"
    assert person.hold((1012, 712), (6, 3), 1) == "far"


def test_neighbor_prefers_the_same_row():
    current = box("a", 100, 100)
    same_row, closer_other_row = box("b", 180, 100), box("c", 140, 130)
    assert neighbor([current, same_row, closer_other_row], current, (1, 0)) is same_row


def covers(area, target):
    return (area.x <= target.x and target.x + target.width <= area.x + area.width
            and area.y <= target.y and target.y + target.height <= area.y + area.height)


def test_area_wraps_whole_finder_icons():
    icons = [box((c, r), 300 + 112 * c, 200 + 110 * r, 64, 80) for c in range(8) for r in range(5)]
    area = wrap(icons, 560, 420, SCREEN)
    inside = [t for t in icons if area.holds(t)]
    assert len(inside) >= 9
    assert all(covers(area, t) for t in inside)


def test_area_wraps_whole_list_rows():
    rows = [box(r, 400, 200 + 24 * r, 800, 24) for r in range(25)]
    area = wrap(rows, 450, 420, SCREEN)
    inside = [t for t in rows if area.holds(t)]
    assert len(inside) >= 9
    assert all(covers(area, t) for t in inside)
    assert area.height <= MAX_HEIGHT + 20


def test_area_ignores_a_page_of_text_when_buttons_are_near():
    page, button = box("page", 0, 0, 900, 800), box("button", 300, 300)
    area = wrap([page, button], 320, 330, SCREEN)
    assert covers(area, button) and area.width < 300
    assert area.holds(page)


def test_area_on_empty_space_and_at_the_corner():
    assert wrap([], 700, 400, SCREEN).center == (700, 400)
    area = wrap([box("corner", 1488, 958)], 1510, 980, SCREEN)
    assert area.x + area.width <= SCREEN[0] and area.y + area.height <= SCREEN[1]


def test_a_twitch_does_nothing():
    person = Person(GRID)
    first = person.hold(CENTER, seconds=1)
    person.hold(CENTER, (5, 0), 0.07)
    assert person.hold(CENTER, seconds=0.5) == first


@pytest.mark.parametrize("size", [16, 20, 24])
def test_spots_hit_small_things(size):
    points = spots(Area(100, 100, 300, 200))
    for x in range(120, 340, 7):
        assert any(x <= px <= x + size and 200 <= py <= 200 + size for px, py in points)


class Finder:
    def __init__(self, under):
        self.at = lambda x, y: under


def test_click_only_if_the_target_is_still_there():
    posted = []
    post = lambda x, y, double: posted.append((x, y, double))
    save, other = box("save", 100, 100), box("other", 100, 100)
    assert overlay.click(Finder(save), save, (90, 90), post)
    assert posted == [(112, 112, False)]
    assert not overlay.click(Finder(other), save, (90, 90), post)
    assert not overlay.click(Finder(None), save, (90, 90), post)
    assert len(posted) == 1


def test_large_areas_are_clicked_where_you_look():
    assert overlay.click_point(box("text", 100, 100, 600, 400), (300, 250)) == (300, 250)
    assert overlay.click_point(box("text", 100, 100, 600, 400), (0, 900)) == (110, 490)


def test_a_file_name_counts_as_its_whole_row(monkeypatch):
    import targets
    from targets import TargetFinder
    row, cell, name = Target("row", "AXRow", 0, 0, 700, 20), Target("cell", "AXCell", 0, 0, 300, 20, opens=True), Target("name", "AXTextField", 20, 0, 60, 18)
    tree = {"name": (name, "cell"), "cell": (cell, "row"), "row": (row, None),
            "field": (Target("field", "AXTextField", 0, 0, 60, 18), "form"), "form": (None, None),
            "button": (Target("button", "AXButton", 0, 0, 20, 20), "cell")}
    finder = TargetFinder(*SCREEN)
    monkeypatch.setattr(finder, "_inspect", lambda element: tree[element])
    for under, expected in (("name", "row"), ("cell", "row"), ("field", "field"), ("button", "button")):
        monkeypatch.setattr(targets.AX, "AXUIElementCopyElementAtPosition", lambda *_, under=under: (0, under))
        assert finder.at(5, 5).element == expected
        assert finder.at(5, 5).opens == (expected == "row")


def test_files_and_folders_get_a_double_click():
    posted = []
    folder = Target("folder", "AXImage", 100, 100, 64, 64, opens=True)
    overlay.click(Finder(folder), folder, None, lambda *args: posted.append(args))
    assert posted == [(132, 132, True)]


def test_a_window_behind_does_not_hide_files_in_front(monkeypatch):
    """The bug from the user's screenshot: wide rows reaching under a window."""
    from targets import TargetFinder
    finder = TargetFinder(*SCREEN)
    rows = [box(("row", i), 160, 280 + 20 * i, 739, 20) for i in range(12)]
    icons = [box(("icon", c, r), 430 + 112 * c, 290 + 112 * r, 64, 80) for c in range(3) for r in range(2)]
    front = Area(230, 0, 700, 900)

    def at(x, y, now):
        layer = icons if front.distance(x, y) == 0 else rows
        return next((t for t in layer if t.contains(x, y)), None)

    monkeypatch.setattr(finder, "_at", at)
    found = finder.find(Area.around(560, 390, 860, 460, SCREEN))
    assert {t.element for t in found if t.element[0] == "icon"} == {t.element for t in icons}
    behind = [t for t in found if t.element[0] == "row"]
    assert behind and all(t.x + t.width <= 250 for t in behind)  # only the part you can see
    area = wrap(found, 560, 390, SCREEN)
    assert all(covers(area, t) for t in icons)


def test_opening_a_folder_wraps_the_new_contents():
    person = Person(GRID)
    person.hold(CENTER, seconds=1)
    person.targets = [box(("new", c, r), 150 + 112 * c, 100 + 110 * r, 64, 80) for c in range(4) for r in range(3)]
    assert person.hold(CENTER, seconds=2)[0] == "new"
    inside = [t for t in person.targets if person.picker.area.holds(t)]
    assert len(inside) >= 4 and all(covers(person.picker.area, t) for t in inside)


def test_leaves_quickly_when_nothing_is_there():
    person = Person([box("far", 1000, 700)])
    assert person.hold((300, 300), seconds=0.5) is None
    assert person.hold((1012, 712), seconds=0.8) == "far"


def test_a_row_opens_if_any_part_of_it_does(monkeypatch):
    from targets import TargetFinder
    finder = TargetFinder(*SCREEN)
    parts = lambda x, y, now: Target("row", "AXRow", 0, 0, 700, 20, opens=x < 300) if y < 20 else None
    monkeypatch.setattr(finder, "_at", parts)
    assert [t.opens for t in finder.find(Area(0, 0, 640, 100))] == [True]


def test_looking_elsewhere_wins_over_a_held_push():
    person = Person(GRID + [box("far", 1200, 800)])
    person.hold(CENTER, seconds=1)
    person.hold(CENTER, (4, 0), 0.3)
    assert person.hold((1212, 812), (4, 0), 1.5) == "far"


def test_eyes_and_head_together_move_the_area_at_once():
    person = Person([*GRID, box("far", 1000, 700)])
    person.hold(CENTER, seconds=1)
    assert person.hold((1012, 712), (8, 5), 0.6) == "far"  # well under AWAY_SECONDS


def test_a_push_while_the_eyes_stay_is_not_a_head_turn():
    person = Person(GRID)
    person.hold(CENTER, seconds=1)
    area = person.picker.area
    person.hold((CENTER[0] + 100, CENTER[1]), (8, 0), 0.4)  # the push disturbs the gaze a little
    person.hold(CENTER, (0, 0), 0.3)
    assert person.picker.choice.element == (6, 3) and person.picker.area == area


def test_your_head_rests_wherever_you_are_looking():
    person = Person([*GRID, box("far", 1000, 700), box("next", 1040, 700), box("before", 960, 700)])
    person.hold(CENTER, seconds=1)
    assert person.hold((1012, 712), (9, 0), 3) == "far"  # staying turned is not a push
    person.hold((1012, 712), (14, 0), 0.3)
    assert person.hold((1012, 712), (9, 0), 1) == "next"
    person.hold((1012, 712), (4, 0), 0.3)
    assert person.hold((1012, 712), (9, 0), 1) == "far"


def test_a_push_with_nowhere_to_go_does_nothing():
    person = Person([box("only", 300, 300), box("left", 260, 300)])
    person.hold((312, 312), seconds=1)
    for right, expected in ((6, "only"), (-6, "left")):
        person.hold((312, 312), (right, 0), 0.3)
        assert person.hold((312, 312), (0, 0), 1) == expected


def test_a_push_can_leave_something_huge():
    """From a recording: the box sat on a whole code editor, and pushes did nothing."""
    editor = box("editor", 560, 280, 690, 590)
    person = Person([editor, *(box(("file", i), 263, 283 + 22 * i, 265, 22) for i in range(20))])
    assert person.hold((760, 500), seconds=1) == "editor"
    person.hold((760, 500), (-6, 0), 0.3)
    assert person.hold((760, 500), (0, 0), 0.5)[0] == "file"


def test_a_replaced_button_still_gets_the_click_only_if_its_text_matches():
    class Finder:
        def __init__(self, under, text):
            self.under, self.text = under, text
        def at(self, x, y):
            return self.under
        def label(self, element):
            return self.text

    chosen, copy = box("old", 380, 410, 530, 74), box("new", 530, 410, 380, 74)
    post = lambda *args: None
    assert overlay.click(Finder(copy, ("Row 1",)), chosen, None, post, ("Row 1",))
    assert not overlay.click(Finder(copy, ("Row 2",)), chosen, None, post, ("Row 1",))
    assert not overlay.click(Finder(copy, None), chosen, None, post, None)
    moved = box("new", 380, 484, 530, 74)
    assert not overlay.click(Finder(moved, ("Row 1",)), chosen, None, post, ("Row 1",))


def test_the_area_moves_before_the_lookup_is_done():
    picker, now = Picker(*SCREEN), 0.0
    for gaze, head in (((200, 200), (0, 0)), ((1100, 700), (9, 5))):
        for _ in range(20):
            now += 1 / 30
            picker.look(*gaze, now, head)
            picker.pick(None, gaze, head, now)
        assert picker.area.distance(*gaze) == 0


def test_small_things_from_the_full_lookup_can_still_be_chosen():
    big, small = box("big", 330, 300, 60, 30), box("small", 295, 295, 16, 16)
    picker = Picker(*SCREEN)
    picker.look(300, 300, 0)
    assert picker.pick([big], (300, 300), (0, 0), 0.1, complete=False) is big
    assert picker.pick([big, small], (300, 300), (0, 0), 0.3) is small


def test_a_lookup_stops_when_no_longer_wanted(monkeypatch):
    finder, looked = overlay.TargetFinder(*SCREEN), []
    monkeypatch.setattr(finder, "_at", lambda x, y, now: looked.append(1))
    assert finder.find(Area(0, 0, 640, 460), wanted=lambda: len(looked) < 5) is None
    assert len(looked) == 5


def test_a_hard_push_that_drags_the_dot_along_still_steps():
    """From a recording: a 15 degree push moved the dot 240 points, and was
    taken for looking elsewhere, so pushing harder never helped."""
    person = Person(GRID)
    first = person.hold(CENTER, seconds=1)
    for i in range(1, 9):
        person.hold((CENTER[0] + 30 * i, CENTER[1]), (1.9 * i, 0), 1 / 30)
    person.hold((CENTER[0] + 240, CENTER[1]), (15, 0), 0.2)
    after = person.hold(CENTER, (0, 0), 0.6)
    assert after[1] == first[1] and after[0] > first[0]
    assert person.hold(CENTER, (0, 0), 2) == after  # and your eyes don't undo it


def test_a_push_during_a_lookup_is_not_lost():
    picker = Picker(*SCREEN)
    now, start = 0, None
    for i in range(90):
        now = i / 30
        head = (6, 0) if 0.9 < now < 1.3 else (0, 0)
        picker.look(*CENTER, now, head)
        slow = 0.8 < now < 1.6
        picker.pick(None if slow else GRID, CENTER, head, now)
        if now < 0.8:
            start = picker.choice.element
    assert picker.choice.element[0] > start[0]


def count_steps(path):
    """path: (seconds, (right, down)) corners, with the head moving evenly between them."""
    chin, now, here, steps = Chin(), 0.0, path[0][1], []
    for seconds, there in path:
        frames = max(round(seconds * 30), 1)
        for i in range(1, frames + 1):
            now += 1 / 30
            step = chin.update(*(a + (b - a) * i / frames for a, b in zip(here, there)), now)
            if step:
                steps.append(step)
        here = there
    return steps


REST = 2, (0, 0)


def test_each_quick_push_counts_even_without_coming_all_the_way_back():
    """From a recording: five quick pushes up, with the head staying raised in between."""
    pulses = [(0.25, (0, -22)), (0.25, (0, -11))] * 5
    assert count_steps([REST, *pulses, (0.6, (0, 0)), REST]) == [(0, -1)] * 5


def test_a_push_down_and_then_one_up_are_two_pushes():
    path = [REST, (0.3, (0, 15)), (0.6, (0, -20)), (0.4, (0, 0)), REST]
    assert count_steps(path) == [(0, 1), (0, -1)]


def test_coming_back_after_looking_aside_is_not_a_push():
    chin, now, steps = Chin(), 0.0, []
    for i in range(150):
        now = i / 30
        right = min(max((now - 2) * 40, 0), 20) if now < 3 else max(20 - (now - 3) * 40, 0)
        steps.append(chin.update(right, 0, now))
    assert not any(steps)
