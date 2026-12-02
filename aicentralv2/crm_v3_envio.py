"""CRM v3 — envio em massa (fase 4): fila por pessoa, disparo pela Brevo em segundo plano, descadastro e eventos.

- Cada pessoa vira uma linha em crm_v3_campanha_envios com o assunto e o HTML já personalizados.
- Um processo em segundo plano (uma thread por campanha) envia um e-mail a cada INTERVALO_S segundos e para
  quando o limite diário do executivo é atingido. Se o servidor reinicia, a fila continua: linhas presas em
  'enviando' voltam para 'fila' ao iniciar.
- Nada sai sem a ação do executivo (botão + confirmação na tela); o teste vai só para quem está logado.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html as html_lib
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from flask import current_app

logger = logging.getLogger(__name__)

INTERVALO_S = float(os.getenv("CRM_V3_MASSA_INTERVALO_S", "3"))
LIMITE_DIA = int(os.getenv("CRM_V3_MASSA_LIMITE_DIA", "200"))
TAG = "crm-v3-campanha"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DOMINIOS_INTERNOS = ("centralcomm.media", "centralcomm.com.br")

_threads: Dict[int, threading.Thread] = {}
_lock = threading.Lock()


# ---------------------------------------------------------------- descadastro (token assinado)

def _chave() -> bytes:
    return (current_app.config.get("SECRET_KEY") or "").encode("utf-8")


def token_descadastro(email: str) -> str:
    payload = base64.urlsafe_b64encode(email.strip().lower().encode("utf-8")).decode("ascii").rstrip("=")
    assinatura = hmac.new(_chave(), payload.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    return f"{payload}.{assinatura}"


def email_do_token(token: str) -> Optional[str]:
    try:
        payload, assinatura = (token or "").rsplit(".", 1)
    except ValueError:
        return None
    esperado = hmac.new(_chave(), payload.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(assinatura, esperado):
        return None
    try:
        return base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode("utf-8")
    except Exception:  # noqa: BLE001
        return None


def url_descadastro(email: str) -> str:
    base = os.getenv("CRM_V3_PUBLIC_BASE", "https://ai.centralcomm.media").rstrip("/")
    return f"{base}/crm-v3/descadastro/{token_descadastro(email)}"


def registrar_descadastro(cur, email: str, origem: str = "link_descadastro") -> None:
    cur.execute(
        """
        INSERT INTO cadu_lead_optout (canal, valor, motivo, origem)
        SELECT 'email', %s, 'Pediu para não receber comunicação', %s
         WHERE NOT EXISTS (SELECT 1 FROM cadu_lead_optout WHERE canal = 'email' AND valor = %s)
        """,
        (email.strip().lower(), origem, email.strip().lower()),
    )


# ---------------------------------------------------------------- texto e HTML de cada pessoa

def primeiro_nome(nome: str) -> str:
    partes = (nome or "").strip().split()
    return partes[0] if partes else ""


def personalizar(texto: str, nome: str) -> str:
    return (texto or "").replace("{primeiro_nome}", primeiro_nome(nome) or "")


def destacar_nomes(html_corpo: str, nomes: Optional[List[str]]) -> str:
    """Negrito nos nomes (conta, clientes dela, oferta) já escapados no HTML; o mais longo ganha quando se sobrepõem."""
    alvos = sorted({html_lib.escape(n.strip()) for n in (nomes or []) if n and len(n.strip()) >= 3}, key=len, reverse=True)
    if not alvos:
        return html_corpo
    padrao = re.compile(r"(?<![\w&])(?:" + "|".join(re.escape(a) for a in alvos) + r")(?!\w)")
    # Só fora de tags HTML (o texto entre > e <).
    return re.sub(r">([^<]+)<", lambda m: ">" + padrao.sub(lambda x: f"<strong>{x.group(0)}</strong>", m.group(1)) + "<",
                  html_corpo)


def texto_whatsapp(nome_executivo: str, nome_destino: str, assunto: str) -> str:
    """Mensagem que o WhatsApp da assinatura abre pronta: quem escreve e o assunto do e-mail.
    Ex.: "Oi João, aqui é Ana. Recebi seu e-mail e queria falar sobre bônus de mídia para campanhas de dezembro."""
    exe = (nome_executivo or "").split()[0] if (nome_executivo or "").strip() else ""
    quem = primeiro_nome(nome_destino) if (nome_destino or "").strip() and "@" not in nome_destino else ""
    assunto = re.sub(r"^\[TESTE\]\s*", "", (assunto or "").strip()).rstrip(".!?")
    # "Bônus de mídia..." vira "bônus de mídia..."; siglas e marcas ("PDOOH", "pDOOH") ficam como estão.
    if len(assunto) > 1 and assunto[0].isupper() and assunto[1].islower():
        assunto = assunto[0].lower() + assunto[1:]
    quem = quem[:1].upper() + quem[1:]
    fala = "ecebi seu e-mail" + (f" e queria falar sobre {assunto}." if assunto else " e queria conversar.")
    oi = f"Oi {exe}," if exe else "Oi,"
    return f"{oi} aqui é {quem}. R{fala}" if quem else f"{oi} r{fala}"


def montar_html(corpo: str, prefs: Dict[str, Any], nome_executivo: str, email_executivo: str, email_destino: str,
                destaques: Optional[List[str]] = None, nome_destino: str = "", assunto: str = ""):
    """(html, texto) do e-mail: corpo + assinatura do executivo + linha de saída. O corpo já vem personalizado."""
    from . import leads_v3_email as email_mail

    wa = texto_whatsapp(email_mail.nome_remetente(prefs, nome_executivo), nome_destino, assunto)
    assin_txt, assin_html = email_mail.assinatura(prefs, nome_usuario=nome_executivo, email=email_executivo,
                                                  whatsapp_texto=wa)
    html_ = (f'<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;color:#222">'
             f'{destacar_nomes(email_mail._paragrafos_html(corpo, negrito=True), destaques)}{assin_html}</div>')
    texto = "\n\n".join(p for p in (email_mail._texto_puro(corpo, negrito=True), assin_txt) if p)
    return html_, texto


def _email_valido(email: str) -> bool:
    email = (email or "").strip().lower()
    if not _EMAIL_RE.match(email):
        return False
    return email.rsplit("@", 1)[-1] not in _DOMINIOS_INTERNOS and "centralcomm" not in email.rsplit("@", 1)[-1]


# ---------------------------------------------------------------- fila

def enfileirar(cur, campanha_id: int, executivo: Dict[str, Any], prefs: Dict[str, Any]) -> Dict[str, int]:
    """Cria uma linha por pessoa das contas OK e marcadas. Não envia nada. Devolve contagens."""
    cur.execute("SELECT id FROM crm_v3_campanhas WHERE id = %s AND status = 'rascunho' FOR UPDATE", (campanha_id,))
    if not cur.fetchone():
        raise LookupError("Esta campanha já foi enviada ou não existe.")
    cur.execute("SELECT id_cliente, assunto, corpo, selecionados, status_ia FROM crm_v3_campanha_contas WHERE id_campanha = %s",
                (campanha_id,))
    contas = cur.fetchall()
    ids = sorted({int(x) for c in contas for x in (c["selecionados"] or [])})
    contatos = {}
    if ids:
        cur.execute("SELECT id_contato_cliente, pk_id_tbl_cliente AS id_cliente, nome_completo, email FROM tbl_contato_cliente "
                    "WHERE id_contato_cliente = ANY(%s) AND COALESCE(status, TRUE) = TRUE", (ids,))
        contatos = {int(r["id_contato_cliente"]): r for r in cur.fetchall()}
    cur.execute("SELECT LOWER(TRIM(valor)) AS email FROM cadu_lead_optout WHERE canal = 'email'")
    optout = {r["email"] for r in cur.fetchall()}
    cur.execute("SELECT DISTINCT LOWER(TRIM(email)) AS email FROM cadu_lead_contatos WHERE email_status = 'invalido'")
    invalidos = {r["email"] for r in cur.fetchall()}

    remetente = (executivo["email"] or "").strip().lower()
    contagem = {"preparando": 0, "pulado": 0}
    vistos = set()
    for conta in contas:
        if conta["status_ia"] != "ok" or not (conta["corpo"] or "").strip():
            continue
        for cid in (conta["selecionados"] or []):
            contato = contatos.get(int(cid))
            if not contato or int(contato["id_cliente"]) != int(conta["id_cliente"]):
                continue
            email = (contato["email"] or "").strip().lower()
            motivo = None
            if not _email_valido(email):
                motivo = "E-mail inválido ou interno"
            elif email in optout:
                motivo = "Pediu para não receber"
            elif email in invalidos:
                motivo = "E-mail voltou antes"
            elif email in vistos:
                motivo = "E-mail já na fila desta campanha"
            if motivo:
                status, erro = "pulado", motivo
            else:
                vistos.add(email)
                status, erro = "preparando", None
            html_, texto = "", ""
            cur.execute("""
                INSERT INTO crm_v3_campanha_envios (id_campanha, id_cliente, id_contato, email, nome, remetente, assunto,
                                                    html_final, texto_final, status, erro)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id_campanha, id_contato) DO NOTHING
            """, (campanha_id, contato["id_cliente"], contato["id_contato_cliente"], email, contato["nome_completo"] or "",
                  remetente, personalizar(conta["assunto"], contato["nome_completo"]), html_, texto, status, erro))
            contagem[status] += 1
    cur.execute("UPDATE crm_v3_campanhas SET status = 'preparando', atualizado_em = NOW() WHERE id = %s", (campanha_id,))
    return contagem


def _cargo_do_contato(cur, contato_id: int) -> Dict[str, str]:
    cur.execute("""SELECT ct.nome_completo, car.descricao AS cargo FROM tbl_contato_cliente ct
                   LEFT JOIN tbl_cargo_contato car ON car.id_cargo_contato = ct.pk_id_tbl_cargo
                   WHERE ct.id_contato_cliente = %s""", (contato_id,))
    row = cur.fetchone() or {}
    return {"nome": row.get("nome_completo") or "", "cargo": row.get("cargo") or ""}


def _loop_preparo(app, campanha_id: int) -> None:
    """Escreve o texto de cada pessoa. Não envia nada. Ao terminar, a campanha fica 'pronta' para a confirmação."""
    from . import crm_v3_comunicacao as com
    from . import crm_v3_comunicacao_ia as ia
    from . import db

    with app.app_context():
        try:
            conn = db.get_db()
            with conn.cursor() as cur:
                cur.execute("SELECT id_executivo, oferta, cta FROM crm_v3_campanhas WHERE id = %s", (campanha_id,))
                camp = cur.fetchone()
            executivo = com._executivo_completo(camp["id_executivo"])
            prefs = com._pref_assinatura(camp["id_executivo"])
            oferta = camp["oferta"] or {}
            cta = camp["cta"] or ""
            contas: Dict[int, Any] = {}
            escritas: List[str] = []
            ordem = 0
            terminou = False
            while True:
                with conn.cursor() as cur:
                    cur.execute("SELECT id, id_cliente, id_contato FROM crm_v3_campanha_envios "
                                "WHERE id_campanha = %s AND status = 'preparando' ORDER BY id LIMIT 1", (campanha_id,))
                    linha = cur.fetchone()
                    if not linha:
                        # Só fecha como 'pronta' se ninguém voltou para a fila no meio ("Escrever de novo").
                        cur.execute("UPDATE crm_v3_campanhas SET status = 'pronta', atualizado_em = NOW() WHERE id = %s "
                                    "AND NOT EXISTS (SELECT 1 FROM crm_v3_campanha_envios WHERE id_campanha = %s "
                                    "AND status = 'preparando')", (campanha_id, campanha_id))
                        fechou = cur.rowcount > 0
                        conn.commit()
                        if fechou:
                            terminou = True
                            break
                        continue
                    pessoa = _cargo_do_contato(cur, linha["id_contato"])
                if linha["id_cliente"] not in contas:
                    contas[linha["id_cliente"]] = com.contexto_conta(linha["id_cliente"], camp["id_executivo"])
                conta = contas[linha["id_cliente"]]
                angulo = ia.ANGULOS[ordem % len(ia.ANGULOS)]
                ordem += 1
                try:
                    res = ia.gerar(conta, oferta, cta, executivo_nome=executivo["nome"], chamar=ia.chamar_openrouter,
                                   pessoa=pessoa, angulo=angulo, evitar=escritas[-8:])
                except Exception as exc:  # noqa: BLE001 — uma falha da IA não derruba o lote inteiro
                    res = {"status_ia": "erro", "avisos": [f"a IA não respondeu ({type(exc).__name__})"]}
                with conn.cursor() as cur:
                    if res["status_ia"] == "ok":
                        escritas.append(ia.abertura(res["corpo"]))
                        corpo = personalizar(res["corpo"], pessoa["nome"])
                        destaques = ([ia.nome_legivel(conta.get("nome") or "")]
                                     + [ia.nome_legivel(v) for v in conta.get("vinculados") or []]
                                     + [oferta.get("nome") or ""])
                        assunto = personalizar(res["assunto"], pessoa["nome"])
                        html_, texto = montar_html(corpo, prefs, executivo["nome"], executivo["email"],
                                                   _email_do_envio(cur, linha["id"]), destaques=destaques,
                                                   nome_destino=pessoa["nome"], assunto=assunto)
                        cur.execute("UPDATE crm_v3_campanha_envios SET assunto = %s, html_final = %s, texto_final = %s, "
                                    "status = 'pronta', erro = NULL WHERE id = %s",
                                    (assunto, html_, texto, linha["id"]))
                    else:
                        cur.execute("UPDATE crm_v3_campanha_envios SET status = 'erro', erro = %s WHERE id = %s",
                                    ("Texto não passou na revisão: " + "; ".join(res.get("avisos") or []), linha["id"]))
                conn.commit()
        except Exception:  # noqa: BLE001
            logger.exception("crm_v3_envio: preparo da campanha %s parou", campanha_id)
            try:
                db.get_db().rollback()
            except Exception:  # noqa: BLE001
                pass
        finally:
            with _lock:
                _threads.pop(("preparo", campanha_id), None)
            # "Escrever de novo" clicado no instante em que este processo fechava: a pessoa voltou para a fila
            # depois do fechamento e ninguém a processaria. Retoma (só quando o preparo terminou bem).
            if locals().get("terminou"):
                try:
                    with db.get_db().cursor() as cur:
                        cur.execute("SELECT 1 FROM crm_v3_campanha_envios WHERE id_campanha = %s AND status = 'preparando' "
                                    "LIMIT 1", (campanha_id,))
                        pendente = cur.fetchone()
                    db.get_db().rollback()
                    if pendente:
                        iniciar_preparo(campanha_id)
                except Exception:  # noqa: BLE001
                    logger.warning("crm_v3_envio: não consegui conferir pendências da campanha %s", campanha_id, exc_info=True)


def _email_do_envio(cur, envio_id: int) -> str:
    cur.execute("SELECT email FROM crm_v3_campanha_envios WHERE id = %s", (envio_id,))
    return (cur.fetchone() or {}).get("email") or ""


def iniciar_preparo(campanha_id: int) -> bool:
    app = current_app._get_current_object()
    with _lock:
        vivo = _threads.get(("preparo", campanha_id))
        if vivo and vivo.is_alive():
            return False
        t = threading.Thread(target=_loop_preparo, args=(app, campanha_id), name=f"crm-v3-preparo-{campanha_id}", daemon=True)
        _threads[("preparo", campanha_id)] = t
        t.start()
    return True


def sair(cur, envio_id: int) -> Optional[str]:
    """A pessoa respondeu 'sair': grava na lista de não envio e tira esta linha da fila. Devolve o e-mail."""
    cur.execute("SELECT email FROM crm_v3_campanha_envios WHERE id = %s", (envio_id,))
    row = cur.fetchone()
    if not row:
        return None
    registrar_descadastro(cur, row["email"], origem="resposta")
    cur.execute("UPDATE crm_v3_campanha_envios SET optout_em = COALESCE(optout_em, NOW()), "
                "status = CASE WHEN status = 'pronta' THEN 'pulado' ELSE status END, "
                "erro = CASE WHEN status = 'pronta' THEN 'Pediu para não receber' ELSE erro END WHERE id = %s", (envio_id,))
    return row["email"]


def _enviados_hoje(cur, executivo_email: str) -> int:
    agora = datetime.now()
    cur.execute("""
        SELECT COUNT(*) AS n FROM crm_v3_campanha_envios
         WHERE remetente = %s AND status = 'enviado' AND enviado_em >= %s
    """, (executivo_email.lower(), agora.replace(hour=0, minute=0, second=0, microsecond=0)))
    return int(cur.fetchone()["n"])


def _proximo(cur, campanha_id: int) -> Optional[Dict[str, Any]]:
    cur.execute("SELECT * FROM crm_v3_campanha_envios WHERE id_campanha = %s AND status = 'pronta' ORDER BY id LIMIT 1",
                (campanha_id,))
    return cur.fetchone()


def _marcar(cur, envio_id: int, status: str, **extra) -> None:
    campos = {"status": status, **extra}
    sets = ", ".join(f"{k} = %s" for k in campos)
    cur.execute(f"UPDATE crm_v3_campanha_envios SET {sets} WHERE id = %s", (*campos.values(), envio_id))


def _destravar_presos(cur, campanha_id: int) -> None:
    """Linha presa em 'enviando' (servidor caiu no meio do envio) NÃO volta para a fila: a Brevo pode ter aceitado
    o e-mail antes da queda. Fica em erro, e quem reenviar decide."""
    cur.execute("UPDATE crm_v3_campanha_envios SET status = 'erro', "
                "erro = 'Interrompido antes de confirmar o envio: confira antes de reenviar' "
                "WHERE id_campanha = %s AND status = 'enviando'", (campanha_id,))


def _nome_do_remetente(campanha_id: int) -> str:
    """Nome completo do executivo da campanha (o da assinatura), para o "De" não mostrar só o e-mail."""
    from . import crm_v3_comunicacao as com
    from . import db
    from . import leads_v3_email as email_mail

    try:
        with db.get_db().cursor() as cur:
            cur.execute("SELECT id_executivo FROM crm_v3_campanhas WHERE id = %s", (campanha_id,))
            row = cur.fetchone()
        db.get_db().rollback()
        if not row:
            return ""
        executivo = com._executivo_completo(row["id_executivo"]) or {}
        return email_mail.nome_remetente(com._pref_assinatura(row["id_executivo"]), executivo.get("nome"))
    except Exception:  # noqa: BLE001 — sem o nome, sai só com o e-mail, como antes
        logger.warning("crm_v3_envio: sem nome do remetente da campanha %s", campanha_id, exc_info=True)
        return ""


def _loop(app, campanha_id: int) -> None:
    from . import db
    from .services.brevo_service import BrevoService

    with app.app_context():
        try:
            nome_de = _nome_do_remetente(campanha_id)
            while True:
                conn = db.get_db()
                with conn.cursor() as cur:
                    envio = _proximo(cur, campanha_id)
                    if not envio:
                        cur.execute("UPDATE crm_v3_campanhas SET status = 'enviada', enviado_em = NOW() WHERE id = %s", (campanha_id,))
                        conn.commit()
                        return
                    if _enviados_hoje(cur, envio["remetente"]) >= LIMITE_DIA:
                        cur.execute("UPDATE crm_v3_campanhas SET status = 'pausada', atualizado_em = NOW() WHERE id = %s", (campanha_id,))
                        conn.commit()
                        logger.info("crm_v3_envio: limite diário de %s atingido; campanha %s pausada", envio["remetente"], campanha_id)
                        return
                    _marcar(cur, envio["id"], "enviando")
                conn.commit()

                resultado = BrevoService().enviar_email(
                    to_email=envio["email"], to_name=envio["nome"] or envio["email"], subject=envio["assunto"],
                    html_content=envio["html_final"], text_content=envio["texto_final"],
                    reply_to={"name": nome_de or envio["remetente"], "email": envio["remetente"]},
                    sender={"name": nome_de or envio["remetente"], "email": envio["remetente"]},
                    tags=[TAG],
                )
                with conn.cursor() as cur:
                    if resultado.get("success"):
                        _marcar(cur, envio["id"], "enviado", brevo_message_id=resultado.get("messageId"),
                                enviado_em=datetime.now())
                    else:
                        _marcar(cur, envio["id"], "erro", erro=str(resultado.get("error") or "falha no envio")[:500])
                conn.commit()
                time.sleep(INTERVALO_S)
        except Exception:  # noqa: BLE001
            logger.exception("crm_v3_envio: processo da campanha %s parou", campanha_id)
            try:
                db.get_db().rollback()
            except Exception:  # noqa: BLE001
                pass
        finally:
            with _lock:
                _threads.pop(campanha_id, None)


def iniciar(campanha_id: int) -> bool:
    """Inicia o envio em segundo plano. False se já está rodando."""
    app = current_app._get_current_object()
    with _lock:
        vivo = _threads.get(campanha_id)
        if vivo and vivo.is_alive():
            return False
        t = threading.Thread(target=_loop, args=(app, campanha_id), name=f"crm-v3-envio-{campanha_id}", daemon=True)
        _threads[campanha_id] = t
        t.start()
    return True


def retomar_pendentes() -> None:
    """Campanhas 'enviando' sem processo (reinício do servidor) voltam a enviar."""
    from . import db

    with db.get_db().cursor() as cur:
        cur.execute("SELECT id, status FROM crm_v3_campanhas WHERE status IN ('enviando', 'preparando')")
        campanhas = [(int(r["id"]), r["status"]) for r in cur.fetchall()]
        for cid, status in campanhas:
            if status == "enviando":
                _destravar_presos(cur, cid)
    db.get_db().commit()
    for cid, status in campanhas:
        if status == "preparando":
            iniciar_preparo(cid)
        else:
            iniciar(cid)


# ---------------------------------------------------------------- teste e progresso

def enviar_teste(email_destino: str, corpo: str, assunto: str, prefs: Dict[str, Any],
                 nome_executivo: str, email_executivo: str, nome_destino: str,
                 destaques: Optional[List[str]] = None) -> Dict[str, Any]:
    from .services.brevo_service import BrevoService

    corpo = personalizar(corpo, nome_destino)
    assunto = personalizar(assunto, nome_destino)
    html_, texto = montar_html(corpo, prefs, nome_executivo, email_executivo, email_destino, destaques=destaques,
                               nome_destino=nome_destino, assunto=assunto)
    from . import leads_v3_email as email_mail
    nome_de = email_mail.nome_remetente(prefs, nome_executivo) or email_executivo
    return BrevoService().enviar_email(
        to_email=email_destino, to_name=nome_destino, subject=f"[TESTE] {assunto}",
        html_content=html_, text_content=texto,
        reply_to={"name": nome_de, "email": email_executivo},
        sender={"name": nome_de, "email": email_executivo}, tags=[TAG + "-teste"],
    )


_DATAS_ENVIO = ("enviado_em", "aberto_em", "clicado_em", "respondeu_em", "bounce_em", "optout_em")


def _datas_iso(linha: Dict[str, Any], campos=_DATAS_ENVIO) -> Dict[str, Any]:
    for k in campos:
        linha[k] = linha[k].isoformat(timespec="minutes") if linha.get(k) else None
    return linha


def progresso(cur, campanha_id: int) -> Dict[str, Any]:
    cur.execute("SELECT status FROM crm_v3_campanhas WHERE id = %s", (campanha_id,))
    camp = cur.fetchone() or {}
    cur.execute("""
        SELECT e.id, e.id_contato, e.id_cliente, e.nome, e.email, e.status, e.erro, e.assunto, e.texto_final,
               e.enviado_em, e.aberto_em, e.clicado_em, e.respondeu_em, e.bounce_em, e.optout_em,
               COALESCE(NULLIF(TRIM(c.nome_fantasia), ''), c.razao_social) AS conta
          FROM crm_v3_campanha_envios e
          LEFT JOIN tbl_cliente c ON c.id_cliente = e.id_cliente
         WHERE e.id_campanha = %s ORDER BY e.id
    """, (campanha_id,))
    linhas = [_datas_iso(dict(r)) for r in cur.fetchall()]
    cont = {"preparando": 0, "pronta": 0, "fila": 0, "enviando": 0, "enviado": 0, "erro": 0, "pulado": 0, "abertos": 0, "clicados": 0,
            "respondeu": 0, "bounce": 0, "optout": 0}
    for r in linhas:
        cont[r["status"]] = cont.get(r["status"], 0) + 1
        cont["abertos"] += bool(r["aberto_em"])
        cont["clicados"] += bool(r["clicado_em"])
        cont["respondeu"] += bool(r["respondeu_em"])
        cont["bounce"] += bool(r["bounce_em"])
        cont["optout"] += bool(r["optout_em"])
    return {"campanha": camp.get("status"), "contagem": cont, "envios": linhas}


def listar_campanhas(cur, executivo_id: int) -> List[Dict[str, Any]]:
    """Campanhas do executivo que já saíram do rascunho (preparo, pronta, enviando, enviada), mais recentes
    primeiro, com os números de cada uma. Canceladas ficam de fora."""
    cur.execute("""
        SELECT c.id, c.status, c.oferta->>'nome' AS oferta, c.criado_em, c.enviado_em, c.atualizado_em,
               COUNT(e.id) FILTER (WHERE e.status = 'enviado') AS enviados,
               COUNT(e.id) FILTER (WHERE e.status IN ('pronta', 'fila', 'enviando', 'preparando')) AS pendentes,
               COUNT(e.id) FILTER (WHERE e.status = 'erro') AS erros,
               COUNT(e.aberto_em) AS abertos, COUNT(e.clicado_em) AS clicados,
               COUNT(e.respondeu_em) AS responderam, COUNT(e.bounce_em) AS bounces, COUNT(e.optout_em) AS sairam
          FROM crm_v3_campanhas c
          LEFT JOIN crm_v3_campanha_envios e ON e.id_campanha = c.id
         WHERE c.id_executivo = %s AND c.status IN ('preparando', 'pronta', 'enviando', 'enviada')
         GROUP BY c.id
         ORDER BY COALESCE(c.enviado_em, c.atualizado_em) DESC
    """, (executivo_id,))
    return [_datas_iso(dict(r), ("criado_em", "enviado_em", "atualizado_em")) for r in cur.fetchall()]


def historico_contato(cur, id_contato: int, executivo_id: int) -> Dict[str, Any]:
    """Linha do tempo de uma pessoa nas campanhas do executivo: cada e-mail, o texto enviado e o que aconteceu
    depois (abriu, clicou, respondeu, voltou, saiu). Mais recente primeiro."""
    cur.execute("""
        SELECT e.id, e.id_campanha, e.status, e.erro, e.assunto, e.texto_final, e.nome, e.email,
               e.enviado_em, e.aberto_em, e.clicado_em, e.respondeu_em, e.bounce_em, e.optout_em,
               c.oferta->>'nome' AS oferta, c.status AS campanha_status,
               COALESCE(NULLIF(TRIM(cl.nome_fantasia), ''), cl.razao_social) AS conta
          FROM crm_v3_campanha_envios e
          JOIN crm_v3_campanhas c ON c.id = e.id_campanha
          LEFT JOIN tbl_cliente cl ON cl.id_cliente = e.id_cliente
         WHERE e.id_contato = %s AND c.id_executivo = %s AND c.status IN ('preparando', 'pronta', 'enviando', 'enviada')
         ORDER BY e.enviado_em DESC NULLS FIRST, e.id DESC
    """, (id_contato, executivo_id))
    envios = [_datas_iso(dict(r)) for r in cur.fetchall()]
    pessoa = {"nome": envios[0]["nome"], "email": envios[0]["email"], "conta": envios[0]["conta"]} if envios else None
    if not pessoa:
        cur.execute("""
            SELECT p.nome_completo AS nome, p.email,
                   COALESCE(NULLIF(TRIM(cl.nome_fantasia), ''), cl.razao_social) AS conta
              FROM tbl_contato_cliente p LEFT JOIN tbl_cliente cl ON cl.id_cliente = p.pk_id_tbl_cliente
             WHERE p.id_contato_cliente = %s
        """, (id_contato,))
        pessoa = dict(cur.fetchone() or {}) or None
    return {"pessoa": pessoa, "envios": envios}


# ---------------------------------------------------------------- eventos da Brevo

_EVENTO_CAMPO = {
    "opened": "aberto_em", "unique_opened": "aberto_em", "proxy_open": "aberto_em", "unique_proxy_open": "aberto_em",
    "click": "clicado_em",
    "hard_bounce": "bounce_em", "soft_bounce": "bounce_em", "blocked": "bounce_em", "invalid_email": "bounce_em",
    "unsubscribed": "optout_em", "spam": "optout_em",
}


def aplicar_evento_brevo(cur, evento: Dict[str, Any]) -> bool:
    """Marca abertura, clique, bounce ou descadastro no envio de campanha. False se o message-id não é desta tela."""
    mid = str(evento.get("message-id") or evento.get("messageId") or "").strip()
    nome = str(evento.get("event") or "").strip().lower()
    campo = _EVENTO_CAMPO.get(nome)
    if not mid or not campo:
        return False
    cur.execute(f"""
        UPDATE crm_v3_campanha_envios SET {campo} = COALESCE({campo}, NOW())
         WHERE brevo_message_id = %s RETURNING email
    """, (mid,))
    linha = cur.fetchone()
    if linha and campo == "optout_em":
        registrar_descadastro(cur, linha["email"], origem="brevo")
    return bool(linha)
