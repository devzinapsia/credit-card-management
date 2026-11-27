# Diseño técnico — Fase 1

Módulo `credit_card_management` (Odoo 19, rama `19.0`). Alcance: configuración,
asistente "Nuevo resumen de tarjeta", lectura con IA, grilla de consumos agrupada
por tarjeta, estados BORRADOR / EN PROCESO / TERMINADO, auditoría de IA y bloqueo
del resumen cerrado. **Sin asientos, facturas ni pagos.**
Decisiones: ver `DECISIONS.md` (D-T01 a D-T14).

## 1. Hallazgos del Paso 0

| Tema | Hallazgo (Odoo 19 / base pi) | Consecuencia |
|---|---|---|
| Diarios de tarjeta | `account.journal.type = 'credit'`; pi tiene 41, uno por tarjeta, cuenta pasivo `liability_credit_card` por banco+marca. Nombres: "Tarjeta de crédito - Marca - Banco - Titular (dígitos)". | La tarjeta del módulo es un vínculo a ese diario. Configuración automática por parseo del nombre. |
| Dígitos | Diario "(418)" vs PDF "TARJETA 0418". | `last_digits` Char, comparación por sufijo. |
| Pagos | Pago en el diario de la tarjeta, cuenta outstanding = pasivo; vínculo por conciliación (`reconciled_bill_ids`, `matched_payment_ids`); pi usa `account_payment_pro`. | Base de la fase 2. |
| Circuito | 3 comprobantes al banco por resumen (pesos, dólares, gastos e impuestos), pagos desde el diario bancario, control de cuenta en cero. | Base de la fase 4. |
| Empleados | `user_id` (12/301 en pi), `work_contact_id` (301/301). | Correos de fase 2 por `work_contact_id`. |
| IA en el core | Enterprise `ai` (OEEL-1, sin Claude); `account_invoice_extract` = OCR de facturas. | Capa propia. |
| Librerías | `requests`, `pypdf`, `cryptography` presentes en el venv. | Sin dependencias nuevas. |
| `models.Constraint` | `models.Constraint(definition, message='')`. | `UNIQUE (statement_id, key)`. |
| Grupos | `res.groups.privilege` + `category_id`. | Privilegio "Tarjetas de crédito": Usuario → Administrador. |

## 2. Formatos de PDF reales (D-14)

| Banco / marca | Particularidades |
|---|---|
| Galicia Visa Business | Consumos **antes** de "TARJETA nnnn Total Consumos de NOMBRE"; columnas pesos / dólares; cargos e impuestos al final ("DB IVA $ … 21% base importe", percepciones); "TOTAL A PAGAR" por moneda. |
| Credicoop Visa | "TARJETA 0418 Total Consumos de …" al pie de cada bloque; cuotas "C.11/12"; pago "SU PAGO EN PESOS … TC1535". |
| Credicoop Cabal | "TARJETA (4821) TOTAL CONSUMOS DE APELLIDO/NOMBRE"; IVA sobre comisiones al final. |
| BBVA Visa | Resumen por titular "TOTAL CONSUMOS DE …" y luego detalle; saldo anterior y pagos en ambas monedas. |

Validación posible en todos: `saldo anterior + líneas = total a pagar` por moneda, y suma de líneas por tarjeta = subtotal de la tarjeta.

## 3. Modelos

- **`credit.card.bank`**: `name`, `code` (para el nombre del resumen), `partner_id` (banco como proveedor), `bank_journal_id` (tipo banco), `amount_tolerance`, `brand_ids`, `company_id`, `active`.
- **`credit.card.brand`**: `bank_id`, `brand` (visa, mastercard, amex, cabal, naranja, other), `name` compute "Banco Marca", `liability_account_id`, `ai_instructions`, `card_ids`, `statement_ids`, contadores para el tablero.
- **`credit.card.account`** (tarjeta): `brand_id`, `bank_id` (related), `journal_id` (credit, único), `employee_id`, `user_id` (related store), `last_digits`, `card_alias`, `holder_name`, `replaced_card_id`, `active`, `company_id`.
- **`credit.card.statement`** (`mail.thread`, `mail.activity.mixin`): `name`, `description`, `brand_id`, `bank_id`, `bank_journal_id`, `date_from`, `date_to`, `closing_date`, `due_date`, `attachment_id`, `pdf_sha256`, `state`, `reading_status`, `reading_message`, `ai_log_ids`, `transaction_ids`, `total_ids`, `card_total_ids`, contadores, `company_id`, `currency_id`.
- **`credit.card.statement.total`**: por moneda: `previous_balance`, `amount_reported` (total a pagar), `amount_extracted`, `difference`, `is_balanced`.
- **`credit.card.statement.card.total`**: por tarjeta y moneda: subtotal informado vs extraído.
- **`credit.card.transaction`** (`mail.thread`): ver FRD 4.4; `key` estable, dígitos truncados a 4, `line_type`, `amount`, `currency_id`, cuotas, `confidence`, `needs_review`, `review_reason`, `in_last_reading`, `card_manually_set`, `raw_item` enmascarado, `voucher_state`, `payment_state`, `authorization_state`.
- **`credit.card.ai.log`**: proveedor, modelo, usuario, fechas, duración, estado, error enmascarado, versión de esquema, hash/tamaño/páginas del PDF, tokens, cantidad de consumos, adjunto con la respuesta enmascarada.

## 4. IA

`services/ai/{base,claude,gemini,openai}.py`, `services/statement_schema.py`, `services/sanitize.py`, `services/crypto.py`.
- Claude: `POST /v1/messages`, `x-api-key`, `anthropic-version: 2026-10-21`, bloque `document` base64, `output_config.format` json_schema, `stop_reason` max_tokens/refusal = error.
- Gemini: `POST v1beta/models/{model}:generateContent`, header `x-goog-api-key`, `inline_data`, `generationConfig.responseMimeType` + `responseJsonSchema`, `finishReason` MAX_TOKENS / seguridad = error.
- OpenAI: `POST /v1/responses`, Bearer, `input_file` con data URL, `text.format` json_schema strict, `status != completed` / refusal = error.
- Reintentos con backoff en 408/429/5xx/529 y errores de conexión; nunca en 400/401/403/413.
- Esquema v1 con objetos `additionalProperties: false` y nulos vía `anyOf`; validación de rangos y fechas en Python.

## 5. Flujo

Asistente → resumen BORRADOR con PDF → "Leer PDF" (encola + cron) → consumos (upsert por clave) + totales + revisión → "Iniciar proceso" (EN PROCESO) → "Terminar" (gancho de cierre) → TERMINADO (solo lectura).
Tarjeta reemplazada: desde un consumo sin tarjeta, asistente que propone la tarjeta anterior del mismo titular y crea, con autorización del usuario, el diario nuevo (copia del anterior con los nuevos dígitos) y la tarjeta.

## 6. Seguridad

- Usuario: CRUD de resúmenes y consumos (borrar solo en borrador), lectura de configuración y registros de IA.
- Administrador: además bancos, marcas, tarjetas, configuración automática.
- Ajustes (claves): `base.group_system`.
- Reglas multicompañía en todos los modelos con compañía.

## 7. Tests

`test_uat_01…`, `test_uat_02…`, `test_uat_03…`, `test_uat_04…`, `test_uat_15…`, `test_uat_16…` + seguridad (dígitos, clave), esquema, adaptadores (requests simulado), configuración automática y reemplazo de tarjeta.
