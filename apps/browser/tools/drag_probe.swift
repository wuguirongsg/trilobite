// Synthesise a left-button drag across the screen to verify that a frameless
// window is actually movable from its declared drag regions.
//
// Usage:  swift tools/drag_probe.swift <x1> <y1> <x2> <y2>
//
// Requires the invoking process (terminal / agent) to be trusted for
// Accessibility so that posted HID events are delivered.

import CoreGraphics
import Foundation

let args = CommandLine.arguments
guard args.count >= 5,
      let x1 = Double(args[1]), let y1 = Double(args[2]),
      let x2 = Double(args[3]), let y2 = Double(args[4]) else {
    FileHandle.standardError.write("usage: drag_probe x1 y1 x2 y2\n".data(using: .utf8)!)
    exit(2)
}

let source = CGEventSource(stateID: .hidSystemState)

func post(_ type: CGEventType, _ x: Double, _ y: Double) {
    if let event = CGEvent(mouseEventSource: source, mouseType: type,
                           mouseCursorPosition: CGPoint(x: x, y: y), mouseButton: .left) {
        event.post(tap: .cghidEventTap)
    }
}

CGWarpMouseCursorPosition(CGPoint(x: x1, y: y1))
usleep(150_000)
post(.mouseMoved, x1, y1)
usleep(150_000)
post(.leftMouseDown, x1, y1)
usleep(150_000)

let steps = 12
for i in 1...steps {
    let t = Double(i) / Double(steps)
    let x = x1 + (x2 - x1) * t
    let y = y1 + (y2 - y1) * t
    CGWarpMouseCursorPosition(CGPoint(x: x, y: y))
    post(.leftMouseDragged, x, y)
    usleep(25_000)
}

usleep(150_000)
post(.leftMouseUp, x2, y2)
print("dragged (\(x1),\(y1)) -> (\(x2),\(y2))")
