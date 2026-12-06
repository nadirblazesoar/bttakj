import QtQuick
import Quickshell
import Quickshell.Io

// A finite runner for bin/hodl. SplitParser with an empty delimiter exposes
// bounded chunks instead of retaining an entire stream inside StdioCollector.
// The CLI also caps its producer output and joins an isolated process group;
// this watchdog terminates that group, then uses SIGKILL after a short grace.
Item {
  id: root

  property int timeoutMs: 50000
  property int maxOutputChars: 262144
  property int maxErrorChars: 4096

  // Remain busy through the KILL escalation so a later run cannot overwrite
  // the process-group target of an earlier timed-out run.
  readonly property bool running: _active
  readonly property string output: _output
  readonly property string errorOutput: _errorOutput
  readonly property bool timedOut: _timedOut
  readonly property bool overflowed: _overflowed

  property string _output: ""
  property string _errorOutput: ""
  property bool _timedOut: false
  property bool _overflowed: false
  property bool _terminating: false
  property bool _active: false
  property bool _sawExit: false
  property bool _killEscalated: false
  property int _exitCode: -1
  property int _processGroup: 0

  signal finished(int exitCode, string output, bool timedOut, bool overflowed)

  function start(command) {
    if (_active || !command || command.length === 0) return false
    deadline.stop()
    failedStart.stop()
    _output = ""
    _errorOutput = ""
    _timedOut = false
    _overflowed = false
    _terminating = false
    _active = true
    _sawExit = false
    _killEscalated = false
    _exitCode = -1
    _processGroup = 0
    worker.command = command
    worker.running = true
    deadline.restart()
    return true
  }

  function stop() {
    if (_active) _terminate(false, false)
  }

  function _append(chunk) {
    var text = String(chunk || "")
    var room = Math.max(0, maxOutputChars - _output.length)
    if (text.length <= room) {
      _output += text
      return
    }
    if (room > 0) _output += text.slice(0, room)
    _terminate(false, true)
  }

  function _appendError(chunk) {
    if (_errorOutput.length >= maxErrorChars) return
    var text = String(chunk || "")
    _errorOutput += text.slice(0, maxErrorChars - _errorOutput.length)
  }

  function _terminate(didTimeout, didOverflow) {
    if (!_active || _terminating) return
    _terminating = true
    _timedOut = _timedOut || didTimeout
    _overflowed = _overflowed || didOverflow
    deadline.stop()
    _processGroup = Number(worker.processId) || 0

    // Never call Process.signal() without a real PID. Quickshell maps a zero
    // PID to kill(0), which would signal its own process group during startup.
    if (_processGroup <= 1) {
      worker.running = false
      failedStart.restart()
      return
    }

    if (!groupTerm.running) {
      groupTerm.targetGroup = _processGroup
      groupTerm.command = ["/usr/bin/kill", "-TERM", "--", "-" + String(_processGroup)]
      groupTerm.running = true
    } else {
      worker.signal(15)
    }

    hardKill.targetGroup = _processGroup
    hardKill.restart()
  }

  function _complete(exitCode) {
    if (!_active) return
    deadline.stop()
    failedStart.stop()
    var result = _output
    var didTimeout = _timedOut
    var didOverflow = _overflowed
    _active = false
    _terminating = false
    _processGroup = 0
    root.finished(exitCode, result, didTimeout, didOverflow)
  }

  Process {
    id: worker

    stdout: SplitParser {
      splitMarker: ""
      onRead: function(data) { root._append(data) }
    }

    stderr: SplitParser {
      splitMarker: ""
      onRead: function(data) { root._appendError(data) }
    }

    onStarted: root._processGroup = Number(processId) || 0

    onRunningChanged: {
      // QProcess::FailedToStart has no exited signal in Quickshell 0.3.1.
      // Give a normal exit its event turn, then complete a failed start here.
      if (!running && root._active && !root._sawExit) failedStart.restart()
    }

    onExited: function(exitCode) {
      root._sawExit = true
      root._exitCode = exitCode
      deadline.stop()
      failedStart.stop()
      // Parsers are finalized before Process.exited in Quickshell 0.3.1. A
      // timed-out run completes only after the KILL phase has fired.
      if (root._terminating && !root._killEscalated) return
      hardKill.stop()
      root._complete(exitCode)
    }
  }

  Timer {
    id: deadline
    interval: root.timeoutMs
    repeat: false
    onTriggered: root._terminate(true, false)
  }

  Timer {
    id: failedStart
    interval: 1
    repeat: false
    onTriggered: {
      if (root._active && !worker.running && !root._sawExit)
        root._complete(-1)
    }
  }

  Process {
    id: groupTerm
    property int targetGroup: 0
    onExited: function(exitCode) {
      if (exitCode !== 0 && worker.running
          && Number(worker.processId) === targetGroup)
        worker.signal(15)
    }
  }

  Timer {
    id: hardKill
    property int targetGroup: 0
    interval: 1200
    repeat: false
    onTriggered: {
      root._killEscalated = true
      if (targetGroup > 1 && !groupKill.running) {
        groupKill.targetGroup = targetGroup
        groupKill.command = ["/usr/bin/kill", "-KILL", "--", "-" + String(targetGroup)]
        groupKill.running = true
      }
      if (worker.running && Number(worker.processId) === targetGroup)
        worker.signal(9)
      targetGroup = 0
      if (root._sawExit) root._complete(root._exitCode)
    }
  }

  Process {
    id: groupKill
    property int targetGroup: 0
  }

  Component.onDestruction: {
    deadline.stop()
    var pid = Number(worker.processId) || 0
    if (worker.running && pid > 1) {
      // Process children are destroyed with this component, so use an
      // independent reaper that survives a shell reload long enough to KILL.
      Quickshell.execDetached([
        "/usr/bin/sh", "-c",
        "trap '' TERM INT HUP; /usr/bin/kill -TERM -- -\"$1\" 2>/dev/null; "
          + "/usr/bin/sleep 1.2; /usr/bin/kill -KILL -- -\"$1\" 2>/dev/null",
        "hodl-group-reaper", String(pid)
      ])
      worker.signal(15)
    } else if (worker.running) {
      worker.running = false
    }
  }
}
