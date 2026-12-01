"""Job periódico: reconcilia pagamentos PENDENTES e expira pedidos sem pagamento."""
import asyncio
import logging

from starlette.concurrency import run_in_threadpool

from app.database import SessionLocal
from app.services import pagamento_service, pedido_service

log = logging.getLogger("api.jobs")


def executar_ciclo() -> dict:
    db = SessionLocal()
    try:
        pendentes = pagamento_service.reconciliar_pendentes(db)
        expirados = pedido_service.expirar_vencidos(db)
        if pendentes or expirados:
            log.info("job: %d pagamento(s) pendente(s) verificados, %d pedido(s) expirado(s)", pendentes, expirados)
        return {"pagamentosVerificados": pendentes, "pedidosExpirados": expirados}
    finally:
        db.close()


async def loop_periodico(intervalo: int) -> None:
    while True:
        await asyncio.sleep(intervalo)
        try:
            await run_in_threadpool(executar_ciclo)
        except Exception:  # o job nunca pode derrubar a API
            log.exception("falha no job de reconciliação")
