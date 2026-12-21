import QtQuick
import "../components"

// Futuristic Holographic J.A.R.V.I.S. Tab inside Omarchy Dynamic Island (Jarvis tab only).
Page {
  id: page

  property var island
  readonly property var j: island.jarvis
  readonly property color coreColor: !j.alive ? Theme.secondary
    : (j.dropDown || j.state === "listening") ? Theme.green
    : j.state === "thinking" ? "#F59E0B"
    : j.state === "awaiting_confirmation" || j.state === "error" ? Theme.red
    : (j.accentColor || "#29d3ff")

  implicitHeight: body.implicitHeight + 18

  Column {
    id: body
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: parent.top
    anchors.topMargin: 4
    spacing: 10

    // 1. Futuristic Holographic HUD Top Strip
    Item {
      width: parent.width
      height: 22

      Row {
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        spacing: 7

        // Pulsing status beacon
        Rectangle {
          width: 7; height: 7; radius: 4
          anchors.verticalCenter: parent.verticalCenter
          color: page.coreColor
          SequentialAnimation on opacity {
            running: page.shown && page.j.alive && !Theme.reduceMotion
            loops: Animation.Infinite
            NumberAnimation { to: 0.35; duration: 900; easing.type: Easing.InOutSine }
            NumberAnimation { to: 1.0; duration: 900; easing.type: Easing.InOutSine }
          }
        }

        Text {
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: "J.A.R.V.I.S."
          color: "#F0FAFF"
          font.family: Theme.font
          font.pixelSize: 12
          font.weight: Font.Bold
          font.letterSpacing: 1.8
        }

        Rectangle {
          anchors.verticalCenter: parent.verticalCenter
          radius: 6
          height: 18
          width: modeLbl.implicitWidth + 12
          color: Qt.rgba(page.coreColor.r, page.coreColor.g, page.coreColor.b, 0.16)
          border.width: 1
          border.color: Qt.rgba(page.coreColor.r, page.coreColor.g, page.coreColor.b, 0.55)

          Text {
            id: modeLbl
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: !page.j.alive ? "ВЫКЛ"
              : (page.j.dropDown || page.j.state === "listening") ? "СЛУШАЮ"
              : page.j.state === "thinking" ? "ДУМАЮ"
              : page.j.state === "speaking" ? "ОТВЕЧАЮ"
              : page.j.state === "awaiting_confirmation" ? "ДОСТУП"
              : "ОНЛАЙН"
            color: page.coreColor
            font.family: Theme.font
            font.pixelSize: 9
            font.weight: Font.Bold
            font.letterSpacing: 0.8
          }
        }
      }

      // Right wake-word pill badge
      Rectangle {
        visible: page.j.alive
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        radius: 6
        height: 18
        width: wakeTag.implicitWidth + 12
        color: page.j.wakeWord ? Qt.rgba(0.21, 0.94, 0.66, 0.12) : Qt.rgba(1, 1, 1, 0.06)
        border.width: 1
        border.color: page.j.wakeWord ? Qt.rgba(0.21, 0.94, 0.66, 0.45) : Qt.rgba(1, 1, 1, 0.15)

        Text {
          id: wakeTag
          anchors.centerIn: parent
          textFormat: Text.PlainText
          text: page.j.wakeWord ? "«Джарвис»" : "Свободный"
          color: page.j.wakeWord ? Theme.green : Theme.secondary
          font.family: Theme.font
          font.pixelSize: 9
          font.weight: Font.DemiBold
        }
      }
    }

    // 2. Holographic Glass Reactor Chamber with 4 Neon Corner HUD Brackets
    Rectangle {
      id: chamber
      width: parent.width
      height: chamberCol.implicitHeight + 20
      radius: 14
      color: Qt.rgba(0.03, 0.06, 0.11, 0.72)
      border.width: 1
      border.color: Qt.rgba(page.coreColor.r, page.coreColor.g, page.coreColor.b, 0.34)

      // 4 Stark-style corner accent L-brackets
      Rectangle { anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 6; width: 12; height: 1.6; color: page.coreColor; opacity: 0.85 }
      Rectangle { anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 6; width: 1.6; height: 12; color: page.coreColor; opacity: 0.85 }
      Rectangle { anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 6; width: 12; height: 1.6; color: page.coreColor; opacity: 0.85 }
      Rectangle { anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 6; width: 1.6; height: 12; color: page.coreColor; opacity: 0.85 }
      Rectangle { anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 6; width: 12; height: 1.6; color: page.coreColor; opacity: 0.85 }
      Rectangle { anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 6; width: 1.6; height: 12; color: page.coreColor; opacity: 0.85 }
      Rectangle { anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 6; width: 12; height: 1.6; color: page.coreColor; opacity: 0.85 }
      Rectangle { anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 6; width: 1.6; height: 12; color: page.coreColor; opacity: 0.85 }

      Column {
        id: chamberCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.topMargin: 10
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        spacing: 6

        // Reactor centerpiece (click to talk or stop!)
        Item {
          width: parent.width
          height: 112

          JarvisReactor {
            id: reactor
            anchors.centerIn: parent
            width: 110
            height: 110
            alive: page.j.alive
            stateName: page.j.dropDown && page.j.state !== "listening" ? "listening" : page.j.state
            audioLevel: page.j.audioLevel
            coreColor: page.coreColor
          }

          Text {
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: !page.j.alive ? "ВЫКЛ"
              : (page.j.dropDown || page.j.state === "listening") ? "СЛУШАЮ"
              : page.j.state === "thinking" ? "ДУМАЮ"
              : page.j.state === "speaking" ? "СТОП"
              : page.j.state === "awaiting_confirmation" ? "ДОСТУП"
              : "ЯДРО"
            color: "#FFFFFF"
            font.family: Theme.font
            font.pixelSize: 10
            font.weight: Font.Bold
            font.letterSpacing: 1.1
          }

          MouseArea {
            anchors.fill: reactor
            cursorShape: Qt.PointingHandCursor
            onClicked: page.j.toggleTalk()
          }
        }

        // Hairline holographic divider
        Rectangle {
          width: parent.width * 0.72
          height: 1
          anchors.horizontalCenter: parent.horizontalCenter
          color: Qt.rgba(page.coreColor.r, page.coreColor.g, page.coreColor.b, 0.24)
        }

        // Crisp live title + reply/status
        ShimmerText {
          anchors.horizontalCenter: parent.horizontalCenter
          label: !page.j.alive ? "Нейросеть выключена"
            : (page.j.dropDown || page.j.state === "listening") ? "Слушаю вас, сэр…"
            : page.j.state === "thinking" ? "Обрабатываю запрос…"
            : page.j.state === "speaking" ? "Отвечаю…"
            : page.j.state === "awaiting_confirmation" ? "Подтвердите действие"
            : page.j.recentlyDone ? "Выполнено"
            : page.j.wakeWord ? "Скажите «Джарвис»" : "Готов к команде"
          running: page.shown && (page.j.dropDown || page.j.state === "listening" || page.j.state === "thinking")
          font.pixelSize: 13
          font.weight: Font.DemiBold
          baseColor: page.coreColor
          glowColor: "#FFFFFF"
        }

        Text {
          width: parent.width
          horizontalAlignment: Text.AlignHCenter
          textFormat: Text.PlainText
          text: page.j.hasPending
            ? page.j.pendingDescription
            : (page.j.lastReply !== "" && !page.j.dropDown && page.j.state === "idle" ? page.j.lastReply : page.j.status)
          font.family: Theme.font
          font.pixelSize: 11
          color: Theme.secondary
          maximumLineCount: 3
          elide: Text.ElideRight
          wrapMode: Text.WordWrap
        }
      }
    }

    // 3. Safety Confirmation Deck
    Row {
      visible: page.j.hasPending
      width: parent.width
      spacing: 8

      IslandButton {
        width: (parent.width - 8) / 2
        size: 34
        fontSize: 12
        icon: "check"
        text: "Подтвердить"
        tint: Theme.green
        prominent: true
        onClicked: page.j.confirm()
      }
      IslandButton {
        width: (parent.width - 8) / 2
        size: 34
        fontSize: 12
        icon: "x"
        text: "Отмена"
        tint: Theme.red
        onClicked: page.j.cancel()
      }
    }

    // 4. Active / Answering Deck (prominent Stop + Open HUD + Shutdown)
    Row {
      visible: page.j.alive && !page.j.hasPending && page.j.busy
      width: parent.width
      spacing: 8

      IslandButton {
        width: (parent.width - 16) * 0.42
        size: 34
        fontSize: 12
        icon: "square-solid"
        text: "Стоп"
        tint: Theme.red
        prominent: true
        onClicked: page.j.stopSpeaking()
      }

      IslandButton {
        width: (parent.width - 16) * 0.29
        size: 34
        fontSize: 12
        icon: "arrow-up-right"
        text: "Окно"
        tint: page.coreColor
        onClicked: {
          page.j.openHud()
          page.island.collapse()
        }
      }

      IslandButton {
        width: (parent.width - 16) * 0.29
        size: 34
        fontSize: 11
        text: "Выкл ИИ"
        tint: Theme.red
        onClicked: page.j.shutdownCore()
      }
    }

    // 5. Standby Deck
    Column {
      visible: page.j.alive && !page.j.hasPending && !page.j.busy
      width: parent.width
      spacing: 7

      Row {
        width: parent.width
        spacing: 8

        IslandButton {
          width: (parent.width - 8) / 2
          size: 34
          fontSize: 12
          icon: "record"
          text: "Говорить"
          tint: page.coreColor
          prominent: true
          onClicked: page.j.toggleTalk()
        }

        IslandButton {
          width: (parent.width - 8) / 2
          size: 34
          fontSize: 11
          text: page.j.wakeWord ? "«Джарвис»: Вкл" : "«Джарвис»: Выкл"
          tint: page.j.wakeWord ? Theme.green : Theme.secondary
          onClicked: page.j.toggleWakeWord()
        }
      }

      Row {
        width: parent.width
        spacing: 8

        IslandButton {
          width: (parent.width - 8) / 2
          size: 34
          fontSize: 12
          icon: "arrow-up-right"
          text: "Открыть окно"
          tint: page.coreColor
          onClicked: {
            page.j.openHud()
            page.island.collapse()
          }
        }

        IslandButton {
          width: (parent.width - 8) / 2
          size: 34
          fontSize: 12
          icon: "x"
          text: "Выключить ИИ"
          tint: Theme.red
          onClicked: page.j.shutdownCore()
        }
      }
    }

    // 6. Offline Deck
    Row {
      visible: !page.j.alive
      width: parent.width
      spacing: 8

      IslandButton {
        width: (parent.width - 8) * 0.54
        size: 34
        fontSize: 12
        icon: "sparkles"
        text: "Запустить ИИ"
        tint: page.j.accentColor || "#29d3ff"
        prominent: true
        onClicked: page.j.startCore()
      }

      IslandButton {
        width: (parent.width - 8) * 0.46
        size: 34
        fontSize: 12
        icon: "arrow-up-right"
        text: "Открыть окно"
        tint: page.j.accentColor || "#29d3ff"
        onClicked: {
          page.j.openHud()
          page.island.collapse()
        }
      }
    }
  }
}
