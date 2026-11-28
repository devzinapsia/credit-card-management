# Hoja de ruta — credit_card_management

Fuente funcional: `docs/FRD_Gestion_Tarjetas_Credito_Odoo19_v1.md`.
Circuito real de referencia: `docs/knowledge_export_20261127_1936.zip`
(artículo "Circuito de tarjetas de crédito").
Se trabaja una fase por vez y se para al final de cada una para el OK.

| Fase | Alcance | Bloqueada por (DECISIONS) | UAT | Estado |
|---|---|---|---|---|
| 0 | Investigación, diseño fase 1, documentos de seguimiento | — | — | Hecho (2026-11-27) |
| 1 | Configuración (IA en Ajustes con claves encriptadas, bancos → marcas → tarjetas con diario, titular y dígitos, configuración automática estándar Zinapsia) + tablero + asistente "Nuevo resumen de tarjeta" + lectura con IA (asíncrona, validada, auditada) + grilla de consumos agrupada por tarjeta con filtros FRD 4.4 + estados BORRADOR / EN PROCESO / TERMINADO + bloqueo del resumen cerrado. Sin asientos ni pagos. | D-01 (parcial), D-15 | 01, 02, 03, 04 (sin correo), 15 (relectura), 16 | Terminada (2026-11-27, commit 4d0cc96) |
| 2 | Coincidencia de comprobantes con tolerancia configurable (automática vs sugerida), reprocesamiento idempotente, correo al titular con pendientes, control de diario de pago (el incorrecto se informa, nunca se corrige), pagos automáticos solo con parámetro habilitado. | D-02, D-03, D-04, D-05, D-16 | 04, 05, 06, 07, 08, 09, 10, 15 | Terminada (2026-11-28, commit 55a0c70); decisiones abiertas con valor por defecto seguro |
| 3 | Autorización por consumo (grupo Aprobador), regla "el titular ve solo sus consumos" (D-T18), deuda del empleado por no autorizados. | D-06, D-12 | 11 | Terminada (2026-11-28, commit 3054f99); D-06 como ajuste con valor por defecto "solo informar" |
| 4 | Cuotas, moneda extranjera, cargos e impuestos del banco, cierre del resumen (3 comprobantes al banco según circuito documentado, a validar). | D-07, D-08, D-09, D-10, D-17, D-18 | 12, 13, 14 | Terminada (2026-11-28, commits 7d0cc70 y 90bd6e2); contabilidad apagada por defecto por banco |
| 5 | Casos especiales: reclamos, consumo desconocido, débitos automáticos, notas de crédito. | D-11, D-12, D-13 | — | Terminada (2026-11-28, commit 2b8e15c); solo seguimiento, sin contabilidad automática |

Módulos puente (`auto_install = True`):
- `credit_card_management_l10n_ar` (hecho, fase 4): tipo de documento AFIP en el cierre.
- `credit_card_management_documents` (hecho): el PDF del resumen en Documentos, carpeta por banco.
- `credit_card_management_hr_expense`: si el canal de comprobantes es Gastos (D-03).
