"""The app window. Shows the React page and can cover the whole screen.

A browser tab can't go fullscreen without a click, but our own window can.
Covering the exact screen also makes page positions equal screen positions.
"""
import socket
import time

import objc
from AppKit import (
    NSApp, NSApplication, NSApplicationActivationPolicyRegular, NSBackingStoreBuffered,
    NSMainMenuWindowLevel, NSNormalWindowLevel, NSScreen, NSWindow,
    NSWindowStyleMaskBorderless, NSWindowStyleMaskClosable, NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable, NSWindowStyleMaskTitled,
)
from Foundation import NSURL, NSMakeRect, NSObject, NSURLRequest
from WebKit import WKWebView, WKWebViewConfiguration

PAGE_PORT = 5191
NORMAL_STYLE = (
    NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
    | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
)


class AppWindow(NSWindow):
    # Borderless windows ignore the keyboard by default; Esc is the safety exit.
    def canBecomeKeyWindow(self):
        return True

    def canBecomeMainWindow(self):
        return True


class Controller(NSObject):
    @objc.python_method
    def build(self):
        config = WKWebViewConfiguration.alloc().init()
        config.userContentController().addScriptMessageHandler_name_(self, "fullscreen")
        frame = NSMakeRect(0, 0, 960, 860)
        self.window = AppWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            frame, NORMAL_STYLE, NSBackingStoreBuffered, False
        )
        self.window.setTitle_("Eye Control")
        self.window.setReleasedWhenClosed_(False)
        self.window.setDelegate_(self)
        self.window.center()
        self.normal_frame = self.window.frame()
        self.page = WKWebView.alloc().initWithFrame_configuration_(frame, config)
        self.window.setContentView_(self.page)
        url = NSURL.URLWithString_(f"http://localhost:{PAGE_PORT}")
        self.page.loadRequest_(NSURLRequest.requestWithURL_(url))
        return self

    def userContentController_didReceiveScriptMessage_(self, _, message):
        self.set_fullscreen(bool(message.body()))

    @objc.python_method
    def set_fullscreen(self, on):
        covering = self.window.styleMask() == NSWindowStyleMaskBorderless
        if on == covering:
            return
        if on:
            self.normal_frame = self.window.frame()
            screen = self.window.screen() or NSScreen.mainScreen()
            self.window.setStyleMask_(NSWindowStyleMaskBorderless)
            self.window.setLevel_(NSMainMenuWindowLevel + 1)
            self.window.setFrame_display_(screen.frame(), True)
        else:
            self.window.setLevel_(NSNormalWindowLevel)
            self.window.setStyleMask_(NORMAL_STYLE)
            self.window.setTitle_("Eye Control")
            self.window.setFrame_display_(self.normal_frame, True)
        self.window.makeFirstResponder_(self.page)

    def windowWillClose_(self, _):
        NSApp.terminate_(None)


def page_is_up():
    try:
        socket.create_connection(("localhost", PAGE_PORT), timeout=1).close()
        return True
    except OSError:
        return False


def main():
    while not page_is_up():
        time.sleep(0.5)
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
    controller = Controller.alloc().init().build()
    controller.window.makeKeyAndOrderFront_(None)
    app.activateIgnoringOtherApps_(True)
    app.run()


if __name__ == "__main__":
    main()
