# Progress — Skill Standardization, YAML Config & Harness Checks

- [x] **Paso 1 — Soporte YAML y nuevos campos de configuración (`pyproject.toml`, `models/`, `core/loader.py`)**
  - Agregar `pyyaml` a las dependencias en `pyproject.toml`.
  - Crear dataclass `HarnessChecks` (`required_files: tuple[str, ...]`, `missing_file_penalty: float = 5.0`) y agregar `harness_checks` y `enforce_time_cap: bool = True` a `EvalConfig` y `EvalContract`.
  - Actualizar `core/loader.py` para cargar `.yaml`/`.yml` y `.json` con `yaml.safe_load`, buscando automáticamente `config.yaml` -> `config.yml` -> `config.json` junto a `eval`.

- [x] **Paso 2 — Penalización de archivos del harness y tope de tiempo (`core/scoring.py`, `core/evaluator.py`, `formatters/`)**
  - Implementar `check_harness_files(required_files, repo_root)` en `core/scoring.py`: verifica existencia en `repo_root`, devuelve lista de archivos faltantes y calcula la penalización (`len(missing) * missing_file_penalty`).
  - Aplicar la penalización del harness al `final_score` (acotado a `[0.0, 100.0]`) y agregar `missing_harness_files` y `harness_penalty` a `EvaluationReport`.
  - En `determine_health_status`: si `enforce_time_cap` es `True` y `not time_passed`, topar el estado máximo en `STABLE` (nunca `OPTIMAL` ni `HEALTHY` si excedió los 180s).
  - Mostrar `Missing harness files` y `Harness penalty` en `formatters/text.py` y `formatters/json.py`.

- [x] **Paso 3 — Refactorización de `SKILL.md` y `references/`**
  - Reestructurar `skill/cold-start-test/SKILL.md` con:
    - **Repository Orientation** acotada por presupuesto de acciones (máx. 2–3 lecturas rápidas: `AGENTS.md`, `README.md`, estructura raíz; sin crawls recursivos).
    - **Evidence-Based Targeted Exploration** (verificar código real con lecturas puntuales/grep para cuidar los 180s).
    - **Evidence-Constrained Answering** (permitir reportar ausencia de documentación sin inventar hechos, manteniendo citas de rutas exactas y presupuesto de palabras).
  - Reemplazar `references/config.json` por `references/config.yaml` (con `AGENTS.md` activo y `ARCHITECTURE.md`, `PROGRESS.md`, `DECISIONS.md` comentados).
  - Agregar `references/eval.template.json` con las 3 preguntas base recomendadas (Propósito, Stack/Arquitectura, Operación/Verificación) + espacio para preguntas específicas del proyecto.
  - Actualizar `references/usage.md`.

- [x] **Paso 4 — Tests y Validación**
  - Agregar tests unitarios para carga YAML/JSON, auto-discovery de `config.yaml`, penalización por archivos faltantes en `repo_root` y tope de estado `STABLE` por exceso de tiempo.
  - Correr `pytest` completo y validar `examples/basic/`.