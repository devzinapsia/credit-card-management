# Seguridad del módulo de tarjetas de crédito

Guía de seguridad de `credit_card_management` y sus puentes. **Se revisa en
cada cambio** (ver el checklist) y las pruebas de `tests/test_security*.py`
tienen que pasar siempre.

## Superficie de ataque

| Entrada | Riesgo | Control |
|---|---|---|
| Métodos públicos de los modelos (`/web/dataset/call_kw`) | Cualquier usuario conectado puede llamar a cualquier método sin `_` con los ids que quiera, aunque la vista no muestre el botón. | Cada acción controla el grupo (`_check_user_rights`, `_check_can_authorize`, `_check_claim_rights`, `_check_manager`) o lee el registro con `check_access`. `TestSecurityAttacks` llama a todos los métodos como usuario sin grupo, titular y aprobador. |
| Ids enviados por el navegador (`wizard_id`, `brand_id`, diarios) | Usar el asistente de otro usuario, o datos de otra compañía. | Se buscan con el usuario y la compañía actuales (`create_uid`, reglas multicompañía, `check_access`). |
| PDF del resumen (lo arma el banco o cualquiera que lo modifique) | Inyección de instrucciones a la IA (prompt injection), HTML o scripts en los textos, números de tarjeta completos. | La IA no tiene herramientas ni acceso a la base: solo recibe el PDF, instrucciones fijas y el esquema. La respuesta se valida contra el esquema; los dígitos se recortan a 4 y los números completos se enmascaran; todo texto se guarda como texto y se escapa al mostrarlo o enviarlo por correo. |
| Respuesta de la IA | Datos inventados o manipulados. | Nunca se confía: los totales se controlan contra el PDF, las tarjetas y los comprobantes se identifican en Odoo, y lo dudoso queda *a revisar*. |
| Totales impresos | Modificarlos para que "cuadren" y saltear el control del cierre. | Solo lectura para todos los usuarios; los escribe únicamente la lectura (superusuario). |
| Contexto enviado por el navegador | Activar banderas internas para saltear controles. | Ningún control de seguridad depende del contexto: los campos protegidos exigen superusuario (`_check_protected_fields`). |
| Clave de API | Fuga en pantalla, logs, chatter, errores o tests. | Encriptada (Fernet) en `ir.config_parameter`; el campo nunca vuelve al navegador; solo se muestran los últimos caracteres a los administradores del módulo; se enmascara en todo mensaje de error. |
| Nombre del modelo de IA | Forma parte de la URL de Gemini. | Solo se aceptan nombres de modelo (`[A-Za-z0-9][A-Za-z0-9._:-]*`); los hosts de los proveedores son constantes HTTPS. |
| Costo de la IA | Lecturas repetidas que el proveedor cobra. | No se puede pedir una lectura mientras otra está en cola o en curso; límites de tamaño y páginas antes de enviar; un timeout no se reintenta. |
| Correos de pedido de comprobantes | HTML inyectado en el correo. | `Markup` solo con `%` (escapa los valores), sin íconos ni SVG. |
| Respuestas por correo al resumen | Remitente o texto con HTML; crear actividades por RPC sin acceso. | La actividad se crea solo en `message_update` (correos entrantes); el remitente se escapa en la nota; `message_update` exige leer el resumen (`TestSecurityAttacks.test_message_update_needs_access_to_the_statement`). |
| Limpieza de pagos del resumen anterior | Usar la bandera de contexto para borrar consumos en proceso o esconder quién los borró. | El control de rol solo se omite con superusuario (código propio, nunca por RPC); el texto "Pagos del resumen anterior quitados" exige superusuario, la bandera y solo líneas de pago (`TestSecurityAttacks.test_payment_cleanup_context_cannot_hide_a_deletion`). |
| Asistente de cierre (pago en pesos y dólares) | Terminar un resumen o cambiar sus diarios sin derechos. | `action_confirm` exige los derechos de tarjetas (`_check_user_rights`) y que el resumen esté en proceso; `action_mark_done` hace lo mismo; el diario de moneda extranjera no cambia con comprobantes creados (`TestSecurityAttacks.test_close_wizard_needs_rights_on_the_statement`). |
| Eliminar consumos y totales (D-T46) | Borrar un consumo real para que el resumen "cuadre" y no vaya al cierre. | Eliminar sigue exigiendo los derechos de antes (borrador: usuarios de tarjetas; en proceso: administradores; nunca terminado) y queda en el chatter con usuario, líneas y lo que pasó con los totales. Un consumo de tarjeta borrado sigue descuadrando el subtotal impreso de su tarjeta, que bloquea el cierre. Los métodos de totales son privados (no se llaman por RPC). |
| Volver a en proceso (D-T48) | Borrar comprobantes contables sin permisos contables o dentro de un período cerrado. | Solo administradores de tarjetas; las acciones contables (pasar a borrador, eliminar) corren con los permisos del usuario, sin `sudo`, así se aplican los controles de Odoo (permisos, cadena de numeración, pista de auditoría); antes se controla la fecha de bloqueo fiscal y no se hace nada si alguno está bloqueado (`test_back_to_in_process_refused_in_a_locked_period`). |
| Datos personales | Ver consumos de otros. | Titulares: solo sus consumos; aprobadores: los de sus tarjetas; ninguno ve resúmenes, PDF ni chatter del resumen. Carpeta de Documentos cerrada a los usuarios de tarjetas. |

## Checklist en cada cambio

1. **Método público nuevo** (sin `_`): ¿controla el grupo o el acceso al registro antes de hacer algo? Agregarlo a `STATEMENT_ACTIONS` / `TRANSACTION_ACTIONS` en `tests/test_security_attacks.py`.
2. **`sudo()` nuevo**: solo después de controlar los permisos y con un comentario que diga por qué. Nunca sobre ids que manda el navegador sin filtrar.
   Un **contexto** nunca es una protección (lo manda el navegador): para que solo el módulo escriba un campo, agregarlo a `PROTECTED_FIELDS` y escribirlo con `sudo()` después del control.
3. **Modelo nuevo**: permisos en `ir.model.access.csv` y, si tiene `company_id`, regla multicompañía (lo controla `test_every_model_has_access_rules`).
4. **Texto que viene del PDF, de la IA o del usuario**: nunca en `Markup` armado con `+`, `format` o f-strings; en QWeb/OWL solo `t-esc`/`t-out` sin `markup()`; nada de `innerHTML`.
5. **Nada de** SQL crudo, `eval`/`exec`/`safe_eval`, `pickle`, `subprocess`, `verify=False` (lo controla `test_code_has_no_dangerous_patterns`). Las migraciones que necesitan SQL lo arman con `odoo.tools.SQL` (`cr.execute(SQL(...))`, nombres con `SQL.identifier`, nunca con texto de los datos): es lo único que el control acepta.
6. **IA**: no agregar herramientas (`tools`), ni datos de la base al prompt (salvo las notas de lectura de la marca), ni URLs configurables. Las llamadas en los tests siempre simuladas.
7. **Secretos y números de tarjeta**: nunca en logs, chatter, errores, tests ni respuestas guardadas.
8. Correr las suites completas (incluye `TestSecurityAttacks` y `TestSecurity`) y, si cambia la interfaz, probarla en el navegador.

## Revisión del 2026-11-30

**Vulnerabilidades reales encontradas y corregidas** (cada una con su prueba en `test_security_attacks.py`, que fallaba antes del arreglo):

- **Saltear los controles con el contexto**: las protecciones dependían de banderas de contexto (`credit_card_allow_done_write`, `credit_card_from_reading`...), y el navegador puede mandar cualquier contexto por RPC. Un usuario de tarjetas podía pasar un resumen a *Terminado* o a *Leído* sin controles, editar un resumen terminado, autorizar consumos con otro usuario como autor, o cambiar los importes leídos del PDF. Ahora los campos protegidos (estado, lectura, PDF, cierre del resumen; datos leídos, autorización, reclamo, deuda y control de pago de los consumos) solo los escribe el código del módulo, como superusuario y después de controlar los permisos; los consumos solo los crea la lectura.
- **Asistente de otro usuario**: `action_after_reading` aceptaba cualquier `wizard_id` y podía reescribir el asistente de otra persona. Ahora usa solo el del usuario y del resumen.
- **Totales manipulables**: los usuarios de tarjetas podían modificar o borrar por RPC los totales impresos y hacer "cuadrar" un resumen. Ahora son de solo lectura y tienen regla multicompañía (no la tenían).
- **Lecturas duplicadas**: se podía volver a encolar una lectura en curso, con doble costo. Ahora se rechaza.

**Refuerzos preventivos** (no había un ataque posible, pero quedan como capa extra):

- Nombre del modelo de IA validado en los ajustes y en el adaptador (el host y la clave van fijos, así que no podía redirigir la clave).
- `check_access` explícito en la consulta del progreso de lectura y en la apertura de reclamos.
- El asistente de resumen controla el acceso a la marca y al diario (la regla multicompañía de Odoo ya impedía crear el resumen).

Definiciones del cliente (ver `DECISIONS.md`):

- ~~Un **usuario de tarjetas** (Tesorería) puede autorizar sus propios consumos si también es titular.~~ Decidido por el usuario el 2026-12-01 (D-S01): Tesorería sí puede; la decisión queda registrada con usuario y fecha. A los aprobadores se les sigue impidiendo.
