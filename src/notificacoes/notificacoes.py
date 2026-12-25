#!/usr/bin/env python3
"""Central de Notificações, como no macOS: o relógio da barra superior abre o painel pela direita.

- Notificações: histórico agrupado por app (pilhas que abrem ao clicar), com ícone, nome do app, título,
  texto e tempo relativo; ✕ ao passar o mouse, "Limpar" por grupo e "Limpar Tudo". Clicar abre o app.
- Widgets: Calendário, Relógio Mundial, Clima (open-meteo.com, só com cidade configurada) e Lembretes.
  "Editar Widgets" mostra ou esconde cada um; tudo fica em ~/.config/macbook-notificacoes/config.json.
Quem mostra os balões continua sendo o servidor de notificações do Plasma. O serviço residente só observa,
no barramento da sessão, as chamadas org.freedesktop.Notifications.Notify (BecomeMonitor numa conexão
separada) e guarda as últimas 200 em ~/.local/share/macbook-notificacoes/historico.json, inclusive com
o Não Perturbe ligado, como no macOS. O número de não lidas fica em .../naolidas (o plasmoide lê).
Fica residente (oculto) para abrir na hora: macbook-notificacoes --residente; macbook-notificacoes alterna.
"""
import calendar
import html
import json
import math
import os
import re
import shutil
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone

try:
    import som                        # comum/som.py: sons do sistema (Ajustes ▸ Som)
except ImportError:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'comum'))
    try:
        import som
    except ImportError:
        som = None

from PyQt5.QtCore import (QEasingCurve, QEvent, QObject, QPoint, QPointF, QProcess, QPropertyAnimation, QRect, QRectF,
                          QTimer, QUrl, Qt, pyqtSignal)
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QIcon, QImage, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PyQt5.QtNetwork import QLocalServer, QLocalSocket, QNetworkAccessManager, QNetworkRequest
from PyQt5.QtWidgets import QApplication, QInputDialog, QLineEdit, QScrollArea, QVBoxLayout, QWidget

__version__ = '1.0.0'
APP_ID = 'macbook-notificacoes'
APP_NOME = 'Central de Notificações'
AZUL = QColor(10, 132, 255)
VERMELHO = QColor(255, 59, 48)
LARGURA = 356
ALTURA_BARRA = 26
MARGEM_DOCK = 78          # espaço livre embaixo, para a dock
LIMITE = 200
MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
         'novembro', 'dezembro']
MESES_CURTOS = ['jan.', 'fev.', 'mar.', 'abr.', 'mai.', 'jun.', 'jul.', 'ago.', 'set.', 'out.', 'nov.', 'dez.']
SEMANA = ['D', 'S', 'T', 'Q', 'Q', 'S', 'S']          # começa no domingo, como no macOS em português
WIDGETS = [('calendario', 'Calendário'), ('relogio', 'Relógio Mundial'), ('clima', 'Clima'),
           ('lembretes', 'Lembretes')]


def _dir(env, padrao):
    d = os.environ.get(env) or os.path.expanduser(padrao)
    os.makedirs(d, exist_ok=True)
    return d


def dir_dados():
    return _dir('MACBOOK_NOTIF_DADOS', '~/.local/share/macbook-notificacoes')


def dir_config():
    return _dir('MACBOOK_NOTIF_CONFIG', '~/.config/macbook-notificacoes')


def dir_cache():
    return _dir('MACBOOK_NOTIF_CACHE', '~/.cache/macbook-notificacoes')


def servidor():
    return os.environ.get('MACBOOK_NOTIF_SERVIDOR') or f'{APP_ID}-{os.getuid()}'


def _gravar_json(caminho, dados):
    tmp = caminho + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


def _ler_json(caminho, padrao):
    try:
        with open(caminho, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return padrao


def sem_acento(s):
    return ''.join(c for c in unicodedata.normalize('NFD', s.lower()) if unicodedata.category(c) != 'Mn').strip()


# ---------------------------------------------------------------- notificações recebidas
def texto_puro(s):
    """O Plasma aceita um pouco de HTML no corpo (<b>, <a>, <br>): aqui fica só o texto."""
    s = re.sub(r'<br\s*/?>', '\n', s or '', flags=re.I)
    s = re.sub(r'<[^>]+>', '', s)
    return html.unescape(s).strip()


def ler_notify(args):
    """Argumentos de Notify(app_name, replaces_id, app_icon, summary, body, actions, hints, timeout) → entrada,
    ou None para o que não entra no histórico (transitórias e as nossas)."""
    if len(args) < 7:
        return None
    hints = {str(k): v for k, v in dict(args[6]).items()}
    app, entrada = str(args[0]), str(hints.get('desktop-entry', '') or '')
    if app == APP_NOME or entrada == APP_ID:
        return None
    try:
        if bool(hints.get('transient', False)):
            return None
    except (TypeError, ValueError):
        pass
    titulo, corpo = texto_puro(str(args[3])), texto_puro(str(args[4]))
    if not titulo and not corpo:
        return None
    imagem = str(hints.get('image-path', '') or hints.get('image_path', '') or '')
    return {'app': app or entrada or 'Sistema', 'app_id': entrada, 'icone': str(args[2] or ''), 'imagem': imagem,
            'titulo': titulo, 'corpo': corpo, 'rid': int(args[1] or 0), 'som': som_pedido(hints)}


def som_pedido(hints):
    """O som que a notificação pede (dicas sound-name/sound-file da especificação), ou ''. O servidor do Plasma
    5.27 não toca essas dicas; quem toca é a Central (com os sons da marca e o volume dos alertas)."""
    try:
        if bool(hints.get('suppress-sound', False)):
            return ''
    except (TypeError, ValueError):
        pass
    nome = str(hints.get('sound-name', '') or '').strip()
    if nome and all(c.isalnum() or c in '-_.' for c in nome):
        return nome
    arq = str(hints.get('sound-file', '') or '').strip()
    if arq.startswith('file://'):
        arq = arq[7:]
    return arq if arq.startswith('/') else ''


class Historico:
    """As últimas notificações, gravadas em JSON. Mais nova primeiro."""

    def __init__(self, caminho=None, limite=LIMITE):
        self.caminho = caminho or os.path.join(dir_dados(), 'historico.json')
        self.limite = limite
        self.itens = []
        self._seq = 0
        self.carregar()

    def carregar(self):
        d = _ler_json(self.caminho, [])
        self.itens = [i for i in d if isinstance(i, dict) and 'id' in i] if isinstance(d, list) else []
        self._seq = max([int(str(i['id']).split('-')[-1]) for i in self.itens if str(i['id']).split('-')[-1].isdigit()]
                        or [0])

    def salvar(self):
        _gravar_json(self.caminho, self.itens)
        try:
            with open(os.path.join(os.path.dirname(self.caminho), 'naolidas'), 'w') as f:
                f.write(str(self.naolidas()))
        except OSError:
            pass

    @staticmethod
    def chave(i):
        return (i.get('app_id') or i.get('app') or '').lower()

    def adicionar(self, e, quando=None):
        quando = time.time() if quando is None else quando
        if e.get('rid'):      # substitui a anterior do mesmo app (progresso, conversa que se atualiza)
            i = next((i for i in self.itens if self.chave(i) == self.chave(e)), None)
            if i and quando - i['quando'] < 600:
                i.update(e, quando=quando, lida=False)
                self.itens.remove(i)
                self.itens.insert(0, i)
                self.salvar()
                return i
        self._seq += 1
        i = dict(e, id=f'n-{self._seq}', quando=quando, lida=False)
        self.itens.insert(0, i)
        del self.itens[self.limite:]
        self.salvar()
        return i

    def remover(self, ident):
        self.itens = [i for i in self.itens if i['id'] != ident]
        self.salvar()

    def limpar_grupo(self, chave):
        self.itens = [i for i in self.itens if self.chave(i) != chave]
        self.salvar()

    def limpar_tudo(self):
        self.itens = []
        self.salvar()

    def grupos(self):
        """[(chave, nome do app, [itens, mais novo primeiro])], o grupo com a mais nova primeiro."""
        ordem, por = [], {}
        for i in self.itens:
            k = self.chave(i)
            if k not in por:
                por[k] = []
                ordem.append(k)
            por[k].append(i)
        return [(k, por[k][0]['app'], por[k]) for k in ordem]

    def naolidas(self):
        return sum(1 for i in self.itens if not i.get('lida'))

    def marcar_lidas(self):
        if self.naolidas():
            for i in self.itens:
                i['lida'] = True
            self.salvar()


def tempo_relativo(quando, agora=None):
    agora = time.time() if agora is None else agora
    d = max(0, agora - quando)
    hoje = datetime.fromtimestamp(agora).date()
    dia = datetime.fromtimestamp(quando).date()
    if d < 60:
        return 'agora'
    if d < 3600:
        return f'há {int(d // 60)} min'
    if dia == hoje:
        return f'há {int(d // 3600)} h'
    if dia == hoje - timedelta(days=1):
        return 'ontem'
    if (hoje - dia).days < 7:
        return ['seg.', 'ter.', 'qua.', 'qui.', 'sex.', 'sáb.', 'dom.'][dia.weekday()]
    return f'{dia.day} {MESES_CURTOS[dia.month - 1]}'


class Monitor(QObject):
    """Observa as chamadas Notify no barramento (sem responder nada: o Plasma continua mostrando os balões)."""
    recebida = pyqtSignal(dict)
    REGRA = "type='method_call',interface='org.freedesktop.Notifications',member='Notify'"

    def __init__(self, endereco=None):
        super().__init__()
        self.endereco = endereco
        self.ativo = False
        self.erro = ''
        self.con = None

    def iniciar(self):
        try:
            import dbus
            from dbus.mainloop.pyqt5 import DBusQtMainLoop
            self.laco = DBusQtMainLoop(set_as_default=False)      # guardado: se o coletor levar, o Qt cai
            alvo = self.endereco or dbus.bus.BusConnection.TYPE_SESSION
            self.con = dbus.bus.BusConnection(alvo, mainloop=self.laco)
            self.con.add_message_filter(self._filtro)
            self.con.call_blocking('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus.Monitoring',
                                   'BecomeMonitor', 'asu', ([self.REGRA], 0))
            self.ativo = True
        except Exception as e:      # sem dbus-python ou sem permissão: o painel funciona, só sem histórico novo
            self.erro = str(e)
            print(f'{APP_ID}: sem monitor de notificações: {e}', file=sys.stderr)
        return self.ativo

    def _filtro(self, con, msg):
        try:
            if msg.get_member() == 'Notify' and msg.get_interface() == 'org.freedesktop.Notifications':
                e = ler_notify(msg.get_args_list())
                if e:
                    if e.get('som') and som is not None:
                        som.tocar(e['som'], notificacao=True)
                    self.recebida.emit(e)
        except Exception as e:
            print(f'{APP_ID}: notificação ilegível: {e}', file=sys.stderr)


# ---------------------------------------------------------------- calendário, relógio, clima
def grade_mes(ano, mes):
    """Semanas do mês (domingo primeiro); 0 nos dias de fora."""
    return calendar.Calendar(firstweekday=6).monthdayscalendar(ano, mes)


def somar_mes(ano, mes, delta):
    n = ano * 12 + (mes - 1) + delta
    return n // 12, n % 12 + 1


CIDADES = {'sao paulo': ('São Paulo', 'America/Sao_Paulo'), 'lisboa': ('Lisboa', 'Europe/Lisbon'),
           'nova york': ('Nova York', 'America/New_York'), 'nova iorque': ('Nova York', 'America/New_York'),
           'rio de janeiro': ('Rio de Janeiro', 'America/Sao_Paulo'), 'brasilia': ('Brasília', 'America/Sao_Paulo'),
           'manaus': ('Manaus', 'America/Manaus'), 'recife': ('Recife', 'America/Recife'),
           'fortaleza': ('Fortaleza', 'America/Fortaleza'), 'belem': ('Belém', 'America/Belem'),
           'cuiaba': ('Cuiabá', 'America/Cuiaba'), 'porto velho': ('Porto Velho', 'America/Porto_Velho'),
           'rio branco': ('Rio Branco', 'America/Rio_Branco'), 'fernando de noronha': ('Noronha', 'America/Noronha'),
           'porto': ('Porto', 'Europe/Lisbon'), 'londres': ('Londres', 'Europe/London'),
           'paris': ('Paris', 'Europe/Paris'), 'madri': ('Madri', 'Europe/Madrid'), 'roma': ('Roma', 'Europe/Rome'),
           'berlim': ('Berlim', 'Europe/Berlin'), 'amsterda': ('Amsterdã', 'Europe/Amsterdam'),
           'zurique': ('Zurique', 'Europe/Zurich'), 'moscou': ('Moscou', 'Europe/Moscow'),
           'dubai': ('Dubai', 'Asia/Dubai'), 'toquio': ('Tóquio', 'Asia/Tokyo'), 'pequim': ('Pequim', 'Asia/Shanghai'),
           'xangai': ('Xangai', 'Asia/Shanghai'), 'hong kong': ('Hong Kong', 'Asia/Hong_Kong'),
           'singapura': ('Singapura', 'Asia/Singapore'), 'sydney': ('Sydney', 'Australia/Sydney'),
           'buenos aires': ('Buenos Aires', 'America/Argentina/Buenos_Aires'),
           'santiago': ('Santiago', 'America/Santiago'), 'montevideu': ('Montevidéu', 'America/Montevideo'),
           'lima': ('Lima', 'America/Lima'), 'bogota': ('Bogotá', 'America/Bogota'),
           'cidade do mexico': ('Cidade do México', 'America/Mexico_City'),
           'chicago': ('Chicago', 'America/Chicago'), 'los angeles': ('Los Angeles', 'America/Los_Angeles'),
           'sao francisco': ('São Francisco', 'America/Los_Angeles'), 'miami': ('Miami', 'America/New_York'),
           'toronto': ('Toronto', 'America/Toronto'), 'luanda': ('Luanda', 'Africa/Luanda'),
           'maputo': ('Maputo', 'Africa/Maputo'), 'joanesburgo': ('Joanesburgo', 'Africa/Johannesburg'),
           'utc': ('UTC', 'UTC')}
CIDADES_PADRAO = [{'nome': 'São Paulo', 'fuso': 'America/Sao_Paulo'}, {'nome': 'Lisboa', 'fuso': 'Europe/Lisbon'},
                  {'nome': 'Nova York', 'fuso': 'America/New_York'}]


def achar_cidade(texto):
    """'Lisboa' ou 'Europe/Lisbon' → {'nome', 'fuso'}; None se não reconhecer."""
    t = texto.strip()
    if sem_acento(t) in CIDADES:
        n, f = CIDADES[sem_acento(t)]
        return {'nome': n, 'fuso': f}
    if '/' in t or t.upper() == 'UTC':
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(t)
            return {'nome': t.rsplit('/', 1)[-1].replace('_', ' '), 'fuso': t}
        except Exception:
            return None
    return None


def hora_em(fuso, agora=None):
    from zoneinfo import ZoneInfo
    agora = agora or datetime.now(timezone.utc)
    return agora.astimezone(ZoneInfo(fuso))


def diferenca(fuso, agora=None, local=None):
    """('Hoje'|'Amanhã'|'Ontem', horas em relação ao fuso local)."""
    agora = agora or datetime.now(timezone.utc)
    aqui = agora.astimezone(local) if local else agora.astimezone()
    la = hora_em(fuso, agora)
    horas = (la.utcoffset() - aqui.utcoffset()).total_seconds() / 3600
    dias = (la.date() - aqui.date()).days
    return {0: 'Hoje', 1: 'Amanhã', -1: 'Ontem'}.get(dias, 'Hoje'), horas


def texto_diferenca(dia, horas):
    if not horas:
        return dia
    n = f'{abs(horas):g}'.replace('.', ',')
    return f'{dia}, {"+" if horas > 0 else "−"}{n} h'


DESCRICAO_TEMPO = [((0,), 'Céu limpo', 'sol'), ((1,), 'Predomínio de sol', 'sol_nuvem'),
                   ((2,), 'Parcialmente nublado', 'sol_nuvem'), ((3,), 'Nublado', 'nuvem'),
                   ((45, 48), 'Neblina', 'neblina'), (tuple(range(51, 58)), 'Garoa', 'chuva'),
                   (tuple(range(61, 68)), 'Chuva', 'chuva'), (tuple(range(71, 78)), 'Neve', 'neve'),
                   ((80, 81, 82), 'Pancadas de chuva', 'chuva'), ((85, 86), 'Pancadas de neve', 'neve'),
                   ((95, 96, 99), 'Trovoada', 'raio')]


def descrever_tempo(codigo):
    for cods, txt, ic in DESCRICAO_TEMPO:
        if codigo in cods:
            return txt, ic
    return '', 'nuvem'


def url_geocodificacao(cidade):
    return ('https://geocoding-api.open-meteo.com/v1/search?count=1&language=pt&format=json&name='
            + QUrl.toPercentEncoding(cidade).data().decode())


def url_clima(lat, lon):
    return (f'https://api.open-meteo.com/v1/forecast?latitude={lat:.4f}&longitude={lon:.4f}'
            '&current=temperature_2m,weather_code,is_day&daily=temperature_2m_max,temperature_2m_min'
            '&timezone=auto&forecast_days=1')


def ler_geocodificacao(dados):
    try:
        r = json.loads(dados)['results'][0]
        return {'nome': r['name'], 'lat': float(r['latitude']), 'lon': float(r['longitude'])}
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def ler_clima(dados):
    try:
        j = json.loads(dados)
        c, d = j['current'], j.get('daily', {})
        cod = int(c['weather_code'])
        txt, ic = descrever_tempo(cod)
        if ic in ('sol', 'sol_nuvem') and not c.get('is_day', 1):
            ic = 'lua' if ic == 'sol' else 'lua_nuvem'
        mx, mn = d.get('temperature_2m_max', [None])[0], d.get('temperature_2m_min', [None])[0]
        return {'temp': round(float(c['temperature_2m'])), 'codigo': cod, 'descricao': txt, 'icone': ic,
                'max': None if mx is None else round(float(mx)), 'min': None if mn is None else round(float(mn))}
    except (ValueError, KeyError, IndexError, TypeError):
        return None


class Rede:
    """GET assíncrono; falhas viram None, sem aviso. Os testes trocam por uma falsa com respostas prontas."""

    def __init__(self):
        self.nam = QNetworkAccessManager()
        self.pendentes = {}

    def get(self, url, pronto):
        req = QNetworkRequest(QUrl(url))
        req.setRawHeader(b'User-Agent', b'macbook-notificacoes')
        try:
            req.setTransferTimeout(10000)
        except AttributeError:
            pass
        r = self.nam.get(req)
        self.pendentes[id(r)] = (r, pronto)
        r.finished.connect(lambda: self._fim(id(r)))

    def _fim(self, chave):
        r, pronto = self.pendentes.pop(chave, (None, None))
        if r is None:
            return
        dados = bytes(r.readAll()) if r.error() == r.NoError else None
        r.deleteLater()
        # a resposta segue fora do sinal da QNetworkReply: um novo pedido dentro dele derrubava o processo
        QTimer.singleShot(0, lambda: pronto(dados))


class Config:
    PADRAO = {'widgets': {'calendario': True, 'relogio': True, 'clima': True, 'lembretes': False},
              'cidades': CIDADES_PADRAO, 'clima_cidade': '', 'clima_local': None, 'lembretes': []}

    def __init__(self, caminho=None):
        self.caminho = caminho or os.path.join(dir_config(), 'config.json')
        d = _ler_json(self.caminho, {})
        d = d if isinstance(d, dict) else {}
        self.dados = json.loads(json.dumps(self.PADRAO))
        for k, v in d.items():
            if k == 'widgets' and isinstance(v, dict):
                self.dados['widgets'].update(v)
            elif k in self.PADRAO:
                self.dados[k] = v

    def __getitem__(self, k):
        return self.dados[k]

    def __setitem__(self, k, v):
        self.dados[k] = v
        self.salvar()

    def mostrar_widget(self, k, v):
        self.dados['widgets'][k] = bool(v)
        self.salvar()

    def salvar(self):
        _gravar_json(self.caminho, self.dados)


class Clima(QObject):
    """Busca o tempo da cidade configurada, com cache de 30 min."""
    mudou = pyqtSignal()
    VALIDADE = 1800

    def __init__(self, config, rede=None):
        super().__init__()
        self.cfg = config
        self.rede = rede
        self.cache = os.path.join(dir_cache(), 'clima.json')
        self.atual = None
        c = _ler_json(self.cache, {})
        if isinstance(c, dict) and c.get('cidade') == self.cfg['clima_cidade']:
            self.atual = c.get('dados')
            self.quando = c.get('quando', 0)
        else:
            self.quando = 0

    def atualizar(self, forcar=False):
        cidade = self.cfg['clima_cidade']
        if not cidade:
            self.atual = None
            return
        if not forcar and self.atual and time.time() - self.quando < self.VALIDADE:
            return
        self.rede = self.rede or Rede()
        local = self.cfg['clima_local']
        if local and local.get('busca') == cidade:
            self.rede.get(url_clima(local['lat'], local['lon']), lambda d: self._clima(cidade, local, d))
            return

        def achou(d):
            loc = ler_geocodificacao(d) if d else None
            if loc and self.cfg['clima_cidade'] == cidade:
                loc['busca'] = cidade
                self.cfg['clima_local'] = loc
                self.rede.get(url_clima(loc['lat'], loc['lon']), lambda d2: self._clima(cidade, loc, d2))
        self.rede.get(url_geocodificacao(cidade), achou)

    def _clima(self, cidade, local, dados):
        c = ler_clima(dados) if dados else None
        if not c or self.cfg['clima_cidade'] != cidade:
            return
        c['cidade'] = local['nome']
        self.atual, self.quando = c, time.time()
        try:
            _gravar_json(self.cache, {'cidade': cidade, 'quando': self.quando, 'dados': c})
        except OSError:
            pass
        self.mudou.emit()


class Lancador:
    """Abre o app dono da notificação pelo .desktop (kioclient5 exec)."""

    @staticmethod
    def achar_desktop(nome):
        if not nome:
            return None
        nome = nome[:-8] if nome.endswith('.desktop') else nome
        dirs = [os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')]
        dirs += (os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(':')
        dirs.append('/var/lib/snapd/desktop')
        for d in dirs:
            for n in (nome, nome.lower(), nome.lower().replace(' ', '-')):
                c = os.path.join(d, 'applications', n + '.desktop')
                if os.path.isfile(c):
                    return c
        return None

    def abrir(self, item):
        c = self.achar_desktop(item.get('app_id')) or self.achar_desktop(item.get('app'))
        if not c:
            return False
        if shutil.which('kioclient5'):
            return QProcess.startDetached('kioclient5', ['exec', c])
        if shutil.which('gtk-launch'):
            return QProcess.startDetached('gtk-launch', [os.path.basename(c)[:-8]])
        return False


# ---------------------------------------------------------------- desenho
def tema_escuro():
    try:          # a escolha do usuário (macbook-aparencia) manda; a paleta é o plano B
        with open(os.path.expanduser('~/.config/macbook-aparencia')) as f:
            return f.read().strip() == 'escuro'
    except OSError:
        return QApplication.palette().color(QPalette.Window).lightness() < 128


try:                                     # Aparência ▸ Reduzir transparência (arquivos/estilo)
    import pomar_estilo
except ImportError:
    pomar_estilo = None


def cores():
    c = _cores_tema()
    return pomar_estilo.opacas(c, ('fundo', 'cartao', 'pilha', 'botao')) if pomar_estilo else c


def _cores_tema():
    if tema_escuro():
        return {'fundo': QColor(30, 30, 32, 200), 'cartao': QColor(70, 70, 74, 150), 'texto': QColor(255, 255, 255),
                'sub': QColor(255, 255, 255, 150), 'fraco': QColor(255, 255, 255, 60),
                'borda': QColor(255, 255, 255, 28), 'pilha': QColor(70, 70, 74, 95), 'botao': QColor(90, 90, 94, 200),
                'sombra': QColor(0, 0, 0, 60), 'trilho': QColor(255, 255, 255, 45)}
    return {'fundo': QColor(236, 236, 238, 205), 'cartao': QColor(255, 255, 255, 175), 'texto': QColor(20, 20, 22),
            'sub': QColor(0, 0, 0, 135), 'fraco': QColor(0, 0, 0, 50), 'borda': QColor(0, 0, 0, 22),
            'pilha': QColor(255, 255, 255, 110), 'botao': QColor(255, 255, 255, 230), 'sombra': QColor(0, 0, 0, 30),
            'trilho': QColor(0, 0, 0, 30)}


def fonte(base, px, negrito=False, peso=None):
    f = QFont(base)
    f.setPixelSize(px)
    f.setBold(negrito)
    if peso:
        f.setWeight(peso)
    return f


def simbolo(nome, cor, tam):
    """Símbolos de uma cor, no estilo dos SF Symbols, sem depender do tema de ícones."""
    px = QPixmap(tam, tam)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(tam / 24, tam / 24)
    lapis = QPen(cor, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(lapis)
    p.setBrush(Qt.NoBrush)

    def cheio(c=cor):
        p.setPen(Qt.NoPen)
        p.setBrush(c)

    # nuvem clara no modo escuro, cinza no claro (cor é a do texto)
    cor_nuvem = QColor(235, 235, 240) if cor.lightness() > 128 else QColor(168, 168, 176)

    def nuvem(dx=0, dy=0, esc=1.0):
        cam = QPainterPath()
        cam.setFillRule(Qt.WindingFill)
        cam.addRoundedRect(QRectF(3 + dx, 12 + dy, 18 * esc, 7.5 * esc), 3.7 * esc, 3.7 * esc)
        cam.addEllipse(QRectF(6 + dx, 7 + dy, 8 * esc, 8 * esc))
        cam.addEllipse(QRectF(10.5 + dx, 5 + dy, 9 * esc, 9 * esc))
        p.drawPath(cam.simplified())

    if nome == 'sino':
        cheio()
        cam = QPainterPath()
        cam.moveTo(12, 3); cam.cubicTo(16.5, 3, 18, 6.5, 18, 10); cam.lineTo(18, 14.5); cam.lineTo(20, 17.5)
        cam.lineTo(4, 17.5); cam.lineTo(6, 14.5); cam.lineTo(6, 10); cam.cubicTo(6, 6.5, 7.5, 3, 12, 3)
        p.drawPath(cam)
        p.drawEllipse(QRectF(9.5, 18, 5, 4))
    elif nome == 'x':
        p.setPen(QPen(cor, 2.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(7, 7), QPointF(17, 17)); p.drawLine(QPointF(17, 7), QPointF(7, 17))
    elif nome in ('esq', 'dir'):
        p.setPen(QPen(cor, 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if nome == 'esq':
            p.drawPolyline(*[QPointF(15, 5), QPointF(8, 12), QPointF(15, 19)])
        else:
            p.drawPolyline(*[QPointF(9, 5), QPointF(16, 12), QPointF(9, 19)])
    elif nome in ('sol', 'sol_nuvem'):
        sol = QColor(255, 204, 0)
        cheio(sol)
        c = QPointF(12, 12) if nome == 'sol' else QPointF(9, 9)
        r = 4.5 if nome == 'sol' else 3.6
        p.drawEllipse(c, r, r)
        p.setPen(QPen(sol, 1.8, Qt.SolidLine, Qt.RoundCap))
        for i in range(8):
            a = i * math.pi / 4
            p.drawLine(QPointF(c.x() + (r + 2.3) * math.cos(a), c.y() + (r + 2.3) * math.sin(a)),
                       QPointF(c.x() + (r + 4.5) * math.cos(a), c.y() + (r + 4.5) * math.sin(a)))
        if nome == 'sol_nuvem':
            cheio(cor_nuvem)
            nuvem(1, 3, 0.95)
    elif nome in ('lua', 'lua_nuvem'):
        cheio(cor_nuvem)
        a = QPainterPath(); a.addEllipse(QRectF(3.5, 3, 15, 15))
        b = QPainterPath(); b.addEllipse(QRectF(8.5, 0.5, 13, 13))
        p.drawPath(a.subtracted(b))
        if nome == 'lua_nuvem':
            nuvem(1, 3, 0.95)
    elif nome in ('nuvem', 'chuva', 'neve', 'raio', 'neblina'):
        cheio(cor_nuvem)
        nuvem(0, -3 if nome != 'nuvem' else 0)
        if nome == 'chuva':
            p.setPen(QPen(QColor(90, 180, 255), 1.8, Qt.SolidLine, Qt.RoundCap))
            for x in (8, 12, 16):
                p.drawLine(QPointF(x, 18.5), QPointF(x - 1.2, 21.5))
        elif nome == 'neve':
            cheio(QColor(130, 180, 240))
            for x in (8, 12, 16):
                p.drawEllipse(QPointF(x, 20), 1.3, 1.3)
        elif nome == 'raio':
            cheio(QColor(255, 204, 0))
            from PyQt5.QtGui import QPolygonF
            p.drawPolygon(QPolygonF([QPointF(13, 16), QPointF(9.5, 20.5), QPointF(12, 20.5), QPointF(10.5, 23.5),
                                     QPointF(15, 18.5), QPointF(12.5, 18.5)]))
        elif nome == 'neblina':
            p.setPen(QPen(cor_nuvem, 1.8, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(4, 19), QPointF(20, 19)); p.drawLine(QPointF(6, 22), QPointF(18, 22))
    else:
        p.end()
        return None
    p.end()
    return px


_icones = {}


def icone_app(item, tam=32):
    """Ícone do app da notificação: o enviado, o do .desktop, a imagem, ou um sino."""
    chave = (item.get('icone'), item.get('app_id'), item.get('app'), item.get('imagem'), tam)
    if chave in _icones:
        return _icones[chave]
    px = QPixmap()
    cands = [item.get('icone', '')]
    d = Lancador.achar_desktop(item.get('app_id')) or Lancador.achar_desktop(item.get('app'))
    if d:
        try:
            with open(d, encoding='utf-8', errors='replace') as f:
                m = re.search(r'^Icon=(.+)$', f.read(), re.M)
            if m:
                cands.append(m.group(1).strip())
        except OSError:
            pass
    cands += [item.get('app_id', ''), (item.get('app') or '').lower(), item.get('imagem', '')]
    for c in cands:
        if not c:
            continue
        if c.startswith('file://'):
            c = QUrl(c).toLocalFile()
        if c.startswith('/'):
            img = QImage(c)
            if not img.isNull():
                px = QPixmap.fromImage(img.scaled(tam, tam, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                break
        else:
            i = QIcon.fromTheme(c)
            if not i.isNull():
                px = i.pixmap(tam, tam)
                if not px.isNull():
                    break
    if px.isNull():         # sino num quadrado cinza, como o ícone genérico do macOS
        px = QPixmap(tam, tam)
        px.fill(Qt.transparent)
        p = QPainter(px)
        p.setRenderHint(QPainter.Antialiasing)
        cam = QPainterPath()
        cam.addRoundedRect(QRectF(1, 1, tam - 2, tam - 2), tam * 0.23, tam * 0.23)
        p.fillPath(cam, QColor(142, 142, 147))
        s = int(tam * 0.62)
        p.drawPixmap((tam - s) // 2, (tam - s) // 2, simbolo('sino', QColor(255, 255, 255), s))
        p.end()
    _icones[chave] = px
    return px


def caixa(p, r, raio, cor, borda=None):
    cam = QPainterPath()
    cam.addRoundedRect(r, raio, raio)
    p.fillPath(cam, cor)
    if borda is not None:
        p.setPen(QPen(borda, 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(cam)


# ---------------------------------------------------------------- peças
class Cartao(QWidget):
    """Uma notificação (ou o topo de uma pilha). ✕ no canto ao passar o mouse."""
    clicado = pyqtSignal()
    fechado = pyqtSignal()
    RAIO = 16
    PILHA = 7          # altura de cada cartão de trás

    def __init__(self, item, empilhados=0):
        super().__init__()
        self.item, self.empilhados = item, empilhados
        self.dentro = False
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(self.altura_para(LARGURA - 24))

    def _linhas_corpo(self, largura):
        fm = QFontMetrics(fonte(self.font(), 12))
        r = fm.boundingRect(QRect(0, 0, int(largura), 2000), Qt.TextWordWrap, self.item.get('corpo', ''))
        return min(4, math.ceil(r.height() / fm.lineSpacing())) if self.item.get('corpo') else 0

    def altura_para(self, w):
        larg_texto = w - 14 - 36 - 10 - 12
        corpo = self._linhas_corpo(larg_texto) * QFontMetrics(fonte(self.font(), 12)).lineSpacing()
        return 12 + 16 + 18 + corpo + 12 + self.empilhados * self.PILHA

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self.altura_para(w)

    def sizeHint(self):
        from PyQt5.QtCore import QSize
        return QSize(LARGURA - 24, self.altura_para(LARGURA - 24))

    def resizeEvent(self, e):
        h = self.altura_para(self.width())
        if self.height() != h:
            self.setFixedHeight(h)

    def ret_principal(self):
        return QRectF(0.5, 0.5, self.width() - 1, self.height() - 1 - self.empilhados * self.PILHA)

    def ret_fechar(self):
        return QRectF(0, 0, 22, 22)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        r = self.ret_principal()
        if self.empilhados:          # cartões de trás, cada vez mais estreitos, só a borda de baixo aparece
            fora = QPainterPath()
            fora.addRect(QRectF(self.rect()))
            frente = QPainterPath()
            frente.addRoundedRect(r, self.RAIO, self.RAIO)
            p.setClipPath(fora.subtracted(frente))
            for k in range(self.empilhados, 0, -1):
                m = 10 * k
                caixa(p, QRectF(r.left() + m, r.top() + 8, r.width() - 2 * m, r.height() - 8 + k * self.PILHA - 0.5),
                      self.RAIO, c['pilha'], c['borda'])
            p.setClipping(False)
        caixa(p, r, self.RAIO, c['cartao'], c['borda'])
        x = r.left() + 12
        p.drawPixmap(QRect(int(x), int(r.top() + 14), 34, 34), icone_app(self.item, 34))
        tx = x + 34 + 10
        larg = r.right() - 12 - tx
        f = fonte(self.font(), 11)
        p.setFont(f)
        p.setPen(c['sub'])
        quando = tempo_relativo(self.item['quando'])
        wq = QFontMetrics(f).horizontalAdvance(quando)
        p.drawText(QRectF(r.right() - 12 - wq, r.top() + 10, wq, 16), Qt.AlignRight | Qt.AlignVCenter, quando)
        nome = QFontMetrics(f).elidedText(self.item.get('app', '').upper(), Qt.ElideRight, int(larg - wq - 8))
        p.drawText(QRectF(tx, r.top() + 10, larg - wq - 8, 16), Qt.AlignLeft | Qt.AlignVCenter, nome)
        f = fonte(self.font(), 13, True)
        p.setFont(f)
        p.setPen(c['texto'])
        titulo = QFontMetrics(f).elidedText(self.item.get('titulo', ''), Qt.ElideRight, int(larg))
        p.drawText(QRectF(tx, r.top() + 27, larg, 18), Qt.AlignLeft | Qt.AlignVCenter, titulo)
        if self.item.get('corpo'):
            f = fonte(self.font(), 12)
            p.setFont(f)
            n = self._linhas_corpo(larg)
            ls = QFontMetrics(f).lineSpacing()
            p.setClipRect(QRectF(tx, r.top() + 45, larg, n * ls + 1))
            p.drawText(QRectF(tx, r.top() + 45, larg, n * ls + ls), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap,
                       self.item['corpo'])
            p.setClipping(False)
        if self.dentro:
            f = self.ret_fechar().adjusted(1, 1, -1, -1)
            p.setPen(QPen(c['borda'], 1))
            p.setBrush(c['botao'])
            p.drawEllipse(f)
            p.drawPixmap(f.adjusted(4, 4, -4, -4).toRect(), simbolo('x', c['sub'], 10))

    def event(self, e):
        if e.type() in (QEvent.HoverEnter, QEvent.Enter):
            self.dentro = True
            self.update()
        elif e.type() in (QEvent.HoverLeave, QEvent.Leave):
            self.dentro = False
            self.update()
        return super().event(e)

    def mousePressEvent(self, e):
        e.accept()

    def mouseReleaseEvent(self, e):
        if not self.rect().contains(e.pos()):
            return
        if self.ret_fechar().contains(QPointF(e.pos())):
            self.fechado.emit()
        else:
            self.clicado.emit()


class Cabecalho(QWidget):
    """Título à esquerda e botões em pílula à direita (Limpar, Mostrar menos…)."""
    acionado = pyqtSignal(str)

    def __init__(self, titulo, botoes=(), tam=15):
        super().__init__()
        self.titulo, self.botoes, self.tam = titulo, list(botoes), tam
        self.setFixedHeight(30)
        self.setMouseTracking(True)

    def rets(self):
        f = fonte(self.font(), 11, True)
        fm = QFontMetrics(f)
        x, r = self.width() - 2, []
        for k, txt in reversed(self.botoes):
            w = fm.horizontalAdvance(txt) + 20
            x -= w
            r.insert(0, (k, txt, QRectF(x, 4, w, 22)))
            x -= 6
        return r

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        p.setFont(fonte(self.font(), self.tam, True))
        p.setPen(c['texto'])
        p.drawText(QRectF(4, 0, self.width(), self.height()), Qt.AlignLeft | Qt.AlignVCenter, self.titulo)
        p.setFont(fonte(self.font(), 11, True))
        for k, txt, r in self.rets():
            caixa(p, r, 11, c['cartao'], c['borda'])
            p.setPen(c['texto'])
            p.drawText(r, Qt.AlignCenter, txt)

    def mousePressEvent(self, e):
        e.accept()

    def mouseReleaseEvent(self, e):
        for k, _, r in self.rets():
            if r.contains(QPointF(e.pos())):
                self.acionado.emit(k)


class Texto(QWidget):
    """Linha de texto pintada à mão (o Kvantum não atrapalha)."""
    clicado = pyqtSignal()

    def __init__(self, texto, tam=12, sub=True, centro=True, altura=28, pilula=False):
        super().__init__()
        self.texto, self.tam, self.sub, self.centro, self.pilula = texto, tam, sub, centro, pilula
        self.setFixedHeight(altura)
        if pilula:
            self.setCursor(Qt.PointingHandCursor)

    def ret_pilula(self):
        w = QFontMetrics(fonte(self.font(), self.tam, True)).horizontalAdvance(self.texto) + 28
        return QRectF((self.width() - w) / 2, 2, w, self.height() - 4)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        if self.pilula:
            r = self.ret_pilula()
            caixa(p, r, r.height() / 2, c['cartao'], c['borda'])
            p.setFont(fonte(self.font(), self.tam, True))
            p.setPen(c['texto'])
            p.drawText(r, Qt.AlignCenter, self.texto)
            return
        p.setFont(fonte(self.font(), self.tam))
        p.setPen(c['sub' if self.sub else 'texto'])
        p.drawText(QRectF(self.rect()), (Qt.AlignCenter if self.centro else Qt.AlignLeft | Qt.AlignVCenter),
                   self.texto)

    def mousePressEvent(self, e):
        e.accept()

    def mouseReleaseEvent(self, e):
        if (self.ret_pilula() if self.pilula else QRectF(self.rect())).contains(QPointF(e.pos())):
            self.clicado.emit()


class Widget(QWidget):
    """Base dos widgets: cartão arredondado grande, como os do macOS."""
    RAIO = 20

    def __init__(self, altura):
        super().__init__()
        self.setFixedHeight(altura)

    def fundo(self, p):
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        caixa(p, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self.RAIO, c['cartao'], c['borda'])
        return c

    def mousePressEvent(self, e):
        e.accept()


def loja_calendario():
    """A loja do app Calendário (calendario_dados.py + ics.py, os .ics em ~/.local/share/pomar/calendario), se
    instalada. POMAR_CALENDARIO_LIB troca a pasta do módulo (vazia: sem loja, o widget só mostra o mês)."""
    pasta = os.environ.get('POMAR_CALENDARIO_LIB', '/usr/local/share/pomar/calendario')
    arq = os.path.join(pasta, 'calendario_dados.py') if pasta else ''
    if not os.path.isfile(arq):
        return None
    try:
        if pasta not in sys.path:
            sys.path.insert(0, pasta)            # calendario_dados importa o ics.py ao lado
        from importlib.util import module_from_spec, spec_from_file_location
        spec = spec_from_file_location('calendario_dados', arq)
        m = module_from_spec(spec)
        spec.loader.exec_module(m)
        loja = m.Loja()
        loja.modulo = m
        return loja
    except Exception:
        return None


def arq_cidades_relogio():
    """A lista de cidades do app Relógio (~/.local/share/pomar/relogio/cidades.json); a Central usa a mesma."""
    d = os.environ.get('POMAR_RELOGIO_DADOS') or os.path.join(
        os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'pomar', 'relogio')
    return os.path.join(d, 'cidades.json')


class Calendario(Widget):
    """O mês, e embaixo os próximos eventos do app Calendário (quando instalado)."""
    MAX_EVENTOS = 3

    def __init__(self, hoje=None, loja=None):
        super().__init__(212)
        self.hoje_fixo = hoje
        self.loja = loja
        self.eventos = []
        self.navegar(0)

    def hoje(self):
        return self.hoje_fixo or datetime.now().date()

    def navegar(self, delta):
        if delta == 0:
            h = self.hoje()
            self.ano, self.mes = h.year, h.month
        else:
            self.ano, self.mes = somar_mes(self.ano, self.mes, delta)
        if delta == 0 and self.loja is not None:
            try:
                self.loja.recarregar_se_mudou()
                agora = datetime.combine(self.hoje_fixo, datetime.min.time()) if self.hoje_fixo else datetime.now()
                self.eventos = self.loja.proximos(agora, dias=7, limite=self.MAX_EVENTOS)
            except Exception:
                self.eventos = []
        self.setFixedHeight(self.y_eventos() + self.altura_eventos())     # 4 a 6 semanas
        self.update()

    def y_eventos(self):
        return 58 + 24 * len(grade_mes(self.ano, self.mes)) + 12

    def altura_eventos(self):
        if self.loja is None:
            return 0
        return 10 + 34 * max(1, len(self.eventos)) + 4

    def ret_evento(self, i):
        return QRectF(14, self.y_eventos() + 8 + 34 * i, self.width() - 28, 32)

    def titulo(self):
        return f'{MESES[self.mes - 1]} de {self.ano}'

    def ret_seta(self, qual):
        return QRectF(self.width() - (58 if qual == 'esq' else 32), 10, 24, 24)

    def ret_titulo(self):
        return QRectF(16, 10, self.width() - 80, 24)

    def dia_hoje_visivel(self):
        h = self.hoje()
        return h.day if (h.year, h.month) == (self.ano, self.mes) else None

    def paintEvent(self, e):
        p = QPainter(self)
        c = self.fundo(p)
        f = fonte(self.font(), 13, True)
        p.setFont(f)
        nome = MESES[self.mes - 1].capitalize()
        p.setPen(VERMELHO)
        p.drawText(self.ret_titulo(), Qt.AlignLeft | Qt.AlignVCenter, nome)
        p.setPen(c['sub'])
        w = QFontMetrics(f).horizontalAdvance(nome + ' ')
        p.drawText(self.ret_titulo().adjusted(w, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, str(self.ano))
        for k in ('esq', 'dir'):
            r = self.ret_seta(k)
            p.drawPixmap(r.adjusted(5, 5, -5, -5).toRect(), simbolo(k, c['sub'], 14))
        x0, larg = 14, (self.width() - 28) / 7
        p.setFont(fonte(self.font(), 10, True))
        p.setPen(c['sub'])
        for i, d in enumerate(SEMANA):
            p.drawText(QRectF(x0 + i * larg, 38, larg, 18), Qt.AlignCenter, d)
        p.setFont(fonte(self.font(), 12))
        hoje = self.dia_hoje_visivel()
        for s, semana in enumerate(grade_mes(self.ano, self.mes)):
            for i, d in enumerate(semana):
                if not d:
                    continue
                r = QRectF(x0 + i * larg, 58 + s * 24, larg, 24)
                if d == hoje:
                    p.setPen(Qt.NoPen)
                    p.setBrush(VERMELHO)
                    p.drawEllipse(r.center(), 11, 11)
                    p.setPen(QColor(255, 255, 255))
                    p.setFont(fonte(self.font(), 12, True))
                    p.drawText(r, Qt.AlignCenter, str(d))
                    p.setFont(fonte(self.font(), 12))
                    continue
                p.setPen(c['sub'] if i in (0, 6) else c['texto'])
                p.drawText(r, Qt.AlignCenter, str(d))
        if self.loja is None:
            return
        y = self.y_eventos()
        p.setPen(QPen(c['borda'], 1))
        p.drawLine(QPointF(14, y), QPointF(self.width() - 14, y))
        if not self.eventos:
            p.setFont(fonte(self.font(), 12))
            p.setPen(c['sub'])
            p.drawText(self.ret_evento(0), Qt.AlignLeft | Qt.AlignVCenter, 'Nenhum evento nos próximos dias')
            return
        hoje = self.hoje()
        for i, o in enumerate(self.eventos):
            r = self.ret_evento(i)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(o.get('cor') or '#0A84FF'))
            p.drawRoundedRect(QRectF(r.left(), r.top() + 3, 3.5, r.height() - 6), 1.5, 1.5)
            p.setFont(fonte(self.font(), 12, True))
            p.setPen(c['texto'])
            fm = QFontMetrics(p.font())
            p.drawText(QRectF(r.left() + 10, r.top(), r.width() - 10, 17), Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(o.get('titulo', ''), Qt.ElideRight, int(r.width() - 10)))
            p.setFont(fonte(self.font(), 11))
            p.setPen(c['sub'])
            try:
                quando = self.loja_textos(o, hoje)
            except Exception:
                quando = ''
            p.drawText(QRectF(r.left() + 10, r.top() + 16, r.width() - 10, 15), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(p.font()).elidedText(quando, Qt.ElideRight, int(r.width() - 10)))

    def loja_textos(self, o, hoje):
        return self.loja.modulo.texto_quando(o, hoje)

    def mouseReleaseEvent(self, e):
        pt = QPointF(e.pos())
        for i, o in enumerate(self.eventos if self.loja is not None else []):
            if self.ret_evento(i).contains(pt):
                d = o['inicio'].date() if isinstance(o['inicio'], datetime) else o['inicio']
                QProcess.startDetached('macbook-calendario', ['--data', d.isoformat()])
                return
        if self.ret_seta('esq').contains(pt):
            self.navegar(-1)
        elif self.ret_seta('dir').contains(pt):
            self.navegar(1)
        elif self.ret_titulo().contains(pt):
            self.navegar(0)


class RelogioMundial(Widget):
    def __init__(self, config):
        super().__init__(132)
        self.cfg = config

    def cidades(self):
        lista = _ler_json(arq_cidades_relogio(), None)          # a do app Relógio, se existir
        if not isinstance(lista, list):
            lista = self.cfg['cidades']
        return [c for c in lista if isinstance(c, dict) and c.get('fuso')][:4]

    def paintEvent(self, e):
        p = QPainter(self)
        c = self.fundo(p)
        cs = self.cidades()
        if not cs:
            p.setFont(fonte(self.font(), 12))
            p.setPen(c['sub'])
            p.drawText(QRectF(self.rect()), Qt.AlignCenter, 'Nenhuma cidade')
            return
        larg = (self.width() - 16) / len(cs)
        agora = datetime.now(timezone.utc)
        for i, cid in enumerate(cs):
            try:
                t = hora_em(cid['fuso'], agora)
                dia, h = diferenca(cid['fuso'], agora)
            except Exception:
                continue
            cx = 8 + larg * i + larg / 2
            self._mostrador(p, QPointF(cx, 46), 30, t)
            p.setFont(fonte(self.font(), 12, True))
            p.setPen(c['texto'])
            nome = QFontMetrics(p.font()).elidedText(cid.get('nome', ''), Qt.ElideRight, int(larg - 6))
            p.drawText(QRectF(cx - larg / 2, 82, larg, 18), Qt.AlignCenter, nome)
            p.setFont(fonte(self.font(), 10))
            p.setPen(c['sub'])
            p.drawText(QRectF(cx - larg / 2, 100, larg, 16), Qt.AlignCenter, texto_diferenca(dia, h))

    def _mostrador(self, p, c, r, t):
        dia = 6 <= t.hour < 18
        face, tinta = (QColor(255, 255, 255), QColor(20, 20, 22)) if dia else (QColor(28, 28, 30), QColor(255, 255, 255))
        p.setPen(QPen(QColor(0, 0, 0, 40), 1))
        p.setBrush(face)
        p.drawEllipse(c, r, r)
        p.setPen(QPen(QColor(tinta.red(), tinta.green(), tinta.blue(), 150), 1.2))
        for k in range(12):
            a = k * math.pi / 6
            p.drawLine(QPointF(c.x() + (r - 4) * math.sin(a), c.y() - (r - 4) * math.cos(a)),
                       QPointF(c.x() + (r - 2) * math.sin(a), c.y() - (r - 2) * math.cos(a)))
        ah = ((t.hour % 12) + t.minute / 60) * math.pi / 6
        am = (t.minute + t.second / 60) * math.pi / 30
        p.setPen(QPen(tinta, 2.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(c, QPointF(c.x() + r * 0.5 * math.sin(ah), c.y() - r * 0.5 * math.cos(ah)))
        p.setPen(QPen(tinta, 1.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(c, QPointF(c.x() + r * 0.78 * math.sin(am), c.y() - r * 0.78 * math.cos(am)))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 149, 0))
        p.drawEllipse(c, 2, 2)


class ClimaWidget(Widget):
    adicionar = pyqtSignal()

    def __init__(self, clima):
        super().__init__(112)
        self.clima = clima
        clima.mudou.connect(self.update)
        self.setCursor(Qt.ArrowCursor)

    def ret_botao(self):
        return QRectF((self.width() - 150) / 2, 62, 150, 28)

    def paintEvent(self, e):
        p = QPainter(self)
        c = self.fundo(p)
        d = self.clima.atual
        cfg = self.clima.cfg
        if not cfg['clima_cidade'] or not d:
            p.setFont(fonte(self.font(), 13, True))
            p.setPen(c['texto'])
            p.drawText(QRectF(16, 14, self.width() - 32, 20), Qt.AlignLeft | Qt.AlignVCenter, 'Clima')
            p.setFont(fonte(self.font(), 11))
            p.setPen(c['sub'])
            msg = ('Buscando o tempo em ' + cfg['clima_cidade'] + '…') if cfg['clima_cidade'] \
                else 'Mostre o tempo de uma cidade.'
            p.drawText(QRectF(16, 34, self.width() - 32, 20), Qt.AlignLeft | Qt.AlignVCenter, msg)
            r = self.ret_botao()
            caixa(p, r, 14, AZUL)
            p.setFont(fonte(self.font(), 12, True))
            p.setPen(QColor(255, 255, 255))
            p.drawText(r, Qt.AlignCenter, 'Trocar cidade' if cfg['clima_cidade'] else 'Adicionar cidade')
            return
        p.setFont(fonte(self.font(), 13, True))
        p.setPen(c['texto'])
        p.drawText(QRectF(16, 12, self.width() - 100, 20), Qt.AlignLeft | Qt.AlignVCenter, d.get('cidade', ''))
        p.setFont(fonte(self.font(), 38, peso=QFont.Light))
        p.drawText(QRectF(14, 32, 150, 46), Qt.AlignLeft | Qt.AlignVCenter, f'{d["temp"]}°')
        p.drawPixmap(QRect(self.width() - 60, 14, 40, 40), simbolo(d.get('icone', 'nuvem'), c['texto'], 40))
        p.setFont(fonte(self.font(), 11, True))
        p.drawText(QRectF(16, 80, self.width() - 32, 16), Qt.AlignLeft | Qt.AlignVCenter, d.get('descricao', ''))
        if d.get('max') is not None:
            p.setFont(fonte(self.font(), 11))
            p.setPen(c['sub'])
            p.drawText(QRectF(16, 80, self.width() - 32, 16), Qt.AlignRight | Qt.AlignVCenter,
                       f'Máx.: {d["max"]}°  Mín.: {d["min"]}°')

    def mouseReleaseEvent(self, e):
        if (not self.clima.cfg['clima_cidade'] or not self.clima.atual) and self.ret_botao().contains(QPointF(e.pos())):
            self.adicionar.emit()


def loja_lembretes():
    """A mesma loja do app Lembretes (lembretes_dados.py, ~/.local/share/pomar/lembretes), se instalada.
    POMAR_LEMBRETES_LIB troca a pasta do módulo (vazia: sem loja, só a lista antiga do config.json)."""
    pasta = os.environ.get('POMAR_LEMBRETES_LIB', '/usr/local/share/pomar/lembretes')
    arq = os.path.join(pasta, 'lembretes_dados.py') if pasta else ''
    if not os.path.isfile(arq):
        return None
    try:
        from importlib.util import module_from_spec, spec_from_file_location
        spec = spec_from_file_location('lembretes_dados', arq)
        m = module_from_spec(spec)
        spec.loader.exec_module(m)
        loja = m.Loja()
        loja.modulo = m
        return loja
    except Exception:
        return None


class Lembretes(Widget):
    """Os lembretes pendentes do app Lembretes: Enter adiciona (entende "amanhã às 10h"), o círculo conclui e
    clicar no texto abre o app. Sem o app instalado, é uma listinha local no config.json."""

    def __init__(self, config):
        super().__init__(80)
        self.cfg = config
        self.loja = loja_lembretes()
        self.ids = []
        if self.loja is not None and self.cfg['lembretes']:          # migra a lista antiga para a loja
            self.loja.importar_textos(self.cfg['lembretes'])
            self.cfg['lembretes'] = []
        self.campo = QLineEdit(self)
        self.campo.setPlaceholderText('Novo lembrete')
        self.campo.setFrame(False)
        self.campo.returnPressed.connect(self._novo)
        self.ajustar()

    def itens(self):
        if self.loja is not None:
            self.loja.recarregar_se_mudou()
            p = self.loja.pendentes(8)
            self.ids = [l['id'] for l in p]
            return [l['titulo'] for l in p]
        return [t for t in self.cfg['lembretes'] if isinstance(t, str)]

    def ajustar(self):
        c = cores()['texto']
        self.campo.setStyleSheet(f'background: transparent; border: none; font-size: 12px;'
                                 f'color: rgba({c.red()},{c.green()},{c.blue()},255);')
        self.setFixedHeight(46 + 24 * len(self.itens()) + 34)
        self.campo.setGeometry(40, self.height() - 34, max(10, self.width() - 56), 24)
        self.update()

    def resizeEvent(self, e):
        self.campo.setGeometry(40, self.height() - 34, max(10, self.width() - 56), 24)

    def adicionar(self, texto):
        texto = texto.strip()
        if texto and self.loja is not None:
            r = self.loja.modulo.interpretar(texto)
            self.loja.adicionar(r.get('titulo') or texto, data=r.get('data'), hora=r.get('hora'),
                                prioridade=r.get('prioridade', 0), repetir=r.get('repetir'))
            self.ajustar()
        elif texto:
            self.cfg['lembretes'] = self.itens() + [texto]
            self.ajustar()

    def concluir(self, i):
        l = self.itens()
        if 0 <= i < len(l) and self.loja is not None:
            self.loja.concluir(self.ids[i])
            self.ajustar()
        elif 0 <= i < len(l):
            del l[i]
            self.cfg['lembretes'] = l
            self.ajustar()

    def _novo(self):
        self.adicionar(self.campo.text())
        self.campo.clear()

    def paintEvent(self, e):
        p = QPainter(self)
        c = self.fundo(p)
        p.setFont(fonte(self.font(), 13, True))
        p.setPen(QColor(255, 149, 0))
        p.drawText(QRectF(16, 12, self.width() - 32, 22), Qt.AlignLeft | Qt.AlignVCenter, 'Lembretes')
        p.setFont(fonte(self.font(), 12))
        for i, t in enumerate(self.itens()):
            y = 40 + i * 24
            p.setPen(QPen(c['sub'], 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(26, y + 12), 7, 7)
            p.setPen(c['texto'])
            p.drawText(QRectF(40, y, self.width() - 56, 24), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(p.font()).elidedText(t, Qt.ElideRight, self.width() - 56))
        y = self.height() - 34
        p.setPen(QPen(c['fraco'], 1.4, Qt.DashLine))
        p.drawEllipse(QPointF(26, y + 12), 7, 7)

    def mouseReleaseEvent(self, e):
        i = (e.pos().y() - 40) // 24
        if e.pos().x() < 38 and e.pos().y() >= 40:
            self.concluir(i)
        elif self.loja is not None and e.pos().y() >= 40 and 0 <= i < len(self.ids):
            QProcess.startDetached('macbook-lembretes', ['--mostrar', self.ids[i]])


class Chave(QWidget):
    """Interruptor no estilo do macOS."""
    mudou = pyqtSignal(bool)

    def __init__(self, ligado=False):
        super().__init__()
        self.ligado = ligado
        self.setFixedSize(38, 22)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        caixa(p, QRectF(0, 0, 38, 22), 11, AZUL if self.ligado else cores()['trilho'])
        p.setPen(QPen(QColor(0, 0, 0, 30), 0.8))
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(QRectF(18 if self.ligado else 2, 2, 18, 18))

    def mousePressEvent(self, e):
        e.accept()

    def mouseReleaseEvent(self, e):
        if self.rect().contains(e.pos()):
            self.ligado = not self.ligado
            self.update()
            self.mudou.emit(self.ligado)


class Edicao(Widget):
    """Editar Widgets: mostrar ou esconder cada um, e as cidades."""
    acao = pyqtSignal(str)

    def __init__(self, config):
        super().__init__(44 + 32 * len(WIDGETS) + 2 * 30 + 44)
        self.cfg = config
        self.chaves = {}
        for i, (k, nome) in enumerate(WIDGETS):
            ch = Chave(bool(self.cfg['widgets'].get(k)))
            ch.setParent(self)
            ch.mudou.connect(lambda v, k=k: self.acao.emit(('mostrar:' if v else 'esconder:') + k))
            self.chaves[k] = ch
        self.links = [('cidades', 'Cidades do Relógio Mundial…'), ('clima', 'Cidade do Clima…')]

    def resizeEvent(self, e):
        for i, (k, _) in enumerate(WIDGETS):
            self.chaves[k].move(self.width() - 54, 44 + 32 * i + 5)

    def ret_link(self, i):
        return QRectF(16, 44 + 32 * len(WIDGETS) + 30 * i, self.width() - 32, 28)

    def ret_ok(self):
        return QRectF(self.width() - 86, self.height() - 38, 70, 26)

    def paintEvent(self, e):
        p = QPainter(self)
        c = self.fundo(p)
        p.setFont(fonte(self.font(), 13, True))
        p.setPen(c['texto'])
        p.drawText(QRectF(16, 10, self.width(), 24), Qt.AlignLeft | Qt.AlignVCenter, 'Editar Widgets')
        p.setFont(fonte(self.font(), 12))
        for i, (k, nome) in enumerate(WIDGETS):
            p.drawText(QRectF(16, 44 + 32 * i, self.width(), 32), Qt.AlignLeft | Qt.AlignVCenter, nome)
        p.setPen(AZUL)
        for i, (_, txt) in enumerate(self.links):
            p.drawText(self.ret_link(i), Qt.AlignLeft | Qt.AlignVCenter, txt)
        r = self.ret_ok()
        caixa(p, r, 13, AZUL)
        p.setPen(QColor(255, 255, 255))
        p.setFont(fonte(self.font(), 12, True))
        p.drawText(r, Qt.AlignCenter, 'OK')

    def mouseReleaseEvent(self, e):
        pt = QPointF(e.pos())
        for i, (k, _) in enumerate(self.links):
            if self.ret_link(i).contains(pt):
                self.acao.emit(k)
        if self.ret_ok().contains(pt):
            self.acao.emit('ok')


# ---------------------------------------------------------------- o painel
class Painel(QWidget):
    def __init__(self, historico=None, config=None, lancador=None, rede=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(APP_NOME)
        self.hist = historico or Historico()
        self.cfg = config or Config()
        self.lancador = lancador or Lancador()
        self.clima = Clima(self.cfg, rede)
        self.expandidos = set()
        self.editando = False
        self.aberto = False
        self.pedindo = False
        self.animar = not os.environ.get('MACBOOK_NOTIF_SEM_ANIMACAO')
        self.setFixedWidth(LARGURA)
        self.relogio = QTimer(self, interval=30000)
        self.relogio.timeout.connect(self._tique)
        self.anim = QPropertyAnimation(self, b'pos', self)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.finished.connect(self._fim_animacao)
        self._montar()

    # ---------- montagem
    def _montar(self):
        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 8, 0, 8)
        self.rolagem = QScrollArea()
        self.rolagem.setWidgetResizable(True)
        self.rolagem.setFrameShape(QScrollArea.NoFrame)
        self.rolagem.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rolagem.setStyleSheet('QScrollArea { background: transparent; }')
        self.rolagem.viewport().setAutoFillBackground(False)
        self.conteudo = QWidget()
        self.conteudo.setAutoFillBackground(False)
        self.rolagem.setWidget(self.conteudo)
        raiz.addWidget(self.rolagem)
        self.coluna = QVBoxLayout(self.conteudo)
        self.coluna.setContentsMargins(12, 4, 12, 12)
        self.coluna.setSpacing(8)
        self.cab = Cabecalho('Notificações', [('tudo', 'Limpar Tudo')], 17)
        self.cab.acionado.connect(lambda k: self.limpar_tudo())
        self.coluna.addWidget(self.cab)
        self.area_notif = QWidget()
        self.lista = QVBoxLayout(self.area_notif)
        self.lista.setContentsMargins(0, 0, 0, 0)
        self.lista.setSpacing(8)
        self.coluna.addWidget(self.area_notif)
        self.vazio = Texto('Nenhuma notificação', 12, altura=44)
        self.coluna.addWidget(self.vazio)
        self.coluna.addSpacing(6)
        self.w_cal = Calendario(loja=loja_calendario())
        self.w_rel = RelogioMundial(self.cfg)
        self.w_clima = ClimaWidget(self.clima)
        self.w_clima.adicionar.connect(self.pedir_cidade_clima)
        self.w_lemb = Lembretes(self.cfg)
        self.widgets = {'calendario': self.w_cal, 'relogio': self.w_rel, 'clima': self.w_clima,
                        'lembretes': self.w_lemb}
        for k, _ in WIDGETS:
            self.coluna.addWidget(self.widgets[k])
        self.edicao = Edicao(self.cfg)
        self.edicao.acao.connect(self._acao_edicao)
        self.coluna.addWidget(self.edicao)
        self.b_editar = Texto('Editar Widgets', 12, altura=30, pilula=True)
        self.b_editar.clicado.connect(lambda: self.editar(True))
        self.coluna.addWidget(self.b_editar)
        self.coluna.addStretch(1)
        self.cartoes = []
        self.reconstruir()
        self.aplicar_widgets()

    def aplicar_widgets(self):
        for k, w in self.widgets.items():
            w.setVisible(bool(self.cfg['widgets'].get(k)))
        self.edicao.setVisible(self.editando)
        self.b_editar.setVisible(not self.editando)

    def reconstruir(self):
        while self.lista.count():
            w = self.lista.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        self.cartoes = []
        grupos = self.hist.grupos()
        for chave, nome, itens in grupos:
            if chave in self.expandidos and len(itens) > 1:
                cab = Cabecalho(nome, [('menos', 'Mostrar menos'), ('limpar', 'Limpar')], 14)
                cab.acionado.connect(lambda k, ch=chave: self._acao_grupo(ch, k))
                cab.chave = chave
                self.lista.addWidget(cab)
                for i in itens:
                    self._cartao(i, chave, 0)
            else:
                self._cartao(itens[0], chave, min(2, len(itens) - 1), len(itens))
        self.cab.botoes = [('tudo', 'Limpar Tudo')] if grupos else []
        self.cab.update()
        self.vazio.setVisible(not grupos)
        self.area_notif.setVisible(bool(grupos))

    def _cartao(self, item, chave, empilhados, total=1):
        c = Cartao(item, empilhados)
        c.chave, c.total = chave, total
        c.clicado.connect(lambda c=c: self.clicar_cartao(c))
        c.fechado.connect(lambda c=c: self.fechar_cartao(c))
        self.lista.addWidget(c)
        self.cartoes.append(c)
        return c

    # ---------- ações
    def nova(self, e):
        self.hist.adicionar(e)
        if self.aberto:
            self.hist.marcar_lidas()
            self.reconstruir()

    def clicar_cartao(self, c):
        if c.total > 1:          # pilha fechada: abre o grupo
            self.expandidos.add(c.chave)
            self.reconstruir()
            return
        self.lancador.abrir(c.item)
        self.hist.remover(c.item['id'])
        self.reconstruir()
        self.esconder()

    def fechar_cartao(self, c):
        if c.total > 1:
            self.hist.limpar_grupo(c.chave)
        else:
            self.hist.remover(c.item['id'])
        self.reconstruir()

    def _acao_grupo(self, chave, k):
        if k == 'limpar':
            self.hist.limpar_grupo(chave)
        self.expandidos.discard(chave)
        self.reconstruir()

    def limpar_tudo(self):
        self.hist.limpar_tudo()
        self.expandidos.clear()
        self.reconstruir()

    def editar(self, v):
        self.editando = v
        if v:
            for k, ch in self.edicao.chaves.items():
                ch.ligado = bool(self.cfg['widgets'].get(k))
        self.aplicar_widgets()
        if v:
            QTimer.singleShot(0, lambda: self.rolagem.ensureWidgetVisible(self.edicao))

    def _acao_edicao(self, a):
        if a == 'ok':
            self.editar(False)
        elif a == 'cidades':
            self.pedir_cidades()
        elif a == 'clima':
            self.pedir_cidade_clima()
        elif ':' in a:
            v, k = a.split(':')
            self.cfg.mostrar_widget(k, v == 'mostrar')
            self.aplicar_widgets()
            if k == 'clima' and v == 'mostrar':
                self.clima.atualizar()

    def _perguntar(self, titulo, texto, atual):
        self.pedindo = True
        try:
            return QInputDialog.getText(self, titulo, texto, QLineEdit.Normal, atual)
        finally:
            self.pedindo = False
            if self.aberto:
                self.activateWindow()

    def pedir_cidades(self):
        atual = ', '.join(c.get('nome', '') for c in self.w_rel.cidades())
        t, ok = self._perguntar('Relógio Mundial', 'Cidades, separadas por vírgula (ex.: Lisboa, Tóquio,\n'
                                'ou um fuso como Europe/Paris):', atual)
        if ok:
            self.definir_cidades(t)

    def definir_cidades(self, texto):
        cs = [achar_cidade(x) for x in texto.split(',') if x.strip()]
        cs = [c for c in cs if c][:4]
        if cs:
            self.cfg['cidades'] = cs
            if os.path.isfile(arq_cidades_relogio()):           # a mesma lista do app Relógio
                try:
                    _gravar_json(arq_cidades_relogio(), [{'nome': c['nome'], 'fuso': c['fuso']} for c in cs])
                except OSError:
                    pass
            self.w_rel.update()
        return cs

    def pedir_cidade_clima(self):
        t, ok = self._perguntar('Clima', 'Cidade (deixe vazio para desligar):', self.cfg['clima_cidade'])
        if ok:
            self.definir_cidade_clima(t)

    def definir_cidade_clima(self, t):
        self.cfg['clima_cidade'] = t.strip()
        self.clima.atual = None
        self.clima.atualizar(forcar=True)
        self.w_clima.update()

    def _tique(self):
        for c in self.cartoes:
            c.update()
        self.w_rel.update()
        if self.cfg['widgets'].get('clima'):
            self.clima.atualizar()

    # ---------- janela
    def geometria_final(self):
        tela = QApplication.primaryScreen().geometry()
        y = tela.top() + ALTURA_BARRA + 6
        return QRect(tela.right() - LARGURA - 5, y, LARGURA, max(300, tela.bottom() - MARGEM_DOCK - y))

    def mostrar(self):
        g = self.geometria_final()
        self.setFixedHeight(g.height())
        self.expandidos.clear()
        self.editar(False)
        self.hist.marcar_lidas()
        self.reconstruir()
        self.w_cal.navegar(0)
        self.w_lemb.ajustar()
        if self.cfg['widgets'].get('clima'):
            self.clima.atualizar()
        self.aberto = True
        self.teve_foco = False
        self.anim.stop()
        if self.animar:
            self.move(g.right() + 1, g.top())
            self.show()
            self.anim.setDuration(200)
            self.anim.setStartValue(QPoint(g.right() + 1, g.top()))
            self.anim.setEndValue(g.topLeft())
            self.anim.start()
        else:
            self.move(g.topLeft())
            self.show()
        self.raise_()
        self.activateWindow()
        QTimer.singleShot(80, self._forcar_foco)
        self._fora_da_dock()
        self._desfocar_fundo()
        self.relogio.start()

    def esconder(self, por_foco=False):
        self.relogio.stop()
        self.escondido_por_foco = time.monotonic() if por_foco else 0
        if not self.aberto:
            return
        self.aberto = False
        self.anim.stop()
        if self.animar and self.isVisible():
            g = self.geometria_final()
            self.anim.setDuration(160)
            self.anim.setStartValue(self.pos())
            self.anim.setEndValue(QPoint(g.right() + 1, g.top()))
            self.anim.start()
        else:
            self.hide()

    def _fim_animacao(self):
        if not self.aberto:
            self.hide()

    def alternar(self):
        if self.aberto:
            self.esconder()
        elif time.monotonic() - getattr(self, 'escondido_por_foco', 0) < 0.4:
            # o clique no relógio da barra tirou o foco e já fechou o painel: esse clique era para fechar
            self.escondido_por_foco = 0
        else:
            self.mostrar()

    def _fora_da_dock(self):
        if QApplication.platformName() == 'xcb' and shutil.which('wmctrl'):
            QProcess.startDetached('wmctrl', ['-i', '-r', hex(int(self.winId())), '-b', 'add,skip_taskbar,skip_pager'])

    def _forcar_foco(self):
        if self.isVisible() and not self.isActiveWindow() and QApplication.platformName() == 'xcb' \
                and shutil.which('wmctrl'):
            QProcess.startDetached('wmctrl', ['-ia', hex(int(self.winId()))])

    def _desfocar_fundo(self):
        """Vidro do KWin por trás do painel (propriedade X11 do efeito Desfoque)."""
        if QApplication.platformName() != 'xcb' or not shutil.which('xprop'):
            return
        QProcess.startDetached('xprop', ['-id', str(int(self.winId())), '-f', '_KDE_NET_WM_BLUR_BEHIND_REGION',
                                         '32c', '-set', '_KDE_NET_WM_BLUR_BEHIND_REGION', '0'])

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        caixa(p, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 18, c['fundo'], c['borda'])

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.esconder()
            return
        super().keyPressEvent(e)

    def changeEvent(self, e):
        if e.type() == QEvent.ActivationChange and self.isActiveWindow():
            self.teve_foco = True
        # só fecha ao perder o foco se chegou a tê-lo (o KWin pode abrir a janela sem foco)
        elif e.type() == QEvent.ActivationChange and getattr(self, 'teve_foco', False) and self.aberto \
                and not self.pedindo and not os.environ.get('MACBOOK_NOTIF_FIXA'):
            QTimer.singleShot(120, lambda: None if self.isActiveWindow() or self.pedindo else self.esconder(True))
        super().changeEvent(e)


def main():
    if '--version' in sys.argv:
        print(f'{APP_ID} {__version__}')
        return
    residente = '--residente' in sys.argv
    s = QLocalSocket()
    s.connectToServer(servidor())
    if s.waitForConnected(300):
        if not residente:
            s.write(b'alternar')
            s.flush()
            s.waitForBytesWritten(300)
        return
    for k, v in (('XDG_CURRENT_DESKTOP', 'KDE'), ('KDE_FULL_SESSION', 'true'), ('KDE_SESSION_VERSION', '5')):
        os.environ.setdefault(k, v)          # tema de ícones e cores do KDE mesmo se aberto fora da sessão
    app = QApplication(sys.argv)
    __import__('importlib.util').util.find_spec('macmenu') and __import__('macmenu').instalar(app)  # menu de texto do Mac
    app.setApplicationName(APP_NOME)
    app.setDesktopFileName(APP_ID)
    app.setQuitOnLastWindowClosed(False)
    painel = Painel()
    if not os.environ.get('MACBOOK_NOTIF_SEM_MONITOR'):
        mon = Monitor(os.environ.get('MACBOOK_NOTIF_BARRAMENTO') or None)
        mon.recebida.connect(painel.nova)
        mon.iniciar()
        painel.monitor = mon
    painel.hist.salvar()            # o arquivo de não lidas existe desde o início (o plasmoide lê)
    QLocalServer.removeServer(servidor())
    srv = QLocalServer()
    srv.listen(servidor())

    def conexao():
        con = srv.nextPendingConnection()
        con.readyRead.connect(lambda: (con.readAll(), painel.alternar()))
    srv.newConnection.connect(conexao)
    if not residente:
        QTimer.singleShot(0, painel.mostrar)
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
