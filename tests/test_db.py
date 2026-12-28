"""Tests de la lógica de db.py. No tocan la base real.

Son pruebas automáticas: se le da un dato al código, se dice qué resultado
se espera y pytest comprueba que coincida. Sirven para enterarse si un cambio
rompió una cuenta. No prueban la página, el bot ni el ESP32.

Se corren con: python -m pytest -v
"""
from datetime import date
from unittest.mock import MagicMock

import pytest

import db


# TEST 1: FECHAS
# Revisa cuándo cae la cuota siguiente. Se ejecuta 4 veces, una por cada fila:
# (fecha inicial, meses a sumar, fecha que debe dar)
@pytest.mark.parametrize("base, meses, esperado", [
    (date(2027, 1, 15), 1, date(2027, 2, 15)),   # caso normal
    (date(2027, 1, 31), 1, date(2027, 2, 28)),   # fin de mes
    (date(2028, 1, 31), 1, date(2028, 2, 29)),   # año bisiesto
    (date(2026, 12, 10), 1, date(2027, 1, 10)),  # cambio de año
])
def test_sumar_meses(base, meses, esperado):
    assert db.sumar_meses(base, meses) == esperado


# PREPARACIÓN (no es un test)
# Reemplaza a Supabase por un objeto falso, así no se tocan los datos reales.
@pytest.fixture
def base_falsa(monkeypatch):
    """Cuota de $1000 con $400 ya pagados, sin conexión a Supabase."""
    cuota = {"id": "cuota-1", "monto": 1000, "pagos": [{"id": "pago-1", "monto": 400}]}
    falsa = MagicMock()
    monkeypatch.setattr(db, "_cuota", lambda prestamo_id, idx: cuota)
    monkeypatch.setattr(db, "sb", lambda: falsa)
    return falsa


# Ayuda: devuelve el monto del pago que el código intentó guardar.
def monto_guardado(base_falsa):
    return base_falsa.table.return_value.insert.call_args.args[0]["monto"]


# TEST 2: PAGO PARCIAL
# Faltan $600 y pagan $100: debe quedar $500 y guardarse un pago de $100.
def test_pago_parcial_devuelve_el_saldo(base_falsa):
    assert db.pagar("p", 0, monto=100) == 500
    assert monto_guardado(base_falsa) == 100


# TEST 3: PAGO TOTAL
# Sin indicar monto ("cobrado"): guarda los $600 que faltan y el saldo queda en 0.
def test_sin_monto_paga_todo_el_saldo(base_falsa):
    assert db.pagar("p", 0) == 0
    assert monto_guardado(base_falsa) == 600


# TEST 4: MONTOS INVÁLIDOS
# Se ejecuta 3 veces: 0, negativo y 601 (un peso más de lo que se debe).
# Tiene que dar error y no guardar nada.
@pytest.mark.parametrize("monto", [0, -50, 601])
def test_rechaza_montos_invalidos(base_falsa, monto):
    with pytest.raises(db.ErrorDatos):
        db.pagar("p", 0, monto=monto)
    base_falsa.table.assert_not_called()
