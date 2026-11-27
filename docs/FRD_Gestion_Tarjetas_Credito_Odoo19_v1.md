**DOCUMENTO DE ALCANCE**  
**FUNCIONAL**

**Gestión de Tarjetas de Crédito Corporativas**

Especificación funcional para Odoo 19

| Control del documento | Detalle |
| :---- | :---- |
| Versión | 1.0 – Borrador para revisión y validación |
| Fecha | 24/11/2026 |
| Área / módulos | Contabilidad, Gastos, Empleados, Compras y automatización mediante IA |
| Nombre técnico sugerido | credit\_card\_management |
| Repositorio sugerido | credit-card-management |
| Preparado por | Zinapsia |

*Documento sujeto a validación funcional, contable y técnica del cliente.*

# **Control de versiones**

| Versión | Fecha | Descripción | Estado |
| :---- | :---- | :---- | :---- |
| 1.0 | 24/11/2026 | Primera versión elaborada a partir del relevamiento inicial. | Para revisión |

## **Criterio de lectura**

Este documento organiza los requerimientos compartidos y propone una solución funcional de referencia sobre Odoo 19\. Los puntos identificados como \[Supuesto funcional a validar\] no deben considerarse decisiones aprobadas. Las definiciones pendientes se consolidan en la sección 10\.

# **Índice**

* 1\. Resumen ejecutivo y objetivo del proyecto  
* 2\. Alcance funcional y módulos involucrados  
* 3\. Actores, roles y permisos  
* 4\. Procesos funcionales: As-Is / To-Be  
* 5\. Reglas de negocio y configuraciones  
* 6\. Impacto contable y analítico  
* 7\. Brechas y definición de personalizaciones  
* 8\. Criterios de aceptación y pruebas UAT  
* 9\. Casos especiales y tratamiento propuesto  
* 10\. Definiciones pendientes y supuestos a validar  
* 11\. Fuera de alcance y consideraciones

# **1\. Resumen ejecutivo y objetivo del proyecto**

El proyecto contempla el diseño y desarrollo de un módulo para administrar el ciclo de vida de los consumos realizados con tarjetas de crédito corporativas. La solución permitirá importar resúmenes bancarios en PDF, interpretar su contenido mediante un servicio de inteligencia artificial, identificar consumos por tarjeta física y empleado, controlar la existencia de comprobantes y pagos en Odoo, gestionar autorizaciones y registrar los movimientos contables correspondientes.

El módulo deberá centralizar resúmenes de distintos bancos y períodos, manteniendo trazabilidad desde el documento de origen hasta la regularización del consumo y el cierre contable del resumen.

## **1.1 Objetivos específicos**

* Reducir la carga manual de consumos a partir de la lectura asistida de resúmenes PDF.  
* Relacionar cada consumo con una tarjeta física, su diario de tarjeta y el empleado responsable.  
* Detectar consumos sin comprobante, comprobantes no registrados y pagos realizados con diarios incorrectos.  
* Facilitar el pedido de comprobantes faltantes a los titulares de las tarjetas.  
* Permitir la autorización o el rechazo de consumos, generando la deuda del empleado cuando corresponda.  
* Gestionar consumos en cuotas, cargos administrativos, impuestos y operaciones en moneda extranjera.  
* Completar el circuito con la registración de facturas del banco y el pago de las obligaciones.

# **2\. Alcance funcional y módulos involucrados**

El desarrollo se implementará como un módulo adicional de Odoo 19, integrado principalmente con Contabilidad y Empleados. La disponibilidad exacta de funcionalidades dependerá de la edición instalada, aplicaciones contratadas y localización contable utilizada.

| Módulo / componente | Uso previsto | Tipo de intervención |
| :---- | :---- | :---- |
| credit\_card\_management (nuevo) | Gestión de bancos, tarjetas, resúmenes, consumos, estados, validaciones y seguimiento. | Desarrollo a medida |
| Contabilidad – account | Facturas de proveedor, pagos, diarios, impuestos, conciliación y cuentas por cobrar/pagar. | Integración con estándar y configuración |
| Empleados – hr | Identificación del titular de cada tarjeta y destinatarios de comunicaciones. | Estándar \+ configuración |
| Gastos – hr\_expense (si está instalado) | Posible reutilización de gastos y comprobantes de empleados, según el circuito definido. | Evaluar reutilización |
| Documentos / adjuntos | Almacenamiento del PDF original y comprobantes asociados. | Estándar / integración |
| Correo electrónico | Envío de solicitudes de comprobantes y notificaciones. | Estándar \+ plantillas |
| Servicio de IA externo | Extracción estructurada de consumos, importes, fechas, monedas, cuotas y cargos. | Integración API |

## **2.1 Funcionalidades incluidas**

* Configuración de proveedores de IA y credenciales de acceso.  
* Configuración de bancos emisores y diarios contables asociados.  
* Configuración de diarios de tarjeta de crédito y asignación a empleados.  
* Asistente de creación de resumen con carga de PDF.  
* Lectura del PDF mediante API de IA y persistencia de los datos extraídos.  
* Grilla de consumos agrupada por tarjeta física, con indicadores de comprobante, pago y autorización.  
* Reprocesamiento del resumen para incorporar comprobantes cargados posteriormente.  
* Envío de correos a titulares con consumos pendientes de documentación.  
* Validación de diarios de pago y generación automática de pagos cuando se encuentre habilitada y sea seguro hacerlo.  
* Gestión de consumos autorizados y no autorizados.  
* Tratamiento de cuotas, gastos bancarios, impuestos y consumos en moneda extranjera.  
* Cierre del resumen y generación de documentos contables asociados.

# **3\. Actores, roles y permisos**

| Rol | Responsabilidades | Permisos propuestos |
| :---- | :---- | :---- |
| Administrador del módulo | Configurar bancos, diarios, parámetros de IA y reglas generales. | Configuración completa; acceso a todos los resúmenes. |
| Administración / Tesorería | Crear resúmenes, procesar PDF, revisar consumos, ejecutar pagos y cerrar períodos. | Crear, editar, reprocesar, gestionar pagos y finalizar. |
| Contabilidad | Revisar comprobantes, facturas, impuestos, asientos y pagos. | Consultar y validar información contable; ejecutar operaciones según política. |
| Aprobador | Autorizar o no autorizar consumos. | Cambiar estado de autorización de consumos asignados o habilitados. |
| Titular de tarjeta / empleado | Recibir solicitudes y presentar comprobantes. | Acceso limitado a sus consumos y carga de documentación, si se habilita portal o mecanismo equivalente. |
| Auditor / consulta | Consultar historial y trazabilidad. | Solo lectura. |

\[Supuesto funcional a validar\] La carga de comprobantes por parte del empleado podrá realizarse mediante el mecanismo estándar disponible en Odoo (por ejemplo, Gastos o Documentos) o mediante una pantalla/portal específico. El requerimiento inicial no define el canal.

## **3.1 Seguridad y trazabilidad**

* Restringir la visualización de consumos por empleado cuando corresponda.  
* Registrar usuario, fecha y hora de cada cambio de estado y decisión de autorización.  
* Conservar el PDF original y la respuesta estructurada del proceso de IA para auditoría.  
* Evitar que el reprocesamiento duplique consumos, facturas o pagos.  
* Restringir la edición de resúmenes cerrados; toda corrección posterior deberá seguir un flujo controlado.

# **4\. Procesos funcionales: As-Is / To-Be**

## **4.1 Situación actual (As-Is)**

El relevamiento inicial no describe en detalle el procedimiento actual. Se entiende que los resúmenes y comprobantes requieren controles manuales para identificar consumos, responsables, documentación y pagos. Este diagnóstico deberá confirmarse durante el relevamiento.

## **4.2 Proceso propuesto (To-Be)**

1. El usuario ingresa al menú de Tarjetas de Crédito y ejecuta el asistente “Nuevo Resumen de Tarjeta”.  
2. Completa Banco, Período del extracto, Descripción, Diario del Banco, Fecha de Cierre y adjunta el PDF.  
3. El sistema registra el resumen en estado BORRADOR y envía el archivo al proveedor de IA configurado.  
4. La IA devuelve los movimientos estructurados. El sistema normaliza importes, monedas, fechas, referencias y datos de cuotas; conserva el vínculo con el PDF.  
5. El sistema identifica la tarjeta física a partir de la información disponible (por ejemplo, últimos dígitos o identificador) y la relaciona con el diario y empleado configurados.  
6. Se presenta una grilla agrupada por tarjeta con controles de comprobante, pago, autorización, moneda, cuotas y observaciones.  
7. Al pasar de BORRADOR a EN PROCESO, el sistema puede enviar un correo a los titulares con el detalle de consumos y la documentación pendiente.  
8. A medida que se cargan comprobantes, el usuario puede reprocesar el resumen. El sistema vuelve a buscar coincidencias y actualiza los indicadores sin duplicar registros.  
9. Se verifica que el pago del comprobante esté asociado al diario de tarjeta correspondiente. Si no existe pago y se cumplen las reglas aprobadas, se genera automáticamente. Si existe un pago con diario incorrecto, se informa el desvío.  
10. Los consumos se autorizan o no autorizan. Los no autorizados generan una cuenta por cobrar al empleado, sin impedir que la empresa cancele el resumen bancario.  
11. Al completar los controles, el usuario ejecuta el cierre. Se generan las facturas del banco por cargos e impuestos, separando la parte en moneda extranjera cuando corresponda, y se registran los pagos definidos.  
12. El resumen pasa a TERMINADO y queda disponible para consulta y auditoría.

## **4.3 Estados del resumen**

| Estado | Descripción | Acciones permitidas / restricciones |
| :---- | :---- | :---- |
| BORRADOR | Resumen creado y PDF cargado; pendiente de revisión o procesamiento inicial. | Editar datos de cabecera, procesar/reprocesar PDF, revisar extracción. No se envían correos automáticamente. |
| EN PROCESO | Resumen interpretado y abierto para gestión de comprobantes, pagos y autorizaciones. | Enviar solicitudes, incorporar comprobantes, reprocesar, validar pagos y autorizar consumos. |
| TERMINADO | Resumen cerrado y operaciones contables finales registradas. | Consulta. Correcciones mediante procedimiento de reversión o ajuste, a definir. |

Se recomienda incorporar estados técnicos adicionales para el procesamiento del archivo (por ejemplo, Pendiente de lectura, Procesando, Error de lectura) o, alternativamente, un campo de resultado del procesamiento. El estado de negocio del resumen debe mantenerse en los tres estados solicitados.

## **4.4 Grilla de consumos**

La grilla deberá agrupar los consumos por tarjeta física y permitir filtrar por empleado, banco, período, estado de comprobante, estado de pago, autorización y moneda.

| Dato / indicador | Descripción funcional |
| :---- | :---- |
| Tarjeta física | Identificador de la tarjeta o últimos dígitos; nunca almacenar el número completo si no es imprescindible. |
| Titular | Empleado asignado al diario de tarjeta. |
| Fecha y comercio | Datos extraídos del resumen. |
| Importe y moneda | Importe original, moneda y, si existe, importe convertido informado por el banco. |
| Cuota | Número de cuota y total de cuotas, si el resumen lo informa. |
| Comprobante | No encontrado / encontrado / requiere revisión; acceso al documento relacionado. |
| Pago | Pendiente / pagado con diario correcto / pagado con diario incorrecto / pago generado. |
| Autorización | Pendiente / autorizado / no autorizado. |
| Observaciones | Diferencias, ambigüedades, consumo desconocido, errores de identificación o revisión manual. |

# **5\. Reglas de negocio y configuraciones**

## **5.1 Asistente “Nuevo Resumen de Tarjeta”**

| Campo | Obligatorio | Regla |
| :---- | :---- | :---- |
| Banco | Sí | Seleccionar banco previamente configurado. |
| Período del extracto | Sí | Identifica el período al que corresponden los movimientos. |
| Descripción | Sí | Texto libre para identificar el resumen. |
| Diario del Banco | Sí | Diario contable asociado al banco/emisor. |
| Fecha de Cierre | Sí | Fecha de cierre informada por el banco. |
| PDF | Sí | Archivo del resumen; se conserva como adjunto original. |

## **5.2 Parámetros y configuración**

| Parámetro | Datos requeridos / comportamiento |
| :---- | :---- |
| Proveedor de IA | Selección entre los proveedores habilitados (Claude, Gemini u OpenAI). |
| Token / credencial | Credencial protegida; no debe mostrarse completa a usuarios ni quedar expuesta en logs. |
| Banco emisor | Nombre del proveedor/banco que emite el resumen. |
| Diario tipo Banco | Diario contable de tipo banco asociado al emisor. |
| Diarios de Tarjeta de Crédito | Diarios que representan las tarjetas físicas o cuentas de tarjeta definidas en Odoo. |
| Empleado titular | Empleado asociado a cada diario de tarjeta. |
| Identificador de tarjeta | Dato para reconocer la tarjeta en el PDF; se recomienda usar últimos dígitos o alias no sensible. |
| Cuentas contables | Cuentas de gastos, impuestos, pasivos, anticipos o cuentas por cobrar a empleados que correspondan. |

## **5.3 Lectura mediante IA**

* El servicio de IA deberá devolver datos estructurados y validables, no solamente texto libre.  
* Como mínimo se intentará extraer: identificador de tarjeta, fecha, comercio/descripción, importe, moneda, cuotas, cargos, impuestos, totales y referencias disponibles.  
* El sistema deberá validar sumas y totales contra el resumen cuando la información del documento lo permita.  
* Los datos de baja confianza, incompletos o ambiguos deberán quedar señalados para revisión humana.  
* Se deberá registrar proveedor, fecha/hora, resultado, errores y versión de la respuesta procesada.  
* El sistema no deberá asumir que la IA identificó correctamente una tarjeta o comprobante sin validaciones adicionales.

\[Supuesto funcional a validar\] La selección del proveedor se realizará desde Ajustes y el token será administrado por un usuario con permisos de configuración. No se define en este alcance un mecanismo de rotación automática de credenciales.

## **5.4 Vinculación de consumos con comprobantes**

El sistema buscará comprobantes registrados en Odoo para relacionarlos con los consumos extraídos. Se recomienda utilizar criterios combinados: importe, moneda, fecha (con tolerancia configurable), proveedor/comercio, empleado y referencias del documento. La coincidencia automática deberá diferenciarse de una coincidencia sugerida.

* Coincidencia única y suficientemente confiable: proponer o asociar según regla aprobada.  
* Varias coincidencias posibles: solicitar revisión manual.  
* Sin coincidencia: marcar comprobante pendiente y habilitar solicitud al titular.  
* Comprobante localizado pero sin pago: evaluar generación automática del pago según reglas de control.  
* Comprobante pagado con diario diferente al diario de tarjeta asignado: marcar error y no corregir silenciosamente el pago existente.

## **5.5 Reprocesamiento**

El usuario podrá volver a procesar un resumen EN PROCESO para incorporar comprobantes cargados con posterioridad. El reprocesamiento deberá ser idempotente: no crear consumos duplicados y conservar las decisiones manuales ya registradas, salvo que el usuario solicite expresamente revisarlas.

## **5.6 Autorización y consumos no autorizados**

Cada consumo tendrá una decisión independiente: Pendiente, Autorizado o No autorizado. La decisión No autorizado representa que el empleado debe asumir económicamente el consumo. La empresa igualmente paga el resumen al banco, pero se registra una cuenta por cobrar al empleado por el importe que corresponda.

\[Supuesto funcional a validar\] Se propone que la deuda al empleado se registre mediante un documento contable separado (por ejemplo, factura/debito a empleado o asiento controlado) vinculado al consumo, evitando modificar el pago de la tarjeta al banco. Deben definirse el documento fiscal aplicable, la cuenta contable, los impuestos y el proceso de recupero.

## **5.7 Consumos en cuotas**

* Si el resumen informa cuota 1 de N, registrar los datos de financiación y la referencia que permita reconocer las cuotas futuras.  
* Si se informa una cuota posterior, buscar la compra original, el comprobante y el pago de cuotas anteriores en Odoo.  
* Evitar registrar nuevamente el total de la compra cuando el resumen contiene solamente el importe de una cuota.  
* Si no se encuentra el antecedente, marcar el consumo para revisión manual y no generar una factura o pago automáticamente.

## **5.8 Cierre del resumen**

Para pasar a TERMINADO, el sistema deberá ejecutar las validaciones de cierre acordadas. Como mínimo: consumos identificados o expresamente exceptuados, autorizaciones resueltas o justificadas, comprobantes revisados según política, pagos controlados y cargos bancarios identificados. El sistema generará los documentos contables definidos y registrará los pagos correspondientes.

\[Supuesto funcional a validar\] Se permitirá cerrar con excepciones justificadas mediante permisos especiales, dejando registro del usuario y motivo.

# **6\. Impacto contable y analítico**

Los asientos siguientes son esquemas conceptuales para definir el comportamiento esperado. Las cuentas, impuestos, diarios y documentos concretos deberán ajustarse al plan de cuentas, localización fiscal y política contable del cliente. No se asume que todos los consumos individuales deban convertirse en facturas de proveedor.

## **6.1 Compra individual con comprobante**

| Operación | Debe | Haber | Diario / documento |
| :---- | :---- | :---- | :---- |
| Registro de factura del proveedor | Cuenta de gasto / activo \+ IVA crédito fiscal (si corresponde) | Proveedor / cuenta por pagar | Factura de proveedor |
| Pago con tarjeta | Proveedor / cuenta por pagar | Pasivo de tarjeta de crédito | Pago mediante diario de tarjeta |

## **6.2 Pago de resumen al banco**

| Operación | Debe | Haber | Diario / documento |
| :---- | :---- | :---- | :---- |
| Cancelación del resumen | Pasivo de tarjeta de crédito | Banco | Pago desde diario bancario |

## **6.3 Gastos, comisiones e impuestos bancarios**

| Operación | Debe | Haber | Diario / documento |
| :---- | :---- | :---- | :---- |
| Factura del banco | Gastos bancarios \+ impuestos recuperables/no recuperables según corresponda | Proveedor banco | Factura de proveedor fiscal o documento no fiscal, según definición |
| Pago de factura | Proveedor banco | Banco | Pago desde diario bancario |

## **6.4 Consumos no autorizados**

| Operación | Debe | Haber | Diario / documento |
| :---- | :---- | :---- | :---- |
| Reconocimiento de deuda del empleado | Cuenta por cobrar al empleado | Cuenta de recupero / cuenta definida por Contabilidad | Documento o asiento a definir |
| Pago del resumen al banco | Pasivo de tarjeta de crédito | Banco | Pago desde diario bancario |
| Cobro al empleado | Banco / caja | Cuenta por cobrar al empleado | Recibo / cobro |

## **6.5 Operaciones en moneda extranjera**

El requerimiento contempla generar una factura separada por la parte en dólares. Debe definirse si la separación se realiza por moneda original del consumo, por moneda de liquidación del resumen o por criterio fiscal/contable. También deberán definirse tipo de cambio, fecha de conversión, diferencias de cambio, impuestos y forma de pago.

## **6.6 Consideraciones contables**

* Definir si los consumos se registran individualmente como facturas de proveedor, gastos de empleado u otro documento.  
* Definir la cuenta puente/pasivo utilizada para representar la deuda de cada tarjeta.  
* Definir el tratamiento de IVA, percepciones, retenciones, impuestos de sellos y cargos bancarios.  
* Definir si el pago de la tarjeta se registra por el total del resumen o por moneda/segmento.  
* Definir el tratamiento de diferencias entre el total del resumen y la suma de consumos extraídos.  
* Definir la localización fiscal y el tipo de comprobante permitido para facturas fiscales y no fiscales del banco.

# **7\. Brechas y definición de personalizaciones**

| Requerimiento | Cobertura estándar Odoo 19 | Propuesta |
| :---- | :---- | :---- |
| Diarios, facturas, pagos y conciliación | Cubierto por Contabilidad, sujeto a configuración. | Reutilizar estándar; desarrollar integración desde el módulo. |
| Empleados y datos del titular | Cubierto por Empleados. | Reutilizar estándar y relacionar con diarios de tarjeta. |
| Carga de PDF y adjuntos | Capacidades estándar de adjuntos/documentos. | Reutilizar almacenamiento; desarrollar asistente y procesamiento. |
| Lectura inteligente de resumen bancario | No cubre de forma genérica los formatos de todos los bancos. | Desarrollo de integración con API IA y normalización. |
| Gestión centralizada de resúmenes y consumos | No existe un flujo estándar genérico equivalente. | Desarrollo del módulo. |
| Grilla de controles por tarjeta | No cubierto de forma integral. | Desarrollo de vistas, filtros, indicadores y acciones. |
| Solicitud de comprobantes por email | Correo y plantillas disponibles. | Desarrollar reglas, destinatarios y contenido dinámico. |
| Reprocesamiento e identificación de comprobantes | No resuelve por sí solo el matching específico del resumen. | Desarrollo de motor de coincidencias y controles. |
| Autorización y deuda de empleado | Aprobaciones y contabilidad ofrecen componentes reutilizables. | Definir documento contable y desarrollar flujo específico. |
| Cuotas, reclamos y débitos automáticos | Cobertura depende del proceso y aplicaciones instaladas. | Requiere definición funcional y posiblemente desarrollo adicional. |

## **7.1 Entidades funcionales sugeridas**

| Entidad / modelo propuesto | Finalidad |
| :---- | :---- |
| credit.card.bank | Configuración del banco emisor y diarios relacionados. |
| credit.card.account | Tarjeta/diario de tarjeta y empleado titular. |
| credit.card.statement | Cabecera del resumen, período, PDF, banco y estado. |
| credit.card.transaction | Detalle de cada consumo, cargo o impuesto extraído. |
| credit.card.installment | Datos de compra en cuotas y relación entre períodos, si se requiere entidad separada. |
| credit.card.ai.log | Trazabilidad de llamadas a IA, resultados y errores. |

Los nombres son orientativos. La estructura definitiva de modelos, campos, relaciones, vistas, permisos y métodos se definirá durante el diseño técnico.

## **7.2 Integración técnica con IA**

Se deberá implementar una capa de abstracción para permitir seleccionar el proveedor (Claude, Gemini u OpenAI) sin acoplar la lógica de negocio a un único servicio. La integración deberá contemplar límites de tamaño, timeout, reintentos controlados, errores de autenticación, trazabilidad de consumo y protección de credenciales. La disponibilidad y costo de cada API dependerán del proveedor y de la cuenta contratada por el cliente.

# **8\. Criterios de aceptación y casos de prueba (UAT)**

| ID | Escenario | Resultado esperado |
| :---- | :---- | :---- |
| UAT-01 | Crear resumen con todos los campos y PDF válido. | Se crea registro BORRADOR y queda asociado el PDF. |
| UAT-02 | Procesar PDF con varias tarjetas y monedas. | Se extraen consumos y se agrupan por tarjeta; datos ambiguos quedan señalados. |
| UAT-03 | PDF ilegible o respuesta de IA inválida. | Se informa error; no se generan movimientos contables duplicados. |
| UAT-04 | Cambiar resumen a EN PROCESO. | Se habilita gestión y, según configuración, se envían correos a titulares. |
| UAT-05 | Consumo con comprobante encontrado. | Se vincula al consumo y se muestra el estado de documentación. |
| UAT-06 | Consumo sin comprobante. | Se marca pendiente y se incluye en la solicitud al titular. |
| UAT-07 | Cargar comprobante y reprocesar. | Se incorpora la coincidencia sin duplicar consumos ni perder decisiones manuales. |
| UAT-08 | Comprobante pagado con diario correcto. | Se identifica como pagado correctamente. |
| UAT-09 | Comprobante pagado con diario incorrecto. | Se muestra error y no se altera el pago existente automáticamente. |
| UAT-10 | Comprobante sin pago. | Se genera pago solo si la regla y permisos lo habilitan; queda trazabilidad. |
| UAT-11 | Marcar consumo No autorizado. | Se genera o prepara la deuda del empleado según el mecanismo contable aprobado. |
| UAT-12 | Consumo correspondiente a cuota posterior. | Se busca antecedente; si no se encuentra, queda pendiente de revisión. |
| UAT-13 | Cerrar resumen con cargos bancarios. | Se generan documentos por gastos e impuestos y se registra el pago definido. |
| UAT-14 | Resumen con importes en USD. | Se aplica la separación y tratamiento cambiario acordados. |
| UAT-15 | Reprocesar dos veces el mismo PDF. | No se duplican consumos, comprobantes, facturas ni pagos. |
| UAT-16 | Usuario sin permisos intenta cerrar un resumen. | Odoo bloquea la acción y registra el intento según capacidades estándar. |

## **8.1 Condiciones generales de aceptación**

* Los importes y totales extraídos deben poder contrastarse con el PDF original.  
* Cada consumo debe mantener referencia al resumen y a la tarjeta identificada.  
* Los cambios de estado y autorizaciones deben ser auditables.  
* Las operaciones contables deben quedar vinculadas al consumo/resumen que las originó.  
* Los errores de lectura, matching o pago deben ser visibles y accionables.  
* No se deben duplicar registros por reintentos o reprocesamientos.

# **9\. Casos especiales y tratamiento propuesto**

## **9.1 Reclamo al banco y devolución de un consumo**

Caso planteado: la empresa paga el resumen y posteriormente el banco devuelve el importe reclamado.

Propuesta: registrar la devolución como un crédito/reintegro del banco, vinculado al consumo original y al reclamo. Si el consumo ya fue contabilizado y pagado, la devolución deberá revertir o compensar el saldo de la cuenta correspondiente, sin borrar el movimiento original. Si el empleado ya había sido debitado por un consumo no autorizado, deberá definirse si corresponde cancelar o reducir la cuenta por cobrar.

\[Definición pendiente\] Determinar si el banco acredita el importe en el siguiente resumen, en la cuenta bancaria o mediante un ajuste separado; y definir cómo se gestiona el reclamo mientras está abierto.

## **9.2 Consumo desconocido o no reconocido**

El consumo debe marcarse como “Desconocido / En reclamo”, con fecha, usuario, observación y referencia del reclamo al banco. No debe confundirse automáticamente con un consumo “No autorizado” por la empresa: son situaciones distintas. El desconocimiento puede derivar en confirmación, rechazo o devolución del banco.

\[Definición pendiente\] Establecer si el consumo desconocido se mantiene dentro del total a pagar (lo habitual dependerá del banco y del caso) y cómo se refleja contablemente mientras se resuelve el reclamo.

## **9.3 Débitos automáticos (incluidos seguros)**

Los débitos automáticos deben poder identificarse como una categoría o tipo de consumo. Se deberá determinar si se relacionan con facturas recurrentes ya registradas en Odoo, con pólizas/contratos del módulo de Seguros u otra aplicación, o si requieren un tratamiento específico.

\[Definición pendiente\] Confirmar qué módulo de Seguros se utiliza, cómo se identifica la póliza y si el débito automático debe conciliarse contra una factura recurrente, un asiento o un contrato.

## **9.4 Diferencias entre resumen y comprobantes**

Cuando el importe del comprobante no coincida con el importe del consumo, el sistema deberá mostrar la diferencia y permitir una resolución manual. No se recomienda generar pagos automáticos ante diferencias sin una tolerancia aprobada.

## **9.5 Reversas y notas de crédito**

Deberá definirse cómo se relacionan devoluciones de compras, notas de crédito de proveedores y ajustes del banco con el consumo original. La trazabilidad deberá conservar tanto el movimiento original como su reversión o compensación.

# **10\. Definiciones pendientes y supuestos a validar**

Los siguientes puntos requieren respuesta del cliente antes de cerrar el diseño funcional y estimar con precisión el desarrollo.

| N.º | Tema | Pregunta / definición requerida | Impacto |
| :---- | :---- | :---- | :---- |
| 1 | Identificación de tarjeta | ¿El PDF muestra últimos dígitos de la tarjeta? ¿Cómo se identifican tarjetas adicionales o reemplazadas? | Matching de consumos y seguridad. |
| 2 | Registro de consumos | ¿Cada consumo ya tiene una factura/gasto cargado en Odoo o el módulo debe crear el comprobante cuando no exista? | Proceso contable central. |
| 3 | Canal de comprobantes | ¿Los empleados cargarán comprobantes por Gastos, Documentos, email o una pantalla específica? | Alcance y experiencia de usuario. |
| 4 | Pago automático | ¿Se autoriza generar pagos automáticamente? ¿Qué validaciones, tolerancias y aprobaciones deben aplicarse? | Riesgo financiero y permisos. |
| 5 | Diario de tarjeta | ¿Cada tarjeta física tiene un diario propio? ¿Cómo se modela el pasivo y el pago de la tarjeta? | Modelo contable. |
| 6 | No autorizado | ¿Qué documento debe generar la deuda al empleado y cómo se recupera (descuento de haberes, transferencia, recibo u otro)? | Contabilidad, RR. HH. y fiscal. |
| 7 | Cuotas | ¿El banco informa cuota actual y total? ¿Se registra la compra completa al inicio o cada cuota al momento del resumen? | Matching y devengamiento. |
| 8 | USD | ¿La factura separada en dólares corresponde a consumos en USD o al saldo liquidado en USD? ¿Cómo se determina el tipo de cambio? | Contabilidad y moneda extranjera. |
| 9 | Factura del banco | ¿Qué conceptos integran la factura fiscal/no fiscal y cómo se discriminan impuestos y percepciones? | Localización fiscal. |
| 10 | Pago del resumen | ¿El módulo debe generar el pago bancario del resumen o solamente las facturas/cuentas a pagar del banco? | Alcance de Tesorería. |
| 11 | Reclamos | ¿Cómo se registra el reclamo, quién lo gestiona y cómo se trata un crédito posterior del banco? | Flujo de excepciones. |
| 12 | Consumo desconocido | ¿Se marca como reclamo, no autorizado o ambos según el caso? ¿Quién define el estado final? | Autorizaciones y deuda al empleado. |
| 13 | Débitos automáticos | ¿Qué aplicación de Seguros se utiliza y qué datos permiten relacionar póliza, factura y débito? | Integración adicional. |
| 14 | Formatos bancarios | ¿Cuáles son los bancos y ejemplos de PDF que deben soportarse en la primera etapa? | Calidad de extracción y pruebas. |
| 15 | Volumen y frecuencia | ¿Cuántos resúmenes, tarjetas y consumos se procesan por mes? | Rendimiento y costos de IA. |
| 16 | Correo | ¿Qué remitente, plantilla, copia y plazo de respuesta se utilizarán para pedir comprobantes? | Configuración de notificaciones. |
| 17 | Cierre | ¿Se podrá terminar un resumen con consumos pendientes o reclamos abiertos? ¿Quién puede autorizar excepciones? | Control interno. |
| 18 | Monedas e impuestos | ¿Qué monedas, impuestos, percepciones y jurisdicciones intervienen? | Configuración contable y fiscal. |

## **10.1 Supuestos funcionales iniciales**

* La primera versión soportará los bancos y formatos PDF expresamente acordados durante el relevamiento; no se garantiza compatibilidad universal con cualquier resumen.  
* La IA asistirá la extracción, pero un usuario responsable validará las excepciones y datos de baja confianza.  
* El número completo de tarjeta no será requerido como dato operativo; se priorizarán alias o últimos dígitos.  
* El reprocesamiento será idempotente y conservará la trazabilidad de las decisiones manuales.  
* No se modificará ni eliminará un pago contabilizado para corregir un diario incorrecto; se requerirá un procedimiento contable de reversión y nuevo registro.  
* Las reglas de generación automática de pagos quedarán sujetas a aprobación del cliente y permisos específicos.  
* El cierre contable definitivo dependerá de las definiciones de impuestos, moneda y documentos fiscales.

# **11\. Fuera de alcance y consideraciones**

Salvo que se acuerde expresamente una ampliación, no se consideran incluidos en esta versión:

* Integración directa con APIs bancarias para descargar resúmenes o consultar autorizaciones en tiempo real.  
* Gestión de tarjetas de débito, tarjetas prepagas o cuentas bancarias que no sean tarjetas de crédito corporativas.  
* Portal móvil nativo para empleados.  
* Integración con sistemas externos de nómina para descontar automáticamente consumos no autorizados.  
* Automatización integral de reclamos ante bancos.  
* Integración con un módulo de Seguros no identificado ni relevado.  
* Soporte garantizado de formatos PDF no entregados o no validados durante las pruebas.  
* Definición de políticas internas de gastos, límites de consumo o circuitos de aprobación corporativos no especificados.

## **11.1 Dependencias**

* Acceso a una instancia de Odoo 19 y confirmación de edición (Enterprise o Community) y aplicaciones instaladas.  
* Plan de cuentas, diarios, impuestos y localización fiscal configurados o definidos por el cliente.  
* Muestras representativas de resúmenes PDF de cada banco, incluyendo operaciones en pesos, dólares, cuotas, cargos y débitos automáticos.  
* Credenciales/API key del proveedor de IA seleccionado y aprobación de las condiciones de tratamiento de documentos.  
* Usuarios responsables de validar reglas contables, autorizaciones, pagos y cierre.

# **Aprobación del alcance**

La aprobación de este documento confirma el alcance funcional y los supuestos acordados. Los puntos pendientes deberán resolverse antes de iniciar la etapa de diseño detallado o podrán gestionarse como cambios de alcance.

| Por el cliente | Por Zinapsia |
| :---- | :---- |
| Nombre: \_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_ | Nombre: \_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_ |
| Cargo: \_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_ | Cargo: \_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_ |
| Fecha: \_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_ | Fecha: \_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_ |
| Firma: \_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_ | Firma: \_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_ |

