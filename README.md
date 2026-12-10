# IPAUD Design Kit v0.2.0
Plugin local para Claude Code. Skills originales en inglés (respuestas en el idioma del usuario), ocho perfiles visuales, cuatro agentes de revisión y plantillas. No instala dependencias ni modifica aplicaciones automáticamente.

## Inicio (Mac/Linux)
Descomprime el ZIP en una carpeta estable. Desde tu aplicación:
```sh
claude --plugin-dir /ruta/absoluta/ipaud-design-kit
```
Dentro de Claude Code ejecuta `/ipaud-design-kit:init` y luego `/ipaud-design-kit:audit`. Usa `/ipaud-design-kit:apple` para una dirección Apple. Los comandos son explícitos y no se ejecutan automáticamente. Si no aparecen, comprueba la versión de Claude Code y reinicia la sesión.

## Comandos
`init`, `audit`, `deslop`, `ux-audit`, `redesign`, `design-system`, `visual-qa`, `apple`, `motion`, `review` (todos con prefijo `/ipaud-design-kit:`).

## Flujo
1. Init y auditoría sin cambiar producción.
2. UX audit y deslop: priorizar problemas.
3. Redesign: tres alternativas comparables, aprobación humana.
4. Design-system: documentar DESIGN.md.
5. Implementar por fases únicamente cuando se autorice.
6. Visual QA y review independiente.

## Integraciones opcionales
Consulta references/integrations.md. Para Playwright, revisa el repositorio y ejecuta, si lo apruebas, `claude mcp add playwright -- npx -y @playwright/mcp@latest`. No se incluye MCP automático para evitar ejecución de dependencias externas sin aprobación. Para uso estable, fija una versión revisada.

## Validación local
`python3 scripts/validate.py` verifica estructura, manifiesto, nombres y plantillas. No sustituye una prueba en Claude Code.

## Límites
Incluye escáner textual heurístico; no incluye aún UI Lab ejecutable, escáner AST ni capturador automático. La auditoría es guiada por agentes y herramientas disponibles; las puntuaciones son heurísticas. No se ha publicado en GitHub. Sin licencia de distribución elegida todavía.

## Escáner estático (v0.2)
Usa Python 3, sin dependencias ni red. Desde el proyecto:
```sh
python3 /ruta/ipaud-design-kit/scripts/scan.py . --format markdown
python3 /ruta/ipaud-design-kit/scripts/scan.py . --format json > audit.json
```
También disponible como `/ipaud-design-kit:scan`. Usa `--disable RULE`, `--exclude GLOB` (repetibles) y `--fail-on P1` para CI opcional. Las señales no son defectos confirmados. No inspecciona JS dinámico, DOM ni CSS computado; puede detectar comentarios o código no usado. No incluye fragmentos de código en informes.

Pruebas: `python3 -m unittest discover -s tests -v`.
