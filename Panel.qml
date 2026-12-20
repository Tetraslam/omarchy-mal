import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui

Panel {
  id: root
  moduleName: "tetraslam.mal"
  ipcTarget: "tetraslam.mal"
  manageIpc: false

  readonly property color foreground: bar ? bar.foreground : Color.foreground
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property color track: Style.selectedFillFor(foreground, Color.accent)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  readonly property string username: String(setting("username", ""))
  readonly property string clientId: String(setting("clientId", ""))
  readonly property string historyFile: String(setting("historyFile", "")).replace(/^~/, Quickshell.env("HOME"))
  readonly property string syncCommand: String(setting("syncCommand", ""))
  readonly property int refreshMinutes: Math.max(10, Number(setting("refreshMinutes", 30)))
  readonly property int visibleRows: 6

  readonly property string scriptPath: String(Qt.resolvedUrl("mal_queue.py")).replace("file://", "")

  property var summary: null
  readonly property bool ok: !!summary && summary.ok === true
  readonly property var queue: ok ? summary.queue : []
  readonly property var airing: ok ? summary.airing : []
  readonly property var upNext: queue.length > 0 && queue[0].next > 0 ? queue[0] : null
  readonly property var rest: upNext ? queue.slice(1) : queue
  property bool showAll: false
  readonly property var listed: showAll ? rest : rest.slice(0, visibleRows)

  // Cursor over [up next, listed rows...].
  property int cursor: -1
  readonly property int cursorCount: (upNext ? 1 : 0) + listed.length
  // Shows whose +1 is in flight, and a line of feedback after it lands.
  property var pending: ({})
  property string toast: ""

  property double nowMs: Date.now()

  function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)) }
  function showColor(show) { return show && show.color ? show.color : root.foreground }
  function coverSource(show) {
    if (!show || !show.cover) return ""
    return show.cover.indexOf("/") === 0 ? "file://" + show.cover : show.cover
  }

  function progressText(show) {
    if (!show) return ""
    if (show.next === 0) return "All " + show.watched + " watched · + marks it completed"
    var text = "Episode " + show.next + (show.total ? " of " + show.total : "")
    if (show.behind > 1) text += " · " + show.behind + " to go"
    else if (show.total && show.total - show.watched > 1) text += " · " + (show.total - show.watched) + " left"
    return text
  }

  function countdown(seconds) {
    if (seconds <= 0) return "out now"
    var minutes = Math.floor(seconds / 60)
    var hours = Math.floor(minutes / 60)
    var days = Math.floor(hours / 24)
    if (days > 0) return "in " + days + "d " + (hours % 24) + "h"
    if (hours > 0) return "in " + hours + "h " + (minutes % 60) + "m"
    return "in " + Math.max(1, minutes) + "m"
  }

  function airingText(show) {
    if (!show || !show.airing) return ""
    var left = show.airing.at - nowMs / 1000
    return "Episode " + show.airing.episode + " " + countdown(left)
  }

  // The next episode of something on your watching list within a day.
  readonly property var soonest: {
    for (var i = 0; i < airing.length; i++) {
      var s = airing[i]
      if (s.list === "watching" && s.airing.at - nowMs / 1000 < 86400) return s
    }
    return null
  }

  function barText() {
    if (!ok) return ""
    if (soonest) {
      var left = Math.max(0, soonest.airing.at - nowMs / 1000)
      var m = Math.floor(left / 60)
      return m >= 60 ? Math.floor(m / 60) + "h" + String(m % 60).padStart(2, "0") : m + "m"
    }
    return ""
  }

  function barTooltip() {
    if (!summary) return "Anime"
    if (!ok) return summary.error || "Anime"
    var parts = []
    if (soonest) parts.push(soonest.title + " · " + airingText(soonest))
    if (upNext) parts.push("Up next: " + upNext.title + " " + upNext.next)
    return parts.join("  ·  ") || (queue.length + " watching")
  }

  function heroMeta() {
    if (!summary) return "Loading"
    if (!ok) return "Unavailable"
    var parts = [queue.length + " watching"]
    if (airing.length > 0) parts.push(airing.length + " airing")
    return parts.join(" · ")
  }

  // ---------------------------------------------------------------- actions

  function watch(show) {
    if (!show) return
    // Jellyfin when that's where you last watched it, otherwise Crunchyroll.
    if (show.watchOn === "jellyfin" && show.jellyfin) {
      Quickshell.execDetached(["xdg-open", show.jellyfin])
      close()
      return
    }
    var url = show.crunchyroll || show.malUrl
    if (show.crunchyroll && summary.crunchyrollPwa)
      Quickshell.execDetached(["firefoxpwa", "site", "launch", summary.crunchyrollPwa, "--url", url])
    else
      Quickshell.execDetached(["xdg-open", url])
    close()
  }

  function openMal(show) {
    Quickshell.execDetached(["xdg-open", show ? show.malUrl : "https://myanimelist.net/animelist/" + username])
    close()
  }

  function increment(show) {
    if (!show || !summary.canWrite || pending[show.id]) return
    var next = Object.assign({}, pending)
    next[show.id] = true
    pending = next
    incrementer.show = show
    incrementer.command = ["python3", "-I", scriptPath, "--increment", String(show.id)]
    incrementer.running = true
  }

  function sync() {
    if (syncCommand === "") return
    Quickshell.execDetached(["omarchy-launch-floating-terminal-with-presentation", syncCommand])
    close()
  }

  function cursorShow() {
    if (cursor < 0) return null
    if (upNext) return cursor === 0 ? upNext : listed[cursor - 1] || null
    return listed[cursor] || null
  }

  // ---------------------------------------------------------------- data

  function refresh(maxAge, notify) {
    if (collector.running || username === "") {
      if (username === "") summary = { ok: false, error: "Set your MyAnimeList username in the widget settings." }
      return
    }
    var command = ["python3", "-I", scriptPath, "--username", username, "--max-age", String(maxAge)]
    if (clientId !== "") command.push("--client-id", clientId)
    if (historyFile !== "") command.push("--history", historyFile)
    if (notify) command.push("--notify")
    collector.command = command
    collector.running = true
  }

  Process {
    id: collector
    stdout: StdioCollector {
      onStreamFinished: {
        try { root.summary = JSON.parse(text) }
        catch (error) { root.summary = { ok: false, error: "Couldn't read the MyAnimeList summary." } }
      }
    }
    stderr: StdioCollector {
      onStreamFinished: if (text.trim() !== "") console.warn("mal", text.trim())
    }
  }

  Process {
    id: incrementer
    property var show: null
    stdout: StdioCollector {
      onStreamFinished: {
        var result = null
        try { result = JSON.parse(text) } catch (error) {}
        var show = incrementer.show
        var next = Object.assign({}, root.pending)
        if (show) delete next[show.id]
        root.pending = next
        if (result && result.ok) {
          root.toast = result.status === "completed"
            ? "Completed " + show.title + " 🎉"
            : "Marked " + show.title + " episode " + result.watched + " watched"
          root.refresh(0, false)
        } else {
          root.toast = result && result.error ? result.error : "Couldn't update MyAnimeList."
        }
        toastTimer.restart()
      }
    }
  }

  Timer {
    id: toastTimer
    interval: 4000
    onTriggered: root.toast = ""
  }

  // Network once per refreshMinutes (and the new-episode notifications ride
  // along); opening the panel reuses anything younger than five minutes.
  Timer {
    interval: root.refreshMinutes * 60000
    running: true
    repeat: true
    triggeredOnStart: true
    onTriggered: root.refresh(0, true)
  }

  // Countdowns tick while something is close, or while the panel is open.
  Timer {
    interval: root.opened ? 1000 : 30000
    running: root.opened || !!root.soonest
    repeat: true
    onTriggered: root.nowMs = Date.now()
  }

  onOpenedChanged: if (opened) {
    nowMs = Date.now()
    cursor = -1
    showAll = false
    if (panelFlick) panelFlick.contentY = 0
    refresh(300, false)
    Qt.callLater(function() { keyCatcher.forceActiveFocus() })
  }

  IpcHandler {
    target: root.ipcTarget
    function open(): void { root.open() }
    function close(): void { root.close() }
    function toggle(): void { root.toggle() }
    function refresh(): string { root.refresh(0, true); return "ok" }
  }

  // ---------------------------------------------------------------- bar

  implicitWidth: barRow.implicitWidth
  implicitHeight: barRow.implicitHeight

  Row {
    id: barRow
    anchors.fill: parent

    BarIconButton {
      id: button
      bar: root.bar
      iconComponent: Component {
        // The bar stretches its icon item to the canvas; the mark sits at
        // glyph size inside it, like the font icons around it.
        Item {
          Mark {
            anchors.centerIn: parent
            size: Style.bar.iconFont
            tint: button.active ? button.activeColor : button.foreground
          }
        }
      }
      dimmed: !!root.summary && !root.ok
      active: !!root.soonest && root.soonest.airing.at - root.nowMs / 1000 < 3600
      tooltipText: root.barTooltip()
      onPressed: function(buttonCode) {
        if (buttonCode === Qt.RightButton) root.watch(root.upNext)
        else root.toggle()
      }
    }

    WidgetButton {
      visible: text !== "" && !(root.bar && root.bar.vertical)
      bar: root.bar
      text: root.barText()
      horizontalMargin: 2
      fontSize: Style.font.bodySmall
      tooltipText: root.barTooltip()
      onPressed: root.toggle()
    }
  }

  // ---------------------------------------------------------------- panel

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: keyCatcher
    contentWidth: panel.fittedContentWidth(Style.space(420))
    contentHeight: panel.fittedContentHeight(column.implicitHeight, Style.space(820))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent

      onMoveRequested: function(dx, dy) {
        if (dy !== 0 && root.cursorCount > 0)
          root.cursor = root.cursor < 0 ? 0 : root.clamp(root.cursor + dy, 0, root.cursorCount - 1)
      }
      onActivateRequested: root.watch(root.cursorShow() || root.upNext)
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onTextKey: function(t) {
        if (t === "+" || t === "=") root.increment(root.cursorShow() || root.upNext)
        else if (t === "m" || t === "M") root.openMal(root.cursorShow())
        else if (t === "a" || t === "A") root.showAll = !root.showAll
        else if (t === "s" || t === "S") root.sync()
        else if (t === "r" || t === "R") root.refresh(0, true)
      }

      Flickable {
        id: panelFlick
        anchors.fill: parent
        contentWidth: width
        contentHeight: column.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        Column {
          id: column
          width: panelFlick.width
          spacing: Style.space(12)

          PanelHero {
            width: parent.width
            title: "Anime"
            meta: root.heroMeta()
            foreground: root.foreground
            fontFamily: root.fontFamily
            iconComponent: Component { Mark { size: Style.font.display; tint: root.foreground } }
          }

          Text {
            visible: text !== ""
            width: parent.width
            text: !root.summary ? "" : (!root.ok ? String(root.summary.error || "")
              : (root.summary.stale ? "Showing your last list: " + root.summary.stale : ""))
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.WordWrap
          }

          // ---------- Up next ----------
          Rectangle {
            id: featured
            visible: !!root.upNext
            width: parent.width
            implicitHeight: featuredRow.implicitHeight + Style.space(24)
            radius: Style.space(10)
            color: root.alpha(root.showColor(root.upNext), root.cursor === 0 ? 0.24 : 0.14)
            border.width: root.cursor === 0 ? Math.max(1, Style.space(1)) : 0
            border.color: root.alpha(root.showColor(root.upNext), 0.7)

            MouseArea {
              anchors.fill: parent
              cursorShape: Qt.PointingHandCursor
              onClicked: root.watch(root.upNext)
            }

            Row {
              id: featuredRow
              x: Style.space(12)
              y: Style.space(12)
              width: parent.width - Style.space(24)
              spacing: Style.space(14)

              Cover {
                show: root.upNext
                width: Style.space(76)
                height: Style.space(108)
              }

              Column {
                width: featuredRow.width - Style.space(76) - featuredRow.spacing
                spacing: Style.space(6)
                anchors.verticalCenter: parent.verticalCenter

                Text {
                  text: "UP NEXT"
                  color: root.showColor(root.upNext)
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.caption
                  font.bold: true
                  font.letterSpacing: 1
                }

                Text {
                  width: parent.width
                  text: root.upNext ? root.upNext.title : ""
                  color: root.foreground
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.body
                  font.bold: true
                  wrapMode: Text.WordWrap
                  maximumLineCount: 2
                  elide: Text.ElideRight
                }

                Text {
                  width: parent.width
                  text: root.progressText(root.upNext)
                  color: root.dim
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.caption
                }

                Progress {
                  width: parent.width
                  show: root.upNext
                }

                Row {
                  spacing: Style.space(8)
                  topPadding: Style.space(2)

                  Button {
                    text: "▶  Watch"
                    bordered: true
                    foreground: root.foreground
                    fontFamily: root.fontFamily
                    fontSize: Style.font.caption
                    verticalPadding: Style.space(4)
                    onClicked: root.watch(root.upNext)
                  }

                  Button {
                    visible: root.ok && root.summary.canWrite
                    text: root.upNext && root.pending[root.upNext.id] ? "…" : "+1 watched"
                    bordered: true
                    foreground: root.foreground
                    fontFamily: root.fontFamily
                    fontSize: Style.font.caption
                    verticalPadding: Style.space(4)
                    onClicked: root.increment(root.upNext)
                  }
                }
              }
            }
          }

          Text {
            visible: root.toast !== ""
            width: parent.width
            text: root.toast
            color: root.foreground
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            horizontalAlignment: Text.AlignHCenter
          }

          // ---------- Airing ----------
          Column {
            id: airingSection
            visible: root.airing.length > 0
            width: parent.width
            spacing: Style.space(6)

            PanelSectionHeader {
              width: parent.width
              text: "AIRING"
              foreground: root.foreground
              fontFamily: root.fontFamily
            }

            Repeater {
              model: root.airing

              ShowRow {
                required property var modelData
                width: airingSection.width
                show: modelData
                subtitle: root.airingText(modelData) + (modelData.list === "plan_to_watch" ? " · planned" : "")
                highlight: modelData.airing.at - root.nowMs / 1000 < 3600
              }
            }
          }

          // ---------- Continue watching ----------
          Column {
            id: queueSection
            visible: root.listed.length > 0
            width: parent.width
            spacing: Style.space(6)

            PanelSectionHeader {
              width: parent.width
              text: "CONTINUE WATCHING"
              foreground: root.foreground
              fontFamily: root.fontFamily
            }

            Repeater {
              model: root.listed

              ShowRow {
                required property var modelData
                required property int index
                width: queueSection.width
                show: modelData
                subtitle: root.progressText(modelData)
                hasCursor: root.cursor === index + (root.upNext ? 1 : 0)
                incrementable: root.ok && root.summary.canWrite
              }
            }

            Button {
              visible: root.rest.length > root.visibleRows
              width: parent.width
              text: root.showAll ? "Show fewer" : "Show all " + root.queue.length
              foreground: root.dim
              fontFamily: root.fontFamily
              fontSize: Style.font.caption
              verticalPadding: Style.space(4)
              onClicked: root.showAll = !root.showAll
            }
          }

          Row {
            visible: root.ok
            width: parent.width
            spacing: Style.space(8)
            readonly property real cell: (width - spacing) / (root.syncCommand !== "" ? 2 : 1)

            Button {
              visible: root.syncCommand !== ""
              width: parent.cell
              text: "Sync history"
              bordered: true
              foreground: root.foreground
              fontFamily: root.fontFamily
              fontSize: Style.font.bodySmall
              verticalPadding: Style.spacing.controlPaddingY
              onClicked: root.sync()
            }

            Button {
              width: parent.cell
              text: "MyAnimeList"
              bordered: true
              foreground: root.foreground
              fontFamily: root.fontFamily
              fontSize: Style.font.bodySmall
              verticalPadding: Style.spacing.controlPaddingY
              onClicked: root.openMal(null)
            }
          }

          Text {
            width: parent.width
            visible: root.ok
            text: "Enter watch · + episode watched · m MyAnimeList · s sync · a all"
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
          }
        }
      }
    }
  }

  component Cover: Rectangle {
    id: cover
    property var show: null
    radius: Style.space(6)
    color: root.alpha(root.showColor(show), 0.35)
    clip: true

    Image {
      anchors.fill: parent
      source: root.coverSource(cover.show)
      fillMode: Image.PreserveAspectCrop
      asynchronous: true
      smooth: true
      mipmap: true
      sourceSize.width: cover.width * 2
      sourceSize.height: cover.height * 2
    }
  }

  component Progress: Item {
    id: progress
    property var show: null
    implicitHeight: Style.space(4)
    readonly property real total: show && show.total > 0 ? show.total : Math.max(1, show ? show.watched + 1 : 1)

    Rectangle {
      anchors.fill: parent
      radius: height / 2
      color: root.track
    }

    // Aired but unwatched, behind what's watched.
    Rectangle {
      visible: !!progress.show && progress.show.aired > progress.show.watched
      height: parent.height
      radius: height / 2
      width: parent.width * root.clamp(progress.show ? progress.show.aired / progress.total : 0, 0, 1)
      color: root.alpha(root.showColor(progress.show), 0.3)
    }

    Rectangle {
      height: parent.height
      radius: height / 2
      width: parent.width * root.clamp(progress.show ? progress.show.watched / progress.total : 0, 0, 1)
      color: root.showColor(progress.show)
      Behavior on width { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
    }
  }

  component ShowRow: Item {
    id: row
    property var show: null
    property string subtitle: ""
    property bool hasCursor: false
    property bool highlight: false
    property bool incrementable: false

    implicitHeight: Style.space(64)

    Rectangle {
      anchors.fill: parent
      radius: Style.space(8)
      color: row.hasCursor ? root.alpha(root.foreground, 0.12)
        : (rowArea.containsMouse ? root.alpha(root.foreground, 0.07) : root.alpha(root.foreground, 0.03))
      border.width: row.highlight ? Math.max(1, Style.space(1)) : 0
      border.color: root.alpha(root.showColor(row.show), 0.8)
    }

    MouseArea {
      id: rowArea
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: root.watch(row.show)
    }

    Cover {
      id: thumb
      show: row.show
      x: Style.space(8)
      anchors.verticalCenter: parent.verticalCenter
      width: Style.space(36)
      height: Style.space(50)
    }

    Column {
      anchors.left: thumb.right
      anchors.leftMargin: Style.space(12)
      anchors.right: plusButton.visible ? plusButton.left : parent.right
      anchors.rightMargin: Style.space(10)
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(4)

      Text {
        width: parent.width
        text: row.show ? row.show.title : ""
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.bodySmall
        elide: Text.ElideRight
      }

      Text {
        width: parent.width
        text: row.subtitle
        color: row.highlight ? root.showColor(row.show) : root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        elide: Text.ElideRight
      }

      Progress {
        width: parent.width
        show: row.show
        implicitHeight: Style.space(3)
      }
    }

    Rectangle {
      id: plusButton
      visible: row.incrementable && (rowArea.containsMouse || plusArea.containsMouse || row.hasCursor)
      anchors.right: parent.right
      anchors.rightMargin: Style.space(10)
      anchors.verticalCenter: parent.verticalCenter
      width: Style.space(34)
      height: Style.space(26)
      radius: Style.space(6)
      color: plusArea.containsMouse ? root.alpha(root.showColor(row.show), 0.4) : root.alpha(root.foreground, 0.08)

      Text {
        anchors.centerIn: parent
        text: row.show && root.pending[row.show.id] ? "…" : "+1"
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        font.bold: true
      }

      MouseArea {
        id: plusArea
        anchors.fill: parent
        hoverEnabled: true
        onClicked: root.increment(row.show)
      }
    }
  }

  // Crunchyroll's mark (Simple Icons, CC0), drawn in the bar's own color.
  readonly property string markPath: "M2.909 13.436C2.914 7.61 7.642 2.893 13.468 2.898c5.576.005 10.137 4.339 10.51 9.819q.021-.351.022-.706C24.007 5.385 18.64.006 12.012 0S.007 5.36 0 11.988 5.36 23.994 11.988 24q.412 0 .815-.027c-5.526-.338-9.9-4.928-9.894-10.538Zm16.284.155a4.1 4.1 0 0 1-4.095-4.103 4.1 4.1 0 0 1 2.712-3.855 8.95 8.95 0 0 0-4.187-1.037 9.007 9.007 0 1 0 8.997 9.016q-.001-.847-.15-1.651a4.1 4.1 0 0 1-3.278 1.63Z"

  component Mark: Image {
    id: mark
    property real size: 16
    property color tint: root.foreground
    width: size
    height: size
    sourceSize.width: size * 2
    sourceSize.height: size * 2
    source: "data:image/svg+xml;utf8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="'
      + tint.toString() + '" d="' + root.markPath + '"/></svg>')
  }
}
