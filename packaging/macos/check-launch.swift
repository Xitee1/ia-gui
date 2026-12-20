import CoreGraphics
import Foundation

let app = Process()
app.executableURL = URL(fileURLWithPath: CommandLine.arguments[1])
try app.run()

func hasVisibleWindow() -> Bool {
    let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements],
                                             kCGNullWindowID) as? [[String: Any]] ?? []
    return windows.contains { window in
        window[kCGWindowOwnerPID as String] as? Int32 == app.processIdentifier &&
        window[kCGWindowLayer as String] as? Int == 0
    }
}

let deadline = Date().addingTimeInterval(30)
while Date() < deadline && app.isRunning {
    if hasVisibleWindow() {
        print("The packaged app opened a visible window (PID \(app.processIdentifier)).")
        app.terminate()
        exit(0)
    }
    Thread.sleep(forTimeInterval: 0.25)
}
if app.isRunning { app.terminate() }
fputs("The packaged app did not open a window within 30 seconds.\n", stderr)
exit(1)
