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

    function atualizar() {
        var d = new Date()
        var hh = ("0" + d.getHours()).slice(-2), mm = ("0" + d.getMinutes()).slice(-2)
        texto = dias[d.getDay()] + " " + d.getDate() + " " + meses[d.getMonth()] + "  " + hh + ":" + mm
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
        Layout.minimumWidth: rotulo.implicitWidth + PlasmaCore.Units.smallSpacing * 3 + (ponto.visible ? 10 : 0)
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
                text: raiz.texto
                color: PlasmaCore.Theme.textColor
                font.pixelSize: 13
                font.weight: Font.Medium
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
}
