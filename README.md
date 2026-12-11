# IPAUD Design Kit v0.19.0
Plugin para Claude Code (licencia MIT). Skills originales en inglés (respuestas en el idioma del usuario), ocho perfiles visuales, cuatro agentes de revisión y plantillas. No instala dependencias ni modifica aplicaciones automáticamente.

## Inicio (Mac/Linux)
Desde GitHub, dentro de Claude Code:
```
/plugin marketplace add ipaud/ipaud-design-kit
/plugin install ipaud-design-kit@ipaud-design-kit
```
O desde una copia local (clon o ZIP en una carpeta estable):
```sh
claude --plugin-dir /ruta/absoluta/ipaud-design-kit
```
Requisitos: Python 3 para el escáner y el Design Lab (probado con 3.12, la versión de la CI). Opcionales: AKOS 1.21.0 o posterior para el modo akos y la evidencia en la review (con una versión anterior el Kit funciona en modo autónomo), Playwright en el propio proyecto para las capturas y Storybook para el Component Lab. El Kit no instala ninguno.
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
Incluye escáner textual heurístico (Level A/B) y un Design Lab local (Audit Viewer, tokens, capturas con regresión visual, Motion Lab y comparador de estilos usando tu propio Playwright); no incluye aún escáner AST. La auditoría es guiada por agentes y herramientas disponibles; las puntuaciones son heurísticas. Licencia MIT (`LICENSE`); cambios por versión en `CHANGELOG.md`.

## Escáner estático (v0.4)
Python 3, sin dependencias ni red. Doce reglas con el contrato de reglas de AKOS (`rules/design/`): `DK_FOCUS_OUTLINE_REMOVED`, `DK_TINY_TEXT`, `DK_MOTION_NO_REDUCED_MOTION`, `DK_FIXED_WIDTH_OVERFLOW`, `DK_TRANSITION_ALL`, `DK_GLASS_NO_FALLBACK`, `DK_GRADIENT_TEXT`, `DK_RADIUS_SCALE_DRIFT`, `DK_SHADOW_SCALE_DRIFT`, `DK_RAW_COLOR`, `DK_GENERIC_COPY`, `DK_IMPORTANT`. Los ficheros minificados o generados se omiten. Cada hallazgo lleva nivel (A/B), severidad, confianza, evidencia y recomendación. Un degradado, una sombra, un radio grande o una transparencia nunca son un hallazgo por sí solos.
```sh
python3 /ruta/ipaud-design-kit/scripts/scan.py . --format markdown
python3 /ruta/ipaud-design-kit/scripts/scan.py . --format json --fail-on MEDIUM
```
Modo: si encuentra un AKOS compatible (`--akos-home`, `$AKOS_HOME` o `akos` en el PATH, comprobado con `akos rules contract`), las reglas se ejecutan dentro de AKOS (supresión, severidad por perfil, Review Summary e historial de AKOS). Si no, se usa el ejecutor autónomo, con los mismos hallazgos y sin perfiles ni puntuación. No instala nada. Para suprimir un hallazgo: comentario `akos:allow DK_REGLA` en la línea o hasta cuatro líneas antes.

Documentación: `docs/integration-contract.md`, `docs/detector-migration.md`, `docs/profiles-contract.md`, `docs/gap-matrix.md`, `docs/risks.md`, `docs/adr/`, `ROADMAP.md`.

Pruebas: `python3 -m unittest discover -s tests -v` (con `AKOS_HOME=/ruta/AKOS` compara también el parser con el de AKOS; con `AKOS_REAL_HOME` compara ambos modos) y `python3 scripts/validate.py`. Benchmarks con AKOS: `akos benchmark run --root ./benchmarks --rules-root .`.

**CI** (`.github/workflows/ci.yml`): dos jobs que llaman a `scripts/check.sh`, que también puedes ejecutar en local. `standalone` comprueba el Kit sin AKOS ni Playwright (esas pruebas se saltan). `full` usa AKOS fijado por commit y Playwright fijado por lockfile (`ci/playwright/`, instalado solo en el runner y sin scripts de instalación) y falla si se salta alguna prueba, para que una herramienta ausente no pase en silencio. En local: `AKOS_HOME=/ruta/AKOS IPAUD_TEST_PLAYWRIGHT_DIR=/ruta/con/node_modules/playwright scripts/check.sh full`.

## Design Lab (v0.5)
`python3 lab/server.py <proyecto>` abre una página local (solo 127.0.0.1) con tres vistas: **Audit** (escanea o abre un JSON de `scan.py`, filtra por severidad, regla, confianza y ruta), **History** (revisiones de AKOS en `.akos/reviews/`, solo lectura, compara puntuaciones) y **Tokens** (custom properties globales del proyecto, editables en memoria; exporta `tokens.css` o la sección de tokens de `DESIGN.md` tras ver el diff y confirmar). Sin dependencias, sin red, sin instalaciones. Detalles y modelo de seguridad: `docs/design-lab-architecture.md`.
**Visual (v0.6):** con tu servidor de desarrollo en marcha, captura rutas × anchos × tema con el Playwright del propio proyecto (nunca lo instala), ejecuta comprobaciones renderizadas (desbordamiento, texto diminuto, foco visible, animaciones con movimiento reducido) y compara con una línea base aprobada. Solo carga `localhost`; el resto de peticiones se bloquean. Los ficheros van a `.ipaud/lab/`, que se ignora solo en git.
**Motion (v0.7):** inventario de todas las animaciones, transiciones y clases de motion de Tailwind con su duración, curva y si respetan movimiento reducido; curvas dibujadas y reproducibles, escala de duraciones; y una pasada renderizada que carga cada ruta con y sin movimiento reducido y dice, elemento a elemento, si la animación para, se acorta, sigue igual o sigue en bucle.
**Evidencia renderizada (v0.8, pestaña Audit):** «Attach rendered evidence» cruza cada hallazgo estático con los render checks del último run de Visual y la última pasada de Motion: *matched* (el elemento que falla comparte id o clase con el código del hallazgo: una pista, no una prueba), *reproduced* (la regla falla al renderizar pero no se pudo atar a este hallazgo), *not reproduced* (pasa en las rutas probadas; no lo descarta) o *untested*. Nunca cambia severidades ni puntuaciones; los ficheros de `.ipaud/lab/` son locales y sin firma. Se guarda en `.ipaud/lab/evidence.json` para que la review lo cite; también por CLI: `python3 lab/evidence.py <proyecto> --scan scan.json`. **Desde v0.10** AKOS lo lee directamente: `scan.py . --evidence .ipaud/lab/evidence.json` en modo akos añade a cada hallazgo un campo `observed` (fuente, estado, motivo, si está obsoleto) que la review de AKOS cita. AKOS valida el fichero entero y nunca cambia severidades ni el código de salida; sin un AKOS que lo soporte, se ignora con un aviso.
**Más render checks (v0.9, pestaña Visual):** al ancho mayor, cada captura mide también `transition: all` con duración, texto con degradado por debajo del contraste WCAG en su parada más débil, texto sobre paneles con `backdrop-filter` en el peor caso (contenido negro o blanco detrás) y si `prefers-reduced-transparency` cambia esos paneles, y cuántos radios y sombras distintos se renderizan (4 o más, deriva de escala). Sin nada que medir el estado es *n/a*, no *pass*. Alimentan la evidencia de `DK_TRANSITION_ALL`, `DK_GRADIENT_TEXT`, `DK_GLASS_NO_FALLBACK`, `DK_RADIUS_SCALE_DRIFT` y `DK_SHADOW_SCALE_DRIFT`; degradado, sombra, radio y transparencia no son defectos por sí mismos. `DK_RAW_COLOR`, `DK_IMPORTANT` y `DK_GENERIC_COPY` siguen siendo solo estáticas.
**Component Lab (v0.12, pestaña Visual → «Storybook stories»):** usa el Storybook que ya tiene el proyecto como banco de componentes, sea React, Vue o Svelte. Con Storybook en marcha, «Load stories» lee su índice (`index.json` o `stories.json`, solo localhost); eliges hasta 30 historias y se capturan con los mismos anchos, temas, render checks y regresión que las páginas, con su propia línea base en `.ipaud/lab/components/`. Una historia que falla sale como error con el mensaje de Storybook. No instala Storybook ni escribe en el proyecto. **Desde v0.13** el último run de historias también entra en la evidencia renderizada: si la historia de un componente falla un check, los hallazgos de los ficheros de ese componente (`Button.tsx`, `Button.module.css` ↔ `Button.stories.tsx`) salen *matched* con la historia citada; es un vínculo por nombre, una pista, no una prueba. **Desde v0.14** cada captura de historias puede: fijar el tema con el *global* de la barra de Storybook (p. ej. `theme` de addon-themes; claro y oscuro ponen `&globals=theme:light|dark`), añadir *args* comunes (`label: Texto largo; disabled: !true`) que se capturan como una segunda variante de cada historia con su propia línea base, y sacar capturas extra de foco por teclado y hover del primer control de cada historia. **Desde v0.15** esos estados también se miden: `focus-contrast` comprueba, en páginas e historias, que lo que el foco añade (outline o anillo) tenga 3:1 contra lo que hay detrás (WCAG 1.4.11; el anillo por defecto del navegador y las sombras difusas no se miden) y entra en la evidencia de `DK_FOCUS_OUTLINE_REMOVED`; `state-contrast` mide el contraste del texto del control en hover y foco frente a reposo (WCAG 1.4.3), solo en el Lab porque no tiene regla estática. **Desde v0.16** las páginas también lo miden: se pasa el ratón por cada control visible (hasta 20, al ancho mayor y en cada tema) y se lee el contraste del texto cuando acaban sus transiciones, y el recorrido con Tab lee el del texto enfocado; sale un check por página y estado con el contraste en reposo de cada control que falla en hover. **Desde v0.17** el recorrido con Tab también comprueba que el elemento enfocado no quede tapado del todo por otro contenido, como una cabecera fija o un banner de cookies (`focus-obscured`, WCAG 2.4.11); si solo queda tapado en parte se cuenta, pero no falla. **Desde v0.18** el ancho más estrecho también mide los objetivos táctiles (`target-size`, WCAG 2.5.8): cada enlace o control debe medir al menos 24×24 px o tener espacio libre suficiente alrededor; los enlaces dentro de una frase y las casillas que dibuja el navegador quedan exentos. **Desde v0.19** el ancho mayor mide en cada tema el contraste de todo el texto en reposo (`text-contrast`, WCAG 1.4.3: 4,5:1, o 3:1 en texto grande), con los fallos agrupados por elemento y ordenados del peor al mejor; el texto sobre una imagen o un degradado, el atenuado con opacidad y los controles deshabilitados no se juzgan.
**Export de tokens (v0.11, pestaña Tokens):** los tokens oscuros pueden ir bajo `.dark`, un atributo `[data-theme="dark"]` (o `data-mode`, `data-color-scheme`, `data-appearance`) o solo la media query `prefers-color-scheme`; viene preseleccionado lo que ya usa el proyecto. Nuevo destino **Tailwind v3**: `tailwind.tokens.cjs` con las claves del tema apuntando a las variables (`theme: { extend: { ...require("./tailwind.tokens.cjs") } }`), con el `darkMode` que corresponde indicado en la cabecera. Los modificadores de opacidad (`bg-primary/50`) necesitan Tailwind 3.3+ y valores HSL o RGB sin alfa.
**Comparador (v0.7, pestaña Tokens):** renderiza las mismas rutas tal cual y con los valores de tokens que has editado, inyectados solo en el navegador, y muestra antes, después y la diferencia. No cambia ningún fichero del proyecto.
