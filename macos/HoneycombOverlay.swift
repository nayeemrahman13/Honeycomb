import AppKit
import Carbon.HIToolbox
import CoreGraphics
import Foundation
import ScreenCaptureKit
import UniformTypeIdentifiers
import Vision
import WebKit

// MARK: - Sendable Data Models

struct HitRect: Sendable {
    let x: Double
    let y: Double
    let w: Double
    let h: Double
}

struct OCRBlock: Codable, Sendable {
    let id: String
    let text: String
    let x: Double
    let y: Double
    let w: Double
    let h: Double
}

struct FreeZone: Codable, Sendable {
    let x: Double
    let y: Double
    let w: Double
    let h: Double
    let label: String
    let tier: String
}

struct CaptureResult: Sendable {
    let jpegBase64: String
    let width: Int
    let height: Int
    let ocrBlocks: [OCRBlock]
    let freeZones: [FreeZone]
    let fingerprint: Set<String>
}

// MARK: - Transparent Always-On-Top Overlay Window

@MainActor
final class OverlayWindow: NSWindow {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

// MARK: - Pure Screen Capture, Vision OCR & Ink Compositing Helpers

enum ScreenReader {
    static func displayID(for screen: NSScreen) -> CGDirectDisplayID {
        if let num = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber {
            return CGDirectDisplayID(num.uint32Value)
        }
        return CGMainDisplayID()
    }

    struct DisplayCapture {
        let image: CGImage
        /// Normalized (0..1, top-left origin) rects of visible normal app windows on the display.
        let appWindowRects: [CGRect]
    }

    /// System/desktop chrome owners that are never treated as app windows.
    private static let excludedWindowOwners: Set<String> = [
        "Dock",
        "Window Server",
        "Wallpaper",
        "Control Center",
        "Notification Center",
        "Spotlight",
        "SystemUIServer",
    ]

    static func captureDisplayWithWindows(
        displayID: CGDirectDisplayID,
        excludeWindowID: CGWindowID
    ) async throws -> DisplayCapture {
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        // Never silently fall back to another display: OCR boxes, crops and autopilot
        // clicks would then refer to a different monitor than the overlay.
        guard let scDisplay = content.displays.first(where: { $0.displayID == displayID }) else {
            throw NSError(domain: "Honeycomb", code: 1, userInfo: [NSLocalizedDescriptionKey: "Overlay display is not available for capture"])
        }

        // SCWindow.frame and SCDisplay.frame share the Quartz global top-left coordinate
        // space, so intersecting and normalizing against scDisplay.frame is exact.
        let displayFrame = scDisplay.frame
        let appWindowRects: [CGRect] = content.windows.compactMap { w in
            guard w.windowLayer == 0, w.isOnScreen, w.windowID != excludeWindowID else { return nil }
            guard w.frame.width >= 80, w.frame.height >= 80 else { return nil }
            let owner = w.owningApplication?.applicationName ?? ""
            if excludedWindowOwners.contains(owner) { return nil }
            guard displayFrame.width > 0, displayFrame.height > 0 else { return nil }
            let inter = w.frame.intersection(displayFrame)
            guard !inter.isNull, inter.width > 0, inter.height > 0 else { return nil }
            return CGRect(
                x: (inter.origin.x - displayFrame.origin.x) / displayFrame.width,
                y: (inter.origin.y - displayFrame.origin.y) / displayFrame.height,
                width: inter.width / displayFrame.width,
                height: inter.height / displayFrame.height
            )
        }

        // Exclude every window Honeycomb owns (overlay, WebKit popups, menus), not just the
        // overlay window, so our own cards/ink are never OCR'd or uploaded.
        let myPID = ProcessInfo.processInfo.processIdentifier
        let myApps = content.applications.filter { $0.processID == myPID }
        let filter: SCContentFilter
        if !myApps.isEmpty {
            filter = SCContentFilter(display: scDisplay, excludingApplications: myApps, exceptingWindows: [])
        } else {
            let excluded = content.windows.filter {
                $0.windowID == excludeWindowID || $0.owningApplication?.processID == myPID
            }
            filter = SCContentFilter(display: scDisplay, excludingWindows: excluded)
        }
        let cfg = SCStreamConfiguration()
        cfg.width = scDisplay.width
        cfg.height = scDisplay.height
        cfg.showsCursor = false
        let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg)
        return DisplayCapture(image: image, appWindowRects: appWindowRects)
    }

    static func captureDisplayImage(displayID: CGDirectDisplayID, excludeWindowID: CGWindowID) async throws -> CGImage {
        try await captureDisplayWithWindows(displayID: displayID, excludeWindowID: excludeWindowID).image
    }

    static func runVisionOCR(on image: CGImage, accurate: Bool) -> [OCRBlock] {
        let req = VNRecognizeTextRequest()
        req.recognitionLevel = accurate ? .accurate : .fast
        req.usesLanguageCorrection = accurate
        let handler = VNImageRequestHandler(cgImage: image, options: [:])
        do {
            try handler.perform([req])
        } catch {
            return []
        }
        let obs = req.results ?? []
        var blocks: [OCRBlock] = []
        blocks.reserveCapacity(obs.count)
        for (idx, item) in obs.enumerated() {
            guard let top = item.topCandidates(1).first else { continue }
            let txt = top.string.trimmingCharacters(in: .whitespacesAndNewlines)
            if txt.isEmpty { continue }
            let bb = item.boundingBox
            // Flip Vision bottom-left origin to top-left normalized 0..1
            let nx = max(0.0, min(1.0, Double(bb.origin.x)))
            let ny = max(0.0, min(1.0, Double(1.0 - bb.origin.y - bb.size.height)))
            let nw = max(0.005, min(1.0 - nx, Double(bb.size.width)))
            let nh = max(0.005, min(1.0 - ny, Double(bb.size.height)))
            blocks.append(OCRBlock(
                id: "o\(idx)",
                text: txt,
                x: (nx * 10000).rounded() / 10000,
                y: (ny * 10000).rounded() / 10000,
                w: (nw * 10000).rounded() / 10000,
                h: (nh * 10000).rounded() / 10000
            ))
        }
        return blocks
    }

    // MARK: Pure coordinate projection (F)
    //
    // Crop-local OCR boxes are projected into display-normalized (0..1, top-left origin)
    // coordinates exactly once, here at the Swift boundary. Neither this projection nor
    // runVisionOCR touches the Retina backing scale: capture images are already normalized
    // to the display, and the web overlay maps normalized values to CSS pixels itself.

    // F-TEST-BEGIN
    static func round4(_ v: Double) -> Double {
        (v * 10000).rounded() / 10000
    }

    /// Projects a crop-local normalized rectangle into display-normalized coordinates:
    ///   screen.x = crop.x + local.x * crop.w
    ///   screen.y = crop.y + local.y * crop.h
    ///   screen.w = local.w * crop.w
    ///   screen.h = local.h * crop.h
    /// Clips to the display, rejects non-finite input and empty boxes.
    static func projectCropRect(local: CGRect, crop: CGRect) -> CGRect? {
        let lx = Double(local.origin.x)
        let ly = Double(local.origin.y)
        let lw = Double(local.size.width)
        let lh = Double(local.size.height)
        let cx = Double(crop.origin.x)
        let cy = Double(crop.origin.y)
        let cw = Double(crop.size.width)
        let ch = Double(crop.size.height)
        guard lx.isFinite, ly.isFinite, lw.isFinite, lh.isFinite,
              cx.isFinite, cy.isFinite, cw.isFinite, ch.isFinite,
              cw > 0, ch > 0, lw > 0, lh > 0 else { return nil }
        let sx = cx + lx * cw
        let sy = cy + ly * ch
        let sw = lw * cw
        let sh = lh * ch
        guard sx.isFinite, sy.isFinite, sw.isFinite, sh.isFinite else { return nil }
        // Clip the projected box to the display in display-normalized space.
        let x0 = min(max(0.0, sx), 1.0)
        let y0 = min(max(0.0, sy), 1.0)
        let x1 = min(max(0.0, sx + sw), 1.0)
        let y1 = min(max(0.0, sy + sh), 1.0)
        let rx0 = round4(x0)
        let ry0 = round4(y0)
        let rx1 = round4(x1)
        let ry1 = round4(y1)
        let rw = round4(rx1 - rx0)
        let rh = round4(ry1 - ry0)
        guard rw > 0, rh > 0 else { return nil }
        return CGRect(x: rx0, y: ry0, width: rw, height: rh)
    }
    // F-TEST-END

    /// Projects crop-local OCR blocks into display-normalized coordinates, preserving
    /// each block's ID and text and dropping blocks that project to an empty box.
    static func projectBlocks(_ blocks: [OCRBlock], fromCrop crop: CGRect) -> [OCRBlock] {
        var out: [OCRBlock] = []
        out.reserveCapacity(blocks.count)
        for b in blocks {
            let local = CGRect(x: b.x, y: b.y, width: b.w, height: b.h)
            guard let r = projectCropRect(local: local, crop: crop) else { continue }
            out.append(OCRBlock(
                id: b.id,
                text: b.text,
                x: r.origin.x,
                y: r.origin.y,
                w: r.size.width,
                h: r.size.height
            ))
        }
        return out
    }

    static func rectDict(_ r: CGRect) -> [String: Double] {
        [
            "x": round4(Double(r.origin.x)),
            "y": round4(Double(r.origin.y)),
            "w": round4(Double(r.size.width)),
            "h": round4(Double(r.size.height)),
        ]
    }

    static func ocrDicts(_ blocks: [OCRBlock]) -> [[String: Any]] {
        blocks.map { ["id": $0.id, "text": $0.text, "x": $0.x, "y": $0.y, "w": $0.w, "h": $0.h] }
    }

    /// Builds the local `geometry` payload carried by region_ready and snapshot_ready.
    /// Everything is in display-normalized top-left coordinates. `blocks` maps source IDs
    /// to rectangles only (never text); text lives only in the authorized `ocr_blocks`.
    static func geometryPayload(
        displayID: CGDirectDisplayID,
        generation: UInt64,
        blocks: [String: [String: Double]],
        occupancy: [CGRect],
        freeZones: [CGRect],
        pointer: CGPoint?
    ) -> [String: Any] {
        var geo: [String: Any] = [
            "display_id": Int(displayID),
            "generation": Int(generation),
            "blocks": blocks,
            "occupancy": occupancy.map { rectDict($0) },
            "free_zones": freeZones.map { rectDict($0) },
        ]
        if let pointer {
            geo["pointer"] = [
                "x": round4(Double(pointer.x)),
                "y": round4(Double(pointer.y)),
            ]
        }
        return geo
    }

    /// 24x14 grid free-space detector with two tiers:
    /// - `desktop_open`: wallpaper cells outside every app window (no variance gate, so
    ///   detailed photos like the Golden Gate Bridge still produce open-space zones).
    /// - `window_margin`: clean, low-variance, text-free cells inside app windows.
    /// Returns `desktop_open` zones first, then `window_margin` zones (capped to 6 total).
    static func detectFreeZones(
        image: CGImage,
        ocrBlocks: [OCRBlock],
        appWindowRects: [CGRect]
    ) -> [FreeZone] {
        let cols = 24
        let rows = 14
        let usableRows = 1..<12 // skip top menu bar row 0 and bottom dock rows 12-13
        let sampleW = 240
        let sampleH = 140
        var pixels = [UInt8](repeating: 0, count: sampleW * sampleH * 4)
        let colorSpace = CGColorSpaceCreateDeviceRGB()
        guard let ctx = CGContext(
            data: &pixels,
            width: sampleW,
            height: sampleH,
            bitsPerComponent: 8,
            bytesPerRow: sampleW * 4,
            space: colorSpace,
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ) else {
            return []
        }
        ctx.draw(image, in: CGRect(x: 0, y: 0, width: sampleW, height: sampleH))

        let cellW = sampleW / cols
        let cellH = sampleH / rows
        var desktopGrid = Array(repeating: Array(repeating: false, count: cols), count: rows)
        var marginGrid = Array(repeating: Array(repeating: false, count: cols), count: rows)

        let rawOCR = ocrBlocks.map { CGRect(x: $0.x, y: $0.y, width: $0.w, height: $0.h) }
        let ocrPad = 0.015
        let paddedOCR = rawOCR.map {
            CGRect(
                x: $0.origin.x - ocrPad,
                y: $0.origin.y - ocrPad,
                width: $0.size.width + ocrPad * 2,
                height: $0.size.height + ocrPad * 2
            )
        }

        for r in usableRows {
            for c in 0..<cols {
                let cellRect = CGRect(
                    x: Double(c) / Double(cols),
                    y: Double(r) / Double(rows),
                    width: 1.0 / Double(cols),
                    height: 1.0 / Double(rows)
                )
                let inWindow = appWindowRects.contains { $0.intersects(cellRect) }
                let hasOCR = rawOCR.contains { $0.intersects(cellRect) }

                // Tier 1: open desktop wallpaper outside every app window, no OCR text.
                if !inWindow && !hasOCR {
                    desktopGrid[r][c] = true
                }

                // Tier 2: inside an app window, zero OCR overlap (padded), low luminance variance.
                if inWindow && !paddedOCR.contains(where: { $0.intersects(cellRect) }) {
                    var sum = 0.0
                    var sumSq = 0.0
                    var count = 0.0
                    for py in (r * cellH)..<((r + 1) * cellH) {
                        for px in (c * cellW)..<((c + 1) * cellW) {
                            let off = (py * sampleW + px) * 4
                            let lum = 0.299 * Double(pixels[off]) + 0.587 * Double(pixels[off + 1]) + 0.114 * Double(pixels[off + 2])
                            sum += lum
                            sumSq += lum * lum
                            count += 1.0
                        }
                    }
                    let mean = sum / max(1.0, count)
                    let variance = max(0.0, (sumSq / max(1.0, count)) - mean * mean)
                    if variance < 160.0 {
                        marginGrid[r][c] = true
                    }
                }
            }
        }

        let desktopZones = extractZones(
            from: &desktopGrid,
            rows: rows,
            cols: cols,
            usableRows: usableRows,
            minW: 0.14,
            minH: 0.18,
            tier: "desktop_open",
            label: "Desktop open wallpaper space",
            maxZones: 6
        )
        let marginZones = extractZones(
            from: &marginGrid,
            rows: rows,
            cols: cols,
            usableRows: usableRows,
            minW: 0.14,
            minH: 0.20,
            tier: "window_margin",
            label: "Window clean margin",
            maxZones: 6
        )
        return Array((desktopZones + marginZones).prefix(6))
    }

    /// Repeatedly carves the largest qualifying contiguous rectangular band out of `grid`.
    private static func extractZones(
        from grid: inout [[Bool]],
        rows: Int,
        cols: Int,
        usableRows: Range<Int>,
        minW: Double,
        minH: Double,
        tier: String,
        label: String,
        maxZones: Int
    ) -> [FreeZone] {
        let minCols = max(1, Int((minW * Double(cols)).rounded(.up)))
        let minRows = max(1, Int((minH * Double(rows)).rounded(.up)))
        var zones: [FreeZone] = []
        while zones.count < maxZones {
            guard let rect = largestRectangle(
                in: grid,
                cols: cols,
                usableRows: usableRows,
                minCols: minCols,
                minRows: minRows
            ) else { break }
            let wCells = rect.c1 - rect.c0 + 1
            let hCells = rect.r1 - rect.r0 + 1
            let x = Double(rect.c0) / Double(cols)
            let y = Double(rect.r0) / Double(rows)
            let w = Double(wCells) / Double(cols)
            let h = Double(hCells) / Double(rows)
            guard w >= minW, h >= minH else { break }
            zones.append(FreeZone(x: x, y: y, w: w, h: h, label: label, tier: tier))
            for r in rect.r0...rect.r1 {
                for c in rect.c0...rect.c1 {
                    grid[r][c] = false
                }
            }
        }
        return zones
    }

    /// Largest-area all-true rectangle (inclusive cell bounds) with at least minCols x minRows.
    private static func largestRectangle(
        in grid: [[Bool]],
        cols: Int,
        usableRows: Range<Int>,
        minCols: Int,
        minRows: Int
    ) -> (r0: Int, r1: Int, c0: Int, c1: Int)? {
        var best: (r0: Int, r1: Int, c0: Int, c1: Int)?
        var bestArea = 0
        let rowList = Array(usableRows)
        for top in 0..<rowList.count {
            var colOK = [Bool](repeating: true, count: cols)
            for bottom in top..<rowList.count {
                let r = rowList[bottom]
                for c in 0..<cols {
                    colOK[c] = colOK[c] && grid[r][c]
                }
                let height = bottom - top + 1
                if height < minRows { continue }
                var runStart = -1
                for c in 0...cols {
                    let ok = c < cols && colOK[c]
                    if ok {
                        if runStart < 0 { runStart = c }
                    } else if runStart >= 0 {
                        let runLen = c - runStart
                        if runLen >= minCols {
                            let area = runLen * height
                            if area > bestArea {
                                bestArea = area
                                best = (rowList[top], rowList[bottom], runStart, c - 1)
                            }
                        }
                        runStart = -1
                    }
                }
            }
        }
        return best
    }

    static func resizeAndEncodeJPEG(image: CGImage, maxWidth: Int = 1440, quality: Double = 0.72) -> (String, Int, Int)? {
        let srcW = image.width
        let srcH = image.height
        let scale = srcW > maxWidth ? Double(maxWidth) / Double(srcW) : 1.0
        let dstW = max(1, Int((Double(srcW) * scale).rounded()))
        let dstH = max(1, Int((Double(srcH) * scale).rounded()))

        let finalImage: CGImage
        if scale < 0.999 {
            let colorSpace = CGColorSpaceCreateDeviceRGB()
            guard let ctx = CGContext(
                data: nil,
                width: dstW,
                height: dstH,
                bitsPerComponent: 8,
                bytesPerRow: 0,
                space: colorSpace,
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
            ) else { return nil }
            ctx.interpolationQuality = .medium
            ctx.draw(image, in: CGRect(x: 0, y: 0, width: dstW, height: dstH))
            guard let scaled = ctx.makeImage() else { return nil }
            finalImage = scaled
        } else {
            finalImage = image
        }

        let rep = NSBitmapImageRep(cgImage: finalImage)
        guard let data = rep.representation(using: .jpeg, properties: [.compressionFactor: quality]) else {
            return nil
        }
        return (data.base64EncodedString(), dstW, dstH)
    }

    static func cropAndCompositeInk(
        screenImage: CGImage,
        normCrop: CGRect,
        inkDataURL: String
    ) -> CGImage? {
        let sw = Double(screenImage.width)
        let sh = Double(screenImage.height)
        let cropRect = CGRect(
            x: max(0, min(sw - 16, normCrop.origin.x * sw)),
            y: max(0, min(sh - 16, normCrop.origin.y * sh)),
            width: max(16, min(sw, normCrop.size.width * sw)),
            height: max(16, min(sh, normCrop.size.height * sh))
        ).integral
        guard let cropped = screenImage.cropping(to: cropRect) else { return nil }

        // If user painted ink, composite the matching cropped ink PNG right onto the screen crop
        guard !inkDataURL.isEmpty,
              let commaIdx = inkDataURL.firstIndex(of: ","),
              let pngData = Data(base64Encoded: String(inkDataURL[inkDataURL.index(after: commaIdx)...])),
              let inkNSImg = NSImage(data: pngData),
              let inkCG = inkNSImg.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
            return cropped
        }

        let iw = Double(inkCG.width)
        let ih = Double(inkCG.height)
        let inkCropRect = CGRect(
            x: max(0, min(iw - 8, normCrop.origin.x * iw)),
            y: max(0, min(ih - 8, normCrop.origin.y * ih)),
            width: max(8, min(iw, normCrop.size.width * iw)),
            height: max(8, min(ih, normCrop.size.height * ih))
        ).integral

        let cw = cropped.width
        let ch = cropped.height
        let colorSpace = CGColorSpaceCreateDeviceRGB()
        guard let ctx = CGContext(
            data: nil,
            width: cw,
            height: ch,
            bitsPerComponent: 8,
            bytesPerRow: 0,
            space: colorSpace,
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ) else {
            return cropped
        }
        ctx.draw(cropped, in: CGRect(x: 0, y: 0, width: cw, height: ch))
        if let inkCropped = inkCG.cropping(to: inkCropRect) {
            ctx.draw(inkCropped, in: CGRect(x: 0, y: 0, width: cw, height: ch))
        }
        return ctx.makeImage() ?? cropped
    }

    static func fingerprint(from blocks: [OCRBlock]) -> Set<String> {
        var tokens = Set<String>()
        for b in blocks {
            for word in b.text.lowercased().split(whereSeparator: { !$0.isLetter && !$0.isNumber }) {
                if word.count >= 3 { tokens.insert(String(word)) }
            }
        }
        return tokens
    }
}

// MARK: - Global Carbon Hotkey Dispatcher

private nonisolated(unsafe) weak var gAppDelegate: AppDelegate?

private func carbonHotKeyHandler(
    nextHandler: EventHandlerCallRef?,
    event: EventRef?,
    userData: UnsafeMutableRawPointer?
) -> OSStatus {
    guard let event else { return noErr }
    var hkID = EventHotKeyID()
    let status = GetEventParameter(
        event,
        EventParamName(kEventParamDirectObject),
        EventParamType(typeEventHotKeyID),
        nil,
        MemoryLayout<EventHotKeyID>.size,
        nil,
        &hkID
    )
    guard status == noErr, hkID.signature == OSType(0x48434D42) else {
        return OSStatus(eventNotHandledErr)
    }
    let id = hkID.id
    Task { @MainActor in
        gAppDelegate?.handleHotKey(id: id)
    }
    return noErr
}

// MARK: - AppDelegate & Native Overlay Controller

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    /// Loopback host the overlay page must be served from to use the native bridge.
    private nonisolated static let trustedHost = "127.0.0.1"
    /// Hosts the overlay WKWebView is allowed to navigate to (exact loopback IPv4 only;
    /// "localhost" is deliberately excluded because it can resolve to other interfaces).
    private nonisolated static let allowedNavigationHosts: Set<String> = ["127.0.0.1"]

    /// Port of the local Honeycomb server: HONEYCOMB_PORT env var, then the last
    /// port written by launch_overlay.sh (UserDefaults), then 8765. Non-numeric
    /// or out-of-range values fall back to 8765 so the value can never change
    /// the host or path of the URLs built from it.
    private nonisolated static let serverPort: Int = {
        let env = ProcessInfo.processInfo.environment["HONEYCOMB_PORT"]
        let saved = UserDefaults(suiteName: "com.honeycomb.lens")?.string(forKey: "HONEYCOMB_PORT")
        let raw = env ?? saved ?? "8765"
        if let port = UInt16(raw.trimmingCharacters(in: .whitespacesAndNewlines)), port > 0 {
            return Int(port)
        }
        return 8765
    }()

    private let serverBase = "http://\(AppDelegate.trustedHost):\(AppDelegate.serverPort)"
    private var statusItem: NSStatusItem?
    private var overlayWindow: OverlayWindow?
    private var webView: WKWebView?
    private var activeScreen: NSScreen?

    private var hitRegions: [HitRect] = []
    private var captureAllMouse = false
    private var hitTimer: Timer?
    private var watchTimer: Timer?
    private var watchEnabled = false
    private var lastWatchFingerprint: Set<String> = []
    private var watchBusy = false

    private var hotKeyRefs: [EventHotKeyRef?] = []
    private var didAutoScan = false

    /// Display the most recent full-screen snapshot came from. Autopilot coordinates are
    /// normalized to that snapshot, so actions must map onto the same display.
    private var lastCaptureDisplayID: CGDirectDisplayID?
    /// True while a user-requested capture is running; watch mode skips ticks meanwhile.
    private var captureInFlight = false
    /// Earliest time watch mode may trigger another automatic upload.
    private var watchCooldownUntil = Date.distantPast
    /// Briefly true after posting synthetic events so the hit-test timer can't re-enable
    /// mouse capture before the window server delivers them to the target app.
    private var suppressHitTest = false
    /// Scroll consent granted by the user for this app session (clicks always ask).
    private var autopilotScrollAllowed = false
    private var lastNativeActionAt = Date.distantPast
    private var actionPromptOpen = false
    private var reloadAttempts = 0
    private var reloadTask: Task<Void, Never>?
    /// Monotonic epoch for native work. Bumped on clear/stop/reload/screen change so that
    /// in-flight captures, uploads, watch ticks and OS input actions become no-ops.
    private var sessionEpoch: UInt64 = 0
    /// Capture generation for the active session. Bumped on clear/cancel, on a superseding
    /// capture request, and on a display switch. Every region_ready/snapshot_ready payload
    /// carries the generation it was produced under so the web client can drop stale results.
    private var captureGeneration: UInt64 = 0
    /// Display the overlay is currently attached to; identity of the active capture session.
    private var activeDisplayID: CGDirectDisplayID?
    /// Epoch owned by the JS page. Echoed back on every event so the page can drop
    /// responses that were produced before its last clear/stop.
    private var clientEpoch = 0
    /// True only while the page's autopilot is running; gates synthetic OS input.
    private var autopilotActive = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        gAppDelegate = self
        NSApp.setActivationPolicy(.accessory)
        setupMenuBar()
        setupOverlayWindow()
        registerGlobalHotKeys()
        startHitTestTimer()
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleScreenParametersChanged),
            name: NSApplication.didChangeScreenParametersNotification,
            object: nil
        )
    }

    func applicationWillTerminate(_ notification: Notification) {
        resetInteractiveState()
        hitTimer?.invalidate()
        hitTimer = nil
        watchTimer?.invalidate()
        watchTimer = nil
        reloadTask?.cancel()
        reloadTask = nil
        for ref in hotKeyRefs {
            if let ref { UnregisterEventHotKey(ref) }
        }
        hotKeyRefs.removeAll()
        webView?.configuration.userContentController.removeScriptMessageHandler(forName: "honeycomb")
    }

    /// Re-fits the overlay when displays are added/removed or resolution/scale changes.
    @objc private func handleScreenParametersChanged() {
        // Coordinates from any previous snapshot no longer refer to the same geometry.
        invalidatePendingWork()
        lastCaptureDisplayID = nil
        hitRegions = []
        captureAllMouse = false
        autopilotActive = false
        overlayWindow?.ignoresMouseEvents = true
        let target = currentMouseScreen()
        activeScreen = target
        activeDisplayID = ScreenReader.displayID(for: target)
        overlayWindow?.setFrame(target.frame, display: true)
        webView?.frame = CGRect(origin: .zero, size: target.frame.size)
        sendToJS([
            "type": "screen_resized",
            "width": Double(target.frame.width),
            "height": Double(target.frame.height),
            "scale": Double(target.backingScaleFactor),
        ])
    }

    // MARK: Menu Bar

    private func setupMenuBar() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.title = "⬡ Honeycomb"
        let menu = NSMenu()
        // Labels mirror the P0 Lens dock (docs/HONEYCOMB_INTELLIGENT_CANVAS.md). Each item
        // emits the existing bridge event type so the web overlay can route it through the
        // shared action dispatcher. Shortcuts stay visible in the titles; the global Carbon
        // hotkeys below own the actual key bindings.
        menu.addItem(withTitle: "Circle to explain · ⌘⇧L", action: #selector(menuLasso), keyEquivalent: "")
        menu.addItem(withTitle: "Explain screen · ⌘⇧H", action: #selector(menuScan), keyEquivalent: "")
        menu.addItem(withTitle: "Draw · ⌘⇧P", action: #selector(menuPaint), keyEquivalent: "")
        menu.addItem(withTitle: "Guided tour · ⌘⇧A", action: #selector(menuAutopilot), keyEquivalent: "")
        menu.addItem(withTitle: "Watch for changes", action: #selector(menuWatch), keyEquivalent: "")
        menu.addItem(NSMenuItem.separator())
        menu.addItem(withTitle: "Clear all · ⌘⇧X", action: #selector(menuClear), keyEquivalent: "")
        menu.addItem(withTitle: "Enable OS Computer-Use (Accessibility…)", action: #selector(menuRequestAX), keyEquivalent: "")
        menu.addItem(withTitle: "Open Web Screen-Swarm Studio", action: #selector(menuOpenWebStudio), keyEquivalent: "")
        menu.addItem(NSMenuItem.separator())
        menu.addItem(withTitle: "Quit Honeycomb Lens", action: #selector(menuQuit), keyEquivalent: "q")
        for mi in menu.items { mi.target = self }
        item.menu = menu
        statusItem = item
    }

    @objc private func menuScan() { alignToMouseScreen(); sendToJS(["type": "scan"]) }
    @objc private func menuAutopilot() { alignToMouseScreen(); sendToJS(["type": "autopilot"]) }
    @objc private func menuLasso() { alignToMouseScreen(); sendToJS(["type": "lasso"]) }
    @objc private func menuPaint() { alignToMouseScreen(); sendToJS(["type": "paint"]) }
    @objc private func menuWatch() { sendToJS(["type": "watch_toggle"]) }
    @objc private func menuClear() {
        // Cancel native work immediately; don't rely on the page being alive to stop it.
        resetInteractiveState()
        sendToJS(["type": "clear"])
    }
    @objc private func menuOpenWebStudio() {
        if let url = URL(string: "\(serverBase)/screen") {
            NSWorkspace.shared.open(url)
        }
    }
    @objc private func menuRequestAX() {
        let key = "AXTrustedCheckOptionPrompt" as CFString
        let opts = [key: kCFBooleanTrue!] as CFDictionary
        _ = AXIsProcessTrustedWithOptions(opts)
        // Synthetic CGEvent posting is gated by PostEvent access, not just AX trust.
        _ = CGRequestPostEventAccess()
        sendNativeStatus()
    }

    private func sendNativeStatus() {
        let ax = AXIsProcessTrusted()
        let post = CGPreflightPostEventAccess()
        sendToJS([
            "type": "native_status",
            "ax_trusted": ax && post,
            "ax_accessibility": ax,
            "post_event_access": post,
            "screen_recording": CGPreflightScreenCaptureAccess(),
        ])
    }
    @objc private func menuQuit() {
        NSApp.terminate(nil)
    }

    // MARK: Global Carbon Hotkeys

    private func registerGlobalHotKeys() {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), carbonHotKeyHandler, 1, &spec, nil, nil)
        let mods = UInt32(cmdKey | shiftKey)
        let bindings: [(UInt32, UInt32)] = [
            (1, UInt32(kVK_ANSI_H)), // ⌘⇧H Scan
            (2, UInt32(kVK_ANSI_L)), // ⌘⇧L Lasso
            (3, UInt32(kVK_ANSI_P)), // ⌘⇧P Paint
            (4, UInt32(kVK_ANSI_X)), // ⌘⇧X Clear
            (5, UInt32(kVK_ANSI_A)), // ⌘⇧A Autopilot
        ]
        for (id, keyCode) in bindings {
            var ref: EventHotKeyRef?
            let hkID = EventHotKeyID(signature: OSType(0x48434D42), id: id)
            if RegisterEventHotKey(keyCode, mods, hkID, GetApplicationEventTarget(), 0, &ref) == noErr {
                hotKeyRefs.append(ref)
            }
        }
    }

    func handleHotKey(id: UInt32) {
        switch id {
        case 1: menuScan()
        case 2: menuLasso()
        case 3: menuPaint()
        case 4: menuClear()
        case 5: menuAutopilot()
        default: break
        }
    }

    // MARK: Overlay Window & WKWebView

    private func currentMouseScreen() -> NSScreen {
        let screens = NSScreen.screens
        if let raw = ProcessInfo.processInfo.environment["HONEYCOMB_SCREEN"]?.trimmingCharacters(in: .whitespacesAndNewlines),
           !raw.isEmpty {
            if let idx = Int(raw), idx >= 0, idx < screens.count {
                return screens[idx]
            }
            if raw.lowercased() == "main", let main = NSScreen.main {
                return main
            }
            if let matched = screens.first(where: { $0.localizedName.localizedCaseInsensitiveContains(raw) }) {
                return matched
            }
        }
        let loc = NSEvent.mouseLocation
        return screens.first(where: { NSMouseInRect(loc, $0.frame, false) }) ?? NSScreen.main ?? screens[0]
    }

    private func alignToMouseScreen() {
        let target = currentMouseScreen()
        let targetID = ScreenReader.displayID(for: target)
        if activeDisplayID != targetID {
            // Display switch: start a new capture generation and forget snapshot identity
            // so results captured on the previous display can never be applied here.
            activeDisplayID = targetID
            captureGeneration &+= 1
            lastCaptureDisplayID = nil
        }
        if activeScreen != target, let win = overlayWindow {
            activeScreen = target
            win.setFrame(target.frame, display: true)
        }
    }

    private func setupOverlayWindow() {
        let screen = currentMouseScreen()
        activeScreen = screen
        activeDisplayID = ScreenReader.displayID(for: screen)

        let win = OverlayWindow(
            contentRect: screen.frame,
            styleMask: [.borderless],
            backing: .buffered,
            defer: false
        )
        win.isOpaque = false
        win.backgroundColor = .clear
        win.hasShadow = false
        // Above the macOS menu bar and Dock so Lens UI is never hidden behind them;
        // click-through outside hit regions keeps the menu bar / Dock usable.
        win.level = .screenSaver
        win.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        // Keep .readOnly so QuickTime / Loom / OBS demo recordings capture our painted overlay!
        win.sharingType = .readOnly
        win.ignoresMouseEvents = true

        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "honeycomb")
        let wv = WKWebView(frame: CGRect(origin: .zero, size: screen.frame.size), configuration: cfg)
        wv.autoresizingMask = [.width, .height]
        wv.navigationDelegate = self
        wv.setValue(false, forKey: "drawsBackground")

        win.contentView = wv
        win.orderFrontRegardless()

        overlayWindow = win
        webView = wv

        if let url = URL(string: "\(serverBase)/overlay") {
            wv.load(URLRequest(url: url))
        }
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        // A new document invalidates everything the previous page asked for.
        reloadTask?.cancel()
        reloadTask = nil
        resetInteractiveState()
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        reloadTask?.cancel()
        reloadTask = nil
        reloadAttempts = 0
        // A freshly loaded page starts with watch off and no hit regions; make the native
        // side match so a reload can never leave background screen capture running or the
        // whole screen swallowing clicks while the UI shows nothing.
        resetInteractiveState()
        sendNativeStatus()
        if !didAutoScan && ProcessInfo.processInfo.environment["HONEYCOMB_AUTOSCAN"] == "1" {
            didAutoScan = true
            let epoch = sessionEpoch
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .milliseconds(1200))
                guard let self, self.sessionEpoch == epoch, self.webView != nil else { return }
                self.sendToJS(["type": "scan"])
            }
        }
    }

    private func isCancelledNavigationError(_ error: Error) -> Bool {
        let ns = error as NSError
        if ns.domain == NSURLErrorDomain && ns.code == NSURLErrorCancelled { return true }
        if ns.domain == "WebKitErrorDomain" && ns.code == 102 { return true } // frame load interrupted
        return false
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        if isCancelledNavigationError(error) { return }
        recoverWebView(reason: "navigation failed")
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if isCancelledNavigationError(error) { return }
        recoverWebView(reason: "server unreachable")
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        recoverWebView(reason: "web content process terminated")
    }

    /// Drops every capture-affecting native state the page had requested.
    private func resetInteractiveState() {
        invalidatePendingWork()
        captureAllMouse = false
        autopilotActive = false
        hitRegions = []
        suppressHitTest = false
        setWatchMode(enabled: false)
        overlayWindow?.ignoresMouseEvents = true
    }

    /// Bumps the epoch and capture generation so every in-flight async capture/action
    /// observes a stale epoch/generation and discards its result.
    private func invalidatePendingWork() {
        sessionEpoch &+= 1
        captureGeneration &+= 1
        suppressHitTest = false
    }

    /// Starts a new capture generation for a superseding capture request.
    private func nextCaptureGeneration() -> UInt64 {
        captureGeneration &+= 1
        return captureGeneration
    }

    /// Normalized (0..1, top-left origin) pointer position on `screen`, if on that display.
    private func normalizedPointer(on screen: NSScreen) -> CGPoint? {
        let frame = screen.frame
        guard frame.width > 0, frame.height > 0 else { return nil }
        let loc = NSEvent.mouseLocation
        let x = (loc.x - frame.origin.x) / frame.width
        let y = (frame.maxY - loc.y) / frame.height
        guard x.isFinite, y.isFinite, (0.0...1.0).contains(x), (0.0...1.0).contains(y) else { return nil }
        return CGPoint(x: x, y: y)
    }

    /// Fails safe (click-through, no watch) and retries loading the overlay with backoff.
    private func recoverWebView(reason: String) {
        NSLog("Honeycomb: overlay page unavailable (%@); resetting to click-through", reason)
        resetInteractiveState()
        reloadTask?.cancel()
        reloadTask = nil
        guard reloadAttempts < 6 else { return }
        reloadAttempts += 1
        let attempt = reloadAttempts
        let delayMs = min(30_000, 1_000 * (1 << attempt))
        reloadTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(delayMs))
            guard !Task.isCancelled, let self, self.reloadAttempts == attempt,
                  let wv = self.webView, let url = URL(string: "\(self.serverBase)/overlay") else { return }
            wv.load(URLRequest(url: url))
        }
    }

    /// Only lets the overlay load pages from the local Honeycomb server (loopback host and
    /// the configured port). Every other navigation (external links, redirects, injected
    /// location changes, window.open) is cancelled, so remote content never runs inside
    /// the privileged overlay web view.
    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void
    ) {
        guard let frame = navigationAction.targetFrame, frame.isMainFrame else {
            decisionHandler(.cancel)
            return
        }
        decisionHandler(Self.isAllowedNavigation(navigationAction.request.url) ? .allow : .cancel)
    }

    private nonisolated static func isAllowedNavigation(_ url: URL?) -> Bool {
        guard let url,
              let scheme = url.scheme?.lowercased(),
              scheme == "http",
              url.user == nil, url.password == nil,
              let host = url.host?.lowercased(),
              allowedNavigationHosts.contains(host),
              let port = url.port, port == serverPort else {
            return false
        }
        return true
    }

    /// True only when the message comes from the main frame of a page served by the local
    /// Honeycomb server (127.0.0.1 on the configured port), checking both the web view's
    /// top-level URL and the origin of the frame that posted it.
    private static func isTrustedMessage(_ message: WKScriptMessage) -> Bool {
        guard message.frameInfo.isMainFrame,
              let pageURL = message.webView?.url,
              pageURL.scheme?.lowercased() == "http",
              pageURL.user == nil, pageURL.password == nil,
              pageURL.host?.lowercased() == trustedHost,
              pageURL.port == serverPort else { return false }
        let origin = message.frameInfo.securityOrigin
        return origin.protocol.lowercased() == "http"
            && origin.host.lowercased() == trustedHost
            && origin.port == serverPort
    }

    // MARK: 33Hz Smart Click-Through Hit-Testing

    private func startHitTestTimer() {
        hitTimer = Timer.scheduledTimer(withTimeInterval: 0.03, repeats: true) { [weak self] _ in
            Task { @MainActor in
                self?.updateMousePassThrough()
            }
        }
    }

    private func updateMousePassThrough() {
        guard let win = overlayWindow else { return }
        if suppressHitTest {
            if !win.ignoresMouseEvents { win.ignoresMouseEvents = true }
            return
        }
        if captureAllMouse {
            if win.ignoresMouseEvents {
                win.ignoresMouseEvents = false
                win.makeKeyAndOrderFront(nil)
                NSApp.activate(ignoringOtherApps: true)
            }
            return
        }
        let mouse = NSEvent.mouseLocation
        let frame = win.frame
        guard NSMouseInRect(mouse, frame, false) else {
            if !win.ignoresMouseEvents { win.ignoresMouseEvents = true }
            return
        }
        let webX = Double(mouse.x - frame.origin.x)
        let webY = Double(frame.height - (mouse.y - frame.origin.y))
        let inside = hitRegions.contains { r in
            webX >= r.x && webX <= (r.x + r.w) && webY >= r.y && webY <= (r.y + r.h)
        }
        if win.ignoresMouseEvents == inside {
            win.ignoresMouseEvents = !inside
            if inside {
                win.makeKey()
            }
        }
    }

    // MARK: WKScriptMessageHandler Bridge

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any],
              let type = body["type"] as? String else { return }

        // Every bridge message can drive native capabilities (screen capture, synthetic
        // input, mouse capture), so drop anything not from the local overlay page.
        guard Self.isTrustedMessage(message) else {
            NSLog("Honeycomb: rejected bridge message '%@' from untrusted origin %@",
                  type, message.webView?.url?.absoluteString ?? "<nil>")
            return
        }

        if let ce = Self.finite(body["client_epoch"]), ce >= 0, ce < 1_000_000_000 {
            clientEpoch = Int(ce)
        }

        switch type {
        case "cancelPending":
            autopilotActive = false
            invalidatePendingWork()
            overlayWindow?.ignoresMouseEvents = true

        case "autopilotState":
            autopilotActive = (body["active"] as? Bool) ?? false
            if !autopilotActive { invalidatePendingWork() }

        case "hitRegions":
            captureAllMouse = (body["captureAll"] as? Bool) ?? false
            var nextRects: [HitRect] = []
            if let arr = body["rects"] as? [[String: Any]] {
                for r in arr.prefix(256) {
                    if let x = Self.finite(r["x"]), let y = Self.finite(r["y"]),
                       let w = Self.finite(r["w"]), let h = Self.finite(r["h"]), w > 0, h > 0 {
                        nextRects.append(HitRect(x: x, y: y, w: w, h: h))
                    }
                }
            }
            hitRegions = nextRects
            updateMousePassThrough()

        case "captureScreen":
            let prompt = Self.capped(body["prompt"] as? String, 2000)
            let purpose = (body["purpose"] as? String) == "autopilot" ? "autopilot" : "scan"
            let requestID = Self.capped(body["request_id"] as? String, 64)
            guard !captureInFlight else {
                if !requestID.isEmpty {
                    sendToJS(["type": "error", "message": "Capture already in progress", "request_id": requestID])
                }
                return
            }
            alignToMouseScreen()
            captureInFlight = true
            let generation = nextCaptureGeneration()
            Task {
                await self.captureAndUploadFullScreen(
                    prompt: prompt,
                    purpose: purpose,
                    requestID: requestID,
                    generation: generation
                )
            }

        case "captureRegion":
            let requestID = Self.capped(body["request_id"] as? String, 64)
            guard let cropDict = body["crop"] as? [String: Any],
                  let rect = Self.normalizedCrop(cropDict) else {
                sendToJS(["type": "error", "message": "Invalid region", "request_id": requestID])
                return
            }
            guard !captureInFlight else {
                if !requestID.isEmpty {
                    sendToJS(["type": "error", "message": "Capture already in progress", "request_id": requestID])
                }
                return
            }
            var inkDataURL = (body["inkDataURL"] as? String) ?? ""
            // Only accept a PNG data URL of sane size for the user's ink layer.
            if !inkDataURL.hasPrefix("data:image/png;base64,") || inkDataURL.utf8.count > 48 * 1024 * 1024 {
                inkDataURL = ""
            }
            let hasUserInk = (body["hasUserInk"] as? Bool) ?? false
            let prompt = Self.capped(body["prompt"] as? String, 2000)
            alignToMouseScreen()
            captureInFlight = true
            let generation = nextCaptureGeneration()
            Task {
                await self.captureAndSendRegion(
                    normCrop: rect,
                    inkDataURL: inkDataURL,
                    hasUserInk: hasUserInk,
                    prompt: prompt,
                    requestID: requestID,
                    generation: generation
                )
            }

        case "setWatch":
            let enabled = (body["enabled"] as? Bool) ?? false
            setWatchMode(enabled: enabled)

        case "performAction":
            let action = (body["action"] as? String) ?? ""
            let requestID = Self.capped(body["request_id"] as? String, 64)
            guard ["scroll_down", "scroll_up", "click_target"].contains(action),
                  let nx = Self.finite(body["x"]), let ny = Self.finite(body["y"]),
                  (0.0...1.0).contains(nx), (0.0...1.0).contains(ny) else {
                sendToJS(["type": "action_result", "ok": false, "reason": "invalid action", "request_id": requestID])
                return
            }
            let rawDy = Self.finite(body["scroll_dy"]) ?? 6
            let dy = Int(max(-40, min(40, rawDy)).rounded())
            let label = Self.capped(body["target_term"] as? String, 120)
            let narration = Self.capped(body["narration"] as? String, 240)
            guard autopilotActive else {
                sendToJS(["type": "action_result", "ok": false, "reason": "not active", "action": action, "request_id": requestID])
                return
            }
            let epoch = sessionEpoch
            Task { @MainActor [weak self] in
                guard let self else { return }
                guard self.sessionEpoch == epoch, self.autopilotActive else {
                    self.sendToJS(["type": "action_result", "ok": false, "reason": "cancelled", "action": action, "request_id": requestID])
                    return
                }
                self.performComputerUseAction(
                    action: action, nx: nx, ny: ny, scrollDy: dy,
                    label: label, narration: narration, requestID: requestID
                )
            }

        default:
            break
        }
    }

    private static func finite(_ value: Any?) -> Double? {
        guard let n = value as? NSNumber else { return nil }
        // Booleans bridge to NSNumber too; never treat true/false as a coordinate.
        if CFGetTypeID(n) == CFBooleanGetTypeID() { return nil }
        let d = n.doubleValue
        return d.isFinite ? d : nil
    }

    private static func capped(_ s: String?, _ maxLen: Int) -> String {
        guard let s else { return "" }
        return s.count > maxLen ? String(s.prefix(maxLen)) : s
    }

    /// Validates a 0..1 normalized crop from JS and clamps it inside the display.
    private static func normalizedCrop(_ d: [String: Any]) -> CGRect? {
        guard let x = finite(d["x"]), let y = finite(d["y"]),
              let w = finite(d["w"]), let h = finite(d["h"]), w > 0, h > 0 else { return nil }
        let x0 = min(max(0, x), 1), y0 = min(max(0, y), 1)
        let x1 = min(max(0, x + w), 1), y1 = min(max(0, y + h), 1)
        guard x1 - x0 >= 0.005, y1 - y0 >= 0.005 else { return nil }
        return CGRect(x: x0, y: y0, width: x1 - x0, height: y1 - y0)
    }

    // MARK: Native Screen Capture + Upload

    /// True while `epoch`/`generation` still identify the active capture session. A clear,
    /// cancel, reload, display switch or superseding request invalidates both.
    private func isCurrentCapture(epoch: UInt64, generation: UInt64) -> Bool {
        epoch == sessionEpoch && generation == captureGeneration
    }

    /// Caller must have set `captureInFlight = true` and bumped the capture generation.
    private func captureAndUploadFullScreen(prompt: String, purpose: String, requestID: String, generation: UInt64) async {
        let epoch = sessionEpoch
        defer { captureInFlight = false }
        // A clear/cancel/display switch between the bridge message and this task must not
        // start a capture at all.
        guard isCurrentCapture(epoch: epoch, generation: generation) else { return }
        guard CGPreflightScreenCaptureAccess() else {
            if !requestID.isEmpty {
                sendToJS([
                    "type": "error",
                    "message": "Screen Recording permission required — System Settings → Privacy & Security → Screen Recording → HoneycombOverlay, then relaunch Lens",
                    "reason": "screen_permission",
                    "request_id": requestID,
                ])
            }
            sendNativeStatus()
            return
        }
        guard let screen = activeScreen ?? NSScreen.main,
              let win = overlayWindow else {
            if !requestID.isEmpty {
                sendToJS(["type": "error", "message": "Overlay display unavailable", "request_id": requestID])
            }
            return
        }
        let dispID = ScreenReader.displayID(for: screen)
        let ownWinID = CGWindowID(win.windowNumber)

        do {
            let capture = try await ScreenReader.captureDisplayWithWindows(displayID: dispID, excludeWindowID: ownWinID)
            guard isCurrentCapture(epoch: epoch, generation: generation) else { return }
            let cgImg = capture.image
            let ocrBlocks = ScreenReader.runVisionOCR(on: cgImg, accurate: false)
            guard isCurrentCapture(epoch: epoch, generation: generation) else { return }
            let freeZones = ScreenReader.detectFreeZones(
                image: cgImg,
                ocrBlocks: ocrBlocks,
                appWindowRects: capture.appWindowRects
            )
            lastWatchFingerprint = ScreenReader.fingerprint(from: ocrBlocks)
            lastCaptureDisplayID = dispID

            guard let (b64, w, h) = ScreenReader.resizeAndEncodeJPEG(image: cgImg) else {
                sendToJS(["type": "error", "message": "JPEG encode failed", "request_id": requestID])
                return
            }

            let snapPayload: [String: Any] = [
                "image_b64": b64,
                "mime": "image/jpeg",
                "width": w,
                "height": h,
                "ocr_blocks": ScreenReader.ocrDicts(ocrBlocks),
                "free_zones": freeZones.map { ["x": $0.x, "y": $0.y, "w": $0.w, "h": $0.h, "label": $0.label, "tier": $0.tier] },
            ]
            let snapID = try await uploadSnapshot(snapPayload)
            guard isCurrentCapture(epoch: epoch, generation: generation) else { return }

            // Local geometry for placement: every full-screen block is authorized for a
            // snapshot, so IDs, rects, and text may all be shared with the overlay.
            var blocksMap: [String: [String: Double]] = [:]
            var occupancy: [CGRect] = []
            for b in ocrBlocks {
                let r = CGRect(x: b.x, y: b.y, width: b.w, height: b.h)
                blocksMap[b.id] = ScreenReader.rectDict(r)
                occupancy.append(r)
            }
            let geometry = ScreenReader.geometryPayload(
                displayID: dispID,
                generation: generation,
                blocks: blocksMap,
                occupancy: occupancy,
                freeZones: freeZones.map { CGRect(x: $0.x, y: $0.y, width: $0.w, height: $0.h) },
                pointer: normalizedPointer(on: screen)
            )
            sendToJS([
                "type": "snapshot_ready",
                "snapshot_id": snapID,
                "prompt": prompt,
                "purpose": purpose,
                "request_id": requestID,
                "ocr_count": ocrBlocks.count,
                "display_id": Int(dispID),
                "generation": Int(generation),
                "geometry": geometry,
                "ocr_blocks": ScreenReader.ocrDicts(ocrBlocks),
            ])
        } catch {
            guard isCurrentCapture(epoch: epoch, generation: generation) else { return }
            sendToJS(["type": "error", "message": "Screen capture failed: \(error.localizedDescription)", "request_id": requestID])
        }
    }

    /// Caller must have set `captureInFlight = true` and bumped the capture generation.
    private func captureAndSendRegion(normCrop: CGRect, inkDataURL: String, hasUserInk: Bool, prompt: String, requestID: String, generation: UInt64) async {
        let epoch = sessionEpoch
        defer { captureInFlight = false }
        guard isCurrentCapture(epoch: epoch, generation: generation) else { return }
        guard CGPreflightScreenCaptureAccess() else {
            if !requestID.isEmpty {
                sendToJS([
                    "type": "error",
                    "message": "Screen Recording permission required — System Settings → Privacy & Security → Screen Recording → HoneycombOverlay, then relaunch Lens",
                    "reason": "screen_permission",
                    "request_id": requestID,
                ])
            }
            sendNativeStatus()
            return
        }
        guard let screen = activeScreen ?? NSScreen.main,
              let win = overlayWindow else {
            if !requestID.isEmpty {
                sendToJS(["type": "error", "message": "Overlay display unavailable", "request_id": requestID])
            }
            return
        }
        let dispID = ScreenReader.displayID(for: screen)
        let ownWinID = CGWindowID(win.windowNumber)

        do {
            let capture = try await ScreenReader.captureDisplayWithWindows(displayID: dispID, excludeWindowID: ownWinID)
            guard isCurrentCapture(epoch: epoch, generation: generation) else { return }
            let cgImg = capture.image
            guard let cropped = ScreenReader.cropAndCompositeInk(
                screenImage: cgImg,
                normCrop: normCrop,
                inkDataURL: inkDataURL
            ) else {
                sendToJS(["type": "error", "message": "Region crop failed", "request_id": requestID])
                return
            }
            // Authorized OCR runs on the selected crop only; its IDs are preserved and its
            // boxes are projected into display-normalized coordinates exactly once.
            let cropBlocks = ScreenReader.runVisionOCR(on: cropped, accurate: true)
            guard isCurrentCapture(epoch: epoch, generation: generation) else { return }
            let projected = ScreenReader.projectBlocks(cropBlocks, fromCrop: normCrop)
            let ocrText = projected.map { $0.text }.joined(separator: " ")

            // Surrounding geometry stays local: full-screen OCR provides rects only for
            // occupancy/blocks (never text) and free zones; no surrounding pixels are sent.
            let screenBlocks = ScreenReader.runVisionOCR(on: cgImg, accurate: false)
            guard isCurrentCapture(epoch: epoch, generation: generation) else { return }
            let freeZones = ScreenReader.detectFreeZones(
                image: cgImg,
                ocrBlocks: screenBlocks,
                appWindowRects: capture.appWindowRects
            )

            guard let (b64, _, _) = ScreenReader.resizeAndEncodeJPEG(image: cropped, maxWidth: 1024, quality: 0.78) else {
                sendToJS(["type": "error", "message": "Region JPEG encode failed", "request_id": requestID])
                return
            }
            guard isCurrentCapture(epoch: epoch, generation: generation) else { return }

            var blocksMap: [String: [String: Double]] = [:]
            var occupancy: [CGRect] = []
            for b in projected {
                let r = CGRect(x: b.x, y: b.y, width: b.w, height: b.h)
                blocksMap[b.id] = ScreenReader.rectDict(r)
                occupancy.append(r)
            }
            for b in screenBlocks {
                let r = CGRect(x: b.x, y: b.y, width: b.w, height: b.h)
                // Surrounding blocks only: skip anything overlapping the authorized crop.
                if r.intersects(normCrop) { continue }
                // Distinct key namespace so surrounding rects can never shadow crop IDs.
                blocksMap["bg_\(b.id)"] = ScreenReader.rectDict(r)
                occupancy.append(r)
            }
            let geometry = ScreenReader.geometryPayload(
                displayID: dispID,
                generation: generation,
                blocks: blocksMap,
                occupancy: occupancy,
                freeZones: freeZones.map { CGRect(x: $0.x, y: $0.y, width: $0.w, height: $0.h) },
                pointer: normalizedPointer(on: screen)
            )
            sendToJS([
                "type": "region_ready",
                "crop_b64": b64,
                "crop_rect": [
                    "x": normCrop.origin.x,
                    "y": normCrop.origin.y,
                    "w": normCrop.size.width,
                    "h": normCrop.size.height,
                ],
                "ocr_text": ocrText,
                "prompt": prompt,
                "has_user_ink": hasUserInk,
                "request_id": requestID,
                "display_id": Int(dispID),
                "generation": Int(generation),
                "geometry": geometry,
                "ocr_blocks": ScreenReader.ocrDicts(projected),
            ])
        } catch {
            guard isCurrentCapture(epoch: epoch, generation: generation) else { return }
            sendToJS(["type": "error", "message": "Region capture failed: \(error.localizedDescription)", "request_id": requestID])
        }
    }

    private func uploadSnapshot(_ payload: [String: Any]) async throws -> String {
        guard let url = URL(string: "\(serverBase)/api/screen-snapshot") else {
            throw NSError(domain: "Honeycomb", code: 2, userInfo: nil)
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: payload)
        let (data, response) = try await URLSession.shared.data(for: req)
        guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            throw NSError(domain: "Honeycomb", code: 3, userInfo: [NSLocalizedDescriptionKey: "Snapshot upload failed"])
        }
        guard let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let snapID = obj["snapshot_id"] as? String else {
            throw NSError(domain: "Honeycomb", code: 3, userInfo: [NSLocalizedDescriptionKey: "Invalid snapshot response"])
        }
        return snapID
    }

    // MARK: Live Watch Mode

    private func setWatchMode(enabled: Bool) {
        watchEnabled = enabled
        watchTimer?.invalidate()
        watchTimer = nil
        if enabled {
            watchTimer = Timer.scheduledTimer(withTimeInterval: 2.5, repeats: true) { [weak self] _ in
                Task { @MainActor in
                    await self?.pollWatchDiff()
                }
            }
        } else {
            lastWatchFingerprint = []
            // Stop any watch capture that is mid-flight.
            sessionEpoch &+= 1
            captureGeneration &+= 1
        }
    }

    private func pollWatchDiff() async {
        guard watchEnabled, !watchBusy, !captureInFlight,
              let screen = activeScreen ?? NSScreen.main, let win = overlayWindow else { return }
        let epoch = sessionEpoch
        watchBusy = true
        captureInFlight = true
        defer {
            watchBusy = false
            captureInFlight = false
        }
        let dispID = ScreenReader.displayID(for: screen)
        let ownWinID = CGWindowID(win.windowNumber)
        do {
            let cgImg = try await ScreenReader.captureDisplayImage(displayID: dispID, excludeWindowID: ownWinID)
            guard watchEnabled, epoch == sessionEpoch else { return }
            let blocks = ScreenReader.runVisionOCR(on: cgImg, accurate: false)
            guard watchEnabled, epoch == sessionEpoch else { return }
            let fp = ScreenReader.fingerprint(from: blocks)
            guard !fp.isEmpty else { return }
            if lastWatchFingerprint.isEmpty {
                lastWatchFingerprint = fp
                return
            }
            let inter = fp.intersection(lastWatchFingerprint).count
            let union = max(1, fp.union(lastWatchFingerprint).count)
            let diff = 1.0 - (Double(inter) / Double(union))
            if diff >= 0.28 {
                guard watchEnabled, epoch == sessionEpoch else { return }
                lastWatchFingerprint = fp
                let generation = nextCaptureGeneration()
                await captureAndUploadFullScreen(prompt: "", purpose: "scan", requestID: "", generation: generation)
            }
        } catch {}
    }

    // MARK: Safe OS Computer-Use Actuator (CGEvent when Accessibility + PostEvent are granted)

    private func performComputerUseAction(action: String, nx: Double, ny: Double, scrollDy: Int, label: String, narration: String, requestID: String) {
        _ = label
        _ = narration
        let axTrusted = AXIsProcessTrusted()
        let postTrusted = CGPreflightPostEventAccess()
        guard axTrusted && postTrusted else {
            sendToJS(["type": "action_result", "ok": false, "reason": "permission denied", "action": action, "request_id": requestID])
            return
        }
        guard autopilotActive,
              let screen = activeScreen ?? NSScreen.main,
              let win = overlayWindow else {
            sendToJS(["type": "action_result", "ok": false, "reason": "not active", "action": action, "request_id": requestID])
            return
        }
        let dispID = ScreenReader.displayID(for: screen)
        // The normalized coordinates come from the most recent snapshot; refuse to click
        // if that snapshot was taken on a different display.
        guard lastCaptureDisplayID == dispID else {
            sendToJS(["type": "action_result", "ok": false, "reason": "stale snapshot", "action": action, "request_id": requestID])
            return
        }
        let bounds = CGDisplayBounds(dispID)
        guard bounds.width > 0, bounds.height > 0 else {
            sendToJS(["type": "action_result", "ok": false, "reason": "display unavailable", "action": action, "request_id": requestID])
            return
        }
        let targetPt = CGPoint(
            x: bounds.origin.x + nx * bounds.size.width,
            y: bounds.origin.y + ny * bounds.size.height
        )
        let epoch = sessionEpoch
        suppressHitTest = true
        win.ignoresMouseEvents = true

        var posted = false
        if action == "scroll_down" || action == "scroll_up" {
            let dy = Int32(action == "scroll_down" ? -abs(max(4, scrollDy)) : abs(max(4, scrollDy)))
            if let move = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: targetPt, mouseButton: .left) {
                move.post(tap: .cghidEventTap)
                posted = true
            }
            if let scroll = CGEvent(scrollWheelEvent2Source: nil, units: .line, wheelCount: 1, wheel1: dy, wheel2: 0, wheel3: 0) {
                scroll.post(tap: .cghidEventTap)
                posted = true
            }
        } else if action == "click_target" {
            if let move = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: targetPt, mouseButton: .left) {
                move.post(tap: .cghidEventTap)
            }
            if let down = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: targetPt, mouseButton: .left),
               let up = CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: targetPt, mouseButton: .left) {
                down.post(tap: .cghidEventTap)
                up.post(tap: .cghidEventTap)
                posted = true
            }
        }
        sendToJS(["type": "action_result", "ok": posted, "reason": posted ? "" : "event creation failed", "action": action, "request_id": requestID])

        Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(150))
            guard let self else { return }
            if self.sessionEpoch == epoch { self.suppressHitTest = false }
            self.updateMousePassThrough()
        }
    }

    // MARK: JS Bridge Helper

    private func sendToJS(_ dict: [String: Any]) {
        guard let wv = webView else { return }
        var payload = dict
        payload["client_epoch"] = clientEpoch
        guard let data = try? JSONSerialization.data(withJSONObject: payload),
              var jsonStr = String(data: data, encoding: .utf8) else { return }
        // Keep the JSON literal safe inside evaluateJavaScript source.
        jsonStr = jsonStr
            .replacingOccurrences(of: "\u{2028}", with: "\\u2028")
            .replacingOccurrences(of: "\u{2029}", with: "\\u2029")
        wv.evaluateJavaScript("window.__hcNativeEvent && window.__hcNativeEvent(\(jsonStr));", completionHandler: nil)
    }
}

// MARK: - Entry Point

@main
enum HoneycombOverlayMain {
    @MainActor
    static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.run()
    }
}
