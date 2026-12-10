// Tabnap.app: one window showing the tabnap daemon's /app page (onboarding, walkthrough, updates, sessions).
// The daemon writes its port and token to ~/.local/state/tabnap/daemon.json; this reads them and loads
// http://127.0.0.1:<port>/app?t=<token>#<page>. tabnap://<page> links (from the daemon) switch pages.
// Build: macos/build.sh (universal, ad-hoc signed) -> src/tabnap/macapp/Tabnap.
import Cocoa
import WebKit

let home = FileManager.default.homeDirectoryForCurrentUser.path
let env = ProcessInfo.processInfo.environment
let stateDir = env["TABNAP_STATE_DIR"] ?? ((env["XDG_STATE_HOME"] ?? home + "/.local/state") + "/tabnap")

func daemonURL(_ page: String) -> URL? {
    guard let data = FileManager.default.contents(atPath: stateDir + "/daemon.json"),
          let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let port = obj["port"] as? Int, let token = obj["token"] as? String,
          let t = token.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) else { return nil }
    return URL(string: "http://127.0.0.1:\(port)/app?t=\(t)#\(page)")
}

func tabnapCLI() -> String {
    let fromPlist = Bundle.main.object(forInfoDictionaryKey: "TabnapCLI") as? String ?? ""
    for p in [fromPlist, home + "/.local/bin/tabnap", "/opt/homebrew/bin/tabnap", "/usr/local/bin/tabnap"]
        where !p.isEmpty && FileManager.default.isExecutableFile(atPath: p) { return p }
    return ""
}

let offlinePage = """
<!doctype html><meta charset=utf-8><style>
:root{color-scheme:light dark}body{font:14px -apple-system;display:grid;place-items:center;height:100vh;margin:0;
background:Canvas;color:CanvasText}div{text-align:center;max-width:380px}p{opacity:.65;line-height:1.5}
button{font:inherit;padding:7px 16px;border-radius:8px;border:0;background:#7d6fd0;color:#fff;cursor:pointer}
</style><div><h2>tabnap isn't running</h2><p>The tabnap background service is stopped.
Start it, or run <code>tabnap start</code> in a terminal.</p>
<button onclick="webkit.messageHandlers.tabnap.postMessage({action:'start'});this.textContent='Starting…'">Start tabnap</button></div>
"""

// tabnap://iterm-cookie: ask iTerm2 for a Python API cookie on the daemon's behalf. macOS asks the user
// once whether "Tabnap" may control iTerm2; a background service can't show that prompt, so asked from the
// daemon the request just fails. Writes "<cookie> <key>" (or "error: ...") to <state>/iterm-cookie.
func fetchITermCookie() {
    var err: NSDictionary?
    let script = NSAppleScript(source: "tell application \"iTerm2\" to request cookie and key for app named \"tabnap\"")
    let out = script?.executeAndReturnError(&err).stringValue
    let text = out ?? "error: \(err?[NSAppleScript.errorNumber] ?? "?") \(err?[NSAppleScript.errorMessage] ?? "unknown")"
    let path = stateDir + "/iterm-cookie"
    let tmp = path + ".tmp"
    FileManager.default.createFile(atPath: tmp, contents: text.data(using: .utf8), attributes: [.posixPermissions: 0o600])
    _ = try? FileManager.default.replaceItemAt(URL(fileURLWithPath: path), withItemAt: URL(fileURLWithPath: tmp))
    if !FileManager.default.fileExists(atPath: path) { try? FileManager.default.moveItem(atPath: tmp, toPath: path) }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    var window: NSWindow!
    var web: WKWebView!
    var page = ""
    var retries = 0
    var cookieOnly = false  // launched just to fetch a cookie: no window, quit after

    func applicationWillFinishLaunching(_ note: Notification) {
        NSAppleEventManager.shared().setEventHandler(self, andSelector: #selector(openURL(_:reply:)),
            forEventClass: AEEventClass(kInternetEventClass), andEventID: AEEventID(kAEGetURL))
    }

    func applicationDidFinishLaunching(_ note: Notification) {
        if cookieOnly {
            fetchITermCookie()
            NSApp.terminate(nil)
            return
        }
        buildMenu()
        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "tabnap")
        config.websiteDataStore = .default()
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 880, height: 640),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.title = "Tabnap"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.isMovableByWindowBackground = true
        window.minSize = NSSize(width: 620, height: 480)
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("TabnapMain")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        load()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }

    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows: Bool) -> Bool {
        window?.makeKeyAndOrderFront(nil)
        return true
    }

    @objc func openURL(_ event: NSAppleEventDescriptor, reply: NSAppleEventDescriptor) {
        guard let s = event.paramDescriptor(forKeyword: keyDirectObject)?.stringValue,
              let url = URL(string: s) else { return }
        if url.host == "iterm-cookie" {
            if web == nil { cookieOnly = true } else { fetchITermCookie() }  // before launch finished: no window
            return
        }
        page = url.host == "home" ? "" : (url.host ?? "")
        if web != nil { load(); window.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true) }
    }

    func load() {
        if let url = daemonURL(page) {
            // Same page, other #fragment: WebKit would only scroll, so set the fragment and reload.
            let bare = { (u: URL?) in u?.absoluteString.components(separatedBy: "#").first }
            if bare(web.url) == bare(url) {
                web.evaluateJavaScript("location.hash = '\(page)'; location.reload()")
                return
            }
            web.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData))
        } else {
            web.loadHTMLString(offlinePage, baseURL: nil)
        }
    }

    func startDaemon() {
        let cli = tabnapCLI()
        guard !cli.isEmpty else { return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: cli)
        p.arguments = ["start"]
        try? p.run()
        retries = 0
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self.load() }
    }

    // The daemon may be restarting (after an update or a settings change): retry for a while.
    func webView(_ webView: WKWebView, didFailProvisionalNavigation nav: WKNavigation!, withError error: Error) {
        if retries < 15 {
            retries += 1
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self.load() }
        } else {
            web.loadHTMLString(offlinePage, baseURL: nil)
        }
    }

    func webView(_ webView: WKWebView, didFinish nav: WKNavigation!) {
        if webView.url?.host == "127.0.0.1" { retries = 0 }
    }

    // Links that leave the daemon open in the browser.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let url = action.request.url, let scheme = url.scheme, ["http", "https"].contains(scheme),
           url.host != "127.0.0.1" {
            NSWorkspace.shared.open(url)
            return decisionHandler(.cancel)
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, createWebViewWith config: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url { NSWorkspace.shared.open(url) }
        return nil
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.runModal()
        completionHandler()
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any], let action = body["action"] as? String else { return }
        switch action {
        case "close": window.performClose(nil)
        case "start": startDaemon()
        default: break
        }
    }

    func buildMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem(); main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About Tabnap", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Hide Tabnap", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(withTitle: "Quit Tabnap", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        let editItem = NSMenuItem(); main.addItem(editItem)
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit
        let viewItem = NSMenuItem(); main.addItem(viewItem)
        let view = NSMenu(title: "View")
        view.addItem(withTitle: "Reload", action: #selector(reload), keyEquivalent: "r")
        viewItem.submenu = view
        let winItem = NSMenuItem(); main.addItem(winItem)
        let win = NSMenu(title: "Window")
        win.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        win.addItem(withTitle: "Minimize", action: #selector(NSWindow.miniaturize(_:)), keyEquivalent: "m")
        winItem.submenu = win
        NSApp.mainMenu = main
    }

    @objc func reload() { retries = 0; load() }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
