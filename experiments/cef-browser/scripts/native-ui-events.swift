// Test-only OS events for the isolated CEF probe. Never a production IPC route.
import AppKit
import CoreGraphics
import Foundation

let args = CommandLine.arguments
let pid = pid_t(args[1])!
let action = args[2]
guard let app = NSRunningApplication(processIdentifier: pid),
      app.bundleURL?.lastPathComponent == "trilobite-cef-c0.app" else {
    fatalError("expected the probe's CEF application")
}
if action == "activate" {
    app.activate(options: [])
    Thread.sleep(forTimeInterval: 0.2)
}
if action == "quit" {
    guard app.terminate() else { fatalError("probe quit request rejected") }
    exit(0)
}
let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
guard let info = windows.first(where: { ($0[kCGWindowOwnerPID as String] as? Int) == Int(pid) && ($0[kCGWindowLayer as String] as? Int) == 0 }),
      let dict = info[kCGWindowBounds as String] as? [String: CGFloat] else {
    fatalError("probe window unavailable")
}
let bounds = CGRect(x: dict["X"]!, y: dict["Y"]!, width: dict["Width"]!, height: dict["Height"]!)
if action == "permissions" {
    print("post=\(CGPreflightPostEventAccess()) active=\(app.isActive)")
} else if action == "bounds" || action == "activate" {
    print("\(bounds.origin.x) \(bounds.origin.y) \(bounds.width) \(bounds.height)")
} else {
    guard (windows.first(where: { ($0[kCGWindowLayer as String] as? Int) == 0 })?[kCGWindowOwnerPID as String] as? Int) == Int(pid) else {
        fatalError("refusing to send OS events over a different application's window")
    }
    let point = CGPoint(x: bounds.minX + Double(args[3])!, y: bounds.minY + Double(args[4])!)
    if action == "move" || action == "scroll" || action == "click" {
        CGWarpMouseCursorPosition(point)
        CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left)?.post(tap: .cghidEventTap)
    }
    if action == "scroll" {
        let event = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1, wheel1: Int32(args[5])!, wheel2: 0, wheel3: 0)
        event?.location = point
        event?.post(tap: .cghidEventTap)
    } else if action == "click" {
        for type in [CGEventType.leftMouseDown, .leftMouseUp] {
            CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: point, mouseButton: .left)?.post(tap: .cghidEventTap)
        }
    } else if action == "key" {
        for down in [true, false] {
            let key = CGKeyCode(args[5])!
            let event = CGEvent(keyboardEventSource: nil, virtualKey: key, keyDown: down)
            var character: UniChar = key == 121 ? 0xf72d : key == 125 ? 0xf701 : 0x1b
            event?.keyboardSetUnicodeString(stringLength: 1, unicodeString: &character)
            if key == 121 || key == 125 { event?.flags = [.maskSecondaryFn] }
            event?.post(tap: .cghidEventTap)
        }
    }
}
