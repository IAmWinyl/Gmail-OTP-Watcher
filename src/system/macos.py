"""macOS: notifications sent as the app itself, and reacting to a second launch.
Only for the packaged app: without a bundle, the notification center raises."""
import uuid

import objc
from AppKit import NSApplication
from Foundation import NSObject
from UserNotifications import (
    UNAuthorizationOptionAlert,
    UNMutableNotificationContent,
    UNNotificationRequest,
    UNUserNotificationCenter,
)

_BANNER, _LIST = 1 << 4, 1 << 3  # UNNotificationPresentationOption{Banner,List}
_keep = []  # delegates are weak references, so hold on to them
_on_reopen = [lambda: None]


# Declaring the protocols gives PyObjC the methods' exact signatures, blocks included.
class _NotificationDelegate(NSObject,
                            protocols=[objc.protocolNamed("UNUserNotificationCenterDelegate")]):
    def userNotificationCenter_willPresentNotification_withCompletionHandler_(
            self, center, notification, handler):
        # Right after launch the app counts as frontmost, which hides banners by default.
        handler(_BANNER | _LIST)


class _AppDelegate(NSObject, protocols=[objc.protocolNamed("NSApplicationDelegate")]):
    def applicationShouldHandleReopen_hasVisibleWindows_(self, app, has_windows):
        _on_reopen[0]()
        return True


def setup(on_reopen):
    """Show banners while frontmost, and call on_reopen when opened again while running.
    Call on the main thread before the app runs."""
    center = UNUserNotificationCenter.currentNotificationCenter()
    delegate = _NotificationDelegate.alloc().init()
    center.setDelegate_(delegate)
    app_delegate = _AppDelegate.alloc().init()
    _on_reopen[0] = on_reopen
    NSApplication.sharedApplication().setDelegate_(app_delegate)
    _keep.extend([delegate, app_delegate])


def notify(title, body):
    """Post a notification; the first one asks for permission."""
    center = UNUserNotificationCenter.currentNotificationCenter()

    def post(granted, error):
        if not granted:
            return
        content = UNMutableNotificationContent.alloc().init()
        content.setTitle_(title)
        content.setBody_(body)
        request = UNNotificationRequest.requestWithIdentifier_content_trigger_(
            str(uuid.uuid4()), content, None)
        center.addNotificationRequest_withCompletionHandler_(request, None)

    center.requestAuthorizationWithOptions_completionHandler_(UNAuthorizationOptionAlert, post)
