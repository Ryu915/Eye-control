import overlay
from picker import Chin
from targets import Target
from zoom import IDLE_SECONDS, OUTSIDE_SECONDS, REST_SECONDS, Area, Rest, View

SCREEN = (1512, 982)
SOURCE = Area(400, 300, 500, 320)
STILL = (0, 0)


def button(name, x, y, width=60, height=20, role="AXButton"):
    return Target(name, role, x, y, width, height)


ROWS = [button(i, 450, 320 + 24 * i, 200, 20) for i in range(10)]


def open_view(targets=ROWS):
    return View(SOURCE, targets, SOURCE.center, 0.0, SCREEN, Chin())


def hold(view, gaze, seconds, start=0.0, head=lambda t: STILL):
    for i in range(round(seconds * 30)):
        view.pick(gaze, head(i / 30), start + i / 30)
    return view.choice.element


def rest_for(rest, gaze, seconds, start=0.0):
    return [rest.update(gaze, start + i / 30) for i in range(round(seconds * 30))]


def test_opens_only_after_your_eyes_rest():
    rest = Rest(SCREEN)
    assert not any(rest_for(rest, (600, 400), REST_SECONDS - 0.1))
    assert any(rest_for(rest, (600, 400), 0.4, REST_SECONDS - 0.1))
    assert rest.area.center == (600, 400)
    moving = Rest(SCREEN)
    assert not any(moving.update((100 + 10 * i, 400), i / 30) for i in range(130))


def test_does_not_open_again_in_the_same_place_until_you_look_away():
    rest = Rest(SCREEN)
    rest.closed((600, 400), 0.0, clicked=False)
    assert not any(rest_for(rest, (620, 420), 10))
    rest_for(rest, (1200, 800), 0.5, 10)
    assert any(rest_for(rest, (620, 420), 2, 10.5))
    rest.closed((600, 400), 20.0, clicked=True)  # after a click, a short wait is enough
    assert not any(rest_for(rest, (600, 400), 2.9, 20)) and any(rest_for(rest, (600, 400), 2, 22.9))


def test_things_are_where_the_picture_shows_them_and_lead_back():
    view = open_view()
    shown = next(node for node in view.graph.nodes if node.element == 3)
    assert (shown.width, shown.height) == (500, 50)
    assert view.back(*shown.center) == ROWS[3].center and view.real(shown) is ROWS[3]
    assert 0 <= view.area.x and view.area.x + view.area.width <= SCREEN[0]


def test_a_gaze_error_that_misses_a_row_outside_hits_it_in_the_view():
    view = open_view()
    x, y = view.enlarge(*ROWS[4].center)
    assert hold(view, (x + 40, y + 22), 1) == 4  # 22 points off would be the next row outside


def test_a_push_moves_one_step_and_your_eyes_do_not_undo_it():
    view = open_view()
    at = view.enlarge(*ROWS[4].center)
    assert hold(view, at, 2) == 4
    assert hold(view, at, 3, 2, lambda t: (0, 8) if 0.5 < t < 0.8 else STILL) == 5


def test_a_squint_uses_the_choice_from_just_before_it():
    view = open_view()
    hold(view, view.enlarge(*ROWS[4].center), 1)
    view.choice = view.graph.find(6)  # the lids moving shifted the gaze
    view._choices.append((1.0, view.choice))
    assert view.recall(1.05).element == 4


def test_closes_when_you_look_past_it_or_do_nothing():
    view = open_view()
    inside, outside = view.area.center, (1500, 970)
    assert view.finished(inside, 1) is None and view.finished(outside, 2) is None
    assert view.finished(outside, 2 + OUTSIDE_SECONDS + 0.1) == "looked away"
    assert view.finished(inside, 5) is None and view.finished(inside, IDLE_SECONDS + 1) == "nothing happened"


def test_not_worth_opening_without_a_choice():
    page = button("page", 0, 0, 1500, 900, "AXGroup")
    assert not open_view([page]).worth_opening and not open_view([page, ROWS[0]]).worth_opening
    assert open_view().worth_opening


def test_mostly_hidden_things_are_left_out_but_long_rows_stay():
    cut, long = button("cut", 890, 400, 60, 20), button("long", 380, 500, 900, 30)
    names = {node.element for node in open_view([cut, long]).graph.nodes}
    assert names == {"long"}


def test_a_click_in_the_view_lands_on_the_real_thing():
    view, posted = open_view(), []
    hold(view, view.enlarge(*ROWS[2].center), 1)
    target = view.real(view.choice)
    finder = type("Finder", (), {"at": lambda self, x, y: ROWS[2]})()
    at = view.back(*view.enlarge(*ROWS[2].center))
    assert overlay.click(finder, target, at, lambda *args: posted.append(args))
    assert posted == [(*ROWS[2].center, False)]


def test_new_copies_of_the_same_buttons_take_over():
    """From real use: WhatsApp replaces its buttons all the time, and the click failed."""
    view = open_view()
    at = view.enlarge(*ROWS[4].center)
    hold(view, at, 1)
    copies = [button(("new", row.element), row.x, row.y, row.width, row.height) for row in ROWS]
    assert view.refresh(copies)
    assert view.choice.element == ("new", 4) and view.real(view.choice) is copies[4]
    assert view.recall(1.0).element == ("new", 4)
    assert hold(view, at, 1, 1) == ("new", 4)


def test_something_else_there_closes_the_view():
    view = open_view()
    hold(view, view.area.center, 0.5)
    chosen = view.choice
    assert view.refresh([]) and view.choice is chosen and view.real(chosen)  # once may be a hiccup
    assert view.refresh(ROWS) and view.refresh([button("other", 500, 500)])
    assert not view.refresh([button("other", 500, 500)])


def test_a_dot_that_wanders_a_little_still_counts_as_resting():
    rest = Rest(SCREEN)
    assert any(rest.update((600 + 65 * (-1) ** (i // 6), 400), i / 30) for i in range(45))


def test_a_click_avoids_a_smaller_thing_on_top_of_a_large_one():
    card, link = button("card", 400, 300, 200, 200), button("link", 410, 310, 40, 20)
    finder = type("Finder", (), {"at": lambda self, x, y: link if link.contains(x, y) else card})()
    posted = []
    assert overlay.click(finder, card, (420, 320), lambda *args: posted.append(args))
    assert posted == [(*card.center, False)]
    assert not overlay.click(finder, button("gone", 400, 300, 200, 200), (420, 320), lambda *args: posted.append(args))
    assert len(posted) == 1
