// Draws the app icon (a crescent moon with z's on a purple tile) as a 1024px PNG: swift icon.swift out.png
import Cocoa

let size: CGFloat = 1024
let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "icon.png"
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size), pixelsHigh: Int(size), bitsPerSample: 8,
                           samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                           bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)

// macOS icon grid: an 824px rounded square centred in 1024.
let tile = NSRect(x: 100, y: 100, width: 824, height: 824)
let shape = NSBezierPath(roundedRect: tile, xRadius: 185, yRadius: 185)
NSGraphicsContext.current!.saveGraphicsState()
let shadow = NSShadow()
shadow.shadowColor = NSColor.black.withAlphaComponent(0.25)
shadow.shadowOffset = NSSize(width: 0, height: -10)
shadow.shadowBlurRadius = 24
shadow.set()
NSColor(red: 0.2, green: 0.17, blue: 0.36, alpha: 1).setFill()
shape.fill()
NSGraphicsContext.current!.restoreGraphicsState()
NSGradient(colors: [NSColor(red: 0.23, green: 0.19, blue: 0.42, alpha: 1),
                    NSColor(red: 0.49, green: 0.44, blue: 0.82, alpha: 1)])!.draw(in: shape, angle: 90)

// Crescent: a disc minus an offset disc.
let moon = NSBezierPath(ovalIn: NSRect(x: 250, y: 230, width: 440, height: 440))
let bite = NSBezierPath(ovalIn: NSRect(x: 390, y: 330, width: 400, height: 400))
NSGraphicsContext.current!.saveGraphicsState()
let clip = NSBezierPath(rect: NSRect(x: 0, y: 0, width: size, height: size))
clip.append(bite.reversed)
clip.addClip()
NSColor(red: 1, green: 0.97, blue: 0.88, alpha: 1).setFill()
moon.fill()
NSGraphicsContext.current!.restoreGraphicsState()

for (x, y, s, a) in [(600.0, 640.0, 120.0, 1.0), (700.0, 735.0, 90.0, 0.8), (770.0, 810.0, 64.0, 0.6)] {
    let font = NSFont.systemFont(ofSize: s, weight: .heavy)
    let attrs: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: NSColor.white.withAlphaComponent(a)]
    NSAttributedString(string: "z", attributes: attrs).draw(at: NSPoint(x: x, y: y))
}

NSGraphicsContext.restoreGraphicsState()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
