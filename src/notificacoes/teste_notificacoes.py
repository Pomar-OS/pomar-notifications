#!/usr/bin/env python3
"""Testes da Central de Notificações, sem tela, sem rede e sem notificações de verdade na sessão.
O monitor é testado num dbus-daemon particular, criado e encerrado aqui.
Uso: python3 teste_notificacoes.py [caminho/do/notificacoes]     SO=trecho filtra os casos; DEPURAR=1 mostra o erro."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import date, datetime, timezone
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

TMP = tempfile.mkdtemp(prefix='teste-notif-')
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['MACBOOK_NOTIF_FIXA'] = '1'           # sem tela não há foco: não esconder ao "perder o foco"
os.environ['MACBOOK_NOTIF_SEM_ANIMACAO'] = '1'
os.environ['MACBOOK_NOTIF_SERVIDOR'] = 'teste-notif-' + str(os.getpid())
for k in ('DADOS', 'CONFIG', 'CACHE'):
    os.environ['MACBOOK_NOTIF_' + k] = os.path.join(TMP, k.lower())
os.environ['XDG_DATA_HOME'] = os.path.join(TMP, 'xdg')
os.environ['XDG_DATA_DIRS'] = os.path.join(TMP, 'xdg-sistema')
os.environ['POMAR_LEMBRETES_LIB'] = ''            # o widget Lembretes sem a loja do app (testada em lembretes/)
os.environ['POMAR_CALENDARIO_LIB'] = ''           # o widget Calendário sem a loja do app (caso próprio abaixo)
APP = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name('notificacoes.py'))
casos = []
GUARDAR = []


def caso(f):
    casos.append(f)
    return f


def notify(app='Chat', titulo='Oi', corpo='Tudo bem?', hints=None, rid=0, icone=''):
    return [app, rid, icone, titulo, corpo, [], hints or {}, -1]


class LancadorFalso:
    def __init__(self):
        self.abertos = []

    def abrir(self, item):
        self.abertos.append(item.get('app_id') or item.get('app'))
        return True


class RedeFalsa:
    """Respostas prontas por trecho da URL; None simula falha de rede."""

    def __init__(self, respostas):
        self.respostas, self.pedidos = respostas, []

    def get(self, url, pronto):
        self.pedidos.append(url)
        for trecho, r in self.respostas.items():
            if trecho in url:
                pronto(None if r is None else json.dumps(r).encode())
                return
        pronto(None)


GEO = {'results': [{'name': 'Curitiba', 'latitude': -25.43, 'longitude': -49.27, 'country': 'Brasil'}]}
TEMPO = {'current': {'temperature_2m': 18.6, 'weather_code': 61, 'is_day': 1},
         'daily': {'temperature_2m_max': [22.2], 'temperature_2m_min': [13.4]}}


def main():
    from PyQt5.QtCore import QEvent, QPoint, QPointF, Qt
    from PyQt5.QtGui import QMouseEvent
    from PyQt5.QtWidgets import QApplication
    app = QApplication(sys.argv)
    spec = spec_from_file_location('notificacoes', APP, loader=SourceFileLoader('notificacoes', str(APP)))
    n = module_from_spec(spec)
    spec.loader.exec_module(n)

    def esperar(cond, t=3.0):
        fim = time.time() + t
        while time.time() < fim:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.02)
        return cond()

    def clicar(w, pos):
        pos = QPoint(int(pos.x()), int(pos.y())) if not isinstance(pos, QPoint) else pos
        for tipo in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            app.sendEvent(w, QMouseEvent(tipo, QPointF(pos), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        app.processEvents()

    def hist_novo(nome):
        return n.Historico(os.path.join(TMP, nome + '.json'))

    def painel(hist=None, rede=None, cfg=None):
        l = LancadorFalso()
        p = n.Painel(hist or hist_novo('p' + str(time.time_ns())), cfg or n.Config(os.path.join(TMP, 'cfg-p.json')),
                     l, rede or RedeFalsa({}))
        p.lanc = l
        return p

    @caso
    def le_notify_e_limpa_html():
        e = n.ler_notify(notify('Google Chrome', 'Mensagem', 'Olá <b>Alan</b> &amp; cia<br>linha 2',
                                {'desktop-entry': 'google-chrome', 'image-path': '/tmp/a.png'}, icone='chrome'))
        assert e['app'] == 'Google Chrome' and e['app_id'] == 'google-chrome' and e['icone'] == 'chrome', e
        assert e['corpo'] == 'Olá Alan & cia\nlinha 2', repr(e['corpo'])
        assert e['imagem'] == '/tmp/a.png' and e['titulo'] == 'Mensagem'

    @caso
    def ignora_transitorias_as_nossas_e_vazias():
        assert n.ler_notify(notify(hints={'transient': True})) is None
        assert n.ler_notify(notify(app=n.APP_NOME)) is None
        assert n.ler_notify(notify(hints={'desktop-entry': 'macbook-notificacoes'})) is None
        assert n.ler_notify(notify(titulo='', corpo='')) is None
        assert n.ler_notify(notify(hints={'transient': False})) is not None
        assert n.ler_notify(['curto']) is None

    @caso
    def agrupa_por_app_mais_nova_primeiro():
        h = hist_novo('grupos')
        h.adicionar(n.ler_notify(notify('Chat', 'a')), 100)
        h.adicionar(n.ler_notify(notify('Correio', 'b')), 200)
        h.adicionar(n.ler_notify(notify('Chat', 'c')), 300)
        h.adicionar(n.ler_notify(notify('outro nome', 'd', hints={'desktop-entry': 'chat'})), 400)
        g = h.grupos()
        assert [k for k, _, _ in g] == ['chat', 'correio'], g
        assert [i['titulo'] for i in g[0][2]] == ['d', 'c', 'a']

    @caso
    def tempo_relativo_em_portugues():
        agora = datetime(2026, 12, 23, 15, 4).timestamp()
        t = n.tempo_relativo
        assert t(agora - 20, agora) == 'agora'
        assert t(agora - 300, agora) == 'há 5 min'
        assert t(agora - 3 * 3600, agora) == 'há 3 h'
        assert t(datetime(2026, 12, 22, 23, 0).timestamp(), agora) == 'ontem'
        assert t(datetime(2026, 12, 20, 10, 0).timestamp(), agora) == 'dom.', t(datetime(2026, 12, 20).timestamp(), agora)
        assert t(datetime(2026, 11, 2, 10, 0).timestamp(), agora) == '2 nov.'

    @caso
    def remover_limpar_grupo_e_tudo():
        h = hist_novo('limpar')
        a = h.adicionar(n.ler_notify(notify('Chat', 'a')))
        h.adicionar(n.ler_notify(notify('Chat', 'b')))
        h.adicionar(n.ler_notify(notify('Correio', 'c')))
        h.remover(a['id'])
        assert [i['titulo'] for i in h.itens] == ['c', 'b']
        h.limpar_grupo('correio')
        assert [i['titulo'] for i in h.itens] == ['b']
        h.limpar_tudo()
        assert h.itens == [] and n.Historico(h.caminho).itens == []

    @caso
    def persiste_e_conta_nao_lidas():
        h = hist_novo('persiste')
        h.adicionar(n.ler_notify(notify('Chat', 'a')))
        h.adicionar(n.ler_notify(notify('Chat', 'b')))
        arq = os.path.join(TMP, 'naolidas')
        assert open(arq).read() == '2'
        h2 = n.Historico(h.caminho)
        assert [i['titulo'] for i in h2.itens] == ['b', 'a'] and h2.naolidas() == 2
        h2.marcar_lidas()
        assert open(arq).read() == '0' and n.Historico(h.caminho).naolidas() == 0
        novo = h2.adicionar(n.ler_notify(notify('Chat', 'c')))
        assert novo['id'] not in [i['id'] for i in h2.itens[1:]], 'id repetido depois de recarregar'

    @caso
    def guarda_so_as_ultimas_200():
        h = hist_novo('limite')
        for i in range(230):
            h.itens.insert(0, dict(n.ler_notify(notify('App%d' % (i % 7), str(i))), id=f'n-{i}', quando=i, lida=True))
        h.adicionar(n.ler_notify(notify('Chat', 'nova')))
        assert len(h.itens) == 200 and h.itens[0]['titulo'] == 'nova' and h.itens[-1]['titulo'] == '31'
        assert len(n.Historico(h.caminho).itens) == 200

    @caso
    def substituicao_atualiza_a_anterior():
        h = hist_novo('rid')
        h.adicionar(n.ler_notify(notify('Cópia', '10%')), 1000)
        h.adicionar(n.ler_notify(notify('Cópia', '80%', rid=5)), 1060)
        assert [i['titulo'] for i in h.itens] == ['80%'], h.itens
        h.adicionar(n.ler_notify(notify('Cópia', 'outra', rid=5)), 5000)     # muito depois: entra nova
        assert len(h.itens) == 2

    @caso
    def monitor_ve_notify_num_barramento_particular():
        import dbus
        import dbus.service
        d = subprocess.Popen(['dbus-daemon', '--session', '--nofork', '--print-address=1'], stdout=subprocess.PIPE,
                             text=True)
        GUARDAR.append(d)      # o daemon e as conexões vivem até o fim: o laço dbus do Qt cai se sumirem antes
        end = d.stdout.readline().strip()
        assert end.startswith('unix:'), end
        m = n.Monitor(end)
        vistas = []
        m.recebida.connect(vistas.append)
        assert m.iniciar(), m.erro
        laco = m.laco
        srv = dbus.bus.BusConnection(end, mainloop=laco)

        class Servidor(dbus.service.Object):      # finge o Plasma: só responde um id
            @dbus.service.method('org.freedesktop.Notifications', in_signature='susssasa{sv}i', out_signature='u')
            def Notify(self, app, rid, icone, titulo, corpo, acoes, hints, tempo):
                return 7
        nome = dbus.service.BusName('org.freedesktop.Notifications', bus=srv)
        obj = Servidor(srv, '/org/freedesktop/Notifications')
        cli = dbus.bus.BusConnection(end, mainloop=laco)
        o = cli.get_object('org.freedesktop.Notifications', '/org/freedesktop/Notifications')
        respostas = []
        for hints in ({'desktop-entry': 'org.kde.konsole'}, {'transient': dbus.Boolean(True)}):
            o.Notify('Konsole', dbus.UInt32(0), 'utilities-terminal', 'Pronto', 'Comando <i>terminou</i>',
                     dbus.Array([], signature='s'), dbus.Dictionary(hints, signature='sv'), -1,
                     dbus_interface='org.freedesktop.Notifications',
                     reply_handler=respostas.append, error_handler=respostas.append)
        assert esperar(lambda: len(respostas) == 2 and vistas, 5), (respostas, vistas)
        esperar(lambda: False, 0.3)
        assert len(vistas) == 1, vistas
        v = vistas[0]
        assert (v['app'], v['app_id'], v['titulo'], v['corpo']) == ('Konsole', 'org.kde.konsole', 'Pronto',
                                                                   'Comando terminou'), v
        assert respostas[0] == 7, respostas
        GUARDAR.extend([m, srv, cli, nome, obj])

    @caso
    def calendario_grade_e_navegacao():
        g = n.grade_mes(2026, 12)
        assert g[0] == [0, 0, 1, 2, 3, 4, 5], g[0]           # 1º de dezembro de 2026 é terça
        assert g[-1][:5] == [27, 28, 29, 30, 31] and g[-1][5:] == [0, 0]
        assert n.grade_mes(2027, 2)[0][1] == 1                # fevereiro de 2027 começa na segunda
        assert n.somar_mes(2026, 12, 1) == (2027, 1) and n.somar_mes(2026, 1, -1) == (2025, 12)
        assert n.somar_mes(2026, 5, -17) == (2024, 12)

    @caso
    def calendario_hoje_em_vermelho_e_setas():
        c = n.Calendario(date(2026, 12, 23))
        c.resize(332, c.height())
        assert c.titulo() == 'dezembro de 2026' and c.dia_hoje_visivel() == 23
        clicar(c, c.ret_seta('dir').center())
        assert (c.ano, c.mes) == (2027, 1) and c.dia_hoje_visivel() is None
        clicar(c, c.ret_seta('esq').center())
        clicar(c, c.ret_seta('esq').center())
        assert c.titulo() == 'novembro de 2026'
        clicar(c, c.ret_titulo().center())                    # clicar no mês volta para hoje
        assert c.dia_hoje_visivel() == 23
        c.grab()

    @caso
    def calendario_mostra_os_eventos_do_app():
        pasta = Path(__file__).resolve().parent.parent / 'calendario'
        if not (pasta / 'calendario_dados.py').is_file():
            pasta = Path('/usr/local/share/pomar/calendario')
        os.environ['POMAR_CALENDARIO_LIB'] = str(pasta)
        os.environ['POMAR_CALENDARIO_DADOS'] = os.path.join(TMP, 'calendario')
        try:
            loja = n.loja_calendario()
            assert loja is not None, 'loja do Calendário não carregou'
            M = loja.modulo
            loja.gravar_evento(M.novo_evento(datetime(2026, 12, 23, 20, 0), titulo='Ceia'))
            loja.gravar_evento(M.novo_evento(datetime(2026, 12, 23, 8, 0), datetime(2026, 12, 23, 9, 0), 'Café'))
            c = n.Calendario(date(2026, 12, 23), loja=loja)
            c.resize(332, c.height())
            nomes = [o['titulo'] for o in c.eventos]
            assert nomes == ['Café', 'Ceia', 'Véspera de Natal'], nomes     # hoje em ordem, depois amanhã (feriado)
            sem = n.Calendario(date(2026, 12, 23))
            assert c.height() > sem.height(), 'a lista de eventos aumenta o widget'
            assert c.ret_evento(0).top() >= c.y_eventos()
            c.grab()
        finally:
            os.environ['POMAR_CALENDARIO_LIB'] = ''

    @caso
    def relogio_mundial_usa_a_lista_do_app_relogio():
        arq = n.arq_cidades_relogio()
        os.makedirs(os.path.dirname(arq), exist_ok=True)
        try:
            with open(arq, 'w') as f:
                json.dump([{'nome': 'Tóquio', 'fuso': 'Asia/Tokyo'}, {'nome': 'Paris', 'fuso': 'Europe/Paris'}], f)
            w = n.RelogioMundial(n.Config(os.path.join(TMP, 'cfg-rel.json')))
            assert [c['nome'] for c in w.cidades()] == ['Tóquio', 'Paris']
            p = painel(cfg=n.Config(os.path.join(TMP, 'cfg-rel2.json')))
            assert p.definir_cidades('Lisboa, Londres')
            assert [c['nome'] for c in json.load(open(arq))] == ['Lisboa', 'Londres'], 'grava na lista do Relógio'
            w.grab()
        finally:
            os.remove(arq)

    @caso
    def relogio_mundial_diferencas():
        from zoneinfo import ZoneInfo
        sp = ZoneInfo('America/Sao_Paulo')
        agora = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
        assert n.hora_em('America/New_York', agora).hour == 7
        assert n.diferenca('Europe/Lisbon', agora, sp) == ('Hoje', 3.0)
        assert n.diferenca('America/New_York', agora, sp) == ('Hoje', -2.0)
        assert n.diferenca('Asia/Tokyo', datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc), sp) == ('Amanhã', 12.0)
        assert n.diferenca('America/Sao_Paulo', agora, sp) == ('Hoje', 0.0)
        assert n.texto_diferenca('Hoje', 3.0) == 'Hoje, +3 h' and n.texto_diferenca('Hoje', -2.5) == 'Hoje, −2,5 h'
        assert n.texto_diferenca('Hoje', 0) == 'Hoje'
        assert n.achar_cidade('sao paulo')['fuso'] == 'America/Sao_Paulo'
        assert n.achar_cidade('Tóquio') == {'nome': 'Tóquio', 'fuso': 'Asia/Tokyo'}
        assert n.achar_cidade('Europe/Paris') == {'nome': 'Paris', 'fuso': 'Europe/Paris'}
        assert n.achar_cidade('Atlântida') is None and n.achar_cidade('Mars/Base') is None

    @caso
    def clima_le_respostas_prontas():
        assert n.ler_geocodificacao(json.dumps(GEO)) == {'nome': 'Curitiba', 'lat': -25.43, 'lon': -49.27}
        assert n.ler_geocodificacao(b'{"results": []}') is None and n.ler_geocodificacao(b'lixo') is None
        c = n.ler_clima(json.dumps(TEMPO))
        assert c == {'temp': 19, 'codigo': 61, 'descricao': 'Chuva', 'icone': 'chuva', 'max': 22, 'min': 13}, c
        noite = json.loads(json.dumps(TEMPO))
        noite['current'].update(weather_code=0, is_day=0)
        assert n.ler_clima(json.dumps(noite))['icone'] == 'lua'
        assert n.ler_clima(b'{"current": {}}') is None
        assert 'name=S%C3%A3o%20Paulo' in n.url_geocodificacao('São Paulo')
        assert 'latitude=-25.4300' in n.url_clima(-25.43, -49.27)

    @caso
    def clima_busca_guarda_cache_e_falha_em_silencio():
        cfg = n.Config(os.path.join(TMP, 'cfg-clima.json'))
        cl = n.Clima(cfg, RedeFalsa({}))
        cl.atualizar()
        assert cl.rede.pedidos == [], 'buscou sem cidade configurada'
        rede = RedeFalsa({'geocoding': GEO, 'forecast': TEMPO})
        cfg['clima_cidade'] = 'Curitiba'
        cl = n.Clima(cfg, rede)
        cl.atualizar()
        assert cl.atual['temp'] == 19 and cl.atual['cidade'] == 'Curitiba' and len(rede.pedidos) == 2
        cl.atualizar()
        assert len(rede.pedidos) == 2, 'não usou o cache de 30 min'
        cl2 = n.Clima(n.Config(cfg.caminho), RedeFalsa({}))      # outro processo: lê o cache do disco
        cl2.atualizar()
        assert cl2.atual['temp'] == 19 and cl2.rede.pedidos == []
        cl2.quando -= 1801
        cl2.rede = RedeFalsa({'forecast': None})                 # cache vencido e rede caída
        cl2.atualizar()
        assert cl2.atual['temp'] == 19 and len(cl2.rede.pedidos) == 1, 'geocodificou de novo ou perdeu o tempo'

    @caso
    def config_persiste_e_editar_widgets():
        caminho = os.path.join(TMP, 'cfg-edit.json')
        p = painel(cfg=n.Config(caminho))
        p.mostrar()
        assert p.w_cal.isVisible() and p.w_rel.isVisible() and not p.w_lemb.isVisible()
        clicar(p.b_editar, p.b_editar.ret_pilula().center())
        assert p.edicao.isVisible()
        ch = p.edicao.chaves['calendario']
        clicar(ch, QPoint(5, 5))
        ch = p.edicao.chaves['lembretes']
        clicar(ch, QPoint(5, 5))
        assert not p.w_cal.isVisible() and p.w_lemb.isVisible()
        assert p.definir_cidades('Lisboa, Tóquio, Lugar Nenhum') and len(p.cfg['cidades']) == 2
        assert not p.definir_cidades('xyz') and len(p.cfg['cidades']) == 2
        clicar(p.edicao, p.edicao.ret_ok().center())
        assert not p.edicao.isVisible()
        c = n.Config(caminho)
        assert c['widgets'] == {'calendario': False, 'relogio': True, 'clima': True, 'lembretes': True}, c['widgets']
        assert [x['nome'] for x in c['cidades']] == ['Lisboa', 'Tóquio']
        assert [x['nome'] for x in n.Config(os.path.join(TMP, 'nada.json'))['cidades']] == \
            ['São Paulo', 'Lisboa', 'Nova York']
        p.esconder()

    @caso
    def painel_mostra_esconde_e_alterna():
        p = painel()
        p.mostrar()
        g = p.geometria_final()
        assert p.isVisible() and p.geometry() == g, (p.geometry(), g)
        assert g.top() == 32 and g.width() == n.LARGURA
        p.alternar()
        assert not p.isVisible()
        p.alternar()
        assert p.isVisible()
        p.esconder(por_foco=True)          # o clique no relógio tirou o foco: o mesmo clique não reabre
        p.alternar()
        assert not p.isVisible()
        p.animar = True                    # com animação: entra pela direita e some ao terminar de sair
        p.mostrar()
        assert esperar(lambda: p.pos() == g.topLeft(), 2)
        p.esconder()
        assert esperar(lambda: not p.isVisible(), 2)

    @caso
    def pilhas_abrem_e_clique_abre_o_app():
        h = hist_novo('painel')
        for t, a in (('a', 'Chat'), ('b', 'Chat'), ('c', 'Chat'), ('d', 'Correio')):
            h.adicionar(n.ler_notify(notify(a, t, hints={'desktop-entry': a.lower()})))
        p = painel(h)
        p.mostrar()
        assert h.naolidas() == 0, 'abrir o painel não marcou como lidas'
        assert [(c.chave, c.empilhados) for c in p.cartoes] == [('correio', 0), ('chat', 2)]
        clicar(p.cartoes[1], QPoint(150, 30))                 # pilha: expande
        assert len(p.cartoes) == 4 and 'chat' in p.expandidos
        assert [c.item['titulo'] for c in p.cartoes] == ['d', 'c', 'b', 'a']
        clicar(p.cartoes[2], QPoint(150, 30))                 # um do grupo aberto: abre o app e some
        assert p.lanc.abertos == ['chat'] and [i['titulo'] for i in h.itens] == ['d', 'c', 'a']
        assert not p.isVisible(), 'o painel devia fechar ao abrir o app'
        p.mostrar()
        assert len(p.cartoes) == 2, 'as pilhas deviam voltar fechadas'
        img = p.grab()
        assert not img.isNull()

    @caso
    def fechar_limpar_e_limpar_tudo():
        h = hist_novo('fechar')
        for t, a in (('a', 'Chat'), ('b', 'Chat'), ('c', 'Correio'), ('d', 'Agenda')):
            h.adicionar(n.ler_notify(notify(a, t)))
        p = painel(h)
        p.mostrar()
        alvo = [c for c in p.cartoes if c.chave == 'correio'][0]
        app.sendEvent(alvo, QEvent(QEvent.Enter))
        assert alvo.dentro
        clicar(alvo, alvo.ret_fechar().center())              # ✕ de uma só
        assert [i['titulo'] for i in h.itens] == ['d', 'b', 'a']
        pilha = [c for c in p.cartoes if c.chave == 'chat'][0]
        clicar(pilha, QPoint(150, 30))
        cab = [p.lista.itemAt(i).widget() for i in range(p.lista.count())
               if isinstance(p.lista.itemAt(i).widget(), n.Cabecalho)][0]
        cab.resize(332, 30)
        r = dict((k, r) for k, _, r in cab.rets())
        clicar(cab, r['limpar'].center())                     # Limpar do grupo
        assert [i['titulo'] for i in h.itens] == ['d']
        p.cab.resize(332, 30)
        clicar(p.cab, p.cab.rets()[0][2].center())            # Limpar Tudo
        assert h.itens == [] and p.vazio.isVisible() and p.cab.botoes == []
        p.nova(n.ler_notify(notify('Chat', 'chegou agora')))   # chegou com o painel aberto: aparece e já é lida
        assert len(p.cartoes) == 1 and h.naolidas() == 0
        p.esconder()
        p.nova(n.ler_notify(notify('Chat', 'outra')))
        assert h.naolidas() == 1

    @caso
    def lembretes_e_clima_no_painel():
        cfg = n.Config(os.path.join(TMP, 'cfg-lemb.json'))
        cfg.mostrar_widget('lembretes', True)
        rede = RedeFalsa({'geocoding': GEO, 'forecast': TEMPO})
        p = painel(rede=rede, cfg=cfg)
        p.mostrar()
        assert rede.pedidos == [], 'buscou o clima sem cidade'
        p.w_clima.resize(332, p.w_clima.height())
        pediu = []
        p.w_clima.adicionar.disconnect()
        p.w_clima.adicionar.connect(lambda: pediu.append(1))
        clicar(p.w_clima, p.w_clima.ret_botao().center())
        assert pediu, '"Adicionar cidade" não pediu a cidade'
        p.definir_cidade_clima('Curitiba')
        assert p.clima.atual and p.clima.atual['descricao'] == 'Chuva'
        p.w_lemb.campo.setText('Comprar pão')
        p.w_lemb.campo.returnPressed.emit()
        p.w_lemb.adicionar('Ligar para o banco')
        assert n.Config(cfg.caminho)['lembretes'] == ['Comprar pão', 'Ligar para o banco']
        clicar(p.w_lemb, QPoint(26, 52))                      # o círculo do primeiro
        assert n.Config(cfg.caminho)['lembretes'] == ['Ligar para o banco']
        assert not p.grab().isNull()
        p.esconder()

    @caso
    def acha_o_desktop_do_app():
        d = os.path.join(TMP, 'xdg', 'applications')
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, 'org.kde.konsole.desktop'), 'w') as f:
            f.write('[Desktop Entry]\nName=Konsole\nIcon=utilities-terminal\nExec=konsole\n')
        assert n.Lancador.achar_desktop('org.kde.konsole') == os.path.join(d, 'org.kde.konsole.desktop')
        assert n.Lancador.achar_desktop('org.kde.konsole.desktop') is not None
        assert n.Lancador.achar_desktop('Konsole') is None and n.Lancador.achar_desktop('') is None
        px = n.icone_app({'app': 'Desconhecido', 'app_id': '', 'icone': ''}, 32)
        assert px.width() == 32, 'sem ícone de reserva'

    so = os.environ.get('SO', '')
    sel = [c for c in casos if so in c.__name__]
    ok = 0
    for c in sel:
        try:
            c()
            ok += 1
            print(f'OK    notificacoes: {c.__name__.replace("_", " ")}')
        except Exception as e:
            print(f'FALHA notificacoes: {c.__name__.replace("_", " ")}\n        → {e}')
            if os.environ.get('DEPURAR'):
                traceback.print_exc()
    print(f'== Central de Notificações: {ok}/{len(sel)} OK')
    shutil.rmtree(TMP, ignore_errors=True)
    sys.stdout.flush()
    for d in GUARDAR[:1]:
        d.terminate()
        d.wait(5)
    os._exit(0 if ok == len(sel) else 1)      # sem destrutores: as conexões dbus já perderam o daemon


if __name__ == '__main__':
    main()
