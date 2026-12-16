# Progreso — credit_card_management

Última actualización: 2026-11-27. Rama: `19.0`.

## Dónde estamos
El usuario autorizó (2026-11-28) avanzar con las fases 2 a 5 y commitear sin
pedir permiso, sin push. Las definiciones abiertas se implementan como
parámetros apagados o ganchos aislados (ver DECISIONS).
- Fase 1: `4d0cc96`. Ajustes del módulo para su administrador: `ef5f124`.
- Fase 2 (comprobantes y pagos): `55a0c70`, 19.0.1.1.0, 63 tests en verde,
  ciclo en pi_ccm OK.
- Fase 3 (autorización, deuda del empleado, titular y aprobador): `3054f99`,
  19.0.1.2.0, 71 tests en verde, ciclo en pi_ccm OK.
- Fase 4 (cuotas, moneda extranjera, cierre con documentos y pago del resumen):
  `7d0cc70`, 19.0.1.3.0, 80 tests en verde; puente `credit_card_management_l10n_ar`
  `90bd6e2` (test en `ccm_ar_test`, base de pruebas con `l10n_ar`; la suite del
  módulo base también pasa ahí). Ciclos en pi_ccm OK (el puente se instala solo).
- Fase 5 (reclamos, consumo desconocido, débitos automáticos, devoluciones):
  `2b8e15c`, 19.0.1.4.0. Antes, `5fea796` corrige la moneda de la deuda del
  empleado (bug de la fase 3 que encontró un test de la fase 5).
- Después de la fase 5 (revisión final):
  - `21342ef` [FIX]: titulares y aprobadores ya no tienen acceso a los
    resúmenes (con lectura veían el PDF y el chatter con los consumos de
    todos).
  - `16bce54`: impuesto configurable en las líneas de gastos (hallazgo en pi,
    ver D-18).
- **Estado final**: las 5 fases implementadas, 19.0.1.4.1. 90 tests en verde
  en `ccm_test` y 91 en `ccm_ar_test` (con `l10n_ar` y el puente). Ciclo instalar / verificar /
  desinstalar / reinstalar OK en `pi_ccm` para los dos módulos. Sin push a
  `origin/19.0`.
- **Tests en `pi_ccm`**: no se pueden correr con el código local desde la
  fase 2. Los tests crean una compañía con plan de cuentas, y la base de
  odoo.sh es de un Odoo 19 más nuevo (`shared_to_branches` es texto y la
  regla de diarios usa `legal_entity_root_id`). Lo que se validó con los
  módulos reales de pi, como superusuario y con rollback:
  - configuración automática sobre los 41 diarios;
  - comprobantes contra pagos reales;
  - generación de pago con `account_payment_pro`;
  - documentos del cierre de Galicia según el circuito: GNF, FACCP con tipo
    39 y cada impuesto en su cuenta;
  - pago del resumen: un pago por moneda desde BGA1, numerado "OP-X";
  - deuda del empleado y su reversión.

- Después: `c997138` [FIX] lectura de PDF sin `pypdf` (odoo.sh solo trae
  PyPDF2), 19.0.1.4.2; puente `credit_card_management_documents` (PDF del
  resumen en Documentos). Base de tests con Documentos: `ccm_docs_test`
  (config `pi_ccm_20261127/ccm_docs_test.conf`, con Enterprise).

## Para revisar con el usuario
1. Decisiones abiertas implementadas con valor por defecto (ver DECISIONS):
   D-02, D-03, D-04, D-06, D-07, D-11, D-12, D-13, D-16, D-17, D-18 y las
   propuestas D-P2-01, D-P3-01, D-P3-02, D-P4-01, D-P4-02, D-P5-01.
2. Campos nuevos en modelos existentes ("always ask" pendiente):
   `account.move.credit_card_statement_id` (¿filtro o agrupación en facturas?)
   y `res.company.credit_card_debt_*`.
3. D-18 con Contabilidad: cómo se arma el comprobante fiscal de gastos del
   banco (IVA calculado sobre comisiones, percepciones), porque en pi el 39 A
   no se puede publicar con "IVA No Corresponde".
4. D-P2-04: talonario de los pagos generados con el diario de la tarjeta.
5. Prueba real con IA: hace falta una clave y el OK explícito para enviar un
   PDF real a un proveedor. Pendientes de confirmar en vivo: el campo de
   esquema de Gemini, los nombres de `usage` de OpenAI y la calidad de
   lectura de los 4 formatos.
6. Datos de pi a corregir antes de la configuración automática (ver abajo).
7. Push a `origin/19.0`.

## Entorno local (esta máquina)
- Rutas: `~/.claude/local-paths.env` (todas las claves presentes).
- Odoo 19 Community: `$ODOO_19_SRC` (commit 40e9be2b5, 2026-11-10); Enterprise en
  `$ODOO_19_ENTERPRISE_SRC` (3f0044c6d, 2026-11-12).
- **Base limpia de tests**: `ccm_test` (solo dependencias del módulo, sin demo).
  Config durable: `$ZINAPSIA_DB_BACKUPS_ROOT/pi_ccm_20261127/ccm_test.conf`.
  Python: `$ODOO_19_SRC/venv19/bin/python`.
  `odoo-bin -c <ccm_test.conf> -d ccm_test -u credit_card_management --test-tags /credit_card_management --stop-after-init`
- **Base de tests con Argentina**: `ccm_ar_test` (mismo `ccm_test.conf`), con
  `credit_card_management_l10n_ar` instalado.
- **Base con datos reales**: `pi_ccm`, restaurada del backup
  `devzinapsia-pi-main-35851372_2026-11-26_222653_test_nofs.zip`, neutralizada,
  sin filestore. Config: `$ZINAPSIA_DB_BACKUPS_ROOT/pi_ccm_20261127/odoo_local.conf`.
  **Python: `$ZINAPSIA_DB_BACKUPS_ROOT/grupolara_20261029/venv/bin/python`**: es el
  único venv local con `aeroolib`, que necesita `report_aeroo` de adhoc.
- **Diferencia de versión**: la base de pi viene de un Odoo 19 más nuevo
  (odoo.sh, 26/11) que el código local (10/11). Ejemplos: la regla
  "Journal multi-company" usa `legal_entity_root_id` y `shared_to_branches` es
  texto. Con el código local, un usuario no administrador falla al buscar
  diarios en `pi_ccm`. Por eso 5 tests (configuración automática y tarjeta
  reemplazada, que buscan diarios como administrador del módulo) fallan solo
  en `pi_ccm`. La suite completa corre limpia en `ccm_test`.
  El dominio original de la regla está en `pi_ccm_20261127/ir_rule_102_original_domain.txt`
  (se probó cambiarlo y se restauró).
- Herramientas en `pi_ccm_20261127/`:
  - `i18n_tools/regen.sh`: exporta el `.pot` desde `ccm_test` (hay que hacer `-u` antes) y
    regenera `es.po`/`es_AR.po`; lista las cadenas sin traducir.
  - `i18n_tools/add_tr.py < dict`: agrega traducciones a `tr_es.py`.
  - `i18n_tools/build_readme.py <módulo> <título>`: arma `README.rst` desde `readme/*.rst`.
  - `cycle.sh [módulo]`: ciclo instalar / verificar / desinstalar / reinstalar en `pi_ccm`.

## Instructivo para Knowledge
- Fuentes: `docs/knowledge/articles/*.html` + `docs/knowledge/articles.json`. El
  artículo "Circuito de tarjetas de crédito" se toma tal cual (con imágenes)
  de `docs/knowledge_export_20261127_1936.zip`.
- Zip para *Knowledge > Transferencia > Importar* (módulo `knowledge_transfer`,
  submódulo `zinapsia/knowledge`, formato 1): `docs/knowledge_tarjetas_de_credito.zip`.
- **Regenerarlo con cada cambio del módulo** (pedido del usuario, 2026-11-28):
  actualizar los artículos afectados y correr
  `python3 docs/knowledge/build_knowledge_zip.py`. Validado importándolo en
  `pi_ccm` (7 artículos, enlaces resueltos, 13 imágenes, sin advertencias).

## Hecho (fase 1)
- Módulo `credit_card_management` 19.0.1.0.0: bancos → marcas → tarjetas
  (diario `credit`, empleado, últimos dígitos), configuración automática
  estándar Zinapsia, asistente "Nuevo resumen de tarjeta", lectura con IA
  asíncrona (cron) con capa de proveedores (Claude, Gemini, OpenAI vía
  `requests`), esquema validado, totales por moneda y subtotales por tarjeta,
  upsert idempotente, tarjeta reemplazada con creación de diario autorizada,
  estados BORRADOR / EN PROCESO / TERMINADO, bloqueo del resumen terminado,
  registro de auditoría de IA, tablero kanban, ajustes con claves encriptadas,
  grupos Usuario / Administrador, reglas multicompañía, i18n es y es_AR.
- Tests: 51 en `ccm_test`, todos en verde (UAT-01, 02, 03, 04, 15, 16, seguridad,
  adaptadores con HTTP simulado, configuración automática, reemplazo).
  En `pi_ccm` (al cierre de la fase 1): 46 de 51; los 5 restantes daban `AttributeError: legal_entity_root_id`, por la diferencia de versión de arriba.
- Ciclo en `pi_ccm`: instalar OK → verificado `installed 19.0.1.0.0` →
  desinstalar OK (0 modelos, 0 tablas, 0 parámetros) → reinstalar OK.
- Corrida en seco de la configuración automática sobre los 41 diarios reales
  de pi (con rollback): 3 bancos, 4 marcas con su cuenta pasivo, 31 tarjetas;
  segunda corrida sin duplicados; "0418" del PDF coincide con el diario "(418)".

## Datos de pi a corregir (detectados por la configuración automática)
- TC5 "Tarjeta de crédito - Visa - **Creidcoop** - Juan (9431)": error de tipeo en el banco.
- TC8 (Juan Perez) y TC9 (Ana Gomez) tienen los dos "(6811)" en Galicia
  Visa; el PDF de Galicia muestra 6829 para Ana.
- Titulares que no son empleados en pi: Titular C (TC3, TC7, TC11),
  Titular D (TC12, TC14, TC17), Titular E (TC40).
- BBVA tiene dos diarios bancarios en pesos (BBB4, BBB7) y dos proveedores
  "BBVA": la configuración automática propone uno y avisa que se revise.

## No verificado todavía
- Ninguna llamada real a una API de IA (todo simulado). Pendiente: probar con
  una clave real y un PDF de ejemplo, **solo con OK explícito del usuario**
  (datos reales a un tercero). Puntos a confirmar en vivo: el campo de esquema
  de Gemini (`responseJsonSchema`), los nombres de `usage` de OpenAI y el
  manejo de nulos (`anyOf`) de cada proveedor.
- La calidad de extracción sobre los 4 formatos reales (BBVA, Credicoop Visa,
  Credicoop Cabal, Galicia).

## Cómo retomar
1. Leer `CLAUDE.md`, el FRD, `ROADMAP.md`, `DECISIONS.md` y este archivo.
2. `git branch` → `19.0`.
3. Verificar que `ccm_test` y `pi_ccm` existen (`psql -l`); si no, restaurar según "Entorno local".
4. Continuar por la primera fase con estado "Pendiente" en `ROADMAP.md`.

## 2026-11-30 — Nuevo resumen con fechas del PDF, popup de lectura y seguridad (19.0.1.5.0)

- Configuración automática: botón **Refrescar**; ayuda en todos los campos de Ajustes y tabla por campo en Knowledge (lote 19.0.1.4.9, foto en `refs/wip/ccm-4-9`).
- Nuevo resumen: solo banco/marca, diario y PDF; las fechas se leen del PDF (D-T25); las faltantes se piden en el mismo asistente; botón "Crear" eliminado.
- Popup "Leyendo el resumen" (acción de cliente `credit_card_statement_reading`, `static/src/statement_reading`): consulta el estado, avisa si la acción planificada no arranca en 90 s, "Seguir en segundo plano". Probado en navegador (8079).
- La IA solo recibe el PDF (D-T26, test). Buscar más del comprobante con columna Proveedor.
- Seguridad (D-T27, `docs/SECURITY.md`, `tests/test_security_attacks.py`): campos protegidos sin depender del contexto (estado/lectura del resumen; datos leídos, autorización, reclamo, deuda y pago de los consumos), asistente de otro usuario, totales manipulables, lecturas duplicadas; refuerzos: nombre de modelo, check_access explícitos. Abierta D-S01.
- Tests: 131 (con Documentos) y 127 (con l10n_ar) en verde; ciclo en pi_ccm OK (19.0.1.5.0, puentes 19.0.1.0.2 / 19.0.1.0.0).
- La base local `ccm_docs_test` quedó con datos de prueba de la interfaz (banco "Prueba", resúmenes, idioma es_AR).

## 2026-11-30 — Ayuda "?" en Ajustes (19.0.1.5.1)

- Los Ajustes usan la etiqueta propia de Odoo para la búsqueda, que no muestra el "?" de la ayuda del campo. Un parche de la etiqueta (`static/src/settings/`) lo vuelve a mostrar solo en el formulario `credit.card.settings`; los Ajustes de las otras apps no cambian (verificado en el navegador).
- Test `test_every_setting_field_has_its_help`: todo campo del formulario de ajustes tiene ayuda. Suite con Documentos: 132 pruebas, sin fallas.

## 2026-12-01 — Pedir comprobantes: todo lo que exige el cierre (19.0.1.5.2)

- En zinapsia, "Pedir comprobantes" no le llegó a un titular con solo débitos automáticos: el pedido filtraba `line_type == "purchase"`, de antes de que existiera el tipo débito automático, mientras el cierre ("todos los comprobantes encontrados") los exige. Ahora se piden los mismos consumos que exige el cierre (D-T30; D-13 en parte decidida: el débito se pide siempre al titular).
- Test `test_request_asks_every_voucher_the_closing_needs`. Suites: 133 (Documentos) y 129 (localización argentina), sin fallas.

## 2026-12-01 — Numeración BANCO/MARCA/AAAA-MM (19.0.1.6.0)

- Número `<BANCO>/<MARCA>/<AAAA-MM>` siempre con la marca; `-2`, `-3`... solo para el segundo resumen de la marca en el mes (D-T31). Migración `migrations/19.0.1.6.0/post-migrate.py` renumera todos los resúmenes (pedido del usuario), probada en la base local con un resumen en proceso con el número viejo.
- Los documentos contables del cierre ya generados conservan el número viejo en "Origen".

## 2026-12-01 — Comprobantes buscados en el período del resumen (19.0.1.6.1)

- Caso zinapsia: MOVISTAR DA del 18/11 (Marcelo) no encontraba su factura FA-A 02465-01866545 (fecha 7/11, contable 11/11) pagada el 7/11 con el diario de su tarjeta: la ventana de ±7 días no llegaba. Ahora pagos y facturas (fecha contable) se buscan en el período del resumen; cuotas y resúmenes sin período siguen con la ventana (D-T32).
- Un comprobante ya usado en otro consumo (de cualquier resumen) no se puede elegir a mano; las cuotas de una misma compra lo comparten. Al completar las fechas en el asistente se vuelven a buscar los comprobantes.
- Knowledge: pregunta frecuente con la lógica de búsqueda.

## 2026-12-01 — "Para autorizar" para Tesorería (19.0.1.6.2)

- En zinapsia el resumen mostraba 9 para autorizar y el menú *Para autorizar* estaba vacío: el menú listaba solo las tarjetas donde el usuario es aprobador, y ninguna tarjeta tiene aprobadores. Ahora Tesorería (Usuario/Administrador) ve todos los pendientes, incluidos los propios (D-S01 decidida: sí puede); el aprobador, solo sus tarjetas (D-T33). Campo de búsqueda `can_authorize` según el rol (una acción de servidor no sirve: Odoo 19 exige permiso de escritura para ejecutarla, y el aprobador no lo tiene).

## 2026-12-01 — Generar pagos: cartel con el resultado (19.0.1.6.3)

- Prueba del usuario en zinapsia: borró el pago de una factura y "Generar pagos" no lo volvió a crear. Reproducido: si la factura se había encontrado solo por su pago con la tarjeta (contabilizada antes del período), al borrar el pago la nueva búsqueda la perdía. Ahora un comprobante automático se mantiene mientras siga válido (D-T34).
- El botón termina con un cartel: pagos generados (con su número) o "No se generó ningún pago", y los motivos de los demás (ya tenían pago, sin comprobante, cuotas, devoluciones, otra moneda, saldo distinto...).

## 2026-12-01 — Chatter abajo en Resúmenes; Consumos: resumen, importe convertido, eliminar (19.0.1.7.0)

- Resúmenes: el chatter siempre debajo de la grilla (parche del layout del chatter solo para `credit.card.statement` y estilo en columna para pantallas ≥1534 px), verificado en el navegador a 1812 px (D-T37).
- Consumos: columna Resumen primera y visible; *Importe convertido* en moneda de la empresa con la última cotización hasta el cierre (D-T35); eliminar consumos leídos por error (D-T36). Knowledge: preguntas frecuentes de conversión, observaciones y eliminación.
- 19.0.1.7.1: en Resúmenes la hoja ya no tiene el tope de 1400 px de Odoo: la grilla ocupa todo el ancho de la ventana (verificado a 1700 px).
- Knowledge: aviso "Importante" en la guía (Cerrar), en la puesta en marcha (cierre por banco) y en preguntas frecuentes: "Marcar como terminado" solo crea las facturas del banco si el banco tiene activado *Crear documentos del cierre* (viene desactivado).

## 2026-12-01 — Documentos: nombre del PDF (puente 19.0.1.1.0)

- El PDF del resumen en Documentos se llama `AAAA_MM_DD_Resumen_Tarjeta_<BANCO>_<Marca>.pdf` (fecha de cierre; `_2` para el segundo del mes), se renombra cuando se conoce la fecha de cierre y en todos los idiomas (el nombre del documento es traducible: la primera versión solo cambiaba el inglés). Migración que renombra los existentes (D-T38).

## 2026-12-01 — Correo de comprobantes y actividad al responder (19.0.1.8.0)

- Nuevo texto del pedido (del usuario), en el idioma del titular, con la tarjeta BANCO-MARCA-dígitos y el período AAAA-MM; pide responder el correo. Una respuesta por correo al resumen (`message_update`, solo correos entrantes) crea una actividad para quien envió el pedido (campo protegido `voucher_request_user_id`). El remitente se escapa en la nota (HTML). Probado con un correo real procesado por `message_process` (D-T39).

## 2026-12-01 — Lectura: sin saldo anterior ni pagos del resumen anterior (19.0.1.9.0)

- Los pagos y ajustes del resumen anterior ya no se crean como consumos: se filtran en Odoo (no solo en las instrucciones de la IA) y su suma por moneda va al nuevo campo *Pagos y ajustes* de los totales; el control pasa a ser saldo anterior + pagos + líneas. Las instrucciones piden informar cada pago una sola vez (BBVA lo imprime en el resumen y en "Sus pagos y ajustes realizados"). Al releer se quitan las líneas de pago anteriores (nota en el chatter); migración 19.0.1.9.0 para los resúmenes en borrador o en proceso (en zinapsia, GALICIA/2026-11 tiene dos). Sin lectura real de PDF con la IA: probado con respuestas simuladas (D-T40).

## 2026-12-01 — Botón Consumos solo de tarjetas y total a pagar (19.0.1.10.0)

- El botón *Consumos* y la columna de la lista de resúmenes cuentan y abren solo consumos de tarjeta (sin gastos bancarios ni pagos), aunque no se sepa el titular (`_is_card_transaction`, `action_open_card_transactions`). Nuevos campos guardados *Total a pagar* y *Total a pagar (moneda extranjera)* desde los totales impresos, en la lista (con suma) y en el Tablero (último resumen por fecha de cierre; los resúmenes sin fecha de cierre van al final). El texto del Tablero es un término `<span>` en el `.po` (D-T41).

## 2026-12-01 — Comprobante de gastos con IVA y percepciones impresos; pago en dólares (19.0.1.11.0)

- Reglas del banco con *Contabilizar como* (Línea / IVA de las comisiones / Percepción) e *Incluir si se paga en moneda extranjera*; los impuestos toman el importe impreso (se fuerza la línea de impuesto como el inverso de `tax_totals` de Odoo; probado que sobrevive a `write` y `action_post`). Diario en moneda extranjera en el banco, asistente al *Marcar como terminado* (`credit.card.statement.close.wizard`) y pagos por moneda con el diario elegido, pesificados si el diario es en pesos (D-18 cerrada, D-T42, D-T43).
- Pruebas: importes impresos (porcentaje y fijo), IVA por defecto del banco no duplicado, sin línea de comisión, requisitos por modo, exclusión en moneda extranjera, los dos casos de pago, asistente, diario bloqueado con comprobantes, seguridad del asistente; en el puente argentino un 39 A con IVA 21 % y percepción que se publica con los importes impresos.
- Pendiente con el usuario: tipo de cambio de los consumos en dólares (el comprobante de dólares sigue en USD). zinapsia: configurar Galicia según Knowledge (reglas en orden, percepciones primero).

## 2026-12-01 — Reglas por marca y una sola línea de gastos (19.0.1.12.0; l10n_ar 19.0.1.0.1)

- Reglas en la marca (`credit.card.brand.charge_rule_ids`, pestaña *Comprobante de gastos*), migración `pre-migrate` 19.0.1.12.0 con SQL compuesto (`odoo.tools.SQL`) que copia las reglas del banco a cada marca y quita el NOT NULL de las columnas viejas; probada en `ccm_docs_test` (dos marcas) y de nuevo en una transacción revertida. Fuera la cuenta de impuestos por defecto, el impuesto por defecto y la cuenta de la regla; una sola línea de gastos con todos los impuestos (D-T44). El puente argentino ancla sus campos en el diario de gastos. El control de código ahora permite `cr.execute(SQL(...))` y sigue rechazando SQL crudo.

## 2026-12-01 — Mensaje claro cuando los totales no cuadran (19.0.1.12.1)

- Diagnóstico en el backup de zinapsia del 01/12 (`zinapsia_ccm_20261201`): GALICIA/VISA/2026-11 no cerraba porque Marcelo borró a mano las líneas "SU PAGO" (01/12 16:07, con 19.0.1.7/1.8) antes de la migración 19.0.1.9.0, que entonces no encontró pagos para pasar a los totales: diferencia exacta = saldo anterior (ARS 713.506,95, USD 20,52). Simulado en local (sin guardar): con los pagos en los totales cierra y el comprobante de gastos sale igual al OC-A de noviembre (comisión 5.867 + IVA 1.232,07 + Perc IVA 176,01 + IIBB 1.311,75 + Ganancias 38.924,26 = 47.511,09). Hallazgo: el banco tiene el diario de consumos = Facturas de proveedores (debería ser Gastos No Fiscales).
- El error de cierre ahora detalla cada moneda y tarjeta que no cuadra (impreso, leído, diferencia) y reconoce el pago faltante. Los campos del Tablero `last_*` se calculan en `_compute_dashboard` (el `related` sobre un campo calculado daba un aviso de Odoo).

## 2026-12-01 — Eliminar consumos actualiza los totales; reparación de zinapsia (19.0.1.13.0)

- `_totals_after_deletion` (al eliminar, a *Pagos y ajustes* si la línea es parte del total impreso; si no, solo se elimina) y `_restore_deleted_payments` con la migración 19.0.1.13.0 (pagos de la última respuesta de la IA, solo si el total cuadra). Probado en la copia del 01/12 sin guardar (con la respuesta armada desde el chatter, porque el backup no trae adjuntos): GALICIA/VISA/2026-11 queda cuadrado y sin errores de cierre (D-T46).

## 2026-12-01 — Título de la ventana de cierre en español; botón de documentos (19.0.1.13.1)

- "Mark as done" (título de la ventana) salía en inglés: la entrada del `.po` no tenía la marca `#. odoo-python` (se agregó la referencia de código a una entrada de vista sin la marca). Corregido; `test_i18n` controla la marca en todos los textos Python. El ayudante de fusión de traducciones ahora copia también las marcas `#.`.
- *Crear documentos del cierre* solo se muestra cuando puede crear algo (`show_create_closing_documents`): en proceso, o terminado sin sus documentos (ninguno o uno cancelado).
- Puente argentino 19.0.1.1.0: en el banco, cada tipo de documento va debajo de su diario (consumos y después gastos); si el diario no usa documentos, el tipo queda vacío y de solo lectura (campo calculado editable; el de gastos vuelve al 39 si el diario usa documentos).

## 2026-12-01 — Número del 39 y volver a en proceso (19.0.1.14.0; l10n_ar 19.0.1.2.0)

- Puente argentino: número del 39 desde la fecha (0AAAA-0000MMDD, un dígito más si se repite; búsqueda por nombre porque el número no está guardado) (D-T47).
- Base: *Volver a en proceso* (`action_reopen`): control de bloqueo fiscal previo con el mismo criterio de Odoo, pagos y comprobantes a borrador y eliminados con los permisos del usuario (D-T48). Probado también con un 39 publicado en el puente argentino.

## 2026-12-02 — Botón de pago y botón inteligente Pagos (19.0.1.15.0)

- Staging de zinapsia: el build fallaba por las pruebas que dependían de los ajustes de la base (corregido en `0933ee1`) y después por el submódulo `devzinapsia/knowledge` que faltaba en `staging` (lo agregó el usuario). odoo-argentina-ee quedó fijado en el commit de `main`.
- *Registrar el pago del resumen* se oculta cuando todo está pagado (`show_register_payment`); botón inteligente *Pagos* (`action_open_statement_payments`) (D-T49).
- Pagos hechos a mano desde los comprobantes (`_all_statement_payments`: registrados + `matched_payment_ids` + conciliados) en el botón *Pagos* y en *Volver a en proceso*, que se niega si un pago paga otras facturas. Botones por estado (D-T50).
- Pagos en borrador que apuntan a los comprobantes (Odoo `invoice_ids`, ADHOC `to_pay_move_line_ids`) también cuentan en *Pagos* y se borran al volver a en proceso. Probado en la copia de zinapsia con `account_payment_pro`: tres pagos (dos confirmados, uno en borrador), botón con 3 y volver a en proceso deja 0 pagos y 0 comprobantes.
- Diagnóstico con el backup de staging del 02/12: no había pago manual; los dos pagos (RE-X 0001-00000063 por consumos ARS + gastos, y -64 por los dólares pesificados) los creó *Registrar el pago del resumen*, y el botón *Pagos* los muestra (2). Pero salieron numerados RE-X: con ADHOC payment pro el asistente estándar confirma sin el talonario. Ahora se crean en borrador y se confirman (`services/payments.py`): OP-X, comprobantes pagados, volver a en proceso los borra (probado en la copia) (D-T51).

## Pendientes al 2026-12-02 (para retomar)

- **Validar en zinapsia staging** (commit `871dfd1`): volver a en proceso GALICIA/VISA/2026-11, terminar, confirmar, *Registrar el pago del resumen* → pagos **OP-X**; probar un pago manual desde un comprobante (botón *Pagos*, sin pagar dos veces). Recién después pasar `bcd1dcf`/`6482f93` a zinapsia **main** (main está en `0f8f11d`).
- **OP-X 0001-00000219 repetido** en staging (YPF, pago generado por *Generar pagos* el 01/12, diario CCD2, igual número que el pago 506 del otro diario): regenerarlo o que Contabilidad lo renumere. Revisar si en producción hay números repetidos (pedir backup).
- **Pagos RE-X** creados por el módulo antes de D-T51 (staging: RE-X 0001-00000063 y 64): se corrigen con *Volver a en proceso* y pagar de nuevo.
- **Staging de zinapsia**: `ingadhoc/odoo-argentina-ee` fijado en el commit de main (`993a5722`) mientras se entiende la falla de pruebas de `l10n_ar_account_reports` (resultó ser el submódulo `devzinapsia/knowledge` faltante; se puede volver a la última 19.0). El resto de ADHOC en la última 19.0 (más nuevo que main). `devzinapsia/dashboards` atrasado respecto de main.
- **Tipo de cambio de los consumos en dólares** (D-T43): el comprobante de dólares sigue en USD; revisarlo con el usuario.
- **Galicia en zinapsia**: el diario de consumos tiene que ser *Gastos No Fiscales*; reglas de impuestos en la marca (percepciones antes que IVA).
- Las pruebas del caso ADHOC (talonarios, `account_payment_pro`) no están en la suite (las bases de prueba no tienen ADHOC): se probaron sobre los backups de zinapsia (`zinapsia_ccm_20261201`, `zinapsia_staging_20261202`, con `odoo.conf` en su carpeta de `ZINAPSIA_DB_BACKUPS_ROOT`).

## 2026-12-16 — Instructivo: diferencia de cambio de la factura en dólares

- Knowledge (paso a paso, casos especiales y preguntas frecuentes): al pagar, la diferencia entre la factura en dólares (cotización del cierre) y lo que el banco debitó en pesos se registra con una nota de débito o de crédito desde esa factura, en el diario no fiscal, tildando *Copiar los renglones* y tipeando la diferencia en pesos, para que cierren la conciliación y la cuenta corriente del banco (procedimiento indicado por el usuario; el módulo no lo automatiza).

