// Data e hora da barra superior, como no macOS ("qua. 23 dez. 15:04"). Projeto MacBook A1286.
// O painel é o app residente macbook-notificacoes: o clique só pede para ele abrir ou fechar.
// Um ponto azul aparece quando há notificações não lidas (arquivo naolidas do serviço).
import QtQuick 2.15
import QtQuick.Layouts 1.15
import org.kde.plasma.plasmoid 2.0
import org.kde.plasma.core 2.0 as PlasmaCore

Item {
    id: raiz
    Plasmoid.preferredRepresentation: Plasmoid.compactRepresentation
    Plasmoid.backgroundHints: PlasmaCore.Types.NoBackground
    Plasmoid.toolTipMainText: "Central de Notificações"
    Plasmoid.toolTipSubText: ""

    readonly property var dias: ["dom.", "seg.", "ter.", "qua.", "qui.", "sex.", "sáb."]
    readonly property var meses: ["jan.", "fev.", "mar.", "abr.", "mai.", "jun.", "jul.", "ago.", "set.", "out.", "nov.", "dez."]
    property string texto: ""
    property int naoLidas: 0
    // Opções do relógio (Ajustes ▸ Barra de Menus; config/main.xml). Sem elas, o formato de sempre.
    readonly property var cfg: Plasmoid.configuration
    readonly property bool analogico: cfg.estilo === "analogico"
    property date agora: new Date()

    function dois(n) { return ("0" + n).slice(-2) }
    function atualizar() {
        var d = new Date()
        agora = d
        var partes = []
        var data = cfg.mostrarData !== "nunca"
        if (cfg.mostrarDiaSemana !== false) partes.push(dias[d.getDay()])
        if (data) partes.push(d.getDate() + " " + meses[d.getMonth()])
        var t = partes.join(" ")
        if (!analogico) {
            var h = d.getHours(), ampm = ""
            if (cfg.usar24h === false) { ampm = h < 12 ? " AM" : " PM"; h = h % 12 || 12 }
            // Piscar os separadores: nos segundos ímpares o ":" fica transparente (a largura não muda)
            var sep = (cfg.piscar === true && d.getSeconds() % 2) ? "<font color=\"#00000000\">:</font>" : ":"
            var hora = (cfg.usar24h === false ? String(h) : dois(h)) + sep + dois(d.getMinutes())
                     + (cfg.mostrarSegundos === true ? sep + dois(d.getSeconds()) : "")
                     + (cfg.usar24h === false && cfg.mostrarAmPm !== false ? ampm : "")
            t = t + (t ? "&nbsp;&nbsp;" : "") + hora
        }
        texto = t
    }
    Connections {
        target: Plasmoid.configuration
        function onValueChanged() { raiz.atualizar() }
    }

    Timer {
        interval: 1000; running: true; repeat: true; triggeredOnStart: true
        onTriggered: raiz.atualizar()
    }

    PlasmaCore.DataSource {
        id: exec
        engine: "executable"
        connectedSources: []
        onNewData: disconnectSource(sourceName)
    }

    // número de não lidas: um cat a cada 5 s (o serviço grava o arquivo)
    PlasmaCore.DataSource {
        id: leitor
        engine: "executable"
        interval: 5000
        connectedSources: ["cat \"${XDG_DATA_HOME:-$HOME/.local/share}/macbook-notificacoes/naolidas\" 2>/dev/null"]
        onNewData: raiz.naoLidas = parseInt(data["stdout"]) || 0
    }

    Plasmoid.compactRepresentation: MouseArea {
        id: botao
        acceptedButtons: Qt.LeftButton | Qt.RightButton   // como no Mac: o direito faz o mesmo que o esquerdo
        Layout.minimumWidth: linha.implicitWidth + PlasmaCore.Units.smallSpacing * 3
        Layout.preferredWidth: Layout.minimumWidth
        hoverEnabled: true
        onClicked: {
            raiz.naoLidas = 0
            exec.connectSource("macbook-notificacoes")
        }

        Rectangle {
            anchors.fill: parent
            anchors.topMargin: 2; anchors.bottomMargin: 2
            radius: 5
            color: PlasmaCore.Theme.textColor
            opacity: botao.pressed ? 0.18 : (botao.containsMouse ? 0.08 : 0)
        }
        Row {
            id: linha
            anchors.centerIn: parent
            spacing: 5
            Rectangle {
                id: ponto
                visible: raiz.naoLidas > 0
                width: 6; height: 6; radius: 3
                anchors.verticalCenter: parent.verticalCenter
                color: "#0A84FF"
            }
            Text {
                id: rotulo
                visible: text !== ""
                textFormat: Text.StyledText
                text: raiz.texto
                color: PlasmaCore.Theme.textColor
                font.pixelSize: 13
                font.weight: Font.Medium
                anchors.verticalCenter: parent.verticalCenter
            }
            // Relógio analógico (opção "Analógico"): mostrador pequeno com os ponteiros, como no macOS
            Item {
                id: mostrador
                visible: raiz.analogico
                width: 15; height: 15
                anchors.verticalCenter: parent.verticalCenter
                Rectangle {
                    anchors.fill: parent
                    radius: width / 2
                    color: "transparent"
                    border.width: 1.3
                    border.color: PlasmaCore.Theme.textColor
                }
                Repeater {     // ponteiros: horas e minutos
                    model: [{ c: 4, a: (raiz.agora.getHours() % 12 + raiz.agora.getMinutes() / 60) * 30 },
                            { c: 5.6, a: raiz.agora.getMinutes() * 6 }]
                    delegate: Rectangle {
                        width: 1.4; height: modelData.c; radius: 0.7
                        color: PlasmaCore.Theme.textColor
                        x: mostrador.width / 2 - width / 2
                        y: mostrador.height / 2 - height
                        transform: Rotation { origin.x: 0.7; origin.y: modelData.c; angle: modelData.a }
                    }
                }
            }
        }
    }
}
