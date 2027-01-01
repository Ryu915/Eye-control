from graph import Graph, chances
from picker import Picker
from targets import Target


def node(name, x, y, width=60, height=30, role="AXButton"):
    return Target(name, role, x, y, width, height)


def look(x, y, now=1.0):
    return [(now - i / 30, (x, y)) for i in range(18)]


def play(targets, path, pushes=()):
    """path: (seconds, gaze, head). Returns the choice at the end of each part."""
    picker, now, found = Picker(1512, 982), 0.0, []
    for seconds, gaze, head in path:
        for _ in range(round(seconds * 30)):
            now += 1 / 30
            picker.look(*gaze, now, head)
            picker.pick(targets, gaze, head, now)
        found.append(picker.choice and picker.choice.element)
    return picker, now, found


A, B, C = node("a", 300, 300), node("b", 380, 300), node("c", 460, 300)


def test_connections_link_neighbors_both_ways():
    graph = Graph()
    graph.update([A, B, C, node("below", 380, 350)])
    assert graph.connection(A, (1, 0)) is B and graph.connection(B, (-1, 0)) is A
    assert graph.connection(B, (0, 1)).element == "below" and graph.connection(C, (1, 0)) is None


def test_buttons_beat_text_unless_you_look_right_at_the_text():
    graph = Graph()
    text = node("text", 300, 340, role="AXStaticText")
    graph.update([A, text])
    assert graph.scores(look(330, 335), 1.0)[0][1] is A  # right between them
    assert graph.scores(look(330, 356), 1.0)[0][1] is text


def test_a_button_and_its_text_in_the_same_place_are_one_node():
    graph = Graph()
    text = node("text", 301, 300, role="AXStaticText")
    for targets in ([text, A], [A, text]):
        graph.update(targets)
        assert graph.nodes == [A]


def test_chances_add_up_and_favor_the_closest():
    graph = Graph()
    graph.update([A, B, C])
    likely = chances(graph.scores(look(330, 315), 1.0))
    assert likely[0][0] is A and likely[0][1] > 0.5 and abs(sum(c for _, c in likely) - 1) < 1e-9


def test_the_chin_has_the_last_word_until_you_look_elsewhere():
    still = (0, 0)
    _, _, found = play([A, B, C, node("far", 300, 520)], [
        (1, (410, 315), still), (0.3, (410, 315), (5, 0)), (0.4, (410, 315), still), (2, (410, 315), still), (2, (330, 535), still),
    ])
    assert found == ["b", "b", "c", "c", "far"]


def test_a_squint_uses_the_choice_from_just_before_it():
    picker, now, found = play([A, B, C], [(1, (330, 315), (0, 0))])
    assert found == ["a"]
    picker._choices.append((now, B))  # the lids moving just now shifted the gaze
    picker.choice = B
    assert picker.recall(now + 0.05) is A


def test_a_button_beats_the_huge_box_around_it():
    graph = Graph()
    graph.update([node("box", 100, 100, 700, 600, "AXGroup"), A])
    assert graph.scores(look(375, 340), 1.0)[0][1] is A  # a bit beside the button
    assert graph.scores(look(650, 600), 1.0)[0][1].element == "box"


def test_the_picture_shows_every_connection_once_and_where_a_push_goes():
    graph = Graph()
    graph.update([A, B, C])
    dots, lines, bright = graph.picture([A, B, C], B)
    assert len(dots) == 3 and len(lines) == 2
    assert set(bright) == {(B.center, A.center), (B.center, C.center)}
