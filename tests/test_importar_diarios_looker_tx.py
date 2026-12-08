import pytest

from aicentralv2 import db


class _Cursor:
    def __init__(self, respostas, falhar_em=None):
        self.respostas = list(respostas)
        self.sql = []
        self.falhar_em = falhar_em

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.sql.append(sql)
        if self.falhar_em is not None and len(self.sql) == self.falhar_em:
            raise RuntimeError("falha simulada")
        self._ultimo = self.respostas.pop(0) if self.respostas and "SELECT" in sql else None

    def fetchone(self):
        return self._ultimo


class _Conn:
    def __init__(self, cursor):
        self._cursor = cursor
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return self._cursor

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


DIARIOS = [{"id_pi": 1, "id_campanha": 2, "data_evento": "2026-11-25", "atingido": "11184",
            "gasto": None, "dif_atingido": "11184", "dif_gasto": None}]


def test_importacao_grava_tudo_em_uma_transacao(monkeypatch):
    cur = _Cursor([{"id_campanha": 2}, None])
    conn = _Conn(cur)
    monkeypatch.setattr(db, "get_db", lambda: conn)
    assert db.importar_diarios_campanha_looker(2, DIARIOS, 11184) == 1
    assert conn.commits == 1 and conn.rollbacks == 0
    assert any("FOR UPDATE" in s for s in cur.sql)
    assert any("INSERT INTO cadu_pi_camp_diarios" in s for s in cur.sql)


def test_campanha_com_diarios_recusa_sem_gravar(monkeypatch):
    cur = _Cursor([{"id_campanha": 2}, {"x": 1}])
    conn = _Conn(cur)
    monkeypatch.setattr(db, "get_db", lambda: conn)
    with pytest.raises(ValueError):
        db.importar_diarios_campanha_looker(2, DIARIOS, 11184)
    assert conn.commits == 0 and conn.rollbacks == 1
    assert not any("INSERT" in s for s in cur.sql)


def test_falha_no_meio_desfaz_tudo(monkeypatch):
    cur = _Cursor([{"id_campanha": 2}, None], falhar_em=3)
    conn = _Conn(cur)
    monkeypatch.setattr(db, "get_db", lambda: conn)
    with pytest.raises(RuntimeError):
        db.importar_diarios_campanha_looker(2, DIARIOS, 11184)
    assert conn.commits == 0 and conn.rollbacks == 1
