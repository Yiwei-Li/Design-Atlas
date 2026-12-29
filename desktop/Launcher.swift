import AppKit

private struct BackendReply: Decodable {
    let url: URL?
    let error: String?
}

private func readBackendReply(_ handle: FileHandle) -> BackendReply? {
    var message = Data()
    while message.count < 4096 {
        let chunk = handle.availableData
        if chunk.isEmpty { return nil }
        message.append(chunk)
        if let newline = message.firstIndex(of: 10) {
            return try? JSONDecoder().decode(BackendReply.self, from: message[..<newline])
        }
    }
    return nil
}

private final class Launcher: NSObject, NSApplicationDelegate {
    private var backend: Process?
    private var control: FileHandle?
    private var page: URL?
    private var startupError: String?
    private var quitting = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let root = NSMenuItem()
        let actions = NSMenu()
        menu.addItem(root)
        root.submenu = actions
        actions.addItem(withTitle: "Open in Chrome", action: #selector(openInChrome), keyEquivalent: "o").target = self
        actions.addItem(.separator())
        actions.addItem(withTitle: "Quit Design Atlas", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        NSApp.mainMenu = menu
        startBackend()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        openInChrome()
        return false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard backend != nil else { return .terminateNow }
        if !quitting {
            quitting = true
            try? control?.close()
            control = nil
        }
        return .terminateLater
    }

    private func startBackend() {
        let project = Bundle.main.bundleURL.deletingLastPathComponent()
        let child = Process()
        let input = Pipe()
        let output = Pipe()
        child.executableURL = project.appendingPathComponent(".venv/bin/python")
        child.currentDirectoryURL = project
        child.arguments = ["-m", "backend.server", "--desktop"]
        child.standardInput = input
        child.standardOutput = output
        child.standardError = FileHandle.nullDevice
        do {
            try child.run()
        } catch {
            showError("Could not start Python. Run ./setup.sh from the project folder.")
            NSApp.terminate(nil)
            return
        }
        backend = child
        control = input.fileHandleForWriting
        try? input.fileHandleForReading.close()
        try? output.fileHandleForWriting.close()

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let reply = readBackendReply(output.fileHandleForReading)
            DispatchQueue.main.async {
                self?.startupError = reply?.error
                self?.page = reply?.url
                self?.openInChrome()
            }
            child.waitUntilExit()
            let status = child.terminationStatus
            DispatchQueue.main.async {
                self?.backendDidExit(status)
            }
        }
    }

    @objc private func openInChrome() {
        guard !quitting, let page else { return }
        let workspace = NSWorkspace.shared
        guard let chrome = workspace.urlForApplication(withBundleIdentifier: "com.google.Chrome") else {
            showError("Google Chrome is required to open Design Atlas.")
            NSApp.terminate(nil)
            return
        }
        workspace.open([page], withApplicationAt: chrome, configuration: NSWorkspace.OpenConfiguration()) {
            [weak self] _, error in
            guard error != nil else { return }
            DispatchQueue.main.async {
                guard let self, self.backend != nil, !self.quitting else { return }
                self.showError("Could not open the Design Atlas page in Chrome.")
                NSApp.terminate(nil)
            }
        }
    }

    private func backendDidExit(_ status: Int32) {
        backend = nil
        try? control?.close()
        control = nil
        if quitting {
            NSApp.reply(toApplicationShouldTerminate: true)
        } else {
            if status != 0 || page == nil {
                showError(startupError ?? "The local server stopped. See README.md for troubleshooting.")
            }
            NSApp.terminate(nil)
        }
    }

    private func showError(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "Design Atlas"
        alert.informativeText = message
        alert.alertStyle = .warning
        NSApp.activate(ignoringOtherApps: true)
        alert.runModal()
    }
}

let application = NSApplication.shared
private let launcher = Launcher()
application.setActivationPolicy(.regular)
application.delegate = launcher
withExtendedLifetime(launcher) {
    application.run()
}
