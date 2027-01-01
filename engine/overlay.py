"""Draws your gaze and the highlighted target on top of every app, and clicks.

main.py runs this as a separate program and sends it one line per frame:
{"gaze": [x, y] or null, "head": [right, down] in degrees or null, "tilt": degrees or null,
 "mouth": how far open, from 0 to 1,
 "squint": true/false, "click": true/false, "seen": time, "trace": details to record}
"""
import json
import math
import os
import signal
import sys
import threading
import time

import objc
import Quartz
from AppKit import (
    NSApplication, NSApplicationActivationPolicyAccessory, NSBackingStoreBuffered, NSColor, NSScreen, NSScreenSaverWindowLevel, NSView, NSWindow,
    NSWindowCollectionBehaviorCanJoinAllSpaces, NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowCollectionBehaviorStationary, NSWindowStyleMaskBorderless, NSWorkspace,
)
from Foundation import NSMakeRect, NSTimer

from gestures import play
from picker import Picker
from recorder import WATCHED, NoRecorder, Recorder, describe
from scroll import ScrollGesture, Scroller
from targets import QUICK_SPACING, TargetFinder, front_window, windows_on_screen
from tilt import Tilt, navigate
from watch import watch
from zoom import Rest, View, take_picture

LOOKUP_SECONDS = 0.6  # how often to look for changes inside the area
AREA_GLIDE = 0.35  # seconds each part takes to reach a new place
BOX_GLIDE = 0.2
DOT_GLIDE = 0.08
WINDOW_SECONDS = 0.1  # how often to check which window you're working in
TEAL, YELLOW, PURPLE = (0.37, 0.92, 0.83), (0.98, 0.75, 0.14), (0.69, 0.48, 1)


def color(red, green, blue, alpha):
    return Quartz.CGColorCreateGenericRGB(red, green, blue, alpha)


class Shape:
    """A rounded box that macOS animates by itself, so it stays smooth."""

    def __init__(self, parent, radius, border, glide, timing=Quartz.kCAMediaTimingFunctionEaseOut):
        self._screen_height = parent.bounds().size.height
        self._glide = glide
        self._timing = Quartz.CAMediaTimingFunction.functionWithName_(timing)
        self._rect = None
        self.layer = Quartz.CALayer.layer()
        self.layer.setCornerRadius_(radius)
        self.layer.setBorderWidth_(border)
        self.layer.setHidden_(True)
        # A soft shadow, so it shows on light backgrounds too.
        self.layer.setShadowOpacity_(0.6)
        self.layer.setShadowRadius_(3)
        self.layer.setShadowOffset_((0, 0))
        parent.addSublayer_(self.layer)

    def paint(self, border, fill):
        self.layer.setBorderColor_(color(*border))
        self.layer.setBackgroundColor_(color(*fill))

    def move(self, rect):
        """rect is (x, y, width, height), or None to hide."""
        if rect == self._rect:
            return
        Quartz.CATransaction.begin()
        if rect is None or self._rect is None:
            Quartz.CATransaction.setDisableActions_(True)  # appear in place
        else:
            Quartz.CATransaction.setAnimationDuration_(self._glide)
            Quartz.CATransaction.setAnimationTimingFunction_(self._timing)
        if rect is not None:
            # Accessibility measures from the top of the screen, layers from the bottom.
            x, y, width, height = rect
            self.layer.setFrame_(NSMakeRect(x, self._screen_height - y - height, width, height))
        self.layer.setHidden_(rect is None)
        Quartz.CATransaction.commit()
        self._rect = rect


class Sketch:
    """Dots or lines, all in one layer."""

    def __init__(self, parent, tint, alpha, width):
        self._height = parent.bounds().size.height
        self._shapes = None
        self.layer = Quartz.CAShapeLayer.layer()
        self.layer.setStrokeColor_(color(*tint, alpha))
        self.layer.setFillColor_(color(*tint, alpha))
        self.layer.setLineWidth_(width)
        self.layer.setShadowOpacity_(0.5)  # to show on light backgrounds too
        self.layer.setShadowRadius_(1.5)
        self.layer.setShadowOffset_((0, 0))
        parent.addSublayer_(self.layer)

    def draw(self, dots=(), lines=()):
        if (dots, lines) == self._shapes:
            return
        self._shapes = dots, lines
        path = Quartz.CGPathCreateMutable()
        for x, y in dots:
            Quartz.CGPathAddEllipseInRect(path, None, ((x - 3, self._height - y - 3), (6, 6)))
        for start, end in lines:
            Quartz.CGPathMoveToPoint(path, None, start[0], self._height - start[1])
            Quartz.CGPathAddLineToPoint(path, None, end[0], self._height - end[1])
        self.layer.setPath_(path)


class Enlarged:
    """The picture in the enlarged view. It grows out of the place it shows."""

    def __init__(self, parent):
        self._height = parent.bounds().size.height
        self._view = self._picture = None
        self._dim = Quartz.CALayer.layer()  # darkens the rest of the screen, so the view stands out
        self._dim.setFrame_(parent.bounds())
        self._dim.setBackgroundColor_(color(0, 0, 0, 0.45))
        self._dim.setHidden_(True)
        parent.addSublayer_(self._dim)
        self.layer = Quartz.CALayer.layer()
        self.layer.setCornerRadius_(14)
        self.layer.setMasksToBounds_(True)
        self.layer.setBackgroundColor_(color(0.1, 0.1, 0.12, 1))
        self.layer.setHidden_(True)
        parent.addSublayer_(self.layer)

    def show(self, view):
        if view is self._view:
            if view and view.picture is not self._picture:
                self._picture = view.picture
                Quartz.CATransaction.begin()
                Quartz.CATransaction.setDisableActions_(True)
                self.layer.setContents_(self._picture)
                Quartz.CATransaction.commit()
            return
        self._view, self._picture = view, view and view.picture
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)
        self._dim.setHidden_(view is None)
        self.layer.setHidden_(view is None)
        self.layer.setContents_(view and view.picture)
        if view:
            self._place(view.source)
        Quartz.CATransaction.commit()
        if view:
            Quartz.CATransaction.flush()  # so it starts there
            Quartz.CATransaction.begin()
            Quartz.CATransaction.setAnimationDuration_(BOX_GLIDE)
            self._place(view.area)
            Quartz.CATransaction.commit()

    def _place(self, area):
        self.layer.setFrame_(NSMakeRect(area.x, self._height - area.y - area.height, area.width, area.height))


class Drawing:
    def __init__(self, view):
        view.setWantsLayer_(True)
        root = view.layer()
        self._size = root.bounds().size
        self._app = Shape(root, 14, 3, AREA_GLIDE)
        self._enlarged = Enlarged(root)
        self._area = Shape(root, 14, 1.5, AREA_GLIDE)
        self._lines = Sketch(root, (1, 1, 1), 0.3, 1)
        self._links = Sketch(root, TEAL, 0.8, 2)
        self._nodes = Sketch(root, (1, 1, 1), 0.8, 0)
        self._box = Shape(root, 8, 3, BOX_GLIDE)
        self._dot = Shape(root, 5, 0, DOT_GLIDE, Quartz.kCAMediaTimingFunctionLinear)
        self._bar = Shape(root, 5, 0, BOX_GLIDE)
        self._app.paint((*PURPLE, 0.9), (*PURPLE, 0))
        self._area.paint((1, 1, 1, 0.6), (1, 1, 1, 0.04))
        self._dot.paint((*YELLOW, 0), (*YELLOW, 0.75))
        self._locked = self._scrolling = None

    def show(self, gaze, area, target, locked, app, zone, scrolling, graph=None, view=None):
        """zone and scrolling: 1 is down, -1 is up, 0 is neither."""
        self._enlarged.show(view)
        dots, lines, links = graph or ((), (), ())
        self._lines.draw(lines=lines)
        self._links.draw(lines=links)
        self._nodes.draw(dots=dots)
        if scrolling != self._scrolling:
            self._bar.paint((*YELLOW, 0), (*YELLOW, 1) if scrolling else (*PURPLE, 0.7))
            self._scrolling = scrolling
        self._app.move(app)
        # A short bar at the edge shows that opening your mouth would scroll that way.
        edge, width = scrolling or zone, 320 if scrolling else 160
        y = self._size.height - 14 if edge > 0 else 4
        self._bar.move(((self._size.width - width) / 2, y, width, 10) if edge else None)
        if locked != self._locked:
            tint = YELLOW if locked else TEAL
            self._box.paint((*tint, 1), (*tint, 0.18))
            self._locked = locked
        self._area.move(area and (area.x, area.y, area.width, area.height))
        self._box.move(target and (target.x - 4, target.y - 4, target.width + 8, target.height + 8))
        self._dot.move(gaze and (gaze[0] - 5, gaze[1] - 5, 10, 10))


def make_window(screen_frame):
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        screen_frame, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False
    )
    window.setOpaque_(False)
    window.setBackgroundColor_(NSColor.clearColor())
    window.setHasShadow_(False)
    window.setIgnoresMouseEvents_(True)  # clicks pass straight through
    window.setAccessibilityElement_(False)
    window.setLevel_(NSScreenSaverWindowLevel)
    window.setCollectionBehavior_(
        NSWindowCollectionBehaviorCanJoinAllSpaces
        | NSWindowCollectionBehaviorStationary
        | NSWindowCollectionBehaviorFullScreenAuxiliary
    )
    view = NSView.alloc().initWithFrame_(window.contentView().bounds())
    view.setAccessibilityElement_(False)
    window.setContentView_(view)
    return window, Drawing(view)


class Shared:
    """Latest values, passed between the threads below."""
    gaze = None
    head = None
    tilt = None
    mouth = 0.0
    area = None
    target = None
    locked = False
    click = False
    app = None  # the window you're working in
    graph = None  # dots and lines to draw
    view = None  # the enlarged view, while it's open
    window = 0  # the number of our own window
    zone = scrolling = 0


def read_gaze(shared, finder, recorder, width, height, watching=False):
    for line in sys.stdin:
        message = json.loads(line)
        if watching:
            recorder.change("face", message["head"] is not None)
            if message["head"] is None:
                continue  # you're away, so there's nothing to write down
        point = message["gaze"]
        shared.gaze = point and (point[0] * width, point[1] * height)
        shared.head, shared.tilt, shared.mouth = message["head"], message["tilt"], message["mouth"]
        shared.locked = message["squint"]
        shared.click = shared.click or message["click"]
        recorder.write(
            "frame", gaze=point, head=message["head"] and [round(angle, 2) for angle in message["head"]],
            tilt=message["tilt"], mouth=message["mouth"], squint=message["squint"], click=message["click"],
            delay=round((time.perf_counter() - message["seen"]) * 1000), **message["trace"],
        )
    recorder.write("end")
    finder.close_up()
    os._exit(0)  # highlighting stopped


def click_point(target, gaze):
    """Small things: the middle. Large ones, like a text area: where you looked."""
    middle = target.center
    if gaze is None:
        return middle
    x, y = middle
    if target.width > 150:
        x = min(max(gaze[0], target.x + 10), target.x + target.width - 10)
    if target.height > 150:
        y = min(max(gaze[1], target.y + 10), target.y + target.height - 10)
    return x, y


def post_click(x, y, double=False):
    press = [Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp]
    events = [(Quartz.kCGEventMouseMoved, 0), *((kind, 1) for kind in press)]
    if double:
        events += [(kind, 2) for kind in press]
    for kind, count in events:
        event = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), Quartz.kCGMouseButtonLeft)
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, count)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.02)


def same_place(a, b):
    """True if two boxes mostly cover the same row or button."""
    wide = min(a.x + a.width, b.x + b.width) - max(a.x, b.x)
    return abs(a.y - b.y) < 8 and abs(a.height - b.height) < 8 and wide > 0.6 * min(a.width, b.width)


def is_there(finder, target, x, y, label):
    """True if a click at this position would reach the target."""
    under = finder.at(x, y)
    if under is None:
        return False
    # Some apps replace their buttons with new copies all the time. The same
    # text in the same place is still the thing you chose.
    return under.element == target.element or bool(
        label and same_place(under, target) and finder.label(under.element) == label
    )


def click(finder, target, gaze, post=post_click, label=None):
    """Click the target, or double click a file or folder, unless something
    else is there now. Returns success."""
    if target.element is None:  # just a spot you looked at
        post(*target.center, False)
        return True
    # Something smaller may sit right where you looked. Then try the middle.
    for x, y in dict.fromkeys([click_point(target, gaze), target.center]):
        if is_there(finder, target, x, y, label):
            post(x, y, target.opens)
            return True
    return False


class Lookup:
    """Keeps an up-to-date list of what's around the area.

    A crowded place can take over 100 ms to look up, so this has its own
    thread, and your chin stays responsive meanwhile.
    """

    def __init__(self, finder):
        self.targets = None  # None until the first lookup of a new place
        self.complete = False  # False while only a quick look is done
        self._finder = finder
        self._area = None
        self._wake = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def look_at(self, area):
        if area != self._area:
            self._area, self.targets, self.complete = area, None, False
            self._wake.set()

    def refresh(self):
        self._wake.set()

    def _run(self):
        while True:
            self._wake.wait(LOOKUP_SECONDS)
            self._wake.clear()
            area = self._area
            if area is None:
                continue
            with objc.autorelease_pool():
                app = NSWorkspace.sharedWorkspace().frontmostApplication()
                if app is not None:
                    self._finder.open_up(app)
                wanted = lambda: area == self._area  # stop early when you've moved on
                if self.targets is None:
                    quick = self._finder.find(area, QUICK_SPACING, wanted)
                    if quick and wanted():
                        self.targets = quick
                targets = self._finder.find(area, wanted=wanted)
            if targets is not None and wanted():
                self.targets, self.complete = targets, True


def watch_window(shared, recorder, screen):
    while True:
        with objc.autorelease_pool():
            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            shared.app = front_window(windows_on_screen(), app and app.processIdentifier(), screen)
            recorder.change("app", app and app.localizedName())
        time.sleep(WINDOW_SECONDS)


def go(way, recorder, lookup):
    """Go back (-1) or forward (1) in the active app."""
    with objc.autorelease_pool():
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        worked = app is not None and navigate(way, app.processIdentifier())
    recorder.write("tilt", way=way, worked=worked)
    play("Pop" if worked else "Basso")
    lookup.refresh()


def find_targets(shared, finder, recorder, width, height, pushes, show_graph=True, enlarge=True):
    """Runs separately, so a slow app can't make the gaze dot stutter."""
    picker = Picker(width, height, pushes)
    lookup, was_locked = Lookup(finder), False
    gesture, scroller, tilt = ScrollGesture(height), Scroller(), Tilt()
    scroll_x = width / 2  # stays put while scrolling, so the cursor does too
    recorded = None  # the components last written down
    labelled = label = None  # the chosen element, and its text
    clicks = TargetFinder(width, height)  # separate, as the lookup thread uses the other
    shown = opened_in = None  # the lookup and the app behind the open view
    rest, nearby = Rest((width, height)), Lookup(finder.another())  # for the enlarged view

    def close_view(why, now):
        nonlocal picker
        if shared.view is None:
            return
        rest.closed(gaze or shared.view.area.center, now, clicked=why == "click")
        shared.view = shared.area = shared.target = shared.graph = None
        nearby.look_at(None)
        picker = Picker(width, height, pushes)
        lookup.look_at(None)
        recorder.write("viewClosed", why=why)

    while True:
        now = time.monotonic()
        with objc.autorelease_pool():
            gaze, head = shared.gaze, shared.head
            way = 0 if shared.tilt is None or shared.locked else tilt.update(shared.tilt, now, shared.head or (0, 0))
            if way and shared.view:
                close_view("tilt", now)
            elif way:
                # On its own, so an app that's slow to answer can't freeze the boxes.
                threading.Thread(target=go, args=(way, recorder, lookup), daemon=True).start()
            if gaze is None or head is None or tilt.active:
                gesture.cancel()
            else:
                if shared.locked and not gesture.direction:
                    gesture.cancel()  # a squint can't start a scroll
                scrolling = gesture.direction
                amount = gesture.update(gaze[1], shared.mouth, now)
                if gesture.direction and not scrolling:
                    scroll_x = gaze[0]
                    recorder.write("scroll", direction=gesture.direction, window=shared.app is not None)
                if amount and shared.app:
                    scroller.scroll(amount, shared.app, scroll_x)
            recorder.change("scrolling", gesture.direction)
            shared.zone, shared.scrolling = gesture.zone, gesture.direction
            if gesture.direction:
                # The page is moving, so choose again from wherever you look after.
                shared.click = False
                close_view("scroll", now)
                rest.reset()
                shared.area = shared.target = shared.graph = None
                picker = Picker(width, height, pushes)
                lookup.look_at(None)
            elif shared.click:
                shared.click = False
                target, at, view = shared.target, gaze, shared.view
                if view:
                    target, at = view.real(target), gaze and view.back(*gaze)
                worked = target is not None and click(clicks, target, at, label=label)
                recorder.write("click", worked=worked, target=describe(target), gaze=at, enlarged=view is not None)
                close_view("click", now)
                rest.closed(gaze or (0, 0), now, clicked=True)
                play("Pop" if worked else "Basso")
                lookup.refresh()  # the click may have changed what's there
            elif gaze is None or head is None:
                close_view("no face", now)
                rest.reset()
                shared.area = shared.target = shared.graph = None
                picker = Picker(width, height, pushes)
                lookup.look_at(None)
            elif shared.locked or tilt.active or gesture.waiting:  # everything stays put meanwhile
                if shared.locked and not was_locked:
                    # Squinting moves the dot, so go by where you looked just before.
                    shared.target = (shared.view or picker).recall(now) or shared.target
                    if shared.target and shared.target.element != labelled:
                        labelled, label = shared.target.element, clicks.label(shared.target.element)
                was_locked = True
            else:
                if was_locked:
                    (shared.view or picker).settle(now)
                    was_locked = False
                    rest.reset()
                if shared.view:
                    view = shared.view
                    if nearby.complete and nearby.targets is not shown:
                        shown = nearby.targets
                        app = NSWorkspace.sharedWorkspace().frontmostApplication()
                        if not view.refresh(shown) or app is None or app.processIdentifier() != opened_in:
                            close_view("changed", now)
                            continue
                        view.picture = take_picture(view.source, shared.window) or view.picture
                    before = view.choice
                    shared.target = view.pick(gaze, head, now)
                    if shared.target is None:
                        close_view("changed", now)
                        continue
                    if labelled != shared.target.element:
                        labelled, label = shared.target.element, clicks.label(shared.target.element)
                    if view.likely:
                        recorder.write("guess", likely=[[describe(view.real(node)), round(chance, 2)] for node, chance in view.likely])
                    if view.step:
                        recorder.write("push", step=view.step, start=describe(view.real(before)), end=describe(view.real(shared.target)))
                    shared.graph = view.drawing() if show_graph else None
                    recorder.change("box", describe(view.real(shared.target)))
                    why = view.finished(gaze, now)
                    if why:
                        close_view(why, now)
                    time.sleep(1 / 60)
                    continue
                if enlarge and not picker.steering:
                    rested = rest.update(gaze, now)
                    nearby.look_at(rest.area)
                    if rested and nearby.complete:
                        view = View(rest.area, nearby.targets, gaze, now, (width, height), picker.chin)
                        shown = nearby.targets  # what the view shows; newer lookups keep coming in
                        app = NSWorkspace.sharedWorkspace().frontmostApplication()
                        opened_in = app and app.processIdentifier()
                        picture = take_picture(rest.area, shared.window) if view.worth_opening else None
                        rest.closed(gaze, now, clicked=False)  # not again right here
                        if picture is not None:
                            view.picture = picture
                            shared.target, shared.graph = None, None
                            shared.area, shared.view = view.area, view
                            recorder.write("viewOpened", source=[round(n) for n in (view.source.x, view.source.y, view.source.width, view.source.height)], things=len(view.graph.nodes))
                            continue
                elif enlarge:
                    rest.reset()  # you're choosing with your chin already
                if picker.look(*gaze, now, head):
                    recorder.write("move", turned=picker.turned)
                    lookup.look_at(picker.scan)
                before = shared.target
                shared.target = picker.pick(lookup.targets, gaze, head, now, lookup.complete) or picker.spot
                element = shared.target.element
                if element is None:
                    labelled = label = None
                elif labelled != element:
                    labelled, label = element, clicks.label(element)
                if picker.likely:
                    recorder.write("guess", likely=[[describe(node), round(chance, 2)] for node, chance in picker.likely])
                if lookup.complete and lookup.targets is not recorded:
                    recorded = lookup.targets
                    recorder.change("nodes", [describe(node) for node in picker.graph.nodes])
                if picker.step:
                    recorder.write("push", step=picker.step, start=describe(before), end=describe(shared.target))
                shared.area = picker.area
                shared.graph = picker.picture() if show_graph else None
                lookup.look_at(picker.scan)  # your chin may have moved it
            recorder.change("zone", shared.zone)
            recorder.change("box", describe(shared.target))
            recorder.change("area", shared.area and [
                round(n) for n in (shared.area.x, shared.area.y, shared.area.width, shared.area.height)])
        time.sleep(max(0.005, 1 / 30 - (time.monotonic() - now)))


def main():
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C: wait for the engine to finish first
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    frame = NSScreen.screens()[0].frame()
    window, drawing = make_window(frame)
    options = sys.argv[2:]
    watching = "watch" in options

    shared = Shared()
    shared.window = window.windowNumber()
    pushes = json.loads(sys.argv[1]) if len(sys.argv) > 1 else None  # your chin movements
    size = (frame.size.width, frame.size.height)
    finder = TargetFinder(*size)
    if watching:
        recorder = Recorder(WATCHED)
    else:
        recorder = Recorder() if "record" in options else NoRecorder()
    recorder.write("start", screen=size, pushes=pushes)
    jobs = [(read_gaze, (shared, finder, recorder, *size, watching)), (watch_window, (shared, recorder, size))]
    # Watching never starts the part that clicks, scrolls and goes back, and draws nothing.
    jobs.append((watch, (recorder, finder)) if watching else
                (find_targets, (shared, finder, recorder, *size, pushes, "no-graph" not in options, "no-zoom" not in options)))
    for job, args in jobs:
        threading.Thread(target=job, args=args, daemon=True).start()
    if watching:
        app.run()
        return
    window.orderFrontRegardless()
    NSTimer.scheduledTimerWithTimeInterval_repeats_block_(
        1 / 60, True, lambda _: drawing.show(
            shared.gaze, shared.area, shared.target, shared.locked,
            shared.app, shared.zone, shared.scrolling, shared.graph, shared.view,
        )
    )
    app.run()


if __name__ == "__main__":
    main()
