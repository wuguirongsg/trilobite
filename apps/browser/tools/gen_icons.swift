// Render the toolbar's SF Symbol icons to PNG (1x/2x), tinted to the toolbar
// foreground colour. Usage:  swift tools/gen_icons.swift <out_dir>
//
// The CEF host embeds these PNGs (see src/host.rs) so the toolbar shows real
// icons instead of text glyphs. Both the canvas AND glyph scale for Retina;
// drawing a 1x glyph into a 2x canvas makes CEF display it at half size.

import AppKit

let tint = NSColor(srgbRed: 0x0f / 255.0, green: 0x17 / 255.0, blue: 0x2a / 255.0, alpha: 1.0)
let symbols: [(String, String)] = [
    ("arrow.left", "back"),
    ("arrow.right", "forward"),
    ("arrow.clockwise", "reload"),
]

let outDir = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "."
try? FileManager.default.createDirectory(atPath: outDir, withIntermediateDirectories: true)

func render(_ symbol: String, pointSize: CGFloat, pixels: Int) -> Data? {
    let cfg = NSImage.SymbolConfiguration(pointSize: pointSize, weight: .medium)
    guard let base = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?
        .withSymbolConfiguration(cfg) else {
        FileHandle.standardError.write("missing SF Symbol: \(symbol)\n".data(using: .utf8)!)
        return nil
    }
    guard let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
        let ctx = NSGraphicsContext(bitmapImageRep: rep) else { return nil }

    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = ctx
    let side = CGFloat(pixels)
    let w = base.size.width
    let h = base.size.height
    base.draw(in: NSRect(x: (side - w) / 2.0, y: (side - h) / 2.0, width: w, height: h))
    // Recolour the drawn (black) glyph to the tint while keeping its alpha.
    tint.set()
    NSRect(x: 0, y: 0, width: side, height: side).fill(using: .sourceAtop)
    ctx.flushGraphics()
    NSGraphicsContext.restoreGraphicsState()

    return rep.representation(using: .png, properties: [:])
}

for (symbol, name) in symbols {
    for scale in [1, 2] {
        // 18pt medium-weight glyph, optically centred in a 22pt icon box.
        let px = 22 * scale
        guard let data = render(symbol, pointSize: 18 * CGFloat(scale), pixels: px) else { continue }
        let suffix = scale == 2 ? "@2x" : ""
        let path = "\(outDir)/\(name)\(suffix).png"
        do {
            try data.write(to: URL(fileURLWithPath: path))
            print("wrote \(path)")
        } catch {
            FileHandle.standardError.write("write failed: \(path)\n".data(using: .utf8)!)
        }
    }
}
