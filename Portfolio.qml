import QtQuick
import Quickshell
import Quickshell.Io
import "Model.js" as Model

// The book. One JSON file under ~/.local/share, watched for changes so a
// position added from the terminal (`hodl add ...`) shows up in the panel
// without a reload, and so the CLI and the panel can never disagree about
// what you own.
Item {
  id: root

  readonly property string dataDir: Quickshell.env("HOME") + "/.local/share/omarchy-hodl"
  readonly property string filePath: dataDir + "/positions.json"
  readonly property string cliPath: String(Qt.resolvedUrl("bin/hodl")).replace(/^file:\/\//, "")

  property var positions: []
  property bool loaded: false
  property string lastError: ""
  property bool pendingReload: false
  property string watchPath: ""
  property string activeMutation: ""

  readonly property int count: positions.length
  readonly property bool mutating: writeProc.running

  signal changed()
  signal mutationFinished(string operation, bool succeeded, string message)

  function cliCommand(args) {
    return [cliPath, "--guarded"].concat(args || [])
  }

  function reload() {
    if (readProc.running) {
      pendingReload = true
      return
    }
    readProc.start(cliCommand(["list", "--json"]))
  }

  function rearmWatcher() {
    watchPath = ""
    watcherRearm.restart()
  }

  function apply(raw) {
    var next = []
    try {
      var doc = JSON.parse(String(raw || "{}"))
      var list = doc && Array.isArray(doc.positions) ? doc.positions : []
      for (var i = 0; i < list.length; i++) {
        var entry = Model.normalizePosition(list[i])
        if (entry) {
          // Legacy rows written by hand may have no id; the file path is the
          // only identity we need, so mint one rather than refusing the row.
          if (entry.id === "") entry.id = "p" + i + "-" + entry.date
          next.push(entry)
        }
      }
      lastError = ""
    } catch (e) {
      lastError = "positions.json is not valid JSON"
      loaded = true
      return
    }
    positions = Model.sortPositions(next)
    loaded = true
    root.changed()
  }

  // Writes go through the CLI, never straight to the file. One writer means
  // one place that decides the file's permissions — the book says how much
  // bitcoin you hold, and it is created 0600 in a 0700 directory. The panel
  // picks the change back up through the watcher below.
  function add(dateStr, amount, price, currency, fee, note) {
    if (writeProc.running) {
      lastError = "another position change is still saving"
      return false
    }
    var args = ["add", String(Number(amount)), String(Number(price)), String(dateStr),
                "--currency", String(currency || "usd").toLowerCase()]
    if (Number(fee) > 0) args = args.concat(["--fee", String(Number(fee))])
    if (String(note || "") !== "") args = args.concat(["--note", String(note)])
    activeMutation = "add"
    lastError = ""
    if (writeProc.start(cliCommand(args))) return true
    activeMutation = ""
    lastError = "could not start the position save"
    return false
  }

  function remove(id) {
    if (writeProc.running) {
      lastError = "another position change is still saving"
      return false
    }
    activeMutation = "remove"
    lastError = ""
    if (writeProc.start(cliCommand(["rm", String(id)]))) return true
    activeMutation = ""
    lastError = "could not start the position removal"
    return false
  }

  function totals(price) {
    return Model.portfolioTotals(positions, price)
  }

  GuardedProcess {
    id: writeProc
    timeoutMs: 50000
    maxOutputChars: 4096
    onFinished: function (code, output, timedOut, overflowed) {
      var operation = root.activeMutation
      var succeeded = code === 0 && !timedOut && !overflowed
      var message = ""
      if (!succeeded) {
        message = timedOut || code === 124 ? "position change timed out"
          : overflowed ? "position response is too large" : "could not save position"
        root.lastError = message
      } else {
        root.lastError = ""
        root.rearmWatcher()
        root.reload()
      }
      root.activeMutation = ""
      root.mutationFinished(operation, succeeded, message)
    }
  }

  GuardedProcess {
    id: readProc
    timeoutMs: 12000
    onFinished: function (code, output, timedOut, overflowed) {
      if (code === 0 && !timedOut && !overflowed) root.apply(output)
      else {
        root.lastError = timedOut || code === 124 ? "positions read timed out"
          : overflowed ? "positions response is too large" : "could not read positions"
        root.loaded = true
      }
      if (root.pendingReload) {
        root.pendingReload = false
        Qt.callLater(root.reload)
      }
    }
  }

  // Watch only. Bytes are read by `hodl list --json`, which opens the book
  // O_NONBLOCK/O_NOFOLLOW through a held directory descriptor and caps it.
  FileView {
    id: watcher
    path: root.watchPath
    preload: false
    watchChanges: true
    printErrors: false
    onFileChanged: {
      root.rearmWatcher()
      root.reload()
    }
  }

  Timer {
    id: watcherRearm
    interval: 1
    repeat: false
    onTriggered: {
      root.watchPath = root.filePath
      root.reload()
    }
  }

  Timer {
    interval: 30000
    running: true
    repeat: true
    onTriggered: root.rearmWatcher()
  }

  Component.onCompleted: root.rearmWatcher()
}
