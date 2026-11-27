# Progreso — credit_card_management

Última actualización: 2026-11-27. Rama: `19.0`.

## Dónde estamos
Paso 0 terminado y respondido por el usuario (2026-11-27, ver DECISIONS). Fase 1 en curso.

## Entorno local (esta máquina)
- Rutas: `~/.claude/local-paths.env` (todas las claves presentes).
- Odoo 19: `$ODOO_19_SRC` (commit 40e9be2b5, 2026-11-10), python `venv19/bin/python`.
- Base de pruebas con datos reales: **`pi_ccm`**, restaurada desde
  `devzinapsia-pi-main-35851372_2026-11-26_222653_test_nofs.zip`, neutralizada
  (`database.is_neutralized = true`), sin filestore.
  Carpeta y config: `$ZINAPSIA_DB_BACKUPS_ROOT/pi_ccm_20261127/odoo_local.conf`
  (addons de pi: ingadhoc, OCA, zinapsia + este repo; http deshabilitado, sin crons, SMTP a puerto 1).
- Base limpia para tests: `ccm_test` (se crea en la fase 1).

## Hecho
- Lectura completa del FRD y del artículo de knowledge (circuito real de tarjetas).
- Verificación contra el código de Odoo 19 y la base pi (ver `DESIGN_PHASE1.md` §1).
- `.gitignore` (excluye `docs/pdfsextractos/`, PDFs reales de clientes).
- Borradores de `ROADMAP.md`, `DECISIONS.md`, `DESIGN_PHASE1.md`, este archivo.

## Preguntas abiertas
Las respuestas del Paso 0 (P1–P15) están volcadas en `DECISIONS.md`.

## Cómo retomar
1. Leer `CLAUDE.md`, el FRD, `ROADMAP.md`, `DECISIONS.md` y este archivo.
2. `git branch` → `19.0`.
3. Verificar que `pi_ccm` existe (`psql -l`); si no, restaurar según "Entorno local".
4. Continuar por la primera fase con estado "Pendiente" en `ROADMAP.md`.
