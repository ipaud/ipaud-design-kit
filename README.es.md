# IPAUD Design Kit

[English](README.md) · **Español**

Plugin de Claude Code para auditar y mejorar interfaces web con evidencias. Le da a Claude un conjunto de skills de diseño y UX, un escáner estático con doce reglas de diseño y un **Design Lab** local que captura tu app en marcha y comprueba lo que de verdad vería una persona: contraste, foco, tamaño de los objetivos, espaciado de texto, movimiento y regresiones visuales.

Revisa antes de cambiar nada. Nunca instala dependencias, nunca toca producción y nunca edita tu código si no se lo pides.

Licencia MIT. Funciona por su cuenta y se conecta con [AKOS](https://github.com/ipaud/AKOS) si lo tienes.

## Instalación

Dentro de Claude Code:

```
/plugin marketplace add ipaud/ipaud-design-kit
/plugin install ipaud-design-kit@ipaud-design-kit
```

O desde un clon local: `claude --plugin-dir /ruta/absoluta/a/ipaud-design-kit`.

Para actualizar más adelante: `/plugin marketplace update` y reinicia la sesión. Si los comandos no aparecen, comprueba la versión de Claude Code y reinicia la sesión.

**Requisitos:** Python 3 (probado con 3.12). Todo lo demás es opcional y nunca se instala por ti:

| Opcional | Qué permite |
|---|---|
| [AKOS](https://github.com/ipaud/AKOS) 1.21.0 o posterior | las reglas del Kit se ejecutan dentro de AKOS: supresión común, severidad por perfil, Review Summary, historial de revisiones y evidencia renderizada adjunta a los hallazgos. Con un AKOS anterior, el Kit lo avisa y funciona en modo autónomo |
| Node.js, y Playwright en tu proyecto (`npm i -D playwright` y luego `npx playwright install chromium`; también vale en la raíz de un monorepo o con `--playwright-dir`) | capturas del Design Lab, render checks, regresión visual y comparación de movimiento |
| Storybook | capturar componentes historia a historia (sin él, se capturan por selector CSS) |

## Primer uso

En tu proyecto, dentro de Claude Code:

```
/ipaud-design-kit:init     # escribe la documentación de diseño (DESIGN.md), sin tocar la app
/ipaud-design-kit:audit    # auditoría de UI y UX, solo informe
```

Ninguna skill se ejecuta sola: cada una la llamas tú.

## Skills

Todos los comandos llevan el prefijo `/ipaud-design-kit:`.

| Comando | Qué hace |
|---|---|
| `init` | Prepara la documentación de diseño del proyecto sin cambiar la app |
| `audit` | Audita la UI y la UX de una app existente, sin editar código de producción |
| `scan` | Ejecuta el escáner estático y revisa sus hallazgos en contexto |
| `ux-audit` | Revisa flujos de tareas, arquitectura de la información y usabilidad |
| `deslop` | Detecta patrones visuales genéricos «de IA»; por defecto solo revisa |
| `redesign` | Propone un rediseño por fases con una dirección explícita, para que lo apruebes |
| `design-system` | Crea o ajusta los tokens de diseño y los contratos de componentes |
| `motion` | Diseña microinteracciones y transiciones con propósito y accesibles |
| `apple` | Aplica principios de diseño web inspirados en Apple, sin su marca |
| `visual-qa` | Valida la interfaz con evidencias del navegador y comprobaciones de regresión |
| `review` | Revisión de diseño independiente de un cambio propuesto o terminado |

También incluye cuatro agentes de revisión de solo lectura (revisor de diseño, director de diseño, investigador de UX y revisor de accesibilidad), ocho perfiles de dirección visual (`profiles/`) y plantillas de `DESIGN.md`, `AUDIT.md` y `CLAUDE.md`.

Un flujo habitual: `init` y `audit` → `ux-audit` y `deslop` para priorizar problemas → `redesign` con tres alternativas comparables y tu aprobación → `design-system` para dejarlo escrito → implementación por fases, solo cuando la autorices → `visual-qa` y `review`.

## Escáner estático

Lee tus ficheros fuente. Sin red, sin instalaciones, sin escrituras.

```sh
python3 scripts/scan.py /ruta/al/proyecto --format markdown
python3 scripts/scan.py /ruta/al/proyecto --format json --fail-on MEDIUM
```

| Regla | Detecta |
|---|---|
| `DK_FOCUS_OUTLINE_REMOVED` | contorno de foco eliminado sin un sustituto visible cerca |
| `DK_MOTION_NO_REDUCED_MOTION` | animación en bucle sin tratar el movimiento reducido |
| `DK_FIXED_WIDTH_OVERFLOW` | ancho fijo de 400px o más sin límite responsive |
| `DK_TINY_TEXT` | texto de menos de 12px |
| `DK_TRANSITION_ALL` | transición sobre todas las propiedades |
| `DK_GLASS_NO_FALLBACK` | desenfoque de fondo sin alternativa ni tratamiento de transparencia reducida |
| `DK_GRADIENT_TEXT` | texto relleno de degradado sin color sólido de respaldo |
| `DK_RADIUS_SCALE_DRIFT` | muchos radios de esquina literales sin relación |
| `DK_SHADOW_SCALE_DRIFT` | muchas sombras literales sin relación |
| `DK_RAW_COLOR` | color literal fuera de una definición de token |
| `DK_GENERIC_COPY` | textos de relleno o genéricos en la interfaz |
| `DK_IMPORTANT` | declaración `!important` |

Cada hallazgo lleva nivel (A: la coincidencia de texto es la respuesta; B: una señal que hay que confirmar), severidad, confianza, evidencia y una recomendación. Un degradado, una sombra, un radio grande o una transparencia nunca son un hallazgo por sí solos: las reglas señalan lo que falla a las personas (un estilo de foco eliminado, una alternativa que falta, un movimiento que nunca para) y las escalas que se dispersan, no gustos. Las reglas estáticas leen código; nunca miden el contraste. Eso lo hace el Design Lab sobre la página renderizada.

Para silenciar un hallazgo, añade `akos:allow DK_ID_DE_REGLA` en un comentario, en su línea o hasta cuatro líneas antes.

**Con AKOS:** si lo encuentra con `--akos-home`, `$AKOS_HOME` o `akos` en tu `PATH`, las reglas se ejecutan dentro de AKOS. Sin él, el ejecutor autónomo da los mismos hallazgos, sin perfiles ni puntuaciones. Códigos de salida: 0 completo, 1 escaneo incompleto o error de uso, 2 un hallazgo que bloquea (o uno igual o superior a `--fail-on`). Con AKOS, `--evidence .ipaud/lab/evidence.json` (lo escribe el Lab, más abajo) hace que AKOS adjunte a cada hallazgo lo que mostró la página renderizada, sin cambiar su severidad.

## Design Lab

Una página local con las evidencias de diseño de tu proyecto:

```sh
python3 lab/server.py /ruta/al/proyecto
```

Solo escucha en `127.0.0.1`, no hace llamadas de red y guarda sus ficheros de trabajo en `.ipaud/lab/`. `.ipaud/` lleva su propio `.gitignore`, así que nada de lo que contiene se sube a git. Solo cambia ficheros del proyecto mediante una exportación que hayas previsualizado y confirmado. Dentro de Claude Code, la skill `scan` puede arrancarlo por ti.

| Vista | Qué ofrece |
|---|---|
| **Audit** | Hallazgos del escáner, filtrables por severidad, regla, confianza y ruta; **Attach rendered evidence** cruza cada uno con los últimos render checks (ver más abajo) y guarda `.ipaud/lab/evidence.json` |
| **History** | Historial de revisiones de AKOS en `.akos/reviews/`, solo lectura, con puntuaciones comparadas |
| **Tokens** | Tus custom properties globales de CSS (`:root`, `html`, selectores de tema), editables en memoria; exporta `tokens.css`, la sección de tokens de `DESIGN.md` o un tema de Tailwind v3; compara las ediciones de tokens en páginas reales, antes y después |
| **Visual** | Capturas de tu servidor de desarrollo en varios anchos y en tema claro u oscuro, render checks y regresión visual contra una línea base que tú apruebas |
| **Motion** | Todas las animaciones y transiciones con su duración y su curva, y una pasada renderizada con movimiento reducido, elemento a elemento |

### Qué captura Visual

Tres espacios, cada uno con su propia línea base:

- **Páginas:** las rutas que indiques.
- **Historias de Storybook:** elegidas de tu Storybook en marcha; opcionalmente, con un *global* de tema, una variante con *args* y capturas de foco y hover.
- **Elementos de páginas:** una ruta y un selector CSS por línea (`/ header nav`), hasta 30, para proyectos sin Storybook. Se captura y comprueba por separado el primer elemento que encaja. Las trampas de teclado y el orden de Tab necesitan la página entera, así que solo se comprueban al capturar páginas.

### Render checks

Se miden en el navegador, sobre lo renderizado:

| Comprobación | Referencia |
|---|---|
| contraste del texto en reposo, en hover y con foco | WCAG 1.4.3 |
| cambio visible al recibir el foco | `DK_FOCUS_OUTLINE_REMOVED` |
| contraste del indicador de foco, 3:1 | WCAG 1.4.11 |
| foco no tapado por cabeceras fijas o banners | WCAG 2.4.11 |
| trampas de teclado | WCAG 2.1.2 |
| tamaño de los objetivos | WCAG 2.5.8 |
| el espaciado de texto forzado no corta texto | WCAG 1.4.12 |
| las animaciones infinitas se paran con movimiento reducido | `DK_MOTION_NO_REDUCED_MOTION` |
| desbordamiento horizontal, texto diminuto | `DK_FIXED_WIDTH_OVERFLOW`, `DK_TINY_TEXT` |
| contraste del texto con degradado y sobre paneles de cristal, `transition: all`, dispersión de radios y sombras | las reglas del Kit |

El Lab usa el Playwright de tu proyecto. Solo carga `localhost`, `127.0.0.1` o `[::1]`, y bloquea y cuenta cualquier petición a otro sitio. Usa el host que imprime tu servidor de desarrollo: Next.js, por ejemplo, bloquea sus recursos de desarrollo para otros orígenes.

### Evidencia renderizada

Cada hallazgo estático de una regla con render check recibe un estado. Nunca cambia una severidad ni una puntuación.

| Estado | Significa |
|---|---|
| *matched* | el check falló y el id o la clase de un elemento que falla aparece en el código del hallazgo (o una historia que falla renderiza su componente): una coincidencia de nombre, una pista fuerte, no una prueba |
| *reproduced* | el check falló en las páginas probadas, pero ningún elemento que falla se pudo atar a este hallazgo |
| *not reproduced* | el check pasó en todas las páginas y anchos probados; el hallazgo puede estar en una página o un estado que no se capturó, así que no es un falso positivo por defecto |
| *untested* | la regla no tiene render check, o ninguna captura lo ejecutó |

Diseño y modelo de seguridad: [docs/design-lab-architecture.md](docs/design-lab-architecture.md).

## Lo que nunca hace

- Instalar nada: ni AKOS, ni Playwright, ni servidores MCP, ni paquetes.
- Desplegar, hacer push o cambiar datos de producción.
- Editar tu código sin que se lo pidas expresamente; las auditorías y los escaneos son de solo lectura.
- Enviar tu código o tus capturas a ningún sitio: el escáner y el Lab se quedan en tu máquina.
- Copiar código, fuentes o marcas de terceros.

En [references/integrations.md](references/integrations.md) hay skills y herramientas de terceros que combinan bien con el Kit. Revísalas antes de instalarlas.

## Desarrollo

```sh
python3 scripts/validate.py                          # estructura, manifiestos, versiones
python3 -m unittest discover -s tests -v             # pruebas (las de navegador y de AKOS se saltan si faltan)
scripts/check.sh standalone                          # lo que ejecuta la CI sin AKOS ni Playwright
AKOS_HOME=/ruta/a/AKOS IPAUD_TEST_PLAYWRIGHT_DIR=/ruta/con/node_modules/playwright scripts/check.sh full
```

`check.sh` también necesita Node.js (comprueba la sintaxis del script de navegador del Lab). La CI ejecuta los dos jobs. `full` fija AKOS por commit y Playwright por lockfile, y falla si se salta alguna prueba.

Más: [CHANGELOG](CHANGELOG.md) · [ROADMAP](ROADMAP.md) · [contrato de integración con AKOS](docs/integration-contract.md) · [notas de migración de reglas](docs/detector-migration.md) · [contrato de perfiles de diseño](docs/profiles-contract.md) · [comparación con otras skills de diseño](docs/gap-matrix.md) · [riesgos](docs/risks.md) · [decisiones](docs/adr/)

## Licencia

[MIT](LICENSE)
