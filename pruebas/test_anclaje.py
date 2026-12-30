"""
Prueba del ANCLAJE POR HERRAMIENTA cuando es la salvaguarda decisiva.

Caso que cubre: el turno empieza en un perfil de NUBE (la lista de términos no ha
saltado y el orquestador ha elegido mal) y una herramienta sensible se ejecuta. Desde
ese momento, todas las llamadas deben ir al modelo local.

Son reales el router, el estado del turno y el código de las cuatro herramientas
sensibles. Son simulados los modelos (no se llama a ningún proveedor) y la ejecución de
comandos del sistema (no se lee ningún dato). No sustituye a una prueba del agente
completo con modelos reales.

Uso, desde la carpeta `Agente/` y con sus dependencias instaladas:
    python -m pytest ../pruebas/test_anclaje.py
"""
import asyncio
import os
import sys
from pathlib import Path

import pytest

os.environ["OLLAMA_ENABLED"] = "true"
sys.path.insert(0, os.environ.get("AGENTE_DIR") or str(Path(__file__).resolve().parents[1] / "Agente"))

from langchain_core.messages import AIMessage  # noqa: E402

from router import config, fallback, metrics  # noqa: E402
from tools import security  # noqa: E402

HERRAMIENTAS = ["check_ssh_attempts", "auth_failures_monitor", "check_firewall_rules", "listening_ports"]
PERFILES_NUBE = [p for p in config.PROFILES if p != config.PRIVACY_PROFILE]


class ModeloSimulado:
    """Apunta qué modelo se ha usado y responde. No llama a ningún proveedor."""

    def __init__(self, spec, usados):
        self.spec, self.usados = spec, usados

    async def ainvoke(self, mensajes, **_):
        self.usados.append(self.spec)
        return AIMessage(content="ok")


@pytest.fixture
def entorno(monkeypatch):
    estado = {"usados": [], "local_vivo": True, "perfil_al_leer": []}
    monkeypatch.setattr(fallback, "_get_model", lambda spec, t: ModeloSimulado(spec, estado["usados"]))
    monkeypatch.setattr(fallback, "_ollama_alive", lambda: estado["local_vivo"])

    def comando(cmd, timeout=0):          # sustituye a run/run_sudo: anota el perfil y no ejecuta nada
        estado["perfil_al_leer"].append(metrics.current_profile())
        return "ok", 0, "", ""

    monkeypatch.setattr(security, "run", comando)
    monkeypatch.setattr(security, "run_sudo", comando)
    monkeypatch.setattr(security, "which", lambda _: "/usr/bin/simulado")
    return estado


def es_local(spec):
    return spec.startswith("ollama:")


async def turno(perfil, herramienta):
    """Llamada al modelo → herramienta sensible en un hilo, como en el agente → otra llamada."""
    metrics.start_turn(perfil)
    router = fallback.FallbackChatModel()
    await router._agenerate([AIMessage(content="pregunta sin términos sensibles")])
    t = getattr(security, herramienta)
    await asyncio.to_thread(getattr(t, "func", None) or t)
    cambio = metrics.set_profile(perfil)  # el orquestador intenta volver a la nube
    await router._agenerate([AIMessage(content="resultado con el dato sensible")])
    return cambio


@pytest.mark.parametrize("herramienta", HERRAMIENTAS)
@pytest.mark.parametrize("perfil", PERFILES_NUBE)
def test_el_anclaje_corrige_un_turno_de_nube(entorno, perfil, herramienta):
    cambio = asyncio.run(turno(perfil, herramienta))
    antes, despues = entorno["usados"]
    assert not es_local(antes)            # el turno iba de verdad por la nube
    assert set(entorno["perfil_al_leer"]) == {config.PRIVACY_PROFILE}  # fijado ANTES de leer
    assert es_local(despues)              # lo siguiente, con el dato, va a local
    assert cambio is False                # y el orquestador ya no puede cambiarlo


@pytest.mark.parametrize("herramienta", HERRAMIENTAS)
@pytest.mark.parametrize("perfil", PERFILES_NUBE)
def test_sin_modelo_local_se_niega(entorno, perfil, herramienta):
    entorno["local_vivo"] = False
    with pytest.raises(RuntimeError, match="PRIVACIDAD"):
        asyncio.run(turno(perfil, herramienta))
    assert len(entorno["usados"]) == 1    # solo la llamada anterior a la lectura
