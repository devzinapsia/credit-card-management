# Registro de decisiones — credit_card_management

Estados: **Abierta** (sin respuesta), **Propuesta** (Zinapsia propone, falta OK),
**Decidida** (con fecha y quién decidió).
Regla: lo abierto o propuesto se implementa solo como parámetro configurable o
gancho aislado con un valor por defecto documentado.

## Definiciones pendientes del FRD (sección 10)

| N.º | Tema | Estado | Fase | Valor por defecto / gancho | Notas |
|---|---|---|---|---|---|
| D-01 | Identificación de tarjeta | Decidida parcialmente (2026-11-27, usuario) | 1 | `_match_card_account()`: últimos dígitos (3–4, por sufijo) dentro de la marca; desempate por nombre del titular. Si los dígitos no coinciden pero el titular sí coincide con una tarjeta de la marca → se propone **tarjeta reemplazada** y el usuario autoriza crear un diario nuevo (asistente). Sin coincidencia → tarjeta vacía + revisión. | Reemplazo por extravío, hurto o renovación. Tarjetas adicionales: siguen abiertas. |
| D-02 | Registro de consumos (¿se crea el comprobante si no existe?) | Abierta | 2 | No se crea ningún comprobante: el módulo solo busca y vincula los existentes. | Knowledge: hoy se cargan a mano y se pagan con el diario de la tarjeta. |
| D-03 | Canal de comprobantes del empleado | Abierta | 2/3 | Fase 2: pedido por correo. Fase 3: el titular puede responder y adjuntar en el consumo (chatter). | `hr_expense` no está en pi; `documents` sí. |
| D-04 | Pago automático | Abierta | 2 | Parámetro "Permitir generar pagos" apagado por defecto. Cuando se enciende: solo administradores, solo con un botón explícito, solo si el comprobante vinculado está publicado, sin pagos, en la misma moneda y con residual = consumo ± tolerancia. El pago se vincula al consumo. | |
| D-05 | Diario de tarjeta / pasivo | Decidida (2026-11-27, usuario: circuito knowledge como base) | 2 | Un diario `credit` por tarjeta física; cuenta pasivo por banco+marca. | Así está en pi (41 diarios). |
| D-06 | Deuda del empleado por no autorizado | Abierta | 3 | Ajuste por compañía: "Solo informar" (por defecto) o "Asiento contable" (debe: cuenta a cobrar al empleado, con el contacto laboral del empleado; haber: cuenta de recupero; diario de varios; fecha de cierre del resumen; en borrador salvo que se configure publicar). Si la decisión cambia: el borrador se elimina, el publicado se revierte. Recupero (haberes, transferencia, recibo): sin definir, fuera del módulo. | Gancho `_employee_debt_vals()`. |
| D-07 | Cuotas | Abierta | 4 | Ajuste "Comprobantes de cuotas": un documento por la compra completa (por defecto; la cuota 1 busca factura por cuota × cantidad, las siguientes reutilizan el comprobante de la compra original de un resumen anterior) o uno por cuota. Cuota posterior sin antecedente → a revisar, sin crear ni pagar nada. Las cuotas nunca generan pagos automáticos. | Gancho `_installment_purchase_amount()`, `_find_installment_origin()`. |
| D-08 | USD | Decidida como base (2026-11-27) | 4 | Documentos del cierre por moneda: consumos en dólares en documento aparte (moneda original del consumo); gastos en dólares también aparte. | Tipo de cambio y diferencia de cotización al pagar: los resuelve el pago estándar de Odoo (sin tratamiento especial). |
| D-09 | Factura del banco | Decidida como base (2026-11-27) | 4 | Documento de gastos e impuestos con las líneas del pie del resumen; cuenta por tipo (gastos / impuestos por defecto) y reglas por palabra clave (IVA, PERCEP, IIBB…). Sin cálculo de impuestos (importes tal como figuran). Con `l10n_ar`: tipo de documento 39 por defecto (módulo puente). | El tratamiento fiscal detallado sigue en D-18. |
| D-10 | Pago del resumen | Decidida como base (2026-11-27) | 4 | Por banco: "No registrar" (por defecto) o "Un pago por moneda" desde el diario del banco, con fecha de vencimiento, solo con los documentos publicados y por un administrador. | |
| D-11 | Reclamos | Abierta | 5 | Seguimiento sin contabilidad: estado de reclamo (abierto / reconocido / rechazado / devuelto), referencia del banco, usuario, fechas y notas; se puede seguir con el resumen terminado. La devolución de un resumen posterior se vincula (sugerida automáticamente si coincide importe, tarjeta y comercio); resolver el reclamo es manual. Si había deuda del empleado, se marca para revisión, nunca se cambia. | Gancho `_on_claim_refunded()`. |
| D-12 | Consumo desconocido | Abierta | 5 | Es el reclamo (separado de la autorización). Por defecto se puede cerrar con reclamos abiertos y el consumo reclamado se contabiliza en el cierre (el banco lo cobra); ambos son ajustes. | Gancho en `_closing_lines()`. |
| D-13 | Débitos automáticos | Abierta | 5 | Tipo de línea "Débito automático" (la IA lo reconoce; esquema v2); su comprobante se busca como el de una compra (facturas recurrentes); va a consumos en el cierre. Sin integración con Seguros (módulo no identificado). | |
| D-14 | Formatos bancarios | Decidida (2026-11-27) | 1 | Prompt general + instrucciones por marca. Primeros formatos: BBVA Visa, Credicoop Cabal, Credicoop Visa, Galicia Visa. | PDFs de ejemplo en `docs/pdfsextractos/` (fuera de git). Los tests usan datos sintéticos. |
| D-15 | Volumen y frecuencia | Abierta | 1 (costos) | Límites de tamaño y páginas en Ajustes. | |
| D-16 | Correo de pedido de comprobantes | Abierta | 2 | Botón "Pedir comprobantes" (en proceso). Envío automático al iniciar el proceso apagado por defecto. Remitente: el de la compañía; destinatario: contacto laboral del empleado; plazo configurable (5 días). Sin copia (pendiente). | |
| D-17 | Cierre con pendientes / excepciones | Abierta | 1-4 | `_check_can_close()`: lectura terminada, tarjetas identificadas, autorizaciones resueltas (ajuste, encendido), pagos con diario incorrecto revisados (ajuste, encendido), comprobantes encontrados (ajuste, apagado), totales cuadrados y configuración completa si se crean documentos. Cerrar con excepciones justificadas: no implementado. | |
| D-18 | Monedas e impuestos | Abierta | 4 | Impuestos del resumen a cuentas por regla de palabra clave; sin crédito fiscal calculado (los documentos quedan en borrador para que Contabilidad ajuste). | |

## Supuestos funcionales del FRD

| Ref. | Supuesto | Estado |
|---|---|---|
| FRD 3 | Canal de carga de comprobantes | Abierto (= D-03) |
| FRD 3 | Seis roles | Decidido 2026-11-27 (usuario P6): dos grupos, **Administrador** (todo + ajustes) y **Usuario** (todo menos ajustes). Aprobador / titular se reabren en la fase 3 si hacen falta. |
| FRD 5.3 | Proveedor en Ajustes; token administrado por configuración; sin rotación | Decidido 2026-11-27 (P8, P9) |
| FRD 5.6 | Deuda del empleado por documento separado | Abierto (= D-06) |
| FRD 5.8 | Cierre con excepciones justificadas | Abierto para la fase 4 |

## Decisiones técnicas

| Id | Decisión | Estado | Fecha |
|---|---|---|---|
| D-T01 | No depender del módulo Enterprise `ai` (OEEL-1, sin Claude). Capa propia: clase base + un adaptador por proveedor. | Decidida | 2026-11-27 |
| D-T02 | HTTP con `requests` (sin SDK de proveedores). | Decidida (usuario P1) | 2026-11-27 |
| D-T03 | Releer un resumen nunca borra consumos: los que no vuelven a aparecer quedan `in_last_reading = False` + a revisar. | Decidida | 2026-11-27 |
| D-T04 | La respuesta cruda de la IA se guarda enmascarada (secuencias de 13–19 dígitos → últimos 4). | Decidida | 2026-11-27 |
| D-T05 | Claves de los proveedores **encriptadas** (Fernet, `cryptography`) en parámetros del sistema; nunca se envían al navegador; se muestran como `••••abcd`. Llave de encriptación: opción `credit_card_management_key` del archivo de configuración de Odoo si existe; si no, derivada de `database.secret`. En ese segundo caso la encriptación protege contra exportaciones, logs y lecturas del parámetro, no contra alguien con acceso completo a la base. | Decidida (usuario P8) | 2026-11-27 |
| D-T06 | Lectura asíncrona: el botón encola y dispara un cron; cada resumen se procesa en un savepoint; si falla, el error y el registro de IA se guardan igual. | Decidida | 2026-11-27 |
| D-T07 | Modelos por defecto (editables en Ajustes), de gama económica a pedido del usuario: Claude `claude-sonnet-5-5`, Gemini `gemini-3.8-flash` (estable; `gemini-2.5-*` se retira el 01/12/2026), OpenAI `gpt-6.2-sol`. Las API se cobran por uso (tokens), no por plan mensual. | Decidida (usuario, "modelos de planes baratos") | 2026-11-27 |
| D-T08 | Indicadores de comprobante, pago y autorización existen desde la fase 1 con valor por defecto; su lógica llega en fases 2 y 3. | Decidida | 2026-11-27 |
| D-T09 | Estructura: Banco (diario bancario, proveedor, tolerancia) → Marca (cuenta pasivo, instrucciones de lectura) → Tarjeta (diario `credit`, empleado, dígitos). Un resumen = una marca de un banco. | Decidida (usuario P13) | 2026-11-27 |
| D-T10 | Nombre del resumen: `<Banco>/<AAAA-MM>` del mes de cierre; si el banco tiene más de una marca, `<Banco> <Marca>/<AAAA-MM>` para no repetir. | Decidida (usuario P10, ajuste por marcas) | 2026-11-27 |
| D-T11 | Período: fecha desde / hasta. Vencimiento obligatorio en el asistente. | Decidida (usuario P4, P12) | 2026-11-27 |
| D-T12 | Tolerancia de totales configurable por banco (por defecto 0,01). | Decidida (usuario P11) | 2026-11-27 |
| D-T13 | Configuración automática "estándar Zinapsia": lee los diarios `credit` con nombre "Tarjeta de crédito - Marca - Banco - Titular (dígitos)", propone bancos, marcas, tarjetas, empleado, proveedor del banco y diario bancario; el usuario revisa antes de confirmar. Es idempotente. | Decidida (usuario P13) | 2026-11-27 |
| D-T14 | Aplicación propia con Tablero, Nuevo resumen, Resúmenes, Consumos y Ajustes (formulario propio, ver D-T21). | Decidida (usuario P5) | 2026-11-27 |
| D-T15 | Al desinstalar, un `uninstall_hook` borra los parámetros `credit_card_management.*`, incluida la clave encriptada. | Decidida | 2026-11-27 |
| D-T16 | Los problemas que detecta la lectura van a "Problemas detectados" (`ai_review_reason`, de la IA, se recalcula en cada lectura); las "Observaciones" (`review_reason`) son solo del usuario y ninguna lectura las toca. Una relectura vuelve a marcar "a revisar" solo si cambió un dato material de la línea (fecha, comercio, importe, moneda, tipo, cuota, dígitos). | Decidida | 2026-11-27 |
| D-T17 | Un timeout del proveedor no se reintenta (la llamada pudo haberse cobrado). Una lectura que queda "Leyendo" más de 60 minutos pasa a error, sin reenviar el PDF. | Decidida | 2026-11-27 |
| D-T18 | Grupos Titular y Aprobador (privilegio "Titulares de tarjetas de crédito"; el Aprobador implica Titular). El titular ve solo sus consumos (solo lectura) y puede responder en ellos; el aprobador ve y decide sobre las tarjetas donde figura como aprobador (por defecto el usuario del jefe del empleado). Nadie, salvo un Usuario de tarjetas, decide sobre su propia tarjeta. | Decidida (usuario: fase 3); implementada | 2026-11-28 |
| D-T19 | Clave estable de cada consumo: dígitos + fecha + importe + moneda + ordinal. El texto del comercio no forma parte de la clave (la IA puede escribirlo distinto en cada lectura); un cambio de texto actualiza la línea. | Decidida | 2026-11-27 |
| D-T20 | El número del resumen queda fijo cuando sale de borrador: un cambio posterior del banco (código, nueva marca) no renombra resúmenes en proceso o terminados. | Decidida | 2026-11-27 |
| D-T21 | El Administrador del módulo maneja todos los ajustes, clave de IA incluida (decisión del usuario, sobre la regla general del CLAUDE.md). Formulario de ajustes propio (`credit.card.settings`), para no darle acceso a los ajustes de las demás apps. La clave sigue encriptada y nunca vuelve al navegador. | Decidida (usuario) | 2026-11-28 |
| D-P2-01 | Búsqueda de comprobante: 1) pagos del diario de la tarjeta por importe (± tolerancia) y fecha (± ventana) → su factura; 2) facturas/recibos de proveedor publicados por importe y fecha; varias coincidencias se acotan por el nombre del comercio vs. proveedor. Un comprobante o pago ya usado por otro consumo no se vuelve a proponer. Valores por defecto: ventana 7 días, tolerancia 0,01, vinculación automática encendida. | Propuesta (a validar) | 2026-11-28 |
| D-P2-02 | Las cuotas no se buscan en la fase 2 (el comprobante es por el total de la compra): se resuelven en la fase 4 contra la compra original. | Decidida | 2026-11-28 |
| D-P2-03 | Verificado en pi (en seco): un pago real con diario de tarjeta encuentra su factura y queda "pagado con el diario de la tarjeta"; varios pagos iguales el mismo día quedan "a revisar" con las candidatas. | Hecho | 2026-11-28 |
| D-P3-01 | Para terminar un resumen, por defecto no puede quedar ningún consumo con autorización pendiente (mínimo de FRD 5.8). Configurable. "Cerrar con excepciones justificadas" (supuesto FRD 5.8) no está implementado. | Propuesta (a validar) | 2026-11-28 |
| D-P3-02 | Canal mínimo de comprobantes (D-03): el titular responde y adjunta en el chatter del consumo (acceso de lectura alcanza para publicar). Sin portal. | Propuesta (a validar) | 2026-11-28 |
| D-P4-01 | Documentos del cierre por banco: apagados por defecto; en borrador salvo "Publicar"; consumos = compras, cuotas y devoluciones de todas las tarjetas (autorizadas o no: la empresa paga todo el resumen); gastos = comisiones, impuestos e intereses; los pagos del período anterior y el saldo anterior nunca se contabilizan de nuevo. Fecha = cierre, vencimiento = vencimiento del resumen, proveedor = banco. | Propuesta (según el circuito documentado) | 2026-11-28 |
| D-P4-02 | Campo nuevo en `account.move`: `credit_card_statement_id` (y el tipo de documento del resumen), solo lectura, sin columna ni filtro en las vistas de facturas; se accede desde el resumen. | Propuesta (pregunta "always ask" pendiente: ¿filtro / agrupación en facturas?) | 2026-11-28 |
| D-P4-03 | Módulo puente `credit_card_management_l10n_ar` (auto_install): tipo de documento AFIP en los documentos del cierre cuyo diario usa documentos (gastos: 39 por defecto). | Decidida | 2026-11-28 |
| D-P5-01 | Devoluciones (FRD 9.5): el comprobante de una devolución se busca entre notas de crédito de proveedor publicadas; la devolución se vincula a la compra original de un resumen anterior (misma tarjeta, importe y comercio). | Propuesta (a validar) | 2026-11-28 |

