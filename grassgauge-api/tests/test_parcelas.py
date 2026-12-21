from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from api.main import app
from dominio.stock import prorrateo as _prorrateo
from tests.conftest import auth_headers

client = TestClient(app)

POLI = {
    "type": "Polygon",
    "coordinates": [[[-61.0, -16.0], [-61.0, -15.9], [-60.9, -15.9], [-60.9, -16.0], [-61.0, -16.0]]],
}


def _mock_conn_fetchone(return_value):
    mock_conn = MagicMock()
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_engine.begin.return_value.__enter__.return_value = mock_conn
    mock_conn.execute.return_value.fetchone.return_value = return_value
    mock_conn.execute.return_value.fetchall.return_value = []
    return mock_engine, mock_conn


def _mock_begin():
    mock_conn = MagicMock()
    mock_engine = MagicMock()
    mock_engine.begin.return_value.__enter__.return_value = mock_conn
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    return mock_engine, mock_conn


def test_prorrateo_unidades():
    calc = MagicMock(area_neta_ha=10.0, masa_seca_verde=20000.0,
                     masa_seca_muerta=10000.0, masa_seca_total=30000.0)
    pr = _prorrateo(5.0, calc)
    assert pr["tiene_calculo"] is True
    assert pr["estimado_por_prorrateo"] is True
    assert abs(pr["t_ha_total"] - 3.0) < 0.001  # 30000kg/1000/10ha
    assert abs(pr["masa_total_kg"] - 15000.0) < 0.01  # mitad del área
    assert abs(pr["masa_verde_kg"] - 10000.0) < 0.01


def test_prorrateo_sin_calculo():
    pr = _prorrateo(5.0, None)
    assert pr["tiene_calculo"] is False
    assert pr["masa_total_kg"] is None


def test_crear_potrero_geom_invalida_422():
    mala = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1]]]}
    resp = client.post("/api/potreros", json={"nombre": "P1", "finca": "F", "geom": mala},
                       headers=auth_headers(1))
    assert resp.status_code == 422


def test_crear_parcela_estado_invalido_422():
    resp = client.post("/api/potreros/1/parcelas",
                       json={"nombre": "A", "estado": "orbital", "geom": POLI},
                       headers=auth_headers(1))
    assert resp.status_code == 422


def test_crear_parcela_fuera_del_potrero_400():
    pot = MagicMock(id=1, nombre="P1", finca="F")
    chk = MagicMock(dentro=False, valida=True, area_ha=5.0, fuera_m2=10.0)
    with patch("api.routers.parcelas.repo.potrero_del_usuario", return_value=pot), \
         patch("api.routers.parcelas.repo.validar_contenida", return_value=chk):
        resp = client.post("/api/potreros/1/parcelas",
                           json={"nombre": "A", "geom": POLI}, headers=auth_headers(1))
    assert resp.status_code == 400
    assert "dentro del potrero" in resp.json()["detail"]


def test_crear_parcela_borde_snap_tolerancia_201():
    """Un vértice pegado al borde puede quedar a fracción de mm afuera por
    redondeo. Debe aceptarse y guardarse recortado, no fallar con 400."""
    pot = MagicMock(id=1, nombre="P1", finca="F")
    chk = MagicMock(dentro=False, valida=True, area_ha=5.0, fuera_m2=0.0001)
    rec = MagicMock(geom_json=POLI, area_ha=5.0)
    ins = MagicMock(id=11, area_ha=5.0)
    with patch("api.routers.parcelas.repo.potrero_del_usuario", return_value=pot), \
         patch("api.routers.parcelas.repo.validar_contenida", return_value=chk), \
         patch("api.routers.parcelas.repo.geometria_recortada", return_value=rec), \
         patch("api.routers.parcelas.repo.hay_solape", return_value=False), \
         patch("api.routers.parcelas.repo.siguiente_nombre_parcela", return_value="P1_1"), \
         patch("api.routers.parcelas.repo.insertar_parcela", return_value=ins):
        resp = client.post("/api/potreros/1/parcelas",
                           json={"geom": POLI}, headers=auth_headers(1))
    assert resp.status_code == 201


def test_crear_parcela_solapada_409():
    pot = MagicMock(id=1, nombre="P1", finca="F")
    chk = MagicMock(dentro=True, valida=True, area_ha=5.0, fuera_m2=0.0)
    with patch("api.routers.parcelas.repo.potrero_del_usuario", return_value=pot), \
         patch("api.routers.parcelas.repo.validar_contenida", return_value=chk), \
         patch("api.routers.parcelas.repo.hay_solape", return_value=True):
        resp = client.post("/api/potreros/1/parcelas",
                           json={"nombre": "A", "geom": POLI}, headers=auth_headers(1))
    assert resp.status_code == 409


def test_crear_parcela_pisa_exclusion_recorta_201():
    """Pisar exclusión ya no bloquea: se recorta y guarda (201)."""
    pot = MagicMock(id=1, nombre="A1", finca="F")
    chk = MagicMock(dentro=True, valida=True, area_ha=5.0, fuera_m2=0.0)
    rec = MagicMock(geom_json=POLI, area_ha=4.5)
    ins = MagicMock(id=10, area_ha=4.5)
    with patch("api.routers.parcelas.repo.potrero_del_usuario", return_value=pot), \
         patch("api.routers.parcelas.repo.validar_contenida", return_value=chk), \
         patch("api.routers.parcelas.repo.geometria_recortada", return_value=rec), \
         patch("api.routers.parcelas.repo.hay_solape", return_value=False), \
         patch("api.routers.parcelas.repo.siguiente_nombre_parcela", return_value="A1_1"), \
         patch("api.routers.parcelas.repo.insertar_parcela", return_value=ins):
        resp = client.post("/api/potreros/1/parcelas",
                           json={"geom": POLI}, headers=auth_headers(1))
    assert resp.status_code == 201
    assert resp.json()["nombre"] == "A1_1"


def test_crear_parcela_recorte_muy_chico_400():
    pot = MagicMock(id=1, nombre="A1", finca="F")
    chk = MagicMock(dentro=True, valida=True, area_ha=5.0, fuera_m2=0.0)
    rec = MagicMock(geom_json=POLI, area_ha=0.001)
    with patch("api.routers.parcelas.repo.potrero_del_usuario", return_value=pot), \
         patch("api.routers.parcelas.repo.validar_contenida", return_value=chk), \
         patch("api.routers.parcelas.repo.geometria_recortada", return_value=rec):
        resp = client.post("/api/potreros/1/parcelas",
                           json={"geom": POLI}, headers=auth_headers(1))
    assert resp.status_code == 400
    assert "Muy poco" in resp.json()["detail"]


def test_exclusiones_finca_requiere_auth():
    resp = client.get("/api/exclusiones/geojson?finca=F")
    assert resp.status_code == 401


def test_fincas_con_potreros_requiere_auth():
    resp = client.get("/api/potreros/fincas")
    assert resp.status_code == 401


def test_sugerir_nombre_requiere_auth():
    resp = client.get("/api/parcelas/sugerir-nombre?potrero_id=1")
    assert resp.status_code == 401


def test_actualizar_parcela_renombrar_bloqueado_400():
    pa = MagicMock(id=5, potrero_id=1, nombre="A1_1")
    with patch("api.routers.parcelas.repo.obtener_parcela", return_value=pa):
        resp = client.patch("/api/parcelas/5", json={"nombre": "Otro"},
                            headers=auth_headers(1))
    assert resp.status_code == 400
    assert "utom" in resp.json()["detail"]


def test_crear_parcela_rec_none_404():
    pot = MagicMock(id=1, nombre="P1", finca="F")
    chk = MagicMock(dentro=True, valida=True, area_ha=5.0, fuera_m2=0.0)
    eng, _ = _mock_begin()
    with patch("api.routers.parcelas.engine", eng), \
         patch("api.routers.parcelas.repo.potrero_del_usuario", return_value=pot), \
         patch("api.routers.parcelas.repo.validar_contenida", return_value=chk), \
         patch("api.routers.parcelas.repo.geometria_recortada", return_value=None):
        resp = client.post("/api/potreros/1/parcelas",
                           json={"geom": POLI}, headers=auth_headers(1))
    assert resp.status_code == 404
    assert "no existe o no es tuyo" in resp.json()["detail"]


def test_actualizar_parcela_rec_none_404():
    pa = MagicMock(id=5, potrero_id=1, nombre="A1_1")
    chk = MagicMock(dentro=True, valida=True, area_ha=5.0, fuera_m2=0.0)
    eng, _ = _mock_begin()
    with patch("api.routers.parcelas.engine", eng), \
         patch("api.routers.parcelas.repo.obtener_parcela", return_value=pa), \
         patch("api.routers.parcelas.repo.validar_contenida", return_value=chk), \
         patch("api.routers.parcelas.repo.geometria_recortada", return_value=None):
        resp = client.patch("/api/parcelas/5", json={"geom": POLI},
                            headers=auth_headers(1))
    assert resp.status_code == 404
    assert "no existe o no es tuyo" in resp.json()["detail"]


def test_actualizar_parcela_estado_ok_usa_returning():
    pa = MagicMock(id=5, potrero_id=1, nombre="A1_1")
    row = MagicMock(id=5, potrero_id=1, nombre="A1_1", estado="critico", area_ha=4.2)
    eng, conn = _mock_begin()
    conn.execute.return_value.fetchone.return_value = row
    with patch("api.routers.parcelas.engine", eng), \
         patch("api.routers.parcelas.repo.obtener_parcela", return_value=pa) as obtener:
        resp = client.patch("/api/parcelas/5", json={"estado": "critico"},
                            headers=auth_headers(1))
    assert resp.status_code == 200
    data = resp.json()
    assert data["estado"] == "critico"
    assert abs(data["area_ha"] - 4.2) < 0.001
    assert obtener.call_count == 1
    sql = str(conn.execute.call_args[0][0])
    assert "RETURNING" in sql


def test_actualizar_parcela_sin_fila_404():
    pa = MagicMock(id=5, potrero_id=1, nombre="A1_1")
    eng, conn = _mock_begin()
    conn.execute.return_value.fetchone.return_value = None
    with patch("api.routers.parcelas.engine", eng), \
         patch("api.routers.parcelas.repo.obtener_parcela", return_value=pa):
        resp = client.patch("/api/parcelas/5", json={"estado": "optimo"},
                            headers=auth_headers(1))
    assert resp.status_code == 404
    assert "no existe o no es tuyo" in resp.json()["detail"]


def test_crear_parcela_error_no_unico_propaga_500():
    pot = MagicMock(id=1, nombre="P1", finca="F")
    chk = MagicMock(dentro=True, valida=True, area_ha=5.0, fuera_m2=0.0)
    rec = MagicMock(geom_json=POLI, area_ha=5.0)
    orig = SimpleNamespace(
        pgcode="23503", sqlstate="23503",
        diag=SimpleNamespace(constraint_name="fk_otra"),
    )
    err = IntegrityError("INSERT", {}, orig)
    eng, _ = _mock_begin()
    with patch("api.routers.parcelas.engine", eng), \
         patch("api.routers.parcelas.repo.potrero_del_usuario", return_value=pot), \
         patch("api.routers.parcelas.repo.validar_contenida", return_value=chk), \
         patch("api.routers.parcelas.repo.geometria_recortada", return_value=rec), \
         patch("api.routers.parcelas.repo.hay_solape", return_value=False), \
         patch("api.routers.parcelas.repo.siguiente_nombre_parcela", return_value="P1_1"), \
         patch("api.routers.parcelas.repo.insertar_parcela", side_effect=err) as insertar:
        resp = TestClient(app, raise_server_exceptions=False).post(
            "/api/potreros/1/parcelas", json={"geom": POLI}, headers=auth_headers(1))
    assert resp.status_code == 500
    assert insertar.call_count == 1


def test_crear_parcela_nombre_duplicado_reintenta():
    pot = MagicMock(id=1, nombre="P1", finca="F")
    chk = MagicMock(dentro=True, valida=True, area_ha=5.0, fuera_m2=0.0)
    rec = MagicMock(geom_json=POLI, area_ha=5.0)
    ins = MagicMock(id=12, area_ha=5.0)
    orig = SimpleNamespace(
        pgcode="23505", sqlstate="23505",
        diag=SimpleNamespace(constraint_name="uq_parcelas_usuario_potrero_nombre"),
    )
    err = IntegrityError("INSERT", {}, orig)
    eng, _ = _mock_begin()
    with patch("api.routers.parcelas.engine", eng), \
         patch("api.routers.parcelas.repo.potrero_del_usuario", return_value=pot), \
         patch("api.routers.parcelas.repo.validar_contenida", return_value=chk), \
         patch("api.routers.parcelas.repo.geometria_recortada", return_value=rec), \
         patch("api.routers.parcelas.repo.hay_solape", return_value=False), \
         patch("api.routers.parcelas.repo.siguiente_nombre_parcela",
               side_effect=["P1_1", "P1_2"]), \
         patch("api.routers.parcelas.repo.insertar_parcela",
               side_effect=[err, ins]) as insertar:
        resp = client.post("/api/potreros/1/parcelas",
                           json={"geom": POLI}, headers=auth_headers(1))
    assert resp.status_code == 201
    assert resp.json()["nombre"] == "P1_2"
    assert insertar.call_count == 2


def test_crear_parcela_nombre_duplicado_dos_veces_409():
    pot = MagicMock(id=1, nombre="P1", finca="F")
    chk = MagicMock(dentro=True, valida=True, area_ha=5.0, fuera_m2=0.0)
    rec = MagicMock(geom_json=POLI, area_ha=5.0)
    orig = SimpleNamespace(
        pgcode="23505", sqlstate="23505",
        diag=SimpleNamespace(constraint_name="uq_parcelas_usuario_potrero_nombre"),
    )
    err1 = IntegrityError("INSERT", {}, orig)
    err2 = IntegrityError("INSERT", {}, orig)
    eng, _ = _mock_begin()
    with patch("api.routers.parcelas.engine", eng), \
         patch("api.routers.parcelas.repo.potrero_del_usuario", return_value=pot), \
         patch("api.routers.parcelas.repo.validar_contenida", return_value=chk), \
         patch("api.routers.parcelas.repo.geometria_recortada", return_value=rec), \
         patch("api.routers.parcelas.repo.hay_solape", return_value=False), \
         patch("api.routers.parcelas.repo.siguiente_nombre_parcela",
               side_effect=["P1_1", "P1_2"]), \
         patch("api.routers.parcelas.repo.insertar_parcela",
               side_effect=[err1, err2]) as insertar:
        resp = client.post("/api/potreros/1/parcelas",
                           json={"geom": POLI}, headers=auth_headers(1))
    assert resp.status_code == 409
    assert insertar.call_count == 2
